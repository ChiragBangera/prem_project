"""Running data in the app: Sofascore's stored matches lined up with an Understat season, for Scout, the player page and the match page."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.leagues import LEAGUES, current_season, season_label
from app.running import link
from app.running.sofa import TOURNAMENTS
from app.running.store import RunningStore
from app.workbench.part import Part

if TYPE_CHECKING:  # pragma: no cover
    from app.workbench.core import Workbench

CREDIT = "Running data: Sofascore"


class Running(Part):
    def __init__(self, wb: Workbench) -> None:
        super().__init__(wb)
        self.rs = RunningStore(wb.store)
        self._seasons: dict[tuple[str, int], tuple[Any, dict | None]] = {}
        self._counts: dict[tuple[str, int], tuple[Any, tuple[int, int]]] = {}

    def version(self, league: str, season: int) -> tuple:
        return self.rs.version(league, season)

    def count(self, league: str, season: int) -> tuple[int, int]:
        """(matches stored, of which tracked), remembered until a match is added: the Data page asks every few seconds."""
        version = self.rs.version(league, season)
        hit = self._counts.get((league, season))
        if hit is None or hit[0] != version:
            hit = (version, self.rs.count(league, season))
            self._counts[(league, season)] = hit
        return hit[1]

    def for_season(self, ls) -> dict | None:
        """The season's stored matches lined up with Understat (see :func:`app.running.link.season`), remembered until either side changes.
        None when no match of the season has running numbers."""
        if ls.league not in TOURNAMENTS:
            return None
        ls = ls.base or ls
        version = (self.rs.version(ls.league, ls.season), self.repo.version("league", f"{ls.league}:{ls.season}"))
        if not version[0][0]:
            return None
        hit = self._seasons.get((ls.league, ls.season))
        if hit is not None and hit[0] == version:
            return hit[1]
        info = link.season(self.rs.matches(ls.league, ls.season), ls)
        out = info if info["tracked"] else None
        self._seasons[(ls.league, ls.season)] = (version, out)
        return out

    def player_running(self, ls) -> dict[int, dict] | None:
        """Understat player id -> his running totals for the season. None when nothing of the season is tracked."""
        info = self.for_season(ls)
        return None if info is None else info["players"]

    def team_running(self, ls) -> dict[str, dict] | None:
        info = self.for_season(ls)
        return None if info is None else info["teams"]

    # ------------------------------------------------------------------ one match, one player

    def match(self, ls, fixture_id: int) -> dict:
        """The match page's running card: each side's totals and every player's numbers. ``available: False`` (with why) when there are none."""
        info = self.for_season(ls)
        body = (info or {}).get("fixtures", {}).get(fixture_id)
        if body is None:
            return {"available": False, "reason": "not_stored" if ls.league in TOURNAMENTS else "league", "credit": CREDIT}
        if not body.get("tracked"):
            return {"available": False, "reason": "not_tracked", "credit": CREDIT}
        sides = []
        for side in (0, 1):
            rows = sorted((r for r in body["players"] if r["side"] == side), key=lambda r: (r.get("sub", False), -(r.get("km") or 0)))
            complete = bool(rows) and all("km" in r for r in rows)
            total = {k: round(sum(float(r.get(k) or 0) for r in rows), 3) for k in link.SUMS if k != "min"} if complete else None
            if total is not None:
                total["sprints"] = int(total["sprints"])
                total["top"] = max((float(r.get("top") or 0) for r in rows), default=0.0)
            sides.append({"players": [{**{k: r.get(k) for k in ("name", "pos", "sub", "min", "km", "run_km", "hsr_km", "sprint_km", "sprints", "top")}, "id": r.get("uid")}
                                      for r in rows], "total": total, "missing": sum(1 for r in rows if "km" not in r)})
        return {"available": True, "event": body["event"], "kickoff": body["kickoff"], "home": sides[0], "away": sides[1], "credit": CREDIT}

    def player_matches(self, ls, player_id: int) -> list[dict]:
        """His tracked matches of the season, oldest first: the date, the opponent and his numbers."""
        info = self.for_season(ls)
        if info is None:
            return []
        by_id = {f.id: f for f in ls.fixtures}
        out = []
        for fid, body in info["fixtures"].items():
            if not body.get("tracked"):
                continue
            row = next((r for r in body["players"] if r.get("uid") == player_id and "km" in r), None)
            f = by_id.get(fid)
            if row is None or f is None:
                continue
            home = row["side"] == 0
            out.append({"match_id": fid, "kickoff": body["kickoff"], "opp": f.away if home else f.home, "home": home,
                        "score": body.get("score"), **{k: row.get(k) for k in ("min", "km", "run_km", "hsr_km", "sprint_km", "sprints", "top", "sub")}})
        return sorted(out, key=lambda r: r["kickoff"])

    def player_summary(self, ls, player_id: int) -> dict:
        """What stands behind his running numbers, for the player page: his tracked matches, and how many of the season's are stored."""
        if ls.league not in TOURNAMENTS:
            return {"available": False, "reason": "league", "credit": CREDIT}
        matches = self.player_matches(ls, player_id)
        if not matches:
            _stored, tracked = self.count(ls.league, ls.season)
            return {"available": False, "reason": "not_tracked" if tracked else "not_stored", "credit": CREDIT}
        return {"available": True, "matches": matches, "credit": CREDIT}

    # ------------------------------------------------------------------ the Data page

    def status(self) -> dict:
        """Per league: matches stored and tracked this season; the week's reads and how many are left (None: no weekly number); the last run."""
        season = current_season(self.today)
        leagues = []
        for code in TOURNAMENTS:
            if code not in LEAGUES:
                continue
            stored, tracked = self.count(code, season)
            leagues.append({"league": code, "name": LEAGUES[code].name, "season": season, "label": season_label(season), "stored": stored, "tracked": tracked})
        limit = self.rs.limit()
        return {"leagues": leagues, "weekly_limit": limit, "reads_week": len(self.rs.reads()), "left": self.rs.left(limit),
                "next_free": self.rs.next_free(limit), "last_run": self.rs.status() or None, "credit": CREDIT}
