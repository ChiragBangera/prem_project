"""Fetching WhoScored event data through ``soccerdata``. The only part of the app that needs a browser.

It is slow on purpose (a match takes about 25 seconds, the pause included), resumable (matches already stored are skipped, so
stopping and starting again just carries on), and stops by itself when the site starts refusing requests. Nothing
here is imported unless you run ``prem events sync``, and the optional dependency is imported only then.

Personal use only: this reads a public website through its pages, which its terms may not allow. It runs when you ask
(``prem events sync``) or, if you switch event data on in the Data page, as a separate process started by the background updater
(:mod:`app.sync.autosync`); either way what it reads stays on your own computer.
"""

from __future__ import annotations

import contextlib
import glob
import json
import math
import os
import random
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from collections.abc import Callable

from app.data.people import plays_for

from . import ledger as L
from . import matchlist as ML
from . import nativedriver
from . import raw as R
from .store import EventStore

LEAGUE_CODES = R.LEAGUE_TO_SOCCERDATA
# Chrome, Chromium and Brave only. Microsoft Edge is left out on purpose: the tool that reads WhoScored (soccerdata, through SeleniumBase's
# undetected mode) only drives these three, and ignores an Edge it is handed (it then looks for a Chrome of its own).
BROWSERS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)
BROWSER_COMMANDS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "brave")
# Windows keeps none of these on the PATH. Each installer puts its browser under Program Files, Program Files (x86) or the user's own
# AppData\Local, and registers the program's name (the "App Paths" key) wherever it went.
WINDOWS_BROWSERS = (
    ("chrome.exe", "Google/Chrome/Application/chrome.exe"),
    ("brave.exe", "BraveSoftware/Brave-Browser/Application/brave.exe"),
    (None, "Chromium/Application/chrome.exe"),
)
WINDOWS_ROOTS = ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
WINDOWS_COMMANDS = ("chrome", "brave", "chromium")
SCHEDULE_REFRESH = 6 * 3600.0  # the season's match list is read again when it is older than this, or a match has ended since it was read
MATCH_OVER = 2.25 * 3600.0     # kickoff to the moment the list shows a match as finished, about
MONTH_KEPT = 7 * 86400.0       # a month still to come, further off than MONTH_AHEAD, is read again at most this often
MONTH_AHEAD = 45 * 86400.0


class FetchUnavailable(Exception):
    """The optional dependency or a browser is missing; the message says what to do."""


def _app_path(exe: str) -> str | None:
    """Where Windows says a program is installed (its "App Paths" registry entry), or None."""
    if sys.platform != "win32":
        return None
    import winreg

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
                return str(winreg.QueryValueEx(key, "")[0]).strip('"')
        except OSError:
            continue
    return None


def _windows_candidates() -> list[str]:
    roots = [Path(os.environ[name]) for name in WINDOWS_ROOTS if os.environ.get(name)]
    found: list[str] = []
    for exe, relative in WINDOWS_BROWSERS:
        found.extend(str(root / relative) for root in roots)
        registered = _app_path(exe) if exe else None
        if registered:
            found.append(registered)
    return found


def _is_edge(path: str) -> bool:
    return "edge" in Path(path).name.lower()                         # msedge.exe, microsoft-edge, Microsoft Edge


def find_browser(platform: str | None = None) -> str | None:
    """The browser the event fetcher drives: the one PREM_BROWSER names, else Chrome, Brave or Chromium, wherever the system keeps it."""
    windows = (platform or sys.platform) == "win32"
    override = os.environ.get("PREM_BROWSER")
    if override and not _is_edge(override):
        if Path(override).is_file():
            return override
        found = shutil.which(override)
        if found:
            return found
    for path in _windows_candidates() if windows else BROWSERS:
        if Path(path).is_file():
            return path
    for name in WINDOWS_COMMANDS if windows else BROWSER_COMMANDS:
        found = shutil.which(name)
        if found:
            return found
    return None


def make_reader(league: str, season: int, *, data_dir: Path, browser: str | None = None, headless: bool = True):
    """A ``soccerdata`` WhoScored reader whose own cache lives inside the app's data folder."""
    if league not in LEAGUE_CODES:
        raise FetchUnavailable(f"WhoScored event data is only set up for {', '.join(LEAGUE_CODES)}.")
    browser = browser or find_browser()
    if browser and _is_edge(browser):
        raise FetchUnavailable("Microsoft Edge cannot be used for event data: the tool that reads WhoScored only drives Chrome, Chromium and Brave. Install one of them, or pass --browser with its path.")
    if not browser:
        raise FetchUnavailable("No Chrome, Chromium or Brave found. Install one, or pass --browser (or set PREM_BROWSER) with its path. Microsoft Edge does not work for this.")
    os.environ.setdefault("SOCCERDATA_DIR", str(data_dir / "soccerdata"))  # must be set before soccerdata is imported
    if nativedriver.needs_native_driver():
        # an Apple-silicon Mac without Rosetta: the driver SeleniumBase would use cannot start there (see app.events.nativedriver)
        ready, what = nativedriver.prepare(browser)
        if not ready:
            raise FetchUnavailable(f"The browser driver cannot run on this Mac (an Apple chip without Rosetta): {what}. Installing Rosetta is the other way: softwareupdate --install-rosetta")
        print(f"Browser driver: {what}.", flush=True)
    try:
        import logging

        import soccerdata

        logging.getLogger("root").setLevel(logging.WARNING)  # soccerdata logs a line per request at INFO level
    except ImportError as exc:
        raise FetchUnavailable('The optional "soccerdata" package is not installed. Run: uv run --extra events prem events sync ...') from exc
    return soccerdata.WhoScored(leagues=LEAGUE_CODES[league], seasons=str(season), headless=headless, path_to_browser=browser)


def _records(frame) -> list[dict]:
    return frame.reset_index().to_dict("records")


class ListUnreadable(FetchUnavailable):
    """WhoScored's match list could not be read (the browser got something that is not the list)."""


def _is_list_file(path: Path) -> bool:
    """Whether a file in soccerdata's match-list cache holds what its name says: the season's calendar or one month of matches."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(doc, dict) and ("mask" if path.suffix == ".html" else "tournaments") in doc


def _page_said(reader) -> str:
    """What the page the browser is on says, in a few words: a refusal, a blocked network and a lost connection each say so themselves."""
    try:
        driver = reader._driver
        words = " ".join(f"{driver.title}: {driver.execute_script('return document.body ? document.body.innerText : String()')}".split())
    except Exception:  # noqa: BLE001 - only an explanation: a browser that is gone must not hide the error being explained
        return ""
    return words.strip(" :")[:80]


def drop_bad_lists(reader, league: str, season: int) -> int:
    """Delete this league season's cached match-list files that are not a match list. Returns how many.

    soccerdata saves whatever the browser showed. When the network drops for a moment that is the browser's own error page ("Your
    connection was interrupted"), saved under the name of a month of matches, and every later read of the list from the cache then
    stops on it. A deleted file is simply downloaded again by the next read."""
    folder = Path(reader.data_dir) / "matches"
    if league not in LEAGUE_CODES or not folder.is_dir():
        return 0
    bad = [p for p in folder.glob(f"{glob.escape(LEAGUE_CODES[league])}_{R.season_code(season)}*") if p.suffix in (".json", ".html") and not _is_list_file(p)]
    for path in bad:
        path.unlink(missing_ok=True)
    return len(bad)


def _month_files(reader, league: str, season: int) -> list[Path]:
    folder = Path(reader.data_dir) / "matches"
    if league not in LEAGUE_CODES or not folder.is_dir():
        return []
    return list(folder.glob(f"{glob.escape(LEAGUE_CODES[league])}_{R.season_code(season)}_*.json"))


def drop_changed_months(reader, league: str, season: int, *, now: float) -> int:
    """Delete the stored months of the match list that can have changed since they were read, so that the next read downloads those and only
    those. Returns how many. A month whose matches are all finished never changes (reading a season's list again used to download all eleven
    months of it, every six hours); one that is far off is looked at again once a week, for fixtures moved into it."""
    dropped = 0
    for path in _month_files(reader, league, season):
        rows = ML.from_month(path)
        ahead = [k for r in rows if not r["done"] and (k := _when(r["dt"])) is not None]
        if rows and not ahead:
            continue
        if ahead and min(ahead) > now + MONTH_AHEAD and now - path.stat().st_mtime < MONTH_KEPT:
            continue
        path.unlink(missing_ok=True)
        dropped += 1
    return dropped


def list_is_fresh(listed: dict | None, now: float) -> bool:
    """Whether the stored match list still says how things stand: read lately, and no match has ended since."""
    if listed is None or now - listed["at"] >= SCHEDULE_REFRESH:
        return False
    return not any(not r["done"] and (k := _when(r["dt"])) is not None and listed["at"] < k + MATCH_OVER <= now for r in listed["rows"])


def _keep_list(events: EventStore, reader, league: str, season: int, rows: list[dict]) -> None:
    """Put the list just read into the app's store, dated by the newest of the files it came from: a list read back from disk is as old as it is."""
    at = max((p.stat().st_mtime for p in _month_files(reader, league, season)), default=time.time())
    if at > ML.stamp(events.store, league, season):
        events.put_list(league, season, ML.from_schedule(rows), fetched_at=at)


def read_list(reader, league: str, season: int, *, cached: bool, log: Callable[[str], None] = print, now: float | None = None) -> list[dict]:
    """The season's match list as rows. ``cached`` reads soccerdata's stored copy (downloading only what is missing); otherwise every month
    that can have changed is downloaded again. A stored file that is not a match list is thrown away and read once more before giving up."""
    drop_bad_lists(reader, league, season)
    if not cached:
        drop_changed_months(reader, league, season, now=time.time() if now is None else now)
    try:
        return _records(reader.read_schedule(force_cache=True))
    except (ValueError, TypeError, KeyError) as first:     # what soccerdata raises on a page that is not the list
        dropped = drop_bad_lists(reader, league, season)
        if not dropped:
            raise ListUnreadable(f"WhoScored's match list could not be read ({type(first).__name__}: {str(first)[:80]}).") from first
        log(f"{dropped} part{'s' if dropped != 1 else ''} of the match list came back as something else (a network or browser error page); reading {'them' if dropped != 1 else 'it'} again...")
        try:
            return _records(reader.read_schedule(force_cache=True))
        except (ValueError, TypeError, KeyError) as second:
            drop_bad_lists(reader, league, season)
            said = _page_said(reader)
            raise ListUnreadable("WhoScored's match list could not be read. " + (f'The browser got "{said}" instead' if said else "Twice the browser got another page")
                                 + " (the network dropped, or the site is refusing requests). Nothing was changed; it is tried again later.") from second


def _known(v) -> bool:
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def _finished(rows: list[dict]) -> list[dict]:
    """The matches WhoScored's match list calls finished. A score alone is not enough: the list shows the score while a match is in play,
    so where it says the match's status (6 is full time), that decides."""
    def done(r: dict) -> bool:
        if _known(r.get("status")):
            return int(r["status"]) == R.FINAL_STATUS
        return _known(r.get("home_score")) and _known(r.get("away_score"))

    return [r for r in rows if done(r)]


def _read_page(reader, row: dict, *, live: bool = False) -> dict | None:
    """Read one match through the browser and return its page.

    soccerdata keeps every page it reads and, by default, hands back that copy next time. A copy read before the final whistle would then
    come back forever, so when the copy on disk is not a finished match (or ``live`` says the match is being followed right now) the page
    is read from the site again."""
    path = _page_path(reader, row)
    cached = R.read_match_file(path) if path.is_file() else None
    stale = path.is_file() and (cached is None or R.match_state(cached) != "final")
    # force_cache: for the current season soccerdata otherwise re-downloads the whole match list on every call (minutes each time)
    reader.read_events(match_id=int(row["game_id"]), output_fmt=None, force_cache=True, live=live or stale)
    return R.read_match_file(path)


def _when(value) -> float | None:
    """A kickoff as WhoScored's match list or Understat's fixture gives it ("2026-10-10 14:00:00", a pandas Timestamp; both UTC)."""
    try:
        return datetime.fromisoformat(str(value)[:19].replace("T", " ")).replace(tzinfo=UTC).timestamp()
    except ValueError:
        return None


KICKOFF_SLACK = 3 * 3600.0   # the two sources may disagree on a kickoff by this much (a late change one of them has not picked up)


def _find(rows: list[dict], target: dict) -> dict | None:
    """The WhoScored match that is this Understat fixture: kicked off at about the same time, with the same clubs (by name, or the only match
    at that time). None when it cannot be told for sure."""
    if target.get("game"):                 # the stored match list has already said which match it is
        known = next((r for r in rows if int(r["game_id"]) == int(target["game"])), None)
        if known is not None:
            return known
    kickoff = _when(target["kickoff"])
    if kickoff is None:
        return None
    near = [r for r in rows if (k := _when(r.get("date"))) is not None and abs(k - kickoff) <= KICKOFF_SLACK]
    named = [r for r in near if plays_for([ML.club(str(r.get("home_team")))], [target["home"]]) and plays_for([ML.club(str(r.get("away_team")))], [target["away"]])]
    if len(named) == 1:
        return named[0]
    return near[0] if not named and len(near) == 1 else None


def read_targets(
    events: EventStore, league: str, season: int, targets: list[dict], *, data_dir: Path, browser: str | None = None, headless: bool = True,
    pause: float = 10.0, reader=None, log: Callable[[str], None] = print, sleep: Callable[[float], None] = time.sleep,
    stop: Callable[[], str | None] | None = None, on_fetched: Callable[[], None] | None = None, clock: Callable[[], float] = time.time,
) -> dict:
    """Read a few matches of a league season *now*, at half time or full time, whatever state they are in.

    ``targets`` are Understat fixtures (``{"fixture", "kickoff", "home", "away", "moment"}``, moment ``ht`` or ``ft``). Each is found in
    WhoScored's match list by kickoff and clubs, read from the site (never from the download cache: it may hold an earlier read) and stored:
    as finished when the page says full time, as provisional otherwise. What each read found is noted under the fixture (see
    :func:`app.events.ledger.note_matchday`). Returns ``{"read", "final", "live", "not_found", "failed"}``."""
    out = {"read": 0, "final": 0, "live": 0, "not_found": 0, "failed": 0}
    reader = reader or make_reader(league, season, data_dir=data_dir, browser=browser, headless=headless)
    rows = read_list(reader, league, season, cached=True, log=log)
    _keep_list(events, reader, league, season, rows)
    found = {t["fixture"]: _find(rows, t) for t in targets}
    if any(row is None for row in found.values()):   # a fixture moved since the match list was read: read the list again, once
        log("A match is not in the stored match list; reading the list again...")
        rows = read_list(reader, league, season, cached=False, log=log)
        _keep_list(events, reader, league, season, rows)
        found = {t["fixture"]: _find(rows, t) for t in targets}
    for i, target in enumerate(targets, start=1):
        label = f"{target['home']} v {target['away']}"
        reason = stop() if stop is not None else None
        if reason is not None:
            log(f"Stopping before {label}: {reason}.")
            break
        row = found[target["fixture"]]
        if row is None:
            out["not_found"] += 1
            tries = int((L.matchday(events.store, league, season, target["fixture"]) or {}).get("not_found", 0)) + 1
            L.note_matchday(events.store, league, season, target["fixture"], state="not found", not_found=tries, at=clock(), moment=target["moment"])
            log(f"  {label}: not found in WhoScored's match list")
            continue
        gid = int(row["game_id"])
        try:
            doc = _read_page(reader, row, live=True)
            state = events.ingest(league, season, gid, doc, fetched_at=clock()) if doc is not None else None
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # noqa: BLE001 - one bad page must not stop the others; the updater tries again in a few minutes
            doc, state = None, None
            log(f"  {label}: FAILED ({str(exc)[:100]})")
        if on_fetched is not None:
            on_fetched()
        out["read"] += 1
        if doc is None or state is None:
            out["failed"] += 1
            L.note_matchday(events.store, league, season, target["fixture"], game=gid, state="failed", at=clock(), moment=target["moment"])
        else:
            out[state] += 1
            L.note_matchday(events.store, league, season, target["fixture"], game=gid, state=state, at=clock(), moment=target["moment"],
                            elapsed=str(doc.get("elapsed") or ""), score=str(doc.get("score") or ""))
            if state == "final":
                L.forget(events.store, league, season, gid)
                _drop_download(events, reader, league, season, row)
            minute = doc.get("elapsed") or "in play"
            log(f"  {label}: full time, stored" if state == "final" else f"  {label}: read at {minute}, kept as provisional")
        if i < len(targets):
            sleep(pause * (1.0 + random.random()))
    return out


def read_results(events: EventStore, league: str, season: int, *, data_dir: Path, browser: str | None = None, headless: bool = True, reader=None,
                 log: Callable[[str], None] = print) -> list[dict]:
    """Read a season's match list and nothing else: its fixtures, kickoffs and results (a few pages). Returns the rows stored."""
    reader = reader or make_reader(league, season, data_dir=data_dir, browser=browser, headless=headless)
    _keep_list(events, reader, league, season, read_list(reader, league, season, cached=False, log=log))
    return (events.match_list(league, season) or {"rows": []})["rows"]


def _page_path(reader, row: dict) -> Path:
    """Where soccerdata keeps the page it just read for a match."""
    return Path(reader.data_dir) / "events" / f"{row['league']}_{row['season']}" / f"{int(row['game_id'])}.json"


def _drop_download(events: EventStore, reader, league: str, season: int, row: dict) -> None:
    """Delete the file soccerdata wrote for a match the store now holds: about 1 MB each, and nothing reads it again."""
    if events.raw.readable(league, season, int(row["game_id"])):
        with contextlib.suppress(OSError):       # still open in another program: the updater clears it later
            _page_path(reader, row).unlink(missing_ok=True)


def sync_season(
    events: EventStore, league: str, season: int, *, data_dir: Path, browser: str | None = None, headless: bool = True,
    limit: int | None = None, pause: float = 10.0, max_failures: int = 5, reader=None, log: Callable[[str], None] = print,
    sleep: Callable[[float], None] = time.sleep, only: set[int] | None = None, stop: Callable[[], str | None] | None = None,
    allowance: Callable[[], int] | None = None, on_fetched: Callable[[], None] | None = None, clock: Callable[[], float] = time.time,
    cached_under: float = 2.0, asked: bool = False,
) -> dict:
    """Fetch every finished match of a league-season that is not stored yet. Returns the final status.

    Each match is read once through the browser, stored raw in the app's own store (see :mod:`app.events.raw`) and derived from there, so
    a stopped run loses nothing and a later run only fetches what is still missing.

    Politeness: between two matches it waits ``pause`` to twice ``pause`` seconds (at random, so the visits do not tick like a machine).
    A match that failed before is skipped until it is due again (see :mod:`app.events.ledger`), unless it is in ``only``, which also limits
    the run to those matches (a person asked for them). ``asked``: a person asked for all that is missing, now, so the match list is read
    from the site however new the stored one is, and a match that failed is not left alone until it is due. ``stop`` is asked before every match and ends the run when it gives a reason
    (paused, stopped); ``allowance`` says how many more matches today's budget allows, and ``on_fetched`` is told of each one read from the site.
    """
    events.set_status(league, season, running=True, started=time.time(), done=0, failed=0, last_error=None, stalled=False, stopped=None)
    done = failed = consecutive = 0
    streak: list[int] = []   # the matches of the current run of failures
    try:
        before = set(events.match_ids(league, season))
        adopted = R.import_soccerdata_cache(events.store, data_dir, only=[(league, season)])  # pages a stopped run downloaded but never stored
        if adopted["imported"]:
            log(f"Adopted {adopted['imported']} match pages left in the download cache.")
            for gid in sorted(set(events.match_ids(league, season)) - before):
                events.derive(league, season, gid)
        reader = reader or make_reader(league, season, data_dir=data_dir, browser=browser, headless=headless)
        fresh = not asked and list_is_fresh(events.match_list(league, season), clock())
        log(f"Reading the {league} {season} match list ({'from cache' if fresh else 'a few pages'})...")
        rows = read_list(reader, league, season, cached=fresh, log=log, now=clock())
        _keep_list(events, reader, league, season, rows)
        schedule = _finished(rows)
        missing = [r for r in schedule if not events.has_match(league, season, int(r["game_id"]))]
        stored = len(schedule) - len(missing)
        book = L.failures(events.store, league, season)
        now = clock()
        if only is not None:
            todo = [r for r in missing if int(r["game_id"]) in only]
            waiting = 0
        else:
            todo = [r for r in missing if L.due(book.get(int(r["game_id"])), now, asked=asked)]
            waiting = len(missing) - len(todo)
            todo.sort(key=lambda r: str(r.get("date") or ""), reverse=True)    # the newest first: they are what people open, and form and results rest on them
        if limit is not None:
            todo = todo[:limit]
        events.set_status(league, season, total=len(todo), finished_matches=len(schedule))
        log(f"{len(schedule)} finished matches, {stored} already stored, {len(todo)} to fetch"
            + (f", {waiting} failed before and waiting to be tried again." if waiting else "."))
        for i, match in enumerate(todo, start=1):
            reason = stop() if stop is not None else None
            if reason is None and allowance is not None and allowance() <= 0:
                reason = "today's limit reached"
            if reason is not None:
                log(f"Stopping before match {i} of {len(todo)}: {reason}. Everything fetched so far is saved.")
                events.set_status(league, season, stopped=reason)
                break
            gid = int(match["game_id"])
            label = f"{match.get('home_team', '?')} v {match.get('away_team', '?')}"
            started = time.monotonic()
            try:
                doc = _read_page(reader, match)
                state = events.ingest(league, season, gid, doc, fetched_at=time.time()) if doc is not None else None
                if doc is None or state is None:
                    raise ValueError("no events returned")
                consecutive = 0
                streak.clear()
                if state == "final":
                    done += 1
                    L.forget(events.store, league, season, gid)
                    _drop_download(events, reader, league, season, match)
                    log(f"  [{i}/{len(todo)}] {label}: stored")
                else:   # WhoScored's list called it finished but its page does not yet: kept as provisional, read again later
                    log(f"  [{i}/{len(todo)}] {label}: not finished yet ({doc.get('elapsed') or 'in play'}), kept as provisional")
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # noqa: BLE001 - one bad match must not stop the run (it is counted and logged below); a wall of them means we are blocked
                failed, consecutive = failed + 1, consecutive + 1
                events.set_status(league, season, last_error=f"{label}: {str(exc)[:160]}")
                L.note_failure(events.store, league, season, gid, label=label, date=str(match.get("date") or "")[:10] or None, error=str(exc), now=clock(), asked=asked)
                log(f"  [{i}/{len(todo)}] {label}: FAILED ({str(exc)[:100]})")
                streak.append(gid)
                if consecutive >= max_failures:
                    # a wall of failures is the connection or the site, not these matches: they are not charged a try, so they are
                    # read again next run instead of drifting towards "waiting for a person"
                    for g in streak:
                        L.forgive(events.store, league, season, g)
                    events.set_status(league, season, stopped=f"{max_failures} matches in a row failed", done=done, failed=failed)
                    log(f"Stopping: {max_failures} matches in a row failed. WhoScored may be blocking requests, or the connection is down; it is tried again later (or add --visible).")
                    break
            events.set_status(league, season, done=done, failed=failed)
            if time.monotonic() - started > cached_under:  # the pause is for the website's sake: a match read back from the local cache needs none
                if on_fetched is not None:
                    on_fetched()
                if i < len(todo):
                    sleep(pause * (1.0 + random.random()))
    except KeyboardInterrupt:
        log("Stopped. Everything fetched so far is saved; run the same command again to carry on.")
    except Exception as exc:   # the run could not start or carry on (no browser, the match list unreadable): leave the reason where the Data page reads it
        events.set_status(league, season, last_error=str(exc)[:200])
        raise
    finally:
        status = events.set_status(league, season, running=False, done=done, failed=failed, finished=time.time())
    return status
