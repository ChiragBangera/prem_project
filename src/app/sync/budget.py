"""How much the background updater has read from each source today, and a daily limit for whoever wants one.

There is no limit unless a person sets one. Until December 2026 there was (300 Understat pages and 40 WhoScored matches a day), and it kept a
new install from filling its season for days, when what keeps a public website willing to answer is not the day's total but the pace: one page
at a time, with a pause before the next. The pace is the fetchers' own (see :mod:`app.events.fetch` and the Understat client) and has no switch.

Counts are kept per local calendar day in the store (shared with the separate event-fetcher process), and days older than a week are
dropped as new ones are written. Pages a person opens are counted and never held back.
"""

from __future__ import annotations

import time
from datetime import date, timedelta
from collections.abc import Callable
from typing import Any

SOURCE_NAMES = {"understat": "Understat", "whoscored": "WhoScored", "sofascore": "Sofascore"}    # as a person reads them

PREFS_KEY = "autosync:prefs"  # what a person chose on the Data page (see app.sync.autosync.DEFAULT_PREFS)
PREFIX = "budget:"
# Understat match pages, WhoScored matches caught up on (about 15 s of browsing each), and WhoScored matches read at half time or full
# time on the day they are played.
SOURCES = ("understat", "whoscored", "matchday")
SETTABLE = ("understat", "whoscored")
CEILINGS = {"understat": 5000, "whoscored": 400}
UNLIMITED = 1_000_000_000    # what is "left" without a limit: a number, so callers can compare and take the smaller of two
KEEP_DAYS = 7


def chosen_limits(saved: dict | None) -> dict[str, int | None]:
    """The daily limits a person set, from the saved preferences; None where there is none.

    Preferences saved before limits became optional hold the old defaults, written there with whatever else was changed: they were never
    anyone's choice, so they do not count (``limits_set`` marks the ones that are)."""
    held = (saved or {}).get("limits") or {}
    if not (saved or {}).get("limits_set"):
        held = {}
    return {s: None if held.get(s) is None else max(0, min(int(held[s]), CEILINGS[s])) for s in SETTABLE}


class Budget:
    def __init__(self, store: Any, limits: Callable[[], dict] | None = None, *, clock: Callable[[], float] = time.time):
        self.store = store
        self._limits = limits or (lambda: {})
        self._clock = clock

    def day(self) -> str:
        return date.fromtimestamp(self._clock()).isoformat()

    def _key(self, source: str, day: str | None = None) -> str:
        return f"{PREFIX}{source}:{day or self.day()}"

    def limit(self, source: str) -> int | None:
        """Today's limit, or None when nobody set one."""
        value = (self._limits() or {}).get(source)
        return None if value is None else max(0, min(int(value), CEILINGS.get(source, UNLIMITED)))

    def used(self, source: str) -> int:
        return int((self.store.kv_get(self._key(source)) or {}).get("n", 0))

    def left(self, source: str) -> int:
        limit = self.limit(source)
        return UNLIMITED if limit is None else max(0, limit - self.used(source))

    def spend(self, source: str, n: int = 1) -> int:
        if n <= 0:
            return self.used(source)
        total = self.used(source) + n
        self.store.kv_set(self._key(source), {"n": total, "at": self._clock()})
        self._forget_old(source)
        return total

    def _forget_old(self, source: str) -> None:
        oldest = (date.fromtimestamp(self._clock()) - timedelta(days=KEEP_DAYS)).isoformat()
        for key in self.store.kv_prefix(f"{PREFIX}{source}:"):
            if key.rsplit(":", 1)[-1] < oldest:
                self.store.kv_delete(key)

    def summary(self) -> dict:
        """Per source: read today, the limit and what is left of it (both None without one)."""
        return {s: {"used": self.used(s), "limit": (limit := self.limit(s)), "left": None if limit is None else self.left(s)} for s in SOURCES} | {"day": self.day()}
