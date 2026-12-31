"""What a player's actions led to: shared outcome definitions and breakdown math."""

from __future__ import annotations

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
