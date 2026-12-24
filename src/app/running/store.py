"""Where running data lives: one record per Sofascore match, a log of reads for the weekly limit, and the last run's status.

A record keeps the match (Sofascore's id, kickoff, clubs, score) and one row per player who played (minutes and the running numbers
of :data:`app.running.sofa.FIELDS`). A match Sofascore has no tracking for is kept too, marked ``tracked: false``, so it is not read again.
"""

from __future__ import annotations

import time
from typing import Any, overload

from app.data.store import Store
from app.sync.budget import PREFS_KEY

from .sofa import has_running

KIND = "sofa_run"
VERSION = 1
WEEK = 7 * 86400.0
WEEKLY_LIMIT = 20            # matches read a week, unless every match was chosen on the Data page
READS = "running:reads"      # timestamps of every match read in the last week (successful or not)
STATUS = "running:status"
SEASON_IDS = "running:season:"


def key(league: str, season: int, event: int) -> str:
    return f"{league}:{season}:{int(event)}"


class RunningStore:
    def __init__(self, store: Store, *, clock=time.time) -> None:
        self.store, self.clock = store, clock

    # ------------------------------------------------------------------ matches

    def put(self, league: str, season: int, match: dict, rows: list[dict]) -> dict:
        body = {"v": VERSION, "league": league, "season": season, "event": int(match["event"]), "kickoff": match["kickoff"],
                "home": match["home"], "away": match["away"], "score": match.get("score"), "tracked": has_running(rows), "players": rows}
        self.store.put(KIND, key(league, season, match["event"]), body, source="sofascore")
        return body

    def has(self, league: str, season: int, event: int) -> bool:
        return self.store.meta(KIND, key(league, season, event)) is not None

    def matches(self, league: str, season: int) -> list[dict]:
        out = []
        for k, _at in self.store.keys_prefix(KIND, f"{league}:{season}:"):
            record = self.store.get(KIND, k)
            if record is not None:
                out.append(record.body)
        return sorted(out, key=lambda b: b["kickoff"])

    def count(self, league: str, season: int) -> tuple[int, int]:
        """(matches stored, of which with running numbers)."""
        bodies = self.matches(league, season)
        return len(bodies), sum(1 for b in bodies if b.get("tracked"))

    def version(self, league: str, season: int) -> tuple:
        keys = self.store.keys_prefix(KIND, f"{league}:{season}:")
        return (len(keys), max((at for _k, at in keys), default=0.0))

    # ------------------------------------------------------------------ the weekly limit

    def reads(self) -> list[float]:
        now = self.clock()
        return [t for t in self.store.kv_get(READS, []) or [] if now - t < WEEK]

    def limit(self) -> int | None:
        """The matches that may be read in a week. None, no such number, where every finished match of the season was chosen on the Data page:
        that is for whoever has Sofascore's consent to it, so everyone else keeps the number."""
        chosen = (self.store.kv_get(PREFS_KEY) or {}).get("running") or {}
        return None if chosen.get("every") else WEEKLY_LIMIT

    @overload
    def left(self, limit: int = ...) -> int: ...
    @overload
    def left(self, limit: int | None) -> int | None: ...
    def left(self, limit: int | None = WEEKLY_LIMIT) -> int | None:
        """How many more may be read now; None when there is no weekly number."""
        return None if limit is None else max(0, limit - len(self.reads()))

    def note_read(self) -> None:
        self.store.kv_set(READS, [*self.reads(), self.clock()])

    def next_free(self, limit: int | None = WEEKLY_LIMIT) -> float | None:
        """When the next read is allowed again, if the limit is used up now."""
        if limit is None:
            return None
        reads = sorted(self.reads())
        if len(reads) < limit:
            return None
        return reads[len(reads) - limit] + WEEK

    # ------------------------------------------------------------------ Sofascore's season ids and the run's status

    def season_id(self, league: str, season: int) -> int | None:
        return self.store.kv_get(f"{SEASON_IDS}{league}:{season}")

    def set_season_id(self, league: str, season: int, sid: int) -> None:
        self.store.kv_set(f"{SEASON_IDS}{league}:{season}", int(sid))

    def status(self) -> dict:
        return self.store.kv_get(STATUS, {}) or {}

    def set_status(self, **fields: Any) -> dict:
        state = {**self.status(), **fields}
        self.store.kv_set(STATUS, state)
        return state
