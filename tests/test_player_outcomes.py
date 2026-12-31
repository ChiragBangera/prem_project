import asyncio
import copy
import json
import time
from datetime import date

import numpy as np
import pytest
from starlette.testclient import TestClient

from app.analytics.player_detail import outcomes as detail_outcomes
from app.analytics.player_outcomes import (
    KINDS,
    KINDS_BY_KEY,
    build_match_outcomes,
    outcome_baselines,
    outcome_breakdown,
    outcome_impact,
    public_kinds,
    sum_impact,
)
from app.api import create_app
from app.config import Settings
from app.data.normalize import normalize_league
from app.events import movestats
from app.sync.demofeed import DemoEventFeed
from app.workbench import Workbench
from app.workbench.fill import OFFSET

from .conftest import raw_league
from .events_kit import AWAY, counters, end, ev, gold, silver
from .test_player_trend import BO, CY, bo_pages, cy_pages

COUNTS = {
    "prog": 125, "prog_shot": 24, "prog_lost": 43, "carry_prog": 39, "carry_prog_shot": 5, "carry_prog_lost": 11,
    "takeons_won": 3, "takeons_won_shot": 0, "takeons_won_lost": 2, "crosses": 5, "crosses_shot": 1,
    "f3_entry": 0, "f3_entry_shot": 0, "mv_in": 10, "mv_shot_in": 2, "mv_lost": 3, "mv_broken": 4,
}


def test_breakdown_splits_kinds_and_omits_zero_kinds():
    got = outcome_breakdown(COUNTS, {"progpass_shot_pct": 55.0, "move_shot_pct": 40.0, "progact_lost_pct": 33.0})
    items = {i["key"]: i for i in got["items"]}
    assert "f3entry_shot_pct" not in items
    prog = items["progpass_shot_pct"]
    assert (prog["n"], prog["shot"], prog["lost"], prog["other"]) == (125, 24, 43, 58)
    assert (prog["shot_share"], prog["lost_share"], prog["other_share"]) == (0.192, 0.344, 0.464)
    assert prog["pct"] == 55.0 and prog["estimate"] is False
    cross = items["cross_shot_pct"]
    assert cross["lost"] is None and cross["other"] == 4 and cross["lost_share"] is None and cross["other_share"] == 0.8
    takeon = items["takeon_shot_pct"]
    assert (takeon["n"], takeon["shot"], takeon["lost"], takeon["other"]) == (3, 0, 2, 1)
    assert items["carryprog_shot_pct"]["estimate"] is True
    assert got["moves"] == 10 and got["lost"] == 3 and got["broken"] == 4
    ms = got["moves_summary"]
    assert (ms["n"], ms["shot"], ms["lost"], ms["broken"], ms["shot_share"]) == (10, 2, 3, 4, 0.2)
    assert (ms["pct"], ms["lost_pctile"], ms["broken_pctile"]) == (40.0, None, None)
    assert "lost_share" not in ms and "broken_share" not in ms
    comb = got["combined"]
    assert (comb["key"], comb["n"], comb["shot"], comb["lost"], comb["other"]) == ("progact_shot_pct", 164, 29, 54, 81)
    assert (comb["shot_share"], comb["lost_share"], comb["other_share"]) == (0.177, 0.329, 0.494)
    assert comb["pct"] is None and comb["lost_pctile"] == 33.0 and comb["estimate"] is True


def test_outcomes_for_profile_keeps_existing_shape_and_percentiles():
    assert detail_outcomes({"ev_c": None}) is None and detail_outcomes({}) is None
    got = detail_outcomes({"ev_c": COUNTS, "full_pct": {"progpass_shot_pct": 55.0, "movelost90": 61.0, "movebroken90": 70.0}})
    assert got["moves"] == 10 and got["lost"] == 3 and got["broken"] == 4
    assert [i["key"] for i in got["items"]] == ["progpass_shot_pct", "carryprog_shot_pct", "takeon_shot_pct", "cross_shot_pct", "move_shot_pct"]
    assert got["moves_summary"]["lost_pctile"] == 61.0 and got["moves_summary"]["broken_pctile"] == 70.0
    assert KINDS_BY_KEY["progact_shot_pct"]["counters"]["total"] == ("prog", "carry_prog")
    assert KINDS_BY_KEY["cross_shot_pct"]["lost_metric"] is None


def test_breakdown_without_counts_or_pct_keeps_combined_and_null_shares():
    got = outcome_breakdown({})
    assert got["items"] == []
    assert got["moves"] == 0 and got["lost"] == 0 and got["broken"] == 0
    comb = got["combined"]
    assert (comb["key"], comb["n"], comb["shot"], comb["lost"], comb["other"]) == ("progact_shot_pct", 0, 0, 0, 0)
    assert (comb["shot_share"], comb["lost_share"], comb["other_share"]) == (None, None, None)
    assert comb["pct"] is None and comb["lost_pctile"] is None and comb["estimate"] is True
    ms = got["moves_summary"]
    assert (ms["shot_share"], ms["pct"], ms["lost_pctile"], ms["broken_pctile"]) == (None, None, None, None)


def row(pid, group="MID", *, ev=True, in_pool=True, pct=None, **counters):
    return {"id": pid, "name": f"Player {pid}", "team": "Club", "group": group, "ev_c": dict(counters) if ev else None,
            "ev_in_pool": in_pool, "full_pct": pct or {}}


def test_impact_keeps_unknown_xg_blank_and_computes_shares():
    pm = {"shots": 3, "shot": 4, "n": 10, "shot_xg": 0.75, "shot_xg_known": 2}
    tm = {"shots": 12, "shot_xg": 1.5, "shot_xg_known": 6}
    assert outcome_impact(pm, tm) == {
        "shots": 3, "xg": 0.75, "xg_known": 2, "side_shots": 12, "side_xg": 1.5, "side_xg_known": 6, "shot_share": 0.25, "xg_share": 0.5,
    }
    assert outcome_impact({"shots": 1, "shot_xg": 0.0, "shot_xg_known": 0}, tm)["xg"] is None
    assert outcome_impact({"shots": 1, "shot_xg": 0.0, "shot_xg_known": 1}, tm)["xg"] == 0.0

    none = outcome_impact(pm, None)
    assert (none["side_shots"], none["side_xg"], none["side_xg_known"]) == (None, None, None)
    assert (none["shot_share"], none["xg_share"]) == (None, None)

    zero_shots = outcome_impact(pm, {"shots": 0, "shot_xg": 0.0, "shot_xg_known": 0})
    assert (zero_shots["side_xg"], zero_shots["shot_share"], zero_shots["xg_share"]) == (None, None, None)

    unknown_side = outcome_impact(pm, {"shots": 12, "shot_xg": 0.0, "shot_xg_known": 0})
    assert (unknown_side["side_xg"], unknown_side["xg_share"]) == (None, None)

    zero_side_xg = outcome_impact(pm, {"shots": 12, "shot_xg": 0.0, "shot_xg_known": 2})
    assert (zero_side_xg["side_xg"], zero_side_xg["side_xg_known"], zero_side_xg["xg_share"]) == (0.0, 2, None)

    unknown_self = outcome_impact({"shots": 1, "shot_xg": 0.0, "shot_xg_known": 0}, tm)
    assert (unknown_self["xg"], unknown_self["xg_share"]) == (None, None)

    partial = outcome_impact({"shots": 5, "shot_xg": 0.9, "shot_xg_known": 2}, {"shots": 10, "shot_xg": 2.4, "shot_xg_known": 4})
    assert (partial["xg"], partial["xg_known"], partial["side_xg"], partial["side_xg_known"]) == (0.9, 2, 2.4, 4)
    assert (partial["shot_share"], partial["xg_share"]) == (0.5, round(0.9 / 2.4, 4))


def test_sum_impact_adds_totals_before_shares():
    one = {"shots": 3, "xg": 0.75, "xg_known": 2, "side_shots": 12, "side_xg": 1.5, "side_xg_known": 6, "shot_share": 0.25, "xg_share": 0.5}
    two = {"shots": 1, "xg": 0.5, "xg_known": 1, "side_shots": 8, "side_xg": 4.0, "side_xg_known": 4, "shot_share": 0.125, "xg_share": 0.125}
    assert sum_impact([one, two]) == {
        "matches": 2, "shots": 4, "xg": 1.25, "xg_known": 3, "side_shots": 20, "side_xg": 5.5, "side_xg_known": 10, "shot_share": 0.2, "xg_share": 0.2273,
    }
    assert sum_impact([]) == {
        "matches": 0, "shots": 0, "xg": None, "xg_known": 0, "side_shots": 0, "side_xg": None, "side_xg_known": 0, "shot_share": None, "xg_share": None,
    }


def test_corner_linked_move_counts_two_moves_one_unique_shot():
    events = [
        ev("Pass", 1, x=30, y=50, end_x=55, end_y=50, minute=1, second=0),
        ev("Pass", 2, x=55, y=50, end_x=60, end_y=50, minute=1, second=3, outcome=0),
        ev("Interception", 9, team=AWAY, x=40, y=50, minute=1, second=4),
        ev("Pass", 9, team=AWAY, x=40, y=50, end_x=45, end_y=50, minute=1, second=6, outcome=0),
        ev("Pass", 1, x=30, y=50, end_x=70, end_y=50, minute=2, second=0),
        ev("TakeOn", 3, x=70, y=50, minute=2, second=3),
        ev("Pass", 3, x=80, y=20, end_x=92, end_y=50, minute=2, second=6, outcome=0, quals=("Cross",)),
        ev("Pass", 2, x=99, y=1, end_x=90, end_y=50, minute=2, second=40, quals=("CornerTaken",)),
        ev("MissedShots", 4, x=90, y=50, minute=2, second=43, isShot=True),
    ]
    m = silver([*events, end()])
    shot_index = next(i for i in m.play_indices() if m.row(i)["type"] == "MissedShots")
    team = movestats.team_moves([m], "Reds", xg_of=lambda _m: {shot_index: 0.3})
    assert (team["shot"], team["shots"], team["shot_xg"], team["shot_xg_known"]) == (2, 1, 0.3, 1)
    reds = next(t for t in gold([*events, end()])["teams"] if t["name"] == "Reds")
    assert reds["c"]["mv_shot_in"] == 2
    c = counters(events)
    assert (c[1]["mv_in"], c[1]["mv_shot_in"]) == (2, 1) and (c[2]["mv_in"], c[2]["mv_shot_in"]) == (2, 1)
    pm = movestats.player_moves([(0, m)], 3, xg_of=lambda _m: {shot_index: 0.3})
    assert (pm["shot"], pm["shots"], pm["shot_xg"], pm["shot_xg_known"]) == (1, 1, 0.3, 1)


def test_baselines_qualify_by_pool_attempts_and_role():
    rows = [
        row(1, prog=20, prog_shot=2, prog_lost=4),
        row(2, prog=25, prog_shot=5, prog_lost=3),
        row(3, prog=30, prog_shot=6, prog_lost=3),
        row(4, prog=35, prog_shot=7, prog_lost=7),
        row(5, prog=40, prog_shot=12, prog_lost=5, pct={"progpass_shot_pct": 61.0}),
        row(6, prog=45, prog_shot=9, prog_lost=9),
        row(7, prog=50, prog_shot=25, prog_lost=10),
        row(8, prog=55, prog_shot=11, prog_lost=11),
        row(9, prog=60, prog_shot=18, prog_lost=6),
        row(10, prog=15, prog_shot=3, prog_lost=5),
        row(11, "DEF", prog=20, prog_shot=1, prog_lost=2),
        row(12, "DEF", prog=30, prog_shot=12, prog_lost=1),
        row(13, "DEF", prog=40, prog_shot=4, prog_lost=8),
        row(14, "DEF", prog=50, prog_shot=5, prog_lost=15),
        row(15, "DEF", prog=60, prog_shot=6, prog_lost=24),
        row(90, ev=False, prog=50, prog_shot=45, prog_lost=1, pct={"progpass_shot_pct": 99.0}),
        row(91, in_pool=False, prog=50, prog_shot=45, prog_lost=1, pct={"progpass_shot_pct": 99.0}),
        row(92, "GK", prog=50, prog_shot=25, prog_lost=1),
        row(93, "MID", prog=14, prog_shot=14, prog_lost=1),
    ]
    got = outcome_baselines(rows, "MID", 5)
    entry = got["progpass_shot_pct"]
    assert (entry["key"], entry["label"], entry["unit"], entry["estimate"], entry["min_attempts"]) == (
        "progpass_shot_pct", "Progressive passes", "progressive passes", False, 15,
    )
    shot = entry["shot"]
    role_values = [2 / 20, 5 / 25, 6 / 30, 7 / 35, 12 / 40, 9 / 45, 25 / 50, 11 / 55, 18 / 60, 3 / 15]
    league_values = role_values + [1 / 20, 12 / 30, 4 / 40, 5 / 50, 6 / 60]
    for pool, values in ((shot["role"], role_values), (shot["league"], league_values)):
        p25, median, p75 = np.percentile(values, (25, 50, 75))
        assert pool["n"] == len(values)
        assert (pool["p25"], pool["median"], pool["p75"]) == (round(float(p25), 3), round(float(median), 3), round(float(p75), 3))
    assert shot["role"]["best"] == {"id": 7, "name": "Player 7", "team": "Club", "group": "MID", "n": 50, "value": 0.5, "shot": 25}
    assert shot["league"]["best"] == shot["role"]["best"]
    assert shot["his"] == {
        "n": 40, "num": 12, "value": 0.3, "qualified": True, "rank": 3, "pct": 61.0,
        "role_applies": True, "in_pool": True, "meets_min": True,
    }
    assert len(shot["leaders"]) == 10
    assert all(e["id"] not in (90, 91, 92, 93) for e in shot["leaders"])
    assert shot["leaders"][0]["id"] == 7 and shot["leaders"][0]["rank"] == 1 and shot["leaders"][0]["is_player"] is False
    his_leader = next(e for e in shot["leaders"] if e["id"] == 5)
    assert (his_leader["rank"], his_leader["is_player"]) == (3, True)

    lost = entry["lost"]
    assert lost["league"]["best"] == {"id": 12, "name": "Player 12", "team": "Club", "group": "DEF", "n": 30, "value": 0.033, "lost": 1}
    assert all(e["id"] not in (90, 91, 92, 93) for e in lost["leaders"])

    unqualified = outcome_baselines(rows, "MID", 91)["progpass_shot_pct"]["shot"]["his"]
    assert (unqualified["qualified"], unqualified["pct"], unqualified["rank"]) == (False, None, None)
    assert (unqualified["n"], unqualified["num"], unqualified["value"]) == (50, 45, 0.9)
    assert (unqualified["role_applies"], unqualified["in_pool"], unqualified["meets_min"]) == (True, False, True)


def test_baselines_gate_small_pools_and_suppress_percentiles():
    mid = [row(i, prog=10 + 10 * i, prog_shot=2 * i) for i in range(1, 8)]
    att = [row(20 + i, "ATT", prog=20 + 10 * i, prog_shot=3 * i) for i in range(1, 4)]
    first = mid[0]
    first["full_pct"] = {"progpass_shot_pct": 88.0}
    got = outcome_baselines([*mid, *att], "MID", 1)["progpass_shot_pct"]["shot"]
    assert got["his"]["qualified"] is True and got["his"]["pct"] is None
    assert got["role"] is None and got["league"]["n"] == 10
    assert got["his"]["rank"] is not None and len(got["leaders"]) == 10

    only7 = outcome_baselines(mid, "MID", 1)["progpass_shot_pct"]["shot"]
    assert only7["his"]["qualified"] is True and only7["his"]["pct"] is None
    assert only7["role"] is None and only7["league"] is None and only7["his"]["rank"] is None
    assert not only7.get("leaders")

    mid8 = [row(i, prog=10 + 10 * i, prog_shot=2 * i) for i in range(1, 9)]
    mid8[0]["full_pct"] = {"progpass_shot_pct": 88.0}
    eight = outcome_baselines(mid8, "MID", 1)["progpass_shot_pct"]["shot"]
    assert eight["role"]["n"] == 8 and eight["league"]["n"] == 8
    assert eight["his"]["qualified"] is True and eight["his"]["pct"] == 88.0

    excluded = [
        row(30, in_pool=False, prog=50, prog_shot=25, pct={"progpass_shot_pct": 99.0}),
        row(31, prog=14, prog_shot=7, pct={"progpass_shot_pct": 99.0}),
    ]
    for pid in (30, 31):
        his = outcome_baselines([*mid8, *excluded], "MID", pid)["progpass_shot_pct"]["shot"]["his"]
        assert (his["qualified"], his["pct"], his["rank"]) == (False, None, None)


def test_baselines_rank_ties_top10_cut_and_rounding_boundary():
    rows = [
        row(1, prog=20, prog_shot=10),
        row(2, prog=20, prog_shot=10),
        row(3, prog=20, prog_shot=10),
        *[row(i, prog=20, prog_shot=1) for i in range(4, 9)],
    ]
    rows[0]["name"], rows[1]["name"], rows[2]["name"] = "Zed", "Amy", "Amy"
    shot = outcome_baselines(rows, "MID", 2)["progpass_shot_pct"]["shot"]
    assert [(e["id"], e["name"], e["rank"]) for e in shot["leaders"][:3]] == [(2, "Amy", 1), (3, "Amy", 1), (1, "Zed", 1)]
    assert shot["leaders"][3]["rank"] == 4
    assert shot["his"]["rank"] == 1

    eleven = [row(i, prog=100, prog_shot=10 * (10 - i)) for i in range(1, 10)]
    eleven.append(row(10, prog=100, prog_shot=5))
    eleven.append(row(11, prog=100, prog_shot=5))
    eleven[9]["name"], eleven[10]["name"] = "Beta", "Alpha"
    cut = outcome_baselines(eleven, "MID", 11)["progpass_shot_pct"]["shot"]
    assert len(cut["leaders"]) == 10 and cut["leaders"][-1]["id"] == 11 and cut["leaders"][-1]["name"] == "Alpha"
    assert cut["leaders"][-1]["rank"] == 10 and cut["his"]["rank"] == 10
    assert all(e["id"] != 10 for e in cut["leaders"])

    no_leaders = outcome_baselines(eleven, "MID", 11, top=0)["progpass_shot_pct"]["shot"]
    assert "leaders" not in no_leaders

    boundary = [
        row(1, prog=600, prog_shot=100),
        row(2, prog=10000, prog_shot=1671),
        *[row(i, prog=20, prog_shot=1) for i in range(3, 9)],
    ]
    rounded = outcome_baselines(boundary, "MID", 1)["progpass_shot_pct"]["shot"]
    assert rounded["leaders"][0]["id"] == 2 and rounded["leaders"][0]["rank"] == 1 and rounded["leaders"][0]["value"] == 0.167
    assert rounded["leaders"][1]["id"] == 1 and rounded["leaders"][1]["rank"] == 2 and rounded["leaders"][1]["value"] == 0.167
    assert rounded["his"]["rank"] == 2


def test_baselines_lost_views_and_missing_percentiles():
    rows = [
        row(1, prog=20, prog_shot=4, prog_lost=4, carry_prog=20, carry_prog_shot=2, carry_prog_lost=2),
        row(2, prog=25, prog_shot=5, prog_lost=1, carry_prog=20, carry_prog_shot=1, carry_prog_lost=3),
        row(3, prog=30, prog_shot=6, prog_lost=3, carry_prog=20, carry_prog_shot=3, carry_prog_lost=1),
        row(4, prog=35, prog_shot=7, prog_lost=5, carry_prog=20, carry_prog_shot=2, carry_prog_lost=2),
        row(5, prog=40, prog_shot=12, prog_lost=2, carry_prog=20, carry_prog_shot=2, carry_prog_lost=1,
            pct={"progpass_shot_pct": 55.0, "progact_lost_pct": 44.0}),
        row(6, prog=45, prog_shot=9, prog_lost=6, carry_prog=20, carry_prog_shot=4, carry_prog_lost=4),
        row(7, prog=50, prog_shot=25, prog_lost=7, carry_prog=20, carry_prog_shot=5, carry_prog_lost=5),
        row(8, prog=55, prog_shot=11, prog_lost=8, carry_prog=20, carry_prog_shot=2, carry_prog_lost=2),
    ]
    got = outcome_baselines(rows, "MID", 5)
    assert got["cross_shot_pct"]["lost"] is None
    assert got["move_shot_pct"]["lost"] is None
    prog_lost = got["progpass_shot_pct"]["lost"]
    assert prog_lost["league"]["best"] == {"id": 2, "name": "Player 2", "team": "Club", "group": "MID", "n": 25, "value": 0.04, "lost": 1}
    assert prog_lost["his"]["qualified"] is True and prog_lost["his"]["pct"] is None
    assert got["carryprog_shot_pct"]["lost"]["his"]["qualified"] is True
    assert got["carryprog_shot_pct"]["lost"]["his"]["pct"] is None
    combined_lost = got["progact_shot_pct"]["lost"]
    assert combined_lost["his"]["qualified"] is True and combined_lost["his"]["pct"] == 44.0
    assert got["progact_shot_pct"]["min_attempts"] == 20


def test_public_kinds_lists_action_kinds_with_min_attempts():
    kinds = public_kinds()
    assert [k["key"] for k in kinds] == [
        "progpass_shot_pct", "carryprog_shot_pct", "takeon_shot_pct", "cross_shot_pct", "f3entry_shot_pct", "progact_shot_pct",
    ]
    assert [k["min_attempts"] for k in kinds] == [15, 15, 8, 10, 15, 20]
    by_key = {k["key"]: k for k in kinds}
    assert "move_shot_pct" not in by_key
    assert by_key["progact_shot_pct"]["counters"] == {
        "total": ["prog", "carry_prog"], "shot": ["prog_shot", "carry_prog_shot"], "lost": ["prog_lost", "carry_prog_lost"],
    }
    assert by_key["cross_shot_pct"]["counters"]["lost"] is None
    assert by_key["cross_shot_pct"]["label"] == "Crosses (attempts)"
    assert json.loads(json.dumps(kinds)) == kinds


@pytest.fixture(scope="module")
def league():
    return normalize_league(raw_league(played=True), "EPL", 2025)


C_1000 = {"min": 72.5, "prog": 8, "prog_shot": 2, "carry_prog": 3, "crosses": 1}
I_1000 = {"shots": 2, "xg": 0.5, "xg_known": 1, "side_shots": 9, "side_xg": 1.2, "side_xg_known": 3, "shot_share": 0.2222, "xg_share": 0.4167}
C_1006 = {"min": 90.5, "prog": 1, "prog_shot": 0, "mv_in": 2}
I_1006 = {"shots": 0, "xg": None, "xg_known": 0, "side_shots": 10, "side_xg": None, "side_xg_known": 0, "shot_share": 0.0, "xg_share": None}
C_UNLINKED = {"min": 90, "prog": 4.5, "prog_shot": 2, "takeons_won": 1}
I_UNLINKED = {"shots": 1, "xg": 0.3, "xg_known": 1, "side_shots": 8, "side_xg": 1.1, "side_xg_known": 2, "shot_share": 0.125, "xg_share": 0.2727}


def test_match_rows_keep_appearances_without_events_and_sum_event_counters(league):
    pages = {fid: bo_pages()[fid] for fid in (1000, 1002, 1006)}
    events = {1000: {"counters": dict(C_1000), "impact": dict(I_1000)}}
    event_games = [
        {
            "match_id": 1006, "round": 4, "page": True, "date": "2025-09-06", "opp": "Alpha FC", "opp_short": "ALP",
            "home": False, "gf": 1, "ga": 0, "result": "w", "minutes": 90.5, "counters": dict(C_1006), "impact": dict(I_1006),
        },
        {
            "match_id": None, "round": None, "page": False, "date": "2025-09-01", "opp": "Delta Town", "opp_short": "Del",
            "home": True, "gf": 1, "ga": 0, "result": "w", "minutes": 90, "counters": dict(C_UNLINKED), "impact": dict(I_UNLINKED),
        },
    ]
    before_events, before_games = events[1000], [dict(g) for g in event_games]

    got = build_match_outcomes(BO, league, pages, event_of=events.get, event_games=event_games)
    rows = got["rows"]
    assert [r["match_id"] for r in rows] == [1000, 1002, None, 1006]
    assert [r["i"] for r in rows] == [0, 1, 2, 3]
    assert all(r["season"] == 2025 for r in rows)
    assert all(isinstance(r["minutes"], (int, float)) for r in rows)
    assert all(r["result"] in ("w", "l", "d", None) for r in rows)
    assert 1004 not in [r["match_id"] for r in rows]

    first, bench, unlinked, linked = rows
    assert (first["events"], first["page"], first["counters"], first["impact"]) == (True, True, C_1000, I_1000)
    assert (first["event_minutes"], first["event_only"]) == (72.5, False)
    assert (first["opp"], first["opp_short"], first["home"], first["gf"], first["ga"], first["result"]) == ("Delta Town", "DEL", True, 0, 1, "l")
    assert (bench["events"], bench["page"], bench["counters"], bench["impact"], bench["minutes"], bench["event_minutes"], bench["event_only"]) == (False, True, None, None, 30, None, False)
    assert (unlinked["match_id"], unlinked["page"], unlinked["round"], unlinked["events"], unlinked["opp"]) == (None, False, None, True, "Delta Town")
    assert (unlinked["event_minutes"], unlinked["event_only"]) == (90, True)
    assert (unlinked["opp_short"], unlinked["counters"], unlinked["impact"]) == ("Del", C_UNLINKED, I_UNLINKED)
    assert (linked["match_id"], linked["page"], linked["round"], linked["events"], linked["minutes"]) == (1006, True, 4, True, 90.5)
    assert (linked["event_minutes"], linked["event_only"], linked["counters"], linked["impact"]) == (90.5, True, C_1006, I_1006)

    assert got["totals"] == {"min": 253.0, "prog": 13.5, "prog_shot": 4, "carry_prog": 3, "crosses": 1, "mv_in": 2, "takeons_won": 1}
    assert events[1000] == before_events and event_games == before_games


def test_builder_handles_player_with_no_appearances(league):
    got = build_match_outcomes(BO, league, {}, event_of=lambda _fid: None)
    assert got == {"rows": [], "totals": {}}


def test_builder_lists_a_transferred_players_matches_from_both_clubs(league):
    events = {
        1003: {"counters": {"prog": 5, "carry_prog": 2}, "impact": dict(I_1000)},
        1011: {"counters": {"prog": 3, "takeons_won": 1}, "impact": dict(I_1006)},
    }
    got = build_match_outcomes(CY, league, cy_pages(), event_of=events.get)
    rows = got["rows"]
    assert [r["match_id"] for r in rows] == [1003, 1004, 1007, 1011]
    assert [r["i"] for r in rows] == [0, 1, 2, 3]
    assert [r["round"] for r in rows] == [2, 3, 4, 6]
    assert [(r["home"], r["opp"], r["opp_short"], r["gf"], r["ga"], r["result"], r["minutes"], r["events"]) for r in rows] == [
        (False, "Delta Town", "DEL", 0, 0, "d", 90, True),
        (False, "Alpha FC", "ALP", 1, 1, "d", 90, False),
        (False, "Beta United", "BET", 0, 1, "l", 60, False),
        (True, "Delta Town", "DEL", 2, 0, "w", 90, True),
    ]
    assert all(r["page"] is True for r in rows)
    assert rows[1]["counters"] is None and rows[1]["impact"] is None
    assert rows[2]["counters"] is None and rows[2]["impact"] is None
    assert rows[0]["counters"] == {"prog": 5, "carry_prog": 2} and rows[0]["impact"] == I_1000
    assert rows[3]["counters"] == {"prog": 3, "takeons_won": 1} and rows[3]["impact"] == I_1006
    assert got["totals"] == {"prog": 8, "carry_prog": 2, "takeons_won": 1}


# ---------------------------------------------------------------------- the endpoint, against the demo world


@pytest.fixture(scope="module")
def events_client(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(DemoEventFeed, "targets", lambda self: [("EPL", 2020)])
        app = create_app(Settings(data_dir=tmp_path_factory.mktemp("outcomes"), demo=True, demo_events=True, min_interval=0), today=date(2021, 1, 15))
        with TestClient(app) as c:
            deadline = time.time() + 180
            while time.time() < deadline:
                rows = [e for e in c.get("/api/data/status").json()["events"] if e["league"] == "EPL" and e["season"] == 2020]
                if rows and rows[0]["status"] and not rows[0]["status"]["running"] and rows[0]["status"].get("finished"):
                    break
                time.sleep(0.5)
            else:
                raise AssertionError("the demo event feed did not finish the EPL season in time")
            yield c


def scout(client) -> dict:
    """Scout rows once background role learning has finished (the first request legitimately moves roles and percentiles once)."""
    for _ in range(80):
        body = client.get("/api/players", params={"leagues": "EPL", "seasons": "2020", "min_minutes": 1}).json()
        if not body["enrichment"]["roles"]["running"] and not body["enrichment"]["ages"]["running"]:
            return client.get("/api/players", params={"leagues": "EPL", "seasons": "2020", "min_minutes": 1}).json()
        time.sleep(0.25)
    raise AssertionError("enrichment did not finish")


def qualified(client):
    """A qualified outfielder with progressive-pass data, and his Profile fetched first (it may update role knowledge once)."""
    body = scout(client)
    keys = body["keys"]
    col = keys.index("progpass_shot_pct")
    rows = [r for r in body["rows"] if r["group"] != "GK" and r["ev_in_pool"] and r["v"][col] is not None]
    assert rows
    picked = max(rows, key=lambda r: r["ev_minutes"])
    profile = client.get(f"/api/player/{picked['id']}", params={"league": "EPL", "season": "2020"})
    assert profile.status_code == 200
    return picked, profile.json()


def outcomes(client, player_id: int, **params):
    return client.get(f"/api/player/{player_id}/outcomes", params={"league": "EPL", "season": "2020", **params})


def _sum_events(rows):
    totals: dict = {}
    for m in rows:
        if not m["events"]:
            continue
        for key, value in m["counters"].items():
            totals[key] = totals.get(key, 0) + value
    return totals


def _assert_summary_matches(rows, summary):
    totals = _sum_events(rows)
    items = {i["key"]: i for i in summary["items"]}
    for spec in KINDS:
        if spec["key"] == "progact_shot_pct":
            continue
        n = sum(totals.get(c, 0) for c in spec["counters"]["total"])
        shot = sum(totals.get(c, 0) for c in spec["counters"]["shot"])
        lost = None if spec["counters"]["lost"] is None else sum(totals.get(c, 0) for c in spec["counters"]["lost"])
        if n == 0:
            assert spec["key"] not in items
            continue
        item = items[spec["key"]]
        assert item["n"] == n and item["shot"] == shot and item["lost"] == lost
        assert item["other"] == n - shot - (lost or 0)
    comb = KINDS_BY_KEY["progact_shot_pct"]
    cn = sum(totals.get(c, 0) for c in comb["counters"]["total"])
    cs = sum(totals.get(c, 0) for c in comb["counters"]["shot"])
    cl = sum(totals.get(c, 0) for c in comb["counters"]["lost"])
    got = summary["combined"]
    assert (got["n"], got["shot"], got["lost"], got["other"]) == (cn, cs, cl, cn - cs - cl)
    assert summary["moves"] == totals.get("mv_in", 0)
    assert summary["lost"] == totals.get("mv_lost", 0)
    assert summary["broken"] == totals.get("mv_broken", 0)
    ms = summary["moves_summary"]
    assert (ms["n"], ms["shot"], ms["lost"], ms["broken"]) == (
        totals.get("mv_in", 0), totals.get("mv_shot_in", 0), totals.get("mv_lost", 0), totals.get("mv_broken", 0))


def test_outcomes_endpoint_shape_reconciles_with_profile_and_baselines(events_client):
    picked, profile = qualified(events_client)
    got = outcomes(events_client, picked["id"])
    assert got.status_code == 200
    body = got.json()
    assert body["available"] is True
    assert {"scope", "player", "meta", "kinds", "summary", "matches", "baselines", "coverage"} <= set(body)

    detail = profile["detail"]["outcomes"]
    summary = body["summary"]
    assert detail["items"] == summary["items"]
    assert detail["combined"] == summary["combined"]
    assert detail["moves_summary"] == summary["moves_summary"]
    for key in ("moves", "lost", "broken"):
        assert detail[key] == summary[key]
    assert "leaders" not in detail["baselines"]["progpass_shot_pct"]["shot"]
    prof = detail["baselines"]["progpass_shot_pct"]["shot"]
    live = body["baselines"]["progpass_shot_pct"]["shot"]
    assert prof["his"] == live["his"] and prof["role"] == live["role"] and prof["league"] == live["league"]
    for base in detail["baselines"].values():
        for view_name in ("shot", "lost"):
            view = base.get(view_name)
            if view is not None:
                assert "leaders" not in view

    ms = body["matches"]
    assert ms and any(m["events"] for m in ms)
    _assert_summary_matches(ms, summary)

    cov = body["coverage"]
    assert cov["appearances"] > 0 and cov["events"] > 0
    assert cov["roster_events"] + cov["no_events"] == cov["appearances"]
    assert cov["events"] == sum(1 for m in ms if m["events"])
    assert cov["events"] == cov["roster_events"] + cov["event_only"]
    assert cov["minutes"] == round(sum(m.get("event_minutes", 0) for m in ms if m["events"]), 1)
    assert all((m["event_minutes"] is not None) == m["events"] for m in ms)
    assert all(m["event_minutes"] == m["counters"].get("min", 0) for m in ms if m["events"])
    assert all(m["event_minutes"] is None for m in ms if not m["events"])

    kinds = body["kinds"]
    assert kinds == public_kinds()
    public = {k["key"]: k for k in kinds}
    assert set(public) <= set(body["baselines"])
    for key, spec in public.items():
        assert body["baselines"][key]["min_attempts"] == spec["min_attempts"]

    items = {i["key"]: i for i in summary["items"]}
    for key, base in body["baselines"].items():
        for view_name in ("shot", "lost"):
            view = base.get(view_name)
            if view is None:
                continue
            if "leaders" in view:
                assert len(view["leaders"]) <= 10
                assert all(e["n"] >= base["min_attempts"] for e in view["leaders"])
                assert all({"id", "name", "team", "group", "n", "value", "rank", "is_player"} <= set(e) for e in view["leaders"])
            his = view["his"]
            for pool_name in ("role", "league"):
                pool = view[pool_name]
                if pool is not None:
                    assert pool["n"] >= 8
                    assert pool["p25"] <= pool["median"] <= pool["p75"]
            if his["rank"] is not None:
                assert view["league"] is not None
                assert 1 <= his["rank"] <= view["league"]["n"]
                mine = [e for e in view.get("leaders", []) if e["is_player"]]
                if mine:
                    assert mine[0]["rank"] == his["rank"]
        shot = base["shot"]["his"]
        if shot["qualified"] and shot["pct"] is not None:
            if key == "progact_shot_pct":
                assert shot["pct"] == summary["combined"]["pct"]
            else:
                assert key in items and shot["pct"] == items[key]["pct"]
        lost_view = base.get("lost")
        if lost_view is not None:
            lhis = lost_view["his"]
            if lhis["qualified"] and lhis["pct"] is not None:
                assert key == "progact_shot_pct" and lhis["pct"] == summary["combined"]["lost_pctile"]

    imp = summary["impact"]
    event_rows = [m for m in ms if m["events"]]
    eimp = [m["impact"] for m in event_rows]
    assert imp["matches"] == len(eimp)
    assert imp["shots"] == sum(i["shots"] for i in eimp)
    assert imp["xg_known"] == sum(i["xg_known"] for i in eimp)
    assert imp["side_shots"] == sum(i["side_shots"] for i in eimp)
    assert (imp["xg"] is None) == (imp["xg_known"] == 0)
    assert (imp["side_xg"] is None) == (imp["side_xg_known"] == 0)
    assert imp["shot_share"] == (round(imp["shots"] / imp["side_shots"], 4) if imp["side_shots"] > 0 else None)
    if imp["xg_known"] and imp["side_xg_known"] and imp["side_xg"] is not None and imp["side_xg"] > 0:
        assert imp["xg_share"] == round(
            sum(i["xg"] for i in eimp if i["xg_known"]) / sum(i["side_xg"] for i in eimp if i["side_xg_known"]), 4)
    else:
        assert imp["xg_share"] is None
    for m in event_rows:
        i = m["impact"]
        assert (i["xg"] is None) == (i["xg_known"] == 0)
        assert (i["side_xg"] is None) == (i["side_xg_known"] == 0)
        assert i["shot_share"] == (round(i["shots"] / i["side_shots"], 4) if i["side_shots"] > 0 else None)
        assert i["moves"] == m["counters"].get("mv_in", 0)
        assert i["moves_shot"] == m["counters"].get("mv_shot_in", 0)
        assert i["moves_lost"] == m["counters"].get("mv_lost", 0)
        assert i["moves_broken"] == m["counters"].get("mv_broken", 0)


def test_outcomes_multi_season_reconciles_and_reindexes(events_client):
    picked, _ = qualified(events_client)
    got = events_client.get(f"/api/player/{picked['id']}/outcomes", params={"league": "EPL", "seasons": "2019,2020"})
    assert got.status_code == 200
    body = got.json()
    assert body["available"] is True
    assert body["scope"]["seasons"] == [2019, 2020]
    ms = body["matches"]
    assert [m["i"] for m in ms] == list(range(len(ms)))
    assert all(m["season"] in (2019, 2020) for m in ms)
    assert all(not m["events"] for m in ms if m["season"] == 2019)
    _assert_summary_matches(ms, body["summary"])
    explicit = events_client.get(f"/api/player/{picked['id']}/outcomes", params={"league": "EPL", "season": "2020", "seasons": "2019,2020"})
    assert explicit.status_code == 200 and explicit.json()["scope"]["note"] is None


def test_outcomes_resolves_offset_ids(events_client):
    picked, _ = qualified(events_client)
    wb = events_client.app.state.wb
    info = wb.links.for_season(wb.fill.cached("EPL", 2020))
    assert info is not None
    wid = info["players"][picked["id"]]
    canonical = outcomes(events_client, picked["id"]).json()
    assert canonical["available"] is True
    shifted = outcomes(events_client, OFFSET + wid).json()
    assert shifted["player"]["id"] == picked["id"]
    assert shifted["available"] is True
    # age_seconds is the age of the cached league at the moment of each request and can tick between them.
    assert {k: v for k, v in shifted.items() if k != "meta"} == {k: v for k, v in canonical.items() if k != "meta"}
    assert {k: v for k, v in shifted["meta"].items() if k != "age_seconds"} == {k: v for k, v in canonical["meta"].items() if k != "age_seconds"}


def test_outcomes_unavailable_without_events_and_unlinked(tmp_path):
    app = create_app(Settings(data_dir=tmp_path / "plain", demo=True, demo_events=False, min_interval=0), today=date(2021, 1, 15))
    with TestClient(app) as c:
        rid = scout(c)["rows"][0]["id"]
        got = outcomes(c, rid)
        assert got.status_code == 200
        body = got.json()
        assert body["available"] is False
        assert "No event data" in body["reason"] and "Data page" in body["reason"]
        assert body["matches"] == []
        assert body["player"]["id"] == rid and body["scope"]["league"] == "EPL"

    small = tmp_path / "small"
    settings = Settings(data_dir=small, demo=True, demo_events=False, min_interval=0)
    wb = Workbench(settings, today=date(2021, 1, 15))

    class EPLFeed(DemoEventFeed):
        def targets(self):
            return [("EPL", 2020)]

    feed = EPLFeed(wb, limit=40)

    async def fill():
        feed.start()
        await feed.wait()
        await wb.close()

    asyncio.run(fill())

    app = create_app(settings, today=date(2021, 1, 15))
    with TestClient(app) as c:
        live = c.app.state.wb
        rows = {r["id"]: r for r in scout(c)["rows"]}
        info = live.links.for_season(live.fill.cached("EPL", 2020))
        assert info is not None
        candidates = [us for us in sorted(info["players"]) if us < OFFSET and rows.get(us, {}).get("ev_minutes", 0) > 0]
        assert candidates
        uid = candidates[0]
        wid = info["players"][uid]
        before = outcomes(c, uid)
        assert before.status_code == 200 and before.json()["available"] is True
        live.links.set_override("EPL", 2020, "players", wid, 0)
        after = outcomes(c, uid)
        assert after.status_code == 200
        body = after.json()
        assert body["available"] is False and "matched safely" in body["reason"]


def test_outcomes_memo_invalidates_when_match_epoch_changes(events_client):
    picked, _ = qualified(events_client)
    wb = events_client.app.state.wb
    first = outcomes(events_client, picked["id"])
    assert first.status_code == 200
    before = first.json()
    assert before["available"] is True and before["coverage"]["appearances"] > 0
    original_pages = wb.fill.pages
    try:
        wb.repo.epochs["match"] = wb.repo.epochs.get("match", 0) + 1
        wb.fill.pages = lambda ls: {}
        second = outcomes(events_client, picked["id"])
        assert second.status_code == 200
        after = second.json()
        assert after["available"] is True
        assert after["coverage"]["appearances"] != before["coverage"]["appearances"]
        assert after["coverage"]["appearances"] == 0
        assert after["coverage"]["event_only"] == len(after["matches"])
        _assert_summary_matches(after["matches"], after["summary"])
    finally:
        wb.fill.pages = original_pages
        wb.repo.epochs["match"] = wb.repo.epochs.get("match", 0) + 1


def test_outcomes_keep_gold_counters_when_silver_is_missing(events_client):
    picked, _ = qualified(events_client)
    wb = events_client.app.state.wb
    first = outcomes(events_client, picked["id"])
    assert first.status_code == 200
    before = first.json()
    assert before["available"] is True
    before_rows = [m for m in before["matches"] if m["events"]]
    assert before_rows
    original_silver = wb.events.silver

    def no_silver(*_args, **_kwargs):
        return None

    try:
        wb.events.silver = no_silver
        wb.repo.epochs["match"] = wb.repo.epochs.get("match", 0) + 1
        second = outcomes(events_client, picked["id"])
        assert second.status_code == 200
        after = second.json()
        assert after["available"] is True
        after_rows = [m for m in after["matches"] if m["events"]]
        assert [(m["season"], m["match_id"], m["date"], m["counters"]) for m in after_rows] == [
            (m["season"], m["match_id"], m["date"], m["counters"]) for m in before_rows]
        for m in after_rows:
            imp = m["impact"]
            assert imp["moves"] == m["counters"].get("mv_in", 0)
            assert imp["moves_shot"] == m["counters"].get("mv_shot_in", 0)
            assert imp["moves_lost"] == m["counters"].get("mv_lost", 0)
            assert imp["moves_broken"] == m["counters"].get("mv_broken", 0)
            for key in ("shots", "xg", "xg_known", "side_shots", "side_xg", "side_xg_known", "shot_share", "xg_share"):
                assert imp[key] is None
        assert after["summary"]["items"] == before["summary"]["items"]
        assert after["summary"]["combined"] == before["summary"]["combined"]
        for key in ("moves", "lost", "broken"):
            assert after["summary"][key] == before["summary"][key]
        _assert_summary_matches(after["matches"], after["summary"])
        assert after["summary"]["impact"]["matches"] == len(after_rows)
        assert after["summary"]["impact"]["shots"] == 0 and after["summary"]["impact"]["xg"] is None
    finally:
        wb.events.silver = original_silver
        wb.repo.epochs["match"] = wb.repo.epochs.get("match", 0) + 1


def test_outcomes_build_possessions_once_per_event_match(events_client, monkeypatch):
    import app.workbench.pages.player as player_module
    from app.events import movestats as ms

    picked, _ = qualified(events_client)
    wb = events_client.app.state.wb
    original = player_module.build_possessions
    calls = []

    def counting(match):
        calls.append(match.game)
        return original(match)

    def must_not_rebuild(_match):
        raise AssertionError("movestats should use the prebuilt moves")

    monkeypatch.setattr(player_module, "build_possessions", counting)
    monkeypatch.setattr(ms, "build_possessions", must_not_rebuild)
    monkeypatch.setattr(ms, "led_to_shot", must_not_rebuild)
    wb.repo.epochs["match"] = wb.repo.epochs.get("match", 0) + 1
    got = outcomes(events_client, picked["id"])
    assert got.status_code == 200
    body = got.json()
    assert body["available"] is True
    event_rows = [m for m in body["matches"] if m["events"]]
    assert event_rows and len(calls) == len(event_rows)
    assert len(set(calls)) == len(calls)
    _assert_summary_matches(body["matches"], body["summary"])


def test_outcomes_route_refuses_unknown_player_and_bad_params(events_client):
    picked, _ = qualified(events_client)
    assert outcomes(events_client, 999999999).status_code == 404
    assert events_client.get(f"/api/player/{picked['id']}/outcomes", params={"league": "Nowhere"}).status_code == 422
    assert events_client.get(f"/api/player/{picked['id']}/outcomes", params={"league": "EPL", "season": "1999"}).status_code in (404, 422)


# ---------------------------------------------------------------------- focused workbench backbone tests


TARGET = 100009


def _match_with(provider, season: int, player_id: int = TARGET):
    data = provider.season_data("EPL", season)
    match = next(m for m in data.matches.values()
                 if any(a.player.id == player_id for apps in m.lineups.values() for a in apps))
    return data, match


def _matches_with(provider, season: int, player_id: int = TARGET, count: int = 2):
    data = provider.season_data("EPL", season)
    found = [m for m in data.matches.values()
             if any(a.player.id == player_id for apps in m.lineups.values() for a in apps)]
    return data, found[:count]


def _small_demo_app(tmp_path, wb):
    asyncio.run(wb.close())
    return create_app(Settings(data_dir=tmp_path, demo=True, demo_events=False, min_interval=0), today=date(2021, 1, 15))


def test_outcomes_workbench_keeps_an_unlinked_gold_game(tmp_path):
    from app.data.demo.events import game_id, synthesize_match

    settings = Settings(data_dir=tmp_path, demo=True, demo_events=False, min_interval=0)
    wb = Workbench(settings, today=date(2021, 1, 15))
    data, match = _match_with(wb.provider, 2020)
    doc = synthesize_match(data, match)
    wb.events.ingest("EPL", 2020, game_id(match), doc)
    fake = copy.deepcopy(doc)
    fake["startTime"], fake["score"], fake["ftScore"] = "2019-07-01T15:00:00", "7 : 0", "7 : 0"
    wb.events.ingest("EPL", 2020, 999_000_001, fake)
    app = _small_demo_app(tmp_path, wb)
    with TestClient(app) as c:
        got = c.get(f"/api/player/{TARGET}/outcomes", params={"league": "EPL", "season": "2020"})
        assert got.status_code == 200
        body = got.json()
        assert body["available"] is True
        rows = body["matches"]
        assert any(r["match_id"] == match.id and r["events"] for r in rows)
        unlinked = [r for r in rows if r["match_id"] is None]
        assert len(unlinked) == 1
        row = unlinked[0]
        assert (row["events"], row["event_only"], row["page"], row["round"], row["date"]) == (True, True, False, None, "2019-07-01")
        assert row["minutes"] == row["event_minutes"] and row["event_minutes"] > 0
        assert body["coverage"]["event_only"] == len(rows)
        _assert_summary_matches(rows, body["summary"])


def test_outcomes_workbench_keeps_zero_minute_gold_counters(tmp_path):
    from app.data.demo.events import game_id, synthesize_match
    from app.events.counters import GOLD_KIND

    settings = Settings(data_dir=tmp_path, demo=True, demo_events=False, min_interval=0)
    wb = Workbench(settings, today=date(2021, 1, 15))
    data, matches = _matches_with(wb.provider, 2020, count=2)
    for match in matches:
        wb.events.ingest("EPL", 2020, game_id(match), synthesize_match(data, match))
    zero_match = matches[1]
    game = game_id(zero_match)
    wid = 5_000_000 + TARGET
    gold = copy.deepcopy(wb.events.gold("EPL", 2020, game))
    rec = next(r for r in gold["players"] if r["id"] == wid)
    rec["c"] = {"min": 0.0, "prog": 2, "prog_shot": 1}
    wb.store.put(GOLD_KIND, f"EPL:2020:{game}", gold, source="derived", complete=True)
    app = _small_demo_app(tmp_path, wb)
    with TestClient(app) as c:
        got = c.get(f"/api/player/{TARGET}/outcomes", params={"league": "EPL", "season": "2020"})
        assert got.status_code == 200
        body = got.json()
        assert body["available"] is True
        rows = [r for r in body["matches"] if r["events"]]
        assert len(rows) == 2
        zero = next(r for r in rows if r["match_id"] == zero_match.id)
        assert (zero["minutes"], zero["event_minutes"]) == (0, 0)
        assert zero["counters"] == {"min": 0.0, "prog": 2, "prog_shot": 1}
        assert body["summary"]["items"]
        _assert_summary_matches(rows, body["summary"])


def test_outcomes_workbench_multi_season_events_reconcile_and_reindex(tmp_path):
    from app.data.demo.events import game_id, synthesize_match

    settings = Settings(data_dir=tmp_path, demo=True, demo_events=False, min_interval=0)
    wb = Workbench(settings, today=date(2021, 1, 15))
    for season in (2019, 2020):
        data, match = _match_with(wb.provider, season)
        wb.events.ingest("EPL", season, game_id(match), synthesize_match(data, match))
    app = _small_demo_app(tmp_path, wb)
    with TestClient(app) as c:
        got = c.get(f"/api/player/{TARGET}/outcomes", params={"league": "EPL", "season": "2020", "seasons": "2019,2020"})
        assert got.status_code == 200
        body = got.json()
        assert body["available"] is True
        assert body["scope"]["seasons"] == [2019, 2020] and body["scope"]["note"] is None
        rows = body["matches"]
        assert [r["i"] for r in rows] == list(range(len(rows)))
        for season in (2019, 2020):
            season_rows = [r for r in rows if r["season"] == season]
            assert len(season_rows) == 1
            assert season_rows[0]["events"] is True and any(season_rows[0]["counters"].get(k) for k in ("prog", "carry_prog", "mv_in", "f3_entry"))
        _assert_summary_matches(rows, body["summary"])


def test_outcomes_retries_when_version_changes_during_dataset_acquisition(events_client, monkeypatch):
    picked, _ = qualified(events_client)
    wb = events_client.app.state.wb
    pid = picked["id"]
    before = outcomes(events_client, pid).json()
    assert before["available"] is True
    target = next(m for m in before["matches"] if m["events"] and m["match_id"] is not None)
    info = wb.links.for_season(wb.fill.cached("EPL", 2020))
    game = next(g for g, f in info["all_fixtures"].items() if f.id == target["match_id"])
    wid = info["players"][pid]
    original_gold, original_version = wb.events.gold, wb.events.version
    original_pwv = wb.datasets.players_with_version
    token = {"n": 0}
    changed = {"done": False}
    calls = {"n": 0}

    def gold(code, season, gid):
        body = original_gold(code, season, gid)
        if changed["done"] and gid == game:
            body = copy.deepcopy(body)
            for rec in body["players"]:
                if rec["id"] == wid:
                    rec["c"] = {**rec["c"], "prog": rec["c"].get("prog", 0) + 1}
            return body
        return body

    def version(code, season):
        return (*original_version(code, season), token["n"])

    async def racing(targets):
        ds, fetched, ver = await original_pwv(targets)
        calls["n"] += 1
        if calls["n"] == 1:
            changed["done"] = True
            token["n"] += 1
        return ds, fetched, ver

    monkeypatch.setattr(wb.events, "gold", gold)
    monkeypatch.setattr(wb.events, "version", version)
    monkeypatch.setattr(wb.datasets, "players_with_version", racing)
    try:
        got = outcomes(events_client, pid)
        assert got.status_code == 200
        body = got.json()
        assert body["available"] is True
        assert calls["n"] == 2
        old_prog = next(i for i in before["summary"]["items"] if i["key"] == "progpass_shot_pct")["n"]
        new_prog = next(i for i in body["summary"]["items"] if i["key"] == "progpass_shot_pct")["n"]
        assert new_prog == old_prog + 1
        _assert_summary_matches(body["matches"], body["summary"])
        again = outcomes(events_client, pid).json()
        assert again["summary"]["items"] == body["summary"]["items"]
        assert again["matches"] == body["matches"]
        assert calls["n"] == 3
    finally:
        monkeypatch.setattr(wb.datasets, "players_with_version", original_pwv)
        monkeypatch.setattr(wb.events, "gold", original_gold)
        monkeypatch.setattr(wb.events, "version", original_version)
        wb.events._agg.clear()
        wb.links._links.clear()
        wb.memo._values.clear()
