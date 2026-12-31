from app.analytics.player_detail import outcomes as detail_outcomes
from app.analytics.player_outcomes import KINDS_BY_KEY, outcome_breakdown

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
