// Data: what is stored on this computer, how it keeps itself up to date, what failed and when it will try again.
import { html, useState } from "../lib/html.js";
import { api, invalidate, useApi } from "../lib/api.js";
import { useMeta, leagueName } from "../lib/scope.js";
import { bytes, plural, relTime } from "../lib/format.js";
import { Icon } from "../lib/icons.js";
import { Async, Badge, Button, Card, Notice, PageHead, Select, toggleFavourite, useDocumentTitle } from "../ui/common.js";
import { favouritesStore, useStore } from "../lib/store.js";
import { DataTable } from "../ui/table.js";
import { Birthdates, CheckCard, Enrichment, Progress, SyncCard } from "./data-tools.js";
import { EventReview, FetchControls, FetchPlan, reviewNeeds } from "./data-events.js";
import { RunningCard } from "./data-running.js";
import { Updates } from "./data-updates.js";

const nowSec = () => Date.now() / 1000;

/** "in 12 min", "in 3 h", "now": for something that will happen. */
function until(ts) {
  const s = ts - nowSec();
  if (s <= 5) return "any moment now";
  if (s < 90) return "in under a minute";
  const m = s / 60;
  if (m < 90) return `in ${Math.round(m)} min`;
  return `in ${Math.round(m / 60)} h`;
}

/** What the last look found for a league season's table, in words: a table that was not due yet is not one that was read. */
const tableState = (r) => (r.state === "ok" ? (r.table ? ["Read", "good"] : ["Not due yet", "outline"]) : r.state === "failed" ? ["No answer", "warn"]
  : r.state === "waiting" ? ["Waiting to ask again", "warn"] : r.state === "not available" ? ["Not published yet", "outline"] : ["Not reached", "outline"]);

/** Right after an update that changed how matches are counted, every stored match is worked through again once. Until that is done the
 *  event numbers on other pages can be slow or missing: say so, with how far it is. */
function BootNotice({ boot }) {
  if (!boot || !["importing", "rebuilding"].includes(boot.stage)) return null;
  const far = boot.total ? ` ${Math.min(boot.done || 0, boot.total).toLocaleString("en-GB")} of ${boot.total.toLocaleString("en-GB")} done.` : "";
  return html`<${Notice} tone="warn" icon="clock"><b>Re-working the stored matches.</b> A newer version counts some things differently, so each stored match is gone through once. Nothing is downloaded.${far} Pages that use event data can be slow or incomplete until it finishes; this page refreshes by itself.</${Notice}>`;
}

/** The favourite teams, each removable here; a team page's star adds one. */
function Favourites() {
  const teams = useStore(favouritesStore, (s) => s.teams);
  return html`<div class="stack" style=${{ "--gap": "6px" }}>
    ${teams.length ? html`<div class="chipgroup">${teams.map((t) => html`<button type="button" key=${t.league + t.team} class="chip" aria-pressed="true"
      title=${`Remove ${t.team} from your favourites`} onClick=${() => toggleFavourite(t.league, t.team)}>${t.team} ×</button>`)}</div>` : null}
    <span class="xsmall muted">${teams.length ? "Your favourite teams, " : "No favourite teams yet: add one with the button on its team page. Followed are your favourite teams "}and any match you open while it is being played: their event data is read during the half-time break as well as at full time. Favourites are kept in the app's database, like the shortlist: restarts, updates and clearing the cache keep them.</span>
  </div>`;
}

const leagueNames = { EPL: "Premier League", La_liga: "La Liga", Bundesliga: "Bundesliga", Serie_A: "Serie A", Ligue_1: "Ligue 1" };

/** The demo world has no Understat or WhoScored to ask and no updater: it makes its own data, and says so instead of showing controls that do nothing. */
function DemoUpdates({ status }) {
  const working = (status.events || []).some((e) => e.status?.running);
  return html`<${Card} title="Automatic updates" sub="In the real app a background updater keeps everything current without anyone pressing a button.">
    <p class="small secondary">Demo mode: the demo world makes its own league data, match pages and event data${status.mode.demo_events ? ` in the background${working ? " (it is working on that right now: the table below fills up)" : ""}` : "; event data is switched off for this run (PREM_DEMO_EVENTS=0)"}, so there is nothing to fetch and no updater to run. Start the app without <code>--demo</code> to keep real data up to date by itself.</p>
  </${Card}>`;
}

function CycleCard({ auto }) {
  const last = auto.last;
  if (!last) return html`<${Card} title="Last look at Understat"><p class="muted small">Nothing yet. The first one starts shortly after the app does, and its result is kept here across restarts.</p></${Card}>`;
  const rows = Object.entries(last.leagues || {}).map(([key, v]) => ({ key, ...v }));
  // the table above already names each league season: under it the reason is said once ("Premier League 2026/27: reason" -> "reason")
  const tally = new Map();
  for (const e of last.errors || []) { const why = e.includes(": ") ? e.slice(e.indexOf(": ") + 2) : e; tally.set(why, (tally.get(why) || 0) + 1); }
  const reasons = [...tally];
  const cols = [
    { key: "key", label: "League season", sortable: false, className: "strong", render: (r) => { const [l, s] = r.key.split(":"); return `${leagueNames[l] || l} ${s}/${String(Number(s) + 1).slice(-2)}`; } },
    { key: "state", label: "League table", sortable: false, render: (r) => { const [word, tone] = tableState(r); return html`<${Badge} tone=${tone}>${word}</${Badge}>`; } },
    { key: "fetched", label: "Match pages read", num: true, sortable: false, render: (r) => r.fetched ?? "–" },
    { key: "remaining", label: "Still to read", num: true, sortable: false, render: (r) => r.remaining ?? "–" },
  ];
  return html`<${Card} flush title="Last look at Understat" sub=${`Finished ${relTime(nowSec() - last.finished)}${last.adopted ? ` · adopted ${last.adopted} event pages from the download cache` : ""}${last.rebuilt ? ` · rebuilt derived data for ${last.rebuilt} matches` : ""}`}>
    <${DataTable} columns=${cols} rows=${rows} rowKey=${(r) => r.key} dense caption="Last look at Understat" />
    ${last.errors?.length ? html`<div class="card-foot"><ul class="plain">${reasons.map(([why, n]) => html`<li key=${why}>${why}${n > 1 ? ` (${n} league seasons)` : ""}</li>`)}</ul></div>` : null}
  </${Card}>`;
}

/** "events:La_liga:2026" -> "La Liga 2026/27 (WhoScored)"; "EPL:2025" -> "Premier League 2025/26 (Understat)". */
function failureName(key) {
  if (key === "running") return "Running data (Sofascore)";
  const [first, ...rest] = key.split(":");
  const events = first === "events";
  const [league, season] = events ? rest : [first, rest[0]];
  const name = `${leagueNames[league] || league} ${season}/${String(Number(season) + 1).slice(-2)}`;
  return Number.isFinite(Number(season)) ? (`${name} (${events ? "WhoScored" : "Understat"})`) : key;
}

function Failures({ auto }) {
  const rows = Object.entries(auto.failures || {});
  if (!rows.length) return html`<${Card} title="Needs attention"><p class="small muted"><${Icon} name="check" size="sm" /> Nothing is failing. When a request fails it is kept (never lost), tried again after a growing delay (5 minutes, then 10, 20 … up to 6 hours), and shown here.</p></${Card}>`;
  // one source that is down fails every league the same way: say the reason once, with the leagues it holds up
  const groups = [];
  for (const [key, f] of rows) {
    const g = groups.find((x) => x.error === f.error);
    if (g) { g.names.push(failureName(key)); g.n = Math.max(g.n, f.n); g.next_try = Math.min(g.next_try, f.next_try); }
    else groups.push({ error: f.error, names: [failureName(key)], n: f.n, next_try: f.next_try });
  }
  return html`<${Card} title="Needs attention" sub="These are retried by themselves, with a growing delay, and never stop anything else.">
    <div class="stack" style=${{ "--gap": "12px" }}>${groups.map((g) => html`<div key=${g.error} class="stack" style=${{ "--gap": "2px" }}>
      <div class="row between top"><b>${g.names.join(", ")}</b><span class="xsmall muted" style=${{ flex: "none" }}>${plural(g.n, "failure")} · next try ${until(g.next_try)}</span></div>
      <span class="small" style=${{ color: "var(--crit-ink)" }}>${g.error}</span></div>`)}</div>
  </${Card}>`;
}

function Activity({ auto }) {
  const log = [...(auto.log || [])].reverse().slice(0, 14);
  return html`<${Card} title="Recent activity" sub="What the updater did and when.">
    ${log.length ? html`<div class="stack" style=${{ "--gap": "8px" }}>${log.map((e, i) => html`<div key=${i} class="row top" style=${{ gap: "10px" }}>
      <span class=${"tone " + (e.level === "warn" ? "warning" : e.level === "error" ? "negative" : "neutral")} style=${{ width: "22px", height: "22px", borderRadius: "7px", flex: "none" }}><${Icon} name=${e.level === "warn" || e.level === "error" ? "alert" : "check"} size="sm" /></span>
      <div class="stack" style=${{ "--gap": 0, minWidth: 0 }}><span class="small">${e.msg}</span><span class="xsmall muted">${relTime(nowSec() - e.t)}</span></div></div>`)}</div>`
      : html`<p class="small muted">Nothing yet this session.</p>`}
  </${Card}>`;
}

// ------------------------------------------------------------------ what is stored

/** "151 of 160" with its bar, on one line. */
function Far({ done, total, title }) {
  if (done == null || !total) return html`<span class="muted">–</span>`;
  return html`<span class="far" title=${title}><${Progress} done=${done} total=${total} tone=${done >= total ? "done" : ""} /><span class="num">${done.toLocaleString("en-GB")} of ${total.toLocaleString("en-GB")}</span></span>`;
}

/** Every league season on this computer, each source measured against the matches played by the fixture list: a league that nobody answers for
 *  has all the matches it knows of, and must still not look complete. */
function Coverage({ status, meta }) {
  const [season, setSeason] = useState("latest");
  const seasons = [...new Set(status.matrix.map((r) => r.season))].sort((a, b) => b - a);
  const order = meta.meta.leagues.map((l) => l.code);
  const events = new Map((status.events || []).map((e) => [`${e.league}:${e.season}`, e]));
  const rows = status.matrix.filter((r) => season === "all" || r.season === (season === "latest" ? seasons[0] : Number(season)))
    .sort((a, b) => order.indexOf(a.league) - order.indexOf(b.league) || b.season - a.season)
    .map((r) => ({ ...r, ev: events.get(`${r.league}:${r.season}`), of: r.over ?? r.finished }));
  const now = nowSec();
  const ago = (ts) => (ts ? relTime(now - ts) : html`<span class="muted">–</span>`);
  const demo = status.mode.demo;
  const cols = [
    { key: "league", label: "League season", sortable: false, className: "strong", render: (r) => html`${leagueName(meta.meta, r.league)} <span class="muted">${r.label}</span>${r.league_state == null ? html` <${Badge} tone=${r.finished == null ? "warn" : ""} title=${r.finished == null ? null : "Understat has not been read for this season: its fixtures and results are WhoScored's"}>${r.finished == null ? "Not fetched" : "From WhoScored"}</${Badge}>` : null}` },
    { key: "finished", label: "Results", sortable: false, title: "Results known from either source, of the matches played by the fixture list", render: (r) => html`<${Far} done=${r.finished} total=${r.of} />` },
    { key: "pages", label: demo ? "xG" : "xG (Understat)", sortable: false, title: "Match pages read: scorers, shots and xG", render: (r) => html`<${Far} done=${r.pages?.[0]} total=${r.of} />` },
    { key: "events", label: demo ? "Actions" : "Actions (WhoScored)", sortable: false, title: "Matches read in full: passes, duels, tackles, carries and pitch positions", render: (r) => (r.events ? html`<${Far} done=${r.events} total=${Math.max(r.of || 0, r.events)} />` : html`<span class="muted">–</span>`) },
    { key: "linked", label: "Players linked", num: true, sortable: false, title: "Players of the event data that are matched to Understat's", render: (r) => (r.ev?.linked == null ? html`<span class="muted">–</span>` : html`${r.ev.linked}${r.ev.unlinked_n ? html`<span class="warn-text"> · ${r.ev.unlinked_n} not</span>` : null}`) },
    ...(demo ? [] : [
      { key: "fetched", label: "Understat read", sortable: false, render: (r) => ago(r.fetched_at) },
      { key: "ws_read", label: "WhoScored read", sortable: false, render: (r) => ago(r.events ? r.ev?.status?.updated : null) },
    ]),
  ];
  return html`<${Card} flush title="What is on this computer" sub="Of the matches played so far, how many each source has given."
    actions=${seasons.length > 1 ? html`<${Select} compact label="Coverage season" value=${season}
      options=${[{ value: "latest", label: "Latest season" }, { value: "all", label: "All seasons" }, ...seasons.slice(1).map((s) => ({ value: String(s), label: `${s}/${String(s + 1).slice(-2)}` }))]} onChange=${setSeason} />` : null}>
    ${rows.length ? html`<${DataTable} columns=${cols} rows=${rows} rowKey=${(r) => r.league + r.season} dense caption="Coverage of stored data" maxHeight="520px" />` : html`<div class="card-body muted">No data for this selection.</div>`}
  </${Card}>`;
}

const KIND = {
  league: "League seasons (Understat)", match: "Match pages: shots, scorers (Understat)", team: "Team pages (Understat)", player: "Player pages (Understat)", fav: "Favourite positions", dob: "Birthdates (Wikidata)",
  roster: "Squad lists (ESPN)", sofa_run: "Running data (Sofascore)", ws_list: "Fixtures and results (WhoScored)", ws_raw: "Event data, raw (WhoScored)", ws_silver: "Event data, parsed", ws_gold: "Event counters", events: "Event data (older format)", kv: "Your data and settings",
};
const LAYERS = [
  { title: "Raw", keys: ["league", "match", "team", "player", "roster", "dob", "fav", "ws_list", "ws_raw", "sofa_run"], text: "Every response exactly as the source served it. Never edited, never fetched twice. This is what makes the rest rebuildable." },
  { title: "Parsed", keys: ["ws_silver"], text: "Event matches turned into compact tables of every action (type, player, pitch position, qualifiers). Maps and new measures read these." },
  { title: "Counters", keys: ["ws_gold"], text: "Per-match totals for every player and team. Season numbers are sums of these, and every metric is a formula over them." },
];

function Storage({ status, reload }) {
  const kinds = status.store.kinds;
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const reclaim = async () => {
    setBusy(true);
    try { setResult(await api.post("/api/data/reclaim")); invalidate("/api/data"); reload(); } catch (_) { setResult({ error: true }); } finally { setBusy(false); }
  };
  const layerOf = (keys) => keys.reduce((a, k) => ({ count: a.count + (kinds[k]?.count || 0), bytes: a.bytes + (kinds[k]?.bytes || 0) }), { count: 0, bytes: 0 });
  return html`<${Card} title="How it is stored" sub=${status.store.path}>
    <div class="stack" style=${{ "--gap": "14px" }}>
      <div class="layers">${LAYERS.map((l, i) => {
        const t = layerOf(l.keys);
        return html`<div class="layer" key=${l.title}><span class="eyebrow">${i + 1}. ${l.title}</span><b class="figure">${bytes(t.bytes)}</b><span class="xsmall muted">${t.count.toLocaleString("en-GB")} items</span><p class="xsmall">${l.text}</p></div>`;
      })}</div>
      <p class="xsmall muted">A new definition, metric or chart only ever re-reads what is already here: when the code that parses or counts changes, the layers above rebuild from the one below, offline.</p>
      <dl class="kv">${Object.entries(kinds).map(([k, v]) => html`<dt key=${k + "d"}>${KIND[k] || k}</dt><dd key=${k}>${v.count.toLocaleString("en-GB")} · ${bytes(v.bytes)}</dd>`)}</dl>
      ${status.reclaimable_bytes > 0 ? html`<div class="well stack" style=${{ "--gap": "8px" }}>
        <span class="small"><b>${bytes(status.reclaimable_bytes)}</b> of event pages are held twice: in the event fetcher's download cache and in the store.</span>
        <div class="row" style=${{ gap: "10px" }}><${Button} size="sm" icon="trash" disabled=${busy} onClick=${reclaim}>Free that space</${Button}>
          ${result && !result.error ? html`<span class="xsmall muted">Removed ${result.deleted} files (${bytes(result.bytes ?? 0)}).</span>` : result ? html`<span class="xsmall" style=${{ color: "var(--crit-ink)" }}>That did not work.</span>` : null}</div>
        <span class="xsmall muted">Only copies the store already holds are removed, so nothing is lost and nothing needs fetching again.</span></div>` : null}
      <p class="xsmall muted">Your shortlist and notes live in the same file and survive cache clears. <code>prem clear --yes</code> clears the fetched league data; raw event pages are kept unless you add <code>--events</code>.</p>
    </div>
  </${Card}>`;
}

function HowItWorks() {
  const items = [
    ["Start", "The first time a page needs a league season, it is fetched from Understat and stored. After that it loads from this computer. If Understat does not answer, WhoScored can give the season instead, without xG."],
    ["Stay current", "The updater works out from the fixture list when something can have changed, and wakes then. A finished season is never asked for again; a live one refreshes around match days; each finished match adds one match page (and, if switched on, one event file)."],
    ["Never lose a response", "Responses are stored exactly as received, before any interpretation. Parsed tables and counters are derived from them, so a bug fix or a new metric rebuilds from disk and never costs a request."],
    ["Two sources, one season", "Understat gives xG; WhoScored gives results, line-ups and every action. A match Understat has not published yet counts from WhoScored, once, and xG covers only the matches that have it."],
    ["Fail safely", "A failed request keeps what is stored, backs off (5 min, 10, 20 … 6 h) and tries again by itself. One failing league never stops another. A season that does not exist yet is not treated as an error."],
    ["Say what is missing", "A number with no data behind it is blank, never zero. Pages say how many matches or players a figure rests on, and this page shows what has arrived."],
    ["Work offline", "With PREM_OFFLINE=1 nothing touches the network and everything stored is served."],
  ];
  // reference, read once: closed until asked for, so it does not add a screen to a page people open to check on things
  return html`<${Fold} title="How the data layer works" sub="Seven rules it keeps"><dl class="gloss">${items.map(([t, d]) => html`<div key=${t}><dt>${t}</dt><dd>${d}</dd></div>`)}</dl></${Fold}>`;
}

/** One row of the list of folded parts; what it says when closed is what someone would open it for. */
function Fold({ title, sub, warn, children }) {
  return html`<details class="fold data-details"><summary><span class="card-title">${title}</span><span class=${"small " + (warn ? "warn-text" : "muted")}>${sub}</span></summary>
    <div class="card-body stack" style=${{ "--gap": "16px" }}>${children}</div>
  </details>`;
}

function DataView({ status, meta, reload }) {
  const auto = status.auto, demo = status.mode.demo;
  const failureCount = Object.keys(auto.failures || {}).length;
  const review = reviewNeeds(status);
  const reviewCard = html`<${EventReview} status=${status} meta=${meta} reload=${reload} />`;
  return html`
    <${PageHead} title="Data" sub=${demo ? "Demo world with synthetic match data." : "What is read, when, and what is stored."} />
    <${BootNotice} boot=${status.boot} />
    ${demo ? html`<${DemoUpdates} status=${status} />` : html`<${Updates} status=${status} reload=${reload} />`}
    <span class="wide-page" hidden></span>
    <${Coverage} status=${status} meta=${meta} />
    ${review ? html`<${Card} title="Event data: needs your eye" sub="Uncertain links and failed downloads. A link you make can be undone.">${reviewCard}</${Card}>` : null}
    <section class="card fold-list" aria-label="More about the data">
      ${demo ? null : html`
        <${Fold} title="Pace, limits and half time" sub="Daily limits, Sofascore's allowance, teams followed at half time">
          ${auto.auto ? html`<${FetchControls} auto=${auto} reload=${reload} />` : null}
          <div class="mrow m-n2"><${RunningCard} auto=${auto} reload=${reload} /><${Card} title="Followed at half time"><${Favourites} /></${Card}></div>
        </${Fold}>
        <${Fold} title="Activity and retries" warn=${failureCount > 0} sub=${failureCount ? `${plural(failureCount, "request")} waiting to be asked again` : "Fetch plan and recent activity"}>
          <${Failures} auto=${auto} />
          <div class=${"mrow " + (auto.plan?.length ? "m-7-5" : "")}><${FetchPlan} auto=${auto} /><${CycleCard} auto=${auto} /></div>
          <${Activity} auto=${auto} />
        </${Fold}>`}
      ${!review && (status.events || []).some((e) => e.matches > 0) ? html`<${Fold} title="Event data: needs your eye" sub="Nothing to review; your own links are here">${reviewCard}</${Fold}>` : null}
      <${Fold} title="Storage and tools" sub=${`${bytes(status.store.total_bytes)} stored; fetch a season by hand, check the connection`}>
        <${Storage} status=${status} reload=${reload} />
        <div class="grid cols-2 top">
          <div class="stack"><${SyncCard} status=${status} meta=${meta} onStarted=${reload} /><${CheckCard} status=${status} /></div>
          <div class="stack"><${Enrichment} status=${status} /><${Birthdates} status=${status} meta=${meta} /></div>
        </div>
      </${Fold}>
      <${HowItWorks} />
    </section>
  `;
}

export default function DataPage() {
  const meta = useMeta();
  const q = useApi("/api/data/status", null, { pollMs: 4000, staleMs: 1000 });
  useDocumentTitle("Data");
  return html`<${Async} q=${q}>${(d) => html`<${DataView} status=${d} meta=${meta} reload=${q.reload} />`}</${Async}>`;
}
