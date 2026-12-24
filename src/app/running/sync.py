"""One run of reading running data: the newest finished matches not stored yet, within the weekly limit if there is one, slowly.

Run by ``prem running sync`` (the background updater starts that as a separate process, as it does for event data). Newest matches come
first, so each week's round arrives before any older match; whatever is left of the week's allowance then goes back through the season. Without
a weekly limit (every match was chosen on the Data page) it goes back run by run until none is missing, just as slowly.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable

from . import sofa
from .store import WEEKLY_LIMIT, RunningStore

MAX_PAGES = 15        # pages of the match list looked through per league in one run (30 matches each)
RUN_MOST = 20         # matches in one run that was not given a number of its own
MAX_FAILURES = 3      # matches in a row that fail before the run stops (the site or the connection, not the matches)


def sync(
    rs: RunningStore, leagues: list[str], season: int, *, reader: sofa.Reader | None = None, browser: str | None = None, headless: bool = True,
    limit: int | None = WEEKLY_LIMIT, batch: int | None = None, pause: float = sofa.PAUSE, sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = print, stop: Callable[[], str | None] | None = None,
) -> dict:
    """Read up to the week's allowance of finished matches the store lacks (and at most ``batch`` of them in this run). ``limit=None``: no
    weekly number, so a run stops at ``batch``, or at RUN_MOST where none is given. Returns the run's status (also kept in the store)."""
    leagues = [lg for lg in leagues if lg in sofa.TOURNAMENTS]
    left = rs.left(limit)
    allowance = min((n for n in (left, batch) if n is not None), default=RUN_MOST)
    rs.set_status(running=True, started=time.time(), finished=None, done=0, failed=0, total=0, last_error=None, http_status=None,
                  stopped=None, season=season, leagues=leagues)
    done = failed = 0
    if left == 0:
        when = rs.next_free(limit)
        log(f"This week's {limit} matches are read already" + (f"; the next one is allowed at {time.strftime('%a %H:%M', time.localtime(when))}." if when else "."))
        return rs.set_status(running=False, finished=time.time(), stopped="the weekly limit is reached")

    def wait() -> None:
        sleep(pause * (1.0 + random.random()))   # several seconds, never ticking like a machine

    own = reader is None
    try:
        if own:
            reader = sofa.Reader(browser, headless=headless, sleep=sleep).__enter__()
        assert reader is not None
        todo: list[tuple[str, dict]] = []
        for league in leagues:
            sid = rs.season_id(league, season)
            if sid is None:
                wait()
                sid = reader.season_id(league, season)
                if sid is None:
                    log(f"{league}: Sofascore has no {sofa.season_label(season)} season.")
                    continue
                rs.set_season_id(league, season, sid)
            found: list[dict] = []
            for page in range(MAX_PAGES):
                wait()
                rows, older = reader.finished(league, sid, page=page)
                found += [r for r in rows if not rs.has(league, season, r["event"])]
                if len(found) >= allowance or not older:
                    break
            log(f"{league}: {len(found)} finished match{'es' if len(found) != 1 else ''} without running data stored")
            todo += [(league, r) for r in found]
        todo.sort(key=lambda item: -item[1]["kickoff"])
        todo = todo[:allowance]
        rs.set_status(total=len(todo))
        streak = 0
        for i, (league, match) in enumerate(todo, start=1):
            reason = stop() if stop is not None else None
            if reason is None and rs.left(limit) == 0:
                reason = "the weekly limit is reached"
            if reason is not None:
                log(f"Stopping before match {i} of {len(todo)}: {reason}.")
                rs.set_status(stopped=reason)
                break
            label = f"{match['home']} v {match['away']}"
            wait()
            rs.note_read()
            try:
                rows = reader.lineups(match["event"])
                body = rs.put(league, season, match, rows)
                done, streak = done + 1, 0
                log(f"  [{i}/{len(todo)}] {league} {label}: " + ("stored" if body["tracked"] else "stored (Sofascore has no running data for it)"))
            except sofa.SofaUnavailable as exc:
                failed, streak = failed + 1, streak + 1
                rs.set_status(last_error=f"{label}: {str(exc)[:160]}", http_status=exc.status)
                log(f"  [{i}/{len(todo)}] {league} {label}: FAILED ({str(exc)[:100]})")
                if exc.status in {401, 403, 429}:
                    rs.set_status(stopped="Sofascore refused or rate-limited the request")
                    break
                if streak >= MAX_FAILURES:
                    rs.set_status(stopped=f"{MAX_FAILURES} matches in a row failed")
                    log(f"Stopping: {MAX_FAILURES} matches in a row failed. Sofascore may not be answering; it is tried again later.")
                    break
            rs.set_status(done=done, failed=failed)
    except sofa.SofaUnavailable as exc:
        rs.set_status(last_error=str(exc)[:200], http_status=exc.status)
        log(f"Could not read Sofascore: {exc}")
    finally:
        if own and reader is not None:
            reader.__exit__(None, None, None)
    return rs.set_status(running=False, finished=time.time(), done=done, failed=failed, requests=getattr(reader, "requests", 0))
