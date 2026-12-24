import test from "node:test";
import assert from "node:assert/strict";
import { badge, momentText, readingTime, second, sourceState, standIn, standInLine, stepTime, whenLine } from "../../src/app/web/js/lib/agenda.js";

const at = (text) => new Date(text).getTime() / 1000;
const now = at("2026-12-24T01:20:00");

test("a moment is a time today, a weekday this week, and a date beyond", () => {
  assert.equal(momentText(at("2026-12-24T06:41:00"), now), "06:41");
  assert.equal(momentText(at("2026-12-26T19:45:00"), now), "Sat 19:45");
  assert.equal(momentText(at("2026-10-11T15:00:00"), now), "11 Oct");
  assert.equal(momentText(at("2025-10-11T15:00:00"), now), "11 Oct 2025");
  assert.equal(momentText(null, now), "");
});

test("a cell says when its source is looked at again, and why", () => {
  assert.equal(whenLine({ state: "waiting", at: at("2026-12-24T06:41:00"), why: "Understat is down" }, now), "Asked again at 06:41");
  assert.equal(whenLine({ state: "ok", at: at("2026-12-26T21:30:00"), why: "full time of Aston Villa v Leeds" }, now), "Next: full time of Aston Villa v Leeds, Sat 21:30");
  assert.equal(whenLine({ state: "due", at: at("2026-12-24T01:26:00"), why: "the missing matches" }, now), "Next: the missing matches, 01:26 (in 6 min)");
  assert.equal(whenLine({ state: "due", at: now - 5, why: "the missing matches" }, now), "Next: the missing matches, any moment now");
  assert.equal(whenLine({ state: "held", at: at("2026-12-24T04:06:00"), why: "The daily limit you set is used up" }, now), "The daily limit you set is used up. Looked at again at 04:06");
  assert.equal(whenLine({ state: "paused", at: null, why: "You paused WhoScored" }, now), "You paused WhoScored");
  assert.equal(whenLine({ state: "due", at: null, why: "the missing matches", after: "Serie A 2026/27" }, now), "Still to come: the missing matches");
  assert.equal(whenLine({ state: "off", at: null, why: null }, now), null);
  assert.equal(whenLine({ state: "reading", at: null, why: null }, now), null);
});

test("every state has words of its own, and a choice of nothing needs none", () => {
  const states = ["reading", "due", "ok", "waiting", "held", "paused", "unavailable"];
  const words = states.map((state) => badge({ state, choice: "full" }).word);
  assert.equal(new Set(words).size, states.length);
  assert.equal(badge({ state: "off", choice: "off" }), null);
  assert.equal(badge({ state: "none", choice: "none" }), null);
});

test("how long the reading takes", () => {
  assert.equal(readingTime(0), null);
  assert.equal(readingTime(12), "about 10 seconds");
  assert.equal(readingTime(239), "about 4 minutes");
  assert.equal(readingTime(4 * 3600), "about 4 hours");
});

const world = ({ choice = "full", enabled = true, paused = false, back = 0, available = true } = {}) => ({
  prefs: { enabled, events: { seasons_back: back } },
  events: { capability: { available }, control: { paused } },
  agenda: { leagues: [{ league: "La_liga", season: 2026, whoscored: { choice } }] },
});
const page = { league: "La_liga", season: 2026 };

test("a page without data says WhoScored is reading only when it is, for that league and that season", () => {
  assert.equal(standIn(null, page), "asking");
  assert.equal(standIn(world(), page), "reading");
  assert.equal(standIn(world({ choice: "results" }), page), "results");
  assert.equal(standIn(world({ choice: "off" }), page), "offer");
  assert.equal(standIn(world({ enabled: false }), page), "stopped");
  assert.equal(standIn(world({ paused: true }), page), "paused");
  assert.equal(standIn(world({ available: false }), page), "unavailable");
});

test("a season WhoScored is not read for is not promised, whatever is chosen for the league", () => {
  const old = { league: "La_liga", season: 2024 };
  assert.equal(standIn(world({ back: 3 }), { league: "La_liga", season: 2022 }), "beyond");      // no choice on the page reaches that far
  assert.equal(standIn(world(), old), "older");
  assert.equal(standIn(world({ choice: "off" }), old), "older");
  assert.equal(standIn(world({ back: 2 }), old), "reading");
  assert.equal(standIn(world({ choice: "results", back: 2 }), old), "older");          // results only is this season's
  assert.equal(standIn(world({ choice: "off", back: 2 }), old), "offer");
});

test("a page that waits for WhoScored says whether its own league is being read, or comes later", () => {
  const reading = (doing) => ({ agenda: { ...world().agenda, doing: doing ? [{ source: "whoscored", ...doing }] : [] } });
  assert.match(standInLine(reading(null), page), /^It starts within a minute\. Fixtures and results come first/);
  assert.match(standInLine(reading({ league: "La_liga", season: 2026, text: "Reading La Liga" }), page), /^Reading La Liga\. Fixtures/);
  assert.match(standInLine(reading({ league: "Serie_A", season: 2025, text: "Reading Serie A" }), page), /^One league is read at a time, and this one comes after it: Reading Serie A\./);
  assert.match(standInLine(reading(null), { league: "La_liga", season: 2024 }), /Newer seasons are read first/);
});

const leagues = (...states) => ({ held: null, leagues: states.map((state) => ({ whoscored: { state } })) });

test("a source has one state over all its leagues: what it is doing comes first, then what is in its way", () => {
  assert.equal(sourceState(leagues("due", "off", "reading"), "whoscored"), "reading");
  assert.equal(sourceState(leagues("ok", "waiting", "off"), "whoscored"), "waiting");
  assert.equal(sourceState(leagues("ok", "due"), "whoscored"), "due");
  assert.equal(sourceState(leagues("ok", "held"), "whoscored"), "held");
  assert.equal(sourceState(leagues("ok", "off", "none"), "whoscored"), "ok");
  assert.equal(sourceState(leagues("off", "none"), "whoscored"), "off");
  assert.equal(sourceState(leagues("paused", "off"), "whoscored"), "paused");
});

test("a league's second line says only what the head of its column does not", () => {
  const missing = { state: "due", at: null, why: "the missing matches of 2024/25", after: "Serie A 2026/27" };
  assert.deepEqual(second({ state: "reading" }, "reading", now), { text: "Reading now", tone: "live" });
  assert.deepEqual(second(missing, "reading", now), { text: "Still to come: the missing matches of 2024/25", tone: "muted" });
  assert.equal(second({ state: "waiting", at: now + 3600, why: "Understat is down" }, "waiting", now), null);           // every league waits for the same answer
  assert.deepEqual(second({ state: "waiting", at: at("2026-12-24T06:41:00"), why: "The browser stopped" }, "reading", now), { text: "The browser stopped. Asked again at 06:41", tone: "warn" });
  assert.equal(second({ state: "paused", why: "You paused WhoScored" }, "paused", now), null);
  assert.equal(second({ state: "unavailable", why: "No browser" }, "unavailable", now), null);
  assert.deepEqual(second({ state: "held", at: null, why: "WhoScored had none of the missing matches at the last look" }, "held", now), { text: "WhoScored had none of the missing matches at the last look", tone: "muted" });
  assert.equal(second({ state: "off" }, "ok", now), null);
});

test("the next step starts with when it is", () => {
  assert.equal(stepTime({ at: at("2026-12-24T06:41:00"), why: "asked again" }, now), "06:41");
  assert.equal(stepTime({ at: now + 20, why: "the missing matches" }, now), "Any moment");
  assert.equal(stepTime({ at: null, why: "the missing matches of Ligue 1 2026/27" }, now), "After that");
});
