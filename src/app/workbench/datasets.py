"""The scouting datasets: every player and every team of some league seasons, with every metric computed and ranked."""

from __future__ import annotations

from datetime import date

from app.analytics import matchsum
from app.analytics.players import SeasonInput, build_dataset
from app.analytics.teams import TeamInput, build_team_dataset, squad_ages
from app.workbench.part import Part


class VersionChanged(Exception):
    """What a cached build reads changed while it was being built, so it must not be stored under the older version."""


class Datasets(Part):
    def players_version(self, code_seasons: list[tuple[str, int]]) -> tuple:
        """The exact version token of the scouting dataset for these league seasons: everything the build reads."""
        wb = self.wb
        return (*wb.seasons.version(*code_seasons), *(self.events.version(code, s) for code, s in code_seasons),
                *(wb.running.version(code, s) for code, s in code_seasons), self.repo.epochs.get("match", 0), wb.ages.roster_version())

    async def players(self, code_seasons: list[tuple[str, int]]):
        """The scouting dataset for these league seasons, with every metric computed and ranked, and the league seasons it was built from.

        Rebuilt only when something it is made from changes.
        """
        ds, fetched, _version = await self.players_with_version(code_seasons)
        return ds, fetched

    async def players_with_version(self, code_seasons: list[tuple[str, int]]):
        """The dataset, its fetched seasons and the exact version it was built for, retrying until both agree.

        Fetching the seasons and building the dataset both take time; if a source changes meanwhile the version moves. A build is
        only published when the version before and after it is the same, so an older dataset can never be cached as a newer version.
        """
        wb = self.wb
        pairs = list(code_seasons)
        key = ("dataset", tuple(pairs))
        while True:
            version = self.players_version(pairs)
            fetched = [await wb.seasons.full(code, s) for code, s in pairs]
            if self.players_version(pairs) != version:
                continue

            def compute(version=version, fetched=fetched):
                roster = wb.ages.roster_dobs()
                inputs = [self.season_input(f.data) for f in fetched]
                ds = build_dataset(inputs, favorite_of=wb.favorites.get, today=self.today,
                                   dob_info=lambda name, teams, reference, pid: wb.ages.dob_info(name, teams, reference, pid, roster))
                ds.coverage = {
                    "shots": {f"{i.ls.league}:{i.ls.season}": list(self.matchbook.coverage(i.ls)) for i in inputs},
                    "events": {f"{i.ls.league}:{i.ls.season}": len(self.events.match_ids(i.ls.league, i.ls.season)) for i in inputs},
                    "running": {f"{i.ls.league}:{i.ls.season}": (wb.running.for_season(i.ls) or {}).get("tracked", 0) for i in inputs},
                }
                if self.players_version(pairs) != version:
                    raise VersionChanged
                return ds

            try:
                ds = await wb.memo(key, version, compute)
            except VersionChanged:
                continue
            if self.players_version(pairs) != version:
                continue
            return ds, fetched, version

    async def teams(self, targets: list[tuple[str, int]]):
        """The team dataset for these league seasons (every team metric, ranked within its own league and season), and the seasons it was built from."""
        wb = self.wb
        fetched = [await wb.seasons.full(code, s) for code, s in targets]
        version = (*wb.seasons.version(*targets), *(self.events.version(code, s) for code, s in targets), *(wb.running.version(code, s) for code, s in targets),
                   self.repo.epochs.get("match", 0), wb.ages.roster_version())

        def compute():
            inputs = []
            roster = wb.ages.roster_dobs()
            for f in fetched:
                ls = f.data
                reference = min(self.today, date(ls.season + 1, 6, 30))

                def age_of(p, ls=ls, reference=reference):
                    dob, basis = wb.ages.dob_info(p.name, p.teams, reference, p.id, roster)
                    if not dob or basis == "name":
                        return None
                    born = date.fromisoformat(dob[:10])
                    return reference.year - born.year - ((reference.month, reference.day) < (born.month, born.day))

                shots, shots_xg = self.team_shots(ls)
                inputs.append(TeamInput(ls, shots=shots, shots_xg=shots_xg, events=wb.links.team_events(ls), running=wb.running.team_running(ls), ages=squad_ages(ls, age_of)))
            return build_team_dataset(inputs)

        return await wb.memo(("teams", tuple(targets)), version, compute), fetched

    # ------------------------------------------------------------------ what is known about a season, gathered for the analytics

    def season_input(self, ls) -> SeasonInput:
        """Understat's season plus what the stored match pages, the event data and the running data add to it. Blocking: call from a worker thread."""
        pages, published, complete = self._pages(ls)
        return SeasonInput(
            ls, shots=matchsum.player_shots(pages.values()) if complete else None, shots_xg=matchsum.player_shots(published.values()) if complete and ls.base else None,
            positions=matchsum.position_minutes(pages.values()) if complete else None, events=self.wb.links.player_events(ls, published),
            running=self.wb.running.player_running(ls),
        )

    def _pages(self, ls) -> tuple[dict, dict, bool]:
        """``(every match page of the season, Understat's of them, whether sums over them can be trusted)``. On a season completed from WhoScored the
        first also has the pages rebuilt from it, for exactly the matches its players' totals include."""
        published = self.matchbook.pages(ls)
        complete = self.matchbook.complete(ls, published) or ls.standin
        return (self.wb.fill.pages(ls) if complete and ls.base is not None else published), published, complete

    def team_shots(self, ls) -> tuple[dict[str, dict] | None, dict[str, dict] | None]:
        """Each side's shots for and against: over every stored match, and, when some have no xG, over the ones that do."""
        pages, published, complete = self._pages(ls)
        if not complete:
            return None, None

        def total(book):
            return matchsum.team_shots([(f, book[f.id]) for f in ls.fixtures if f.id in book])

        return total(pages), total(published) if ls.base is not None else None
