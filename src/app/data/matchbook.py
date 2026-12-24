"""Every stored match page of a league season, read from this computer, never from the network.

Understat's league page lists fixtures and per-player *totals*. The match pages hold what the totals hide: each shot with
its position, type and situation, who scored and who assisted, who started, and for how many minutes in which position. A
``MatchBook`` loads the pages that are stored for a season and says how complete that set is, so everything built from it
can be honest about coverage (a statistic built from 60% of the matches is left blank rather than shown as if it were whole).
"""

from __future__ import annotations

import threading

from .models import Fixture, LeagueSeason, MatchPage
from .repository import Repository

TWICE_KEY = "matches:twice"


class MatchBook:
    def __init__(self, repo: Repository):
        self.repo = repo
        self._lock = threading.Lock()
        self._memo: dict[tuple[str, int], tuple[tuple, dict[int, MatchPage]]] = {}
        self._looked = threading.Lock()
        self._seen: dict[str, float] = {}          # match page -> the reading of it that was looked at for repeats
        self._twice: set[int] | None = None
        self._upto = 0.0

    def _version(self, ls: LeagueSeason) -> tuple:
        stamps = []
        for f in ls.fixtures:
            if f.played:
                status = self.repo.match_status(f.id)
                if status is not None:
                    stamps.append((f.id, status[0]))
        return (len(stamps), max((t for _i, t in stamps), default=0.0))

    def pages(self, ls: LeagueSeason) -> dict[int, MatchPage]:
        """Fixture id -> the stored match page, for the fixtures Understat has as played that have one. Blocking: call it from a worker thread."""
        ls = ls.base or ls
        key = (ls.league, ls.season)
        version = self._version(ls)
        with self._lock:
            hit = self._memo.get(key)
            if hit is not None and hit[0] == version:
                return hit[1]
        pages: dict[int, MatchPage] = {}
        for fixture in ls.fixtures:
            if fixture.played:
                page = self.repo.cached_match(fixture.id)
                if page is not None:
                    pages[fixture.id] = page
        with self._lock:
            self._memo[key] = (version, pages)
        return pages

    def coverage(self, ls: LeagueSeason, pages: dict[int, MatchPage] | None = None) -> tuple[int, int]:
        """``(played fixtures with a page, played fixtures)``."""
        ls = ls.base or ls
        pages = self.pages(ls) if pages is None else pages
        return len(pages), sum(1 for f in ls.fixtures if f.played)

    def complete(self, ls: LeagueSeason, pages: dict[int, MatchPage] | None = None, *, threshold: float = 0.98) -> bool:
        """Whether enough of the season's matches are stored for season-long aggregates to be trusted."""
        have, total = self.coverage(ls, pages)
        return total > 0 and have / total >= threshold

    def fixtures_with_pages(self, ls: LeagueSeason) -> list[tuple[Fixture, MatchPage]]:
        pages = self.pages(ls)
        return [(f, pages[f.id]) for f in ls.fixtures if f.id in pages]

    def twice(self) -> set[int]:
        """The stored matches Understat has published twice (see :mod:`app.data.repeats`). Each page is looked at once, however often this is
        asked: what was found is kept in the store, with how far the look got. Blocking."""
        store = self.repo.store
        with self._looked:
            found = self._twice
            if found is None:
                saved = store.kv_get(TWICE_KEY) or {}
                found = self._twice = {int(i) for i in saved.get("matches", [])}
                self._upto = float(saved.get("upto", 0.0))
            fresh = [(key, at) for key, at, _complete in store.keys("match") if at >= self._upto and self._seen.get(key) != at]
            if not fresh:
                return set(found)
            for key, at in fresh:
                page = self.repo.cached_match(int(key))
                (found.add if page is not None and page.repeated else found.discard)(int(key))
                self._seen[key] = at
            self._upto = max(at for _key, at in fresh)
            self._seen = {key: at for key, at in self._seen.items() if at >= self._upto}      # older ones are behind the mark
            store.kv_set(TWICE_KEY, {"matches": sorted(found), "upto": self._upto})
            return set(found)
