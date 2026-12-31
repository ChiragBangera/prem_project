"""Moves summed over matches: how a team's end, where the ball is lost, who lost it and who took it. Counted by hand on one small match."""

from __future__ import annotations

from app.events import movestats as MS
from app.events.possessions import build_possessions

from .events_kit import AWAY, end, ev, player, silver


def match():
    """Reds (home, players 1-4) have three moves, Blues (away, 9) one:
    1. kick-off, three passes, a goal;
    2. a throw-in in the middle third, then 2 is tackled by 9 in the final third (x=70);
    3. Blues' move: 9 passes, 3 cuts it out in Reds' own third;
    4. Reds from there: one pass that finds nobody, picked up by 9."""
    return silver([
        ev("Pass", 1, x=50, y=50, end_x=30, end_y=50, minute=0, second=0),
        ev("Pass", 2, x=30, y=50, end_x=70, end_y=40, minute=0, second=3),
        ev("Pass", 3, x=70, y=40, end_x=90, end_y=50, minute=0, second=6, quals=("KeyPass",)),
        ev("Goal", 4, x=90, y=50, minute=0, second=8, isShot=True, isGoal=True),
        ev("Pass", 1, x=45, y=10, end_x=65, end_y=30, minute=5, second=0, quals=("ThrowIn",)),
        ev("Dispossessed", 2, x=70, y=30, minute=5, second=3),
        ev("Tackle", 9, team=AWAY, x=30, y=70, minute=5, second=3),
        ev("Pass", 9, team=AWAY, x=30, y=70, end_x=75, end_y=50, minute=5, second=5, outcome=0),
        ev("Interception", 3, x=25, y=50, minute=5, second=7),
        ev("Pass", 3, x=25, y=50, end_x=45, end_y=50, minute=5, second=9, outcome=0),
        ev("BallRecovery", 9, team=AWAY, x=55, y=50, minute=5, second=11),
        ev("Pass", 9, team=AWAY, x=55, y=50, end_x=60, end_y=50, minute=5, second=13),
        end(),
    ], home_players=[player(i, name=f"Red {i}") for i in (1, 2, 3, 4)], away_players=[player(9, team_side="away", name="Blue 9")])


def test_the_moves_are_what_the_match_page_lists():
    assert [(m["tm"], m["st"], m["end"]) for m in build_possessions(match())][:4] == [(0, "kickoff", "goal"), (0, "throw_in", "lost"), (1, "tackle", "lost"), (0, "interception", "lost")]


def test_a_teams_moves_by_how_they_end_where_they_began_and_who_was_on_the_ball():
    out = MS.team_moves([match()], "Reds")
    assert (out["n"], out["matches"], out["shot"]) == (3, 1, 1)
    assert out["ends"] == {"shot": 1, "lost": 2, "gave": 0, "kept": 0, "other": 0}
    zones = {z["key"]: z for z in out["zones"]}
    assert (zones["mid"]["n"], zones["mid"]["shot"], zones["mid"]["lost"]) == (2, 1, 1)          # the kick-off and the throw-in
    assert (zones["own"]["n"], zones["own"]["shot"], zones["own"]["lost"]) == (1, 0, 1)          # the ball won in their own third
    assert {s["key"]: (s["n"], s["shot"]) for s in out["starts"]} == {"won": (1, 0), "throw_in": (1, 0), "kickoff": (1, 1)}
    assert [(p["name"], p["n"], p["own_half"]) for p in out["losers"]] == [("Red 2", 1, 0), ("Red 3", 1, 1)]
    assert [(p["name"], p["n"], p["how"]) for p in out["winners"]] == [("Red 3", 1, "interception")]
    assert sum(out["lost_grid"]) == 2 and len(out["lost_grid"]) == MS.NX * MS.NY
    assert MS.team_moves([match()], "Nobody")["n"] == 0


def test_a_players_part_in_the_moves_and_where_he_lost_and_won_the_ball():
    two = MS.player_moves([(0, match())], 2)
    assert (two["n"], two["shot"], two["lost_n"], two["won_n"]) == (2, 1, 1, 0)
    assert two["lost"] == [[700, 700, "tackle", 0]]                                              # where the tackle was, in his own direction of play
    assert [(z["key"], z["n"]) for z in two["lost_zone"]] == [("own", 0), ("mid", 0), ("final", 1)]
    three = MS.player_moves([(0, match())], 3)
    assert (three["lost_n"], three["won_n"]) == (1, 1) and three["lost_how"][0]["key"] in ("recovery", "pass")
    assert three["won"] == [[250, 500, "interception", 0]]                                       # deep in his own third, drawn on the left
    assert MS.player_moves([(0, match())], 77) == {"matches": 0, "n": 0, "shot": 0, "lost_n": 0, "won_n": 0, "shots": 0, "shot_xg": None, "shot_xg_known": None, "by_action": [
        {"key": "prog_pass", "label": "Progressive passes", "shots": 0, "xg": None, "known": None},
        {"key": "prog_carry", "label": "Progressive carries", "shots": 0, "xg": None, "known": None},
        {"key": "takeon", "label": "Take-ons won", "shots": 0, "xg": None, "known": None}], "lost": [], "won": [], "lost_how": [], "lost_zone": [
        {"key": "own", "label": "Own third", "n": 0}, {"key": "mid", "label": "Middle third", "n": 0}, {"key": "final", "label": "Final third", "n": 0}]}


def test_where_shots_went_in_the_goal_for_a_team_a_player_and_what_was_faced():
    from app.events import maps as M

    m = silver([
        ev("Goal", 4, x=90, y=50, minute=10, isShot=True, isGoal=True, goalMouthY=50.0, goalMouthZ=10.0),
        ev("SavedShot", 4, x=85, y=50, minute=20, isShot=True, goalMouthY=47.0, goalMouthZ=20.0),
        ev("SavedShot", 2, x=85, y=50, minute=30, isShot=True, goalMouthY=50.0, goalMouthZ=5.0, quals=("Blocked",)),    # blocked: never got there
        ev("MissedShots", 9, team=AWAY, x=80, y=40, minute=40, isShot=True, goalMouthY=60.0, goalMouthZ=30.0),
        ev("MissedShots", 2, x=70, y=50, minute=50, isShot=True),                                                       # no goal-mouth position recorded
        end(),
    ], home_players=[player(i, name=f"Red {i}") for i in (1, 2, 3, 4)], away_players=[player(9, team_side="away", name="Blue 9")])
    team = M.goal_mouth([(0, m)], M.Selection(team="Reds"))
    assert [(s["gy"], s["gz"], s["result"], s["p"]) for s in team["for"]] == [(500, 100, "Goal", 4), (470, 200, "SavedShot", 4)]
    assert [(s["result"], s["p"]) for s in team["against"]] == [("MissedShots", 9)]
    four = M.goal_mouth([(0, m)], M.Selection(player=4))
    assert len(four["for"]) == 2 and four["against"] == []
    assert M.goal_mouth([(0, m)], M.Selection(player=2)) == {"for": [], "against": []}


def test_precomputed_moves_match_the_default_path_and_are_used_once_per_match(monkeypatch):
    from app.events.possessions import led_to_shot

    m = match()
    moves = build_possessions(m)
    led = led_to_shot(moves)
    default_team = MS.team_moves([m], "Reds")
    default_player = MS.player_moves([(0, m)], 2)
    calls = []

    def moves_of(match):
        calls.append(match)
        return moves, led

    def must_not_build(_match):
        raise AssertionError("build_possessions/led_to_shot should not run when moves_of is given")

    monkeypatch.setattr(MS, "build_possessions", must_not_build)
    monkeypatch.setattr(MS, "led_to_shot", must_not_build)
    assert MS.team_moves([m], "Reds", moves_of=moves_of) == default_team
    assert calls == [m]
    calls.clear()
    assert MS.player_moves([(0, m)], 2, moves_of=moves_of) == default_player
    assert calls == [m]


def test_the_xg_of_the_shots_moves_came_to_is_understats_and_unknown_is_not_zero():
    from types import SimpleNamespace as Shot

    from app.analytics.match_centre import shot_xg

    m = match()
    goal = next(i for i in m.play_indices() if m.ev["mi"][i] == 0 and m.ev["p"][i] == 4)
    pages = {"h": [Shot(minute=0, x=0.9, y=0.5, xg=0.42, result="Goal")], "a": []}
    xg = shot_xg(m, pages)
    assert xg == {goal: 0.42}
    assert shot_xg(m, pages, flip=True) == {}                                # the same shots listed for the other side match nothing
    team = MS.team_moves([m], "Reds", xg_of=lambda _m: xg)
    assert (team["shot"], team["shots"], team["shot_xg"], team["shot_xg_known"]) == (1, 1, 0.42, 1)
    two = MS.player_moves([(0, m)], 2, xg_of=lambda _m: xg)
    assert (two["shot"], two["shot_xg"], two["shot_xg_known"]) == (1, 0.42, 1)
    # player 2's pass from x=30 to x=70 is progressive, and its move ended in the goal: that shot is listed under his progressive passes
    assert {a["key"]: (a["shots"], a["xg"], a["known"]) for a in two["by_action"]} == {"prog_pass": (1, 0.42, 1), "prog_carry": (0, 0.0, 0), "takeon": (0, 0.0, 0)}
    unknown = MS.player_moves([(0, m)], 2, xg_of=lambda _m: {})             # Understat has not published the match
    assert (unknown["shot"], unknown["shot_xg"], unknown["shot_xg_known"]) == (1, 0.0, 0)
    assert MS.player_moves([(0, m)], 2)["shot_xg"] is None                   # not asked for
