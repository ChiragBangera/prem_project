"""Reading Sofascore: its match list and each finished match's running numbers.

Its terms need its consent for this, so nothing is read until whoever has that consent switches it on. The app's owner was given it for the
distance its line-ups show, for personal use, with a pause of several seconds between requests and no live polling: in November 2026 for
about 20 matches a week, in December 2026 for every finished match of the season. The first is what everyone gets, the second a choice on
the Data page (:meth:`app.running.store.RunningStore.limit`). A match is read once, after the final whistle.

Sofascore answers only a browser, so the reader opens one ordinary Chrome-family browser (no undetected mode, no patched driver) on
the site and asks for the same JSON the site's own pages ask for, from inside that page (``fetch``). Only the running numbers are kept
(see :func:`parse_lineups`); the rest of the response is dropped.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

SITE = "https://www.sofascore.com"
#: Sofascore's id for each league ("unique tournament"); only the leagues the consent covers.
TOURNAMENTS = {"EPL": 17, "Serie_A": 23}
PAUSE = 8.0            # seconds between two requests, at the least (a random part is added on top)

#: Sofascore's field -> the short name stored. Distances are kilometres, top speed km/h.
FIELDS = {
    "kilometersCovered": "km",
    "metersCoveredRunningKm": "run_km",            # running: Sofascore's middle band of speed
    "metersCoveredHighSpeedRunningKm": "hsr_km",   # high-speed running
    "metersCoveredSprintingKm": "sprint_km",
    "numberOfSprints": "sprints",
    "topSpeed": "top",
}


class SofaUnavailable(Exception):
    """No browser, the optional package missing, or Sofascore not answering; the message says which."""


    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


def season_label(season: int) -> str:
    """Sofascore names a season "26/27" (start year 2026)."""
    return f"{season % 100:02d}/{(season + 1) % 100:02d}"


def parse_seasons(doc: dict, season: int) -> int | None:
    """Sofascore's id for the season starting in ``season``, from ``/unique-tournament/{id}/seasons``."""
    want = season_label(season)
    for s in doc.get("seasons") or []:
        if str(s.get("year", "")).strip() == want:
            return int(s["id"])
    return None


def parse_events(doc: dict) -> list[dict]:
    """The finished matches in one page of ``/unique-tournament/{id}/season/{id}/events/last/{page}``, as plain rows."""
    out = []
    for e in doc.get("events") or []:
        status = (e.get("status") or {}).get("type")
        if status != "finished":
            continue
        out.append({
            "event": int(e["id"]),
            "kickoff": float(e.get("startTimestamp") or 0),
            "home": (e.get("homeTeam") or {}).get("name") or "",
            "away": (e.get("awayTeam") or {}).get("name") or "",
            "score": [(e.get("homeScore") or {}).get("current"), (e.get("awayScore") or {}).get("current")],
            "round": (e.get("roundInfo") or {}).get("round"),
        })
    return out


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def parse_lineups(doc: dict) -> list[dict]:
    """Each player who played, with his minutes and running numbers; nothing else of the response is kept.

    A player who did not come on is left out. A number Sofascore did not give stays out of his row (never zero): a match with no
    tracking has rows with minutes only, and :func:`has_running` tells such a match apart."""
    rows = []
    for side_index, side in enumerate(("home", "away")):
        for p in (doc.get(side) or {}).get("players") or []:
            stats = p.get("statistics") or {}
            minutes = _number(stats.get("minutesPlayed"))
            if not minutes:
                continue
            player = p.get("player") or {}
            row: dict[str, Any] = {"sid": int(player.get("id") or 0), "name": player.get("name") or "", "side": side_index,
                                   "pos": p.get("position") or player.get("position") or "", "sub": bool(p.get("substitute")), "min": minutes}
            for field, short in FIELDS.items():
                value = _number(stats.get(field))
                if value is not None:
                    row[short] = round(value, 3)
            rows.append(row)
    return rows


def has_running(rows: list[dict]) -> bool:
    """Whether a match's rows carry distances (Sofascore has tracking for it), not only minutes."""
    return sum(1 for r in rows if "km" in r) >= 11


class Reader:
    """One browser on Sofascore, asked for JSON from inside its own page. Use as a context manager."""

    def __init__(self, browser: str | None = None, *, headless: bool = True, sleep: Callable[[float], None] = time.sleep):
        self.browser, self.headless, self.sleep = browser, headless, sleep
        self.driver: Any = None
        self.requests = 0

    def __enter__(self) -> Reader:
        from app.events.fetch import find_browser

        browser = self.browser or find_browser()
        if not browser:
            raise SofaUnavailable("No Chrome, Chromium or Brave found. Install one, or set PREM_BROWSER to its path.")
        try:
            from seleniumbase import Driver
        except ImportError as exc:
            raise SofaUnavailable('The optional browser package is not installed. Run: uv sync --extra events') from exc
        self.driver = Driver(browser="chrome", headless=self.headless, binary_location=browser)
        self.driver.set_script_timeout(60)
        self.driver.get(SITE + "/")
        self.requests += 1
        self.sleep(3.0)
        return self

    def __exit__(self, *exc: object) -> None:
        if self.driver is not None:
            self.driver.quit()
            self.driver = None

    def get(self, path: str) -> dict:
        """The JSON Sofascore's own pages get from ``/api/v1{path}``. Raises :class:`SofaUnavailable` on anything but a 200."""
        res = self.driver.execute_async_script(
            """
            const done = arguments[arguments.length - 1];
            fetch(arguments[0], {credentials: 'same-origin', headers: {'Accept': 'application/json'}})
              .then(r => r.text().then(t => done({status: r.status, body: t})))
              .catch(e => done({status: 0, body: String(e)}));
            """,
            "/api/v1" + path,
        )
        self.requests += 1
        status, body = int(res.get("status") or 0), res.get("body") or ""
        if status != 200:
            raise SofaUnavailable(f"Sofascore answered {status or 'nothing'} for {path}" + (f": {' '.join(body.split())[:80]}" if body.strip() else ""), status=status)
        try:
            return json.loads(body)
        except ValueError as exc:
            raise SofaUnavailable(f"Sofascore's answer for {path} was not JSON") from exc

    # ------------------------------------------------------------------ the three requests the app makes

    def season_id(self, league: str, season: int) -> int | None:
        return parse_seasons(self.get(f"/unique-tournament/{TOURNAMENTS[league]}/seasons"), season)

    def finished(self, league: str, sid: int, *, page: int) -> tuple[list[dict], bool]:
        """One page of the season's finished matches, newest first, and whether there is an older page."""
        doc = self.get(f"/unique-tournament/{TOURNAMENTS[league]}/season/{sid}/events/last/{page}")
        rows = sorted(parse_events(doc), key=lambda r: -r["kickoff"])
        return rows, bool(doc.get("hasNextPage"))

    def lineups(self, event: int) -> list[dict]:
        return parse_lineups(self.get(f"/event/{event}/lineups"))
