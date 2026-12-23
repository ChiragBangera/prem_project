"""WhoScored's match list for a league season: every fixture with its kickoff, clubs, score and state, kept in the store.

The list is what the fetcher reads first to know which matches are over. Kept, it is worth more than that: it is a complete fixture list
and results service that does not depend on Understat. In November 2026 Understat went down for weeks. A computer that already had its
tables went on showing October's; one that had none could show nothing at all, and could not even fetch event data, because the updater
looked for finished matches in Understat's table. With the list in the store the app knows the season either way
(see :mod:`app.workbench.fill`).

One record per league season (kind ``ws_list``). Rows are plain:
``{"game", "dt" (UTC, "YYYY-MM-DD HH:MM:SS"), "home", "away", "home_id", "away_id", "hg", "ag", "done"}``; ``hg``/``ag`` are None until the match is over.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from app.data.store import Store

from . import raw as R

LIST_KIND = "ws_list"
VERSION = 1

#: WhoScored's club names that are not Understat's -> Understat's. Taken from the matches both sources had (2025/26 and 2026/27, all five
#: leagues), so a season built from WhoScored alone names its clubs as the app does everywhere else (favourites, notes, addresses).
CLUBS = {
    "Man Utd": "Manchester United", "Man City": "Manchester City", "Newcastle": "Newcastle United", "Wolves": "Wolverhampton Wanderers",
    "Deportivo Alaves": "Alaves", "Deportivo": "Deportivo La Coruna", "Atletico": "Atletico Madrid",
    "Bayern": "Bayern Munich", "Stuttgart": "VfB Stuttgart", "FC Koln": "FC Cologne", "Schalke": "Schalke 04", "Leverkusen": "Bayer Leverkusen",
    "RBL": "RasenBallsport Leipzig", "Hamburg": "Hamburger SV", "Mainz": "Mainz 05", "PSG": "Paris Saint Germain",
}
#: the three letters Understat gives a club, where they are not simply the first three of its name
SHORT = {
    "Aston Villa": "AVL", "West Ham": "WHU", "Manchester City": "MCI", "Manchester United": "MUN", "Fulham": "FLH", "Leeds": "LED", "Coventry": "COV",
    "Real Sociedad": "SOC", "Rayo Vallecano": "RVL", "Real Madrid": "RMA", "Celta Vigo": "CEL", "Real Betis": "BET", "Real Oviedo": "OVI", "Racing Santander": "RAS",
    "Bayer Leverkusen": "LEV", "Borussia Dortmund": "DOR", "Borussia M.Gladbach": "BMG", "VfB Stuttgart": "STU", "FC Cologne": "COL", "RasenBallsport Leipzig": "RBL",
    "FC Heidenheim": "HEI", "St. Pauli": "SPA", "Elversberg": "ELV", "AC Milan": "MIL", "Paris Saint Germain": "PSG", "Le Havre": "LHV", "Le Mans": "LEM",
}


def club(name: str) -> str:
    """The app's (Understat's) name for a club WhoScored lists."""
    return CLUBS.get(name, name)


def short(name: str) -> str:
    return SHORT.get(name) or "".join(c for c in name if c.isalnum())[:3].upper()


def _whole(v: Any) -> int | None:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _utc(v: Any) -> str | None:
    text = str(v or "")[:19].replace("T", " ")
    return text if len(text) == 19 and text[4] == "-" and text[13] == ":" else None


def _row(game: Any, dt: Any, home: Any, away: Any, home_id: Any, away_id: Any, hg: Any, ag: Any, status: Any) -> dict | None:
    gid, when = _whole(game), _utc(dt)
    if gid is None or when is None or not home or not away:
        return None
    hg, ag, state = _whole(hg), _whole(ag), _whole(status)
    # a score alone is not enough: the list shows it while a match is in play. 6 is full time
    done = hg is not None and ag is not None and (state is None or state == R.FINAL_STATUS)
    return {"game": gid, "dt": when, "home": str(home), "away": str(away), "home_id": _whole(home_id), "away_id": _whole(away_id),
            "hg": hg if done else None, "ag": ag if done else None, "done": done}


def from_schedule(rows: Iterable[dict]) -> list[dict]:
    """The list as soccerdata's ``read_schedule`` gives it."""
    found = [_row(r.get("game_id"), r.get("date"), r.get("home_team"), r.get("away_team"), r.get("home_team_id"), r.get("away_team_id"),
                  r.get("home_score"), r.get("away_score"), r.get("status")) for r in rows]
    return _tidy(found)


def from_files(data_dir: Path, league: str, season: int) -> tuple[list[dict], float]:
    """The list from the files soccerdata left on disk (one per month), and when the newest was read. ``([], 0)`` when there are none.
    This is how a computer that fetched event data before the app kept the list gets it at once, without a request."""
    name = R.LEAGUE_TO_SOCCERDATA.get(league)
    folder = data_dir / "soccerdata" / "data" / "WhoScored" / "matches"
    if name is None or not folder.is_dir():
        return [], 0.0
    prefix = f"{name}_{R.season_code(season)}_"
    found: list[dict] = []
    newest = 0.0
    for path in sorted(p for p in folder.iterdir() if p.name.startswith(prefix) and p.suffix == ".json"):
        rows = from_month(path)
        if rows:
            newest = max(newest, path.stat().st_mtime)
            found += rows
    return _tidy(found), newest


def from_month(path: Path) -> list[dict]:
    """The matches in one of those files; none when it does not hold a month of matches."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        matches = [m for t in doc["tournaments"] for m in t["matches"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    rows = [_row(m.get("id"), m.get("startTimeUtc"), m.get("homeTeamName"), m.get("awayTeamName"), m.get("homeTeamId"), m.get("awayTeamId"),
                 m.get("homeScore"), m.get("awayScore"), m.get("status")) for m in matches]
    return [r for r in rows if r is not None]


def _tidy(rows: Iterable[dict | None]) -> list[dict]:
    """One row per match (a moved match can sit in two months' files: the finished one wins, else the later date), in order of kickoff."""
    by_game: dict[int, dict] = {}
    for r in rows:
        if r is None:
            continue
        have = by_game.get(r["game"])
        if have is None or (r["done"], r["dt"]) > (have["done"], have["dt"]):
            by_game[r["game"]] = r
    return sorted(by_game.values(), key=lambda r: (r["dt"], r["game"]))


# ------------------------------------------------------------------ the store


def key(league: str, season: int) -> str:
    return f"{league}:{season}"


def put(store: Store, league: str, season: int, rows: list[dict], *, fetched_at: float | None = None) -> bool:
    """Keep a list. An empty one, or one much shorter than the one held (a page that came back half read), is not stored."""
    held = get(store, league, season)
    if not rows or (held is not None and len(rows) < 0.8 * len(held["rows"])):
        return False
    complete = all(r["done"] for r in rows)
    store.put(LIST_KIND, key(league, season), {"v": VERSION, "rows": rows}, source=R.SOURCE, complete=complete, fetched_at=fetched_at)
    return True


def get(store: Store, league: str, season: int) -> dict | None:
    """``{"rows", "at"}``, or None when no list of the season is stored."""
    record = store.get(LIST_KIND, key(league, season))
    if record is None or record.body.get("v") != VERSION:
        return None
    return {"rows": record.body["rows"], "at": record.fetched_at}


def stamp(store: Store, league: str, season: int) -> float:
    meta = store.meta(LIST_KIND, key(league, season))
    return meta[0] if meta else 0.0


def seasons(store: Store) -> list[tuple[str, int]]:
    out = []
    for k, _at, _complete in store.keys(LIST_KIND):
        league, _, season = k.partition(":")
        if season.isdigit():
            out.append((league, int(season)))
    return sorted(out)


def import_files(store: Store, data_dir: Path) -> int:
    """Adopt every list soccerdata left on disk that is newer than the one stored. Returns how many. Offline."""
    folder = data_dir / "soccerdata" / "data" / "WhoScored" / "matches"
    if not folder.is_dir():
        return 0
    wanted = set()
    for path in folder.glob("*.json"):
        name, _, rest = path.name.partition("_")
        league, season = R.SOCCERDATA_LEAGUES.get(name), R.season_from_code(rest[:4])
        if league is not None and season is not None:
            wanted.add((league, season))
    n = 0
    for league, season in sorted(wanted):
        rows, at = from_files(data_dir, league, season)
        if rows and at > stamp(store, league, season) + 1:
            n += put(store, league, season, rows, fetched_at=at)
    return n
