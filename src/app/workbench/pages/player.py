"""The Player page: the profile, the finishing story, similar players, and where he touches the ball."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial

from app.analytics.player_detail import player_detail
from app.analytics.player_outcomes import (
    build_match_outcomes,
    outcome_baselines,
    outcome_breakdown,
    outcome_impact,
    public_kinds,
    sum_impact,
)
from app.analytics.player_trend import build_trend, his_matches, role_reference
from app.analytics.players import OUTCOME_COUNTERS
from app.analytics.similarity import similar_players
from app.analytics.team import squad_rows
from app.errors import AppError, DataUnavailable, NotFound
from app.events import maps as event_maps
from app.events import movestats
from app.events.possessions import build_possessions, led_to_shot
from app.events.silver import Match
from app.insights.core import dicts, rank
from app.analytics.metrics import GROUP_LABELS
from app.data.models import LeagueSeason, PlayerSeason
from app.events import matchlist as ML
from app.insights.player import player_insights
from app.leagues import DEFAULT_LEAGUE, FIRST_SEASON, LEAGUES, current_season, fold, season_label
from app.workbench.fill import OFFSET
from app.workbench.datasets import VersionChanged
from app.workbench.pages.mapdata import map_payload, xg_reader
from app.workbench.part import Part


def _no_event(_fixture_id: int) -> None:
    return None


def _lines_by_player(keys: list[tuple[str, int]], load: Callable[[str, int], LeagueSeason | None]) -> dict[int, list[PlayerSeason]]:
    out: dict[int, list[PlayerSeason]] = {}
    for key in keys:
        ls = load(*key)
        for p in ls.players if ls is not None else ():
            out.setdefault(p.id, []).append(p)
    return out


class PlayerPage(Part):
    async def page(self, player_id: int, league: str | None, season, seasons: list[int] | None = None) -> dict:
        wb = self.wb
        code = wb.seasons.league_code(league) if league else None
        if code is None:
            located = await self.locate(player_id)
            if located is None:
                raise NotFound(f"Player {player_id} is not in any cached league.", hint="Search for the player, or sync the league first.")
            code = located
        resolved, note = await wb.seasons.resolve(code, season)
        want = sorted(set(seasons or [resolved]))
        player_id = await asyncio.to_thread(wb.fill.current_id, code, want[-1], player_id)
        ds, fetched = await wb.datasets.players([(code, s) for s in want])
        row = next((r for r in ds.rows if r["id"] == player_id), None)
        if row is None and not seasons:
            for fallback in range(resolved - 1, max(resolved - 4, FIRST_SEASON - 1), -1):
                try:
                    ds, fetched = await wb.datasets.players([(code, fallback)])
                except AppError:
                    continue
                row = next((r for r in ds.rows if r["id"] == player_id), None)
                if row is not None:
                    want, note = [fallback], f"He has no {season_label(resolved)} minutes in this league, so showing {season_label(fallback)}."
                    break
        if row is None:
            raise NotFound(f"Player {player_id} has no minutes in {code} for {', '.join(season_label(s) for s in want)}.",
                           hint="Try another season, or another league if he moved.")

        warnings: list[str] = []
        page = None
        try:
            if player_id >= OFFSET:      # nobody Understat knows yet: there is no page of his to ask for
                raise DataUnavailable("Understat has no page for him yet.")
            page = (await self.repo.player(player_id)).data
            if not wb.favorites.known(player_id):
                wb.favorites.put(player_id, page.favorite_position)
                wb.enricher.epoch += 1
                ds, fetched = await wb.datasets.players([(code, s) for s in want])
                row = next(r for r in ds.rows if r["id"] == player_id)
        except AppError as exc:
            warnings.append(f"His shots are only those of the stored matches, and his seasons only those on this computer: {exc.message}")

        ls_latest = fetched[-1].data
        team_name = row["teams"][-1] if row["teams"] else None
        team_ctx = None
        if team_name and team_name in ls_latest.teams:
            squad = {r["id"]: r for r in squad_rows(ls_latest, ls_latest.teams[team_name])}
            mine = squad.get(player_id)
            if mine:
                team_ctx = {"team": team_name, "chain_share": mine["chain_share"], "share_npxg": mine["share_npxg"], "share_xa": mine["share_xa"]}
        behind = [f.data for f in fetched if page is None or f.data.base is not None]    # the seasons his own page does not cover
        stored = await asyncio.to_thread(self._stored_shots, behind, player_id) if behind else []
        detail = player_detail(row, page, want, team_ctx, ds.pools, stored, await self._table_lines(player_id, [f.data for f in fetched]))
        if detail.get("outcomes"):
            detail["outcomes"]["baselines"] = outcome_baselines(ds.rows, row["group"], player_id, top=0)
        detail["running"] = {**await asyncio.to_thread(wb.running.player_summary, ls_latest, player_id), "minutes": row["run_minutes"], "in_pool": row["run_in_pool"],
                             "pool_n": ds.pools.get(row["group"], {}).get("km90", 0), "pool_minutes": ds.run_pool_minutes, "goalkeeper": row["group"] == "GK"}
        if not detail["events"]["available"]:
            detail["events"]["stored"] = bool(self.events.seasons())  # lets the page say "not fetched for this season" only when event data exists elsewhere
        similar = similar_players(row, ds.rows, limit=8)
        insights = rank(player_insights(row, finishing=detail["finishing"], career=detail["career"], similar=similar, team_context=team_ctx))
        if not self.settings.offline:
            wb.enricher.schedule_rosters([(code, s) for s in want])
            if not self.settings.demo and row.get("age") is None and not wb.enricher.squads_pending([(code, s) for s in want]):
                wb.enricher.schedule_ages([(row["name"], team_name)])
        return {
            "scope": {"league": code, "league_name": LEAGUES[code].name, "seasons": want, "labels": [season_label(s) for s in want], "note": note,
                      "pool_minutes": ds.pool_minutes, "coverage": ls_latest.coverage},
            "meta": {**fetched[-1].meta.to_dict(), "warnings": warnings},
            "detail": detail, "similar": similar, "insights": dicts(insights), "shortlisted": player_id in wb.shortlist.ids(),
        }

    async def _table_lines(self, player_id: int, shown: list[LeagueSeason]) -> list[PlayerSeason]:
        """His line in every league table on this computer: the seasons this page shows as it shows them, the current season of the other leagues, and
        the past seasons that were stored to their last match (one stored half-way would pass for a whole one). Someone who goes by WhoScored's id
        this season has his earlier lines under Understat's, when it is certain which that is. Nothing is fetched for it."""
        wb, now = self.wb, current_season(self.today)
        stored = self.repo.cached_leagues()
        past = [(s["league"], s["season"]) for s in stored if s["complete"] and s["season"] != now]
        live = sorted({*((s["league"], s["season"]) for s in stored if s["season"] == now), *(key for key in ML.seasons(self.store) if key[1] == now)})
        found: list[dict[int, list[PlayerSeason]]] = []
        for name, keys, load in (("past", past, wb.fill.cached), ("live", live, self._live_season)):
            version = (self.repo.epochs.get("match", 0), *((key, self.repo.version("league", f"{key[0]}:{key[1]}"), self.events.version(*key)) for key in keys))
            found.append(await wb.memo(("table-lines", name), version, partial(_lines_by_player, keys, load)))
        ids = [player_id]
        if player_id >= OFFSET:
            ids += await asyncio.to_thread(self._earlier_ids, player_id, shown[-1], found[0], [(lg, s) for lg, s, _ in self.events.seasons() if (lg, s) in past])
        lines = {(p.league, p.season): p for i in ids for by_id in found for p in by_id.get(i, ())}
        for ls in shown:
            lines.pop((ls.league, ls.season), None)
            lines.update({(p.league, p.season): p for p in ls.players if p.id == player_id})
        return list(lines.values())

    def _earlier_ids(self, player_id: int, ls: LeagueSeason, past: dict[int, list[PlayerSeason]], keys: list[tuple[str, int]]) -> list[int]:
        """The Understat id he had before, for someone who goes by WhoScored's: settled by WhoScored's own id in an earlier season's matches, else by
        his exact name at a club he still plays for, when nobody else in any stored season has that name. Empty when neither does. Blocking."""
        here = {p.id: p for p in ls.players}
        linked = next((us for key in sorted(keys, key=lambda k: -k[1]) if (us := self.wb.fill.current_id(*key, player_id)) != player_id), None)
        if linked is None and player_id in here:
            me = here[player_id]
            same = [i for i, lines in past.items() if any(fold(p.name) == fold(me.name) for p in lines)]
            linked = next((i for i in same if len(same) == 1 and any(set(p.teams) & set(me.teams) for p in past[i])), None)
        return [linked] if linked is not None and linked not in here else []       # in this season's table himself: he is someone else

    def _live_season(self, league: str, season: int) -> LeagueSeason | None:
        """The current season as stored, with every match either source has. Blocking."""
        ls = self.wb.fill.cached(league, season)
        return None if ls is None else self.wb.fill.full(ls)

    def _stored_shots(self, seasons, player_id: int) -> list:
        """His shots in the stored match pages of these seasons. Blocking."""
        return [s for ls in seasons for page in self.wb.fill.pages(ls).values() for side in page.shots.values() for s in side
                if s.player_id == player_id and s.result != "OwnGoal"]

    async def similar(self, player_id: int, league: str, seasons: list[int], *, max_age: int | None, min_age: int | None,
                      min_minutes: int | None, other_leagues: list[str], limit: int = 12) -> dict:
        """Players who play like him, in his league and, if asked, in others."""
        wb = self.wb
        code = wb.seasons.league_code(league)
        targets = [(code, s) for s in seasons]
        ds, _ = await wb.datasets.players(targets)
        row = next((r for r in ds.rows if r["id"] == player_id), None)
        if row is None:
            raise NotFound(f"Player {player_id} not found in {code}.")
        rows = list(ds.rows)
        for other in other_leagues:
            oc = wb.seasons.league_code(other)
            if oc != code:
                extra, _ = await wb.datasets.players([(oc, s) for s in seasons])
                rows += extra.rows
        return {"target": row["name"], "similar": similar_players(row, rows, limit=limit, max_age=max_age, min_age=min_age, min_minutes=min_minutes)}

    async def locate(self, player_id: int) -> str | None:
        """The league a player belongs to: from his id in the demo world, otherwise from the search index of cached leagues."""
        prefix = player_id // 100_000
        if self.settings.demo and 1 <= prefix <= len(LEAGUES):
            return list(LEAGUES)[prefix - 1]
        rows = (await self.wb.search.index())[0]
        for r in rows:
            if r["id"] == player_id:
                return r["league"]
        return None

    async def maps(self, player_id: int, league: str | None, season, *, last: int | None = None) -> dict:
        """Where a player touches the ball, passes, defends and carries, from his stored matches."""
        wb = self.wb
        code = wb.seasons.league_code(league) if league else (await self.locate(player_id)) or DEFAULT_LEAGUE
        resolved, note = await wb.seasons.resolve(code, season)
        fetched = await wb.seasons.full(code, resolved)
        ls = fetched.data
        player_id = await asyncio.to_thread(wb.fill.current_id, code, resolved, player_id)
        key = ("player-maps", code, resolved, player_id, last)
        version = (self.events.version(code, resolved), self.repo.version("league", f"{code}:{resolved}"), self.repo.epochs.get("match", 0))

        def compute():
            info = wb.links.for_season(ls)
            if info is None:
                return {"available": False, "reason": "No event data has been stored for this league and season yet."}
            wid = info["players"].get(player_id)
            if wid is None:
                return {"available": False, "reason": "He could not be matched safely to the event data, so no map is drawn rather than a wrong one."}
            player = info["agg"]["players"][wid]
            log = [{"game": g, "club": c, "minutes": m, "started": st} for g, c, m, st in player["log"]]
            log = log[-last:] if last else log
            if not log:
                return {"available": False, "reason": "He has no matches in the event data."}
            fixtures = info["all_fixtures"]
            listing = []
            for i, r in enumerate(log):
                f = fixtures.get(r["game"])
                home = f is not None and info["alias"].get(r["club"]) == f.home
                listing.append({"i": i, "game": r["game"], "date": f.date if f else None, "opp": (f.away if home else f.home) if f else None, "home": home, "minutes": round(r["minutes"]),
                                "started": r["started"], "match_id": f.id if f else None})
            games = [(i, r["game"]) for i, r in enumerate(log)]
            return map_payload(self.events, code, resolved, games, event_maps.Selection(player=wid), team=log[-1]["club"], xg_of=xg_reader(info, self.matchbook.pages(ls)),
                               extra={"matches": listing, "ws_id": wid, "name": player["name"], "minutes": round(sum(r["minutes"] for r in log))})

        out = await wb.memo(key, version, compute)
        return {"scope": {"league": code, "season": resolved, "label": season_label(resolved), "note": note}, "player_id": player_id, **out}

    async def trend(self, player_id: int, league: str | None, season) -> dict:
        """One season of his, match by match: every metric for each match alone, as it stood after each match and over his last few appearances,
        with the opponent behind each number. Built from the stored match pages (and the event data, where there is some): nothing is fetched."""
        wb = self.wb
        code = wb.seasons.league_code(league) if league else (await self.locate(player_id)) or DEFAULT_LEAGUE
        resolved, note = await wb.seasons.resolve(code, season)
        ds, fetched = await wb.datasets.players([(code, resolved)])
        player_id = await asyncio.to_thread(wb.fill.current_id, code, resolved, player_id)
        row = next((r for r in ds.rows if r["id"] == player_id), None)
        if row is None:
            raise NotFound(f"Player {player_id} has no minutes in {code} for {season_label(resolved)}.", hint="Pick another season, or another league if he moved.")
        ls = fetched[0].data
        key = ("player-trend", code, resolved, player_id)
        version = (wb.seasons.version((code, resolved)), self.events.version(code, resolved), wb.running.version(code, resolved), self.repo.epochs.get("match", 0))

        def compute():
            pages = wb.fill.pages(ls)
            info = wb.links.for_season(ls)
            out = build_trend(player_id, ls, pages, group=row["group"], name=row["name"], team=row["team"], event_counters=self._event_reader(info, player_id, code, resolved),
                              running_of=self._running_reader(ls, player_id))
            if out["available"]:
                out["reference"] = role_reference(ds.rows, row["group"], out["keys"])
            return out

        out = await wb.memo(key, version, compute)
        return {
            "scope": {"league": code, "league_name": LEAGUES[code].name, "season": resolved, "label": season_label(resolved), "note": note, "coverage": ls.coverage},
            "player": {"id": player_id, "name": row["name"], "team": row["team"], "group": row["group"], "group_label": GROUP_LABELS.get(row["group"], row["group"]),
                       "pool_n": ds.group_sizes.get(row["group"], 0), "pool_minutes": ds.pool_minutes, "games": row["games"], "minutes": row["minutes"]},
            "meta": fetched[0].meta.to_dict(), **out,
        }

    async def outcomes(self, player_id: int, league: str | None, season, seasons: list[int] | None = None) -> dict:
        """What his actions led to, match by match: the breakdown he can check against his profile, every match with its events, and the
        qualified league and role baselines. Built from the stored match pages and event data; nothing is fetched."""
        wb = self.wb
        code = wb.seasons.league_code(league) if league else None
        if code is None:
            located = await self.locate(player_id)
            if located is None:
                raise NotFound(f"Player {player_id} is not in any cached league.", hint="Search for the player, or sync the league first.")
            code = located
        resolved, note = await wb.seasons.resolve(code, season)
        want = sorted(set(seasons or [resolved]))
        player_id = await asyncio.to_thread(wb.fill.current_id, code, want[-1], player_id)
        targets = [(code, s) for s in want]
        key = ("player-outcomes", code, tuple(want), player_id)
        while True:
            ds, fetched, version = await wb.datasets.players_with_version(targets)
            row = next((r for r in ds.rows if r["id"] == player_id), None)
            if row is None:
                raise NotFound(f"Player {player_id} has no minutes in {code} for {', '.join(season_label(s) for s in want)}.",
                               hint="Try another season, or another league if he moved.")

            def compute(ds=ds, fetched=fetched, row=row, version=version):
                rows: list[dict] = []
                coverage = {"appearances": 0, "roster_events": 0, "no_events": 0, "event_only": 0, "events": 0, "pages": 0, "minutes": 0.0}
                minutes = 0.0
                any_info = any_linked = False
                for s, fetch in zip(want, fetched):
                    ls = fetch.data
                    pages = wb.fill.pages(ls)
                    info = wb.links.for_season(ls)
                    if info is not None:
                        any_info = True
                    wid = info["players"].get(player_id) if info is not None else None
                    if wid is not None:
                        any_linked = True
                    completed = {f.id: f for f in ls.fixtures}
                    appeared = {f.id for f, _side, _page, entry in his_matches(player_id, ls, pages) if entry is not None}
                    event_games: list[dict] = []
                    serve: Callable[[int], dict | None] | None = None
                    if info is not None and wid is not None:
                        xg_of = xg_reader(info, self.matchbook.pages(ls))
                        records: dict[int, dict] = {}
                        kept: dict[int, tuple[dict, dict]] = {}
                        for game in self.events.match_ids(code, s):
                            gold = self.events.gold(code, s, game)
                            if gold is None:
                                continue
                            rec = next((r for r in gold["players"] if r["id"] == wid), None)
                            if rec is None:
                                continue
                            c = rec["c"]
                            if not (float(c.get("min", 0) or 0) > 0 or any(c.get(k, 0) for k in OUTCOME_COUNTERS)):
                                continue
                            match = self.events.silver(code, s, game)
                            me = match.by_id.get(wid) if match is not None else None
                            moves_fields = {"moves": c.get("mv_in", 0), "moves_shot": c.get("mv_shot_in", 0),
                                            "moves_lost": c.get("mv_lost", 0), "moves_broken": c.get("mv_broken", 0)}
                            if match is not None and me is not None:
                                xg_map = xg_of(match)
                                moves = build_possessions(match)
                                led = led_to_shot(moves)

                                def moves_of(_m: Match, moves=moves, led=led) -> tuple[list, list]:
                                    return moves, led

                                def xg_for(_m: Match, xg_map=xg_map) -> dict[int, float]:
                                    return xg_map

                                pm = movestats.player_moves([(0, match)], wid, xg_of=xg_for, moves_of=moves_of)
                                tm = movestats.team_moves([match], match.teams[me["tm"]]["name"], xg_of=xg_for, moves_of=moves_of)
                                impact = {**outcome_impact(pm, tm), **moves_fields}
                            else:
                                impact = {**moves_fields, "shots": None, "xg": None, "xg_known": None, "side_shots": None, "side_xg": None,
                                          "side_xg_known": None, "shot_share": None, "xg_share": None}
                            records[game] = {"counters": dict(c), "impact": impact}
                            kept[game] = (rec, gold)
                        game_fixture = {game: f.id for game, f in info["all_fixtures"].items()}
                        fixture_game = {fid: game for game, fid in game_fixture.items()}

                        def serve(fixture_id, appeared=appeared, fixture_game=fixture_game, records=records):
                            if fixture_id not in appeared:
                                return None
                            return records.get(fixture_game.get(fixture_id))

                        for game, (rec, gold) in kept.items():
                            fid = game_fixture.get(game)
                            if fid is not None and fid in appeared:
                                continue
                            c = rec["c"]
                            team = gold["teams"][rec["tm"]]
                            home = team.get("side") == "h"
                            if fid is not None and fid in completed:
                                f = completed[fid]
                                if f.hg is not None and f.ag is not None:
                                    gf, ga = (f.hg, f.ag) if home else (f.ag, f.hg)
                                else:
                                    gf, ga = team.get("gf"), team.get("ga")
                                result = None if gf is None or ga is None else "w" if gf > ga else "l" if gf < ga else "d"
                                event_games.append({
                                    "match_id": f.id, "round": f.round, "page": f.id in pages, "date": f.date,
                                    "opp": f.away if home else f.home, "opp_short": f.away_short if home else f.home_short,
                                    "home": home, "gf": gf, "ga": ga, "result": result, "minutes": c.get("min", 0),
                                    "counters": records[game]["counters"], "impact": records[game]["impact"],
                                })
                            else:
                                raw_opp = gold["teams"][1 - rec["tm"]]["name"]
                                opp = info["alias"].get(raw_opp, ML.club(raw_opp))
                                gf, ga = team.get("gf"), team.get("ga")
                                score = gold.get("score")
                                if (gf is None or ga is None) and isinstance(score, (list, tuple)) and len(score) == 2:
                                    gf, ga = (score[0], score[1]) if home else (score[1], score[0])
                                result = None if gf is None or ga is None else "w" if gf > ga else "l" if gf < ga else "d"
                                event_games.append({
                                    "match_id": None, "round": None, "page": False, "date": gold.get("date"),
                                    "opp": opp, "opp_short": ML.short(opp), "home": home, "gf": gf, "ga": ga,
                                    "result": result, "minutes": c.get("min", 0),
                                    "counters": records[game]["counters"], "impact": records[game]["impact"],
                                })
                    built = build_match_outcomes(player_id, ls, pages,
                                                 event_of=serve if serve is not None else _no_event, event_games=event_games)
                    season_rows = built["rows"]
                    roster = [m for m in season_rows if m["match_id"] is not None and m["match_id"] in appeared]
                    roster_events = sum(1 for m in roster if m["events"])
                    coverage["appearances"] += len(roster)
                    coverage["roster_events"] += roster_events
                    coverage["no_events"] += len(roster) - roster_events
                    coverage["event_only"] += len(season_rows) - len(roster)
                    coverage["events"] += sum(1 for m in season_rows if m["events"])
                    coverage["pages"] += sum(1 for m in roster if m["page"])
                    minutes += sum(float(m.get("event_minutes") or 0) for m in season_rows if m["events"])
                    rows.extend(season_rows)
                rows.sort(key=lambda m: (m["season"], m["date"] or "", m["match_id"] or 0))
                for i, m in enumerate(rows):
                    m["i"] = i
                coverage["minutes"] = round(minutes, 1)

                if not any_info:
                    out = {"available": False, "reason": "No event data has been stored for this league and season yet. The Data page shows what is being fetched.", "matches": []}
                elif not any_linked:
                    out = {"available": False, "reason": "He could not be matched safely to the event data, so nothing is shown rather than numbers from another player.", "matches": []}
                else:
                    counts = row.get("ev_c")
                    event_rows = [m for m in rows if m["events"]]
                    if counts is None or not event_rows:
                        out = {"available": False, "reason": "He has no matches in the event data for these seasons.", "matches": []}
                    else:
                        out = {
                            "available": True,
                            "coverage": coverage,
                            "kinds": public_kinds(),
                            "summary": {**outcome_breakdown(counts, row.get("full_pct", {})), "impact": sum_impact([m["impact"] for m in event_rows])},
                            "matches": rows,
                            "baselines": outcome_baselines(ds.rows, row["group"], player_id),
                        }
                if wb.datasets.players_version(targets) != version:
                    raise VersionChanged
                return out

            try:
                out = await wb.memo(key, version, compute)
            except VersionChanged:
                continue
            if wb.datasets.players_version(targets) != version:
                continue
            return {
                "scope": {"league": code, "league_name": LEAGUES[code].name, "seasons": want, "labels": [season_label(s) for s in want],
                          "note": note, "coverage": fetched[-1].data.coverage, "ev_pool_minutes": ds.ev_pool_minutes},
                "player": {
                    "id": player_id, "name": row["name"], "team": row["team"], "group": row["group"],
                    "group_label": GROUP_LABELS.get(row["group"], row["group"]), "pool_n": ds.group_sizes.get(row["group"], 0),
                    "minutes": row["ev_minutes"], "matches": row["ev_matches"], "in_pool": row["in_pool"], "ev_in_pool": row["ev_in_pool"],
                    "seasons": sorted(want),
                },
                "meta": fetched[-1].meta.to_dict(),
                **out,
            }

    def _running_reader(self, ls, player_id: int):
        """``fixture id -> his running numbers in that match``; ``None`` where there are none (not tracked, not read, or he was not matched)."""
        info = self.wb.running.for_season(ls)
        if info is None:
            return None
        mine = {fid: row for fid, body in info["fixtures"].items() if body.get("tracked") for row in body["players"] if row.get("uid") == player_id and "km" in row}
        return mine.get

    def _event_reader(self, info: dict | None, player_id: int, league: str, season: int):
        """``fixture id -> his event counters in that match``; ``None`` where the match has no event data, or he could not be matched to it."""
        if info is None:
            return None
        games = {fixture.id: game for game, fixture in info["all_fixtures"].items()}
        wid = info["players"].get(player_id)

        def read(fixture_id: int) -> dict | None:
            game = games.get(fixture_id)
            gold = self.events.gold(league, season, game) if game is not None and wid is not None else None
            if gold is None:
                return None
            return next((r["c"] for r in gold["players"] if r["id"] == wid), None)

        return read
