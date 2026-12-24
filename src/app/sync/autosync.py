"""The background updater: while the app runs, keep the local data current without anyone pressing a button.

It does not look every few minutes. After each *cycle* it works out, from the fixture list (every kickoff is known, in UTC), the next
moment something can have changed: a match's full time, a result Understat has not listed yet, a match page that has settled, the end of
the event fetcher's rest. It sleeps until the earliest of them (see :mod:`app.data.matchclock`), and what it is waiting for is
shown on the Data page. The sleep is measured against the wall clock, so a computer that sleeps meanwhile does not push it back. A cycle:

1. **League seasons.** For every league and every tracked season (this one, and as many previous ones as the preferences say), ask the
   repository for the season. It decides, by its freshness policy, whether to touch the network: a finished season never is, a live one
   refreshes around matchdays. A failure keeps what is stored and is retried later with a growing delay.
2. **Match pages.** Fetch only the finished matches whose page is missing or not final yet, politely and within a time budget so a big
   backlog is worked off over several cycles instead of in one long burst.
3. **Squad lists** (exact birthdates), through the existing background enrichment.
4. **Event data.** The slow one. If enabled (and the optional dependencies and a browser exist), start the event fetcher as a separate
   process for the first league season with finished matches still missing, bounded to a few dozen matches per run. A separate process keeps
   a browser crash or a blocked page away from the app, and the store is the only thing the two share.
5. **Housekeeping.** Adopt match pages the download cache holds but the store lacks, and rebuild derived layers made by older code.

Everything is idempotent and resumable: stopping the app at any point loses nothing, and the next cycle carries on from what the store holds.
What it did, what failed and when it will look again is kept in the store and shown on the Data page.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import logging
import os
import sys
import time
from collections import deque
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from collections.abc import Callable

from app.data import matchclock
from app.data.understat import MAINTENANCE
from app.events import nativedriver
from app.errors import AppError
from app.events import ledger
from app.events import matchlist as ML
from app.events import raw as R
from app.events.fetch import find_browser
from app.sync.budget import CEILINGS, PREFS_KEY, SETTABLE, SOURCE_NAMES, Budget, chosen_limits
from app.leagues import LEAGUES, current_season, named, season_label

if TYPE_CHECKING:  # pragma: no cover
    from app.workbench import Workbench

log = logging.getLogger("prem.autosync")

STATE_KEY = "autosync:state"
FAIL_PREFIX = "autosync:fail:"
EVENT_RUN_PREFIX = "autosync:events:"
CYCLE_BUDGET = 300.0           # seconds of fetching per cycle before it yields
BACKLOG_INTERVAL = 90.0        # look again this soon while there is still a backlog
RETRY_AFTER = 15 * 60.0        # a cycle with problems is tried again after this (doubling, up to two hours)
MIN_SLEEP = 60.0               # never wake up sooner than this after a cycle (a due moment already past is handled by the cycle just run)
CLOCK_CHECK = 300.0            # a long sleep is cut into steps this long that only compare the wall clock (see _sleep_until)
BACKOFF_BASE, BACKOFF_MAX = 300.0, 6 * 3600.0
EVENT_BATCH = 60               # matches per event-fetcher run (about 25 minutes of reading): then a fresh browser, and the updater looks round once
EVENT_REST = 60.0              # seconds between two runs. There is no daily limit; the pause between two pages is what goes easy on the site
EVENT_LAST_END = "autosync:events:last_end"
LIST_RUN_PREFIX = "autosync:lists:"
EVENT_RETRY_KEY = "autosync:events:retry"   # matches a person asked to have read again, oldest first
STOP_GRACE = 60.0              # seconds a run that was asked to stop gets to reach the end of its match, before it is ended
EVENT_RECHECK = 3 * 3600.0     # a season whose last run stored nothing new is not run again sooner than this
LIST_AGE = 12 * 3600.0         # WhoScored's match list (fixtures, results) is read again at least this often while the app is open
TABLE_STALE = 36 * 3600.0      # a league whose Understat table is older than this while Understat does not answer stands still: the Data page says so
STOP_WAIT = 5.0                # seconds the event fetcher gets to stop cleanly when the app stops, before it is killed
COPY_KEEP = 600.0              # a downloaded page younger than this may still be on its way into the store: it is not cleared yet
LIVE_KEEP = 2 * 86400.0        # a provisional (half-time) page with no full-time read after this long is deleted
FT_GIVE_UP = 4 * 3600.0        # full-time reads stop this long after kickoff; after that catching up takes care of it
NOT_FOUND_TRIES = 3            # a fixture WhoScored's match list does not have is looked for this many times
CLEARANCE = 15 * 60.0          # catching up does not start a run when a matchday read is due within this (a run takes about ten minutes)
MATCHDAY_HOLD = 15 * 60.0      # a match that has just ended waits out a failed run too, but at most this long
FOLLOWED_KEY = "autosync:followed"   # live matches someone opened: {"LEAGUE:SEASON:FIXTURE": followed until}
TOO_NEW_FOR_PIP = sys.version_info >= (3, 15)   # soccerdata declares Python below 3.15: pip finds no version of it there (uv installs it all the same)
RUNNING_BATCH = 5              # matches of running data read per run: small runs, spread out
RUNNING_REST = 8 * 3600.0      # after a run that read something, the next is not sooner than this...
RUNNING_CATCH_UP = 3600.0      # ...or than this where every match of the season was chosen: five an hour until none is missing
RUNNING_IDLE = 24 * 3600.0     # after a run that found nothing new, the next is not sooner than this
GOT_KEY = "autosync:got"         # {"understat"|"whoscored"|"sofascore": {"at", "text", "what"}}: what last arrived from each source
RUNNING_LAST = "autosync:running:last"   # {"at": when the last run ended, "read": whether it read any match}
RUNNING_BACKOFF, RUNNING_BACKOFF_MAX = 6 * 3600.0, 48 * 3600.0   # after a refusal: never hammer a site that said no

def _days(left: int, per_day: int | None) -> int | None:
    """About how many days ``left`` takes at ``per_day`` (None when nothing is left, nothing is allowed, or there is no limit)."""
    if left <= 0 or per_day is None or per_day <= 0:
        return None
    return -(-left // per_day)


def ft_retry(kickoff: float, now: float) -> float:
    """How soon a full-time read that found the match still in play is made again: three minutes, ten once it has gone on unusually long."""
    return matchclock.FT_RETRY if now < kickoff + matchclock.FT_FAST_UNTIL else matchclock.FT_RETRY_SLOW


DRIVER_CHECK_EVERY = 900.0
_driver_checked: dict[str, tuple[float, str | None]] = {}


def _driver_problem(browser: str) -> str | None:
    """Why the fetcher's browser driver cannot run here, or None. Only an Apple-silicon Mac without Rosetta can have one (see
    :mod:`app.events.nativedriver`); the answer is kept for a while, since asking starts the browser to read its version."""
    hit = _driver_checked.get(browser)
    if hit is not None and time.time() - hit[0] < DRIVER_CHECK_EVERY:
        return hit[1]
    why = nativedriver.problem(browser)
    _driver_checked[browser] = (time.time(), why)
    return why


def last_error(path: Path, *, tail: int = 6000, limit: int = 150) -> str | None:
    """What the event fetcher said last before it ended: the closing lines of its log that are not indented (a traceback's frames are;
    its final ``Error: message`` and any lines that message runs on to are not). "Exited with status 1" alone tells a person nothing; the
    line under it usually says what to do. None when the log is missing or ends in nothing readable."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - tail))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    block: list[str] = []
    for line in reversed(lines):
        if not line.strip():
            if block:
                break
            continue
        if line[:1].isspace() or line.startswith("Traceback"):
            break
        block.insert(0, line.strip())
    block = [b for b in block if not b.lower().startswith("info:")]
    text = " ".join(block[:3]).strip()
    return (text[: limit - 1] + "…" if len(text) > limit else text) or None


def next_midnight(now: float) -> float:
    """The start of the next local calendar day (when the daily limits start again)."""
    return datetime.combine(date.fromtimestamp(now) + timedelta(days=1), dtime()).timestamp()


def pretty(code: str, season: int) -> str:
    """"La Liga 2026/27": how a league season is named in anything a person reads (keys in the store stay ``La_liga:2026``)."""
    league = LEAGUES.get(code)
    return f"{league.name if league else code} {season_label(season)}"


EVENT_CHOICES = ("full", "results", "off")   # what WhoScored is read for, per league: every match, its fixtures and results only, or nothing

DEFAULT_PREFS: dict[str, Any] = {
    "enabled": True,
    "leagues": list(LEAGUES),                  # leagues whose Understat tables, match pages and squad lists are kept current
    "seasons_back": 1,                         # previous seasons whose league data and match pages are kept complete
    # WhoScored: every match of "leagues", the fixtures and results of "results", nothing of any other. enabled None: on once event data has been used before
    "events": {"enabled": None, "leagues": list(LEAGUES), "results": [], "seasons_back": 0},
    # Sofascore's running data: only for someone with Sofascore's consent, so off until switched on. "every": all finished matches of the season
    # instead of 20 a week, for someone whose consent covers that
    "running": {"enabled": False, "every": False},
    "limits": dict.fromkeys(SETTABLE),         # most pages or matches fetched in the background per day, per source: None, no limit, unless someone sets one
}


def _chosen(value: Any, current: list[str]) -> list[str]:
    """The leagues in ``value``. An empty list is a choice (none); a list with no league in it is not one and changes nothing."""
    if not isinstance(value, (list, tuple)):
        return current
    known = [lg for lg in dict.fromkeys(value) if lg in LEAGUES]
    return known if known or not value else current


class AutoSync:
    def __init__(self, wb: Workbench, *, clock: Callable[[], float] = time.time, spawn: Callable[..., Any] | None = None):
        self.wb = wb
        self.settings = wb.settings
        self._clock = clock
        self._spawn = spawn or asyncio.create_subprocess_exec
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._lock = asyncio.Lock()
        self._stop = False
        self._proc: Any = None
        self._proc_label: str | None = None
        self._proc_kind: str | None = None
        self._proc_key: tuple[str, int] | None = None
        self._proc_what = ""                          # the matches a matchday or retry run was started for, in words
        self._proc_had = (0, 0)                       # (matches, results) stored for its league season when it was started
        self._asked: set[tuple[str, int]] = set()     # league seasons a person asked WhoScored for: their next run waits out nothing and reads the list anew
        self._asking: str | None = None               # what this cycle is reading from Understat at this moment
        self._run_proc: Any = None                    # the running-data reader, a process of its own beside the event fetcher
        self._reapers: set[asyncio.Task] = set()      # tasks that wait for the fetcher to end; kept so they are not collected mid-wait
        self._log: deque[dict] = deque((wb.store.kv_get(STATE_KEY) or {}).get("log") or [], maxlen=40)
        self.running = False
        self.next_at: float | None = None
        self.next_reason: str | None = None
        self.budget = Budget(wb.store, lambda: self.prefs()["limits"], clock=clock)

    # ------------------------------------------------------------------ preferences

    @property
    def store(self):
        return self.wb.store

    def prefs(self) -> dict:
        saved = self.store.kv_get(PREFS_KEY) or {}
        events = {**DEFAULT_PREFS["events"], **(saved.get("events") or {})}
        running = {**DEFAULT_PREFS["running"], **(saved.get("running") or {})}
        limits = chosen_limits(saved)
        return {**DEFAULT_PREFS, **{k: v for k, v in saved.items() if k not in ("events", "running", "limits")}, "events": events, "running": running, "limits": limits}

    def set_prefs(self, patch: dict) -> dict:
        current = self.prefs()
        merged = {**current, **{k: v for k, v in patch.items() if k in ("enabled", "seasons_back") and v is not None}}
        merged["leagues"] = _chosen(patch.get("leagues"), current["leagues"])
        if isinstance(patch.get("events"), dict):
            merged["events"] = self._event_prefs(current["events"], patch["events"])
        if isinstance(patch.get("running"), dict):
            merged["running"] = {**current["running"], **{k: bool(v) for k, v in patch["running"].items() if k in DEFAULT_PREFS["running"] and v is not None}}
        if isinstance(patch.get("limits"), dict):
            limits = dict(current["limits"])
            for source, value in patch["limits"].items():
                if source in SETTABLE:      # None takes the limit off
                    limits[source] = None if value is None else max(0, min(int(value), CEILINGS[source]))
            merged["limits"], merged["limits_set"] = limits, True
        merged["seasons_back"] = max(0, min(int(merged["seasons_back"]), 4))
        self.store.kv_set(PREFS_KEY, merged)
        self.wake()
        return merged

    def _event_prefs(self, current: dict, patch: dict) -> dict:
        """The WhoScored preferences after a change. ``choice`` is how the Data page sets one league (``{"EPL": "full"}``): the others stay what
        they are *in effect*, so switching one league on while WhoScored is off does not start reading the rest."""
        events = {**current, **{k: v for k, v in patch.items() if k in ("enabled", "seasons_back")}}
        if isinstance(patch.get("choice"), dict):
            choice = {lg: self.event_choice(lg) for lg in LEAGUES}
            choice.update({lg: v for lg, v in patch["choice"].items() if lg in LEAGUES and v in EVENT_CHOICES})
            order = [*(lg for lg in current["leagues"] if lg in LEAGUES), *LEAGUES]      # what was being read keeps its turn
            events["leagues"] = [lg for lg in dict.fromkeys(order) if choice[lg] == "full"]
            events["results"] = [lg for lg in LEAGUES if choice[lg] == "results"]
            events["enabled"] = bool(events["leagues"] or events["results"])
        else:
            events["leagues"] = _chosen(patch.get("leagues"), current["leagues"])
            events["results"] = _chosen(patch.get("results"), current["results"])
        events["results"] = [lg for lg in events["results"] if lg not in events["leagues"]]
        events["seasons_back"] = max(0, min(int(events.get("seasons_back") or 0), 3))
        return events

    def event_choice(self, league: str) -> str:
        """What WhoScored is read for in this league: ``full`` (every match), ``results`` (fixtures and results only) or ``off`` (nothing)."""
        if not self.events_enabled():
            return "off"
        events = self.prefs()["events"]
        return "full" if league in events["leagues"] else "results" if league in events["results"] else "off"

    # ------------------------------------------------------------------ what the event fetcher needs

    @staticmethod
    def events_capability() -> dict:
        """Whether the optional event-data dependencies and a browser are present, and if not, what to do."""
        if importlib.util.find_spec("soccerdata") is None:
            hint = "Install it with `uv sync --extra events` in the Prem Lab folder, then start Prem Lab again."
            if TOO_NEW_FOR_PIP:
                hint += " Without uv it needs Python 3.11 to 3.14, and this copy runs on a newer one: the README says how to install Prem Lab with pip."
            return {"available": False, "reason": "The optional event-data package is not installed.", "hint": hint}
        browser = find_browser()
        if browser is None:
            return {"available": False, "reason": "No Chrome, Chromium or Brave was found.", "hint": "Install Google Chrome or Brave and it is found automatically (Microsoft Edge does not work for this), or set PREM_BROWSER to the path of one that is installed somewhere unusual."}
        why = _driver_problem(browser)
        if why is not None:
            return {"available": False, "reason": f"The browser driver for event data cannot run on this Mac: {why}.",
                    "hint": "This Mac has an Apple chip and no Rosetta. Prem Lab prepares its own driver for that, and it did not work this time. Installing Rosetta is the other way: run `softwareupdate --install-rosetta` in Terminal, then start Prem Lab again."}
        return {"available": True, "reason": None, "browser": browser}

    def events_enabled(self) -> bool:
        pref = self.prefs()["events"]["enabled"]
        if pref is not None:
            return bool(pref)
        if self.settings.auto_events is not None:
            return self.settings.auto_events
        return bool(self.wb.events.seasons())  # on by default only once event data has been used here before

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        if self._task is None and self.settings.auto:
            self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        self._stop = True
        self._wake.set()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        for proc in (self._proc, self._run_proc):
            if proc is None or proc.returncode is not None:
                continue
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), STOP_WAIT)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()                # it ignored the request: a stopped app must not leave a browser fetching in the background
            except ProcessLookupError:
                pass

    def wake(self) -> None:
        self._wake.set()

    def run_now(self) -> int:
        """A person pressed "Update now": look at once, and ask again for whatever is waiting out a failure (the growing delay is for the
        updater's own retries, not for someone who asks). The count of failures stays, so the delay carries on from where it was if this
        try fails too. A league season WhoScored had nothing for at the last look is looked at again too. Sofascore's cooldown is never
        bypassed. Returns how many waiting things are tried again."""
        now = self._clock()
        released = 0
        if self.events_enabled() and not ledger.control(self.store).get("paused"):
            # every chosen season's note goes, not only of those held at this moment: an earlier season is WhoScored's to read only while Understat
            # waits, so it can come back a moment from now. The note of a catching-up run under way stays: it is about what that run is finding out
            reading = self._proc_key if self._proc_alive() and self._proc_kind == "backfill" else None
            released += sum(1 for code, season, _finished, not_before in self._backfill() if not_before > now and (code, season) != reading)
            chosen, this = self.prefs()["events"], current_season(self.wb.today)
            self._asked = {(code, this - back) for back in range(chosen["seasons_back"] + 1) for code in chosen["leagues"] if (code, this - back) != reading}
            for code, season in self._asked:
                self.store.kv_delete(EVENT_RUN_PREFIX + f"{code}:{season}")
        for key, fail in self.store.kv_prefix(FAIL_PREFIX).items():
            if key != FAIL_PREFIX + "running" and fail and fail.get("next_try", 0) > now:
                self.store.kv_set(key, {**fail, "next_try": now})
                released += 1
        self.wb.repo.release_holds()
        self.wake()
        return released

    async def _loop(self) -> None:
        await asyncio.sleep(self.settings.auto_first_delay)
        failures = 0
        while not self._stop:
            now = self._clock()
            at, reason = now + self.settings.auto_longest_sleep, "switched off"
            try:
                if self.prefs()["enabled"]:
                    result = await self.run_once()
                    failures = 0 if not result["errors"] else min(failures + 1, 5)
                    at, reason = self._next_after(result, failures)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - the updater must never take the app down
                log.exception("auto-update cycle failed")
                self._note("error", f"cycle failed: {type(exc).__name__}: {str(exc)[:120]}")
                failures = min(failures + 1, 5)
                at, reason = self._clock() + min(RETRY_AFTER * 2 ** failures, 2 * 3600), "trying again after a problem"
            delay = max(MIN_SLEEP, at - self._clock())
            self.next_at, self.next_reason = self._clock() + delay, reason
            self._wake.clear()
            await self._sleep_until(self.next_at)

    def _next_after(self, result: dict, failures: int) -> tuple[float, str]:
        """When to look again after this cycle, and why. A cycle with problems waits longer each time, but only for the source that had them:
        WhoScored's reads (a match that ends in an hour, a season half fetched) keep their own time whatever Understat is doing."""
        at, reason = self.next_wake()
        now = self._clock()
        if result["backlog"] and not result["errors"]:
            return min((at, reason), (now + BACKLOG_INTERVAL, "carrying on with what is still to fetch"))
        if failures:
            held = max((at, reason), (now + min(RETRY_AFTER * 2 ** (failures - 1), 2 * 3600), "trying again after a problem"))
            return min([held, *self._events_wake(now)], key=lambda t: t[0])
        return at, reason

    async def _sleep_until(self, deadline: float) -> None:
        """Sleep until the wall clock reaches ``deadline``, or until :meth:`wake`.

        The event loop's own clock stops while the computer sleeps (a laptop with its lid closed), so one long wait would end that much
        late: a full time at 01:52 noticed at 07:00. The wait is cut into steps of ``CLOCK_CHECK`` seconds; a step only compares the time
        (no cycle, no request), and the sleep ends at the first step past the deadline."""
        while not self._stop:
            left = deadline - self._clock()
            if left <= 0:
                return
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=min(left, CLOCK_CHECK))
                return
            except TimeoutError:
                continue

    # ------------------------------------------------------------------ when to look again

    def next_wake(self) -> tuple[float, str]:
        """The next moment worth a cycle, and why: the earliest of every league table's due moment (a match's full time, a result still
        to come, xG settling, the twice-daily check), a match page that has settled, a league in its back-off window, and the event
        fetcher's next run. Read from the store only."""
        now = self._clock()
        return min([(now + self.settings.auto_longest_sleep, "a check in case anything changed"), *self._tables_wake(now), *self._events_wake(now),
                    *self._running_wake(now)], key=lambda t: t[0])

    def _tables_wake(self, now: float) -> list[tuple[float, str]]:
        """When each kept league's table and match pages are next worth asking Understat for, and why."""
        found: list[tuple[float, str]] = []
        pages_held = self.budget.left("understat") <= 0
        for code, season in self.tracked():
            label = pretty(code, season)
            fail = self.store.kv_get(FAIL_PREFIX + f"{code}:{season}")
            if fail and fail.get("next_try", 0) > now:
                found.append((fail["next_try"], f"{label}: trying again after a problem"))
                continue
            due = self.wb.repo.league_due(code, season)
            if due is not None:
                found.append((due.at, self._why(due, code)))
            ls = self.wb.repo.cached_league(code, season)
            page_due = self.wb.matchsync.next_due(ls) if ls is not None else None
            if page_due is not None:
                found.append((next_midnight(now), "the daily limit you set is used up until then") if pages_held and page_due <= now
                             else (page_due, f"{label}: match pages whose xG has settled"))
        return found

    @staticmethod
    def _why(due: matchclock.Due, code: str, *, own: bool = False) -> str:
        """What a due table is read for. ``own``: it stands in the league's own row under Understat, so neither is named again."""
        league = LEAGUES[code].name if code in LEAGUES else code
        f = due.fixture
        if own:
            if due.why in ("full_time", "result") and f is not None:
                return f"the result of {f.home} v {f.away}" + (", from the 90th minute" if due.why == "full_time" else "")
            return matchclock.WHY[due.why]
        if due.why == "full_time" and f is not None:
            return f"Understat's result of {f.home} v {f.away} ({league}), from the 90th minute"
        if due.why == "result" and f is not None:
            return f"the result of {f.home} v {f.away} ({league})"
        return f"{league}: {matchclock.WHY[due.why]}"

    # ------------------------------------------------------------------ one cycle

    def _note(self, level: str, message: str) -> None:
        self._log.append({"t": self._clock(), "level": level, "msg": message[:1].upper() + message[1:]})

    def _got(self, source: str, what: str, *, more: str = "") -> None:
        """Something arrived: into the log, and kept as the last thing this source gave (it outlives the log and a restart). ``what`` is
        said on its own under the source's heading, so it does not name the source; ``more`` ends it, after the source in the log's sentence."""
        self._note("info", f"read {'' if what[:1].isdigit() else 'the '}{what} from {SOURCE_NAMES[source]}{more}")
        what += more
        self.store.kv_set(GOT_KEY, {**(self.store.kv_get(GOT_KEY) or {}), source: {"at": self._clock(), "text": self._log[-1]["msg"], "what": what}})

    def _in_backoff(self, key: str) -> bool:
        fail = self.store.kv_get(FAIL_PREFIX + key)
        return bool(fail) and fail.get("next_try", 0) > self._clock()

    def _fail(self, key: str, error: str) -> None:
        previous = self.store.kv_get(FAIL_PREFIX + key) or {"n": 0}
        n = previous["n"] + 1
        self.store.kv_set(FAIL_PREFIX + key, {"n": n, "error": error[:200], "at": self._clock(), "next_try": self._clock() + min(BACKOFF_MAX, BACKOFF_BASE * 2 ** (n - 1))})

    def _last_look(self, prefix: str, key: str) -> dict:
        """The note of the last run for this league season, unless that run failed: such a run found out nothing, so nothing is to be held back
        for it. (A failing run takes its note away itself; before 3.1.0 it did not, and those notes are still in people's stores.)"""
        last = self.store.kv_get(prefix + key) or {}
        failed = self.store.kv_get(FAIL_PREFIX + "events:" + key) or {}
        return {} if failed.get("at", 0) >= last.get("at", 0) else last

    def _ok(self, key: str) -> None:
        if self.store.kv_get(FAIL_PREFIX + key) is not None:
            self.store.kv_delete(FAIL_PREFIX + key)

    def tracked(self) -> list[tuple[str, int]]:
        """League seasons kept current, newest first: the current season of the leagues the preferences name, then the earlier ones they ask for."""
        now = current_season(self.wb.today)
        prefs = self.prefs()
        return [(code, now - k) for k in range(prefs["seasons_back"] + 1) for code in LEAGUES if code in prefs["leagues"]]

    async def run_once(self) -> dict:
        """One cycle. Returns what was done, what failed and whether a backlog remains."""
        async with self._lock:
            self.running = True
            started = self._clock()
            deadline = time.monotonic() + CYCLE_BUDGET
            result: dict[str, Any] = {"started": started, "leagues": {}, "events": {}, "errors": [], "backlog": 0, "rebuilt": 0, "adopted": 0, "cleared": 0}
            try:
                if self.settings.offline or self.settings.demo:
                    return {**result, "finished": self._clock(), "skipped": "offline or demo mode"}
                await self._housekeeping(result)
                for code, season in self.tracked():
                    if self._stop or time.monotonic() > deadline:
                        result["backlog"] += 1
                        continue
                    await self._league_season(code, season, result, deadline)
                self._asking = None
                tables = [(code, int(season)) for code, _, season in (key.partition(":") for key, v in result["leagues"].items() if v.get("table"))]
                if tables:
                    self._got("understat", f"league table{'s' if len(tables) > 1 else ''} of {named(tables)}")
                await self._events(result)
                await self._running(result)
                result["finished"] = self._clock()
                return result
            finally:
                self.running, self._asking = False, None
                self.store.kv_set(STATE_KEY, {"last": {**result, "finished": result.get("finished", self._clock())}, "log": list(self._log)})

    async def _housekeeping(self, result: dict) -> None:
        """Adopt match pages the download cache holds but the store lacks, delete the downloads the store has, rebuild derived layers made by
        older code, and delete provisional pages of matches that never got a full-time read. While the event fetcher runs the download cache
        is its own: it stores what it reads and clears up after itself."""
        try:
            dropped = await asyncio.to_thread(self.wb.events.raw.drop_old_live, self._clock() - LIVE_KEEP)
            if dropped:
                self._note("info", f"deleted {dropped} half-time pages of matches that never got a full-time read")
            if not self._proc_alive():
                adopted = await asyncio.to_thread(R.import_soccerdata_cache, self.store, self.settings.data_dir)
                result["adopted"] = adopted["imported"]
                if adopted["imported"]:
                    self._note("info", f"adopted {adopted['imported']} event pages from the download cache")
                cleared = await asyncio.to_thread(R.reclaim, self.store, self.settings.data_dir, older_than=time.time() - COPY_KEEP)
                result["cleared"] = cleared["deleted"]
                if cleared["deleted"]:
                    self._note("info", f"deleted {cleared['deleted']} second cop{'y' if cleared['deleted'] == 1 else 'ies'} of stored matches ({cleared['bytes'] / 1e6:.0f} MB)")
            if await asyncio.to_thread(self.wb.events.pending_rebuild):
                rebuilt = await asyncio.to_thread(self.wb.events.ensure_current)
                result["rebuilt"] = rebuilt["rebuilt"]
                self._note("info", f"rebuilt derived event data for {rebuilt['rebuilt']} matches")
        except Exception as exc:  # pragma: no cover - defensive
            log.exception("housekeeping failed")
            result["errors"].append(f"housekeeping: {type(exc).__name__}")

    async def _league_season(self, code: str, season: int, result: dict, deadline: float) -> None:
        key = f"{code}:{season}"
        entry = result["leagues"].setdefault(key, {})
        if self._in_backoff(key):
            entry["state"] = "waiting"
            return
        down = result.get("source_down")
        if down and self._live_and_stored(key):
            # the source said it is down a moment ago in this cycle: asking it again for the next league only adds to its load
            self._refresh_failed(key, code, season, down, entry, result, note=False)
            return
        self._asking = f"league table of {pretty(code, season)}"
        before = self.store.meta("league", key)
        try:
            # with nothing stored the repository answers with a recent failure for a few minutes; the updater keeps its own, longer, count of those
            fetched = await self.wb.repo.league(code, season, refresh=self.store.meta("league", key) is None)
        except AppError as exc:
            if exc.status == 404:
                entry["state"] = "not available"  # the season does not exist yet (or never did): nothing to retry
                return
            self._fail(key, exc.message)
            entry["state"] = "failed"
            result["errors"].append(f"{pretty(code, season)}: {exc.message[:100]}")
            self._note("warn", f"{pretty(code, season)}: {exc.message[:100]}")
            return
        if fetched.meta.stale:
            # The table was due, the source was asked and did not give it: the stored one is served. That is a failure like any other. It
            # used to pass as "stale" with no problem counted, so the due moment stayed in the past and the updater woke every minute,
            # asked every league and every missing match page again (6,497 requests in four and a half hours while Understat was down),
            # spent the day's page limit on failures, and still reported "0 problems".
            reason = fetched.meta.error or "the refresh did not complete"
            if MAINTENANCE in reason:
                reason = result["source_down"] = MAINTENANCE
            self._refresh_failed(key, code, season, reason, entry, result)
            return
        entry["state"] = "ok"
        self._ok(key)
        after = self.store.meta("league", key)
        entry["table"] = after is not None and (before is None or after[0] != before[0])    # asked and answered; False: the stored one was not due yet
        ls = fetched.data
        try:
            allowed = self.budget.left("understat")
            if allowed <= 0 and self.wb.matchsync.pending(ls):
                entry.update({"fetched": 0, "failed": 0, "remaining": len(self.wb.matchsync.pending(ls)), "held": "today's limit reached"})
                return
            self._asking = f"match pages of {pretty(code, season)}"
            run = await self.wb.matchsync.run(ls, limit=allowed, stop=lambda: self._stop or time.monotonic() > deadline, pace=self.settings.page_pace)
            self.budget.spend("understat", run["fetched"] + run["failed"])
            entry.update({"fetched": run["fetched"], "failed": run["failed"], "remaining": run["remaining"]})
            if run["remaining"]:
                result["backlog"] += run["remaining"]
            if run["failed"]:
                result["errors"].append(f"{pretty(code, season)}: {run['failed']} match pages failed ({self.wb.matchsync.last_error or 'unknown'})")
            if run["fetched"]:
                self._got("understat", f"{run['fetched']} match page{'s' if run['fetched'] != 1 else ''} of {pretty(code, season)}")
        except Exception as exc:  # pragma: no cover - defensive
            log.exception("match pages for %s failed unexpectedly", pretty(code, season))
            result["errors"].append(f"{pretty(code, season)}: {type(exc).__name__}")
        if not self.settings.demo:
            self.wb.enricher.schedule_rosters([(code, season)])

    def _live_and_stored(self, key: str) -> bool:
        """A league season that is stored and not final: the only kind a cycle asks the source for again."""
        meta = self.store.meta("league", key)
        return meta is not None and not meta[2]

    def _refresh_failed(self, key: str, code: str, season: int, reason: str, entry: dict, result: dict, *, note: bool = True) -> None:
        """A due table could not be refreshed: keep what is stored, back off, say so once per cycle, and leave its match pages for later
        (they come from the same source)."""
        self._fail(key, reason)
        entry.update({"state": "failed", "error": reason[:200]})
        result["errors"].append(f"{pretty(code, season)}: {reason[:100]}")
        if note:
            self._note("warn", f"{pretty(code, season)}: {reason[:100]}" if reason != MAINTENANCE else f"{reason} League tables and match pages wait until it is back.")

    # ------------------------------------------------------------------ the event fetcher (a separate process)

    def _proc_alive(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def _events(self, result: dict) -> None:
        cap = self.events_capability()
        enabled = self.events_enabled()
        result["events"] = {"enabled": enabled, "available": cap["available"], "reason": cap.get("reason"), "running": self._proc_label if self._proc_alive() else None, "started": None}
        if not enabled or not cap["available"]:
            return
        if ledger.control(self.store).get("paused"):
            result["events"]["held"] = "paused"
            return
        now = self._clock()
        due, later = self.matchday(now)
        if self._proc_alive():
            if due and self._proc_kind in ("backfill", "list"):   # a match has finished: the catching-up run ends at its next match, then it is read
                ledger.set_control(self.store, stop_at=now)
                self._end_run_soon()
                result["events"]["held"] = "making way for a match that has finished"
            return
        if due:
            (code, season), targets = next(iter(due.items()))
            await self._start_events(code, season, None, result, targets=targets)
            return
        retry = self.store.kv_get(EVENT_RETRY_KEY) or []
        if retry:                                    # a person asked for these: no rest, no limit
            first = retry[0]
            self.store.kv_set(EVENT_RETRY_KEY, retry[1:])
            await self._start_events(first["league"], first["season"], None, result, games=[first["game"]])
            return
        if any(at - now < CLEARANCE for at, _why in later):
            result["events"]["held"] = "matches are being played: catching up waits"
            return
        if self._clock() - float(self.store.kv_get(EVENT_LAST_END) or 0) < EVENT_REST:
            result["events"]["held"] = "resting between runs"
            return
        allowed = self.budget.left("whoscored")
        if allowed <= 0:
            result["events"]["held"] = "today's limit reached"
            return
        for code, season, played, not_before in self._backfill():
            if not_before <= self._clock():
                await self._start_events(code, season, played, result, limit=min(EVENT_BATCH, allowed))
                return
        for code, season, not_before in self._lists():
            if not_before <= self._clock():
                await self._start_events(code, season, None, result, list_only=True)
                return

    # ------------------------------------------------------------------ matchday reads

    def _event_seasons(self):
        """``(league, season, its data)`` for this season of every event league whose fixtures are known."""
        season = current_season(self.wb.today)
        for code in self.prefs()["events"]["leagues"]:
            ls = self.wb.fill.cached(code, season)      # WhoScored's kickoffs where it has them: Understat's schedule freezes when Understat does
            if ls is not None:
                yield code, season, ls

    def todays_matches(self) -> dict:
        """How many matches of the event leagues are played today (local calendar day), and how many of them a favourite team plays."""
        today = date.fromtimestamp(self._clock())
        n = favourites = 0
        for code, _season, ls in self._event_seasons():
            for f in ls.fixtures:
                k = matchclock.kickoff(f)
                if k is None or date.fromtimestamp(k) != today:
                    continue
                n += 1
                favourites += self.wb.favourites.follows(code, f.home) or self.wb.favourites.follows(code, f.away)
        return {"matches": n, "favourites": favourites}

    def follow(self, league: str, season: int, fixture: int, until: float) -> bool:
        """Someone opened this match while it is being played: read it at half time too, until ``until`` (the end of its matchday window).
        Kept in the store, so a restart in the middle of the match keeps following it. True when it was not followed before."""
        now = self._clock()
        followed = {k: v for k, v in (self.store.kv_get(FOLLOWED_KEY) or {}).items() if v > now}
        key = f"{league}:{season}:{int(fixture)}"
        new = key not in followed
        followed[key] = max(until, followed.get(key, 0.0))
        self.store.kv_set(FOLLOWED_KEY, followed)
        if new:
            self.wake()
        return new

    def followed(self, league: str, season: int, fixture) -> str | None:
        """Why this fixture is followed (``favourite`` or ``opened``), or None."""
        if self.wb.favourites.follows(league, fixture.home) or self.wb.favourites.follows(league, fixture.away):
            return "favourite"
        until = (self.store.kv_get(FOLLOWED_KEY) or {}).get(f"{league}:{season}:{fixture.id}", 0.0)
        return "opened" if until > self._clock() else None

    @staticmethod
    def _half_time_wanted(note: dict) -> bool:
        """Whether a followed match still needs its half-time read: none yet, or the last one caught the end of the first half (the page
        said a first-half minute such as "45'" or "45+2'", not "HT") and the break may still be on."""
        if note.get("moment") == "ft":
            return False
        if note.get("moment") != "ht":
            return True
        minute = str(note.get("elapsed") or "").strip().rstrip("'\u2032\u2019").split("+")[0].strip()   # WhoScored writes "45'"
        first_half = minute.isdigit() and int(minute) <= 45
        return note.get("state") == "failed" or (note.get("state") == "live" and first_half)

    def matchday(self, now: float) -> tuple[dict[tuple[str, int], list[dict]], list[tuple[float, str]]]:
        """The matchday reads due now, by league season (half-time reads first), and when the next ones fall due (with why).

        Every match of the event leagues is read at its 90th minute of play (kickoff + 105 minutes), and again every three minutes while
        its page still says it is in play (every ten after two and a half hours), for up to four hours after kickoff. After a run that failed
        the next waits as any other does, but at most ``MATCHDAY_HOLD``. A followed match (a favourite team's,
        or one someone opened while it is being played) is also read during the half-time break."""
        due: dict[tuple[str, int], list[dict]] = {}
        later: list[tuple[float, str]] = []
        for code, season, ls in self._event_seasons():
            games: dict[int, dict] | None = None
            stored: set[int] = set()
            for f in ls.fixtures:
                k = matchclock.kickoff(f)
                if k is None or now >= k + FT_GIVE_UP or k > now + 2 * 86400:
                    continue
                note = ledger.matchday(self.store, code, season, f.id) or {}
                if note.get("state") == "final" or int(note.get("not_found", 0)) >= NOT_FOUND_TRIES:
                    continue
                if games is None:
                    games, stored = self.wb.fill.rows_by_fixture(ls), set(self.wb.events.match_ids(code, season))
                if f.id in games and games[f.id]["game"] in stored:      # the catching-up run read it after the whistle: it is here for good
                    continue
                target = {"fixture": f.id, "kickoff": f.dt, "home": f.home, "away": f.away, **({"game": games[f.id]["game"]} if f.id in games else {})}
                if now < k + matchclock.HT_READ_LAST and self._half_time_wanted(note) and self.followed(code, season, f):
                    at = k + matchclock.HT_READ if note.get("moment") != "ht" else float(note.get("at", 0)) + matchclock.HT_RETRY
                    if now < at:
                        later.append((at, f"half-time event data of {f.home} v {f.away}"))
                    else:
                        due.setdefault((code, season), []).insert(0, {**target, "moment": "ht"})
                    continue
                full_time = k + matchclock.FT_READ
                if now < full_time:
                    later.append((full_time, f"full-time event data of {f.home} v {f.away}"))
                    continue
                retry = ft_retry(k, now)
                if note.get("moment") == "ft" and now - float(note.get("at", 0)) < retry:
                    later.append((float(note["at"]) + retry, f"full-time event data of {f.home} v {f.away}, again"))
                    continue
                due.setdefault((code, season), []).append({**target, "moment": "ft"})
        for code, season in list(due):
            fail = self.store.kv_get(FAIL_PREFIX + f"events:{code}:{season}") or {}
            until = min(float(fail.get("next_try", 0)), float(fail.get("at", 0)) + MATCHDAY_HOLD)
            if until > now:                              # the site refused, or the browser would not start: not again at once
                del due[(code, season)]
                later.append((until, f"the matches of {pretty(code, season)} that have just finished, asked again after a problem"))
        first = sorted(due.items(), key=lambda item: not any(t["moment"] == "ht" for t in item[1]))   # the break is short: half time goes first
        return dict(first), later

    def _finished(self, ls) -> int:
        """How many matches of a league season are over: the ones its table lists as played, or, when that table is behind (its source
        is down or slow), the ones whose kickoff is more than four hours ago by the fixture list. Event data comes from another source
        and does not wait for the table: in November 2026 Understat was down for a month and listed 59 Premier League matches as played
        while WhoScored had 100, and the 41 in between were never asked for."""
        now = self._clock()
        by_clock = sum(1 for f in ls.fixtures if (k := matchclock.kickoff(f)) is not None and k + FT_GIVE_UP < now)
        return max(ls.n_played, by_clock, ls.n_played + len(self.wb.fill.results(ls)))

    def _list_wanted(self, code: str, season: int) -> bool:
        """Whether a season nothing is known of is WhoScored's to begin: this season always, an earlier one only when Understat, which has it in one
        request, cannot give it or is not asked for it."""
        return season == current_season(self.wb.today) or (code, season) not in self.tracked() or self._in_backoff(f"{code}:{season}")

    def _backfill(self) -> list[tuple[str, int, int, float]]:
        """League seasons with finished matches whose event data is still missing, in the order they are fetched:
        ``(league, season, finished matches, not before)``. ``not before`` is in the future for a season whose last run stored nothing (it waits
        for another match to finish, or ``EVENT_RECHECK``); one that got somewhere is carried on with at once.

        A league season neither source has given a fixture list for is in it too, with 0 finished matches: the run starts by reading
        WhoScored's list, which is all the app needs to know the season (see :mod:`app.workbench.fill`)."""
        prefs = self.prefs()["events"]
        now = current_season(self.wb.today)
        out = []
        for back in range(prefs["seasons_back"] + 1):
            for code in prefs["leagues"]:
                season = now - back
                key = f"events:{code}:{season}"
                if self._in_backoff(key):
                    continue
                played = self.wb.fill.cached(code, season)
                last = self._last_look(EVENT_RUN_PREFIX, f"{code}:{season}")
                if played is None:
                    if self._list_wanted(code, season):
                        out.append((code, season, 0, last.get("at", 0) + EVENT_RECHECK if last else 0.0))
                    continue
                stored = len(self.wb.events.match_ids(code, season))
                parked = sum(1 for e in ledger.failures(self.store, code, season).values() if ledger.waiting_for_person(e))
                finished = self._finished(played)
                if stored + parked >= finished:
                    continue
                same = bool(last) and last.get("played") == finished and stored <= last.get("stored", stored)
                out.append((code, season, finished, last.get("at", 0) + EVENT_RECHECK if same else 0.0))
        return out

    def _lists(self) -> list[tuple[str, int, float]]:
        """Leagues whose match list (fixtures, kickoffs, results) should be read on its own, as ``(league, season, not before)``: the ones
        chosen for it alone, and the ones with every match whose list has grown old while there was no match to fetch (it is how a fixture moved
        for television is noticed). A league WhoScored is off for is never in it, whatever Understat is doing: until December 2026 the lists of
        leagues nobody had chosen were read as soon as Understat stopped answering. The Data page says instead that they stand still."""
        prefs, season = self.prefs()["events"], current_season(self.wb.today)
        out = []
        for code in LEAGUES:
            key = f"{code}:{season}"
            if (code not in prefs["leagues"] and code not in prefs["results"]) or self._in_backoff(f"events:{key}"):
                continue
            last = float(self._last_look(LIST_RUN_PREFIX, key).get("at", 0))
            out.append((code, season, max(ML.stamp(self.store, code, season), last) + LIST_AGE))
        return out

    def _events_wake(self, now: float) -> list[tuple[float, str]]:
        """When the event fetcher next has something to do (nothing when it is off, unavailable, paused or already running: its end wakes
        the updater by itself)."""
        if not self.events_enabled() or ledger.control(self.store).get("paused"):
            return []
        due, later = self.matchday(now)
        if self._proc_alive():   # its end wakes the updater by itself; a match finishing meanwhile still does
            return later if self._proc_kind in ("backfill", "list") else []
        if due:
            return [(now, "matches that have just finished")]
        if later and not self.events_capability()["available"]:
            later = []
        if self.store.kv_get(EVENT_RETRY_KEY):
            return [(now, "the matches you asked to read again")]
        if not self.events_capability()["available"]:
            return later
        waiting = [not_before for *_rest, not_before in self._backfill()]
        lists = [not_before for *_rest, not_before in self._lists()]
        rested = float(self.store.kv_get(EVENT_LAST_END) or 0) + EVENT_REST
        found = list(later)
        if waiting and self.budget.left("whoscored") <= 0:
            found.append((next_midnight(now), "the daily limit you set is used up until then"))
        elif waiting:
            found.append((max(now, min(waiting), rested), "the missing matches"))
        if lists and self.budget.left("whoscored") > 0:
            found.append((max(now, min(lists), rested), "fixtures and results"))
        elif lists and not waiting:
            free = next_midnight(now)
            found.append((free, "the daily limit you set is used up until then") if min(lists) < free else (min(lists), "fixtures and results"))
        # held for a matchday read: that read wakes the updater, and its end wakes it again
        return [*later, *(x for x in found[len(later):] if not any(t - x[0] < CLEARANCE for t, _why in later))]

    async def _start_events(self, code: str, season: int, played: int | None, result: dict, *, limit: int = EVENT_BATCH, games: list[int] | None = None,
                            targets: list[dict] | None = None, list_only: bool = False) -> None:
        label = pretty(code, season)
        cmd = [sys.executable, "-m", "app.cli", "events", "sync", "--league", code, "--seasons", str(season), "--data-dir", str(self.settings.data_dir)]
        if targets:
            cmd += ["--targets", json.dumps(targets)]
        elif list_only:
            cmd += ["--list-only"]
        else:
            cmd += ["--game", ",".join(str(g) for g in games)] if games else ["--limit", str(limit), "--budget"]
            if not games and (code, season) in self._asked:
                cmd += ["--asked"]
        logs = self.settings.data_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        handle = None
        try:
            handle = await asyncio.to_thread(open, logs / f"events-{code}-{season}.log", "ab")  # the fetcher writes to it until it ends; _reap closes it
            self._proc = await self._spawn(*cmd, stdout=handle, stderr=handle, env={**os.environ, "PREM_DATA_DIR": str(self.settings.data_dir)})
        except Exception as exc:
            log.exception("could not start the event fetcher for %s", label)
            if handle is not None:
                handle.close()
            self._fail(f"events:{code}:{season}", f"{type(exc).__name__}: {exc}")
            result["errors"].append(f"could not start the event fetcher: {type(exc).__name__}")
            return
        self._proc_label, self._proc_key, self._proc_what = label, (code, season), ""
        self._proc_kind = "matchday" if targets else "retry" if games else "list" if list_only else "backfill"
        self._proc_had = self._stored(code, season)
        result["events"]["started"] = label
        if targets:
            self._proc_what = ", ".join(f"{t['home']} v {t['away']}" for t in targets[:3]) + (f" and {len(targets) - 3} more" if len(targets) > 3 else "")
        elif games:
            self._proc_what = f"{len(games)} match{'es' if len(games) > 1 else ''} again, as you asked"
        elif list_only:
            self.store.kv_set(LIST_RUN_PREFIX + f"{code}:{season}", {"at": self._clock()})
        else:
            self._asked.discard((code, season))
            self.store.kv_set(EVENT_RUN_PREFIX + f"{code}:{season}", {"played": played, "stored": self._proc_had[0], "at": self._clock()})
        reaper = asyncio.create_task(self._reap(self._proc, handle, f"{code}:{season}"))
        self._reapers.add(reaper)
        reaper.add_done_callback(self._reapers.discard)

    def _stored(self, code: str, season: int) -> tuple[int, int]:
        """(matches read in full, results in the match list) stored from WhoScored for this league season."""
        held = self.wb.events.match_list(code, season)
        return len(self.wb.events.match_ids(code, season)), sum(1 for r in held["rows"] if r["done"]) if held else 0

    def _note_run(self, key: str) -> None:
        """What a WhoScored run that has ended gave, in words: matches, results, or nothing new."""
        name, kind, what = self._named(key), self._proc_kind, self._proc_what
        code, _, season = key.partition(":")
        matches, results = (now - had for now, had in zip(self._stored(code, int(season)), self._proc_had, strict=True))
        if kind != "list" and matches > 0:
            self._got("whoscored", f"{matches} match{'es' if matches != 1 else ''} of {name}", more=f": {what}" if kind == "matchday" else "")
        elif kind == "matchday":
            self._note("info", f"looked at {what} ({name}) on WhoScored: not over yet")
        elif results > 0:
            self._got("whoscored", f"fixtures and results of {name}", more=f": {results} {'result' if results == 1 else 'results'}{' more' if self._proc_had[1] else ''}")
        elif kind == "list":
            self._note("info", f"looked at the fixtures and results of {name} on WhoScored: nothing new")
        else:
            self._note("info", f"looked for matches of {name} on WhoScored: nothing new")

    def doing(self) -> list[dict[str, Any]]:
        """What is being read at this moment, source by source: ``what`` for the Data page (it stands under the source's name), ``text`` where
        it stands alone, ``short`` for the top bar."""
        out: list[dict[str, Any]] = []
        if self._asking:
            out.append({"source": "understat", "what": self._asking, "text": f"Asking Understat for the {self._asking}", "short": "Understat"})
        if self._proc_alive() and self._proc_key is not None:
            (code, season), name = self._proc_key, self._proc_label
            league = LEAGUES[code].name if code in LEAGUES else code
            run = self.wb.events.status(code, season) or {}
            far = f" ({run.get('done') or 0} of {run['total']} done)" if run.get("running") and run.get("total") else ""
            what = {"list": f"fixtures and results of {name}", "backfill": f"missing matches of {name}"}
            kind = self._proc_kind or "backfill"
            this = what.get(kind) or f"{self._proc_what} ({name})"
            out.append({"source": "whoscored", "league": code, "season": season, "what": this + (far if kind == "backfill" else ""),
                        "text": f"Reading {'the ' if kind in what else ''}{this} from WhoScored" + (far if kind == "backfill" else ""), "short": f"{league} {'results' if kind == 'list' else 'matches'}"})
        if self._run_alive():
            out.append({"source": "sofascore", "what": f"running data of up to {RUNNING_BATCH} matches", "text": f"Reading up to {RUNNING_BATCH} matches' running data from Sofascore", "short": "running data"})
        return out

    @staticmethod
    def _named(key: str) -> str:
        """``La_liga:2026`` -> "La Liga 2026/27" (anything else is left as it is)."""
        code, _, season = key.partition(":")
        return pretty(code, int(season)) if season.isdigit() else key

    async def _reap(self, proc, handle, key: str) -> None:
        try:
            code = await proc.wait()
        finally:
            handle.close()
            self.store.kv_set(EVENT_LAST_END, self._clock())
        if code != 0:
            why = await asyncio.to_thread(last_error, self.settings.data_dir / "logs" / f"events-{key.replace(':', '-')}.log")
            self._fail(f"events:{key}", f"the fetcher exited with status {code}" + (f": {why}" if why else ""))
            self._note("warn", f"reading {self._named(key)} from WhoScored stopped with status {code}" + (f": {why}" if why else ""))
            # a run that failed found out nothing: only the wait after a failure holds the next one, not the hours after a look that gave nothing new
            self.store.kv_delete((LIST_RUN_PREFIX if self._proc_kind == "list" else EVENT_RUN_PREFIX) + key)
        else:
            self._ok(f"events:{key}")
            self._note_run(key)
        self.wake()  # look again at once: there may be more to fetch

    # ------------------------------------------------------------------ running data (Sofascore)

    def running_enabled(self) -> bool:
        return bool(self.prefs()["running"]["enabled"])

    def _run_alive(self) -> bool:
        return self._run_proc is not None and self._run_proc.returncode is None

    def _running_due(self, now: float) -> tuple[float, str] | None:
        """When the running-data reader may run next, and why that moment; None when it is off, unavailable or already running."""
        if not self.running_enabled() or self._run_alive() or not self.events_capability()["available"]:
            return None
        fail = self.store.kv_get(FAIL_PREFIX + "running")
        if fail and fail.get("next_try", 0) > now:
            return fail["next_try"], "running data: trying again after a problem"
        limit = self.wb.running.rs.limit()
        free = self.wb.running.rs.next_free(limit)
        if free is not None and free > now:
            return free, f"running data: this week's {limit} matches are read"
        last = self.store.kv_get(RUNNING_LAST) or {}
        rest = RUNNING_IDLE if not last.get("read") else RUNNING_REST if limit else RUNNING_CATCH_UP
        return max(now, float(last.get("at") or 0) + rest), "the newest matches" if limit else "the newest matches not read yet"

    def _running_wake(self, now: float) -> list[tuple[float, str]]:
        due = self._running_due(now)
        return [] if due is None else [due]

    async def _running(self, result: dict) -> None:
        """Start the running-data reader when it is due: a few matches, then a rest. How many a week is allowed, the reader looks up itself."""
        due = self._running_due(self._clock())
        result["running_data"] = {"enabled": self.running_enabled(), "reading": self._run_alive(), "started": False}
        if due is None or due[0] > self._clock():
            return
        cmd = [sys.executable, "-m", "app.cli", "running", "sync", "--batch", str(RUNNING_BATCH), "--data-dir", str(self.settings.data_dir)]
        logs = self.settings.data_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        handle = None
        try:
            handle = await asyncio.to_thread(open, logs / "running.log", "ab")
            self._run_proc = await self._spawn(*cmd, stdout=handle, stderr=handle, env={**os.environ, "PREM_DATA_DIR": str(self.settings.data_dir)})
        except Exception as exc:
            log.exception("could not start the running-data reader")
            if handle is not None:
                handle.close()
            self._fail_running(f"{type(exc).__name__}: {exc}")
            result["errors"].append(f"could not start the running-data reader: {type(exc).__name__}")
            return
        result["running_data"]["started"] = True
        reaper = asyncio.create_task(self._reap_running(self._run_proc, handle))
        self._reapers.add(reaper)
        reaper.add_done_callback(self._reapers.discard)

    async def _reap_running(self, proc, handle) -> None:
        try:
            code = await proc.wait()
        finally:
            handle.close()
        status = self.wb.running.rs.status()
        self.store.kv_set(RUNNING_LAST, {"at": self._clock(), "read": bool(status.get("done"))})
        if code != 0:
            why = status.get("last_error") or await asyncio.to_thread(last_error, self.settings.data_dir / "logs" / "running.log")
            self._fail_running(f"the running-data reader exited with status {code}" + (f": {why}" if why else ""))
            self._note("warn", "running data: " + (why or f"the reader exited with status {code}"))
        else:
            self._ok("running")
            done = int(status.get("done") or 0)
            if done:
                self._got("sofascore", f"running data of {done} match{'es' if done != 1 else ''}")
            else:
                self._note("info", "looked for running data on Sofascore: nothing new")
        self.wake()

    def _fail_running(self, error: str) -> None:
        previous = self.store.kv_get(FAIL_PREFIX + "running") or {"n": 0}
        n = previous["n"] + 1
        self.store.kv_set(FAIL_PREFIX + "running", {"n": n, "error": error[:200], "at": self._clock(),
                                                    "next_try": self._clock() + min(RUNNING_BACKOFF_MAX, RUNNING_BACKOFF * 2 ** (n - 1))})

    def run_running_now(self) -> dict:
        """Skip the ordinary rest, but keep the provider's cooldown and weekly allowance."""
        self.store.kv_set(RUNNING_LAST, {"at": 0, "read": False})
        self.wake()
        return self.running_state()

    def running_state(self) -> dict:
        now = self._clock()
        due = self._running_due(now)
        return {**self.wb.running.status(), "enabled": self.running_enabled(), "process": self._run_alive(),
                "next_at": due[0] if due else None, "next_reason": due[1] if due else None, "batch": RUNNING_BATCH,
                "failure": self.store.kv_get(FAIL_PREFIX + "running")}

    # ------------------------------------------------------------------ what a person can tell the event fetcher

    def pause_events(self, paused: bool) -> dict:
        """Pause (the run in progress ends at its next match, no new one starts until resumed) or resume."""
        control = ledger.set_control(self.store, paused=bool(paused))
        if paused:
            self._end_run_soon()
        self.wake()
        return control

    def stop_events(self) -> dict:
        """End the run in progress at its next match; the next one starts as usual (after the rest)."""
        control = ledger.set_control(self.store, stop_at=self._clock())
        self._end_run_soon()
        return control

    def _end_run_soon(self) -> None:
        """The fetcher stops by itself at its next match; if it has not after a minute (a page that hangs), end it."""
        proc = self._proc if self._proc_alive() else None
        if proc is None:
            return

        async def insist() -> None:
            try:
                await asyncio.wait_for(proc.wait(), STOP_GRACE)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    proc.terminate()

        task = asyncio.create_task(insist())
        self._reapers.add(task)
        task.add_done_callback(self._reapers.discard)

    def retry_event_match(self, league: str, season: int, game: int) -> list[dict]:
        """Read this match again as soon as the fetcher is free, whatever its record says."""
        ledger.set_skip(self.store, league, season, game, False)
        queue = [q for q in (self.store.kv_get(EVENT_RETRY_KEY) or []) if not (q["league"] == league and q["season"] == season and q["game"] == game)]
        queue.append({"league": league, "season": season, "game": int(game)})
        self.store.kv_set(EVENT_RETRY_KEY, queue)
        self.wake()
        return queue

    def skip_event_match(self, league: str, season: int, game: int, skip: bool) -> dict | None:
        return ledger.set_skip(self.store, league, season, game, skip)

    def plan(self) -> list[dict]:
        """For every league season the updater keeps: what is still to fetch from each source, and about how many days that takes at today's limits.
        Read from the store only (never the network)."""
        prefs = self.prefs()
        events_on = self.events_enabled()
        now = current_season(self.wb.today)
        limits = {s: self.budget.limit(s) for s in SETTABLE}
        out = []
        kept = self.tracked()
        chosen = [(code, now - back) for back in range(prefs["events"]["seasons_back"] + 1) for code in prefs["events"]["leagues"]] if events_on else []
        for code, season in dict.fromkeys([*kept, *chosen]):
            ls = self.wb.fill.cached(code, season)
            if ls is None:
                continue
            pages = len(self.wb.matchsync.pending(ls)) if (code, season) in kept else 0
            row = {"league": code, "season": season, "label": pretty(code, season), "pages_left": pages, "pages_days": _days(pages, limits["understat"])}
            if events_on and code in prefs["events"]["leagues"] and season >= now - prefs["events"]["seasons_back"]:
                book = ledger.failures(self.store, code, season)
                stored = len(self.wb.events.match_ids(code, season))
                parked = sum(1 for e in book.values() if ledger.waiting_for_person(e))
                finished = self._finished(ls)
                left = max(0, finished - stored - parked)
                row.update({"events_stored": stored, "events_played": finished, "events_left": left, "events_parked": parked, "events_days": _days(left, limits["whoscored"])})
            out.append(row)
        return out

    # ------------------------------------------------------------------ for the Data page

    def brief(self) -> dict:
        """A few fields for the top bar's status pill (cheap: no capability probing)."""
        last = (self.store.kv_get(STATE_KEY) or {}).get("last") or {}
        return {
            "enabled": bool(self.settings.auto and self.prefs()["enabled"]), "running": self.running, "next_at": self.next_at, "next_reason": self.next_reason,
            "finished": last.get("finished"), "errors": len(last.get("errors") or []), "backlog": last.get("backlog", 0),
            "events_running": self._proc_label if self._proc_alive() else None, "doing": next((d["short"] for d in self.doing()), None),
        }

    def state(self) -> dict:
        from app.sync.agenda import agenda

        saved = self.store.kv_get(STATE_KEY) or {}
        cap = self.events_capability()
        plan, running = self.plan(), self.running_state()
        return {
            "auto": self.settings.auto, "prefs": self.prefs(), "running": self.running, "next_at": self.next_at, "next_reason": self.next_reason,
            "last": saved.get("last"), "log": list(self._log) or saved.get("log", []),
            "events": {"capability": cap, "enabled": self.events_enabled(), "process": self._proc_label if self._proc_alive() else None,
                       "process_kind": self._proc_kind if self._proc_alive() else None,
                       "control": ledger.control(self.store), "retry": self.store.kv_get(EVENT_RETRY_KEY) or [],
                       "rest_until": float(self.store.kv_get(EVENT_LAST_END) or 0) + EVENT_REST},
            "running_data": running, "agenda": agenda(self, plan=plan, running=running),
            "budget": self.budget.summary(), "today": self.todays_matches(), "plan": plan,
            "failures": {k[len(FAIL_PREFIX):]: v for k, v in self.store.kv_prefix(FAIL_PREFIX).items() if v},
            "tracked": [{"league": c, "season": s} for c, s in self.tracked()],
        }
