"""The Briefing page: what is worth knowing about a league right now."""

from __future__ import annotations

import asyncio
from dataclasses import replace

from app.analytics.table import compute_table, league_context, results_table
from app.data import matchclock
from app.insights.briefing import compose_insights, movers, recent_matches
from app.insights.core import dicts, rank
from app.insights.league import league_insights
from app.insights.player import scouting_highlights
from app.leagues import LEAGUES
from app.workbench.part import Part


class BriefingPage(Part):
    async def page(self, league: str, season) -> dict:
        wb = self.wb
        code, s, fetched, scope = await wb.seasons.scope(league, season)
        ls = fetched.data
        cfg = LEAGUES[code]
        ctx = league_context(ls)
        table = compute_table(ls)
        league_side = [] if ls.standin else league_insights(table, ctx, relegation_places=cfg.relegation_places)   # they are about chances: without xG there are none
        ds, _ = await wb.datasets.players([(code, s)])
        front = compose_insights(league_side, scouting_highlights(ds.rows), limit=8)
        summaries = await wb.matches.summaries(code, s, ls)
        added = await asyncio.to_thread(wb.matches.event_results, ls)
        played = [*ls.played, *added]
        coverage = {"added_matches": len(added), "matches": len(played), "as_of": max(f.date for f in played)} if added else None
        if added:
            table = results_table(ls, played)
        n = len(table)
        gaps = {}
        if n >= 4 and not ctx["complete"]:
            pts = [r["pts"] for r in table]
            gaps = {"title": pts[0] - pts[1], "top": pts[cfg.ucl_places - 1] - pts[cfg.ucl_places] if cfg.ucl_places < n else None,
                    "safety": pts[n - cfg.relegation_places - 1] - pts[n - cfg.relegation_places] if cfg.relegation_places < n else None}
        latest = {m["id"]: m for m in recent_matches(ls, limit=10)}
        added_ids = {f.id for f in added}
        recent_cards = []
        for f in sorted(played, key=lambda f: (f.dt, f.id), reverse=True)[:10]:
            if f.id in added_ids:
                stored = summaries.get(f.id, {})
                result = {**stored.get("result", {}), "hg": f.hg, "ag": f.ag, "source": "whoscored"}
                summary = {**stored, "result": result}
                recent_cards.append(wb.matches.card(replace(f, played=False, hg=None, ag=None), {f.id: summary}, {}))
            else:
                recent_cards.append(wb.matches.card(f, summaries, latest))
        upcoming = []
        by_team = {r["team"]: r for r in table}
        now = wb.auto._clock()
        future = [f for f in ls.upcoming if f.id not in added_ids and
                  (f.date >= wb.today.isoformat() if self.settings.demo else (matchclock.kickoff(f) or 0) >= now)]
        future.sort(key=lambda f: (f.dt, f.id))
        ctx["next_kickoff"] = future[0].dt if future else None
        for f in future[:10]:
            h, a = by_team.get(f.home), by_team.get(f.away)
            upcoming.append({"id": f.id, "date": f.date, "dt": f.dt, "utc": f.dt[:10] + "T" + f.dt[11:19] + "Z" if len(f.dt) >= 19 else None, "round": f.round, "home": f.home, "away": f.away,
                             "home_short": f.home_short, "away_short": f.away_short,
                             "home_rank": h and h["rank"], "away_rank": a and a["rank"], "home_form": h and h["form"], "away_form": a and a["form"],
                             "home_xgd": round(h["xgd_pg"], 2) if h and not added else None, "away_xgd": round(a["xgd_pg"], 2) if a and not added else None})
        fields: tuple[str, ...] = ("rank", "team", "short", "played", "pts", "gd", "form")
        if not added:
            fields += ("xpts", "xpts_gap", "xgd_pg", "trend_xgd", "rank_xpts")
        return {
            "scope": scope, "meta": fetched.meta.to_dict(), "context": ctx, "insights": dicts(front), "gaps": gaps,
            "table": [{k: r[k] for k in fields} for r in table], "results_coverage": coverage,
            "recent": recent_cards, "movers": movers(ls), "upcoming": upcoming,
            "highlights": dicts(rank(scouting_highlights(ds.rows), limit=6, per_kind=2, diversify=True)),
        }
