"""A match Understat published twice, counted once.

Now and then Understat has one match in its database two times (Villarreal v Deportivo of 5 September 2026 is one): the match page lists every
player and every shot again under a new id, and everything Understat adds up from them, the match's xG, the clubs' chances and the players'
season totals, holds the match twice. The stored responses are never edited. The repeat is left out where they are read:

* on the match page and on a player's own page, when they are parsed (:mod:`app.data.normalize`);
* in the season's totals here, with the match page to say what was in them too often.

Nothing is guessed: a match without a repeated player on its page is never touched, and a total Understat has put right itself is left alone.
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable
from typing import Any, TypeVar

from app.stats import outcome_probs, poisson_binomial

from .models import CareerSeason, LeagueSeason, MatchPage, PlayerSeason, RosterEntry, Shot, Team, TeamMatch

T = TypeVar("T")

COUNTS = ("minutes", "goals", "assists", "shots", "key_passes", "yellow", "red")
AMOUNTS = ("xg", "xa", "xgchain", "xgbuildup")


def first_of_each(items: Iterable[T], same: Callable[[T], Hashable], best: Callable[[T], tuple]) -> tuple[list[T], list[T]]:
    """``(one of each, the others)``, in the order they came: of several that are ``same``, the one with the highest ``best``, the first when level."""
    groups: dict[Hashable, list[T]] = defaultdict(list)
    for item in items:
        groups[same(item)].append(item)
    kept, extra = [], []
    for group in groups.values():
        keep = max(group, key=best)
        kept.append(keep)
        extra += [g for g in group if g is not keep]
    return kept, extra


def same_shot(s: Shot) -> tuple:
    """What two copies of one shot have in common. Not the id, and not the xG or the assist, which one of the copies can lack."""
    return (s.match_id, s.venue, s.player_id or s.player, s.minute, s.result, s.x, s.y, s.situation, s.shot_type, s.last_action)


def one_of_each_shot(shots: Iterable[Shot]) -> tuple[list[Shot], list[Shot]]:
    return first_of_each(shots, same_shot, lambda s: (s.xg, s.assisted_by is not None))


def one_of_each_player(entries: Iterable[RosterEntry]) -> tuple[list[RosterEntry], list[RosterEntry]]:
    """One line for every player of a side. Where the copies differ, one of them lacks the chances of men it does not list: the fuller one stays."""
    return first_of_each(entries, lambda r: r.player_id or r.player, lambda r: (r.minutes, r.xgchain, r.xa, r.xg))


# ------------------------------------------------------------------ a season's totals


def counted_once(ls: LeagueSeason, pages: Iterable[MatchPage]) -> LeagueSeason:
    """The season with each of these matches in its totals once. The same object when none of them is in there twice."""
    by_id = {f.id: f for f in ls.fixtures if f.played and f.hxg is not None and f.axg is not None}
    doubled = [p for p in pages if p.repeated and p.id in by_id and _in_there_twice(by_id[p.id], p)]
    if not doubled:
        return ls
    fixtures, teams, surplus = list(ls.fixtures), dict(ls.teams), defaultdict(list)
    for page in doubled:
        f = by_id[page.id]
        shots = {side: [s for s in page.shots[side] if s.result != "OwnGoal"] for side in ("h", "a")}
        xg = {side: sum(s.xg for s in shots[side]) for side in shots}
        npxg = {side: sum(s.xg for s in shots[side] if s.situation != "Penalty") for side in shots}
        win, draw, loss = outcome_probs(poisson_binomial(s.xg for s in shots["h"]), poisson_binomial(s.xg for s in shots["a"]))
        points = {"h": 3 * win + draw, "a": 3 * loss + draw}
        fixtures = [dataclasses.replace(x, hxg=xg["h"], axg=xg["a"]) if x.id == page.id else x for x in fixtures]
        for name, side, other in ((f.home, "h", "a"), (f.away, "a", "h")):
            if name in teams:
                teams[name] = _club_once(teams[name], page.id, xg[side], xg[other], npxg[side], npxg[other], points[side])
        pens: dict[int | None, list[Shot]] = defaultdict(list)
        for s in page.repeated_shots:
            if s.situation == "Penalty":
                pens[s.player_id].append(s)
        for r in page.repeated:
            surplus[r.player_id].append((r, pens.pop(r.player_id, [])))
    players = [_player_once(p, surplus[p.id]) if p.id in surplus else p for p in ls.players]
    return dataclasses.replace(ls, fixtures=fixtures, teams=teams, players=players)


def _in_there_twice(fixture, page: MatchPage) -> bool:
    """Whether the match's published xG is nearer to both copies of its shots than to one: once Understat has put it right, it is not."""
    once = sum(s.xg for side in ("h", "a") for s in page.shots[side] if s.result != "OwnGoal")
    twice = once + sum(s.xg for s in page.repeated_shots if s.result != "OwnGoal")
    published = fixture.hxg + fixture.axg
    return abs(published - twice) < abs(published - once)


def _club_once(team: Team, match_id: int, xg: float, xga: float, npxg: float, npxga: float, xpts: float) -> Team:
    def once(m: TeamMatch) -> TeamMatch:
        # the passes and defensive actions behind these four were counted for both copies, and there is no list of them to count again
        halves = {k: getattr(m, k) / 2 for k in ("deep", "deep_allowed", "ppda_att", "ppda_def", "oppda_att", "oppda_def")}
        return dataclasses.replace(m, xg=xg, xga=xga, npxg=npxg, npxga=npxga, xpts=xpts, **halves)

    return dataclasses.replace(team, history=[once(m) if m.match_id == match_id else m for m in team.history])


def _player_once(p: PlayerSeason, surplus: list[tuple[RosterEntry, list[Shot]]]) -> PlayerSeason:
    new = {k: getattr(p, k) for k in ("games", "npg", "npxg", *COUNTS, *AMOUNTS)}
    for r, pens in surplus:
        new["games"] -= 1
        for k in (*COUNTS, *AMOUNTS):
            new[k] -= getattr(r, k)
        new["npg"] -= r.goals - sum(1 for s in pens if s.result == "Goal")
        new["npxg"] -= r.xg - sum(s.xg for s in pens)
    counted: dict[str, Any] = {k: max(0, v) for k, v in new.items()}
    return dataclasses.replace(p, **counted, repeated=len(surplus))


# ------------------------------------------------------------------ a player's own page


@dataclasses.dataclass(slots=True)
class Appearance:
    """One line of the matches on a player's page."""

    match_id: int
    season: int
    clubs: tuple[str, str]
    position: str
    row: CareerSeason            # the numbers of this one match, in the shape of a season's


def repeated_appearances(appearances: list[Appearance]) -> list[Appearance]:
    """The second lines of matches a player's page lists twice."""
    return first_of_each(appearances, lambda a: a.match_id, lambda a: (a.row.minutes, a.row.xgchain, a.row.xa, a.row.xg))[1]


def career_once(career: list[CareerSeason], appearances: list[Appearance], extra: list[Appearance]) -> tuple[list[CareerSeason], set[int]]:
    """``(his seasons with each match counted once, the seasons that held one twice)``. A season holds it twice when its games are as many as
    the lines on the page, repeats included; once Understat has put the season right they are not."""
    lines: dict[int, int] = defaultdict(int)
    for a in appearances:
        lines[a.season] += 1
    games: dict[int, int] = defaultdict(int)
    for c in career:
        games[c.season] += c.games
    wrong = {a.season for a in extra if lines[a.season] == games[a.season]}
    fields = ("games", "minutes", "goals", "npg", "assists", "shots", "key_passes", "xg", "npxg", "xa", "xgchain", "xgbuildup")
    out = []
    for c in career:
        mine = [a for a in extra if a.season == c.season and c.season in wrong and c.team in a.clubs]
        counted: dict[str, Any] = {k: max(0, getattr(c, k) - sum(getattr(a.row, k) for a in mine)) for k in fields}
        out.append(dataclasses.replace(c, **counted, repeated=len(mine)) if mine else c)
    return out, wrong
