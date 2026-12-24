"""What WhoScored knows that Understat has not published: the season kept going while Understat is behind, down, or was never read here.

Understat is where xG comes from and nothing replaces it. But results, fixtures, minutes, goals, assists, shots and cards are plain facts
WhoScored has too, usually within minutes of the final whistle. This part puts them where Understat has nothing yet, in three steps:

* :meth:`Fill.settle` moves a fixture to the kickoff WhoScored's match list gives it. Understat's schedule freezes when Understat does, and
  then still has the placeholder dates of matches since moved for television; the updater times its reads by these kickoffs.
* :meth:`Fill.standin` is the season when Understat has never been read on this computer: WhoScored's fixtures, nothing played "according to
  Understat". Every page then works as it does for a match Understat has not published.
* :meth:`Fill.full` completes a season for the pages that add matches up (Scout, Teams, a team, a player, comparisons): the results Understat
  lacks are added to every club's matches, and what each player did in them to his totals. With ``Settings.combine_sources`` off, only a
  stand-in season is completed: one Understat *has* and is only behind on stays Understat's own, and says where it stops.

Rules, so that nothing is made up:

* only matches Understat has *not* published are added, so nothing is counted twice, and the season is Understat's own again, by itself,
  as soon as Understat has the match;
* an added match has no xG, xPts, deep completions or PPDA: they are NaN (unknown), never zero, and every xG measure is worked out over the
  matches that have xG (``PlayerSeason.window``, ``TeamMatch.has_xg``) with those matches' own minutes and goals;
* a season in which Understat lacks nothing comes back as it is, the same object.

Ids: a fixture or player Understat has no id for gets WhoScored's plus :data:`OFFSET` (Understat's are far below it), so the two can never be
confused, and :meth:`Fill.current_id` finds the Understat id once there is one.
"""

from __future__ import annotations

import dataclasses
import math
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from app.analytics.live_page import live_match_page
from app.data.models import Fixture, LeagueSeason, MatchPage, PlayerSeason, Team, TeamMatch
from app.data.normalize import number_rounds
from app.data.people import plays_for
from app.data.repeats import counted_once
from app.events import matchlist as ML
from app.events import schema as ES
from app.workbench.part import Part

if TYPE_CHECKING:  # pragma: no cover
    from app.workbench.core import Workbench

OFFSET = 10_000_000
NAN = math.nan
WINDOW = ("games", "minutes", "goals", "npg", "assists", "shots", "key_passes", "yellow", "red")
FAMILY = {"GK": "GK", "DEF": "D", "MID": "M", "ATT": "F"}   # a role group -> the letter Understat lists positions with


class Fill(Part):
    def __init__(self, wb: Workbench) -> None:
        super().__init__(wb)
        self._twice: tuple[int, set[int]] | None = None
        self._once: dict[tuple[str, int], tuple[Any, LeagueSeason, LeagueSeason]] = {}
        self._base: dict[tuple[str, int], tuple[Any, LeagueSeason | None]] = {}
        self._full: dict[tuple[str, int], tuple[Any, LeagueSeason]] = {}
        self._rows: dict[tuple[str, int], tuple[Any, dict[int, dict]]] = {}
        self._live: dict[tuple[str, int], tuple[Any, dict[int, MatchPage]]] = {}

    # ------------------------------------------------------------------ the season as a starting point

    def cached(self, league: str, season: int) -> LeagueSeason | None:
        """The season from this computer, however old: Understat's with its kickoffs brought up to date, else WhoScored's stand-in. Never the
        network. Blocking."""
        found = self.repo.cached_league(league, season)
        return self.settle(found) if found is not None else self.standin(league, season)

    def _version(self, league: str, season: int) -> tuple:
        return (self.repo.version("league", f"{league}:{season}"), ML.stamp(self.store, league, season))

    def rows_by_fixture(self, ls: LeagueSeason) -> dict[int, dict]:
        """``fixture id -> its row in WhoScored's match list``. In a league season each club hosts each other club once, so the two clubs,
        home with home, are the match, whatever date either source has for it."""
        listed = self.events.match_list(ls.league, ls.season)
        if listed is None:
            return {}
        key, version = (ls.league, ls.season), (listed["at"], self.repo.version("league", f"{ls.league}:{ls.season}"), ls.standin)
        hit = self._rows.get(key)
        if hit is not None and hit[0] == version:
            return hit[1]
        clubs = sorted({name for f in ls.fixtures for name in (f.home, f.away)})
        names: dict[str, str | None] = {}

        def club(name: str) -> str | None:
            if name not in names:
                mine = ML.club(name)
                fits = [mine] if mine in clubs else [c for c in clubs if plays_for([mine], [c])]
                names[name] = fits[0] if len(fits) == 1 else None
            return names[name]

        pairs: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for r in listed["rows"]:
            home, away = club(r["home"]), club(r["away"])
            if home and away:
                pairs[(home, away)].append(r)
        out = {f.id: pairs[(f.home, f.away)][0] for f in ls.fixtures if len(pairs.get((f.home, f.away), ())) == 1}
        self._rows[key] = (version, out)
        return out

    def once(self, ls: LeagueSeason) -> LeagueSeason:
        """The season with a match Understat published twice counted once (see :mod:`app.data.repeats`). The same object when there is none."""
        epoch = self.repo.epochs.get("match", 0)
        if self._twice is None or self._twice[0] != epoch:
            self._twice = (epoch, self.matchbook.twice())
        mine = [f.id for f in ls.fixtures if f.played and f.id in self._twice[1]]
        if not mine:
            return ls
        key, version = (ls.league, ls.season), (self.repo.version("league", f"{ls.league}:{ls.season}"), epoch)
        hit = self._once.get(key)
        if hit is not None and hit[0] == version and hit[1] is ls:
            return hit[2]
        out = counted_once(ls, [p for p in map(self.repo.cached_match, mine) if p is not None])
        if out is not ls:
            self._once[key] = (version, ls, out)
        return out

    def settle(self, ls: LeagueSeason) -> LeagueSeason:
        """The season as every page starts from it: a match Understat published twice counted once, and every fixture it has not published at the
        kickoff WhoScored lists. The same object when there is nothing to put right."""
        if ls.standin or ls.base is not None or self.settings.demo:
            return ls
        ls = self.once(ls)
        if not ls.upcoming:
            return ls
        key, version = (ls.league, ls.season), (*self._version(ls.league, ls.season), id(ls))
        hit = self._base.get(key)
        if hit is not None and hit[0] == version and hit[1] is not None:
            return hit[1]
        rows = self.rows_by_fixture(ls)
        moved = {f.id: rows[f.id]["dt"] for f in ls.upcoming if f.id in rows and rows[f.id]["dt"] != f.dt}
        out = ls
        if moved:
            out = dataclasses.replace(ls, fixtures=number_rounds([dataclasses.replace(f, dt=moved.get(f.id, f.dt)) for f in ls.fixtures]))
        self._base[key] = (version, out)
        return out

    def standin(self, league: str, season: int) -> LeagueSeason | None:
        """A season Understat was never read for, from WhoScored's match list alone. None when there is no list either, or in the demo world."""
        if self.settings.demo:
            return None
        listed = self.events.match_list(league, season)
        if listed is None:
            return None
        key, version = (league, season), ("standin", listed["at"])
        hit = self._base.get(key)
        if hit is not None and hit[0] == version:
            return hit[1]
        fixtures: list[Fixture] = []
        teams: dict[str, Team] = {}
        for r in listed["rows"]:
            home, away = ML.club(r["home"]), ML.club(r["away"])
            for name, ws in ((home, r["home_id"]), (away, r["away_id"])):
                teams.setdefault(name, Team(id=OFFSET + int(ws or 0), name=name, short=ML.short(name)))
            fixtures.append(Fixture(id=OFFSET + r["game"], dt=r["dt"], home=home, away=away, home_short=ML.short(home), away_short=ML.short(away), played=False))
        out = LeagueSeason(league, season, dict(sorted(teams.items())), [], number_rounds(fixtures), standin=True)
        self._base[key] = (version, out)
        return out

    # ------------------------------------------------------------------ results Understat has not published

    def results(self, ls: LeagueSeason) -> dict[int, Fixture]:
        """``fixture id -> the fixture, played, with WhoScored's score`` for every finished match Understat has not published. The score comes
        from the stored match when there is one, else from the match list, so a result counts minutes after the whistle, before its page
        has been read."""
        ls = ls.base or ls
        if self.settings.demo:
            return {}
        out: dict[int, Fixture] = {}
        waiting = {f.id: f for f in ls.fixtures if not f.played}
        for fid, r in self.rows_by_fixture(ls).items():
            f = waiting.get(fid)
            if f is not None and r["done"]:
                out[fid] = dataclasses.replace(f, dt=r["dt"], played=True, hg=r["hg"], ag=r["ag"], hxg=None, axg=None)
        for fid, game in self.games(ls).items():
            f = waiting.get(fid)
            gold = self.events.gold(ls.league, ls.season, game) if f is not None else None
            goals = (gold or {}).get("score")
            if f is not None and isinstance(goals, (list, tuple)) and len(goals) == 2 and all(isinstance(n, int) and n >= 0 for n in goals):
                known = out.get(fid)
                out[fid] = dataclasses.replace(known or f, dt=known.dt if known else ((gold or {}).get("date") or f.date) + f.dt[10:],
                                               played=True, hg=goals[0], ag=goals[1], hxg=None, axg=None)
        return out

    def games(self, ls: LeagueSeason) -> dict[int, int]:
        """``fixture id -> stored WhoScored match`` for the finished matches Understat has not published."""
        info = self.wb.links.for_season(ls)
        return info["pending_fixtures"] if info else {}

    def rounds(self, ls: LeagueSeason) -> int:
        """How many matches the busiest club has played, by either source."""
        count: dict[str, int] = defaultdict(int)
        for f in (*ls.played, *self.results(ls).values()):
            count[f.home] += 1
            count[f.away] += 1
        return max(count.values(), default=0)

    # ------------------------------------------------------------------ the completed season

    def full(self, ls: LeagueSeason) -> LeagueSeason:
        """The season with every match either source has. The same object when Understat lacks nothing. Blocking."""
        if ls.base is not None or self.settings.demo:
            return ls
        key = (ls.league, ls.season)
        version = (*self._version(*key), self.events.version(*key), self.repo.epochs.get("match", 0), id(ls))
        hit = self._full.get(key)
        if hit is not None and hit[0] == version:
            return hit[1]
        results = self.results(ls)
        if ls.standin or (results and self.settings.combine_sources):
            out = self._complete(ls, results)
        else:
            out = dataclasses.replace(ls, coverage=self._behind(ls, results)) if results else ls
        self._full[key] = (version, out)
        return out

    @staticmethod
    def _behind(ls: LeagueSeason, results: dict[int, Fixture]) -> dict:
        """For a season that stays Understat's: how far it goes, and what WhoScored has beyond it."""
        published = [f.date for f in ls.played]
        return {"combined": False, "newer": len(results), "results": len(published), "with_xg": len(published), "added": 0, "added_stored": 0,
                "as_of": max(f.date for f in results.values()), "xg_as_of": max(published, default=None), "standin": False}

    def _complete(self, ls: LeagueSeason, results: dict[int, Fixture]) -> LeagueSeason:
        fixtures = number_rounds([dataclasses.replace(results.get(f.id, f)) for f in ls.fixtures])
        teams: dict[str, Team] = {}
        for name, t in ls.teams.items():
            history = [dataclasses.replace(m) for m in t.history] + [_result_row(f, name) for f in results.values() if name in (f.home, f.away)]
            history.sort(key=lambda m: (m.dt, m.venue))
            for n, m in enumerate(history, start=1):
                m.matchweek = n
            teams[name] = Team(id=t.id, name=t.name, short=t.short, history=history)
        players, counted = self._players(ls, results)
        dates = sorted(f.date for f in results.values())
        with_xg = [f for f in fixtures if f.played and f.hxg is not None]
        coverage = {
            "combined": True, "newer": 0, "results": sum(1 for f in fixtures if f.played), "with_xg": len(with_xg), "added": len(results), "added_stored": sum(1 for g in self.games(ls) if g in results),
            "as_of": max([*dates, *(f.date for f in with_xg)], default=None), "xg_as_of": max((f.date for f in with_xg), default=None), "standin": ls.standin,
        }
        return LeagueSeason(ls.league, ls.season, teams, players, fixtures, list(ls.warnings), standin=ls.standin, base=ls, coverage=coverage, counted=counted)

    def _players(self, ls: LeagueSeason, results: dict[int, Fixture]) -> tuple[list[PlayerSeason], dict[str, int]]:
        """Every player's totals with the added matches in them, and how many matches of each club they rest on."""
        counted = {name: len(t.history) for name, t in ls.teams.items()}
        info = self.wb.links.for_season(ls)
        if info is None:
            return ls.players, counted
        us_of = {w: u for u, w in info["players"].items()}
        alias = info["alias"]
        added: dict[int, dict] = {}
        for fid, game in info["pending_fixtures"].items():
            gold = self.events.gold(ls.league, ls.season, game)
            if gold is None or fid not in results:
                continue
            clubs = [alias.get(t["name"], ML.club(t["name"])) for t in gold["teams"]]
            for name in clubs:
                if name in counted:
                    counted[name] += 1
            for r in gold["players"]:
                c, pid = r["c"], us_of.get(r["id"])
                if pid is None or not (c.get("min", 0) > 0 or c.get("yellow") or c.get("red")):
                    continue
                a = added.setdefault(pid, {"name": r["name"], "n": defaultdict(float), "clubs": {}, "pos": defaultdict(float), "at": defaultdict(int), "sub": False})
                n = a["n"]
                for k, src in (("minutes", "min"), ("games", "apps"), ("goals", "goals"), ("assists", "assists"), ("shots", "shots"), ("key_passes", "key_passes"),
                               ("yellow", "yellow"), ("red", "red"), ("pens", "pen_goals")):
                    n[k] += c.get(src, 0)
                if c.get("min", 0) > 0:
                    a["clubs"][clubs[r["tm"]]] = None
                    if r["start"]:
                        a["pos"][r["pos"]] += c.get("min", 0)
                        a["at"][r["pos"]] += 1
                    else:
                        a["sub"] = True
        have = {p.id for p in ls.players}
        players = [_with(p, added[p.id]) if p.id in added else p for p in ls.players]
        players += [_new(pid, a, ls) for pid, a in added.items() if pid not in have and a["n"]["minutes"] > 0]
        return players, counted

    # ------------------------------------------------------------------ match pages

    def pages(self, ls: LeagueSeason) -> dict[int, MatchPage]:
        """Every played match's page: Understat's, and for the added matches one rebuilt from WhoScored's (real shots and line-ups, xG unknown).
        Blocking: the first call for a season reads each added match."""
        base = ls.base or ls
        pages = self.matchbook.pages(base)
        if ls.base is None:
            return pages
        key, stamp = (base.league, base.season), self.events.version(base.league, base.season)
        held = self._live.get(key)
        if held is None or held[0] != stamp:
            held = self._live[key] = (stamp, {})
        to_us = {w: u for u, w in (self.wb.links.for_season(base) or {"players": {}})["players"].items()}
        by_id = {f.id: f for f in ls.fixtures}
        for fid, game in self.games(base).items():
            f = by_id.get(fid)
            if fid in held[1] or f is None or not f.played:
                continue
            doc = self.events.raw.get(base.league, base.season, game)
            if doc is not None:
                held[1][fid] = live_match_page(doc, match_id=fid, season=base.season, home=f.home, away=f.away, date=f.date, understat_id=to_us.get)
        return {**held[1], **pages}

    # ------------------------------------------------------------------ ids

    def current_id(self, league: str, season: int, player_id: int) -> int:
        """The id a player goes by now: someone starred while Understat was down has WhoScored's, and Understat's once it is back."""
        if player_id < OFFSET:
            return player_id
        ls = self.cached(league, season)
        info = self.wb.links.for_season(ls) if ls is not None else None
        ws = player_id - OFFSET
        return next((us for us, w in (info or {"players": {}})["players"].items() if w == ws), player_id)


def _result_row(f: Fixture, team: str) -> TeamMatch:
    """A result as a row of a club's season: the score and nothing about chances."""
    home = f.home == team
    gf, ga = (f.hg or 0, f.ag or 0) if home else (f.ag or 0, f.hg or 0)
    return TeamMatch(
        dt=f.dt, venue="h" if home else "a", xg=NAN, xga=NAN, npxg=NAN, npxga=NAN, deep=NAN, deep_allowed=NAN, gf=gf, ga=ga, xpts=NAN,
        pts=3 if gf > ga else 1 if gf == ga else 0, result="w" if gf > ga else "d" if gf == ga else "l", ppda_att=NAN, ppda_def=NAN, oppda_att=NAN, oppda_def=NAN,
        opponent=f.away if home else f.home, match_id=f.id,
    )


def _with(p: PlayerSeason, a: dict) -> PlayerSeason:
    n = a["n"]
    return dataclasses.replace(
        p, teams=[*p.teams, *(c for c in a["clubs"] if c not in p.teams)], games=p.games + int(n["games"]), minutes=p.minutes + round(n["minutes"]),
        goals=p.goals + int(n["goals"]), npg=p.npg + int(n["goals"] - n["pens"]), assists=p.assists + int(n["assists"]), shots=p.shots + int(n["shots"]),
        key_passes=p.key_passes + int(n["key_passes"]), yellow=p.yellow + int(n["yellow"]), red=p.red + int(n["red"]), window={k: getattr(p, k) for k in WINDOW},
    )


def _new(pid: int, a: dict, ls: LeagueSeason) -> PlayerSeason:
    """Someone Understat has no row for: his WhoScored numbers, no xG, and the position he started at most."""
    n = a["n"]
    main = max(a["at"], key=lambda k: (a["at"][k], a["pos"][k], k)) if a["at"] else None
    letters = [FAMILY[ES.POSITION_GROUP[ES.POSITION_CODE[main]]]] if main in ES.POSITION_CODE else []
    return PlayerSeason(
        id=pid, name=a["name"], teams=list(a["clubs"]) or ["Unknown"], position=" ".join([*letters, *(["S"] if a["sub"] else [])]), games=int(n["games"]),
        minutes=round(n["minutes"]), goals=int(n["goals"]), npg=int(n["goals"] - n["pens"]), assists=int(n["assists"]), shots=int(n["shots"]),
        key_passes=int(n["key_passes"]), yellow=int(n["yellow"]), red=int(n["red"]), xg=0.0, npxg=0.0, xa=0.0, xgchain=0.0, xgbuildup=0.0,
        league=ls.league, season=ls.season, window=dict.fromkeys(WINDOW, 0),
    )
