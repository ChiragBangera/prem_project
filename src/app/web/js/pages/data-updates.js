// The top of the Data page, in one grid: a column per source and a row per question. First what each source is doing now, what comes next and
// what it last gave; then, league by league, what was asked for from it and where that stands. What is the same for a whole column is said once,
// at its head. Every fact comes from the server (app/sync/agenda.py), which is tested against what the updater really does.
import { html, useState } from "../lib/html.js";
import { api, invalidate } from "../lib/api.js";
import { cls, plural, relTime } from "../lib/format.js";
import { MOST_SEASONS_BACK, badge, momentText, readingTime, second, sourceState, stepTime } from "../lib/agenda.js";
import { Badge, Button, Card, Notice, Select, Switch } from "../ui/common.js";
import { Progress } from "./data-tools.js";

const nowSec = () => Date.now() / 1000;
const SOURCES = [
  { key: "understat", name: "Understat", gives: "Tables, shots and xG" },
  { key: "whoscored", name: "WhoScored", gives: "Results, line-ups and every action" },
  { key: "sofascore", name: "Sofascore", gives: "Distance, sprints and top speed" },
];
const UNDERSTAT_OPTIONS = [{ value: "on", label: "Keep up to date" }, { value: "off", label: "Off" }];
const WHOSCORED_OPTIONS = [{ value: "full", label: "Every match" }, { value: "results", label: "Results only" }, { value: "off", label: "Off" }];
const SOFASCORE_OPTIONS = [{ value: "20", label: "20 matches a week" }, { value: "every", label: "Every match this season" }];
const seasonOptions = (counts) => counts.map((n) => ({ value: String(n), label: n === 0 ? "This season only" : n === 1 ? "This and last season" : `This and ${n} earlier seasons` }));
const upper = (text) => (text ? text[0].toUpperCase() + text.slice(1) : text);
const names = (agenda, codes) => {
  const all = codes.map((c) => agenda.leagues.find((r) => r.league === c)?.name || c);
  return all.length > 1 ? `${all.slice(0, -1).join(", ")} and ${all[all.length - 1]}` : all.join("");
};

/** Saves a change to the updater's preferences and shows it at once. */
export function useSave(reload) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const run = async (fn) => {
    setBusy(true); setError(null);
    try { const r = await fn(); invalidate("/api/data"); reload(); return r; } catch (e) { setError(e); return null; } finally { setBusy(false); }
  };
  return { busy, error, run, save: (patch) => run(() => api.put("/api/data/auto", patch)) };
}

// ------------------------------------------------------------------ above the grid

/** What the button does, in a line; opened, everything it will read and everything it leaves alone. */
function UpdatePlan({ update }) {
  const time = readingTime(update.seconds);
  const list = (rows) => html`<ul>${rows.map((t) => html`<li key=${t}>${t}</li>`)}</ul>`;
  return html`<details class="upd-plan small">
    <summary><span><b>Update now reads</b> ${update.brief.length ? update.brief.join("; ") : "nothing new: all of it is up to date or being read"}${time && update.brief.length ? html` <span class="muted">(${time})</span>` : null}</span></summary>
    <div class="upd-plan-lists">
      <section><h3 class="label">It will</h3>${update.will.length ? list(update.will) : html`<p class="secondary">Look, and find nothing to read.</p>`}</section>
      ${update.wont.length ? html`<section><h3 class="label">It leaves alone</h3>${list(update.wont)}</section>` : null}
    </div>
  </details>`;
}

/** The last "Fetch league seasons now" of this session, with what came of it: it used to be forgotten when the page was left. */
function LastRequest({ job }) {
  if (!job) return null;
  const word = job.state === "running" ? `${job.done + job.failed} of ${job.total}` : job.failed ? (job.done ? "Partly fetched" : "Not fetched") : "Fetched";
  return html`<div class="upd-request small">
    <div class="row wrap" style=${{ gap: "8px" }}><b>You asked for ${job.label}</b><${Badge} tone=${job.state === "running" ? "accent" : job.failed ? "warn" : "good"}>${word}</${Badge}><span class="muted">${relTime(nowSec() - job.started)}</span></div>
    ${job.log.slice(-6).map((t, i) => html`<p class="secondary" key=${i}>${t}</p>`)}
  </div>`;
}

/** What is in the way, and the one press that helps. A source that is down and the leagues that stand still for it are one matter, not two. */
function Problems({ auto, busy, save }) {
  const agenda = auto.agenda, ev = auto.events;
  if (agenda.held) return null;
  const down = Object.entries(auto.failures || {}).find(([k]) => !k.startsWith("events:") && k !== "running")?.[1];
  const covered = agenda.leagues.some((r) => ["full", "results"].includes(r.whoscored.choice));
  const parked = (auto.plan || []).reduce((n, r) => n + (r.events_parked || 0), 0);
  const stuck = agenda.stuck;
  const still = stuck ? html`<b>${names(agenda, stuck.leagues)}: no new results since ${momentText(stuck.since)}</b>, because WhoScored is off for ${stuck.leagues.length > 1 ? "them" : "it"}.` : null;
  return html`
    ${down || stuck ? html`<${Notice} tone="warn" icon="alert"><div class="upd-problem"><p>${down ? html`<b>${down.error}</b> No new xG until it answers; what it gave earlier is kept.${" "}` : null}${still}</p>
      ${stuck ? html`<${Button} size="sm" disabled=${busy} title="Their fixtures and results, twice a day; no match is read" onClick=${() => save({ events: { choice: Object.fromEntries(stuck.leagues.map((c) => [c, "results"])) } })}>Get ${stuck.leagues.length > 1 ? "their" : "its"} results from WhoScored</${Button}>` : null}</div></${Notice}>` : null}
    ${!ev.capability.available && covered ? html`<${Notice} tone="warn" icon="alert"><b>WhoScored cannot be read on this computer.</b> ${ev.capability.reason} ${ev.capability.hint || ""}</${Notice}>` : null}
    ${parked ? html`<${Notice} icon="alert"><b>${plural(parked, "match", "matches")} could not be read.</b> Read ${parked > 1 ? "them" : "it"} again or leave ${parked > 1 ? "them" : "it"} out under “Event data: needs your eye” below.</${Notice}>` : null}`;
}

// ------------------------------------------------------------------ the grid

/** One row of the top part: the same question to every source. */
function StatusRow({ label, cell }) {
  return html`<tr><th scope="row">${label}</th>${SOURCES.map((s) => { const said = cell(s.key); return html`<td key=${s.key} data-source=${s.name} class=${cls("small", !said && "is-empty")}>${said || html`<span class="muted" aria-label="Nothing">–</span>`}</td>`; })}</tr>`;
}

function Status({ agenda }) {
  const now = nowSec();
  return html`<tbody class="grid-status">
    <${StatusRow} label="Now" cell=${(k) => { const d = agenda.doing.find((x) => x.source === k); return d ? html`<span class="upd-live"><i aria-hidden="true"></i>${upper(d.what)}</span>` : null; }} />
    <${StatusRow} label="Next" cell=${(k) => { const step = agenda.next[k]; return step ? html`<b class="num">${stepTime(step, now)}</b> <span class="secondary">${step.why}</span>` : null; }} />
    <${StatusRow} label="Last received" cell=${(k) => { const got = agenda.got[k]; return got ? html`<b class="num">${relTime(now - got.at)}</b> <span class="secondary">${got.what}</span>` : null; }} />
  </tbody>`;
}

/** What was asked for from a source for a league, how far that is, and a second line only when there is more to say. */
function Cell({ source, cell, control, still, overall }) {
  // Sofascore's few matches a week are read for both its leagues together: which one is at hand is not known, so the head alone says it reads
  const more = still ? { text: still, tone: "warn" } : source === "sofascore" && cell.state === "reading" ? null : second(cell, overall);
  const far = (source === "sofascore" || cell.choice === "full") && cell.of > 0;
  return html`<td data-source=${SOURCES.find((s) => s.key === source).name} class=${cls("small", cell.state === "none" && "is-none", cell.state === "off" && "is-off")}>
    <div class="choice-top">${control}${far ? html`<span class="choice-far"><${Progress} done=${cell.have} total=${cell.of} tone=${cell.have >= cell.of ? "done" : ""} /><span class="num">${cell.have.toLocaleString("en-GB")} of ${cell.of.toLocaleString("en-GB")}</span></span>` : cell.text ? html`<span>${cell.text}</span>` : null}</div>
    ${more ? html`<p class=${cls("xsmall", more.tone === "live" ? "upd-live" : more.tone === "warn" ? "choice-why" : "muted")}>${more.tone === "live" ? html`<i aria-hidden="true"></i>` : null}${upper(more.text)}</p>` : null}
  </td>`;
}

/** The head of a column: the source, what it gives, its state over all leagues, and for WhoScored the brake and, while it waits, a way not to. */
function Head({ source, agenda, auto, busy, run, runNow }) {
  const overall = sourceState(agenda, source.key);
  // Sofascore's matches come a few at a time and seldom all: "up to date" would promise more than there is
  const b = source.key === "sofascore" && overall === "ok" ? { word: "On", tone: "good" } : badge({ state: overall }) || { word: "Off", tone: "outline" };
  const paused = Boolean(auto.events.control?.paused);
  const brake = source.key === "whoscored" && overall !== "off" && overall !== "unavailable" && !agenda.held;
  const waits = brake && agenda.update.whoscored && ["waiting", "held"].includes(overall);   // only when a press does read something
  return html`<th scope="col">
    <span class="grid-source"><b>${source.name}</b><${Badge} tone=${b.tone}>${b.word}</${Badge}>
      ${brake ? html`<span class="grid-does">${waits ? html`<${Button} size="sm" icon="refresh" disabled=${busy || !agenda.update.possible} title="Ask WhoScored again now. Whatever else is due is read too, as with Update now" onClick=${runNow}>Try now</${Button}>` : null}
        <${Button} size="sm" kind=${paused ? undefined : "quiet"} icon=${paused ? "play" : "pause"} disabled=${busy} title=${paused ? "Read on from where it stopped" : "Stop after the match in hand; nothing is read until you resume"}
        onClick=${() => run(() => api.post("/api/events/pause", { paused: !paused }))}>${paused ? "Resume" : "Pause"}</${Button}></span>` : null}</span>
    <span class="xsmall muted">${source.gives}</span>
  </th>`;
}

export function Updates({ status, reload }) {
  const auto = status.auto, agenda = auto.agenda, prefs = auto.prefs, running = auto.running_data;
  const { busy, error, run, save } = useSave(reload);
  const [asked, setAsked] = useState(null);
  const runNow = async () => { if (await run(() => api.post("/api/data/auto/run"))) setAsked(nowSec()); };
  const setUnderstat = (league, v) => save({ leagues: agenda.leagues.map((r) => r.league).filter((c) => (c === league ? v === "on" : prefs.leagues.includes(c))) });
  const setWhoscored = (league, v) => save({ events: { choice: { [league]: v } } });
  const overall = Object.fromEntries(SOURCES.map((s) => [s.key, sourceState(agenda, s.key)]));
  return html`<${Card} flush title="Updates" sub="Prem Lab reads only what you choose here, while it is open."
    actions=${auto.auto ? html`<div class="row wrap" style=${{ gap: "14px" }}>
      <${Switch} checked=${Boolean(prefs.enabled)} onChange=${(v) => save({ enabled: v })}>Automatic updates</${Switch}>
      <${Button} kind="primary" icon="refresh" disabled=${busy || !agenda.update.possible} title=${agenda.update.why || "Read everything that is due now, instead of at its own moment"} onClick=${runNow}>Update now</${Button}></div>` : null}>
    <div class="upd-top">
      ${agenda.held ? html`<${Notice} icon="pause"><b>${agenda.held}.</b> What is stored stays, and pages keep working from it.</${Notice}>` : html`<${UpdatePlan} update=${agenda.update} />`}
      ${error ? html`<${Notice} tone="crit" icon="alert">${error.message}</${Notice}>` : null}
      ${asked && nowSec() - asked < 120 ? html`<p class="small" role="status">Asked for at ${momentText(asked)}. The rows Now and Last received follow it.</p>` : null}
      <${Problems} auto=${auto} busy=${busy} save=${save} />
      <${LastRequest} job=${status.jobs?.[0]} />
    </div>
    <table class=${cls("choices", busy && "is-busy")}>
      <caption class="sr-only">For each source: what it is doing, what was asked for from it for each league, and where that stands</caption>
      <thead><tr><td></td>${SOURCES.map((s) => html`<${Head} key=${s.key} source=${s} agenda=${agenda} auto=${auto} busy=${busy} run=${run} runNow=${runNow} />`)}</tr></thead>
      <${Status} agenda=${agenda} />
      <tbody>
        <tr class="grid-group"><th scope="rowgroup" colspan="4">What you asked for <span class="muted">in ${agenda.leagues[0]?.label}</span></th></tr>
        ${agenda.leagues.map((r) => html`<tr key=${r.league}>
          <th scope="row">${r.name}</th>
          <${Cell} source="understat" cell=${r.understat} overall=${overall.understat} still=${agenda.stuck?.leagues.includes(r.league) ? `None since ${momentText(agenda.stuck.since)}` : null}
            control=${html`<${Select} compact label=${`Understat for ${r.name}`} value=${r.understat.choice} options=${UNDERSTAT_OPTIONS} onChange=${(v) => setUnderstat(r.league, v)} />`} />
          <${Cell} source="whoscored" cell=${r.whoscored} overall=${overall.whoscored} control=${html`<${Select} compact label=${`WhoScored for ${r.name}`} value=${r.whoscored.choice} options=${WHOSCORED_OPTIONS} onChange=${(v) => setWhoscored(r.league, v)} />`} />
          <${Cell} source="sofascore" cell=${r.sofascore} overall=${overall.sofascore} />
        </tr>`)}
      </tbody>
      <tfoot><tr>
        <th scope="row">All leagues</th>
        <td data-source="Understat" class="small"><${Select} compact label="Understat seasons" value=${String(prefs.seasons_back)} options=${seasonOptions([0, 1, 2, 3, 4])} onChange=${(v) => save({ seasons_back: Number(v) })} />
          <p class="xsmall muted">Fetch older ones by hand under Storage and tools.</p></td>
        <td data-source="WhoScored" class="small"><${Select} compact label="WhoScored seasons" value=${String(prefs.events.seasons_back)} options=${seasonOptions([0, 1, 2, MOST_SEASONS_BACK])} onChange=${(v) => save({ events: { seasons_back: Number(v) } })} />
          <p class="xsmall muted">For “Every match”. “Results only” is this season's. For personal use: the site's terms may not allow reading it.</p></td>
        <td data-source="Sofascore" class="small"><${Switch} checked=${Boolean(running?.enabled)} onChange=${(v) => save({ running: { enabled: v } })}>Read running data</${Switch}>
          ${running?.enabled ? html`<${Select} compact label="How many Sofascore matches" value=${prefs.running.every ? "every" : "20"} options=${SOFASCORE_OPTIONS} onChange=${(v) => save({ running: { every: v === "every" } })} />` : null}
          <p class="xsmall muted">${!running?.enabled ? "20 matches a week, newest first. Needs Sofascore's consent."
            : prefs.running.every ? "Newest first, a few an hour. Only if Sofascore agreed to every match."
            : `${running.reads_week} of ${running.weekly_limit} matches read this week, newest first. Needs Sofascore's consent.`}</p></td>
      </tr></tfoot>
    </table>
  </${Card}>`;
}
