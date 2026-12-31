import json

import numpy as np
import pytest

from app.analytics.player_detail import outcomes as detail_outcomes
from app.analytics.player_outcomes import (
    KINDS_BY_KEY,
    build_match_outcomes,
    outcome_baselines,
    outcome_breakdown,
    outcome_impact,
    public_kinds,
    sum_impact,
)
from app.data.normalize import normalize_league
from app.events import movestats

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
    assert shot["his"] == {"n": 40, "num": 12, "value": 0.3, "qualified": True, "rank": 3, "pct": 61.0}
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


C_1000 = {"prog": 8, "prog_shot": 2, "carry_prog": 3, "crosses": 1}
I_1000 = {"shots": 2, "xg": 0.5, "xg_known": 1, "side_shots": 9, "side_xg": 1.2, "side_xg_known": 3, "shot_share": 0.2222, "xg_share": 0.4167}
C_1006 = {"prog": 1, "prog_shot": 0, "mv_in": 2}
I_1006 = {"shots": 0, "xg": None, "xg_known": 0, "side_shots": 10, "side_xg": None, "side_xg_known": 0, "shot_share": 0.0, "xg_share": None}
C_UNLINKED = {"prog": 4.5, "prog_shot": 2, "takeons_won": 1}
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
    assert (first["opp"], first["opp_short"], first["home"], first["gf"], first["ga"], first["result"]) == ("Delta Town", "DEL", True, 0, 1, "l")
    assert (bench["events"], bench["page"], bench["counters"], bench["impact"], bench["minutes"]) == (False, True, None, None, 30)
    assert (unlinked["match_id"], unlinked["page"], unlinked["round"], unlinked["events"], unlinked["opp"]) == (None, False, None, True, "Delta Town")
    assert (unlinked["opp_short"], unlinked["counters"], unlinked["impact"]) == ("Del", C_UNLINKED, I_UNLINKED)
    assert (linked["match_id"], linked["page"], linked["round"], linked["events"], linked["minutes"]) == (1006, True, 4, True, 90.5)
    assert (linked["counters"], linked["impact"]) == (C_1006, I_1006)

    assert got["totals"] == {"prog": 13.5, "prog_shot": 4, "carry_prog": 3, "crosses": 1, "mv_in": 2, "takeons_won": 1}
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
