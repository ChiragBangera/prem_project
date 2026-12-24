"""The Seasons tab of a player: his latest season says what the rest of his page says, and the seasons stored here fill in when his own page is missing.

The league is the four-club one of ``conftest``; Ann Striker (101) has 8 games in Understat's table."""

from __future__ import annotations

import dataclasses

import pytest

from app.analytics.player_detail import career_rows, career_seasons
from app.data.models import CareerSeason, PlayerSeason
from app.data.normalize import normalize_player_page
from app.errors import UpstreamError
from app.insights.player import player_insights
from app.workbench.fill import OFFSET

from .conftest import FakeProvider, raw_league, raw_player_page
from .test_counted_once import league_with_it_twice, twice
from .test_fill import SEASON, going, listed, page
from .test_insights import prow

NUMBERS = {"minutes": 450, "goals": 3, "npg": 2, "assists": 1, "shots": 12, "key_passes": 4, "yellow": 0, "red": 0, "xg": 2.5, "npxg": 1.75, "xa": 0.5, "xgchain": 3.0, "xgbuildup": 1.0}


def his(season: int, team: str, games: int, **kw) -> CareerSeason:
    return CareerSeason(**{**NUMBERS, "season": season, "team": team, "position": "F", "games": games, **kw})


def table(season: int, teams: list[str], games: int, **kw) -> PlayerSeason:
    return PlayerSeason(**{**NUMBERS, "id": 101, "name": "Ann Striker", "season": season, "teams": teams, "position": "F", "games": games, "league": "EPL", **kw})


class Page(FakeProvider):
    """Understat with a league table for every season asked for, and a page of his that was read when he had played ``games`` this season
    (``None``: the page does not answer)."""

    def __init__(self, league, games: int | None):
        super().__init__(league)
        self.games = games

    async def player(self, player_id):
        self.calls.append(("player", player_id))
        if self.games is None:
            raise UpstreamError("Understat is down for maintenance.")
        raw = raw_player_page()
        raw["groups"]["season"].append({**raw["groups"]["season"][1], "season": str(SEASON), "games": str(self.games), "time": str(80 * self.games), "goals": "2"})
        return raw


def add_later_matches(wb, raw):
    """WhoScored has four finished matches Understat lacks; Ann plays (and scores twice) in the ones Alpha FC hosts."""
    wb.events.put_list("EPL", SEASON, listed(raw, done=6))
    for n in range(6):
        d = raw["dates"][n]
        mine = d["h"]["title"] == "Alpha FC"
        doc = page(d["h"]["title"], d["a"]["title"], d["datetime"], striker="Ann Striker" if mine else f"Else {n}", sid=1 if mine else 10 + n)
        doc["score"] = doc["ftScore"] = "2 : 1" if n >= 2 else f"{d['goals']['h']} : {d['goals']['a']}"
        wb.events.ingest("EPL", SEASON, 500 + n, doc)


# ------------------------------------------------------------------ which row a season gets


def test_a_season_his_own_page_is_behind_on_comes_from_the_league_table():
    rows = career_seasons([his(2025, "Alpha FC", 30), his(2026, "Alpha FC", 5)], [table(2025, ["Alpha FC"], 30), table(2026, ["Alpha FC"], 16, minutes=1347)])
    assert [(r.season, r.games, r.minutes) for r in rows] == [(2025, 30, 450), (2026, 16, 1347)]


def test_his_own_page_is_kept_where_it_has_as_much():
    own = [his(2025, "Alpha FC", 12), his(2025, "Beta United", 10), his(2026, "Alpha FC", 6)]
    assert career_seasons(own, [table(2025, ["Alpha FC", "Beta United"], 22), table(2026, ["Alpha FC"], 5)]) == own      # each club of a move keeps its line


def test_a_table_that_counts_a_repeated_match_twice_does_not_replace_his_corrected_page():
    raw = raw_player_page()
    game = {"season": "2025", "h_team": "Alpha FC", "a_team": "Beta United", "position": "FW", "time": "80"}
    raw["matches"] = [{**game, "id": "1000"}, *({**game, "id": str(1000 + n)} for n in range(7))]                    # 8 lines for 7 matches
    own = normalize_player_page(raw, 101).career
    assert own[-1].games == 7
    assert career_seasons(own, [table(2025, ["Alpha FC"], 8)]) == own                                                 # the table still says 8
    assert career_seasons(own, [table(2025, ["Alpha FC"], 9)])[-1].games == 9


def test_his_page_a_match_behind_a_table_that_was_put_right_is_replaced():
    own = [his(2026, "Alpha FC", 7, repeated=1)]                                                                      # 8 lines for 7 matches
    assert [r.games for r in career_seasons(own, [table(2026, ["Alpha FC"], 8, repeated=1)])] == [8]                  # 9 lines for 8 matches: one more was played
    assert career_seasons(own, [table(2026, ["Alpha FC"], 7, repeated=1)]) == own


def test_a_move_during_the_season_is_one_row_when_the_table_is_ahead_and_other_leagues_stay():
    own = [his(2026, "Alpha FC", 5), his(2026, "Lyon", 3)]
    rows = career_seasons(own, [table(2026, ["Alpha FC", "Beta United"], 14)])
    assert [(r.team, r.games) for r in rows] == [("Lyon", 3), ("Alpha FC / Beta United", 14)]


def test_without_a_page_of_his_own_the_stored_tables_are_his_seasons_oldest_first():
    rows = career_seasons([], [table(2026, ["Alpha FC"], 16), table(2024, ["Beta United"], 20)])
    assert [(r.season, r.team, r.games) for r in rows] == [(2024, "Beta United", 20), (2026, "Alpha FC", 16)]


# ------------------------------------------------------------------ what xG covers


def test_xg_is_set_against_the_matches_that_have_it():
    window = {"games": 5, "minutes": 450, "goals": 3, "npg": 2, "assists": 1, "shots": 12, "key_passes": 4, "yellow": 0, "red": 0}
    row = career_rows(career_seasons([], [table(2026, ["Alpha FC"], 16, minutes=1440, goals=9, shots=48, window=window)]))[0]
    assert (row["games"], row["minutes"], row["goals"], row["xg"]) == (16, 1440, 9, 2.5) and (row["xg_games"], row["xg_minutes"]) == (5, 450)
    assert row["npxg90"] == pytest.approx(0.35) and row["xa90"] == pytest.approx(0.1) and row["g_xg"] == pytest.approx(0.5)      # 1.75 in 450 minutes; 3 goals, not 9
    assert row["shots90"] == pytest.approx(3.0) and row["goals90"] == pytest.approx(0.562, abs=1e-3)                             # counts cover every match


def test_a_season_without_xg_is_blank_not_zero():
    none = dict.fromkeys(("games", "minutes", "goals", "npg", "assists", "shots", "key_passes", "yellow", "red"), 0)
    row = career_rows(career_seasons([], [table(2026, ["Alpha FC"], 9, xg=0.0, npxg=0.0, xa=0.0, xgchain=0.0, xgbuildup=0.0, window=none)]))[0]
    assert all(row[k] is None for k in ("xg", "npxg", "xa", "npxg90", "xa90", "xgchain90", "xgbuildup90", "g_xg", "contrib90")) and row["goals"] == 3 and row["xg_games"] == 0


def test_a_season_understat_has_in_full_covers_all_its_games():
    row = career_rows([his(2025, "Alpha FC", 30)])[0]
    assert (row["xg_games"], row["xg_minutes"]) == (30, 450)


def test_a_trend_between_seasons_needs_enough_minutes_with_xg():
    old = {"season": 2025, "minutes": 2000, "xg_minutes": 2000, "npxg90": 0.30, "xa90": 0.1, "xgbuildup90": 0.1}
    before = {**old, "season": 2024, "npxg90": 0.29}
    now = {**old, "season": 2026, "minutes": 1347, "xg_minutes": 450, "npxg90": 0.9}
    assert "player.7.trend" not in {i.id for i in player_insights(prow(age=27), career=[before, old, now])}
    assert "player.7.trend" in {i.id for i in player_insights(prow(age=27), career=[before, old, {**now, "xg_minutes": 900}])}


# ------------------------------------------------------------------ the page


def test_the_latest_season_says_what_the_top_of_the_page_says(tmp_path):
    raw = raw_league(played=2)

    async def body(wb):
        await wb.seasons.full("EPL", SEASON)
        add_later_matches(wb, raw)
        detail = (await wb.player.page(101, "EPL", SEASON))["detail"]
        now, p, t = detail["career"][-1], detail["player"], detail["totals"]
        assert now["season"] == SEASON and p["games"] > 8                                     # his page stopped at 5, Understat's table at 8
        assert (now["games"], now["minutes"], now["goals"], now["assists"], now["shots"]) == (p["games"], p["minutes"], t["goals"], t["assists"], t["shots"])
        assert now["xg"] == t["xg"] and now["g_xg"] == t["g_xg"] and now["xg_games"] == 8 and now["xg_minutes"] == p["xg_minutes"]
        assert [r["season"] for r in detail["career"]] == [2024, 2025, SEASON] and detail["career_own"] is True

    going(tmp_path, Page(raw, games=5), body)


def test_stored_seasons_fill_in_when_his_page_cannot_be_read_and_nothing_is_fetched_for_it(tmp_path):
    async def body(wb):
        for season in (2024, 2025, SEASON):
            await wb.repo.league("EPL", season)
        wb.provider.calls.clear()
        body = await wb.player.page(101, "EPL", SEASON)
        detail = body["detail"]
        assert [r["season"] for r in detail["career"]] == [2024, 2025, SEASON] and detail["career_own"] is False
        assert {(r["team"], r["games"], r["xg"]) for r in detail["career"]} == {("Alpha FC", 8, 4.8)}
        assert not [c for c in wb.provider.calls if c[0] == "league"]
        assert "on this computer" in body["meta"]["warnings"][0] and "down for maintenance" in body["meta"]["warnings"][0]

    going(tmp_path, Page(raw_league(), games=None), body)


def test_a_past_season_stored_only_part_of_the_way_is_left_out(tmp_path):
    async def body(wb):
        wb.provider.league_payload = raw_league(played=4)
        await wb.repo.league("EPL", 2024)                                                    # read in the autumn of 2024 and never again
        wb.provider.league_payload = raw_league()
        for season in (2025, SEASON):
            await wb.repo.league("EPL", season)
        detail = (await wb.player.page(101, "EPL", SEASON))["detail"]
        assert [r["season"] for r in detail["career"]] == [2025, SEASON]

    going(tmp_path, Page(raw_league(), games=None), body)


def test_a_match_published_twice_counts_once_in_a_past_season_too(tmp_path):
    class Twice(Page):
        async def match(self, match_id):
            return twice(await super().match(match_id))

    async def body(wb):
        wb.provider.league_payload = league_with_it_twice()
        await wb.repo.league("EPL", 2025)
        wb.provider.league_payload = raw_league()
        await wb.repo.league("EPL", SEASON)
        assert [r["games"] for r in (await wb.player.page(101, "EPL", SEASON))["detail"]["career"]] == [8, 8]        # nothing says so yet
        await wb.repo.match(1000)
        assert (await wb.player.page(101, "EPL", SEASON))["detail"]["career"][0]["games"] == 7

    going(tmp_path, Twice(raw_league(), games=None), body)


def test_someone_understat_does_not_know_has_the_season_whoscored_gives_him(tmp_path):
    raw = raw_league(played=2)

    async def body(wb):
        await wb.seasons.full("EPL", SEASON)
        add_later_matches(wb, raw)
        ls = (await wb.seasons.full("EPL", SEASON)).data
        new = next(p for p in ls.players if p.id >= OFFSET)
        rows = (await wb.player.page(new.id, "EPL", SEASON))["detail"]["career"]
        assert [(r["season"], r["games"], r["minutes"], r["xg"]) for r in rows] == [(SEASON, new.games, new.minutes, None)]

    going(tmp_path, Page(raw, games=None), body)


def last_season(name: str, club: str, *, also: str | None = None) -> dict:
    """Last season's table with one more man in it, 21 games for this club (and a namesake elsewhere, when ``also`` names his club)."""
    raw = raw_league()
    him = {**raw["players"][0], "player_name": name, "games": "21"}
    raw["players"] += [{**him, "id": "150", "team_title": club}, *([{**him, "id": "151", "team_title": also}] if also else [])]
    return raw


def newcomers_games(tmp_path, before: dict, prepare=lambda wb: None) -> list[int]:
    """The games in each row of Nia Newcomer, who goes by WhoScored's id (3) this season, given last season's table."""
    raw, out = raw_league(played=2), []

    async def body(wb):
        wb.provider.league_payload = before
        await wb.repo.league("EPL", 2025)
        wb.provider.league_payload = raw
        await wb.seasons.full("EPL", SEASON)
        add_later_matches(wb, raw)
        prepare(wb)
        out.extend(r["games"] for r in (await wb.player.page(OFFSET + 3, "EPL", SEASON))["detail"]["career"])

    going(tmp_path, Page(raw, games=None), body)
    return out


def test_a_regular_who_missed_the_start_of_the_season_keeps_his_earlier_seasons(tmp_path):
    assert newcomers_games(tmp_path, last_season("Nia Newcomer", "Alpha FC"))[:-1] == [21]                    # his exact name, at a club he still plays for


@pytest.mark.parametrize("before", [last_season("Nia Newcomer", "Racing Elsewhere"), last_season("Nia Newcomer", "Alpha FC", also="Beta United"), last_season("Nia Neumann", "Alpha FC")],
                         ids=["another club", "two of that name", "another name"])
def test_a_likeness_that_proves_nothing_gives_him_no_earlier_season(tmp_path, before):
    assert len(newcomers_games(tmp_path, before)) == 1


def test_whoscoreds_own_id_in_an_earlier_season_settles_who_he_is(tmp_path):
    def linked(wb):
        d = raw_league()["dates"][0]
        wb.events.ingest("EPL", 2025, 900, page(d["h"]["title"], d["a"]["title"], d["datetime"]))
        wb.links.set_override("EPL", 2025, "players", 3, 150)

    assert newcomers_games(tmp_path, last_season("N. Neumann", "Racing Elsewhere"), linked)[:-1] == [21]


def test_the_rows_are_copies_and_leave_the_table_alone():
    p = table(2026, ["Alpha FC"], 16)
    before = dataclasses.replace(p)
    career_rows(career_seasons([his(2026, "Alpha FC", 5)], [p]))
    assert p == before
