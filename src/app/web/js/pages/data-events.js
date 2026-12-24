// Steering what the updater fetches: today's limits and what is left of them, the plan for every league season, pause and stop for the
// event fetcher, and the review of what it could not place or read (linked by hand, retried or skipped here).
import { html, useState } from "../lib/html.js";
import { api, invalidate, useApi } from "../lib/api.js";
import { leagueName } from "../lib/scope.js";
import { plural, seasonLabel } from "../lib/format.js";
import { Async, Badge, Button, Card, Notice, Select } from "../ui/common.js";
import { DataTable } from "../ui/table.js";
import { Progress } from "./data-tools.js";

const UNDERSTAT_LIMITS = [100, 300, 600, 1000, 2000];
const WHOSCORED_LIMITS = [20, 40, 80, 150, 300];
const nowSec = () => Date.now() / 1000;

/** How long is left: "about 40 min", "about 3 h"; days only where someone has set a daily limit. */
const timeText = (seconds, days) => (days != null && days > 1 ? `about ${days} days` : seconds < 90 ? "a minute" : seconds < 5400 ? `about ${Math.round(seconds / 60)} min` : `about ${Math.round(seconds / 3600)} h`);

function useAction(reload) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const run = async (fn) => {
    setBusy(true); setError(null);
    try { await fn(); invalidate("/api/data"); invalidate("/api/events"); reload?.(); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  return { busy, error, run };
}

function Usage({ label, used, limit }) {
  return html`<div class="stack" style=${{ "--gap": "4px" }}>
    <div class="row between xsmall"><span>${label}</span><span class="num muted">${limit == null ? `${used.toLocaleString("en-GB")} read today` : `${used} of ${limit} today`}</span></div>
    ${limit == null ? null : html`<${Progress} done=${used} total=${Math.max(limit, 1)} tone=${used >= limit ? "warn" : undefined} />`}
  </div>`;
}

/** What the event fetcher is doing, in a few words. */
function fetcherState(auto) {
  const ev = auto.events, budget = auto.budget;
  if (ev.control?.paused) return { text: "Paused: nothing is fetched until you resume.", tone: "warn" };
  if (ev.process) return { text: ev.process_kind === "matchday" ? `Reading ${ev.process} matches that have just reached half time or full time.` : `Fetching ${ev.process} now.`, tone: "accent" };
  if (ev.retry?.length) return { text: `${plural(ev.retry.length, "match", "matches")} you asked for will be read next.`, tone: "accent" };
  if (budget.whoscored.left != null && budget.whoscored.left <= 0) return { text: "The daily limit you set is reached: it carries on tomorrow. Matches played today are still read at full time.", tone: "outline" };
  if (ev.rest_until > nowSec()) return { text: `Between two runs: the next one starts within a minute.`, tone: "outline" };
  return { text: "Waiting for the next check.", tone: "outline" };
}

export function FetchControls({ auto, reload }) {
  const { busy, error, run } = useAction(reload);
  const limits = auto.prefs.limits, budget = auto.budget;
  const setLimit = (source, value) => run(() => api.put("/api/data/auto", { limits: { [source]: value === "none" ? null : Number(value) } }));
  const eventsOn = Boolean(auto.events.enabled);
  const state = fetcherState(auto);
  const options = (list, current) => [{ value: "none", label: "No daily limit" }, ...[...new Set([...list, ...(current == null ? [] : [current])])].sort((a, b) => a - b).map((n) => ({ value: String(n), label: `${n.toLocaleString("en-GB")} a day` }))];
  const chosen = (v) => (v == null ? "none" : String(v));
  const md = budget.matchday;
  const today = auto.today || { matches: 0, favourites: 0 };
  return html`<${Card} title="Fetching: how much and how fast"
    sub="There is no daily limit: whatever is missing is fetched until nothing is. What the updater does keep is the pace, one page at a time with a pause after each, because that is what keeps the sites answering. The numbers count pages read since midnight.">
    <div class="stack" style=${{ "--gap": "16px" }}>
      <div class="fetch-limits">
        <div class="stack" style=${{ "--gap": "8px" }}>
          <${Usage} label="Understat match pages" used=${budget.understat.used} limit=${budget.understat.limit} />
          <label class="row" style=${{ gap: "8px" }}>
            <${Select} compact label="Understat match pages per day" value=${chosen(limits.understat)} options=${options(UNDERSTAT_LIMITS, limits.understat)} onChange=${(v) => setLimit("understat", v)} />
            <span class="xsmall muted">one every 1.5 s</span></label>
          <span class="xsmall muted">One page per finished match: its scorers, shots and xG.</span>
        </div>
        <div class="stack" style=${{ "--gap": "8px" }}>
          <${Usage} label="WhoScored matches, catching up" used=${budget.whoscored.used} limit=${budget.whoscored.limit} />
          <label class="row" style=${{ gap: "8px" }}>
            <${Select} compact label="WhoScored matches caught up per day" value=${chosen(limits.whoscored)} options=${options(WHOSCORED_LIMITS, limits.whoscored)} onChange=${(v) => setLimit("whoscored", v)} />
            <span class="xsmall muted">one about every 25 s</span></label>
          <span class="xsmall muted">Finished matches that are not stored yet, one after the other until none is missing. It makes way for matches that have just ended.</span>
        </div>
        ${md ? html`<div class="stack" style=${{ "--gap": "8px" }}>
          <${Usage} label="WhoScored on matchday" used=${md.used} limit=${null} />
          <span class="xsmall muted">${today.matches ? `${plural(today.matches, "match", "matches")} today in your event leagues.` : "No match today in your event leagues."} Each is read at its 90th minute and every three minutes until WhoScored says full time; the ones you follow at half time too. These go first.</span>
        </div>` : null}
      </div>
      ${eventsOn ? html`<div class="row between wrap fetch-state" style=${{ gap: "10px" }}>
        <span class="row" style=${{ gap: "8px" }}><${Badge} tone=${state.tone}>${auto.events.control?.paused ? "Paused" : auto.events.process ? "Running" : "Idle"}</${Badge}><span class="small">${state.text}</span></span>
        <span class="row" style=${{ gap: "8px" }}>
          ${auto.events.control?.paused
            ? html`<${Button} size="sm" icon="play" disabled=${busy} onClick=${() => run(() => api.post("/api/events/pause", { paused: false }))}>Resume</${Button}>`
            : html`<${Button} size="sm" icon="pause" disabled=${busy} onClick=${() => run(() => api.post("/api/events/pause", { paused: true }))} title="Stop now and start nothing until you resume">Pause</${Button}>`}
          ${auto.events.process ? html`<${Button} size="sm" kind="quiet" disabled=${busy} onClick=${() => run(() => api.post("/api/events/stop"))} title="End this run at its next match; the next one starts as usual">Stop this run</${Button}>` : null}
        </span>
      </div>
      <p class="xsmall muted">Stopping is always safe: the fetcher finishes the match in hand, keeps everything it read, and carries on from there next time.</p>` : null}
      ${error ? html`<${Notice} tone="crit" icon="alert">${error.message}</${Notice}>` : null}
    </div>
  </${Card}>`;
}

export function FetchPlan({ auto }) {
  const rows = auto.plan || [];
  if (!rows.length) return null;
  const events = rows.some((r) => r.events_played != null);
  const cols = [
    { key: "label", label: "League season", sortable: false, className: "strong" },
    { key: "pages_left", label: "Pages left", title: "Match pages (scorers, shots, positions) still to fetch from Understat", num: true, sortable: false, render: (r) => r.pages_left || "–" },
    { key: "pages_days", label: "Takes about", sortable: false, render: (r) => (r.pages_left ? timeText(r.pages_left * 1.7, r.pages_days) : html`<span class="muted">complete</span>`) },
    ...(events ? [
      { key: "events_stored", label: "Event matches stored", num: true, sortable: false, render: (r) => r.events_stored ?? "–" },
      { key: "events_parked", label: "For you", title: "Matches that could not be read and wait for your decision under Event data: needs your eye", num: true, sortable: false, render: (r) => r.events_parked || "–" },
      { key: "events_days", label: "Event backlog", sortable: false, render: (r) => (r.events_played == null ? "" : r.events_left ? html`${plural(r.events_left, "match", "matches")}, ${timeText(r.events_left * 26, r.events_days)}` : html`<span class="muted">No backlog on saved schedule</span>`) },
    ] : []),
  ];
  return html`<${Card} flush title="Fetch plan" sub="What is still to come for every league season the updater keeps, and roughly how long that takes. Matches waiting for you are in Needs your eye below.">
    <${DataTable} columns=${cols} rows=${rows} rowKey=${(r) => r.league + r.season} dense caption="Fetch plan" />
  </${Card}>`;
}

// ------------------------------------------------------------------ the review: what the matching could not place, and what could not be read

function CandidateLink({ item, kind, onLink, busy }) {
  const options = [{ value: "", label: kind === "players" ? "Choose a player…" : "Choose a fixture…" }, ...item.candidates.map((c) => ({
    value: String(c.id),
    label: kind === "players" ? `${c.name} · ${c.team} · ${c.minutes} min` : `${c.home} v ${c.away} ${c.hg ?? "?"}–${c.ag ?? "?"} · ${c.date}`,
  }))];
  const [pick, setPick] = useState("");
  const selected = item.candidates.some((c) => String(c.id) === pick) ? pick : "";
  return html`<div class="row wrap" style=${{ gap: "8px" }}>
    ${item.candidates.length ? html`<${Select} compact label=${`Understat ${kind === "players" ? "player" : "match"} for ${kind === "players" ? item.name : `${item.home} v ${item.away}`}`} value=${selected} options=${options} onChange=${setPick} />
      <${Button} size="sm" disabled=${busy || !selected} onClick=${() => onLink(kind, item[kind === "players" ? "ws" : "game"], Number(selected))}>Link</${Button}>`
      : html`<span class="small muted">${kind === "players" ? "No likely player at the same club." : "No fixture with the same home and away teams within three days."}</span>`}
    ${kind === "players" ? html`<${Button} size="sm" kind="quiet" disabled=${busy} onClick=${() => onLink("players", item.ws, 0)} title="He is not in Understat's data: stop listing him here">Not in Understat</${Button}>` : null}
  </div>`;
}

const conflictReasons = {
  venue: "Home and away are reversed on the saved Understat schedule.",
  score: "The saved final scores disagree.",
  linked: "The matching Understat fixture is already linked to another event record.",
  unconfirmed: "There is no confirmed result in both sources.",
  missing: "There is no matching fixture on the saved Understat schedule.",
};

function MatchSourceLine({ match, source, score }) {
  return html`<div><b>${match.home} v ${match.away}</b> <span class="xsmall muted">· ${score || "No score"} · ${match.date} (${source})</span></div>`;
}

function Review({ league, season, reloadAll }) {
  const q = useApi("/api/events/review", { league, season }, { staleMs: 0 });
  const { busy, error, run } = useAction(() => { q.reload(); reloadAll?.(); });
  const link = (kind, ws, us) => run(() => api.put("/api/events/link", { league, season, kind, ws, us }));
  const retry = (game) => run(() => api.post("/api/events/retry", { league, season, game }));
  const skip = (game, value) => run(() => api.post("/api/events/skip", { league, season, game, skip: value }));
  return html`<${Async} q=${q}>${(r) => {
    return html`<div class="stack review" style=${{ "--gap": "18px" }}>
      ${error ? html`<${Notice} tone="crit" icon="alert">${error.message}</${Notice}>` : null}
      ${r.available ? html`<div class="review-columns">
      <section class="review-panel" aria-label="Players needing review">
        <h3 class="h4">Players <span class="muted">(${r.players.length})</span></h3>
        ${r.pending_players ? html`<p class="small muted">${plural(r.pending_players, "player")} appeared only in matches awaiting Understat results.</p>` : null}
        ${r.players.length ? html`<p class="small secondary">Check names and clubs before linking a player.</p>` : html`<p class="small secondary">No player links to review.</p>`}
        ${r.players.map((p) => html`<div key=${p.ws} class="review-row">
          <div><b>${p.name}</b> <span class="xsmall muted">· ${p.clubs.join(" / ")} · ${p.minutes} min in the event data</span></div>
          <${CandidateLink} item=${p} kind="players" onLink=${link} busy=${busy} />
        </div>`)}
      </section>
      <section class="review-panel" aria-label="Matches needing review">
        <h3 class="h4">Matches <span class="muted">(${r.matches.length})</span></h3>
        ${r.pending_matches ? html`<p class="small muted">${plural(r.pending_matches, "match", "matches")} use a WhoScored score while Understat catches up.</p>` : null}
        ${r.matches.length ? html`<p class="small secondary">Check fixtures where the scores agree but the pairing is unclear.</p>` : html`<p class="small secondary">No fixture links to review.</p>`}
        ${r.matches.map((m) => html`<div key=${m.game} class="review-row">
          <${MatchSourceLine} match=${m} source="WhoScored" score=${m.score?.join("–")} />
          <${CandidateLink} item=${m} kind="matches" onLink=${link} busy=${busy} />
        </div>`)}
      </section>
      </div>` : html`<p class="small muted">An Understat snapshot is needed to compare sources for this season.</p>`}
      ${r.conflicts?.length ? html`<details class="review-panel">
        <summary class="small strong">Source discrepancies (${r.conflicts.length}) <span class="muted">· No action needed</span></summary>
        <p class="small secondary">These records are kept separate and checked again when either source updates.</p>
        ${r.conflicts.map((m) => html`<div key=${m.game} class="review-row">
          <div class="stack" style=${{ "--gap": "4px" }}>
            <${MatchSourceLine} match=${m} source="WhoScored" score=${m.score?.join("–")} />
            ${m.understat.map((f) => html`<${MatchSourceLine} key=${f.id} match=${f} source="Understat" score=${f.hg == null || f.ag == null ? null : `${f.hg}–${f.ag}`} />`)}
            <span class="small secondary">${conflictReasons[m.reason]}</span>
          </div>
        </div>`)}
      </details>` : null}
      ${r.failed.length ? html`<section class="stack" style=${{ "--gap": "8px" }}>
        <h3 class="h4">Matches that could not be read (${r.failed.length})</h3>
        <p class="xsmall muted">Each is tried again by itself up to three times, half a day apart; after that it waits for you. Retry reads it next, ahead of everything else.</p>
        ${r.failed.map((f) => html`<div key=${f.game} class="review-row">
          <div><b>${f.label || f.game}</b> <span class="xsmall muted">· ${f.date || ""} · ${plural(f.attempts, "attempt")}${f.skip ? " · skipped" : f.waiting ? " · waiting for you" : ""}</span>
            <div class="xsmall muted">${f.error}</div></div>
          <div class="row" style=${{ gap: "8px" }}>
            <${Button} size="sm" disabled=${busy} onClick=${() => retry(f.game)}>Retry now</${Button}>
            ${f.skip ? html`<${Button} size="sm" kind="quiet" disabled=${busy} onClick=${() => skip(f.game, false)}>Unskip</${Button}>`
              : html`<${Button} size="sm" kind="quiet" disabled=${busy} onClick=${() => skip(f.game, true)} title="Never try this match again">Skip</${Button}>`}
          </div>
        </div>`)}
      </section>` : null}
      ${r.manual.length ? html`<section class="stack" style=${{ "--gap": "8px" }}>
        <h3 class="h4">Your links (${r.manual.length})</h3>
        ${r.manual.map((m) => html`<div key=${m.kind + m.ws} class="review-row">
          <div><b>${m.ws_name}</b> <span class="xsmall muted">→ ${m.us ? m.us_name : "not in Understat (left out)"}</span></div>
          <${Button} size="sm" kind="quiet" disabled=${busy} onClick=${() => link(m.kind, m.ws, null)}>Undo</${Button}>
        </div>`)}
      </section>` : null}
    </div>`;
  }}</${Async}>`;
}

const needs = (e) => (e.unlinked_n || 0) + (e.matches_unlinked || 0) + (e.failed_n || 0);

/** How many players, fixtures and failed matches wait for a person, over all league seasons. */
export const reviewNeeds = (status) => (status.events || []).reduce((n, e) => n + needs(e), 0);

/** The review of one league season, the ones that need a look first. The page puts it in a card when something does, and folds it away when not. */
export function EventReview({ status, meta, reload }) {
  const items = (status.events || []).filter((e) => e.matches > 0 || e.failed_n > 0);
  const order = meta.meta.leagues.map((l) => l.code);
  const ordered = [...items].sort((a, b) => needs(b) - needs(a) || b.season - a.season || order.indexOf(a.league) - order.indexOf(b.league));
  const [selection, setPick] = useState("");
  if (!items.length) return null;
  const options = ordered.map((e) => ({ value: `${e.league}:${e.season}`, label: `${leagueName(meta.meta, e.league)} ${seasonLabel(e.season)}${needs(e) ? ` · ${needs(e)} to look at` : ""}${e.matches_conflicted ? ` · ${plural(e.matches_conflicted, "discrepancy", "discrepancies")}` : ""}` }));
  const pick = options.some((o) => o.value === selection) ? selection : options[0].value;
  const [league, season] = pick.split(":");
  return html`<div class="stack" style=${{ "--gap": "14px" }}>
    <div><${Select} compact label="League season" value=${pick} options=${options} onChange=${setPick} /></div>
    <${Review} key=${pick} league=${league} season=${Number(season)} reloadAll=${reload} />
  </div>`;
}
