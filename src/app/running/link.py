"""Sofascore's matches and players, lined up with Understat's: which fixture each match is, which player each name is, and the totals.

A match is the Understat fixture that kicked off within three hours of it between the same clubs. A player is linked by the shared
strict name matcher (:mod:`app.data.people`), restricted to the Understat clubs of the matches he played in. Only matches Sofascore
has tracking for count towards the totals; minutes are Sofascore's own minutes in those matches, so a per-90 figure is always
distance over the minutes it was measured in.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from app.data.models import Fixture, LeagueSeason
from app.data.people import Person, link_people, plays_for

KICKOFF_SLACK = 3 * 3600.0
SUMS = ("min", "km", "run_km", "hsr_km", "sprint_km", "sprints")
COUNTERS = (*SUMS, "matches", "top")


def _kickoff(f: Fixture) -> float | None:
    try:
        return datetime.fromisoformat(f.dt[:19].replace("T", " ")).replace(tzinfo=UTC).timestamp()
    except ValueError:
        return None


def link_matches(bodies: Iterable[dict], fixtures: Iterable[Fixture]) -> dict[int, Fixture]:
    """Sofascore match id -> the Understat fixture it is. A match that fits none (or more than one) is left out.

    In a league season each club hosts each other club once, so the two clubs settle it; the kickoff only breaks a tie (a fixture list
    with a replayed match). It is not required to agree: a schedule read before the TV picks still has the round's placeholder date."""
    fixtures = list(fixtures)
    out: dict[int, Fixture] = {}
    for b in bodies:
        named = [f for f in fixtures if plays_for([b["home"]], [f.home]) and plays_for([b["away"]], [f.away])]
        if len(named) > 1:
            named = [f for f in named if (k := _kickoff(f)) is not None and abs(k - b["kickoff"]) <= KICKOFF_SLACK]
        if len(named) == 1:
            out[b["event"]] = named[0]
    return out


def _blank() -> dict[str, float]:
    return dict.fromkeys(COUNTERS, 0.0)


def _add(t: dict[str, float], row: dict) -> None:
    t["matches"] += 1
    for k in SUMS:
        t[k] += float(row.get(k) or 0.0)
    t["top"] = max(t["top"], float(row.get("top") or 0.0))


def season(bodies: list[dict], ls: LeagueSeason) -> dict:
    """Everything the app reads from the running data of one league season.

    ``players``: Understat id -> totals over the tracked matches (minutes, km, running / high-speed / sprint km, sprints, top speed,
    matches). ``teams``: Understat club -> its players' sums, over the matches where every one of them was tracked. ``fixtures``:
    Understat fixture id -> the stored match, with each row's Understat id (``uid``) where the player is linked. ``unlinked``: players
    with 90+ tracked minutes nobody matched."""
    by_event = link_matches(bodies, ls.fixtures)
    club_of: dict[int, set[str]] = {}
    totals: dict[int, dict] = {}
    names: dict[int, str] = {}
    teams: dict[str, dict] = {}
    for b in bodies:
        f = by_event.get(b["event"])
        sides = (f.home, f.away) if f else (b["home"], b["away"])
        for row in b["players"]:
            names.setdefault(row["sid"], row["name"])
            club_of.setdefault(row["sid"], set()).add(sides[row["side"]])
            if b.get("tracked") and "km" in row:
                _add(totals.setdefault(row["sid"], _blank()), row)
        if not b.get("tracked"):
            continue
        for side in (0, 1):
            rows = [r for r in b["players"] if r["side"] == side]
            if not rows or any("km" not in r for r in rows):
                continue    # a side with a player the tracking missed would add up short: its team totals leave the match out
            club = teams.setdefault(sides[side], _blank())
            club["matches"] += 1
            for k in SUMS:
                club[k] += sum(float(r.get(k) or 0.0) for r in rows)
            club["top"] = max(club["top"], *(float(r.get("top") or 0.0) for r in rows))
    people = [Person(key=sid, name=names[sid], clubs=sorted(club_of.get(sid, ())), weight=totals.get(sid, {}).get("min", 0.0)) for sid in names]
    linked, left = link_people(people, ls.players)
    uid_of = {p.key: uid for uid, p in linked.items()}
    fixtures = {}
    for b in bodies:
        f = by_event.get(b["event"])
        if f is not None:
            fixtures[f.id] = {**b, "players": [{**row, "uid": uid_of.get(row["sid"])} for row in b["players"]], "fixture": f.id}
    unlinked = [{"sid": p.key, "name": p.name, "clubs": p.clubs, "minutes": p.weight} for p, _found in left if p.weight >= 90]
    return {
        "players": {uid: totals[p.key] for uid, p in linked.items() if p.key in totals},
        "teams": {club: t for club, t in teams.items() if club in ls.teams},
        "fixtures": fixtures,
        "unlinked": unlinked,
        "matches": len(bodies),
        "tracked": sum(1 for b in bodies if b.get("tracked")),
        "linked_matches": len(by_event),
    }
