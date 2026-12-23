"""League tables and league-wide context, computed from typed team histories.

No positional row indexes anywhere: every value is a named field, so a column
reorder upstream cannot silently corrupt an answer.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from app.data.models import Fixture, LeagueSeason, Team, TeamMatch
from app.stats import percentile_rank, safe_div

FORM_LENGTH = 5


def rolling(values: Sequence[float], window: int) -> list[float | None]:
    """Trailing mean; ``None`` until a full window is available, and wherever the window holds an unknown (NaN)."""
    out: list[float | None] = []
    running = 0.0
    unknown = 0
    for i, v in enumerate(values):
        unknown += v != v
        running += 0.0 if v != v else v
        if i >= window:
            old = values[i - window]
            unknown -= old != old
            running -= 0.0 if old != old else old
        out.append(running / window if i >= window - 1 and not unknown else None)
    return out


def select_matches(
    team: Team,
    *,
    venue: str = "all",
    last_n: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[TeamMatch]:
    matches: Iterable[TeamMatch] = team.history
    if venue in ("h", "a"):
        matches = (m for m in matches if m.venue == venue)
    if date_from:
        matches = (m for m in matches if m.date >= date_from)
    if date_to:
        matches = (m for m in matches if m.date <= date_to)
    chosen = list(matches)
    return chosen[-last_n:] if last_n else chosen


def _ppda(matches: Sequence[TeamMatch], own: bool) -> float | None:
    att = sum(m.ppda_att if own else m.oppda_att for m in matches)
    dfn = sum(m.ppda_def if own else m.oppda_def for m in matches)
    return att / dfn if dfn > 0 else None


def summarize(team: Team, matches: Sequence[TeamMatch]) -> dict:
    """What a set of a team's matches adds up to. The chance numbers are summed over the matches that have them (``xg_played``: a result taken
    from WhoScored has a score and nothing else), and every comparison with them uses those matches' own points and goals."""
    n = len(matches)
    w = sum(1 for m in matches if m.result == "w")
    d = sum(1 for m in matches if m.result == "d")
    gf, ga = sum(m.gf for m in matches), sum(m.ga for m in matches)
    pts = sum(m.pts for m in matches)
    seen = [m for m in matches if m.has_xg]
    nx = len(seen)
    xg, xga = sum(m.xg for m in seen), sum(m.xga for m in seen)
    xpts = sum(m.xpts for m in seen)
    npxg, npxga = sum(m.npxg for m in seen), sum(m.npxga for m in seen)
    deep, deep_a = sum(m.deep for m in seen), sum(m.deep_allowed for m in seen)
    if n and not nx:    # nothing with chance numbers: unknown, not zero
        xg = xga = xpts = npxg = npxga = deep = deep_a = math.nan
    x_pts, x_gf, x_ga = sum(m.pts for m in seen), sum(m.gf for m in seen), sum(m.ga for m in seen)

    def pg(x: float) -> float:
        return x / n if n else 0.0

    def pgx(x: float) -> float:
        return x / nx if nx else (math.nan if n else 0.0)

    return {
        "team": team.name,
        "short": team.short,
        "played": n,
        "w": w, "d": d, "l": n - w - d,
        "gf": gf, "ga": ga, "gd": gf - ga, "pts": pts,
        "xg": xg, "xga": xga, "xgd": xg - xga, "npxg": npxg, "npxga": npxga, "npxgd": npxg - npxga,
        "xpts": xpts, "xpts_gap": x_pts - xpts, "g_xg": x_gf - xg, "xga_ga": xga - x_ga,
        "xg_played": nx, "xg_pts": x_pts, "xg_gf": x_gf, "xg_ga": x_ga,
        "deep": deep, "deep_allowed": deep_a,
        "ppda": _ppda(seen, True), "oppda": _ppda(seen, False),
        "pts_pg": pg(pts), "xpts_pg": pgx(xpts), "gf_pg": pg(gf), "ga_pg": pg(ga),
        "xg_pg": pgx(xg), "xga_pg": pgx(xga), "xgd_pg": pgx(xg - xga), "npxg_pg": pgx(npxg), "npxga_pg": pgx(npxga),
        "deep_pg": pgx(deep), "deep_allowed_pg": pgx(deep_a),
        "form": [m.result for m in matches[-FORM_LENGTH:]],
    }


def _sort_key(row: dict):
    return (-row["pts"], -row["gd"], -row["gf"], row["team"])


def results_table(
    ls: LeagueSeason, matches: Sequence[Fixture], *, venue: str = "all", last_n: int | None = None,
    date_from: str | None = None, date_to: str | None = None,
) -> list[dict]:
    """Standings and form from confirmed scores, independent of chance metrics."""
    by_team: dict[str, list[tuple[Fixture, str, int, int]]] = {name: [] for name in ls.teams}
    short = {name: team.short for name, team in ls.teams.items()}
    for f in sorted(matches, key=lambda f: (f.dt, f.id)):
        if f.hg is None or f.ag is None:
            continue
        by_team.setdefault(f.home, []).append((f, "h", f.hg, f.ag))
        by_team.setdefault(f.away, []).append((f, "a", f.ag, f.hg))
        short.setdefault(f.home, f.home_short)
        short.setdefault(f.away, f.away_short)

    rows = []
    for name, games in by_team.items():
        chosen = [(gf, ga) for f, side, gf, ga in games if (venue == "all" or side == venue)
                  and (not date_from or f.date >= date_from) and (not date_to or f.date <= date_to)]
        if last_n:
            chosen = chosen[-last_n:]
        if not chosen and (venue != "all" or games):
            continue
        form = ["w" if gf > ga else "d" if gf == ga else "l" for gf, ga in chosen]
        w, d = form.count("w"), form.count("d")
        gf, ga = sum(g[0] for g in chosen), sum(g[1] for g in chosen)
        rows.append({
            "team": name, "short": short[name], "played": len(chosen), "w": w, "d": d, "l": form.count("l"),
            "gf": gf, "ga": ga, "gd": gf - ga, "pts": 3 * w + d, "form": form[-FORM_LENGTH:],
        })
    rows.sort(key=_sort_key)
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    return rows


def compute_table(
    ls: LeagueSeason,
    *,
    venue: str = "all",
    last_n: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict]:
    rows = []
    for team in ls.teams.values():
        matches = select_matches(team, venue=venue, last_n=last_n, date_from=date_from, date_to=date_to)
        if matches or (venue == "all" and not team.history):
            row = summarize(team, matches)
            row["trend_xgd"] = [round(v, 3) for v in rolling([m.xgd for m in team.history if m.has_xg], 5) if v is not None]
            rows.append(row)
    rows.sort(key=_sort_key)
    for i, row in enumerate(rows, start=1):
        row["rank"] = i
    known = [r for r in rows if not math.isnan(r["xpts"])]
    by_xpts = sorted(known, key=lambda r: (-r["xpts"], -r["xgd"], r["team"]))
    by_xgd = sorted(known, key=lambda r: (-r["xgd_pg"], r["team"]))
    for i, row in enumerate(by_xpts, start=1):
        row["rank_xpts"] = i
    for i, row in enumerate(by_xgd, start=1):
        row["rank_xgd"] = i
    if any(r["xg_played"] != r["played"] for r in rows):
        # the expected table covers fewer matches than the real one: a place in one is only comparable with a place in the other over the same matches
        same = sorted(known, key=lambda r: (-r["xg_pts"], -(r["xg_gf"] - r["xg_ga"]), -r["xg_gf"], r["team"]))
        for i, row in enumerate(same, start=1):
            row["rank_seen"] = i
    for row in rows:
        row.setdefault("rank_xpts", None)
        row.setdefault("rank_xgd", None)
        place = row.setdefault("rank_seen", row["rank"] if row["rank_xpts"] is not None else None)
        row["rank_gap"] = None if place is None or row["rank_xpts"] is None else place - row["rank_xpts"]  # >0: table flatters them less than xPTS would
    return rows


def league_context(ls: LeagueSeason, today: str | None = None) -> dict:
    played = ls.played
    n = len(played)
    rated = [f for f in played if f.hxg is not None]
    next_dates = sorted(f.dt for f in ls.upcoming)
    rounds = max((len(t.history) for t in ls.teams.values()), default=0)
    total_rounds = 2 * (len(ls.teams) - 1) if len(ls.teams) > 1 else 0
    return {
        "teams": len(ls.teams),
        "matches_played": n,
        "matches_total": len(ls.fixtures),
        "rounds_played": rounds,
        "rounds_total": total_rounds,
        "progress": round(safe_div(n, len(ls.fixtures)), 3),
        "as_of": max((f.date for f in played), default=None),
        "next_kickoff": next_dates[0] if next_dates else None,
        "goals_pg": safe_div(sum((f.hg or 0) + (f.ag or 0) for f in played), n),
        "xg_pg": safe_div(sum((f.hxg or 0) + (f.axg or 0) for f in played), len(rated)),
        "home_win": safe_div(sum(1 for f in played if (f.hg or 0) > (f.ag or 0)), n),
        "draw": safe_div(sum(1 for f in played if (f.hg or 0) == (f.ag or 0)), n),
        "away_win": safe_div(sum(1 for f in played if (f.hg or 0) < (f.ag or 0)), n),
        "home_xg_edge": safe_div(sum((f.hxg or 0) - (f.axg or 0) for f in played), len(rated)),
        "complete": bool(ls.fixtures) and not ls.upcoming,
    }


def rank_trajectories(ls: LeagueSeason) -> dict:
    """Table position and cumulative points after each of a team's matches.

    Aligned by *matchweek* (a team's nth match) so postponements do not tear the
    chart apart. The table after matchweek k holds every team: a team that has
    played fewer than k games stands on the tally it has, as it does in the real
    table. Each path has one value per match the team has played, and its last value
    is the team's place in the table now (for a team with a game in hand, the table
    has moved on since its last match).
    """
    teams = list(ls.teams.values())
    rounds = max((len(t.history) for t in teams), default=0)
    cumulative: dict[str, list[tuple[int, int, int, float]]] = {}
    for team in teams:
        pts = gf = ga = 0
        xpts = 0.0
        series = []
        for m in team.history:
            pts += m.pts
            gf += m.gf
            ga += m.ga
            xpts += m.xpts if m.has_xg else 0.0
            series.append((pts, gf - ga, gf, xpts))
        cumulative[team.name] = series

    ranks: dict[str, list[int]] = {t.name: [] for t in teams}
    for k in range(rounds):
        table = [(name, s[min(k, len(s) - 1)] if s else (0, 0, 0, 0.0)) for name, s in cumulative.items()]
        table.sort(key=lambda item: (-item[1][0], -item[1][1], -item[1][2], item[0]))   # as compute_table orders it
        position = {name: i for i, (name, _s) in enumerate(table, start=1)}
        for name, path in ranks.items():
            played = len(cumulative[name])
            if k < played - 1 or (k == rounds - 1 and played):   # a team's last match: placed in the table as it stands now
                path.append(position[name])
    return {
        "rounds": rounds,
        "rank": ranks,
        "points": {n: [s[0] for s in series] for n, series in cumulative.items()},
        "xpts": {n: [round(s[3], 3) for s in series] for n, series in cumulative.items()},
    }


def strengths(ls: LeagueSeason) -> dict[str, float]:
    """Season-to-date npxG difference per game for every team (a simple, robust strength)."""
    out = {}
    for team in ls.teams.values():
        seen = [m for m in team.history if m.has_xg]
        out[team.name] = sum(m.npxg - m.npxga for m in seen) / len(seen) if seen else 0.0
    return out


TEAM_PROFILE_METRICS = (
    # (key, label, lower_is_better)
    ("xg_pg", "Chance creation", False),
    ("npxg_pg", "Open-play threat", False),
    ("xga_pg", "Chance prevention", True),
    ("ppda", "Pressing intensity", True),
    ("deep_pg", "Territory (deep completions)", False),
    ("deep_allowed_pg", "Territory conceded", True),
    ("xgd_pg", "Overall quality (xGD)", False),
    ("pts_pg", "Results (points per game)", False),
)


def team_percentiles(rows: Sequence[dict], team: str) -> list[dict]:
    """Where a team ranks among the league on each style/quality dimension (100 = best)."""
    me = next((r for r in rows if r["team"] == team), None)
    if me is None:
        return []
    out = []
    for key, label, lower_is_better in TEAM_PROFILE_METRICS:
        values = [r[key] for r in rows if r.get(key) is not None and r[key] == r[key]]
        if me.get(key) is None or me[key] != me[key] or not values:
            continue
        pct = percentile_rank(me[key], values)
        out.append(
            {
                "key": key,
                "label": label,
                "value": me[key],
                "percentile": round(100 - pct if lower_is_better else pct, 1),
                "lower_is_better": lower_is_better,
                "league_average": sum(values) / len(values),
            }
        )
    return out
