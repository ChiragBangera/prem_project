"""What a player's actions led to: shared outcome definitions and breakdown math."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Sequence

import numpy as np

from app.analytics.player_trend import his_matches
from app.analytics.players import applies
from app.data.models import LeagueSeason, MatchPage
from app.metrics.player import PLAYER_METRICS

_METRICS_BY_KEY = {m.key: m for m in PLAYER_METRICS}

KINDS: tuple[dict, ...] = (
    {
        "key": "progpass_shot_pct", "label": "Progressive passes", "unit": "progressive passes",
        "estimate": False, "action": True, "metric_key": "progpass_shot_pct", "lost_metric": None,
        "counters": {"total": ("prog",), "shot": ("prog_shot",), "lost": ("prog_lost",)},
    },
    {
        "key": "carryprog_shot_pct", "label": "Progressive carries", "unit": "progressive carries",
        "estimate": True, "action": True, "metric_key": "carryprog_shot_pct", "lost_metric": None,
        "counters": {"total": ("carry_prog",), "shot": ("carry_prog_shot",), "lost": ("carry_prog_lost",)},
    },
    {
        "key": "takeon_shot_pct", "label": "Take-ons won", "unit": "take-ons won",
        "estimate": False, "action": True, "metric_key": "takeon_shot_pct", "lost_metric": None,
        "counters": {"total": ("takeons_won",), "shot": ("takeons_won_shot",), "lost": ("takeons_won_lost",)},
    },
    {
        "key": "cross_shot_pct", "label": "Crosses (attempts)", "unit": "crosses attempted",
        "estimate": False, "action": True, "metric_key": "cross_shot_pct", "lost_metric": None,
        "counters": {"total": ("crosses",), "shot": ("crosses_shot",), "lost": None},
    },
    {
        "key": "f3entry_shot_pct", "label": "Final-third entries", "unit": "final-third entries",
        "estimate": True, "action": True, "metric_key": "f3entry_shot_pct", "lost_metric": None,
        "counters": {"total": ("f3_entry",), "shot": ("f3_entry_shot",), "lost": None},
    },
    {
        "key": "move_shot_pct", "label": "Moves he was part of", "unit": "moves",
        "estimate": False, "action": False, "metric_key": "move_shot_pct", "lost_metric": None,
        "counters": {"total": ("mv_in",), "shot": ("mv_shot_in",), "lost": None},
    },
    {
        "key": "progact_shot_pct", "label": "Progressive passes and carries", "unit": "progressive passes and carries",
        "estimate": True, "action": True, "metric_key": "progact_shot_pct", "lost_metric": "progact_lost_pct",
        "counters": {"total": ("prog", "carry_prog"), "shot": ("prog_shot", "carry_prog_shot"), "lost": ("prog_lost", "carry_prog_lost")},
    },
)

KINDS_BY_KEY: dict[str, dict] = {kind["key"]: kind for kind in KINDS}


def _count(counts: dict, names: tuple[str, ...]) -> int:
    return sum(int(counts.get(name, 0)) for name in names)


def _row(counts: dict, spec: dict) -> dict:
    n = _count(counts, spec["counters"]["total"])
    shot = _count(counts, spec["counters"]["shot"])
    lost = None if spec["counters"]["lost"] is None else _count(counts, spec["counters"]["lost"])
    other = n - shot - (lost or 0)
    return {
        "key": spec["key"], "label": spec["label"], "n": n, "shot": shot, "lost": lost, "other": other,
        "shot_share": round(shot / n, 3) if n else None,
        "lost_share": None if lost is None else (round(lost / n, 3) if n else None),
        "other_share": round(other / n, 3) if n else None,
    }


def outcome_breakdown(counts: dict, pct: dict | None = None) -> dict:
    """For every outcome kind, how many actions, how many came to a shot and how many were followed by a loss."""
    pct = pct or {}
    items = []
    for spec in KINDS:
        if spec["key"] == "progact_shot_pct":
            continue
        row = _row(counts, spec)
        if row["n"] == 0:
            continue
        row["pct"] = pct.get(spec["metric_key"])
        row["estimate"] = spec["estimate"]
        items.append(row)

    combined_spec = KINDS_BY_KEY["progact_shot_pct"]
    combined = _row(counts, combined_spec)
    combined["pct"] = pct.get(combined_spec["metric_key"])
    combined["lost_pctile"] = pct.get(combined_spec["lost_metric"])
    combined["estimate"] = combined_spec["estimate"]

    moves = int(counts.get("mv_in", 0))
    lost = int(counts.get("mv_lost", 0))
    broken = int(counts.get("mv_broken", 0))
    moves_shot = int(counts.get("mv_shot_in", 0))
    moves_summary = {
        "n": moves, "shot": moves_shot, "lost": lost, "broken": broken,
        "shot_share": round(moves_shot / moves, 3) if moves else None,
        "pct": pct.get("move_shot_pct"), "lost_pctile": pct.get("movelost90"), "broken_pctile": pct.get("movebroken90"),
    }
    return {"items": items, "combined": combined, "moves": moves, "lost": lost, "broken": broken, "moves_summary": moves_summary}


def outcome_impact(pm: dict, tm: dict | None) -> dict:
    """A player's moves in one match and his side's totals: shots, known xG and their shares."""
    shots = int(pm.get("shots") or 0)
    xg_known = int(pm.get("shot_xg_known") or 0)
    xg = pm.get("shot_xg") if xg_known else None
    side_shots = int(tm.get("shots") or 0) if tm is not None else None
    side_xg_known = int(tm.get("shot_xg_known") or 0) if tm is not None else None
    side_xg = tm.get("shot_xg") if tm is not None and side_xg_known else None
    shot_share = round(shots / side_shots, 4) if side_shots is not None and side_shots > 0 else None
    xg_share = None
    if xg_known and tm is not None and side_xg_known and tm.get("shot_xg") is not None and tm["shot_xg"] > 0 and pm.get("shot_xg") is not None:
        xg_share = round(pm["shot_xg"] / tm["shot_xg"], 4)
    return {
        "shots": shots, "xg": xg, "xg_known": xg_known, "side_shots": side_shots, "side_xg": side_xg,
        "side_xg_known": side_xg_known, "shot_share": shot_share, "xg_share": xg_share,
    }


def sum_impact(impacts: Sequence[dict]) -> dict:
    """Sum match impacts first, then compute the shares from the summed totals."""
    impacts = list(impacts)
    shots = sum(int(i.get("shots") or 0) for i in impacts)
    xg_known = sum(int(i.get("xg_known") or 0) for i in impacts)
    side_shots = sum(int(i.get("side_shots") or 0) for i in impacts)
    side_xg_known = sum(int(i.get("side_xg_known") or 0) for i in impacts)
    xg_sum = sum(float(i["xg"]) for i in impacts if i.get("xg_known") and i.get("xg") is not None)
    side_xg_sum = sum(float(i["side_xg"]) for i in impacts if i.get("side_xg_known") and i.get("side_xg") is not None)
    xg = round(xg_sum, 2) if xg_known else None
    side_xg = round(side_xg_sum, 2) if side_xg_known else None
    shot_share = round(shots / side_shots, 4) if side_shots > 0 else None
    xg_share = round(xg_sum / side_xg_sum, 4) if xg_known and side_xg_known and side_xg_sum > 0 else None
    return {
        "matches": len(impacts), "shots": shots, "xg": xg, "xg_known": xg_known, "side_shots": side_shots,
        "side_xg": side_xg, "side_xg_known": side_xg_known, "shot_share": shot_share, "xg_share": xg_share,
    }


def _baseline_view(rows: Sequence[dict], spec: dict, group: str, player_id: int, *, lost: bool, minimum_peers: int, top: int) -> dict:
    metric_key = spec["lost_metric"] if lost and spec["lost_metric"] else spec["metric_key"]
    metric = _METRICS_BY_KEY[metric_key]
    min_n = metric.min_den
    total_names = spec["counters"]["total"]
    num_names = spec["counters"]["lost" if lost else "shot"]
    volume_key = "lost" if lost else "shot"

    qualified: list[dict] = []
    for r in rows:
        counts = r.get("ev_c")
        if not counts or not r.get("ev_in_pool") or not applies(metric, str(r.get("group") or "")):
            continue
        n = _count(counts, total_names)
        if n < min_n:
            continue
        num = _count(counts, num_names)
        raw = num / n
        qualified.append({
            "raw": raw,
            "entry": {
                "id": r.get("id"), "name": r.get("name", ""), "team": r.get("team", ""), "group": r.get("group"),
                "n": n, "value": round(raw, 3), volume_key: num,
            },
        })

    if lost:
        league_sorted = sorted(qualified, key=lambda item: (item["raw"], item["entry"]["name"], item["entry"]["id"]))
    else:
        league_sorted = sorted(qualified, key=lambda item: (-item["raw"], item["entry"]["name"], item["entry"]["id"]))
    role_sorted = [item for item in league_sorted if item["entry"]["group"] == group]

    def pool(items: list[dict]) -> dict | None:
        if not items or len(items) < minimum_peers:
            return None
        p25, median, p75 = np.percentile([item["raw"] for item in items], (25, 50, 75))
        return {
            "n": len(items), "p25": round(float(p25), 3), "median": round(float(median), 3),
            "p75": round(float(p75), 3), "best": dict(items[0]["entry"]),
        }

    role_pool, league_pool = pool(role_sorted), pool(league_sorted)

    ranks: list[int] = []
    pos = 0
    while pos < len(league_sorted):
        end = pos + 1
        while end < len(league_sorted) and league_sorted[end]["raw"] == league_sorted[pos]["raw"]:
            end += 1
        ranks.extend([pos + 1] * (end - pos))
        pos = end

    his_row = next((r for r in rows if r.get("id") == player_id), None)
    his_counts = his_row.get("ev_c") if his_row is not None else None
    n = _count(his_counts or {}, total_names)
    num = _count(his_counts or {}, num_names)
    his_raw = num / n if n else None
    role_applies = bool(his_row is not None and applies(metric, str(his_row.get("group") or "")))
    in_pool = bool(his_row is not None and his_row.get("ev_in_pool"))
    meets_min = bool(his_row is not None and his_counts and n >= min_n)
    qualified_his = bool(his_row is not None and his_counts and role_applies and in_pool and meets_min)
    if qualified_his and league_pool is not None:
        rank = next(
            (ranks[j] for j, item in enumerate(league_sorted) if item["entry"]["id"] == player_id and item["raw"] == his_raw),
            None,
        )
    else:
        rank = None
    pct_key = metric_key if not lost or spec["lost_metric"] else None
    pct = None
    if qualified_his and role_pool is not None and pct_key is not None and his_row is not None:
        pct = (his_row.get("full_pct") or {}).get(pct_key)
    his = {
        "n": n, "num": num, "value": round(his_raw, 3) if his_raw is not None else None,
        "qualified": qualified_his, "rank": rank, "pct": pct,
        "role_applies": role_applies, "in_pool": in_pool, "meets_min": meets_min,
    }
    view: dict[str, object] = {"his": his, "role": role_pool, "league": league_pool}
    if top > 0 and league_pool is not None:
        leaders = []
        for j in range(min(top, len(league_sorted))):
            entry = dict(league_sorted[j]["entry"])
            entry["rank"] = ranks[j]
            entry["is_player"] = entry["id"] == player_id
            leaders.append(entry)
        view["leaders"] = leaders
    return view


def outcome_baselines(rows: Sequence[dict], group: str, player_id: int, *, minimum_peers: int = 8, top: int = 10) -> dict:
    """Qualified league and role baselines for every outcome kind, shot and lost views."""
    out: dict[str, dict] = {}
    for spec in KINDS:
        shot = _baseline_view(rows, spec, group, player_id, lost=False, minimum_peers=minimum_peers, top=top)
        lost = (
            _baseline_view(rows, spec, group, player_id, lost=True, minimum_peers=minimum_peers, top=top)
            if spec["counters"]["lost"] is not None else None
        )
        out[spec["key"]] = {
            "key": spec["key"], "label": spec["label"], "unit": spec["unit"], "estimate": spec["estimate"],
            "min_attempts": int(_METRICS_BY_KEY[spec["metric_key"]].min_den), "shot": shot, "lost": lost,
        }
    return out


def public_kinds() -> list[dict]:
    """The action kinds (not moves) with their counters as JSON-native lists, for the frontend."""
    out = []
    for spec in KINDS:
        if not spec["action"]:
            continue
        counters = spec["counters"]
        out.append({
            "key": spec["key"], "label": spec["label"], "unit": spec["unit"], "estimate": spec["estimate"],
            "min_attempts": int(_METRICS_BY_KEY[spec["metric_key"]].min_den),
            "counters": {
                "total": list(counters["total"]), "shot": list(counters["shot"]),
                "lost": None if counters["lost"] is None else list(counters["lost"]),
            },
        })
    return out


def build_match_outcomes(
    player_id: int, ls: LeagueSeason, pages: dict[int, MatchPage], *,
    event_of: Callable[[int], dict | None], event_games: Sequence[dict] = (),
) -> dict:
    """One row per appearance and event-only match, chronologically, with his event counters summed over the event rows."""
    rows: list[dict] = []
    for f, side, page, entry in his_matches(player_id, ls, pages):
        if entry is None:
            continue
        ev = event_of(f.id)
        gf, ga = (f.hg, f.ag) if side == "h" else (f.ag, f.hg)
        result = None if gf is None or ga is None else "w" if gf > ga else "l" if gf < ga else "d"
        counters = dict(ev["counters"]) if ev is not None else None
        rows.append({
            "i": 0, "season": ls.season, "match_id": f.id, "round": f.round, "date": f.date,
            "opp": f.away if side == "h" else f.home,
            "opp_short": f.away_short if side == "h" else f.home_short,
            "home": side == "h", "gf": gf, "ga": ga, "result": result, "minutes": entry.minutes,
            "event_minutes": counters.get("min", 0) if counters is not None else None,
            "page": page is not None, "events": ev is not None,
            "event_only": False,
            "counters": counters,
            "impact": dict(ev["impact"]) if ev is not None else None,
        })

    for game in event_games:
        counters = game.get("counters")
        impact = game.get("impact")
        rows.append({
            "i": 0, "season": ls.season, "match_id": game.get("match_id"), "round": game.get("round"),
            "date": game.get("date"), "opp": game.get("opp"), "opp_short": game.get("opp_short"),
            "home": game.get("home"), "gf": game.get("gf"), "ga": game.get("ga"),
            "result": game.get("result"), "minutes": game.get("minutes"),
            "event_minutes": counters.get("min", 0) if counters is not None else None,
            "page": bool(game.get("page", False)), "events": True,
            "event_only": True,
            "counters": dict(counters) if counters is not None else None,
            "impact": dict(impact) if impact is not None else None,
        })

    rows.sort(key=lambda r: (r["date"] or "", r["match_id"] or 0))
    for i, row in enumerate(rows):
        row["i"] = i

    totals: dict = defaultdict(int)
    for row in rows:
        if row["events"]:
            for key, value in (row["counters"] or {}).items():
                totals[key] += value
    return {"rows": rows, "totals": dict(totals)}
