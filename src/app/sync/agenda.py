"""What was asked for, what is under way, what comes next, and what is left alone: the background updater in a person's terms.

The updater knows all of this, in pieces: preferences, due moments, holds, failures, a process here and there. The Data page used to put
its own sentences together from those pieces and got some of them wrong (it called reading a list of results "fetching event data", said
nothing of the leagues that were read without being chosen, and promised work that was paused). This module is the one place that says it,
so it can be tested against what the updater really does.

``agenda(auto)`` gives, read from the store only:

* ``leagues``: one row per league with a cell per source: ``choice`` (what was asked for), ``state`` (one of :data:`STATES`), ``text`` (where
  it stands), ``at`` (when it is next looked at, if known), ``why`` (what that moment is, or what is in the way), and ``after`` (the league
  season being read, when this one waits for it to end);
* ``doing``: what is being read at this moment; ``next``: the next moment and its reason per source (no moment when it follows the run
  under way, whenever that ends); ``got``: what last arrived from each;
* ``stuck``: the leagues whose results stand still, because Understat does not answer and nothing else is read for them;
* ``update``: what pressing "Update now" will and will not do, the same in a few words (``brief``), and about how many
  seconds of reading it is; ``whoscored``: whether WhoScored is asked for anything that is missing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.data import matchclock
from app.events import ledger, matchlist
from app.leagues import LEAGUES, current_season, league_names, named, season_label
from app.running.sofa import TOURNAMENTS
from app.sync.budget import SOURCE_NAMES

if TYPE_CHECKING:  # pragma: no cover
    from app.sync.autosync import AutoSync

#: reading: at this moment. due: at the next look. ok: nothing to read until ``at``. waiting: the source failed, asked again at ``at``.
#: held: due, but a limit or a rest holds it until ``at``. paused, off: by choice. unavailable: this computer cannot. none: the source has nothing for this league.
STATES = ("reading", "due", "ok", "waiting", "held", "paused", "off", "unavailable", "none")

PAGE_SECONDS, MATCH_SECONDS, LIST_SECONDS = 1.7, 26, 40    # about what one Understat page, one WhoScored match and one WhoScored list take, pause included


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def _cell(choice: str, state: str, text: str, at: float | None = None, why: str | None = None, **more: Any) -> dict:
    return {"choice": choice, "state": state, "text": text, "at": at, "why": why, **more}


class _Agenda:
    def __init__(self, auto: AutoSync, plan: list[dict] | None, running: dict | None):
        from app.sync.autosync import CLEARANCE

        self.auto, self.wb, self.store = auto, auto.wb, auto.store
        self.now = auto._clock()
        self.season = current_season(auto.wb.today)
        self.prefs = auto.prefs()
        self.plan = {(r["league"], r["season"]): r for r in (auto.plan() if plan is None else plan)}
        self.running = auto.running_state() if running is None else running
        self.cap = auto.events_capability()
        self.events_on = auto.events_enabled()
        self.events_paused = bool(ledger.control(self.store).get("paused"))
        self.held = None                                        # why nothing at all is fetched by itself, or None
        if auto.settings.demo or auto.settings.offline:
            self.held = "Offline: nothing is fetched"
        elif not auto.settings.auto:
            self.held = "Automatic updates are off for this run"
        elif not self.prefs["enabled"]:
            self.held = "Automatic updates are switched off"
        self.backfill = {(c, s): (n, at) for c, s, n, at in auto._backfill()} if self.events_on else {}
        self.lists = {c: at for c, _s, at in auto._lists()} if self.events_on else {}
        self.matchday, later = auto.matchday(self.now) if self.events_on else ({}, [])
        self.playing = not self.matchday and any(at - self.now < CLEARANCE for at, _why in later)      # catching up makes room for these reads
        self.pages = {key: self._pages(*key) for key in auto.tracked()}
        self.fails = {key: fail for key in self.pages if (fail := self._fail(f"{key[0]}:{key[1]}"))}

    # ------------------------------------------------------------------ pieces

    def _fail(self, key: str) -> dict | None:
        from app.sync.autosync import FAIL_PREFIX

        return self.store.kv_get(FAIL_PREFIX + key)

    def _when(self, at: float | None) -> float | None:
        """A moment as the person will see it happen: the updater only acts when it looks, so not before its next look."""
        if at is None:
            return None
        return max(at, self.auto.next_at) if self.auto.next_at else at

    def _pages(self, code: str, season: int) -> tuple[int, int]:
        """(match pages never read, match pages read too early to be final) of this league season."""
        ls = self.wb.repo.cached_league(code, season)
        if ls is None:
            return 0, 0
        pending = self.wb.matchsync.pending(ls)
        missing = sum(1 for f in pending if self.wb.repo.match_status(f.id) is None)
        return missing, len(pending) - missing

    def _reading(self, source: str, code: str) -> bool:
        if source == "whoscored":
            return self.auto._proc_alive() and self.auto._proc_key is not None and self.auto._proc_key[0] == code
        return bool(self.auto._asking) and LEAGUES[code].name in (self.auto._asking or "")

    # ------------------------------------------------------------------ one league, one source

    def understat(self, code: str) -> dict:
        if code not in self.prefs["leagues"]:
            return _cell("off", "off", "Read only when you open its pages")
        key = (code, self.season)
        meta = self.store.meta("league", f"{code}:{self.season}")
        ls = self.wb.repo.cached_league(*key) if meta is not None else None
        since = meta[0] if meta else None
        have = _count(ls.n_played, "result") if ls is not None else "Nothing stored yet"
        more: dict[str, Any] = {"since": since}
        if self.held:
            return _cell("on", "paused", have, why=self.held, **more)
        if self._reading("understat", code):
            return _cell("on", "reading", have, **more)
        fail = self.fails.get(key)
        if fail and fail.get("next_try", 0) > self.now:
            return _cell("on", "waiting", have, self._when(fail["next_try"]), fail["error"], **more)
        missing = sum(m for (c, _s), (m, _e) in self.pages.items() if c == code)
        early = sum(e for (c, _s), (_m, e) in self.pages.items() if c == code)
        if missing or early:
            what = [_count(missing, "match page") + " to read"] if missing else []
            if early:
                what.append(f"{_count(early, 'recent match page')} to read once more, because Understat corrects xG for a day and a half")
            text = f"{have}. {'; '.join(what)}"
            if self.auto.budget.left("understat") <= 0:
                from app.sync.autosync import next_midnight

                return _cell("on", "held", text, next_midnight(self.now), "The daily limit you set is used up", **more)
            return _cell("on", "due", text, self._when(self.now), "match pages", **more)
        due = self.wb.repo.league_due(*key)
        if ls is None:
            return _cell("on", "due", have, self._when(self.now), "the first read", **more)
        if due is None:
            return _cell("on", "ok", f"{have}. The season is over", **more)
        return _cell("on", "ok" if due.at > self.now else "due", have, self._when(due.at), self.auto._why(due, code, own=True), **more)

    def whoscored(self, code: str) -> dict:
        choice = self.auto.event_choice(code)
        stored, results = self.auto._stored(code, self.season)
        kept: dict[str, Any] = {"have": stored}
        if choice == "off":
            return _cell("off", "off", f"{_count(stored, 'match', 'matches')} kept" if stored else "", **kept)
        row = self.plan.get((code, self.season), {})
        of = max(row.get("events_played") or 0, stored)
        if choice == "full":
            have = f"{stored:,} of {_count(of, 'match', 'matches')} read" if of else "Its fixtures come first, then every match"
            kept["of"] = of
        else:
            have = _count(results, "result") if results else "No results stored yet"
            kept = {"have": results}
        if not self.cap["available"]:
            return _cell(choice, "unavailable", have, why=self.cap["reason"], **kept)
        if self.held or self.events_paused:
            return _cell(choice, "paused", have, why=self.held or "You paused WhoScored", **kept)
        if self._reading("whoscored", code):
            return _cell(choice, "reading", have, **kept)
        fail = self._fail(f"events:{code}:{self.season}")
        if fail and fail.get("next_try", 0) > self.now:
            return _cell(choice, "waiting", have, self._when(fail["next_try"]), fail["error"], **kept)
        if choice == "results":
            at = self.lists.get(code, self.now)
            if at <= self.now and self.auto.budget.left("whoscored") <= 0:
                from app.sync.autosync import next_midnight

                return _cell(choice, "held", have, next_midnight(self.now), "The daily limit you set is used up", **kept)
            return _cell(choice, "ok" if at > self.now else "due", have, self._when(max(at, self.now)), "fixtures and results, twice a day", **kept)
        if (code, self.season) in self.matchday:
            return _cell(choice, "due", have, self._when(self.now), "a match that has just finished", **kept)
        missing = {s: first for (c, s), (_n, first) in self.backfill.items() if c == code}
        if missing:
            if self.auto.budget.left("whoscored") <= 0:
                from app.sync.autosync import next_midnight

                return _cell(choice, "held", have, next_midnight(self.now), "The daily limit you set is used up", **kept)
            at = min(missing.values())
            if at > self.now:
                return _cell(choice, "held", have, self._when(at), self._why_missing(code), **kept)
            ready = [s for s, first in missing.items() if first <= self.now]
            what = "the missing matches" + ("" if self.season in ready else f" of {season_label(max(ready))}")
            if self.auto._proc_alive():                          # one league season at a time: this one starts when that run ends, whenever that is
                return _cell(choice, "due", have, None, what, after=self.auto._proc_label, **kept)
            return _cell(choice, "due", have, self._when(self.now), what, **kept)
        for season in (s for c, s in self._ws_failing() if c == code and s != self.season):
            earlier = self._fail(f"events:{code}:{season}") or {}
            if earlier.get("next_try", 0) > self.now:
                return _cell(choice, "waiting", have, self._when(earlier["next_try"]), f"{season_label(season)}: {earlier['error']}", **kept)
        following = self._next_match(code)
        if following is None:
            listed = self.lists.get(code)
            return _cell(choice, "ok", have, self._when(listed), "fixtures and results" if listed else None, **kept)
        return _cell(choice, "ok", have, self._when(following[0]), following[1], **kept)

    def _why_missing(self, code: str) -> str:
        """Why matches are still missing after a run that ended well: they could not be read, or WhoScored did not have them."""
        run = self.wb.events.status(code, self.season) or {}
        if run.get("failed") and not run.get("done"):
            return f"The last run could not read them: {run.get('last_error')}"
        failed = [e for e in ledger.failures(self.store, code, self.season).values() if not ledger.waiting_for_person(e)]
        if failed:
            last = max(failed, key=lambda e: e.get("at", 0))
            return f"{_count(len(failed), 'match', 'matches')} could not be read at the last try ({last.get('label')}: {last.get('error')})"
        return "WhoScored had none of the missing matches at the last look"

    def _next_match(self, code: str) -> tuple[float, str] | None:
        """When the next match of this league is read, and which one that is."""
        ls = self.wb.fill.cached(code, self.season)
        found = [(k + matchclock.FT_READ, f"full time of {f.home} v {f.away}") for f in (ls.fixtures if ls else ())
                 if not f.played and (k := matchclock.kickoff(f)) is not None and k + matchclock.FT_READ > self.now]
        return min(found, default=None)

    def sofascore(self, code: str) -> dict:
        r = self.running
        if code not in TOURNAMENTS:
            return _cell("none", "none", "Not for this league")
        stored, tracked = next(((lg["stored"], lg["tracked"]) for lg in r["leagues"] if lg["league"] == code), (0, 0))
        have = _count(tracked, "match", "matches") if tracked else "No match stored"
        kept: dict[str, Any] = {"have": tracked}
        if r["enabled"] and r["weekly_limit"] is None:           # every match was chosen: how far that is, out of the matches played
            ls = self.wb.fill.cached(code, self.season)
            of = max(self.auto._finished(ls) if ls else 0, stored)
            have, kept = f"{stored:,} of {_count(of, 'match', 'matches')} read", {"have": stored, "of": of}
        if not r["enabled"]:
            return _cell("off", "off", f"{_count(tracked, 'match', 'matches')} kept" if tracked else "", **kept)
        if not self.cap["available"]:
            return _cell("on", "unavailable", have, why=self.cap["reason"], **kept)
        if self.held:
            return _cell("on", "paused", have, why=self.held, **kept)
        if r["process"]:
            return _cell("on", "reading", have, **kept)
        at, why = r["next_at"], r["next_reason"]
        if r["failure"] and r["failure"].get("next_try", 0) > self.now:
            return _cell("on", "waiting", have, self._when(at), r["failure"]["error"], **kept)
        if r["left"] == 0:
            return _cell("on", "held", have, self._when(at), f"This week's {r['weekly_limit']} matches are read", **kept)
        return _cell("on", "ok" if at and at > self.now else "due", have, self._when(at), why, **kept)

    # ------------------------------------------------------------------ the whole

    def stuck(self) -> dict | None:
        from app.sync.autosync import TABLE_STALE

        codes, since = [], []
        for code in self.prefs["leagues"]:
            meta = self.store.meta("league", f"{code}:{self.season}")
            if meta and not meta[2] and (code, self.season) in self.fails and self.now - meta[0] > TABLE_STALE and self.auto.event_choice(code) == "off":
                codes.append(code)
                since.append(meta[0])
        return {"leagues": codes, "since": min(since)} if codes else None

    def next(self) -> dict:
        """Per source the next moment it is asked for something, and why; None when it is not."""
        if self.held:
            return dict.fromkeys(("understat", "whoscored", "sofascore"))
        held = {fail["next_try"] for fail in self.fails.values()}
        tables = [(at, "asked again" if at in held else why) for at, why in self.auto._tables_wake(self.now)]
        found = {"understat": tables, "whoscored": self.auto._events_wake(self.now), "sofascore": self.auto._running_wake(self.now)}
        steps: dict[str, dict | None] = {}
        for source, due in found.items():
            first = min(due, key=lambda t: t[0], default=None)
            steps[source] = None if first is None else {"at": self._when(first[0]), "why": first[1]}
        if steps["whoscored"] is None and self.auto._proc_alive() and not self.events_paused:
            following = next((key for key, (_n, at) in self.backfill.items() if key != self.auto._proc_key and at <= self.now), None)
            if following and self.auto.budget.left("whoscored") > 0:
                steps["whoscored"] = {"at": None, "why": f"the missing matches of {named([following])}"}
        return steps

    def got(self) -> dict:
        """What last arrived from each source, and when. For what was stored before that was noted down, the stamps in the store tell."""
        from app.sync.autosync import GOT_KEY

        got = dict(self.store.kv_get(GOT_KEY) or {})
        stamps = {
            "understat": [(r["fetched_at"], (r["league"], r["season"])) for r in self.wb.repo.cached_leagues()],
            "whoscored": [(at, (code, season)) for code, season, _n in self.wb.events.seasons() if (at := self.wb.events.version(code, season)[1])],
            "sofascore": [(at, (code, self.season)) for code in TOURNAMENTS if (at := self.wb.running.version(code, self.season)[1])],
        }
        words = {"understat": "league table of {}", "whoscored": "matches of {}", "sofascore": "running data of {}"}
        for source, found in stamps.items():
            if source not in got and found:
                at, key = max(found)
                what = words[source].format(named([key]))
                got[source] = {"at": at, "text": f"Read the {what} from {SOURCE_NAMES[source]}", "what": what}
        return got

    def update(self) -> dict:
        """What pressing "Update now" does. It looks at once, at everything that is due, and asks again whatever is waiting out a failure
        or was not there at the last look; it does not lift a pause, a limit, Sofascore's own rest, or read anything that was not chosen."""
        will: list[str] = []
        wont: list[str] = []
        brief: list[str] = []
        if self.held:
            return {"possible": False, "why": self.held, "will": will, "wont": wont, "brief": brief, "seconds": 0, "whoscored": False}
        seconds = 0.0
        # Understat
        failing = list(self.fails)
        missing, early = (sum(p[i] for p in self.pages.values()) for i in (0, 1))
        left = self.auto.budget.left("understat")
        pages = min(missing + early, left)
        if failing:
            seconds += 5
            why = self.fails[failing[0]]["error"].split(" (")[0].rstrip(".")
            after = f". If it answers, {_count(pages, 'match page')} follow" if pages else ""
            will.append(f"Ask Understat once more for {self._tables(failing)} ({why}){after}")
            brief.append("Understat, asked again")
        due = [key for key in self.pages if key not in self.fails and self._table_due(*key)]
        if due:
            seconds += 2 * len(due)
            will.append(f"Read {self._tables(due)} from Understat")
            brief.append(f"{_count(len(due), 'league table')} from Understat")
        if pages and not failing:
            seconds += pages * PAGE_SECONDS
            will.append(f"Read {_count(pages, 'match page')} from Understat" + (f", {early} of them once more because its xG was still being corrected" if early and pages == missing + early else ""))
            brief.append(f"{_count(pages, 'match page')} from Understat")
        elif self.pages and not failing and not due and not missing + early:
            wont.append("Understat: nothing is due, every kept table and match page is up to date")
        if missing + early > left:
            wont.append(f"Understat: {_count(missing + early - left, 'match page')} wait for tomorrow, because the daily limit you set is used up")
        squads = [key for key in self.pages if key not in self.fails and self.wb.rosters.needs_fetch(*key)]
        if squads:
            will.append(f"Read the squad lists (birthdates) of {named(squads)} from ESPN")
            brief.append("squad lists from ESPN")
        # the others
        more, whoscored = self._update_whoscored(will, wont, brief)
        seconds += more
        r = self.running
        if r["enabled"] and self.cap["available"]:
            if r["process"]:
                will.append("Let the Sofascore run finish")
            elif r["next_at"] is not None and r["next_at"] <= self.now:
                most = r["batch"] if r["left"] is None else min(r["batch"], r["left"])
                seconds += 60
                will.append(f"Read up to {most} matches' running data from Sofascore")
                brief.append(f"running data of up to {_count(most, 'match', 'matches')}")
            elif r["left"] == 0:
                wont.append(f"Sofascore: this week's {r['weekly_limit']} matches are read")
            elif r["failure"]:
                wont.append("Sofascore: it refused the last read, and that wait is not cut short")
            else:
                wont.append("Sofascore: it rests between its small batches")
        off = [code for code in LEAGUES if code not in self.prefs["leagues"]]
        if off:
            wont.append(f"Understat is off for {league_names(off)}")
        off = [code for code in LEAGUES if self.auto.event_choice(code) == "off"]
        if off:
            wont.append(f"WhoScored is off for {league_names(off)}")
        if not r["enabled"]:
            wont.append("Sofascore is off")
        return {"possible": not self.auto.running, "why": "It is updating right now" if self.auto.running else None, "will": will, "wont": wont, "brief": brief,
                "seconds": round(seconds), "whoscored": whoscored}

    def _table_due(self, code: str, season: int) -> bool:
        if self.store.meta("league", f"{code}:{season}") is None:
            return True
        due = self.wb.repo.league_due(code, season)
        return due is not None and due.at <= self.now

    @staticmethod
    def _tables(keys: list[tuple[str, int]]) -> str:
        return f"the league table{'s' if len(keys) > 1 else ''} of {named(keys)}"

    def _ws_failing(self) -> list[tuple[str, int]]:
        """The league seasons chosen from WhoScored whose last run failed, whether or not the wait after that is over, and that still lack something."""
        from app.sync.autosync import LIST_AGE

        chosen = self.prefs["events"]

        def lacks(code: str, season: int) -> bool:
            row = self.plan.get((code, season))
            if code in chosen["leagues"] and (row.get("events_left") if row else self.auto._list_wanted(code, season)):
                return True
            return season == self.season and matchlist.stamp(self.store, code, season) + LIST_AGE <= self.now

        keys = [(code, self.season - back) for back in range(chosen["seasons_back"] + 1) for code in chosen["leagues"]]
        keys += [(code, self.season) for code in chosen["results"] if code not in chosen["leagues"]]
        return [(code, season) for code, season in keys if self._fail(f"events:{code}:{season}") and lacks(code, season)]

    def _update_whoscored(self, will: list[str], wont: list[str], brief: list[str]) -> tuple[float, bool]:
        """Adds what is read from WhoScored to the lists. Returns about how many seconds that is, and whether anything is caught up on (which is
        when pressing "Try now" makes sense)."""
        if not self.events_on:
            return 0.0, False
        if not self.cap["available"]:
            wont.append(f"WhoScored: this computer cannot read it. {self.cap['reason']}")
            return 0.0, False
        if self.events_paused:
            wont.append("WhoScored: you paused it")
            return 0.0, False
        seconds, matches, names = 0.0, 0, 0                     # names: league seasons whose fixtures and results are read
        if self.auto._proc_alive():
            will.append("Let the WhoScored run that is under way carry on")
        for (code, season), targets in self.matchday.items():
            seconds += len(targets) * MATCH_SECONDS
            matches += len(targets)
            will.append(f"Read {_count(len(targets), 'match', 'matches')} of {named([(code, season)])} from WhoScored, just finished or at half time")
        if self.playing:
            wont.append("WhoScored: what is still missing waits until the matches being played have been read")
            return seconds, False
        left = self.auto.budget.left("whoscored")
        reading = self.auto._proc_key if self.auto._proc_alive() and self.auto._proc_kind == "backfill" else None
        failing = [key for key in self._ws_failing() if key != reading]
        if failing and left > 0:
            seconds += LIST_SECONDS * len(failing)
            will.append(f"Ask WhoScored once more for {named(failing)}, because the last try failed. If it answers, what is missing follows")
            brief.append("WhoScored, asked again")
        elif failing:
            wont.append(f"WhoScored: {named(failing)} wait{'s' if len(failing) == 1 else ''} for tomorrow, because the daily limit you set is used up")
        reads: dict[tuple[str, int], int] = {}
        for (code, season), (finished, _at) in self.backfill.items():       # also one it had nothing for at the last look: a person asks, so it looks again
            if (code, season) == reading or (code, season) in failing:
                continue                                        # the run under way is reading these; the others were named above
            row = self.plan.get((code, season), {})
            missing = row.get("events_left") or 0
            if left <= 0:
                wont.append(f"WhoScored: {_count(missing, 'match', 'matches')} of {named([(code, season)])} wait for tomorrow, because the daily limit you set is used up")
            elif not finished:
                seconds += LIST_SECONDS
                names += 1
                will.append(f"Read the fixtures and results of {named([(code, season)])} from WhoScored, then its matches")
            else:
                reads[(code, season)] = missing
        if reads:
            n = int(min(sum(reads.values()), left))
            seconds += n * MATCH_SECONDS
            matches += n
            what = f"Read {_count(n, 'missing match', 'missing matches')}"
            will.append(f"{what} of {named(reads)} from WhoScored" if len(reads) == 1 else f"{what} from WhoScored, one league season after the other: {named(reads)}")
        lists = [(code, self.season) for code, at in self.lists.items() if at <= self.now and (code, self.season) not in self.backfill and (code, self.season) not in failing]
        if lists and left <= 0:
            wont.append(f"WhoScored: the fixtures and results of {named(lists)} wait for tomorrow, because the daily limit you set is used up")
        elif lists:
            seconds += len(lists) * LIST_SECONDS
            names += len(lists)
            will.append(f"Read the fixtures and results of {named(lists)} from WhoScored")
        if matches:
            brief.append(f"{_count(matches, 'match', 'matches')} from WhoScored")
        if names:
            brief.append(f"{'fixtures and results' if matches else 'WhoScored fixtures and results'} of {_count(names, 'league')}")
        return seconds, bool(matches or names or (failing and left > 0))

    def all(self) -> dict:
        return {
            "leagues": [{"league": code, "name": league.name, "season": self.season, "label": season_label(self.season),
                         "understat": self.understat(code), "whoscored": self.whoscored(code), "sofascore": self.sofascore(code)} for code, league in LEAGUES.items()],
            "doing": self.auto.doing(), "next": self.next(), "got": self.got(), "held": self.held,
            "stuck": self.stuck(), "update": self.update(),
        }


def agenda(auto: AutoSync, *, plan: list[dict] | None = None, running: dict | None = None) -> dict:
    """The whole of it (see the top of this module). ``plan`` and ``running`` are ``auto.plan()`` and ``auto.running_state()`` when the caller has them."""
    return _Agenda(auto, plan, running).all()
