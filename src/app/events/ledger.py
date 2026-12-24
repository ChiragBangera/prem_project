"""The event fetcher's memory of matches it could not read, and the switches a person uses to steer it.

**Failed matches.** A match that fails is not tried again on every run (a page WhoScored cannot serve would otherwise cost a browser
visit each time, for ever). It is retried by itself a few times, half a day apart; after that it waits for a person, who can ask for it
again ("Retry now") or tell the fetcher to leave it alone ("Skip"). A match that is stored is forgotten here.

**Matchday reads.** A match read at half time or full time (see :func:`app.events.fetch.read_targets`) leaves a note under its Understat
fixture id: which WhoScored match it was, what the page said (``final`` or ``live``, the minute and the score) and when. The updater
decides from it what to read next; the match page shows it.

**Control.** ``paused`` stops new runs and the current one at the next match, and lasts until it is lifted (restarts included).
``stop_at`` ends the run in progress at the next match without pausing anything after it. The fetcher runs in its own process and
reads these from the store between matches, so stopping is clean on every system (a hard kill on Windows could lose the match in hand).
"""

from __future__ import annotations

from typing import Any

FAILED_PREFIX = "events:failed:"
MATCHDAY_PREFIX = "events:matchday:"
CONTROL_KEY = "events:control"
MAX_ATTEMPTS = 3                 # automatic tries before a match waits for a person
RETRY_AFTER = 12 * 3600.0        # seconds between automatic tries


def _key(league: str, season: int) -> str:
    return f"{FAILED_PREFIX}{league}:{season}"


def failures(store: Any, league: str, season: int) -> dict[int, dict]:
    return {int(k): v for k, v in (store.kv_get(_key(league, season)) or {}).items()}


def note_failure(store: Any, league: str, season: int, game: int, *, label: str, date: str | None, error: str, now: float, asked: bool = False) -> dict:
    """Remember a failed try. One a person ``asked`` for soon after the last does not count towards :data:`MAX_ATTEMPTS`: pressing the button
    a few times while the site is out must not park its matches."""
    book = store.kv_get(_key(league, season)) or {}
    entry = book.get(str(game)) or {"attempts": 0, "skip": False}
    tried = int(entry.get("attempts", 0))
    counts = not (asked and tried and now - float(entry.get("at", 0.0)) < RETRY_AFTER)
    entry.update(label=label, date=date, error=error[:200], at=now, attempts=tried + counts)
    book[str(game)] = entry
    store.kv_set(_key(league, season), book)
    return entry


def forget(store: Any, league: str, season: int, game: int) -> None:
    book = store.kv_get(_key(league, season)) or {}
    if book.pop(str(game), None) is not None:
        store.kv_set(_key(league, season), book) if book else store.kv_delete(_key(league, season))


def forgive(store: Any, league: str, season: int, game: int) -> None:
    """Take back the last failed try of a match: it failed with everything else (the connection, the site refusing), not by itself."""
    book = store.kv_get(_key(league, season)) or {}
    entry = book.get(str(game))
    if entry is None:
        return
    entry["attempts"] = int(entry.get("attempts", 0)) - 1
    if entry["attempts"] <= 0 and not entry.get("skip"):
        del book[str(game)]
    else:
        entry["at"] = 0.0     # due again at once: the wait is for a match that fails on its own
    store.kv_set(_key(league, season), book) if book else store.kv_delete(_key(league, season))


def set_skip(store: Any, league: str, season: int, game: int, skip: bool) -> dict | None:
    book = store.kv_get(_key(league, season)) or {}
    entry = book.get(str(game))
    if entry is None:
        return None
    entry["skip"] = bool(skip)
    if not skip:
        entry["attempts"] = 0            # un-skipping is a fresh start
    store.kv_set(_key(league, season), book)
    return entry


def due(entry: dict | None, now: float, *, asked: bool = False) -> bool:
    """Whether the fetcher may try this match again by itself; ``asked`` (by a person, for all that is missing) does not wait out the hours."""
    if entry is None:
        return True
    if entry.get("skip"):
        return False
    return int(entry.get("attempts", 0)) < MAX_ATTEMPTS and (asked or now - float(entry.get("at", 0.0)) >= RETRY_AFTER)


def waiting_for_person(entry: dict) -> bool:
    return bool(entry.get("skip")) or int(entry.get("attempts", 0)) >= MAX_ATTEMPTS


def control(store: Any) -> dict:
    return {"paused": False, "stop_at": 0.0, **(store.kv_get(CONTROL_KEY) or {})}


def set_control(store: Any, **fields) -> dict:
    merged = {**control(store), **fields}
    store.kv_set(CONTROL_KEY, merged)
    return merged


def stop_reason(store: Any, run_started: float) -> str | None:
    """Why the run that started at ``run_started`` must end now, or None."""
    c = control(store)
    if c.get("paused"):
        return "paused"
    if float(c.get("stop_at") or 0) >= run_started:
        return "stopped"
    return None


# ------------------------------------------------------------------ matchday reads


def _matchday_key(league: str, season: int, fixture: int) -> str:
    return f"{MATCHDAY_PREFIX}{league}:{season}:{int(fixture)}"


def matchday(store: Any, league: str, season: int, fixture: int) -> dict | None:
    """What the last half-time or full-time read of this fixture found, or None."""
    return store.kv_get(_matchday_key(league, season, fixture))


def note_matchday(store: Any, league: str, season: int, fixture: int, **fields) -> dict:
    entry = {**(matchday(store, league, season, fixture) or {}), **fields}
    store.kv_set(_matchday_key(league, season, fixture), entry)
    return entry
