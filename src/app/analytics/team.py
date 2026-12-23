"""A single team's season, unpacked: match log, form, splits, squad and schedule."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.data.models import LeagueSeason, Team, TeamMatch
from app.errors import NotFound
from app.stats import safe_div

from .table import (
    compute_table,
    rank_trajectories,
    rolling,
    select_matches,
    strengths,
    summarize,
    team_percentiles,
)

WINDOW = 5


def find_team(ls: LeagueSeason, name: str) -> Team:
    if name in ls.teams:
        return ls.teams[name]
    lowered = name.strip().lower()
    for team in ls.teams.values():
        if team.name.lower() == lowered or team.short.lower() == lowered:
            return team
    raise NotFound(f"'{name}' is not in the {ls.league} {ls.season} table.", hint="Check the spelling or pick another season.")


def _split(team: Team, matches: Sequence[TeamMatch]) -> dict:
    s = summarize(team, matches)
    return {k: s[k] for k in ("played", "xg_played", "pts", "pts_pg", "xpts_pg", "xg_pg", "xga_pg", "xgd_pg", "gf_pg", "ga_pg", "ppda", "w", "d", "l")}


def _match_row(m: TeamMatch, ls: LeagueSeason) -> dict:
    opponent = ls.teams.get(m.opponent or "")
    return {
        "n": m.matchweek,
        "date": m.date,
        "opponent": m.opponent,
        "opponent_short": opponent.short if opponent else (m.opponent or "")[:3].upper(),
        "venue": m.venue,
        "gf": m.gf, "ga": m.ga,
        "xg": round(m.xg, 2) if m.has_xg else None, "xga": round(m.xga, 2) if m.has_xg else None,
        "result": m.result,
        "pts": m.pts,
        "xpts": round(m.xpts, 2) if m.has_xg else None,
        "luck": round(m.pts - m.xpts, 2) if m.has_xg else None,
        "deep": int(m.deep) if m.has_xg else None,
        "ppda": round(m.ppda, 1) if m.has_xg and m.ppda else None,
        "match_id": m.match_id,
    }


def squad_rows(ls: LeagueSeason, team: Team) -> list[dict]:
    members = [p for p in ls.players if team.name in p.teams]
    team_xg = sum(m.xg for m in team.history if m.has_xg)
    team_npxg = sum(m.npxg for m in team.history if m.has_xg)
    team_xa = sum(p.xa for p in members)
    rows = []
    for p in sorted(members, key=lambda p: -p.minutes):
        # his xG numbers cover the matches Understat has; a man seen only in later ones has none (unknown, not zero)
        known = p.window is None or p.window["minutes"] > 0

        def num(v: float, digits: int = 2, known=known) -> float | None:
            return round(v, digits) if known else None

        rows.append(
            {
                "id": p.id, "name": p.name, "pos": p.position,
                "games": p.games, "minutes": p.minutes,
                "goals": p.goals, "xg": num(p.xg), "npxg": num(p.npxg),
                "assists": p.assists, "xa": num(p.xa), "shots": p.shots, "kp": p.key_passes,
                "xgchain": num(p.xgchain), "xgbuildup": num(p.xgbuildup),
                "share_npxg": num(safe_div(p.npxg, team_npxg), 3),
                "share_xa": num(safe_div(p.xa, team_xa), 3),
                "chain_share": num(safe_div(p.xgchain, team_xg), 3),
                "g_xg": num((p.goals if p.window is None else p.window["goals"]) - p.xg),
                "xg_goals": p.goals if p.window is None else p.window["goals"], "xg_shots": p.shots if p.window is None else p.window["shots"],
            }
        )
    return rows


def concentration(rows: Sequence[dict]) -> dict | None:
    """How dependent is the team on a few players for chances? None when nobody has xG."""
    rows = [r for r in rows if r["npxg"] is not None]
    if not rows:
        return None
    by_threat = sorted(rows, key=lambda r: -(r["npxg"] + r["xa"]))
    total = sum(r["npxg"] + r["xa"] for r in rows) or 1.0
    top1, top3 = by_threat[:1], by_threat[:3]
    return {
        "top_player": top1[0]["name"] if top1 else None,
        "top1_share": round(sum(r["npxg"] + r["xa"] for r in top1) / total, 3),
        "top3_share": round(sum(r["npxg"] + r["xa"] for r in top3) / total, 3),
        "top3": [r["name"] for r in top3],
    }


def era_splits(team: Team, eras: Sequence[dict], ls: LeagueSeason) -> list[dict]:
    out = []
    for era in eras:
        if era.get("team") != team.name:
            continue
        start, end = era["start"], era.get("end") or "9999-12-31"
        matches = select_matches(team, date_from=start, date_to=end)
        if not matches:
            continue
        split = _split(team, matches)
        out.append({"manager": era["manager"], "start": start, "end": era.get("end"), **split})
    return out


def team_profile(ls: LeagueSeason, name: str, *, eras: Sequence[dict] = ()) -> dict:
    team = find_team(ls, name)
    table = compute_table(ls)
    row = next(r for r in table if r["team"] == team.name)
    history = team.history

    matches = [_match_row(m, ls) for m in history]
    xg_roll = rolling([m.xg for m in history], WINDOW)
    xga_roll = rolling([m.xga for m in history], WINDOW)
    ppg_roll = rolling([m.pts for m in history], WINDOW)
    xpts_roll = rolling([m.xpts for m in history], WINDOW)

    cum_pts = cum_xpts = cum_g_xg = 0.0
    cumulative = []
    for m in history:
        cum_pts += m.pts
        cum_xpts += m.xpts if m.has_xg else 0.0
        cum_g_xg += m.gf - m.xg if m.has_xg else 0.0
        cumulative.append({"pts": cum_pts, "xpts": round(cum_xpts, 2) if m.has_xg else None, "g_xg": round(cum_g_xg, 2) if m.has_xg else None})

    trajectories = rank_trajectories(ls)
    strength = strengths(ls)
    rated = any(m.has_xg for t in ls.teams.values() for m in t.history)     # without any xG nobody can say who the stronger sides are
    ordered = sorted(strength.values())
    median = ordered[len(ordered) // 2] if ordered else 0.0
    vs_strong = [m for m in history if m.opponent and strength.get(m.opponent, 0) >= median] if rated else []
    vs_weak = [m for m in history if m.opponent and strength.get(m.opponent, 0) < median] if rated else []
    half = len(history) // 2

    remaining: list[dict[str, Any]] = []
    for f in ls.upcoming:
        if team.name not in (f.home, f.away):
            continue
        home = f.home == team.name
        opponent = f.away if home else f.home
        remaining.append(
            {
                "date": f.date, "dt": f.dt, "opponent": opponent,
                "opponent_short": (f.away_short if home else f.home_short),
                "venue": "h" if home else "a",
                "opp_strength": round(strength.get(opponent, 0.0), 3) if rated else None,
                "match_id": f.id,
            }
        )
    played_opps = [strength.get(m.opponent, 0.0) for m in history if m.opponent] if rated else []
    squad = squad_rows(ls, team)

    return {
        "team": {**row, "id": team.id},
        "percentiles": team_percentiles(table, team.name),
        "matches": matches,
        "rolling": {
            "window": WINDOW,
            "dates": [m.date for m in history],
            "xg": [None if v is None else round(v, 3) for v in xg_roll],
            "xga": [None if v is None else round(v, 3) for v in xga_roll],
            "ppg": [None if v is None else round(v, 3) for v in ppg_roll],
            "xppg": [None if v is None else round(v, 3) for v in xpts_roll],
        },
        "cumulative": cumulative,
        "rank_path": trajectories["rank"].get(team.name, []),
        "n_teams": len(ls.teams),
        "splits": {
            "home": _split(team, select_matches(team, venue="h")),
            "away": _split(team, select_matches(team, venue="a")),
            "first_half": _split(team, history[:half]) if half else None,
            "second_half": _split(team, history[half:]) if half else None,
            "last6": _split(team, history[-6:]) if history else None,
            "vs_stronger": _split(team, vs_strong) if vs_strong else None,
            "vs_weaker": _split(team, vs_weak) if vs_weak else None,
        },
        "schedule": {
            "played_avg_opp": round(sum(played_opps) / len(played_opps), 3) if played_opps else None,
            "remaining_avg_opp": round(sum(r["opp_strength"] for r in remaining) / len(remaining), 3) if remaining and rated else None,
            "remaining": len(remaining),
            "league_avg_opp": 0.0,
        },
        "upcoming": remaining[:8],
        "squad": squad,
        "concentration": concentration(squad) if squad else None,
        "eras": era_splits(team, eras, ls) if eras else [],
    }


def team_history(ls: LeagueSeason, name: str) -> dict:
    """One team's season as matchweek series, ready to lay beside other seasons of the same team.

    Everything is aligned by matchweek (the team's nth match). Cumulative series have one value
    per match played; the rolling series is ``None`` until a full window exists.
    """
    team = find_team(ls, name)
    traj = rank_trajectories(ls)
    row = next(r for r in compute_table(ls) if r["team"] == team.name)
    history = team.history

    xg_cum: list[float] = []
    xga_cum: list[float] = []
    xgd_cum: list[float] = []
    xg = xga = 0.0
    seen = [m for m in history if m.has_xg]
    for m in seen:
        xg += m.xg
        xga += m.xga
        xg_cum.append(round(xg, 3))
        xga_cum.append(round(xga, 3))
        xgd_cum.append(round(xg - xga, 3))
    xgd_roll = [None if v is None else round(v, 3) for v in rolling([m.xgd for m in seen], WINDOW)]

    n_teams = len(ls.teams)
    return {
        "team": team.name,
        "short": team.short,
        "played": len(history),
        "rounds_total": 2 * (n_teams - 1) if n_teams > 1 else 0,
        "n_teams": n_teams,
        "complete": bool(ls.fixtures) and not ls.upcoming,
        "final_rank": row["rank"],
        "final_rank_xpts": row["rank_xpts"],
        "pts": row["pts"],
        "xpts": row["xpts"],
        "gd": sum(m.gf - m.ga for m in history),
        "xgd": round(xg - xga, 2) if seen or not history else None,
        "xg_played": len(seen),
        "xpts_gap": row["xpts_gap"],
        "points": traj["points"].get(team.name, []),
        "xpts_cum": traj["xpts"].get(team.name, [])[: len(seen)] if len(seen) != len(history) else traj["xpts"].get(team.name, []),
        "rank": traj["rank"].get(team.name, []),
        "xg_cum": xg_cum,
        "xga_cum": xga_cum,
        "xgd_cum": xgd_cum,
        "xgd_roll": xgd_roll,
        "window": WINDOW,
    }
