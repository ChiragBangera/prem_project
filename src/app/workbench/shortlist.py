"""Your shortlist: the players you starred, with a note each. It lives in the store and survives everything but a deliberate delete."""

from __future__ import annotations

import time
from datetime import date

from app.leagues import DEFAULT_LEAGUE, current_season
from app.workbench.fill import OFFSET
from app.workbench.part import Part

KEY = "shortlist"


class Shortlist(Part):
    def items(self) -> list[dict]:
        """Everyone on it. Someone starred while Understat could not be read has WhoScored's id: as soon as Understat has him he is moved to
        his Understat id, for good, with his note. Blocking only while there is such a player."""
        items = self.store.kv_get(KEY, [])
        if not any(i["id"] >= OFFSET for i in items):
            return items
        moved, seen = [], set()
        for item in items:
            pid = self._id_now(item)
            if pid not in seen:                    # starred under both ids: he is on the list once, where he was starred last
                seen.add(pid)
                moved.append(item if pid == item["id"] else {**item, "id": pid})
        if moved != items:
            self.store.kv_set(KEY, moved)
        return moved

    def _id_now(self, item: dict) -> int:
        pid = item["id"]
        if pid < OFFSET:
            return pid
        starred = date.fromtimestamp(item.get("added") or time.time())
        for season in dict.fromkeys((current_season(starred), current_season(self.today))):
            now = self.wb.fill.current_id(item.get("league") or DEFAULT_LEAGUE, season, pid)
            if now != pid:
                return now
        return pid

    def ids(self) -> set[int]:
        return {item["id"] for item in self.items()}

    def add(self, item: dict) -> list[dict]:
        pid = int(item["id"])
        items = [i for i in self.items() if i["id"] != pid]
        existing = next((i for i in self.items() if i["id"] == pid), {})
        items.insert(0, {"id": pid, "name": item.get("name", existing.get("name", "")), "team": item.get("team", existing.get("team", "")),
                         "league": item.get("league", existing.get("league", DEFAULT_LEAGUE)), "note": item.get("note", existing.get("note", "")),
                         "added": existing.get("added") or int(time.time())})
        self.store.kv_set(KEY, items)
        return items

    def remove(self, player_id: int) -> list[dict]:
        items = [i for i in self.items() if i["id"] != player_id]
        self.store.kv_set(KEY, items)
        return items
