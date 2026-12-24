// The words the Data page puts around what the server says about each source (see app/sync/agenda.py): moments, states and durations.
import { plural } from "./format.js";

const DAY = 86400;

/** "06:41" today, "Sat 19:45" within a week either way, "11 Oct" beyond (with the year when it is another one), in the reader's own time zone. */
export function momentText(ts, now = Date.now() / 1000) {
  if (ts == null) return "";
  const d = new Date(ts * 1000), today = new Date(now * 1000);
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === today.toDateString()) return time;
  if (Math.abs(ts - now) < 6 * DAY) return `${d.toLocaleDateString("en-GB", { weekday: "short" })} ${time}`;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(d.getFullYear() === today.getFullYear() ? {} : { year: "numeric" }) });
}

/** ", 01:26 (in 6 min)", ", Sat 21:30", ", any moment now": when something will happen, as the end of a sentence. */
function soon(ts, now) {
  const s = ts - now;
  if (s < 90) return ", any moment now";
  return `, ${momentText(ts, now)}${s < 5400 ? ` (in ${Math.round(s / 60)} min)` : ""}`;
}

/** When a source is looked at again for a league, and what for; null when there is nothing to say. */
export function whenLine(cell, now = Date.now() / 1000) {
  const { state, at, why, after } = cell;
  if (state === "waiting") return at == null ? null : at - now < 90 ? "Asked again any moment now" : `Asked again at ${momentText(at, now)}`;
  if (state === "held") return `${why}${at == null ? "" : `. Looked at again at ${momentText(at, now)}`}`;
  if (state === "paused" || state === "unavailable") return why || null;
  if (after) return `Still to come: ${why}`;                   // one league season at a time, and another one is being read: no moment to promise
  if ((state === "due" || state === "ok") && why) return `Next: ${why}${at == null ? "" : soon(at, now)}`;
  return null;
}

const BADGES = {
  reading: { word: "Reading now", tone: "accent" },
  due: { word: "Up next", tone: "accent" },
  ok: { word: "Up to date", tone: "good" },
  waiting: { word: "No answer", tone: "warn" },
  held: { word: "On hold", tone: "outline" },
  paused: { word: "Paused", tone: "outline" },
  unavailable: { word: "Cannot run", tone: "warn" },
};

/** The word and colour of a state; none for a source that is off or has nothing for the league (the choice beside it says so already). */
export const badge = (cell) => BADGES[cell.state] || null;

/** The one state of a source over all its leagues, for the head of its column: what it is doing first, then what is in its way. */
export const sourceState = (agenda, source) => ["reading", "waiting", "unavailable", "paused", "held", "due", "ok"]
  .find((state) => agenda.leagues.some((r) => r[source].state === state)) || "off";

/** A league's own line under its choice: null when the head of the column has said it already (the same source fails, or is paused, for all). */
export function second(cell, overall, now = Date.now() / 1000) {
  if (cell.state === "reading") return { text: "Reading now", tone: "live" };
  if (["waiting", "paused", "unavailable"].includes(cell.state) && cell.state === overall) return null;
  const when = whenLine(cell, now);
  if (cell.state === "waiting") return { text: [cell.why?.replace(/\.$/, ""), when].filter(Boolean).join(". "), tone: "warn" };
  return when ? { text: when, tone: "muted" } : null;
}

/** When a source's next step is, as the start of a line: "06:41", "Any moment", or "After that" when it follows the run under way. */
export const stepTime = (step, now = Date.now() / 1000) => (step.at == null ? "After that" : step.at - now < 90 ? "Any moment" : momentText(step.at, now));

/** "about 40 seconds", "about 8 minutes"; null for nothing. */
export function readingTime(seconds) {
  if (!seconds) return null;
  if (seconds < 50) return `about ${Math.max(5, Math.round(seconds / 5) * 5)} seconds`;
  const m = Math.round(seconds / 60);
  return m < 90 ? `about ${plural(m, "minute")}` : `about ${Math.round(m / 60)} hours`;
}

/** The most previous seasons WhoScored can be read for (the last choice on the Data page). */
export const MOST_SEASONS_BACK = 3;

/**
 * What WhoScored can do for a page that has nothing to show, because Understat does not answer: "reading" it (every match), its "results" only,
 * an "offer" to switch it on for the league, or what is in the way: "stopped" (automatic updates are off), "paused", "unavailable" on this
 * computer, an "older" season than the ones it is read for, or one "beyond" any that can be chosen. "asking" until the server has said.
 */
export function standIn(auto, { league, season }) {
  const row = auto?.agenda?.leagues.find((r) => r.league === league);
  if (!row) return "asking";
  if (!auto.events.capability.available) return "unavailable";
  const { choice } = row.whoscored, ago = row.season - season;
  if (ago > MOST_SEASONS_BACK) return "beyond";
  if (ago > (choice === "results" ? 0 : auto.prefs.events.seasons_back)) return "older";
  if (choice === "off") return "offer";
  if (auto.events.control?.paused) return "paused";
  if (!auto.prefs.enabled) return "stopped";
  return choice === "full" ? "reading" : "results";
}

/** What a page that waits for WhoScored can expect. The updater reads one league season at a time, this season's before earlier ones. */
export function standInLine(auto, { league, season }) {
  const now = auto.agenda.doing.find((d) => d.source === "whoscored");
  const row = auto.agenda.leagues.find((r) => r.league === league);
  const first = !now ? "It starts within a minute." : now.league === league && now.season === season ? `${now.text}.` : `One league is read at a time, and this one comes after it: ${now.text}.`;
  return `${first} ${season < row.season ? "Newer seasons are read first, so this one can take hours to begin; the page opens by itself when its fixtures are in."
    : "Fixtures and results come first, a few minutes after it begins, and this page opens by itself."}`;
}
