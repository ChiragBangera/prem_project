"""Which league season a request means, and the loaded data for it."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

from app.analytics.table import league_context
from app.data.repository import Fetched, Meta
from app.errors import AppError, BadRequest, DataUnavailable
from app.leagues import DEFAULT_LEAGUE, FIRST_SEASON, LEAGUES, current_season, normalize_league, season_label
from app.workbench.part import Part

MIN_ROUNDS_FOR_DEFAULT = 3  # a season with fewer rounds than this is not yet worth defaulting to


class Seasons(Part):
    async def load(self, league: str, season: int) -> Fetched:
        """The season as Understat has it, with the kickoffs WhoScored lists for what is still to come. When Understat has nothing and cannot
        be asked, WhoScored's fixtures stand in for it (``meta.source`` says so)."""
        try:
            fetched = await self.repo.league(league, season)
        except AppError as exc:
            standin = await asyncio.to_thread(self.wb.fill.standin, league, season)
            if standin is None:
                # nothing of this season from either source: the browser offers to read this league from WhoScored
                exc.extra.update(no_season=True, league=league, league_name=LEAGUES[league].name if league in LEAGUES else league, season=season)
                raise
            listed = self.wb.events.match_list(league, season) or {}
            return Fetched(standin, Meta("whoscored", listed.get("at"), stale=False, error=exc.message, complete=all(r["done"] for r in listed.get("rows", [])) if listed else False))
        settled = await asyncio.to_thread(self.wb.fill.settle, fetched.data)
        return fetched if settled is fetched.data else Fetched(settled, fetched.meta)

    async def full(self, league: str, season: int) -> Fetched:
        """The season with every match either source has (see :meth:`app.workbench.fill.Fill.full`): what everything that adds matches up reads."""
        fetched = await self.load(league, season)
        whole = await asyncio.to_thread(self.wb.fill.full, fetched.data)
        return fetched if whole is fetched.data else Fetched(whole, fetched.meta)

    async def resolve(self, league: str, season: str | int | None) -> tuple[int, str | None]:
        """'auto' -> the newest season with enough matches played to be worth showing."""
        if season not in (None, "", "auto"):
            try:
                return int(season), None
            except ValueError as exc:
                raise BadRequest("Season must be a start year such as 2026, or 'auto'.") from exc
        current = current_season(self.today)
        try:
            fetched = await self.load(league, current)
            rounds = max((len(t.history) for t in fetched.data.teams.values()), default=0)
            if rounds < MIN_ROUNDS_FOR_DEFAULT:
                rounds = await asyncio.to_thread(self.wb.fill.rounds, fetched.data)
            if rounds >= MIN_ROUNDS_FOR_DEFAULT:
                return current, None
            note = f"{season_label(current)} has only {rounds} round(s) played, so showing {season_label(current - 1)}."
        except AppError:
            note = f"{season_label(current)} is not available yet, so showing {season_label(current - 1)}."
        if current - 1 < FIRST_SEASON:
            raise DataUnavailable("No season data is available.")
        return current - 1, note

    async def scope(self, league: str, season: str | int | None, *, full: bool = False) -> tuple[str, int, Fetched, dict]:
        """``(league code, season, its data, the scope block every page starts with)``. ``full`` asks for the season completed from WhoScored."""
        code = self.league_code(league)
        resolved, note = await self.resolve(code, season)
        fetched = await (self.full if full else self.load)(code, resolved)
        ctx = league_context(fetched.data)
        cfg = LEAGUES[code]
        scope = {
            "league": code, "league_name": cfg.name, "season": resolved, "label": season_label(resolved), "requested": season or "auto",
            "note": note, "as_of": ctx["as_of"], "rounds_played": ctx["rounds_played"], "rounds_total": ctx["rounds_total"],
            "complete": ctx["complete"], "coverage": fetched.data.coverage, "ucl_places": cfg.ucl_places, "relegation_places": cfg.relegation_places, "n_teams": ctx["teams"],
        }
        return code, resolved, fetched, scope

    @staticmethod
    def league_code(value: str | None) -> str:
        try:
            return normalize_league(value)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc

    async def targets(self, leagues: Sequence[str], seasons: Sequence[str | int]) -> tuple[list[tuple[str, int]], list[str]]:
        """The league seasons a multi-league request means, and a note for each one that had to be replaced or could not be loaded."""
        codes = [self.league_code(lg) for lg in leagues] or [DEFAULT_LEAGUE]
        targets: list[tuple[str, int]] = []
        notes: list[str] = []
        for code in codes:
            for s in seasons or ["auto"]:
                try:
                    resolved, note = await self.resolve(code, s)
                    targets.append((code, resolved))
                    if note:
                        notes.append(note)
                except AppError as exc:
                    notes.append(f"{code} {s}: {exc.message}")
        targets = list(dict.fromkeys(targets))
        if not targets:
            raise DataUnavailable("None of the requested league seasons could be loaded.", hint="Open the Data page to sync, or try another season.")
        return targets, notes

    def version(self, *pairs: tuple[str, int]) -> tuple:
        """A token that changes when any of these league seasons, or the enrichment of their players, does."""
        return tuple((self.repo.version("league", f"{lg}:{s}"), self.wb.events.version(lg, s)) for lg, s in pairs) + (self.wb.enricher.epoch,)
