"""Running data (Sofascore): reading its answers, the weekly limit, what one run reads, lining matches and players up with Understat, what
Scout, Teams and the pages make of it, and the updater's job. No network and no browser: the reader is a stand-in."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.analytics.players import SeasonInput, build_dataset
from app.analytics.teams import TeamInput, build_team_dataset
from app.data.models import Fixture, LeagueSeason, PlayerSeason, Team, TeamMatch
from app.running import link, sofa
from app.running.store import WEEK, WEEKLY_LIMIT, RunningStore
from app.running.sync import MAX_FAILURES, sync
from app.sync.agenda import agenda
from app.sync.autosync import FAIL_PREFIX, RUNNING_BACKOFF, RUNNING_BATCH, RUNNING_CATCH_UP, RUNNING_LAST, RUNNING_REST, AutoSync

from .test_autosync import Proc, make


class Clock:
    def __init__(self, now: float = 1_794_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def lineup(pid, name, minutes, km=None, *, pos="M", sub=False):
    stats = {"minutesPlayed": minutes} if minutes else {}
    if km is not None:
        stats.update(kilometersCovered=km, metersCoveredRunningKm=round(km * 0.2, 3), metersCoveredHighSpeedRunningKm=round(km * 0.06, 3),
                     metersCoveredSprintingKm=round(km * 0.01, 3), numberOfSprints=12, topSpeed=30.5)
    return {"player": {"id": pid, "name": name, "position": pos}, "position": pos, "substitute": sub, "statistics": stats}


def side(start, names, km=10.0):
    return {"players": [lineup(start + i, n, 90, km) for i, n in enumerate(names)]}


ELEVEN = [f"Player {i}" for i in range(11)]


# ------------------------------------------------------------------ reading Sofascore's answers


def test_line_ups_keep_who_played_with_his_minutes_and_never_a_made_up_zero():
    doc = {"home": {"players": [lineup(1, "Ann", 90, 10.5), lineup(2, "Unused", 0, sub=True), lineup(3, "Late", 12, None, sub=True)]},
           "away": {"players": [lineup(4, "Bo", 90, 11.2, pos="D")]}}
    rows = sofa.parse_lineups(doc)
    assert [r["name"] for r in rows] == ["Ann", "Late", "Bo"]                      # the substitute who never came on is not a row
    ann, late, bo = rows
    assert ann == {"sid": 1, "name": "Ann", "side": 0, "pos": "M", "sub": False, "min": 90.0, "km": 10.5, "run_km": 2.1, "hsr_km": 0.63, "sprint_km": 0.105, "sprints": 12.0, "top": 30.5}
    assert "km" not in late and late["min"] == 12.0                                 # no tracking for him: no distance, not zero
    assert bo["side"] == 1 and bo["pos"] == "D"
    assert not sofa.has_running(rows)                                               # two players with distances is not a tracked match
    full = sofa.parse_lineups({"home": side(1, ELEVEN), "away": side(50, ELEVEN)})
    assert sofa.has_running(full) and len(full) == 22


@pytest.mark.parametrize("body", ['{"error": {"code": 403, "reason": "challenge"}}', "<html>Blocked by your\n organisation</html>"])
def test_a_refusal_keeps_what_was_answered_so_a_bot_check_and_a_blocked_network_can_be_told_apart(body):
    reader = sofa.Reader()
    reader.driver = type("Driver", (), {"execute_async_script": lambda self, *_a: {"status": 403, "body": body}})()
    with pytest.raises(sofa.SofaUnavailable) as err:
        reader.get("/event/1/lineups")
    assert err.value.status == 403 and " ".join(body.split()) in str(err.value)


def test_the_season_and_the_finished_matches_are_read_from_their_lists():
    assert sofa.season_label(2026) == "26/27" and sofa.season_label(2099) == "99/00"
    assert sofa.parse_seasons({"seasons": [{"year": "27/28", "id": 1}, {"year": "26/27", "id": 96668}]}, 2026) == 96668
    assert sofa.parse_seasons({"seasons": []}, 2026) is None
    events = {"events": [
        {"id": 5, "status": {"type": "finished"}, "startTimestamp": 100, "homeTeam": {"name": "A"}, "awayTeam": {"name": "B"}, "homeScore": {"current": 2}, "awayScore": {"current": 1}, "roundInfo": {"round": 11}},
        {"id": 6, "status": {"type": "notstarted"}, "startTimestamp": 200, "homeTeam": {"name": "C"}, "awayTeam": {"name": "D"}},
        {"id": 7, "status": {"type": "postponed"}, "startTimestamp": 300, "homeTeam": {"name": "E"}, "awayTeam": {"name": "F"}},
    ]}
    assert sofa.parse_events(events) == [{"event": 5, "kickoff": 100.0, "home": "A", "away": "B", "score": [2, 1], "round": 11}]


# ------------------------------------------------------------------ the weekly limit


def test_the_weekly_limit_is_a_rolling_week_and_counts_every_read(store):
    clock = Clock()
    rs = RunningStore(store, clock=clock)
    first = clock.now
    for i in range(20):
        clock.now = first + i * 60
        rs.note_read()
    assert rs.left() == 0 and rs.left(25) == 5
    assert rs.next_free() == first + WEEK                                           # the oldest read leaves the week first
    clock.now = first + WEEK + 1
    assert rs.left() == 1 and rs.next_free() is None


def test_there_is_no_weekly_number_only_where_every_match_was_chosen(store):
    rs = RunningStore(store)
    assert rs.limit() == WEEKLY_LIMIT == 20                                          # nobody chose anything: the careful number
    store.kv_set("autosync:prefs", {"running": {"enabled": True}})
    assert rs.limit() == 20                                                          # switching it on does not lift it
    store.kv_set("autosync:prefs", {"running": {"enabled": True, "every": True}})
    assert rs.limit() is None
    for _ in range(25):
        rs.note_read()
    assert rs.left(rs.limit()) is None and rs.next_free(rs.limit()) is None          # None: no number, not "none left"


# ------------------------------------------------------------------ one run


class FakeReader:
    """Sofascore's lists and line-ups, newest first, 3 matches a page; ``broken`` events fail."""

    def __init__(self, n=8, broken=()):
        self.matches = [{"event": 100 + i, "kickoff": 1_793_000_000.0 + i * 3600, "home": "Alpha FC", "away": "Beta United", "score": [1, 0], "round": i} for i in range(n)]
        self.broken, self.calls, self.requests = set(broken), [], 0

    def season_id(self, league, season):
        self.calls.append(("seasons", league))
        return 99

    def finished(self, league, sid, *, page):
        self.calls.append(("list", league, page))
        newest = sorted(self.matches, key=lambda m: -m["kickoff"])
        return newest[page * 3:(page + 1) * 3], (page + 1) * 3 < len(newest)

    def lineups(self, event):
        self.calls.append(("lineups", event))
        if event in self.broken:
            raise sofa.SofaUnavailable(f"Sofascore answered 503 for /event/{event}/lineups")
        return sofa.parse_lineups({"home": side(1, ELEVEN), "away": side(50, ELEVEN)})


def test_a_run_reads_the_newest_matches_not_stored_within_its_batch_slowly(store):
    rs = RunningStore(store)
    reader, waits = FakeReader(), []
    rs.put("EPL", 2026, reader.matches[-1], [])                                    # the newest is stored already
    status = sync(rs, ["EPL", "La_liga"], 2026, reader=reader, batch=2, pause=8.0, sleep=waits.append, log=lambda _m: None)
    read = [c[1] for c in reader.calls if c[0] == "lineups"]
    assert read == [106, 105] and status["done"] == 2                                  # newest first, the stored one skipped, two this run
    assert ("seasons", "La_liga") not in reader.calls                                  # only the leagues Sofascore agreed to
    assert len(waits) == len(reader.calls) and all(8.0 <= w <= 16.0 for w in waits)   # a pause of several seconds before every request
    assert len(rs.reads()) == 2 and rs.season_id("EPL", 2026) == 99
    sync(rs, ["EPL"], 2026, reader=reader, batch=2, sleep=lambda _s: None, log=lambda _m: None)
    assert [c[1] for c in reader.calls if c[0] == "lineups"][2:] == [104, 103]          # the next run carries on, never reading a match twice
    assert ("seasons", "EPL") not in reader.calls[len(read) + 3:]                       # the season's id is remembered


def test_the_weekly_limit_holds_across_runs_and_failed_reads_count(store):
    rs = RunningStore(store)
    reader, said = FakeReader(n=10, broken={109}), []
    sync(rs, ["EPL"], 2026, reader=reader, limit=3, sleep=lambda _s: None, log=said.append)
    assert [c[1] for c in reader.calls if c[0] == "lineups"] == [109, 108, 107] and rs.left(3) == 0
    assert rs.count("EPL", 2026) == (2, 2)                                             # the failed one is not stored, but it was a request
    calls = len(reader.calls)
    status = sync(rs, ["EPL"], 2026, reader=reader, limit=3, sleep=lambda _s: None, log=said.append)
    assert len(reader.calls) == calls and status["stopped"] == "the weekly limit is reached"   # not a single request once the week is used
    assert any("read already" in m for m in said)


def test_without_a_weekly_number_a_run_goes_on_through_the_season_still_in_small_runs(store):
    rs = RunningStore(store)
    reader = FakeReader(n=60)
    for _ in range(WEEKLY_LIMIT):
        rs.note_read()                                                                 # a week's worth is read already
    lineups = lambda: [c[1] for c in reader.calls if c[0] == "lineups"]  # noqa: E731
    status = sync(rs, ["EPL"], 2026, reader=reader, limit=None, batch=5, sleep=lambda _s: None, log=lambda _m: None)
    assert status["done"] == 5 and status["stopped"] is None and lineups() == [159, 158, 157, 156, 155]
    sync(rs, ["EPL"], 2026, reader=reader, limit=None, sleep=lambda _s: None, log=lambda _m: None)
    assert lineups()[5:] == list(range(154, 134, -1))                                  # no batch given: twenty, never the whole season in one go


def test_a_refusal_ends_the_run_at_once_also_without_a_weekly_number(store):
    rs = RunningStore(store)
    reader = FakeReader(n=8)

    def refused(event):
        reader.calls.append(("lineups", event))
        raise sofa.SofaUnavailable("Sofascore answered 403 (challenge)", status=403)

    reader.lineups = refused
    status = sync(rs, ["EPL"], 2026, reader=reader, limit=None, batch=5, sleep=lambda _s: None, log=lambda _m: None)
    assert len([c for c in reader.calls if c[0] == "lineups"]) == 1 and "refused" in status["stopped"] and status["http_status"] == 403


def test_a_run_stops_when_matches_keep_failing(store):
    rs = RunningStore(store)
    reader = FakeReader(n=8, broken={100 + i for i in range(8)})
    status = sync(rs, ["EPL"], 2026, reader=reader, sleep=lambda _s: None, log=lambda _m: None)
    assert status["failed"] == MAX_FAILURES and status["stopped"] == f"{MAX_FAILURES} matches in a row failed"
    assert len([c for c in reader.calls if c[0] == "lineups"]) == MAX_FAILURES and "503" in status["last_error"]


def test_a_refused_request_stops_the_batch_immediately(store):
    rs = RunningStore(store)

    class RefusingReader(FakeReader):
        def lineups(self, event):
            self.calls.append(("lineups", event))
            raise sofa.SofaUnavailable("Forbidden", status=403)

    reader = RefusingReader(n=8)
    status = sync(rs, ["EPL"], 2026, reader=reader, sleep=lambda _s: None, log=lambda _m: None)
    assert status["failed"] == 1 and status["done"] == 0
    assert len(rs.reads()) == 1


# ------------------------------------------------------------------ lining up with Understat


def season_with(fixtures, players):
    def tm():
        return TeamMatch("2026-08-20 15:00:00", "h", 1, 1, 1, 1, 5, 5, 1, 1, 1.3, 1, "d", 200, 20, 200, 20)

    teams = {name: Team(i, name, name[:3], [tm() for _ in range(4)]) for i, name in enumerate(("Brighton", "Brentford", "Ipswich"))}
    return LeagueSeason("EPL", 2026, teams, players, fixtures)


def ps(pid, name, team, minutes=900, position="M"):
    return PlayerSeason(id=pid, name=name, teams=[team], position=position, games=10, minutes=minutes, goals=0, npg=0, assists=0, shots=0, key_passes=0,
                        yellow=0, red=0, xg=0.0, npxg=0.0, xa=0.0, xgchain=0.0, xgbuildup=0.0, league="EPL", season=2026)


FIXTURES = [
    Fixture(1, "2026-11-07 15:00:00", "Brighton", "Brentford", "BRI", "BRE", False, round=11),   # the placeholder date of a TV pick
    Fixture(2, "2027-03-13 15:00:00", "Brentford", "Brighton", "BRE", "BRI", False, round=29),   # the return match
]


def body(event, home, away, kickoff, rows, tracked=True):
    return {"event": event, "kickoff": kickoff, "home": home, "away": away, "score": [2, 0], "tracked": tracked, "players": rows}


def test_a_match_is_the_fixture_between_the_same_clubs_at_home_and_away_whatever_its_date():
    sunday = datetime(2026, 11, 8, 14, tzinfo=UTC).timestamp()
    found = link.link_matches([body(9, "Brighton & Hove Albion", "Brentford", sunday, []), body(10, "Brentford", "Brighton & Hove Albion", sunday, []),
                               body(11, "Brighton & Hove Albion", "Arsenal", sunday, [])], FIXTURES)
    assert {e: f.id for e, f in found.items()} == {9: 1, 10: 2}                       # home and away tell the two meetings apart; a club not in the season links nothing


def test_season_totals_count_tracked_minutes_only_and_a_side_with_a_gap_is_left_out_of_team_totals():
    sunday = datetime(2026, 11, 8, 14, tzinfo=UTC).timestamp()
    rows = [
        {"sid": 1, "name": "Pascal Groß", "side": 0, "pos": "M", "sub": False, "min": 90.0, "km": 12.1, "run_km": 2.2, "hsr_km": 0.64, "sprint_km": 0.1, "sprints": 6.0, "top": 28.7},
        {"sid": 2, "name": "Jack Hinshelwood", "side": 0, "pos": "M", "sub": True, "min": 12.0, "km": 2.2, "run_km": 0.5, "hsr_km": 0.2, "sprint_km": 0.05, "sprints": 3.0, "top": 31.0},
        {"sid": 3, "name": "Yehor Yarmoliuk", "side": 1, "pos": "M", "sub": False, "min": 90.0, "km": 11.0, "run_km": 2.0, "hsr_km": 0.5, "sprint_km": 0.1, "sprints": 5.0, "top": 29.0},
        {"sid": 4, "name": "Not Tracked", "side": 1, "pos": "D", "sub": False, "min": 90.0},
    ]
    players = [ps(239, "Pascal Groß", "Brighton"), ps(240, "Jack Hinshelwood", "Brighton"), ps(241, "Yehor Yarmoliuk", "Brentford")]
    out = link.season([body(9, "Brighton & Hove Albion", "Brentford", sunday, rows)], season_with(FIXTURES, players))
    assert out["linked_matches"] == 1 and out["tracked"] == 1
    assert out["players"][239]["km"] == pytest.approx(12.1) and out["players"][239]["matches"] == 1 and out["players"][240]["top"] == 31.0
    assert set(out["players"]) == {239, 240, 241}
    assert out["teams"] == {"Brighton": pytest.approx({"min": 102.0, "km": 14.3, "run_km": 2.7, "hsr_km": 0.84, "sprint_km": 0.15, "sprints": 9.0, "matches": 1.0, "top": 31.0})}
    assert [r["uid"] for r in out["fixtures"][1]["players"]] == [239, 240, 241, None]   # each row says who he is in Understat, where that is certain


# ------------------------------------------------------------------ Scout and Teams


def scout_season():
    def tm():
        return TeamMatch("2026-08-20 15:00:00", "h", 1, 1, 1, 1, 5, 5, 1, 1, 1.3, 1, "d", 200, 20, 200, 20)

    players = [ps(1, "Runner", "Alpha FC"), ps(2, "Cameo", "Alpha FC", minutes=200), ps(3, "Untracked", "Alpha FC"), ps(4, "Keeper", "Alpha FC", position="GK")]
    return LeagueSeason("EPL", 2026, {"Alpha FC": Team(1, "Alpha FC", "ALP", [tm() for _ in range(10)])}, players, [])


def test_scout_running_metrics_are_per_90_of_tracked_minutes_with_their_own_pool_and_blank_where_unknown():
    run = {1: {"min": 180.0, "km": 22.0, "run_km": 4.0, "hsr_km": 1.2, "sprint_km": 0.3, "sprints": 20.0, "top": 31.4, "matches": 2},
           2: {"min": 20.0, "km": 3.0, "run_km": 0.8, "hsr_km": 0.3, "sprint_km": 0.1, "sprints": 4.0, "top": 29.0, "matches": 1},
           4: {"min": 90.0, "km": 5.5, "run_km": 0.1, "hsr_km": 0.0, "sprint_km": 0.0, "sprints": 0.0, "top": 24.0, "matches": 1}}
    ds = build_dataset([SeasonInput(scout_season(), running=run)])
    rows = {r["name"]: r for r in ds.rows}
    runner, cameo, untracked, keeper = rows["Runner"], rows["Cameo"], rows["Untracked"], rows["Keeper"]
    assert runner["km90"] == pytest.approx(11.0) and runner["sprints90"] == pytest.approx(10.0) and runner["top_speed"] == pytest.approx(31.4)
    assert runner["run_minutes"] == 180 and runner["run_matches"] == 2 and runner["run_in_pool"]
    assert cameo["km90"] is None and cameo["top_speed"] == pytest.approx(29.0) and not cameo["run_in_pool"]   # under 30 tracked minutes: no per 90
    assert untracked["km90"] is None and untracked["top_speed"] is None and untracked["run_minutes"] == 0    # no running data is not zero running
    assert keeper["km90"] is None and keeper["top_speed"] is None                                              # goalkeepers are not ranked on running
    assert "km90" in runner["full_pct"] and "km90" not in runner["pct"] and "km90" not in runner["evpct"]
    assert ds.run_players == 3 and ds.run_pool_minutes == 90                                                    # half of the busiest, under the 180 floor


def test_team_running_is_per_tracked_match_and_blank_for_a_side_without_it():
    ls = scout_season()
    ds = build_team_dataset([TeamInput(ls, running={"Alpha FC": {"km": 230.0, "run_km": 40.0, "hsr_km": 12.0, "sprint_km": 3.0, "sprints": 240.0, "matches": 2}})])
    row = ds.rows[0]
    assert row["values"]["km_pg"] == pytest.approx(115.0) and row["values"]["sprints_pg"] == pytest.approx(120.0) and row["run_matches"] == 2
    assert ds.coverage["running_teams"] == 1
    none = build_team_dataset([TeamInput(ls)]).rows[0]
    assert "km_pg" not in none["values"] and none["run_matches"] == 0


# ------------------------------------------------------------------ in the app: the pages and the updater


def test_the_match_and_player_pages_read_the_stored_matches(tmp_path):
    async def go():
        wb, _provider = make(tmp_path)
        try:
            ls = (await wb.seasons.load("EPL", 2026)).data
            f = ls.fixtures[0]
            kickoff = datetime.fromisoformat(f.dt).replace(tzinfo=UTC).timestamp()
            home = [lineup(1, "Ann Striker", 90, 10.0, pos="F")] + [lineup(10 + i, f"Home {i}", 90, 10.0) for i in range(10)]
            away = [lineup(50 + i, f"Away {i}", 90, 11.0) for i in range(11)]
            rows = sofa.parse_lineups({"home": {"players": home}, "away": {"players": away}})
            wb.running.rs.put("EPL", 2026, {"event": 7, "kickoff": kickoff, "home": f.home, "away": f.away, "score": [1, 0]}, rows)
            card = wb.running.match(ls, f.id)
            assert card["available"] and card["home"]["total"]["km"] == pytest.approx(110.0) and card["away"]["total"]["km"] == pytest.approx(121.0)
            assert card["home"]["players"][0]["id"] == 101 and card["credit"] == "Running data: Sofascore"
            assert wb.running.match(ls, ls.fixtures[1].id) == {"available": False, "reason": "not_stored", "credit": "Running data: Sofascore"}
            mine = wb.running.player_summary(ls, 101)
            assert mine["available"] and mine["matches"][0]["km"] == 10.0 and mine["matches"][0]["opp"] == f.away
            ds, _ = await wb.datasets.players([("EPL", 2026)])
            ann = next(r for r in ds.rows if r["id"] == 101)
            assert ann["run_minutes"] == 90 and ann["km90"] == pytest.approx(10.0)          # Scout sees it without a restart: the dataset's version moved
            assert wb.running.status()["leagues"][0]["stored"] == 1
        finally:
            await wb.close()

    asyncio.run(go())


def test_the_running_reader_is_off_until_switched_on_runs_a_few_matches_then_rests_and_backs_off_long(tmp_path, monkeypatch):
    async def go():
        wb, _provider = make(tmp_path)
        spawned, code = [], [0]

        async def spawn(*cmd, **kw):
            spawned.append(cmd)
            return Proc(code=code[0])

        wb.auto._spawn = spawn
        monkeypatch.setattr(AutoSync, "events_capability", staticmethod(lambda: {"available": True, "reason": None, "browser": "/bin/true"}))
        running = lambda: [c for c in spawned if "running" in c]  # noqa: E731
        try:
            await wb.auto.run_once()
            assert running() == [] and wb.auto.prefs()["running"] == {"enabled": False, "every": False}       # off by default: Sofascore's consent is needed
            wb.auto.set_prefs({"running": {"enabled": True}})
            result = await wb.auto.run_once()
            assert result["running_data"]["started"] and len(running()) == 1
            cmd = running()[0]
            assert cmd[cmd.index("--batch") + 1] == str(RUNNING_BATCH) and cmd[cmd.index("--data-dir") + 1] == str(tmp_path)
            await asyncio.gather(*wb.auto._reapers)                                            # the reader has ended
            wb.running.rs.set_status(done=2)
            wb.store.kv_set(RUNNING_LAST, {"at": wb.auto._clock(), "read": True})
            await wb.auto.run_once()
            assert len(running()) == 1                                                         # resting after a run that read something
            later = wb.auto._clock() + RUNNING_REST + 5
            wb.auto._clock = lambda: later
            code[0] = 1
            await wb.auto.run_once()
            assert len(running()) == 2
            await asyncio.gather(*wb.auto._reapers)
            fail = wb.store.kv_get(FAIL_PREFIX + "running")
            assert fail["n"] == 1 and fail["next_try"] >= later + RUNNING_BACKOFF                 # a refusal waits hours, never minutes
            await wb.auto.run_once()
            assert len(running()) == 2
            state = wb.auto.state()["running_data"]
            assert wb.auto.state()["running"] is False                                         # still "is a cycle running", as the Data page reads it
            assert state["enabled"] and state["failure"] and state["weekly_limit"] == 20 and "trying again" in state["next_reason"]
            assert wb.auto.run_now() == 0                                                       # general update cannot release Sofascore's refusal cooldown
            wb.auto.run_running_now()
            await wb.auto.run_once()
            assert len(running()) == 2                                                         # Read now respects it too
            wb.auto._clock = lambda: fail["next_try"] + 1
            await wb.auto.run_once()
            assert len(running()) == 3
        finally:
            await wb.close()

    asyncio.run(go())


def test_every_match_lifts_the_weekly_number_reads_on_each_hour_and_still_waits_out_a_refusal(tmp_path, monkeypatch):
    async def go():
        wb, _provider = make(tmp_path)
        spawned, code, now = [], [0], [1_800_000_000.0]

        async def spawn(*cmd, **kw):
            spawned.append(cmd)
            return Proc(code=code[0])

        wb.auto._spawn = spawn
        wb.auto._clock = wb.running.rs.clock = lambda: now[0]
        monkeypatch.setattr(AutoSync, "events_capability", staticmethod(lambda: {"available": True, "reason": None, "browser": "/bin/true"}))
        running = lambda: [c for c in spawned if "running" in c]  # noqa: E731
        cell = lambda: next(r for r in agenda(wb.auto)["leagues"] if r["league"] == "EPL")["sofascore"]  # noqa: E731

        async def cycle():
            await wb.auto.run_once()
            await asyncio.gather(*wb.auto._reapers)

        try:
            for _ in range(WEEKLY_LIMIT):
                wb.running.rs.note_read()
            wb.auto.set_prefs({"running": {"enabled": True}})
            await cycle()
            state = wb.auto.running_state()
            assert running() == [] and (state["weekly_limit"], state["left"]) == (20, 0) and cell()["state"] == "held" and "of" not in cell()

            wb.auto.set_prefs({"running": {"every": True}})
            assert wb.auto.prefs()["running"] == {"enabled": True, "every": True}               # one is changed without the other
            state = wb.auto.running_state()
            assert (state["weekly_limit"], state["left"], state["next_free"]) == (None, None, None) and state["next_at"] <= now[0]
            assert cell()["state"] == "due" and cell()["of"] >= 1 and cell()["text"].endswith("read")     # how far, out of the matches played
            assert "running data of up to 5 matches" in agenda(wb.auto)["update"]["brief"]
            wb.running.rs.set_status(done=5)
            await cycle()
            assert len(running()) == 1
            now[0] += RUNNING_CATCH_UP - 60
            await cycle()
            assert len(running()) == 1                                                             # it rests between two small runs...
            now[0] += 61
            code[0] = 1
            await cycle()
            assert len(running()) == 2 and RUNNING_CATCH_UP == 3600.0                             # ...for an hour, not eight
            fail = wb.store.kv_get(FAIL_PREFIX + "running")
            assert fail["next_try"] >= now[0] + RUNNING_BACKOFF                                    # a refusal is waited out as before
            now[0] += RUNNING_CATCH_UP + 1
            await cycle()
            assert len(running()) == 2

            wb.auto.set_prefs({"running": {"every": False}})
            assert wb.auto.running_state()["left"] == 0                                            # and the number is back when it is chosen again
        finally:
            await wb.close()

    asyncio.run(go())


def test_the_command_never_reads_more_than_was_agreed(tmp_path, monkeypatch):
    import app.running.sync as running_sync
    from app.cli import main

    seen = {}

    def fake_sync(rs, leagues, season, **kw):
        seen.update(kw, leagues=leagues)
        return {"done": 0, "failed": 0}

    monkeypatch.setattr(running_sync, "sync", fake_sync)
    assert main(["running", "sync", "--data-dir", str(tmp_path), "--limit", "50", "--pause", "1", "--batch", "4"]) == 0
    assert seen["limit"] == 20 and seen["pause"] == 5.0 and seen["batch"] == 4 and seen["leagues"] == ["EPL", "Serie_A"]
    assert main(["running", "sync", "--data-dir", str(tmp_path)]) == 0 and seen["limit"] == 20
    from app.config import Settings
    from app.data.store import Store

    monkeypatch.setenv("PREM_DATA_DIR", str(tmp_path))
    db = Store(Settings.from_env().db_path)
    db.kv_set("autosync:prefs", {"running": {"enabled": True, "every": True}})                       # chosen on the Data page
    db.close()
    assert main(["running", "sync", "--data-dir", str(tmp_path)]) == 0 and seen["limit"] is None
    assert main(["running", "sync", "--data-dir", str(tmp_path), "--limit", "50"]) == 0 and seen["limit"] == 50
