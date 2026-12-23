"""Typed, cached access to football data.

Everything above this layer (analytics, insights, API) asks the repository for
``LeagueSeason`` / ``PlayerPage`` / ``MatchPage`` objects and never talks to the
network or the cache directly. The repository:

* serves fresh cache hits instantly, from memory when possible;
* fetches misses and expired entries through the provider, once (concurrent
  requests for the same thing share a single upstream call);
* falls back to stale data - clearly flagged - when a refresh fails or is slow,
  instead of failing the whole page;
* never expires payloads that can no longer change (finished seasons, played
  matches);
* refuses the network entirely in offline mode.
"""

from __future__ import annotations

import asyncio
import functools
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, UTC
from typing import Any, Generic, Protocol, TypeVar
from collections.abc import Awaitable, Callable

from app.config import Settings
from app.errors import AppError, DataUnavailable, NotFound, UpstreamError
from app.leagues import current_season

from . import matchclock
from .models import LeagueSeason, MatchPage, PlayerPage, TeamPage
from .normalize import (
    normalize_league,
    normalize_match_page,
    normalize_player_page,
    normalize_team_page,
)
from .store import Record, Store

T = TypeVar("T")
FOREVER = float("inf")
REFRESH_WAIT = 8.0  # how long a request waits on a refresh before serving stale data
REFRESH_HOLD = 240.0  # after a refresh failed, the stored copy is served this long without asking again (under the updater's shortest back-off)


class Provider(Protocol):
    source: str

    async def league(self, league: str, season: int) -> dict: ...
    async def team(self, team: str, season: int) -> dict: ...
    async def player(self, player_id: int) -> dict: ...
    async def match(self, match_id: int) -> dict: ...
    async def search_players(self, query: str) -> list[dict]: ...
    async def close(self) -> None: ...


@dataclass(slots=True)
class Meta:
    source: str  # understat | demo
    fetched_at: float | None
    stale: bool = False
    error: str | None = None
    complete: bool = False

    def to_dict(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        return {
            "source": self.source,
            "fetched_at": _iso(self.fetched_at),
            "age_seconds": None if self.fetched_at is None else max(0, round(now - self.fetched_at)),
            "stale": self.stale,
            "error": self.error,
            "complete": self.complete,
        }


@dataclass(slots=True)
class Fetched(Generic[T]):
    data: T
    meta: Meta


def _iso(stamp: float | None) -> str | None:
    if stamp is None:
        return None
    return datetime.fromtimestamp(stamp, tz=UTC).isoformat(timespec="seconds")


@dataclass(slots=True)
class _Entry:
    fetched_at: float
    complete: bool
    source: str
    value: Any


class Repository:
    def __init__(
        self,
        store: Store,
        provider: Provider,
        settings: Settings,
        *,
        clock: Callable[[], float] = time.time,
        memory_budget: int = 400,
    ):
        self.store = store
        self.provider = provider
        self.settings = settings
        self._clock = clock
        self._mem: OrderedDict[tuple[str, str], _Entry] = OrderedDict()
        self._weights: dict[tuple[str, str], int] = {}
        self._budget = memory_budget
        self._inflight: dict[tuple[str, str], asyncio.Task] = {}
        self._held: dict[tuple[str, str], tuple[float, str, AppError | None]] = {}   # a read that failed: (ask again after, why, the error when nothing is stored)
        self.epochs: dict[str, int] = {}  # kind -> how many payloads of that kind were stored since start (a cheap "something changed" token)

    # ------------------------------------------------------------------ public API

    async def league(
        self, league: str, season: int, *, refresh: bool = False, force: bool = False
    ) -> Fetched[LeagueSeason]:
        return await self._load(
            "league",
            f"{league}:{season}",
            fetch=lambda: self.provider.league(league, season),
            parse=lambda raw: normalize_league(raw, league, season),
            is_complete=lambda ls: self._league_complete(ls),
            ttl=lambda ls, complete, at: self._league_ttl(ls, complete, at),
            refresh=refresh,
            force=force,
            weight=10,
        )

    async def player(
        self, player_id: int, *, refresh: bool = False, force: bool = False
    ) -> Fetched[PlayerPage]:
        return await self._load(
            "player",
            str(int(player_id)),
            fetch=lambda: self.provider.player(int(player_id)),
            parse=lambda raw: normalize_player_page(raw, int(player_id)),
            is_complete=lambda page: False,
            ttl=lambda page, complete, at: self._player_ttl(page),
            refresh=refresh,
            force=force,
            weight=1,
        )

    async def match(
        self, match_id: int, *, final: bool = True, expect_shots: bool = False, refresh: bool = False, force: bool = False
    ) -> Fetched[MatchPage]:
        """One match's shots and line-ups.

        ``final`` says the match is old enough for Understat to have settled its numbers; only then is the page kept for good.
        ``expect_shots`` says the match was a real one with chances (it has an xG), so a page with no shots yet is a page that is
        not ready, and is asked for again instead of being frozen empty.
        """
        return await self._load(
            "match",
            str(int(match_id)),
            fetch=lambda: self.provider.match(int(match_id)),
            parse=lambda raw: normalize_match_page(raw, int(match_id)),
            is_complete=lambda page: final and (not expect_shots or any(page.shots.values())),
            ttl=lambda page, complete, at: FOREVER if complete else self.settings.ttl_match_open,
            refresh=refresh,
            force=force,
            weight=1,
        )

    def cached_match(self, match_id: int) -> MatchPage | None:
        """The parsed match page if it is on this computer, however old. Never touches the network; blocks, so call it from a thread."""
        key = str(int(match_id))
        entry = self._mem.get(("match", key))
        if entry is not None:
            return entry.value
        record = self.store.get("match", key)
        if record is None:
            return None
        try:
            return normalize_match_page(record.body, int(match_id))
        except (ValueError, TypeError, KeyError):
            return None

    def match_status(self, match_id: int) -> tuple[float, bool] | None:
        """``(fetched_at, complete)`` of a stored match page, or None. One small query."""
        meta = self.store.meta("match", str(int(match_id)))
        return None if meta is None else (meta[0], meta[2])

    async def team_page(
        self, team: str, season: int, *, refresh: bool = False, force: bool = False
    ) -> Fetched[TeamPage]:
        return await self._load(
            "team",
            f"{team}:{season}",
            fetch=lambda: self.provider.team(team, season),
            parse=lambda raw: normalize_team_page(raw, team, season),
            is_complete=lambda page: season < current_season(),
            ttl=lambda page, complete, at: FOREVER if complete else self.settings.ttl_team_live,
            refresh=refresh,
            force=force,
            weight=2,
        )

    async def search_remote(self, query: str) -> list[dict]:
        if self.settings.offline:
            return []
        try:
            return await self.provider.search_players(query)
        except AppError:
            return []

    # ------------------------------------------------------------------ inspection

    def cached_league(self, league: str, season: int) -> LeagueSeason | None:
        """The parsed league season if it is on this computer, however old. Never touches the network, and blocks: call it from a thread."""
        key = f"{league}:{season}"
        entry = self._mem.get(("league", key))  # a plain read: this runs on worker threads, so it must not reorder the cache
        if entry is not None:
            return entry.value
        record = self.store.get("league", key)
        if record is None:
            return None
        try:
            return normalize_league(record.body, league, season)
        except (ValueError, TypeError, KeyError):
            return None  # an unreadable cache row is a miss

    def cached_leagues(self) -> list[dict]:
        """League-seasons present in the local cache (used for search and the Data page)."""
        out = []
        for key, fetched_at, complete in self.store.keys("league"):
            league, _, season = key.partition(":")
            out.append({"league": league, "season": int(season), "fetched_at": fetched_at, "complete": complete})
        return out

    def version(self, kind: str, key: str) -> float:
        """Monotonic-ish token: changes whenever the cached payload is replaced."""
        entry = self._mem.get((kind, key))
        if entry is not None:
            return entry.fetched_at
        meta = self.store.meta(kind, key)
        return meta[0] if meta else 0.0

    def invalidate(self, kind: str | None = None) -> None:
        if kind is None:
            self._mem.clear()
            self._weights.clear()
            return
        for key in [k for k in self._mem if k[0] == kind]:
            self._mem.pop(key, None)
            self._weights.pop(key, None)

    async def close(self) -> None:
        pending = [t for t in self._inflight.values() if not t.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        await self.provider.close()

    # ------------------------------------------------------------------ freshness policy

    def _league_complete(self, ls: LeagueSeason) -> bool:
        return bool(ls.fixtures) and not ls.upcoming

    def _league_ttl(self, ls: LeagueSeason, complete: bool, fetched_at: float) -> float:
        """Fresh until the match clock says something can have changed: a match's full time, a result still to come, xG settling."""
        due = matchclock.league_due(ls.fixtures, fetched_at, complete=complete)
        return FOREVER if due is None else max(0.0, due.at - fetched_at)

    def league_due(self, league: str, season: int) -> matchclock.Due | None:
        """When the stored table of a league season is next worth reading, and why; None when it is final or not stored."""
        meta = self.store.meta("league", f"{league}:{season}")
        ls = self.cached_league(league, season) if meta is not None else None
        if meta is None or ls is None:
            return None
        fetched_at, _source, complete = meta
        return matchclock.league_due(ls.fixtures, fetched_at, complete=complete or self._league_complete(ls))

    def _player_ttl(self, page: PlayerPage) -> float:
        if page.shots and page.shots[-1].season >= current_season():
            return float(self.settings.ttl_player_live)
        return float(self.settings.ttl_player_live * 30)

    # ------------------------------------------------------------------ core loader

    async def _load(
        self,
        kind: str,
        key: str,
        *,
        fetch: Callable[[], Awaitable[dict]],
        parse: Callable[[dict], T],
        is_complete: Callable[[T], bool],
        ttl: Callable[[T, bool, float], float],
        refresh: bool,
        force: bool = False,
        weight: int,
    ) -> Fetched[T]:
        entry = self._recall(kind, key)
        if entry is None:
            record = await asyncio.to_thread(self.store.get, kind, key)
            if record is not None:
                entry = await self._entry_from_record(record, parse, is_complete)
                if entry is not None:
                    self._remember(kind, key, entry, weight)

        if entry is not None and not refresh and self._is_fresh(entry, ttl):
            return Fetched(entry.value, Meta(entry.source, entry.fetched_at, complete=entry.complete))
        if entry is not None and refresh and entry.complete and not force:
            return Fetched(entry.value, Meta(entry.source, entry.fetched_at, complete=True))

        if self.settings.offline:
            if entry is not None:
                return Fetched(
                    entry.value,
                    Meta(entry.source, entry.fetched_at, stale=True, error="Offline mode: serving cached data."),
                )
            raise DataUnavailable(
                f"No cached {kind} data for {key} and offline mode is on.",
                hint="Turn offline mode off, or run `prem sync` while online.",
            )

        # A refresh of this failed a moment ago: every page that needs the table would ask the source again (and wait for it) while it is
        # down. One open Briefing made about 130 requests that way. The stored copy is served with the same reason until the hold ends.
        # With nothing stored the same error comes back at once, instead of after another request.
        held = self._held.get((kind, key))
        if held is not None and not force and not (entry is None and refresh):
            if self._clock() < held[0]:
                if entry is None and held[2] is not None:
                    raise held[2]
                if entry is not None:
                    return Fetched(entry.value, Meta(entry.source, entry.fetched_at, stale=True, error=held[1]))
            else:
                del self._held[(kind, key)]

        task = self._inflight.get((kind, key))
        if task is None:
            task = asyncio.create_task(self._fetch_and_store(kind, key, fetch, parse, is_complete, weight))
            self._inflight[(kind, key)] = task
            task.add_done_callback(functools.partial(self._finish, (kind, key)))

        try:
            if entry is not None:
                new_entry = await asyncio.wait_for(asyncio.shield(task), timeout=REFRESH_WAIT)
            else:
                new_entry = await asyncio.shield(task)
        except (TimeoutError, AppError, ValueError) as exc:
            if entry is not None:
                reason = "Refresh is taking too long; showing cached data." if isinstance(exc, asyncio.TimeoutError) else str(exc)
                if not isinstance(exc, asyncio.TimeoutError):   # a slow refresh is still running and may yet land: only a failed one is held
                    self._held[(kind, key)] = (self._clock() + REFRESH_HOLD, reason, None)
                return Fetched(entry.value, Meta(entry.source, entry.fetched_at, stale=True, error=reason))
            if isinstance(exc, AppError):
                told = self._translate(exc, kind, key)
                if kind == "league" and not isinstance(told, NotFound):    # a season's table is asked for by every page; anything else only by its own
                    self._held[(kind, key)] = (self._clock() + REFRESH_HOLD, told.message, told)
                raise told from exc
            raise UpstreamError(f"Could not read the {kind} data for {key}: {exc}") from exc
        return Fetched(new_entry.value, Meta(new_entry.source, new_entry.fetched_at, complete=new_entry.complete))

    def release_holds(self) -> None:
        """Forget which refreshes failed a moment ago, so the next read asks the source again (someone pressed "Update now")."""
        self._held.clear()

    def _finish(self, key: tuple[str, str], task: asyncio.Task) -> None:
        self._inflight.pop(key, None)
        if not task.cancelled():
            task.exception()  # mark retrieved; waiters already saw it

    async def _fetch_and_store(self, kind, key, fetch, parse, is_complete, weight) -> _Entry:
        raw = await fetch()
        value = parse(raw)
        complete = bool(is_complete(value))
        source = getattr(self.provider, "source", "understat")
        stamp = await asyncio.to_thread(
            self.store.put, kind, key, raw, source=source, complete=complete, fetched_at=self._clock()
        )
        entry = _Entry(stamp, complete, source, value)
        self._remember(kind, key, entry, weight)
        self.epochs[kind] = self.epochs.get(kind, 0) + 1
        return entry

    async def _entry_from_record(self, record: Record, parse, is_complete) -> _Entry | None:
        try:
            value = await asyncio.to_thread(parse, record.body)
        except (ValueError, TypeError, KeyError):
            return None  # unreadable cache row: treat as a miss
        return _Entry(record.fetched_at, record.complete or bool(is_complete(value)), record.source, value)

    def _is_fresh(self, entry: _Entry, ttl: Callable[[Any, bool, float], float]) -> bool:
        limit = ttl(entry.value, entry.complete, entry.fetched_at)
        return limit == FOREVER or (self._clock() - entry.fetched_at) < limit

    def _translate(self, exc: AppError, kind: str, key: str) -> AppError:
        if isinstance(exc, UpstreamError) and exc.upstream_status == 404:
            return NotFound(f"Understat has no {kind} '{key}'.", hint=exc.hint)
        return exc

    # ------------------------------------------------------------------ memory cache

    def _recall(self, kind: str, key: str) -> _Entry | None:
        entry = self._mem.get((kind, key))
        if entry is not None:
            self._mem.move_to_end((kind, key))
        return entry

    def _remember(self, kind: str, key: str, entry: _Entry, weight: int) -> None:
        self._mem[(kind, key)] = entry
        self._mem.move_to_end((kind, key))
        self._weights[(kind, key)] = weight
        while sum(self._weights[k] for k in self._mem) > self._budget and len(self._mem) > 1:
            oldest, _ = next(iter(self._mem.items()))
            self._mem.pop(oldest)
            self._weights.pop(oldest, None)
