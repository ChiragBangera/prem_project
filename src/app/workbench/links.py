"""How WhoScored's event data lines up with Understat's seasons: the same matches, clubs and players, found under two different names."""

from __future__ import annotations

import asyncio
import json
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any

from app.data.people import name_words, plays_for
from app.errors import AppError
from app.events import ledger
from app.events import matchlist as ML
from app.events.link import link_by_lineups, link_fixtures, link_season
from app.events.store import STATUS_PREFIX
from app.leagues import fold
from app.workbench.fill import OFFSET
from app.workbench.part import Part

OVERRIDE_PREFIX = "links:override:"   # a person's own links for a league season: {"players": {WhoScored id: Understat id or 0}, "matches": {game: fixture id}}

if TYPE_CHECKING:  # pragma: no cover
    from app.workbench.core import Workbench


class EventLinks(Part):
    def __init__(self, wb: Workbench) -> None:
        super().__init__(wb)
        self._links: dict[tuple[str, int], tuple[Any, dict]] = {}

    # ------------------------------------------------------------------ a person's own links

    def overrides(self, league: str, season: int) -> dict:
        saved = self.store.kv_get(f"{OVERRIDE_PREFIX}{league}:{season}") or {}
        return {"players": {int(k): int(v) for k, v in (saved.get("players") or {}).items()},
                "matches": {int(k): int(v) for k, v in (saved.get("matches") or {}).items()}}

    def set_override(self, league: str, season: int, kind: str, ws: int, us: int | None) -> dict:
        """Link a WhoScored player (or match) to an Understat one by hand; ``us=0`` says a player is not in Understat at all (leave him out,
        and stop listing him); ``us=None`` forgets the person's choice and lets the automatic matching decide again."""
        if kind not in ("players", "matches"):
            raise AppError("kind must be players or matches")
        current = self.overrides(league, season)
        book = current[kind]
        if us is None:
            book.pop(int(ws), None)
        else:
            if kind == "matches" and not us:
                raise AppError("A match can only be linked to a fixture.")
            for other in [w for w, u in book.items() if u and u == us and w != ws]:
                book.pop(other)                       # one Understat player (or fixture) belongs to one WhoScored one
            book[int(ws)] = int(us)
        self.store.kv_set(f"{OVERRIDE_PREFIX}{league}:{season}", {k: {str(a): b for a, b in v.items()} for k, v in current.items()})
        self._links.pop((league, season), None)
        return current

    def _override_version(self, league: str, season: int) -> str:
        return json.dumps(self.store.kv_get(f"{OVERRIDE_PREFIX}{league}:{season}") or {}, sort_keys=True)

    def for_season(self, ls, pages=None) -> dict | None:
        """How WhoScored's matches, clubs and players line up with this Understat season, remembered until either side changes. None without event data.

        A person's own links (:meth:`set_override`) come first and always win: the WhoScored and Understat players (and matches) they name are
        taken out of the automatic matching, so it can neither undo nor duplicate them.

        While Understat is behind (it lacks matches that are over and stored), a player it has no row for yet goes by WhoScored's id plus
        :data:`~app.workbench.fill.OFFSET`, unless someone at his club shares his surname and is matched to nobody: he may be that man under another
        spelling, so he is left for a person to decide. ``fixtures`` are the matches both sources have; ``all_fixtures`` adds the ones only WhoScored has.
        """
        ls = ls.base or ls
        agg = self.events.season(ls.league, ls.season)
        if not agg["games"]:
            return None
        if ls.standin:
            return self._standin(ls, agg)
        version = (self.events.version(ls.league, ls.season), self.repo.version("league", f"{ls.league}:{ls.season}"), self.repo.epochs.get("match", 0),
                   self._override_version(ls.league, ls.season))
        hit = self._links.get((ls.league, ls.season))
        if hit is not None and hit[0] == version:
            return hit[1]
        manual = self.overrides(ls.league, ls.season)
        fixtures, alias, unlinked_matches = link_fixtures(agg, ls.fixtures)
        by_fixture = {f.id: f for f in ls.fixtures}
        for game, fid in manual["matches"].items():
            f = by_fixture.get(fid)
            if f is None:
                continue
            for other in [g for g, fx in fixtures.items() if fx.id == fid and g != game]:
                fixtures.pop(other)
            fixtures[game] = f
        unlinked_matches = [m for m in unlinked_matches if m["game"] not in fixtures]
        manual_ws = set(manual["players"])
        manual_us = {u for u in manual["players"].values() if u}
        totals = {pid: {"id": pid, "name": p["name"], "teams": p["teams"], "min": p["c"].get("min", 0)} for pid, p in agg["players"].items() if pid not in manual_ws}
        linked, unlinked = link_season(totals, [p for p in ls.players if p.id not in manual_us], alias)
        players = {uid: t["id"] for uid, t in linked.items()}
        by_id = {}
        if unlinked:
            pages = self.matchbook.pages(ls) if pages is None else pages
            if pages:
                left = [agg["players"][u["id"]] for u in unlinked]
                extra = link_by_lineups(left, ls.players, pages, fixtures, alias, taken=set(players) | manual_us)
                players.update(extra)
                by_id = {w: uid for uid, w in extra.items()}
        for ws, us in manual["players"].items():
            if us and ws in agg["players"]:
                players[us] = ws
        pending = _pending_fixtures(ls.fixtures, fixtures, alias, unlinked_matches, self.wb.fill.rows_by_fixture(ls))
        waiting_games = set(pending.values())
        left_out = []
        pending_players = 0
        added = self._added_players(ls, agg, players, manual["players"], alias) if pending else {}
        players.update(added)
        named = set(added.values())
        for u in unlinked:
            if u["id"] in by_id:
                continue
            if u["id"] in named:
                pending_players += 1
                continue
            games = {game for game, _club, minutes, _started in agg["players"][u["id"]]["log"] if minutes > 0}
            if games and games <= waiting_games:
                pending_players += 1
            else:
                left_out.append(u)
        review_matches = [m for m in unlinked_matches if m["game"] not in waiting_games]
        match_review, conflicts = _review_fixtures(ls.fixtures, fixtures, pending, alias, review_matches)
        info = {"agg": agg, "fixtures": fixtures, "all_fixtures": {**fixtures, **{game: by_fixture[fid] for fid, game in pending.items()}},
                "alias": alias, "players": players, "unlinked_matches": review_matches,
                "match_review": match_review, "match_conflicts": conflicts,
                "unlinked_players": left_out, "pending_fixtures": pending, "pending_players": pending_players, "manual": manual}
        self._links[(ls.league, ls.season)] = (version, info)
        return info

    def _standin(self, ls, agg: dict) -> dict:
        """The links of a season Understat was never read for: there is nothing to match against, so everyone and every match is himself."""
        version = ("standin", self.events.version(ls.league, ls.season))
        hit = self._links.get((ls.league, ls.season))
        if hit is not None and hit[0] == version:
            return hit[1]
        by_id = {f.id: f for f in ls.fixtures}
        pending = {OFFSET + game: game for game in self.events.match_ids(ls.league, ls.season) if OFFSET + game in by_id}
        info = {"agg": agg, "fixtures": {}, "all_fixtures": {game: by_id[fid] for fid, game in pending.items()}, "alias": {name: ML.club(name) for name in agg["teams"]},
                "players": {OFFSET + ws: ws for ws, p in agg["players"].items() if p["c"].get("min", 0) > 0}, "unlinked_matches": [], "match_review": [], "match_conflicts": [],
                "unlinked_players": [], "pending_fixtures": pending, "pending_players": 0, "manual": {"players": {}, "matches": {}}}
        self._links[(ls.league, ls.season)] = (version, info)
        return info

    @staticmethod
    def _added_players(ls, agg: dict, players: dict[int, int], manual: dict[int, int], alias: dict[str, str]) -> dict[int, int]:
        """``{WhoScored id + OFFSET: WhoScored id}`` for everyone who played and is nobody Understat lists."""
        linked = set(players.values()) | set(manual)
        loose = [p for p in ls.players if p.id not in players]           # Understat's players matched to nobody
        out = {}
        for ws, p in agg["players"].items():
            if ws in linked or p["c"].get("min", 0) <= 0:
                continue
            clubs = [alias.get(c, ML.club(c)) for c, minutes in p["teams"].items() if minutes > 0]
            words = name_words(p["name"])
            if any(words & name_words(q.name) and plays_for(clubs, q.teams) for q in loose):
                continue
            out[OFFSET + ws] = ws
        return out

    def player_events(self, ls, pages=None) -> dict[int, dict] | None:
        """Understat player id -> his event counters for this season. None when no event data has been stored for it."""
        info = self.for_season(ls, pages)
        if info is None:
            return None
        players = info["agg"]["players"]
        return {uid: {"c": players[w]["c"], "matches": players[w]["matches"], "starts": players[w]["starts"], "pos": players[w]["pos"]} for uid, w in info["players"].items()}

    def team_events(self, ls) -> dict[str, dict] | None:
        """Understat club -> its event totals (for and against) for this season. None without event data."""
        info = self.for_season(ls)
        if info is None:
            return None
        out = {}
        for ws, t in info["agg"]["teams"].items():
            us = info["alias"].get(ws)
            if us in ls.teams:
                out[us] = {"c": t["c"], "a": t["a"], "matches": t["matches"], "formations": t["formations"], "managers": t["managers"]}
        return out

    async def status(self, *, light: bool = False) -> list[dict]:
        """Per league-season: matches stored, how many exist, how well they line up with Understat, and the state of any fetching run.

        ``light`` leaves the lining-up out (``linked`` stays None). It is for the minutes after a start in which stored matches are being
        re-derived for new definitions: lining a season up reads every match of it, and would wait for that work (or do it again itself)."""
        seen: dict[tuple[str, int], None] = {(lg, s): None for lg, s, _n in self.events.seasons()}
        for key in self.store.kv_prefix(STATUS_PREFIX):
            name, _, year = key[len(STATUS_PREFIX):].partition(":")
            if year.isdigit():
                seen.setdefault((name, int(year)), None)
        out = []
        for league, season in sorted(seen):
            entry: dict = {"league": league, "season": season, "matches": len(self.events.match_ids(league, season)), "total": None,
                           "failed_n": len(ledger.failures(self.store, league, season)),
                           "status": self.events.status(league, season), "linked": None, "unlinked": [], "unlinked_n": 0, "matches_linked": None}
            ls = await asyncio.to_thread(self.wb.fill.cached, league, season)
            if ls is not None:
                entry["total"] = ls.n_played + (len(await asyncio.to_thread(self.wb.fill.results, ls)) if not light else 0)
                if entry["matches"] and not light:
                    version = (self.events.version(league, season), self.repo.version("league", f"{league}:{season}"), self.repo.epochs.get("match", 0))

                    def report(ls=ls):
                        info = self.for_season(ls)
                        if info is None:
                            return {}
                        left = sorted(info["unlinked_players"], key=lambda u: -u["minutes"])
                        return {"linked": len(info["players"]), "unlinked": left[:10], "unlinked_n": len(left),
                                "pending_matches": len(info["pending_fixtures"]), "pending_players": info["pending_players"],
                                "matches_linked": len(info["fixtures"]), "matches_unlinked": len(info["match_review"]),
                                "matches_conflicted": len(info["match_conflicts"])}

                    entry.update(await self.wb.memo(("events-link", league, season), version, report))
            out.append(entry)
        return out

    # ------------------------------------------------------------------ what the Data page shows for a person to review

    def review(self, league: str, season: int) -> dict:
        """The players and matches the automatic matching could not place (with the likeliest Understat candidates for each), the person's own
        links, and the matches the fetcher could not read. From the store only: this never goes to the network."""
        ls = self.wb.fill.cached(league, season)
        failed = [{"game": g, **e, "waiting": ledger.waiting_for_person(e)} for g, e in sorted(ledger.failures(self.store, league, season).items())]
        empty = {"league": league, "season": season, "players": [], "matches": [], "conflicts": [], "manual": [], "failed": failed,
                 "pending_matches": 0, "pending_players": 0}
        if ls is None:
            return {**empty, "available": False}
        info = self.for_season(ls)
        if info is None:
            return {**empty, "available": True}
        agg, alias = info["agg"], info["alias"]
        taken = set(info["players"])
        free = [p for p in ls.players if p.id not in taken]
        players = []
        for u in sorted(info["unlinked_players"], key=lambda x: -x["minutes"]):
            clubs = [alias.get(c, c) for c in u["teams"]]
            mine = fold(u["name"])

            def likeness(p, mine=mine):
                return round(SequenceMatcher(None, mine, fold(p.name)).ratio(), 2)

            plausible = [(likeness(p), p) for p in free if plays_for(clubs, p.teams)]
            ranked = sorted(((similarity, p) for similarity, p in plausible if similarity >= 0.55), key=lambda pair: -pair[0])[:6]
            players.append({"ws": u["id"], "name": u["name"], "clubs": clubs, "minutes": round(u["minutes"]),
                            "candidates": [{"id": p.id, "name": p.name, "team": " / ".join(p.teams), "same_club": True, "likeness": similarity,
                                            "minutes": round(p.minutes or 0)} for similarity, p in ranked]})
        names = {p.id: p.name for p in ls.players}
        fixtures = {f.id: f for f in ls.fixtures}
        manual = [{"kind": "players", "ws": ws, "ws_name": agg["players"].get(ws, {}).get("name", str(ws)), "us": us, "us_name": names.get(us) if us else None}
                  for ws, us in info["manual"]["players"].items()]
        manual += [{"kind": "matches", "ws": g, "ws_name": _game_label(agg, g), "us": fid,
                    "us_name": f"{fixtures[fid].home} v {fixtures[fid].away}, {fixtures[fid].date[:10]}" if fid in fixtures else str(fid)}
                   for g, fid in info["manual"]["matches"].items()]
        return {**empty, "available": True, "players": players, "matches": info["match_review"], "conflicts": info["match_conflicts"], "manual": manual,
                "pending_matches": len(info["pending_fixtures"]), "pending_players": info["pending_players"]}


def _review_fixtures(fixtures, linked, pending, alias, matches) -> tuple[list[dict], list[dict]]:
    """Only ask for a link when it would join agreeing results; otherwise show the source discrepancy separately."""
    used = {f.id for f in linked.values()} | set(pending)
    review, conflicts = [], []
    for m in matches:
        home, away = alias.get(m["home"], m["home"]), alias.get(m["away"], m["away"])
        same, reversed_pair = [], []
        for f in fixtures:
            gap = _gap(m["date"], f.date)
            if gap is None or gap > 3:
                continue
            row = {"id": f.id, "date": f.date[:10], "home": f.home, "away": f.away, "hg": f.hg, "ag": f.ag, "played": f.played, "days": gap}
            if plays_for([home], [f.home]) and plays_for([away], [f.away]):
                same.append(row)
            elif plays_for([home], [f.away]) and plays_for([away], [f.home]):
                reversed_pair.append(row)
        same.sort(key=lambda row: row["days"])
        score = m.get("score")
        matching = [row for row in same if row["played"] and score and tuple(score) == (row["hg"], row["ag"])]
        candidates = [row for row in matching if row["id"] not in used]
        item = {**m, "date": m["date"][:10]}
        if candidates:
            review.append({**item, "candidates": candidates[:5]})
        else:
            reason = ("linked" if matching else "score" if score and any(row["played"] for row in same) else
                      "unconfirmed" if same else "venue" if reversed_pair else "missing")
            conflicts.append({**item, "reason": reason, "understat": (same or reversed_pair)[:5]})
    return review, conflicts


def _pending_fixtures(fixtures, linked, alias, matches, listed: dict[int, dict]) -> dict[int, int]:
    """Finished WhoScored matches whose scheduled fixture is unique in both directions. ``listed`` is each fixture's row in WhoScored's match list,
    which names the match outright; without a list it is told by its clubs and date."""
    used = {f.id for f in linked.values()}
    waiting = [f for f in fixtures if not f.played and f.id not in used]
    candidates: dict[int, list[int]] = {}
    known = {listed[f.id]["game"]: f.id for f in waiting if f.id in listed}
    for m in matches:
        if not m.get("score"):
            continue
        if m["game"] in known:
            candidates.setdefault(known[m["game"]], []).append(m["game"])
            continue
        home, away = alias.get(m["home"], m["home"]), alias.get(m["away"], m["away"])
        pair = [f for f in waiting if plays_for([home], [f.home]) and plays_for([away], [f.away])]
        if len(pair) == 1 and (days := _gap(m["date"], pair[0].date)) is not None and days <= 3:
            candidates.setdefault(pair[0].id, []).append(m["game"])
    return {fid: games[0] for fid, games in candidates.items() if len(games) == 1}


def _gap(a: str, b: str) -> int | None:
    from datetime import date as _d

    try:
        return abs((_d.fromisoformat(a[:10]) - _d.fromisoformat(b[:10])).days)
    except ValueError:
        return None


def _game_label(agg: dict, game: int) -> str:
    for team in agg["teams"].values():
        for row in team["log"]:
            if row["game"] == game and row["home"]:
                return f"{team['name']} v {row['opp']}, {row['date'][:10]}"
    return str(game)
