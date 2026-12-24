"""Everything about one player: profile blocks, shot-level finishing, career, context."""

from __future__ import annotations

import math
from datetime import date
from collections.abc import Sequence

from app.data.models import CareerSeason, PlayerPage, PlayerSeason, Shot
from app.stats import per90, safe_div, shot_luck

from app.metrics.player import GROUPS, PLAYER_METRICS, PROFILE, PROFILE_FULL

from .metrics import GROUP_LABELS

PITCH_L, PITCH_W = 105.0, 68.0
_BY_KEY = {m.key: m for m in PLAYER_METRICS}


def metric_blocks(row: dict, pools: dict | None = None) -> list[dict]:
    """Every metric he has a value for, grouped as in the registry, each with its percentile among role peers and how many peers that is."""
    pools = pools or {}
    pct, rank = row.get("full_pct", {}), row.get("full_rank", {})
    blocks = []
    for group in GROUPS:
        items = []
        for metric in PLAYER_METRICS:
            if metric.group != group.key:
                continue
            value = row.get(metric.key)
            if value is None:
                continue
            items.append({
                "key": metric.key, "label": metric.label, "short": metric.short, "unit": metric.unit, "decimals": metric.decimals, "value": value,
                "pct": pct.get(metric.key), "rank": rank.get(metric.key), "pool_n": pools.get(row["group"], {}).get(metric.key),
                "higher_is_better": metric.hib is not False, "hib": metric.hib, "what": metric.what, "read": metric.read, "needs": metric.needs, "source": metric.source,
                "formula": metric.formula,
            })
        if items:
            blocks.append({"group": group.key, "category": group.label, "blurb": group.blurb, "items": items})
    return blocks


def event_summary(row: dict, pools: dict | None = None) -> dict:
    """How much event data stands behind his event metrics, so the page can say so."""
    if not row.get("ev_minutes"):
        return {"available": False}
    return {"available": True, "minutes": row["ev_minutes"], "matches": row["ev_matches"], "in_pool": row["ev_in_pool"],
            "pool_n": (pools or {}).get(row["group"], {}).get("tackles90", row.get("ev_pool_n", 0)), "pool_minutes": row["ev_pool_minutes"]}


#: (label, counter, the counter of those that came to a shot, the metric whose percentile says how that share compares, an estimate?,
#:  the counter of those after which the ball was lost within three actions, where that is counted)
OUTCOMES = (
    ("Progressive passes", "prog", "prog_shot", "progpass_shot_pct", False, "prog_lost"),
    ("Progressive carries", "carry_prog", "carry_prog_shot", "carryprog_shot_pct", True, "carry_prog_lost"),
    ("Take-ons won", "takeons_won", "takeons_won_shot", "takeon_shot_pct", False, "takeons_won_lost"),
    ("Crosses", "crosses", "crosses_shot", "cross_shot_pct", False, None),
    ("Final-third entries", "f3_entry", "f3_entry_shot", "f3entry_shot_pct", True, None),
    ("Moves he was part of", "mv_in", "mv_shot_in", "move_shot_pct", False, None),
)


def outcomes(row: dict) -> dict | None:
    """What his actions led to: for each kind, how many, how many were in a move that came to a shot, and (for the three kinds it is
    counted for) after how many the side lost the ball within three actions. None without event data."""
    counts = row.get("ev_c")
    if not counts:
        return None
    pct = row.get("full_pct", {})
    items = [{"label": label, "n": int(counts.get(total, 0)), "shot": int(counts.get(shot, 0)), "key": key, "pct": pct.get(key), "estimate": estimate,
              "lost": int(counts.get(lost, 0)) if lost else None}
             for label, total, shot, key, estimate, lost in OUTCOMES]
    return {"items": [x for x in items if x["n"] > 0], "lost": int(counts.get("mv_lost", 0)), "broken": int(counts.get("mv_broken", 0)), "moves": int(counts.get("mv_in", 0))}


def profile(row: dict) -> list[dict]:
    """The role's key metrics in display order, each with its percentile (the wider all-data set when event data exists)."""
    out = []
    pct, rank = row.get("full_pct", {}), row.get("full_rank", {})
    use_full = row.get("score_full") is not None
    keys = (PROFILE_FULL if use_full else PROFILE).get(row["group"], ())
    for key in keys:
        if key not in pct:
            continue
        metric = _BY_KEY[key]
        out.append({
            "key": key, "label": metric.label, "short": metric.short, "category": metric.group, "value": row.get(key), "pct": pct[key], "rank": rank.get(key),
            "decimals": metric.decimals, "unit": metric.unit, "higher_is_better": metric.hib is not False,
        })
    return out


# ---------------------------------------------------------------------- shots


def _geometry(s: Shot) -> tuple[float, float]:
    dx = (1.0 - s.x) * PITCH_L
    dy = (s.y - 0.5) * PITCH_W
    return dx, dy


def zone_of(s: Shot) -> str:
    dx, dy = _geometry(s)
    dy = abs(dy)
    if dx <= 5.5 and dy <= 9.16:
        return "Six-yard box"
    if dx <= 16.5 and dy <= 20.16:
        return "Penalty area"
    return "Outside the box"


def _group(shots: Sequence[Shot], key) -> list[dict]:
    rows: dict[str, dict] = {}
    for s in shots:
        name = key(s)
        r = rows.setdefault(name, {"name": name, "shots": 0, "goals": 0, "xg": 0.0})
        r["shots"] += 1
        r["goals"] += int(s.is_goal)
        r["xg"] += s.xg
    return sorted(({**r, "xg": round(r["xg"], 2)} for r in rows.values()), key=lambda r: -r["xg"])


FOOT = {"RightFoot": "Right foot", "LeftFoot": "Left foot", "Head": "Header", "OtherBodyPart": "Other"}


def finishing(shots: Sequence[Shot]) -> dict:
    """Shot-level finishing with exact significance (Poisson-binomial over each shot's xG)."""
    open_shots = [s for s in shots if s.situation != "Penalty"]
    pens = [s for s in shots if s.situation == "Penalty"]
    goals = sum(s.is_goal for s in shots)
    np_goals = sum(s.is_goal for s in open_shots)
    distances = [math.hypot(*_geometry(s)) for s in open_shots]
    luck_all = shot_luck(goals, [s.xg for s in shots])
    luck_np = shot_luck(np_goals, [s.xg for s in open_shots])
    return {
        "shots": len(shots),
        "goals": goals,
        "xg": round(sum(s.xg for s in shots), 2),
        "np_shots": len(open_shots),
        "np_goals": np_goals,
        "np_xg": round(sum(s.xg for s in open_shots), 2),
        "penalties": {"taken": len(pens), "scored": sum(s.is_goal for s in pens)},
        "on_target": sum(1 for s in shots if s.result in ("Goal", "SavedShot")),
        "xg_per_shot": round(safe_div(sum(s.xg for s in shots), len(shots)), 3),
        "np_xg_per_shot": round(safe_div(sum(s.xg for s in open_shots), len(open_shots)), 3),
        "avg_distance_m": round(sum(distances) / len(distances), 1) if distances else None,
        "big_chances": sum(1 for s in shots if s.xg >= 0.30),
        "luck_all": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in luck_all.items()},
        "luck_np": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in luck_np.items()},
        "by_situation": _group(shots, lambda s: s.situation or "Other"),
        "by_foot": _group(shots, lambda s: FOOT.get(s.shot_type, s.shot_type or "Other")),
        "by_zone": _group(shots, zone_of),
    }


def shot_rows(shots: Sequence[Shot]) -> list[dict]:
    return [
        {
            "id": s.id, "minute": s.minute, "x": round(s.x, 4), "y": round(s.y, 4), "xg": round(s.xg, 3) if s.xg == s.xg else None,
            "result": s.result, "situation": s.situation, "type": s.shot_type, "last_action": s.last_action,
            "date": s.date, "season": s.season, "match_id": s.match_id,
            "opponent": s.away if s.venue == "h" else s.home, "venue": s.venue, "assisted_by": s.assisted_by,
        }
        for s in shots
    ]


# ---------------------------------------------------------------------- career


def _age_on(dob: str | None, day: date) -> int | None:
    if not dob:
        return None
    try:
        born = date.fromisoformat(dob[:10])
    except ValueError:
        return None
    return day.year - born.year - ((day.month, day.day) < (born.month, born.day))


def career_seasons(own: Sequence[CareerSeason], tables: Sequence[PlayerSeason]) -> list[CareerSeason]:
    """His seasons, oldest first: those of his own Understat page, and his line in the league tables wherever a table has more of his games
    (his page was read earlier in the season, or was never read at all). A table's line stands for all his clubs in that league."""
    kept, added = list(own), []
    for p in tables:
        his = [c for c in kept if c.season == p.season and c.team in p.teams]
        # a match Understat lists twice may have been taken off one of the two and not off the other: they are compared as they were published
        if sum(c.games + c.repeated for c in his) >= p.games + p.repeated:
            continue
        kept = [c for c in kept if not any(c is h for h in his)]
        added.append(CareerSeason(
            season=p.season, team=p.team, position=p.position, games=p.games, minutes=p.minutes, goals=p.goals, npg=p.npg, assists=p.assists, shots=p.shots,
            key_passes=p.key_passes, yellow=p.yellow, red=p.red, xg=p.xg, npxg=p.npxg, xa=p.xa, xgchain=p.xgchain, xgbuildup=p.xgbuildup, window=p.window,
        ))
    return sorted([*kept, *added], key=lambda c: c.season)


def career_rows(career: Sequence[CareerSeason], dob: str | None = None) -> list[dict]:
    """The Seasons table. Counts and their rates cover every game; the xG numbers are set against the games that have xG, and are blank without any."""
    rows = []
    for c in career:
        seen = c.window or {"games": c.games, "minutes": c.minutes, "goals": c.goals}
        known = c.window is None or c.window["minutes"] > 0

        def num(value: float, digits: int, known=known) -> float | None:
            return round(value, digits) if known else None

        rows.append(
            {
                "season": c.season, "team": c.team, "position": c.position, "age": _age_on(dob, date(c.season + 1, 1, 1)),
                "games": c.games, "minutes": c.minutes, "goals": c.goals, "npg": c.npg, "assists": c.assists,
                "xg": num(c.xg, 2), "npxg": num(c.npxg, 2), "xa": num(c.xa, 2), "shots": c.shots, "xg_games": seen["games"], "xg_minutes": seen["minutes"],
                "npxg90": num(per90(c.npxg, seen["minutes"]), 3), "xa90": num(per90(c.xa, seen["minutes"]), 3),
                "kp90": round(per90(c.key_passes, c.minutes), 3), "shots90": round(per90(c.shots, c.minutes), 3),
                "xgchain90": num(per90(c.xgchain, seen["minutes"]), 3), "xgbuildup90": num(per90(c.xgbuildup, seen["minutes"]), 3),
                "goals90": round(per90(c.goals, c.minutes), 3), "g_xg": num(seen["goals"] - c.xg, 2),
                "contrib90": num(per90(c.npxg + c.xa, seen["minutes"]), 3),
            }
        )
    return rows


def player_detail(row: dict, page: PlayerPage | None, seasons: Sequence[int], team_context: dict | None = None, pools: dict | None = None,
                  stored: Sequence[Shot] = (), tables: Sequence[PlayerSeason] = ()) -> dict:
    """``stored`` are his shots from the season's stored match pages: they fill in for the matches his own Understat page does not have (all of them
    when that page could not be read). The finishing numbers rest on the shots that have xG. ``tables`` are his lines in the league tables, which
    do the same for his seasons."""
    shots = [s for s in (page.shots if page else []) if not seasons or s.season in seasons]
    have = {s.match_id for s in shots}
    shots = shots + sorted((s for s in stored if s.match_id not in have), key=lambda s: (s.date, s.match_id, s.minute))
    rated = [s for s in shots if s.xg == s.xg]
    return {
        "player": {k: row[k] for k in (
            "id", "name", "team", "teams", "league", "seasons", "pos", "group", "group_source", "group_conf",
            "favorite", "dob", "dob_basis", "age", "minutes", "games", "sample", "in_pool", "tags", "output", "score_full", "pool_n", "pos2", "pos_min", "xg_minutes",
        )},
        "group_label": GROUP_LABELS.get(row["group"], row["group"]),
        "profile": profile(row),
        "blocks": metric_blocks(row, pools),
        "events": event_summary(row, pools),
        "outcomes": outcomes(row),
        "totals": {k: row[k] for k in ("goals", "npg", "assists", "shots", "kp", "yellow", "red", "xg", "npxg", "xa", "xgchain", "xgbuildup", "g_xg", "a_xa", "g_xg_z")},
        "finishing": finishing(rated) if rated else None,
        "shots": shot_rows(shots),
        "career": career_rows(career_seasons(page.career if page else [], tables), row.get("dob")),
        "career_own": page is not None,      # False: his seasons are only the ones whose league table is stored
        "team_context": team_context,
        "positions_minutes": page.positions_minutes if page else {},
    }
