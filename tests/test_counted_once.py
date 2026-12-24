"""A match Understat published twice counts once.

Three La Liga matches are in Understat twice (Villarreal v Deportivo, 5 September 2026, is one): every player and every shot is listed again under a new id,
and the season totals built from them, the clubs' and the players', hold the match twice. The page of the match shows it, so it is put right from there."""

from __future__ import annotations

import asyncio
import copy
from datetime import date

import pytest

from app.config import Settings
from app.data.matchbook import MatchBook
from app.data.normalize import normalize_league, normalize_match_page, normalize_player_page
from app.data.repeats import counted_once
from app.stats import outcome_probs, poisson_binomial
from app.workbench import Workbench

from .conftest import FakeProvider, raw_league, raw_match_page, raw_player_page

TODAY = date(2026, 10, 2)


def twice(raw: dict) -> dict:
    """The page as Understat has it when the match was published twice: the same rows again, with ids of their own."""
    raw = copy.deepcopy(raw)
    for side in ("h", "a"):
        raw["shots"][side] += [{**s, "id": str(int(s["id"]) + 5000)} for s in raw["shots"][side]]
        raw["rosters"][side].update({str(int(k) + 5000): {**r, "id": str(int(r["id"]) + 5000)} for k, r in list(raw["rosters"][side].items())})
    return raw


def league_with_it_twice() -> dict:
    """The league whose first match (1000, Alpha FC at home) is in it twice: 0.8 and 1.3 xG where the shots of one match add up to 0.4 and 0.65."""
    raw = raw_league()
    first = raw["dates"][0]
    first["xG"] = {"h": "0.8", "a": "1.3"}
    for name, own, other in ((first["h"]["title"], 0.8, 1.3), (first["a"]["title"], 1.3, 0.8)):
        row = next(m for t in raw["teams"].values() if t["title"] == name for m in t["history"] if m["date"] == first["datetime"])
        row.update({"xG": own, "xGA": other, "npxG": own, "npxGA": other, "deep": 10, "deep_allowed": 8, "ppda": {"att": 400, "def": 40}, "ppda_allowed": {"att": 360, "def": 36}})
    return raw


def season(raw: dict | None = None):
    return normalize_league(raw or league_with_it_twice(), "EPL", 2025)


# ------------------------------------------------------------------ the page of the match


def test_a_page_published_twice_lists_every_player_and_every_shot_once():
    once, page = normalize_match_page(raw_match_page(), 1000), normalize_match_page(twice(raw_match_page()), 1000)
    assert page.shots == once.shots and page.rosters == once.rosters
    assert once.repeated == [] and once.repeated_shots == []
    assert [r.player for r in page.repeated] == ["Ann Striker", "Eve Winger"] and len(page.repeated_shots) == 4      # what the season totals hold too often


def test_where_the_two_copies_differ_the_fuller_one_is_kept():
    raw = twice(raw_match_page())
    raw["rosters"]["h"]["1"].update({"xA": "0.12", "xGChain": "0.59"})          # the copy that came first lacks the chances of men it does not list
    raw["rosters"]["h"]["5001"].update({"xA": "0.26", "xGChain": "0.64"})
    raw["shots"]["h"][0]["xG"] = "0"                                            # and here one copy of a shot was never rated
    page = normalize_match_page(raw, 1000)
    assert [(r.xa, r.xgchain) for r in page.rosters["h"]] == [(0.26, 0.64)] and [r.xa for r in page.repeated if r.venue == "h"] == [0.12]
    assert [s.xg for s in page.shots["h"]] == [0.3, 0.1]


def test_two_shots_in_one_minute_are_two_shots():
    raw = raw_match_page()
    first = raw["shots"]["h"][0]
    raw["shots"]["h"].append({**first, "id": "77", "X": "0.95", "result": "BlockedShot"})
    assert len(normalize_match_page(raw, 1000).shots["h"]) == 3


# ------------------------------------------------------------------ the season it is in


def test_the_players_totals_lose_the_second_copy():
    ls = counted_once(season(), [normalize_match_page(twice(raw_match_page()), 1000)])
    ann = next(p for p in ls.players if p.id == 101)
    assert (ann.games, ann.minutes, ann.goals, ann.npg, ann.shots, ann.repeated) == (7, 550, 5, 4, 21, 1)
    assert ann.xg == pytest.approx(4.5) and ann.npxg == pytest.approx(3.7) and ann.xgchain == pytest.approx(5.7)
    assert next(p for p in ls.players if p.id == 102) == next(p for p in season().players if p.id == 102)            # he is not on that page


def test_a_repeated_penalty_leaves_the_numbers_without_penalties_alone():
    raw = raw_match_page()
    raw["shots"]["h"][0]["situation"] = "Penalty"
    ann = next(p for p in counted_once(season(), [normalize_match_page(twice(raw), 1000)]).players if p.id == 101)
    assert ann.goals == 5 and ann.npg == 5 and ann.xg == pytest.approx(4.5) and ann.npxg == pytest.approx(4.0)


def test_the_clubs_get_the_match_once():
    page = normalize_match_page(twice(raw_match_page()), 1000)
    before, ls = season(), counted_once(season(), [page])
    f = next(f for f in ls.fixtures if f.id == 1000)
    assert f.hxg == pytest.approx(0.4) and f.axg == pytest.approx(0.65) and (f.hg, f.ag) == (0, 1)
    home = next(m for m in ls.teams[f.home].history if m.match_id == 1000)
    away = next(m for m in ls.teams[f.away].history if m.match_id == 1000)
    assert (home.xg, home.xga, home.npxg, home.npxga) == pytest.approx((0.4, 0.65, 0.4, 0.65)) and (away.xg, away.xga) == pytest.approx((0.65, 0.4))
    assert (home.deep, home.deep_allowed) == (5, 4) and home.ppda == pytest.approx(10.0) and home.ppda_def == 20
    win, draw, _loss = outcome_probs(poisson_binomial([0.3, 0.1]), poisson_binomial([0.6, 0.05]))
    assert home.xpts == pytest.approx(3 * win + draw) and home.xpts + away.xpts == pytest.approx(3 - draw)
    others = [m for m in before.teams[f.home].history if m.match_id != 1000]
    assert [m for m in ls.teams[f.home].history if m.match_id != 1000] == others and len(ls.teams[f.home].history) == len(others) + 1


def test_a_season_understat_has_put_right_itself_is_left_alone():
    raw = league_with_it_twice()
    raw["dates"][0]["xG"] = {"h": "0.4", "a": "0.65"}                          # the stored page still has it twice, the totals no longer do
    ls = season(raw)
    assert counted_once(ls, [normalize_match_page(twice(raw_match_page()), 1000)]) is ls


def test_a_season_without_such_a_match_is_the_same_object():
    ls = season()
    assert counted_once(ls, [normalize_match_page(raw_match_page(), 1000)]) is ls and counted_once(ls, []) is ls


# ------------------------------------------------------------------ a player's own page


def test_a_players_own_page_counts_the_match_once():
    raw = raw_player_page()
    game = {"id": "1000", "season": "2025", "date": "2025-08-16", "h_team": "Alpha FC", "a_team": "Beta United", "position": "FW", "time": "90", "goals": "1", "npg": "1",
            "shots": "1", "xG": "0.35", "npxG": "0.35", "xA": "0", "assists": "0", "key_passes": "0", "xGChain": "0.4", "xGBuildup": "0"}
    rest = [{**game, "id": str(2000 + n), "goals": "0"} for n in range(6)]
    raw["matches"] = [{**game, "roster_id": "1"}, {**game, "roster_id": "2"}, *rest]              # 8 rows for 7 matches, and "games": 8 in the season's row
    raw["shots"].append({**raw["shots"][0], "id": "9101"})
    page = normalize_player_page(raw, 101)
    assert [s.id for s in page.shots] == [9002, 9001]
    before, now = page.career
    assert (before.season, before.games, before.goals) == (2024, 30, 15)
    assert (now.games, now.minutes, now.goals, now.npg, now.shots) == (7, 550, 5, 4, 21) and now.xg == pytest.approx(4.45) and now.xgchain == pytest.approx(5.7)
    assert page.positions_minutes[2025] == [{"position": "FW", "games": 7, "minutes": 550}]


def test_a_players_season_row_that_does_not_hold_the_repeat_is_left_alone():
    raw = raw_player_page()
    game = {"id": "1000", "season": "2025", "h_team": "Alpha FC", "a_team": "Beta United", "position": "FW", "time": "90", "goals": "1", "xG": "0.35"}
    raw["matches"] = [{**game, "roster_id": "1"}, {**game, "roster_id": "2"}, *({**game, "id": str(2000 + n)} for n in range(7))]     # 9 rows, 8 matches, "games": 8
    page = normalize_player_page(raw, 101)
    assert page.career[-1].games == 8 and page.positions_minutes[2025][0]["games"] == 8


# ------------------------------------------------------------------ in the app


class Twice(FakeProvider):
    """Understat with match 1000 published twice, in the league's totals and on its own page."""

    def __init__(self):
        super().__init__(league_with_it_twice())

    async def match(self, match_id):
        raw = await super().match(match_id)
        return twice(raw) if int(match_id) == 1000 else raw


def test_every_page_counts_it_once_as_soon_as_the_page_of_the_match_is_stored(tmp_path):
    async def go():
        wb = Workbench(Settings(data_dir=tmp_path, min_interval=0, page_pace=0), provider=Twice(), today=TODAY)
        wb.enricher.schedule_rosters = lambda targets: 0
        try:
            async def ann():
                scout = await wb.scout.players(["EPL"], [2025])
                row = next(r for r in scout["rows"] if r["id"] == 101)
                return {k: row["v"][scout["keys"].index(k)] for k in ("games", "minutes", "goals")}

            assert await ann() == {"games": 8, "minutes": 640, "goals": 6}                    # nothing says so yet
            await wb.repo.match(1000)
            assert await ann() == {"games": 7, "minutes": 550, "goals": 5}
            ls = (await wb.seasons.load("EPL", 2025)).data
            assert (await wb.seasons.load("EPL", 2025)).data is ls and wb.fill.cached("EPL", 2025) is ls      # worked out once, not on every read
            table = (await wb.team.page("EPL", 2025, "Alpha FC"))["profile"]
            assert next(m for m in table["matches"] if m["match_id"] == 1000)["xg"] == 0.4
        finally:
            await wb.close()

    asyncio.run(go())


def test_which_matches_are_there_twice_is_looked_up_once_and_remembered(tmp_path, monkeypatch):
    async def go():
        wb = Workbench(Settings(data_dir=tmp_path, min_interval=0, page_pace=0), provider=Twice(), today=TODAY)
        try:
            await wb.repo.league("EPL", 2025)
            for mid in (1000, 1001, 1002):
                await wb.repo.match(mid)
            read = []
            real = wb.repo.cached_match
            monkeypatch.setattr(wb.repo, "cached_match", lambda mid: read.append(mid) or real(mid))
            book = MatchBook(wb.repo)
            assert book.twice() == {1000} and sorted(read) == [1000, 1001, 1002]
            assert book.twice() == {1000} and len(read) == 3                                # nothing new: no page is read again
            await wb.repo.match(1003)
            assert book.twice() == {1000} and read[3:] == [1003]                            # only the new one is
        finally:
            await wb.close()

    asyncio.run(go())
