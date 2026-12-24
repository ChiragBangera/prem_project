"""What a person chose on the Data page decides what is fetched, and the page says what is asked for, under way, next, and left alone."""

from __future__ import annotations

import asyncio

import pytest

from app.data import matchclock
from app.data.understat import MAINTENANCE, _parse_json
from app.events import ledger
from app.events import matchlist as ML
from app.jobs import JobManager
from app.leagues import LEAGUES
from app.sync.agenda import agenda
from app.sync.autosync import BACKOFF_BASE, EVENT_REST, EVENT_RUN_PREFIX, FAIL_PREFIX, LIST_AGE, LIST_RUN_PREFIX, MATCHDAY_HOLD, AutoSync, next_midnight

from .conftest import raw_league
from .test_autosync import Proc, make, run
from .test_fill import SEASON, listed

DAY = 86400.0


def down(code, season):
    _parse_json("<!DOCTYPE html><html><title>Understat.com</title><body>We will come back soon</body></html>", f"/getLeagueData/{code}/{season}")


class Running(Proc):
    """A fetcher that goes on until the test ends it."""

    async def wait(self):
        while self.returncode is None:
            await asyncio.sleep(0.001)
        return self.returncode

    def terminate(self):
        self.returncode = 0


def app(tmp_path, monkeypatch, *, proc=None, **prefs):
    """A workbench whose clock stands still, whose fetchers are only noted down, and with the given choices."""
    wb, provider = make(tmp_path)
    spawned: list[tuple] = []

    async def spawn(*cmd, **kw):
        spawned.append(cmd)
        return (proc or Proc)()

    wb.auto._spawn = spawn
    now = [1_800_000_000.0]
    wb.auto._clock = wb.repo._clock = wb.auto.budget._clock = lambda: now[0]
    monkeypatch.setattr(AutoSync, "events_capability", staticmethod(lambda: {"available": True, "reason": None, "browser": "/bin/true"}))
    if prefs:
        wb.auto.set_prefs(prefs)
    return wb, provider, spawned, now


def league_of(cmd) -> str:
    return cmd[cmd.index("--league") + 1]


def going(body):
    async def go():
        wbs = []
        try:
            await body(wbs)
        finally:
            for wb in wbs:
                await wb.close()

    run(go())


# ------------------------------------------------------------------ what is fetched


def test_only_the_leagues_a_person_keeps_are_read_from_understat(tmp_path, monkeypatch):
    async def body(wbs):
        wb, provider, _spawned, _now = app(tmp_path, monkeypatch, leagues=["EPL", "Serie_A"])
        wbs.append(wb)
        assert wb.auto.tracked() == [("EPL", 2026), ("Serie_A", 2026), ("EPL", 2025), ("Serie_A", 2025)]
        await wb.auto.run_once()
        assert {c[1] for c in provider.calls if c[0] == "league"} == {"EPL", "Serie_A"}

    going(body)


def test_every_league_is_kept_until_someone_chooses_and_none_is_a_choice_too(tmp_path, monkeypatch):
    async def body(wbs):
        wb, provider, spawned, _now = app(tmp_path, monkeypatch)
        wbs.append(wb)
        assert wb.auto.prefs()["leagues"] == list(LEAGUES)
        assert wb.auto.set_prefs({"leagues": ["Atlantis"]})["leagues"] == list(LEAGUES)          # not a league: nothing was chosen
        assert wb.auto.set_prefs({"leagues": []})["leagues"] == [] and wb.auto.tracked() == []
        await wb.auto.run_once()
        assert provider.calls == [] and spawned == []
        assert wb.auto.next_wake()[0] > wb.auto._clock()
        await wb.data.status()                                                                   # the page still answers

    going(body)


def test_whoscored_reads_nothing_for_a_league_it_is_off_for_even_with_understat_down(tmp_path, monkeypatch):
    """With Understat down the updater read the fixtures and results of every league, chosen or not, and called that event data."""
    async def body(wbs):
        wb, provider, spawned, now = app(tmp_path, monkeypatch, events={"enabled": True, "leagues": ["EPL"], "seasons_back": 0})
        wbs.append(wb)
        provider.league = lambda code, season: down(code, season)
        for _ in range(6):
            await wb.auto.run_once()
            await asyncio.gather(*wb.auto._reapers)
            now[0] += LIST_AGE + EVENT_REST
        assert spawned and {league_of(c) for c in spawned} == {"EPL"}

    going(body)


def test_a_league_on_results_only_gets_its_match_list_and_no_match(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, events={"enabled": True, "leagues": [], "results": ["La_liga"], "seasons_back": 0})
        wbs.append(wb)
        await wb.auto.run_once()
        await asyncio.gather(*wb.auto._reapers)
        assert [league_of(c) for c in spawned] == ["La_liga"] and "--list-only" in spawned[0]
        now[0] += LIST_AGE / 2
        await wb.auto.run_once()
        assert len(spawned) == 1                                                                 # twice a day, not at every look
        now[0] += LIST_AGE
        await wb.auto.run_once()
        assert len(spawned) == 2 and "--list-only" in spawned[1]

    going(body)


def test_choosing_for_one_league_switches_on_that_league_and_no_other(tmp_path, monkeypatch):
    """A new install has every league ticked and WhoScored off: switching one on must not start reading the other four."""
    async def body(wbs):
        wb, _provider, _spawned, _now = app(tmp_path, monkeypatch)
        wbs.append(wb)
        assert [wb.auto.event_choice(c) for c in LEAGUES] == ["off"] * 5
        saved = wb.auto.set_prefs({"events": {"choice": {"EPL": "full"}}})["events"]
        assert saved["enabled"] is True and saved["leagues"] == ["EPL"] and saved["results"] == []
        saved = wb.auto.set_prefs({"events": {"choice": {"La_liga": "results", "Atlantis": "full", "Serie_A": "everything"}}})["events"]
        assert saved["leagues"] == ["EPL"] and saved["results"] == ["La_liga"]
        assert [wb.auto.event_choice(c) for c in ("EPL", "La_liga", "Serie_A")] == ["full", "results", "off"]
        saved = wb.auto.set_prefs({"events": {"choice": {"EPL": "results"}}})["events"]
        assert saved["leagues"] == [] and set(saved["results"]) == {"EPL", "La_liga"}            # one place per league
        saved = wb.auto.set_prefs({"events": {"choice": {"EPL": "off", "La_liga": "off"}}})["events"]
        assert saved["enabled"] is False and saved["leagues"] == [] == saved["results"]

    going(body)


def test_choices_saved_by_an_earlier_version_stay_as_they_were(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, _now = app(tmp_path, monkeypatch)
        wbs.append(wb)
        wb.store.kv_set("autosync:prefs", {"enabled": True, "seasons_back": 1, "events": {"enabled": None, "leagues": ["EPL", "Serie_A"], "seasons_back": 0}, "running": {"enabled": True}})
        prefs = wb.auto.prefs()
        assert prefs["leagues"] == list(LEAGUES) and prefs["events"]["leagues"] == ["EPL", "Serie_A"] and prefs["events"]["results"] == []

    going(body)


# ------------------------------------------------------------------ what is said about it


def cells(state, source):
    return {r["league"]: r[source] for r in state["leagues"]}


def test_the_agenda_says_for_every_league_what_was_asked_for_and_where_it_stands(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, _now = app(tmp_path, monkeypatch, leagues=["EPL", "La_liga"], events={"enabled": True, "leagues": ["EPL"], "results": ["Serie_A"], "seasons_back": 0})
        wbs.append(wb)
        assert cells(agenda(wb.auto), "whoscored")["EPL"]["state"] == "due"
        await wb.auto.run_once()
        await asyncio.gather(*wb.auto._reapers)
        a = agenda(wb.auto)
        assert [r["league"] for r in a["leagues"]] == list(LEAGUES) and a["leagues"][0]["label"] == "2026/27"
        us, ws, sofa = cells(a, "understat"), cells(a, "whoscored"), cells(a, "sofascore")
        assert (us["EPL"]["choice"], us["EPL"]["state"]) == ("on", "ok") and us["EPL"]["at"]
        assert us["EPL"]["why"] and "Premier League" not in us["EPL"]["why"]                      # it stands in the league's own row
        assert (us["Serie_A"]["choice"], us["Serie_A"]["state"]) == ("off", "off") and "open" in us["Serie_A"]["text"]
        assert ws["EPL"]["choice"] == "full" and ws["EPL"]["of"] >= 3
        assert ws["EPL"]["state"] == "held" and ws["EPL"]["at"] and "last look" in ws["EPL"]["why"]          # the run gave nothing: said, with when it looks again
        assert (ws["Serie_A"]["choice"], ws["Serie_A"]["state"]) == ("results", "due")
        assert (ws["La_liga"]["choice"], ws["La_liga"]["state"]) == ("off", "off")
        assert sofa["EPL"]["state"] == "off" and sofa["La_liga"]["state"] == "none"

    going(body)


def test_the_agenda_names_the_leagues_that_stand_still(tmp_path, monkeypatch):
    async def body(wbs):
        wb, provider, _spawned, now = app(tmp_path, monkeypatch, leagues=["EPL", "La_liga"], events={"enabled": True, "leagues": ["EPL"], "seasons_back": 0})
        wbs.append(wb)
        await wb.auto.run_once()
        table = wb.store.meta("league", "La_liga:2026")[0]
        assert agenda(wb.auto)["stuck"] is None
        provider.league = lambda code, season: down(code, season)
        now[0] += 3 * DAY
        await wb.auto.run_once()
        a = agenda(wb.auto)
        cell = cells(a, "understat")["La_liga"]
        assert cell["state"] == "waiting" and cell["why"] == MAINTENANCE and cell["at"] > now[0]
        assert a["stuck"] == {"leagues": ["La_liga"], "since": table}                            # the Premier League has WhoScored
        wb.auto.set_prefs({"events": {"choice": {"La_liga": "results"}}})
        assert agenda(wb.auto)["stuck"] is None

    going(body)


def test_a_run_is_named_after_what_it_reads(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, _now = app(tmp_path, monkeypatch, proc=Running, events={"enabled": True, "leagues": [], "results": ["La_liga"], "seasons_back": 0})
        wbs.append(wb)
        await wb.auto.run_once()
        doing = wb.auto.doing()
        assert [d["source"] for d in doing] == ["whoscored"] and "fixtures and results of La Liga 2026/27" in doing[0]["text"]
        assert (doing[0]["league"], doing[0]["season"]) == ("La_liga", 2026)                     # a page can tell its own league from another one
        assert doing[0]["what"] == "fixtures and results of La Liga 2026/27"                      # under WhoScored's own heading its name is not said again
        assert "event" not in doing[0]["text"] and wb.auto.brief()["doing"] == doing[0]["short"] == "La Liga results"
        assert cells(agenda(wb.auto), "whoscored")["La_liga"]["state"] == "reading"

    going(body)


def test_the_log_says_what_was_got_and_keeps_quiet_when_nothing_was(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, now = app(tmp_path, monkeypatch, leagues=["EPL"], seasons_back=0, events={"enabled": True, "leagues": [], "results": ["La_liga"], "seasons_back": 0})
        wbs.append(wb)
        await wb.auto.run_once()
        wb.events.put_list("La_liga", SEASON, listed(raw_league(), done=7), fetched_at=now[0])      # the run stored it
        await asyncio.gather(*wb.auto._reapers)
        said = [e["msg"] for e in wb.auto._log]
        assert any("Premier League" in m and "table" in m for m in said) and any("La Liga 2026/27" in m and "7 results" in m for m in said)
        got = agenda(wb.auto)["got"]
        assert got["whoscored"]["at"] == now[0] and "La Liga" in got["whoscored"]["text"] and "Premier League" in got["understat"]["text"]
        assert got["understat"]["what"] == "league table of Premier League 2026/27"
        assert got["whoscored"]["what"] == "fixtures and results of La Liga 2026/27: 7 results"
        n = len(wb.auto._log)
        now[0] += 60
        await wb.auto.run_once()
        assert len(wb.auto._log) == n                                                            # it looked, found nothing due, and has nothing to say

    going(body)


def test_what_last_arrived_is_known_for_data_stored_before_it_was_noted(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, now = app(tmp_path, monkeypatch)
        wbs.append(wb)
        assert agenda(wb.auto)["got"] == {}
        await wb.repo.league("La_liga", 2026)                                                    # someone opened its page
        got = agenda(wb.auto)["got"]
        assert got["understat"]["at"] == now[0] and "La Liga" in got["understat"]["text"] and "whoscored" not in got
        assert got["understat"]["what"] == "league table of La Liga 2026/27"

    going(body)


def test_a_source_that_did_not_answer_is_next_asked_again_not_called_a_problem_of_one_league(tmp_path, monkeypatch):
    async def body(wbs):
        wb, provider, _spawned, now = app(tmp_path, monkeypatch, leagues=["EPL", "La_liga"], seasons_back=0)
        wbs.append(wb)
        await wb.auto.run_once()
        provider.league = lambda code, season: down(code, season)
        now[0] += 3 * DAY
        await wb.auto.run_once()
        step = agenda(wb.auto)["next"]["understat"]
        assert step["at"] > now[0] and step["why"] == "asked again"

    going(body)


def test_the_log_outlives_a_restart(tmp_path, monkeypatch):
    async def body(wbs):
        wb, *_ = app(tmp_path, monkeypatch, leagues=["EPL"], seasons_back=0)
        await wb.auto.run_once()
        kept = [e["msg"] for e in wb.auto._log]
        await wb.close()
        again, *_ = app(tmp_path, monkeypatch)
        wbs.append(again)
        assert kept and [e["msg"] for e in again.auto._log] == kept

    going(body)


# ------------------------------------------------------------------ what "Update now" will and will not do


def test_update_now_says_what_it_will_read_and_what_it_leaves_alone(tmp_path, monkeypatch):
    async def body(wbs):
        wb, provider, _spawned, now = app(tmp_path, monkeypatch, leagues=["EPL", "La_liga"], seasons_back=0,
                                          events={"enabled": True, "leagues": ["EPL"], "results": ["Serie_A"], "seasons_back": 0}, running={"enabled": True})
        wbs.append(wb)
        u = agenda(wb.auto)["update"]
        will = " | ".join(u["will"])
        assert u["possible"] and "Understat" in will and "Premier League" in will and "La Liga" in will
        assert "WhoScored" in will and "Serie A" in will and "Sofascore" in will and u["seconds"] > 0
        assert u["brief"][0] == "2 league tables from Understat" and any("WhoScored" in b for b in u["brief"]) and u["brief"][-1] == "running data of up to 5 matches"
        await wb.auto.run_once()
        provider.league = lambda code, season: down(code, season)
        now[0] += 3 * DAY
        await wb.auto.run_once()
        u = agenda(wb.auto)["update"]
        assert any("Understat once more" in w for w in u["will"]) and u["brief"][0] == "Understat, asked again"
        assert any("Bundesliga" in w and "off" in w for w in u["wont"])

    going(body)


def test_matches_being_read_are_not_listed_as_left_alone(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, spawned, _now = app(tmp_path, monkeypatch, proc=Running, events={"enabled": True, "leagues": ["EPL"], "seasons_back": 0})
        wbs.append(wb)
        await wb.auto.run_once()
        assert league_of(spawned[0]) == "EPL"
        u = agenda(wb.auto)["update"]
        assert any("under way" in w for w in u["will"])
        assert not any(w.startswith("WhoScored: ") for w in u["wont"]) and not any("Premier League" in w and "WhoScored" in w for w in u["will"])

    going(body)


def test_a_league_that_waits_for_another_says_what_it_waits_for(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, spawned, _now = app(tmp_path, monkeypatch, proc=Running, events={"enabled": True, "leagues": ["EPL", "Serie_A"], "seasons_back": 1})
        wbs.append(wb)
        await wb.auto.run_once()
        assert league_of(spawned[0]) == "EPL"
        cell = cells(agenda(wb.auto), "whoscored")["Serie_A"]
        assert cell["state"] == "due" and cell["at"] is None                             # it starts when the other ends, not at a time of day
        assert cell["why"] == "the missing matches" and cell["after"] == "Premier League 2026/27"
        assert agenda(wb.auto)["next"]["whoscored"] == {"at": None, "why": "the missing matches of Serie A 2026/27"}     # what follows the run under way

    going(body)


def test_matches_missing_from_an_earlier_season_are_named_so(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, _now = app(tmp_path, monkeypatch, events={"enabled": True, "leagues": ["EPL"], "seasons_back": 1})
        wbs.append(wb)
        await wb.repo.league("EPL", 2026)
        monkeypatch.setattr(wb.auto, "_backfill", lambda: [("EPL", 2025, 4, 0.0)])          # this season is complete, the last one is not
        a = agenda(wb.auto)
        assert cells(a, "whoscored")["EPL"]["why"] == "the missing matches of 2025/26"
        monkeypatch.setattr(wb.auto, "_backfill", lambda: [("EPL", 2026, 4, 0.0), ("EPL", 2025, 4, 0.0), ("Serie_A", 2025, 4, 0.0)])
        lines = [w for w in agenda(wb.auto)["update"]["will"] if "missing" in w]
        assert len(lines) == 1 and "one league season after the other" in lines[0] and "Serie A 2025/26" in lines[0]

    going(body)


def test_update_now_does_not_promise_what_is_paused_or_used_up(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, _now = app(tmp_path, monkeypatch, leagues=[], events={"enabled": True, "leagues": ["EPL"], "seasons_back": 0})
        wbs.append(wb)
        assert any("WhoScored" in w for w in agenda(wb.auto)["update"]["will"])
        wb.auto.pause_events(True)
        a = agenda(wb.auto)
        assert not any("WhoScored" in w for w in a["update"]["will"]) and any("paused" in w for w in a["update"]["wont"])
        assert cells(a, "whoscored")["EPL"]["state"] == "paused"
        wb.auto.pause_events(False)
        wb.auto.set_prefs({"enabled": False})
        a = agenda(wb.auto)
        assert a["update"]["possible"] is False and a["update"]["will"] == a["update"]["brief"] == []
        assert ledger.control(wb.store)["paused"] is False

    going(body)


# ------------------------------------------------------------------ "Fetch now" tells the truth


def test_a_fetch_the_source_did_not_answer_is_not_called_fetched(tmp_path, monkeypatch):
    """Pressed while Understat was down, it said "fetched (59 matches played)" and "finished": the stored October table had been served."""
    async def body(wbs):
        wb, provider, _spawned, now = app(tmp_path, monkeypatch, leagues=["EPL"], seasons_back=0)
        wbs.append(wb)
        await wb.auto.run_once()
        provider.league = lambda code, season: down(code, season)
        now[0] += 3 * DAY
        jobs = JobManager(wb.repo)
        job = jobs.start_sync(["EPL"], [2026])
        await jobs._tasks[job.id]
        assert job.failed == 1 and job.done == 0 and job.state == "failed"
        line = job.log[-1]
        assert "Premier League 2026/27" in line and "kept" in line and "maintenance" in line and "fetched" not in line
        assert "Premier League 2026/27" in job.label

    going(body)


@pytest.mark.parametrize(("leagues", "seasons", "label"), [
    (["EPL"], [2026], "Premier League 2026/27"),
    (["EPL", "Serie_A"], [2026], "Premier League and Serie A 2026/27"),
    (["EPL"], [2026, 2025], "Premier League 2026/27 and 2025/26"),
])
def test_a_fetch_is_named_by_its_leagues_and_seasons(tmp_path, monkeypatch, leagues, seasons, label):
    async def body(wbs):
        wb, *_ = app(tmp_path, monkeypatch)
        wbs.append(wb)
        jobs = JobManager(wb.repo)
        job = jobs.start_sync(leagues, seasons)
        assert job.label == label
        await jobs._tasks[job.id]
        assert job.state == "finished" and job.failed == 0 and all("fetched" in line for line in job.log)

    going(body)


def test_a_season_with_no_data_says_which_league_and_whether_whoscored_reads_it(tmp_path, monkeypatch):
    """The page that offers WhoScored has to know the league: "reading it" was shown for a league nobody had chosen."""
    async def body(wbs):
        from app.errors import AppError

        wb, provider, _spawned, _now = app(tmp_path, monkeypatch)
        wbs.append(wb)
        provider.league = lambda code, season: down(code, season)
        with pytest.raises(AppError) as err:
            await wb.seasons.load("La_liga", 2026)
        assert err.value.extra["no_season"] and err.value.extra["league"] == "La_liga" and err.value.extra["league_name"] == "La Liga"
        assert ML.stamp(wb.store, "La_liga", 2026) == 0

    going(body)


# ------------------------------------------------------------------ what is stored, against what has been played


def test_a_league_that_stands_still_does_not_look_complete(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, now = app(tmp_path, monkeypatch, leagues=["La_liga"], seasons_back=0)
        wbs.append(wb)
        await wb.auto.run_once()
        kicked = sorted(matchclock.kickoff(f) for f in wb.fill.cached("La_liga", 2026).fixtures if f.played)
        now[0] = kicked[1] + DAY / 4                                                             # every match that is over by the calendar has its result
        row = next(r for r in wb.data.coverage_matrix() if r["league"] == "La_liga")
        assert row["over"] == row["finished"] == len(kicked)
        now[0] += 60 * DAY                                                                       # two months of matches that nobody gave us the results of
        row = next(r for r in wb.data.coverage_matrix() if r["league"] == "La_liga")
        assert row["finished"] == len(kicked) and row["over"] > row["finished"]

    going(body)


@pytest.mark.parametrize("choice", ["full", "results"])
def test_a_run_that_failed_is_tried_again_after_its_wait_and_never_called_a_look_that_found_nothing(tmp_path, monkeypatch, choice):
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, proc=lambda: Proc(code=2), leagues=["EPL"], events={"choice": {"EPL": choice}, "seasons_back": 0})
        wbs.append(wb)
        wb.auto.set_prefs({"events": {"choice": {lg: "off" for lg in LEAGUES if lg != "EPL"}}})

        async def cycle():
            await wb.auto.run_once()
            await asyncio.gather(*wb.auto._reapers)
            return len([c for c in spawned if "events" in c])

        assert await cycle() == 1
        cell = cells(agenda(wb.auto), "whoscored")["EPL"]
        assert cell["state"] == "waiting" and "status 2" in cell["why"]
        now[0] += BACKOFF_BASE + 1
        assert cells(agenda(wb.auto), "whoscored")["EPL"]["state"] == "due"                       # not "on hold": nobody knows what the site has
        assert await cycle() == 2

    going(body)


def test_matches_the_site_would_not_give_are_not_called_matches_it_does_not_have(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, _now = app(tmp_path, monkeypatch, leagues=["EPL"], events={"enabled": True, "leagues": ["EPL"], "seasons_back": 0})
        wbs.append(wb)
        await wb.auto.run_once()
        await asyncio.gather(*wb.auto._reapers)
        assert "had none" in cells(agenda(wb.auto), "whoscored")["EPL"]["why"]
        wb.events.set_status("EPL", SEASON, done=0, failed=5, last_error="Leeds v Fulham: no events returned", stopped="5 matches in a row failed")
        cell = cells(agenda(wb.auto), "whoscored")["EPL"]
        assert cell["state"] == "held" and "had none" not in cell["why"] and "Leeds v Fulham: no events returned" in cell["why"]

    going(body)


# ------------------------------------------------------------------ trying WhoScored again by hand


def only_epl(choice="full"):
    return {"leagues": ["EPL"], "events": {"enabled": True, "choice": {lg: choice if lg == "EPL" else "off" for lg in LEAGUES}, "seasons_back": 0}}


def runs(spawned, *, lists=False) -> int:
    """How many times WhoScored was asked for matches (or, with ``lists``, for the fixtures and results alone)."""
    return len([c for c in spawned if "events" in c and ("--list-only" in c) == lists])


async def cycle(wb, spawned, *, lists=False) -> int:
    """One look of the updater, to the end of what it started."""
    await wb.auto.run_once()
    await asyncio.gather(*wb.auto._reapers)
    return runs(spawned, lists=lists)


def test_update_now_reads_whoscored_again_though_it_had_nothing_at_the_last_look(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, **only_epl())
        wbs.append(wb)
        assert await cycle(wb, spawned) == 1                                                      # it ends well and stores nothing
        now[0] += EVENT_REST + 1
        assert await cycle(wb, spawned) == 1 and cells(agenda(wb.auto), "whoscored")["EPL"]["state"] == "held"      # by itself it waits
        said = agenda(wb.auto)["update"]
        assert any("WhoScored" in w and "Premier League" in w for w in said["will"]) and any("WhoScored" in b for b in said["brief"])
        assert not any("last look" in w for w in said["wont"])
        now[0] += EVENT_REST + 1
        wb.auto.run_now()
        assert await cycle(wb, spawned) == 2                                                      # a person asks: it is read
        now[0] += EVENT_REST + 1
        assert await cycle(wb, spawned) == 2                                                      # once, and then it waits again

    going(body)


@pytest.mark.parametrize("choice", ["full", "results"])
def test_update_now_says_that_it_asks_whoscored_again_after_a_failure_and_does(tmp_path, monkeypatch, choice):
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, proc=lambda: Proc(code=2), **only_epl(choice))
        wbs.append(wb)
        assert await cycle(wb, spawned, lists=choice == "results") == 1
        now[0] += EVENT_REST + 1
        said = agenda(wb.auto)["update"]
        assert any("WhoScored once more" in w and "Premier League" in w for w in said["will"]) and "WhoScored, asked again" in said["brief"] and said["seconds"] > 0
        wb.auto.run_now()
        assert await cycle(wb, spawned, lists=choice == "results") == 2

    going(body)


@pytest.mark.parametrize("choice, prefix", [("full", EVENT_RUN_PREFIX), ("results", LIST_RUN_PREFIX)])
def test_a_failed_run_noted_as_a_look_by_an_earlier_version_holds_nothing(tmp_path, monkeypatch, choice, prefix):
    """Until 3.1.0 a run that failed left the same note as one that found nothing, and the note outlived the update: the laptop it was fixed for still waited."""
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, **only_epl(choice))
        wbs.append(wb)
        monkeypatch.setattr(wb.auto, "_start_events", _nothing)
        await wb.auto.run_once()                                                                  # Understat's table: the season is known
        monkeypatch.undo()
        monkeypatch.setattr(AutoSync, "events_capability", staticmethod(lambda: {"available": True, "reason": None, "browser": "/bin/true"}))
        finished = wb.auto._finished(wb.fill.cached("EPL", SEASON))
        wb.store.kv_set(f"{prefix}EPL:{SEASON}", {"played": finished, "stored": 0, "at": now[0] - 1000})
        wb.store.kv_set(f"{FAIL_PREFIX}events:EPL:{SEASON}", {"n": 2, "error": "the fetcher exited with status 2", "at": now[0] - 900, "next_try": now[0] - 300})
        assert cells(agenda(wb.auto), "whoscored")["EPL"]["state"] == "due"
        assert await cycle(wb, spawned, lists=choice == "results") == 1

    going(body)


async def _nothing(*_a, **_k):
    return None


def test_update_now_leaves_a_run_under_way_and_a_pause_alone(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, proc=Running, **only_epl())
        wbs.append(wb)
        await wb.auto.run_once()
        assert wb.auto._proc_alive()
        wb.auto.run_now()
        await wb.auto.run_once()
        wb.auto._proc.returncode = 0
        await asyncio.gather(*wb.auto._reapers)
        now[0] += EVENT_REST + 1
        assert runs(spawned) == 1
        await wb.auto.run_once()
        assert runs(spawned) == 1                                                          # what it found out still counts
        wb.auto.pause_events(True)
        wb.auto.run_now()
        await wb.auto.run_once()
        assert runs(spawned) == 1 and any("you paused it" in w for w in agenda(wb.auto)["update"]["wont"])

    going(body)


def test_a_failure_with_nothing_left_to_read_is_no_promise(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, now = app(tmp_path, monkeypatch, **only_epl("results"))
        wbs.append(wb)
        await cycle(wb, [])
        assert wb.events.put_list("EPL", SEASON, listed(raw_league(), done=2), fetched_at=now[0])      # read a moment ago
        wb.store.kv_set(f"{FAIL_PREFIX}events:EPL:{SEASON}", {"n": 1, "error": "x", "at": now[0], "next_try": now[0] + 300})
        said = agenda(wb.auto)["update"]
        assert not any("WhoScored" in b for b in said["brief"] + said["will"]) and not said["whoscored"]      # and so no button

    going(body)


def test_what_a_person_asks_for_is_read_from_the_site_not_from_the_stored_list(tmp_path, monkeypatch):
    """The fetcher uses a match list read in the last hours again, and leaves a match that failed alone for half a day: not when someone asks."""
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, **only_epl())
        wbs.append(wb)
        await cycle(wb, spawned)
        assert "--asked" not in spawned[-1]
        now[0] += EVENT_REST + 1
        await cycle(wb, spawned)                                                                 # the list on its own
        now[0] += EVENT_REST + 1
        wb.auto.run_now()
        assert await cycle(wb, spawned) == 2 and "--asked" in spawned[-1]
        now[0] += 4 * 3600
        assert await cycle(wb, spawned) == 3 and "--asked" not in spawned[-1]                    # asked once is once

    going(body)


@pytest.mark.parametrize("kind", ["matchday", "list", "retry"])
def test_update_now_during_another_kind_of_run_still_counts(tmp_path, monkeypatch, kind):
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, **only_epl())
        wbs.append(wb)
        await cycle(wb, spawned)
        now[0] += EVENT_REST + 1
        await cycle(wb, spawned)
        wb.auto._proc, wb.auto._proc_key, wb.auto._proc_kind = Running(), ("EPL", SEASON), kind
        assert any("missing match" in w for w in agenda(wb.auto)["update"]["will"])
        wb.auto.run_now()
        wb.auto._proc.returncode = 0
        now[0] += EVENT_REST + 1
        assert await cycle(wb, spawned) == 2

    going(body)


@pytest.mark.parametrize("late", [0, 100])
def test_update_now_reads_an_earlier_season_too_when_understat_is_down(tmp_path, monkeypatch, late):
    async def body(wbs):
        chosen = only_epl()
        chosen["events"]["seasons_back"] = 1
        wb, provider, spawned, now = app(tmp_path, monkeypatch, **chosen, seasons_back=1)
        wbs.append(wb)
        provider.league = lambda code, season: down(code, season)
        for _ in range(4):
            await cycle(wb, spawned)
            now[0] += EVENT_REST + 1
        seasons = lambda: [c[c.index("--seasons") + 1] for c in spawned if "events" in c and "--list-only" not in c]      # noqa: E731
        assert sorted(seasons()) == [str(SEASON - 1), str(SEASON)]
        assert any(f"{SEASON - 1}/" in w and "WhoScored" in w for w in agenda(wb.auto)["update"]["will"])
        now[0] += late                                                                            # Understat's own wait still on, or just over
        wb.auto.run_now()
        for _ in range(3):
            await cycle(wb, spawned)
            now[0] += EVENT_REST + 1
        assert sorted(seasons()) == sorted([str(SEASON - 1), str(SEASON)] * 2)

    going(body)


@pytest.mark.parametrize("choice", ["full", "results"])
def test_a_used_up_limit_is_said_and_offers_no_try(tmp_path, monkeypatch, choice):
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, **only_epl(choice))
        wbs.append(wb)
        monkeypatch.setattr(wb.auto.budget, "left", lambda source: 0 if source == "whoscored" else 1000)
        await cycle(wb, spawned)
        said = agenda(wb.auto)
        assert not said["update"]["whoscored"] and not any("WhoScored" in w for w in said["update"]["will"])
        assert any("daily limit" in w and "WhoScored" in w for w in said["update"]["wont"])
        assert cells(said, "whoscored")["EPL"]["state"] == "held" and said["next"]["whoscored"]["at"] > now[0] + EVENT_REST
        assert not [c for c in spawned if "events" in c]

    going(body)


def test_catching_up_that_waits_for_a_match_being_played_is_not_promised(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, proc=lambda: Proc(code=2), **only_epl())
        wbs.append(wb)
        await cycle(wb, spawned)
        now[0] += EVENT_REST + 1
        assert agenda(wb.auto)["update"]["whoscored"]
        monkeypatch.setattr(wb.auto, "matchday", lambda t: ({}, [(t + 300, "full-time event data of A v B")]))
        said = agenda(wb.auto)["update"]
        assert not said["whoscored"] and not any("WhoScored" in w for w in said["will"]) and any("being played" in w for w in said["wont"])

    going(body)


def test_a_failure_of_an_earlier_season_shows_at_its_league(tmp_path, monkeypatch):
    async def body(wbs):
        chosen = only_epl()
        chosen["events"]["seasons_back"] = 1
        wb, _provider, _spawned, now = app(tmp_path, monkeypatch, **chosen)
        wbs.append(wb)
        await wb.auto.run_once()
        await asyncio.gather(*wb.auto._reapers)
        finished = wb.auto._finished
        monkeypatch.setattr(wb.auto, "_finished", lambda ls: 0 if ls.season == SEASON else finished(ls))      # this season lacks nothing
        wb.store.kv_set(f"{FAIL_PREFIX}events:EPL:{SEASON - 1}", {"n": 1, "error": "status 2", "at": now[0], "next_try": now[0] + 300})
        cell = cells(agenda(wb.auto), "whoscored")["EPL"]
        assert cell["state"] == "waiting" and f"{SEASON - 1}/" in cell["why"] and "status 2" in cell["why"]

    going(body)


def test_a_match_that_failed_by_itself_is_not_called_one_the_site_lacks(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, **only_epl())
        wbs.append(wb)
        await cycle(wb, spawned)
        ledger.note_failure(wb.store, "EPL", SEASON, 7, label="Reds v Blues", date=None, error="no events returned", now=now[0])
        cell = cells(agenda(wb.auto), "whoscored")["EPL"]
        assert cell["state"] == "held" and "Reds v Blues" in cell["why"] and "had none" not in cell["why"]

    going(body)


def test_a_full_time_read_the_site_refuses_is_spaced_out_and_a_person_need_not_wait(tmp_path, monkeypatch):
    """It was started again the moment it had failed, one browser after another, until four hours after the kickoff."""
    async def body(wbs):
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, proc=lambda: Proc(code=2), **only_epl())
        wbs.append(wb)
        await wb.auto.run_once()
        await asyncio.gather(*wb.auto._reapers)
        wb.store.kv_delete(f"{FAIL_PREFIX}events:EPL:{SEASON}")
        spawned.clear()
        now[0] = max(k for f in wb.fill.cached("EPL", SEASON).fixtures if (k := matchclock.kickoff(f)) is not None) + matchclock.FT_READ + 60
        reads = lambda: len([c for c in spawned if "--targets" in c])      # noqa: E731
        await cycle(wb, spawned)
        assert reads() == 1
        for _ in range(5):
            await cycle(wb, spawned)
        assert reads() == 1 and min(at for at, _why in wb.auto._events_wake(now[0])) > now[0] + 60
        wb.auto.run_now()
        await cycle(wb, spawned)
        assert reads() == 2
        for _ in range(6):
            now[0] += MATCHDAY_HOLD + 1
            await cycle(wb, spawned)
        assert reads() == 8                                                                       # never further apart than that: the match has just ended

    going(body)


def test_an_earlier_season_is_whoscoreds_to_read_when_understat_is_off(tmp_path, monkeypatch):
    async def body(wbs):
        chosen = only_epl()
        chosen["events"]["seasons_back"] = 1
        chosen["leagues"] = ["Serie_A"]
        wb, _provider, spawned, now = app(tmp_path, monkeypatch, **chosen, seasons_back=1)
        wbs.append(wb)
        for _ in range(4):
            await cycle(wb, spawned)
            now[0] += EVENT_REST + 1
        assert str(SEASON - 1) in {c[c.index("--seasons") + 1] for c in spawned if "events" in c}

    going(body)


def test_a_used_up_limit_is_not_blamed_for_a_list_that_is_not_due_yet(tmp_path, monkeypatch):
    async def body(wbs):
        wb, _provider, _spawned, now = app(tmp_path, monkeypatch, **only_epl("results"))
        wbs.append(wb)
        assert wb.events.put_list("EPL", SEASON, listed(raw_league(), done=2), fetched_at=now[0])
        now[0] = next_midnight(now[0]) - 3600
        wb.events.put_list("EPL", SEASON, listed(raw_league(), done=2), fetched_at=now[0])
        monkeypatch.setattr(wb.auto.budget, "left", lambda source: 0 if source == "whoscored" else 1000)
        assert wb.auto._events_wake(now[0])[-1] == (now[0] + LIST_AGE, "fixtures and results")

    going(body)
