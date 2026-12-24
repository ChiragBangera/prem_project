"""A season Understat is behind on, or was never read for, kept going from WhoScored: the match list, the added matches, and what every page makes of them.

The league is the four-club one of ``conftest`` (Alpha FC, Beta United, Gamma City, Delta Town), so every total can be worked out by hand."""

from __future__ import annotations

import asyncio
import json
import math
import os
from datetime import UTC, date, datetime

import pytest

from app.analytics.table import rolling
from app.config import Settings
from app.data.rosters import BODY_VERSION
from app.data.store import Store
from app.errors import UpstreamError
from app.events import matchlist as ML
from app.events.fetch import drop_changed_months, list_is_fresh, read_results
from app.workbench import Workbench
from app.workbench.fill import OFFSET

from .conftest import FakeProvider, raw_league
from .events_kit import AWAY, end, ev, match, player

SEASON = 2026
TODAY = date(2026, 10, 2)


def listed(raw: dict, *, done: int = 0, moved: dict[int, str] | None = None) -> list[dict]:
    """WhoScored's match list for a raw Understat league: game ids are 500 + n, the first ``done`` matches are over (2-1 each)."""
    rows = []
    for n, d in enumerate(raw["dates"]):
        over = n < done
        rows.append({"game": 500 + n, "dt": (moved or {}).get(n, d["datetime"]), "home": d["h"]["title"], "away": d["a"]["title"], "home_id": 1, "away_id": 2,
                     "hg": 2 if over else None, "ag": 1 if over else None, "done": over})
    return rows


def page(home: str, away: str, day: str, *, striker="Ann Striker", sid=1) -> dict:
    """A finished match, 2-1: one side's striker scores twice (one a penalty) from four shots, and is booked."""
    shots = [ev("Goal", sid, x=90, minute=10), ev("Goal", sid, x=88, minute=30, quals=("Penalty",)), ev("SavedShot", sid, x=80, minute=40), ev("MissedShots", sid, x=70, minute=50)]
    filler = [ev("Pass", 2, minute=m) for m in range(1, 60)]
    goal = [ev("Goal", 51, team=AWAY, x=90, minute=70), ev("Card", sid, minute=80, cardType={"displayName": "Yellow", "value": 1}), end(90)]
    doc = match([*shots, *filler, *goal], home=home, away=away, score="2 : 1",
                home_players=[player(sid, name=striker, position="FW"), player(2, name="Bo Playmaker"), player(3, name="Nia Newcomer", position="DC")],
                away_players=[player(51, team_side="away", name="Olga Other", position="FW")])
    return {**doc, "startTime": day.replace(" ", "T")}


class Down(FakeProvider):
    """Understat with its holding page up."""

    async def league(self, league, season):
        self.calls.append(("league", league, season))
        raise UpstreamError("Understat is down for maintenance.")


def make(tmp_path, provider, **kw):
    wb = Workbench(Settings(data_dir=tmp_path, min_interval=0, page_pace=0, **kw), provider=provider, today=TODAY)
    wb.enricher.schedule_rosters = lambda targets: 0
    return wb


def going(tmp_path, provider, body, combine_sources=True):
    async def go():
        wb = make(tmp_path, provider, combine_sources=combine_sources)
        try:
            await body(wb)
        finally:
            await wb.close()

    asyncio.run(go())


# ------------------------------------------------------------------ the match list


def test_the_list_keeps_a_score_only_once_the_match_is_over_and_one_row_per_match():
    rows = ML.from_schedule([
        {"game_id": 1, "date": "2026-10-10 11:30:00", "home_team": "Arsenal", "away_team": "Leeds", "home_team_id": 13, "away_team_id": 19, "home_score": 2, "away_score": 1, "status": 6},
        {"game_id": 2, "date": "2026-10-10 14:00:00", "home_team": "PSG", "away_team": "Lyon", "home_score": 1, "away_score": 0, "status": 3},          # in play: the list shows the score so far
        {"game_id": 3, "date": "2026-11-01 14:00:00", "home_team": "A", "away_team": "B", "home_score": math.nan, "away_score": math.nan, "status": 1},
        {"game_id": 3, "date": "2026-12-01 14:00:00", "home_team": "A", "away_team": "B", "home_score": None, "away_score": None, "status": 1},         # moved: it is in two months' files
        {"game_id": None, "date": "x", "home_team": "", "away_team": ""},
    ])
    assert [(r["game"], r["hg"], r["ag"], r["done"]) for r in rows] == [(1, 2, 1, True), (2, None, None, False), (3, None, None, False)]
    assert rows[2]["dt"] == "2026-12-01 14:00:00"
    assert ML.club("PSG") == "Paris Saint Germain" and ML.club("Arsenal") == "Arsenal" and ML.short("Manchester City") == "MCI" and ML.short("Lyon") == "LYO"


def test_a_half_read_list_never_replaces_a_whole_one(store):
    rows = listed(raw_league(), done=2)
    assert ML.put(store, "EPL", SEASON, rows, fetched_at=100.0)
    assert not ML.put(store, "EPL", SEASON, rows[:3]) and not ML.put(store, "EPL", SEASON, [])
    assert len(ML.get(store, "EPL", SEASON)["rows"]) == len(rows) and ML.stamp(store, "EPL", SEASON) == 100.0 and ML.seasons(store) == [("EPL", SEASON)]


def month(path, matches):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"tournaments": [{"matches": [
        {"id": g, "startTimeUtc": f"{dt}Z", "homeTeamName": "A", "awayTeamName": "B", "status": 6 if over else 1, "homeScore": 1 if over else None, "awayScore": 0 if over else None}
        for g, dt, over in matches]}]}))


def test_the_lists_already_on_disk_are_adopted_without_a_request(tmp_path, store):
    folder = tmp_path / "soccerdata" / "data" / "WhoScored" / "matches"
    month(folder / "ENG-Premier League_2627_1_9.json", [(1, "2026-10-03T14:00:00", True)])
    month(folder / "ENG-Premier League_2627_1_10.json", [(2, "2026-11-03T14:00:00", False)])
    (folder / "ENG-Premier League_2627_1_11.json").write_text("<html>connection interrupted</html>")
    assert ML.import_files(store, tmp_path) == 1 and [r["game"] for r in ML.get(store, "EPL", SEASON)["rows"]] == [1, 2]
    assert ML.import_files(store, tmp_path) == 0                                      # nothing newer on disk


class Files:
    """The list reader's folder, and which months it is asked to download again."""

    def __init__(self, tmp_path):
        self.data_dir = tmp_path


def test_only_the_months_that_can_have_changed_are_read_again(tmp_path):
    now = datetime(2026, 10, 15, tzinfo=UTC).timestamp()
    name = tmp_path / "matches" / "ENG-Premier League_2627_1_{}.json"
    over, current, far = (type(name)(str(name).format(m)) for m in (8, 9, 4))
    month(over, [(1, "2026-09-03T14:00:00", True)])
    month(current, [(2, "2026-10-03T14:00:00", True), (3, "2026-10-20T14:00:00", False)])
    month(far, [(4, "2027-05-03T14:00:00", False)])
    for p in (over, current, far):
        os.utime(p, (now - 86400, now - 86400))
    assert drop_changed_months(Files(tmp_path), "EPL", SEASON, now=now) == 1 and over.exists() and far.exists() and not current.exists()
    assert drop_changed_months(Files(tmp_path), "EPL", SEASON, now=now + 8 * 86400) == 1 and not far.exists() and over.exists()    # far off: looked at once a week


def test_a_stored_list_is_out_of_date_as_soon_as_a_match_on_it_has_ended():
    kick = datetime(2026, 10, 3, 14, tzinfo=UTC).timestamp()
    book = {"at": kick - 3600, "rows": [{"dt": "2026-10-03 14:00:00", "done": False}]}
    assert list_is_fresh(book, kick + 3600) and not list_is_fresh(book, kick + 2.5 * 3600)             # in play, then over
    assert not list_is_fresh(book, kick + 7 * 3600) and not list_is_fresh(None, kick)
    assert list_is_fresh({**book, "at": kick + 3 * 3600}, kick + 4 * 3600)                             # read after it ended (postponed, say): fine until it is old


def test_reading_only_the_results_stores_the_list_and_no_match(tmp_path):
    from .test_events_fetch import FakeReader, games

    store = Store(tmp_path / "s.sqlite")
    try:
        from app.events.store import EventStore

        rows = [{**g, "date": f"{g['date']} 14:00:00"} for g in games(3, unplayed=1)]
        events, reader = EventStore(store), FakeReader(rows, tmp_path)
        rows = read_results(events, "EPL", 2025, data_dir=tmp_path, reader=reader)
        assert len(rows) == 4 and sum(r["done"] for r in rows) == 3 and reader.event_calls == [] and events.match_ids("EPL", 2025) == []
    finally:
        store.close()


# ------------------------------------------------------------------ Understat has nothing: WhoScored's fixtures stand in


def test_without_understat_every_page_works_from_whoscored_and_says_no_xg(tmp_path):
    raw = raw_league()

    async def body(wb):
        with pytest.raises(UpstreamError):
            await wb.briefing.page("EPL", SEASON)                                      # neither source: the error says why
        assert wb.events.put_list("EPL", SEASON, listed(raw, done=6))
        for n in range(4):                                                            # four of the six finished matches have been read
            d = raw["dates"][n]
            assert wb.events.ingest("EPL", SEASON, 500 + n, page(d["h"]["title"], d["a"]["title"], d["datetime"], sid=100 + n, striker=f"Striker {n}")) == "final"

        league = await wb.league.page("EPL", "auto")                                  # "auto" finds the season though Understat has no match of it
        assert league["scope"]["season"] == SEASON and league["results_fallback"]["matches"] == 6
        assert sum(r["pts"] for r in league["results_fallback"]["table"]) == 18 and {r["played"] for r in league["results_fallback"]["table"]} == {3}
        assert league["meta"]["source"] == "whoscored" and "down for maintenance" in league["meta"]["error"]
        brief = await wb.briefing.page("EPL", SEASON)
        assert brief["results_coverage"]["matches"] == 6 and len(brief["recent"]) == 6 and len(brief["table"]) == 4

        matches = await wb.matches.season("EPL", SEASON)
        cards = [m for r in matches["rounds"] for m in r["matches"]]
        assert sum(1 for m in cards if m.get("result")) == 6 and sum(1 for m in cards if m.get("scorers")) == 4          # the other two have their score
        assert all(m["hxg"] is None for m in cards)
        report = await wb.matches.report(OFFSET + 500, "EPL", SEASON)
        assert report["report"]["has_xg"] is False and report["report"]["fixture"]["hg"] == 2
        unread = await wb.matches.live(OFFSET + 505, "EPL", SEASON)
        assert unread["read"] is None and unread["result"] == [2, 1] and unread["phase"] == "full_time"                # its page is not read yet, its score is known
        assert (await wb.matches.live(OFFSET + 507, "EPL", SEASON))["result"] is None                                  # still to be played

        home = raw["dates"][0]["h"]["title"]
        squad = {"v": BODY_VERSION, "league": "EPL", "season": SEASON, "fetched": 1.0, "pending": [], "sparse": False,
                 "teams": [{"id": "1", "name": home, "players": [{"id": "9", "name": "Striker 0", "alt": [], "dob": "2000-10-02", "pos": "F"}]}]}
        wb.store.put("roster", f"EPL:{SEASON}", squad, source="espn")
        asked: list[int] = []
        wb.enricher.schedule_roles = lambda ids, limit=0: asked.extend(ids)
        scout = await wb.scout.players(["EPL"], [SEASON])
        assert [r["dob"] for r in scout["rows"] if r["name"] == "Striker 0"] == ["2000-10-02"]                    # his squad list finds him without Understat
        assert not [i for i in asked if i >= OFFSET]                                                             # Understat is not asked where they play
        assert [s["linked"] for s in await wb.ages.status()] == [1]
        keys = scout["keys"]
        rows = {r["name"]: r for r in scout["rows"]}
        first = rows["Striker 0"]
        value = lambda r, k: r["v"][keys.index(k)]  # noqa: E731
        assert first["id"] == OFFSET + 100 and value(first, "goals") == 2 and value(first, "npg") == 1 and value(first, "shots") == 4 and value(first, "yellow") == 1
        assert value(first, "minutes") == 90 and first["group"] == "ATT" and value(first, "goals90") == pytest.approx(2.0) and value(first, "starts") == 1
        assert all(value(first, k) is None for k in ("xg", "npxg", "npxg90", "xgps", "g_xg", "g_xg_z", "xa90", "output"))              # unknown, never zero
        assert value(first, "sot") == 3                                                                                               # counts of shots are real

        teams = await wb.scout.teams(["EPL"], [SEASON])
        side = teams["rows"][0]
        assert side["matches"] == 3 and side["v"][teams["keys"].index("pts")] is not None and side["v"][teams["keys"].index("xg_pg")] is None

        team = await wb.team.page("EPL", SEASON, "Alpha FC")
        assert team["profile"]["team"]["played"] == 3 and team["profile"]["matches"][0]["xg"] is None and team["profile"]["concentration"] is None
        assert team["scope"]["coverage"]["standin"] and team["scope"]["coverage"]["with_xg"] == 0
        mine = await wb.player.page(OFFSET + 100, "EPL", SEASON)
        assert mine["detail"]["totals"]["goals"] == 2 and mine["detail"]["totals"]["xg"] is None and "Understat" in mine["meta"]["warnings"][0]
        assert len(mine["detail"]["shots"]) == 4 and all(x["xg"] is None for x in mine["detail"]["shots"]) and mine["detail"]["finishing"] is None   # his shots, unrated
        assert not any(c[0] == "player" for c in wb.provider.calls)                     # Understat is never asked for a page under WhoScored's id
        trend = await wb.player.trend(OFFSET + 100, "EPL", SEASON)
        assert trend["available"] and 2.0 in trend["series"]["goals"]["m"] and "npxg90" not in trend["series"]
        assert (await wb.search.query("striker 0"))["players"][0]["id"] == OFFSET + 100
        both = await wb.compare.teams("EPL", SEASON, "Alpha FC", "Beta United")
        assert both["metrics"][0]["a"] is not None
        shots = await wb.team.shots("EPL", SEASON, "Alpha FC")
        assert shots["coverage"] == [4, 6]

    going(tmp_path, Down(), body)


def test_a_source_that_is_down_is_not_asked_again_for_every_page(tmp_path):
    async def body(wb):
        wb.events.put_list("EPL", SEASON, listed(raw_league(), done=6))
        for _ in range(5):
            await wb.league.page("EPL", SEASON)
        assert len([c for c in wb.provider.calls if c[0] == "league"]) == 1

    going(tmp_path, Down(), body)


# ------------------------------------------------------------------ Understat is behind: only what it lacks is added


def behind(played=2):
    return raw_league(played=played)


def test_what_understat_lacks_is_added_once_and_xg_covers_only_its_own_matches(tmp_path):
    raw = behind(played=2)

    async def body(wb):
        plain = await wb.scout.players(["EPL"], [SEASON])
        before = {r["name"]: r for r in plain["rows"]}["Ann Striker"]
        wb.events.put_list("EPL", SEASON, listed(raw, done=4))
        for n in range(4):       # two that Understat has too, and two it lacks
            d = raw["dates"][n]
            doc = page(d["h"]["title"], d["a"]["title"], d["datetime"], striker="Ann Striker" if d["h"]["title"] == "Alpha FC" else f"Else {n}", sid=1 if d["h"]["title"] == "Alpha FC" else 10 + n)
            doc["score"] = doc["ftScore"] = "2 : 1" if n >= 2 else f"{d['goals']['h']} : {d['goals']['a']}"
            wb.events.ingest("EPL", SEASON, 500 + n, doc)
        after = await wb.scout.players(["EPL"], [SEASON])
        keys, rows = after["keys"], {r["name"]: r for r in after["rows"]}
        value = lambda r, k: r["v"][keys.index(k)]  # noqa: E731
        ann = rows["Ann Striker"]
        extra = sum(1 for n in (2, 3) if raw["dates"][n]["h"]["title"] == "Alpha FC")
        assert ann["id"] == 101 and value(ann, "goals") == 6 + 2 * extra and value(ann, "minutes") == 640 + 90 * extra and value(ann, "games") == 8 + extra
        for k in ("xg", "npxg", "npxg90", "xgps", "g_xg", "g_xg_z", "xgchain90", "xa90"):
            assert value(ann, k) == value(before, k), k                                                    # Understat's numbers, against Understat's minutes, goals and shots
        assert value(ann, "goals90") == pytest.approx(90 * (6 + 2 * extra) / (640 + 90 * extra), abs=1e-3)

        ls = (await wb.seasons.full("EPL", SEASON)).data
        assert ls.coverage["results"] == 4 and ls.coverage["with_xg"] == 2 and ls.coverage["added"] == 2 and ls.base is not None and ls.base.n_played == 2
        table = (await wb.team.page("EPL", SEASON, "Alpha FC"))["profile"]["team"]
        assert table["played"] == len(ls.teams["Alpha FC"].history) and table["xg_played"] == sum(m.has_xg for m in ls.teams["Alpha FC"].history)
        assert table["xg_pg"] == pytest.approx(table["xg"] / table["xg_played"]) if table["xg_played"] else True
        teams = await wb.scout.teams(["EPL"], [SEASON])
        assert sum(r["v"][teams["keys"].index("played")] for r in teams["rows"]) == 8                       # four matches, two sides each: nothing counted twice

    going(tmp_path, FakeProvider(raw), body)


def test_with_combining_off_a_season_understat_is_behind_on_stays_its_own_and_says_where_it_stops(tmp_path):
    """With ``combine_sources`` off, form and totals stay Understat's: only the Matches page and the match page know newer results."""
    raw = behind(played=2)

    async def body(wb):
        before = await wb.scout.players(["EPL"], [SEASON])
        team = (await wb.team.page("EPL", SEASON, "Alpha FC"))["profile"]["team"]
        wb.events.put_list("EPL", SEASON, listed(raw, done=4))
        d = raw["dates"][2]
        doc = page(d["h"]["title"], d["a"]["title"], d["datetime"])
        doc["score"] = doc["ftScore"] = "2 : 1"
        wb.events.ingest("EPL", SEASON, 502, doc)
        after = await wb.scout.players(["EPL"], [SEASON])
        keys = before["keys"]
        for k in ("goals", "minutes", "games", "shots", "xg"):
            assert [r["v"][keys.index(k)] for r in after["rows"]] == [r["v"][keys.index(k)] for r in before["rows"]], k
        now = await wb.team.page("EPL", SEASON, "Alpha FC")
        assert {k: now["profile"]["team"][k] for k in ("played", "pts", "gf", "ga")} == {k: team[k] for k in ("played", "pts", "gf", "ga")}
        note = now["scope"]["coverage"]
        assert note["combined"] is False and note["newer"] == 2 and note["with_xg"] == 2 and note["as_of"] >= note["xg_as_of"]      # the page says so
        assert after["scope"]["coverage"]["combined"] is False
        shown = [m for r in (await wb.matches.season("EPL", SEASON))["rounds"] for m in r["matches"]]
        assert sum(1 for m in shown if m["played"]) == 2 and sum(1 for m in shown if m.get("result")) == 2                          # the Matches page has all four

    going(tmp_path, FakeProvider(raw), body, combine_sources=False)


def test_a_season_understat_has_in_full_comes_back_untouched(tmp_path):
    raw = raw_league(played=True)

    async def body(wb):
        wb.events.put_list("EPL", SEASON, listed(raw, done=12))
        base = await wb.seasons.load("EPL", SEASON)
        assert (await wb.seasons.full("EPL", SEASON)).data is base.data and base.data.coverage is None

    going(tmp_path, FakeProvider(raw), body)


def test_fixtures_take_the_kickoff_whoscored_lists_and_a_result_counts_before_its_page_is_read(tmp_path):
    raw = behind(played=2)

    async def body(wb):
        wb.events.put_list("EPL", SEASON, listed(raw, done=3, moved={3: "2026-10-11 19:45:00"}))
        ls = (await wb.seasons.load("EPL", SEASON)).data
        assert next(f for f in ls.fixtures if f.id == 1003).dt == "2026-10-11 19:45:00"                     # Understat's schedule still had the old date
        assert wb.auto._finished(ls) >= 3 and [f.id for f in wb.matches.event_results(ls)] == [1002]
        due = wb.fill.rows_by_fixture(ls)
        assert due[1003]["game"] == 503

    going(tmp_path, FakeProvider(raw), body)


def test_someone_starred_under_whoscoreds_id_is_found_again_when_understat_is_back(tmp_path):
    raw = behind(played=2)

    async def body(wb):
        wb.events.put_list("EPL", SEASON, listed(raw, done=4))
        d = raw["dates"][3]
        wb.events.ingest("EPL", SEASON, 503, page("Alpha FC" if d["h"]["title"] == "Alpha FC" else d["h"]["title"], d["a"]["title"], d["datetime"],
                                                  striker="Ann Striker" if d["h"]["title"] == "Alpha FC" else "Someone Else", sid=77))
        home = d["h"]["title"] == "Alpha FC"
        if not home:                                                                                       # give Alpha FC a match of their own to be seen in
            n = next(i for i in (2, 3) if "Alpha FC" in (raw["dates"][i]["h"]["title"], raw["dates"][i]["a"]["title"]))
            e = raw["dates"][n]
            doc = page(e["h"]["title"], e["a"]["title"], e["datetime"], striker="Else")
            side = "home" if e["h"]["title"] == "Alpha FC" else "away"
            doc[side]["players"][0].update(playerId=77, name="Ann Striker")
            doc["events"] = [{**x, "playerId": 77} if x.get("playerId") == (1 if side == "home" else 51) else x for x in doc["events"]]
            wb.events.ingest("EPL", SEASON, 500 + n, doc)
        await wb.seasons.load("EPL", SEASON)
        assert wb.fill.current_id("EPL", SEASON, OFFSET + 77) == 101                                       # Understat's Ann Striker
        page_ = await wb.player.page(OFFSET + 77, "EPL", SEASON)
        assert page_["detail"]["player"]["id"] == 101
        assert wb.fill.current_id("EPL", SEASON, OFFSET + 987654) == OFFSET + 987654                       # nobody Understat knows: he stays who he is
        wb.shortlist.add({"id": OFFSET + 77, "name": "Ann Striker", "league": "EPL", "note": "watch her"})
        wb.shortlist.add({"id": OFFSET + 987654, "name": "Nobody Yet", "league": "EPL"})
        kept = wb.shortlist.items()
        assert [i["id"] for i in kept] == [OFFSET + 987654, 101] and kept[1]["note"] == "watch her"        # moved to her Understat id, note and all
        assert [i["id"] for i in wb.store.kv_get("shortlist")] == [OFFSET + 987654, 101]                   # ... for good

    going(tmp_path, FakeProvider(raw), body)


def test_a_newcomer_who_may_be_someone_understat_spells_differently_is_left_for_a_person(tmp_path):
    raw = behind(played=2)
    raw["players"].append({**raw["players"][0], "id": "177", "player_name": "Anthony Newcomer", "goals": "0"})

    async def body(wb):
        wb.events.put_list("EPL", SEASON, listed(raw, done=4))
        for n in (2, 3):
            d = raw["dates"][n]
            wb.events.ingest("EPL", SEASON, 500 + n, page(d["h"]["title"], d["a"]["title"], d["datetime"], sid=30 + n, striker=f"Else {n}"))
        ls = (await wb.seasons.full("EPL", SEASON)).data
        for club in {raw["dates"][n]["h"]["title"] for n in (2, 3)}:
            names = {p.name for p in ls.players if club in p.teams}
            assert ("Nia Newcomer" in names) == (club != "Alpha FC")                                       # at Alpha FC she may be Anthony Newcomer: not added twice

    going(tmp_path, FakeProvider(raw), body)


# ------------------------------------------------------------------ small pieces


def test_a_rolling_mean_is_unknown_while_its_window_holds_an_unknown():
    assert rolling([1.0, 2.0, math.nan, 4.0, 5.0, 6.0], 2) == [None, 1.5, None, None, 4.5, 5.5]


def test_the_updater_starts_from_nothing_when_understat_is_down(tmp_path, monkeypatch):
    """A new install could not fetch anything: the updater looked for finished matches in an Understat table it did not have."""
    from app.sync.autosync import EVENT_REST, LIST_AGE, AutoSync

    from .test_autosync import Proc

    spawned = []

    async def spawn(*cmd, **kw):
        spawned.append(cmd)
        return Proc()

    async def body(wb):
        monkeypatch.setattr(AutoSync, "events_capability", staticmethod(lambda: {"available": True, "reason": None, "browser": "/bin/true"}))
        wb.auto._spawn = spawn
        now = [1_800_000_000.0]
        wb.auto._clock = wb.auto.budget._clock = lambda: now[0]
        wb.auto.set_prefs({"events": {"enabled": True, "leagues": ["EPL"], "seasons_back": 0}})
        await wb.auto.run_once()
        assert len(spawned) == 1 and spawned[0][spawned[0].index("--league") + 1] == "EPL" and "--list-only" not in spawned[0]
        await asyncio.gather(*wb.auto._reapers)
        wb.events.put_list("EPL", SEASON, [{**r, "done": True, "hg": 1, "ag": 0} for r in listed(raw_league())], fetched_at=now[0])
        now[0] += EVENT_REST + 1
        await wb.auto.run_once()                                                         # the list says twelve matches are over: on with them
        assert len(spawned) == 2 and "--list-only" not in spawned[1]
        await asyncio.gather(*wb.auto._reapers)
        now[0] += EVENT_REST + 1
        await wb.auto.run_once()                                                         # nothing more there for now, and WhoScored is off for the other leagues
        assert len(spawned) == 2
        wb.auto.set_prefs({"events": {"choice": {"La_liga": "results"}}})                  # their results, whose tables Understat does not give, come when they are asked for
        await wb.auto.run_once()
        assert len(spawned) == 3 and "--list-only" in spawned[2] and spawned[2][spawned[2].index("--league") + 1] == "La_liga"
        assert LIST_AGE < 86400

    going(tmp_path, Down(), body)
