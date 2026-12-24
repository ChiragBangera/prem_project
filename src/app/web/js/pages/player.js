// Player: who he is, how he compares with role peers, how real his finishing is, where he shoots from.
import { html, useEffect, useMemo, useState } from "../lib/html.js";
import { Pizza, pizzaSlices } from "../charts/pizza.js";
import { useApi } from "../lib/api.js";
import { useScope, useMeta } from "../lib/scope.js";
import { navigate, setQuery, useLocation } from "../lib/router.js";
import { cls, dateLong, dateShort, fold, hueOf, initials, int, nf, ordinal, pct, plural, seasonLabel, signed } from "../lib/format.js";
import { fmtMetric } from "../lib/metricfmt.js";
import { Tip, tooltip } from "../lib/tooltip.js";
import { poissonBinomial, tails } from "../lib/stats.js";
import { Icon } from "../lib/icons.js";
import { helpFor } from "../lib/help.js";
import { Async, Badge, Button, Card, DataNotices, EmptyState, Field, Info, Insights, Notice, PageHead, SearchBox, Segmented, Select, Stat, Star, Switch, Tabs, Delta, useDocumentTitle, teamHref, playerHref, matchHref, metricValue } from "../ui/common.js";
import { DataTable } from "../ui/table.js";
import { OutcomeBars, PercentileBars } from "../charts/bars.js";
import { ShotBoard } from "../ui/shotboard.js";
import { GoalsDistribution } from "../charts/dist.js";
import { MiniBars } from "../charts/mini.js";
import { rememberVisit } from "../ui/palette.js";
import { MapLab } from "../ui/maplab.js";
import { PlayerTrend } from "./player-trend.js";
import { careerNote, seasonTicks, xgGames } from "../lib/career.js";
import { readBar } from "../lib/percentile.js";
import { PlayerMoves } from "../ui/moves.js";
import { PlayerGoalMouth } from "../ui/goalmouth.js";
import { SORTS, describeSort, nextSort, orderMetrics } from "../lib/metrictable.js";

function Avatar({ name, size = 52 }) {
  return html`<span class="avatar" style=${{ "--h": hueOf(name), width: size + "px", height: size + "px", fontSize: size * 0.36 + "px" }} aria-hidden="true">${initials(name)}</span>`;
}

function findMetric(blocks, key) {
  for (const b of blocks) for (const it of b.items) if (it.key === key) return it;
  return null;
}

// ------------------------------------------------------------------ profile

/**
 * How to read the percentile bars, once, above the table: who he is compared with, what a full bar, an empty bar and the tick mean, what the number and
 * the rank say, and the two exceptions (metrics where less is better, and style metrics where neither is).
 */
function BarKey({ who, pool }) {
  return html`<div class="bar-key">
    <div class="bk-demo" aria-hidden="true">
      <span class="scale-cap"><em>lowest</em><em>typical</em><em>best</em></span>
      <span class="bar-inline ticked"><i style=${{ width: "78%" }}></i></span>
      <span class="bk-say"><b>78</b> means better than 78 of every 100</span>
    </div>
    <ul class="bk-text">
      <li><b>Who he is compared with:</b> the ${pool.n} ${who} in the ${pool.league} who have played at least ${pool.minutes} minutes. A full bar is the best of them on that metric, an empty bar the lowest, and the tick the typical one (the median).</li>
      <li><b>The number</b> is how many of every 100 of them he beats. <b>Rank</b> is his place among them (a smaller group for the metrics that need event data).</li>
      <li><b>Longer is always better</b>, so for fouls and errors the bar is flipped: long means few. <b>Grey bars</b> describe style rather than quality, like age or how many shots a player takes, so neither long nor short is better.</li>
      <li>Rankings use small-sample-adjusted rates: a figure from few minutes is pulled toward the average, so a short cameo cannot top the list.</li>
    </ul>
  </div>`;
}

/** A column heading that sorts the table: the whole cell takes the click, the button inside it is what the keyboard and screen readers get. */
function SortHead({ k, sort, onSort, num, className, after, children }) {
  const on = sort?.key === k;
  return html`<th class=${cls("sortable", num && "num", on && "sorted", className)} aria-sort=${on ? (sort.dir === "asc" ? "ascending" : "descending") : undefined} onClick=${() => onSort(k)}>
    <button type="button" class="th-sort" title=${`Sort by ${SORTS[k].label}`}>${children}<span class="sort" aria-hidden="true">${on ? (sort.dir === "asc" ? "▲" : "▼") : ""}</span></button>${after || null}
  </th>`;
}

/**
 * Every metric the app computes for him, grouped by kind, each ranked among role peers. Searchable, blank metrics can be hidden, and every column sorts:
 * the first click on a column puts the whole table in that order, the switch brings the groups back (sorted inside each), "Clear sort" undoes it.
 */
function AllMetrics({ blocks, group, catalog, pool, onTrend }) {
  const [q, setQ] = useState("");
  const [onlyData, setOnlyData] = useState(true);
  const [sort, setSort] = useState(null);
  const [grouped, setGrouped] = useState(true);
  const needle = fold(q);
  const shown = useMemo(() => {
    const kept = blocks.map((b) => ({ ...b, items: b.items.filter((it) => (!onlyData || it.value != null) && (!needle || fold(`${it.label} ${it.short} ${it.what}`).includes(needle))) })).filter((b) => b.items.length);
    return orderMetrics(kept, sort, grouped);
  }, [blocks, needle, onlyData, sort, grouped]);
  const count = shown.reduce((n, b) => n + b.items.length, 0);
  const total = blocks.reduce((n, b) => n + b.items.length, 0);
  const sortBy = (key) => { if (!sort) setGrouped(false); setSort(nextSort(sort, key)); };
  const clearSort = () => { setSort(null); setGrouped(true); };
  const note = !sort ? null : sort.key === "pct" || sort.key === "rank"
    ? "Style metrics (grey bars) and metrics with no number come last: neither high nor low is better."
    : sort.key === "value" && !grouped ? "Values are in different units, so compare them within a kind (switch Group by kind on)." : null;
  return html`<${Card} flush title="Every metric" sub=${`How he compares with the ${pool.n} ${group}s in the ${pool.league} who have played at least ${pool.minutes} minutes. Hover the (i) beside a metric for what it means, how it is made and where he stands. Click a heading to sort.`}
    actions=${html`<div class="row wrap" style=${{ gap: "10px" }}><${SearchBox} value=${q} onInput=${setQ} placeholder="Find a metric" width="200px" /><${Switch} checked=${onlyData} onChange=${setOnlyData}>Only those with a value</${Switch}><${Switch} checked=${grouped} onChange=${setGrouped}>Group by kind</${Switch}></div>`}>
    <${BarKey} who=${group + "s"} pool=${pool} />
    ${sort ? html`<div class="sort-note xsmall" role="status"><span>Sorted by <b>${describeSort(sort)}</b>${grouped ? ", inside each kind" : ""}. ${note || ""}</span><button type="button" class="link" onClick=${clearSort}>Clear sort</button></div>` : null}
    <div class="table-wrap"><table class="data dense metric-table">
      <thead><tr>
        <${SortHead} k="metric" sort=${sort} onSort=${sortBy}>Metric</${SortHead}>
        <${SortHead} k="value" num sort=${sort} onSort=${sortBy}>Value</${SortHead}>
        <${SortHead} k="pct" className="bar-col" sort=${sort} onSort=${sortBy} after=${html`<span class="scale-cap" aria-hidden="true"><em>lowest</em><em>typical</em><em>best</em></span>`}>Where he stands among the ${pool.n} ${group}s</${SortHead}>
        <${SortHead} k="rank" num sort=${sort} onSort=${sortBy}>Rank</${SortHead}>
      </tr></thead>
      <tbody>
        ${shown.map((b) => html`<${BlockRows} key=${b.category || "all"} block=${b} catalog=${catalog} who=${group + "s"} onTrend=${onTrend} sortKey=${sort?.key} />`)}
        ${!count ? html`<tr><td colspan="4" class="muted" style=${{ textAlign: "center", height: "72px" }}>No metric matches “${q}”.</td></tr>` : null}
      </tbody>
    </table></div>
    <div class="card-foot xsmall">${count} of ${total} metrics shown. A metric with no value needs data that is not stored for him (for example event data), so it is blank, never zero.</div>
  </${Card}>`;
}

function BlockRows({ block, catalog, who, onTrend, sortKey }) {
  return html`${block.category ? html`<tr class="group-row"><th colspan="4" title=${block.blurb}>${block.category}</th></tr>` : null}
    ${block.items.map((it) => {
      const def = catalog?.player?.metrics?.[it.key] || it;
      const neutral = it.hib === null;
      const reading = readBar(it, who);
      const bar = neutral ? "Style, not quality: the grey bar only shows where he sits on the scale." : reading;
      return html`<tr key=${it.key}>
        <td class=${cls(sortKey === "metric" && "sorted")}><span class="row" style=${{ gap: "6px" }}>${it.label}${it.needs === "events" ? html` <span class="badge outline" title="Needs event data">events</span>` : it.needs === "running" ? html` <span class="badge outline" title="Running data from Sofascore's tracking">running</span>` : null}${it.hib === false ? html` <span class="badge outline" title="Less is better here: the bar is flipped, so a long bar means he does this less than most">less is better</span>` : null}<${Info} text=${html`<div><b>${it.label}</b><br />${it.what}<br /><span class="muted">${it.read}</span><br /><span class="muted xsmall">${it.formula}</span>${reading ? html`<div class="tip-reading"><b>Where he stands</b><br />${reading}</div>` : null}</div>`} />
          ${onTrend && def.per_match !== false && it.value != null ? html`<button type="button" class="trend-link" title="See how this changed match by match" aria-label=${`${it.label}: match by match`} onClick=${() => onTrend(it.key)}><${Icon} name="trendUp" size="sm" /></button>` : null}</span>${it.kind ? html`<div class="muted xsmall metric-kind">${it.kind}</div>` : null}</td>
        <td class=${cls("num", sortKey === "value" && "sorted")}>${fmtMetric(def, it.value)}</td>
        <td class=${cls(sortKey === "pct" && "sorted")} style=${{ width: "34%" }}>${it.pct == null ? html`<span class="muted">${it.value == null ? "no data" : "not ranked"}</span>` : html`<span class="row" style=${{ gap: "10px" }} title=${bar}><span class="bar-inline ticked" style=${{ flex: 1 }}><i style=${{ width: it.pct + "%", background: neutral ? "var(--ink-3)" : undefined }}></i></span><b class="num" style=${{ minWidth: "26px", textAlign: "right" }}>${Math.round(it.pct)}</b></span>`}</td>
        <td class=${cls("num muted", sortKey === "rank" && "sorted")}>${it.rank && !neutral ? `${it.rank} of ${it.pool_n}` : "–"}</td>
      </tr>`;
    })}`;
}

/** How much event data stands behind the event metrics: they are ranked only among role peers who also have it. */
function EventNote({ ev }) {
  if (!ev) return null;
  if (!ev.available) return html`<${Notice} icon="info">No event data is stored for him in this view, so the metrics that need it (passing, duels, carries, pressing, goalkeeping detail) are blank, never zero. They appear by themselves as event data is fetched: see the Data page.</${Notice}>`;
  return html`<p class="xsmall muted">Event metrics rest on ${plural(ev.matches, "match", "matches")} and ${int(ev.minutes)} minutes of event data, ranked among the ${ev.pool_n} players of his role who have it${ev.in_pool ? "" : ". He has fewer than " + ev.pool_minutes + " minutes of it, so those rankings are pulled toward the average"}.</p>`;
}

/** Volume beside end product: each kind of forward action, split into the ones whose move came to a shot and the ones whose move did not. */
function Outcomes({ d }) {
  const o = d.outcomes;
  if (!o || !o.items.length) return null;
  const peers = `${d.group_label.toLowerCase()}s`;
  const per90 = (n) => (d.events?.minutes ? nf((n * 90) / d.events.minutes, 1) : "–");
  const moves = o.items.find((x) => x.key === "move_shot_pct");
  const prog = o.items.filter((x) => x.key === "progpass_shot_pct" || x.key === "carryprog_shot_pct");
  const n = prog.reduce((a, x) => a + x.n, 0), shot = prog.reduce((a, x) => a + x.shot, 0);
  return html`<${Card} title="What his actions led to" sub=${`Each bar is how often he did it in ${plural(d.events.matches, "match", "matches")} with event data. The solid part is the times the move then came to a shot (or won a corner, free kick or penalty that did).`}>
    <div class="outcome-card">
      <${OutcomeBars} rows=${o.items.filter((x) => x.key !== "move_shot_pct").map((x) => ({ ...x, note: x.estimate ? "(estimate)" : "" }))} peers=${peers} />
      <div class="outcome-side">
        ${n >= 20 ? html`<p class="outcome-lead"><b class="num">${Math.round((shot / n) * 100)}%</b> of his ${n} progressive passes and carries were in a move that came to a shot.</p>` : null}
        <dl class="kv">
          ${moves ? html`<dt>Moves he was part of</dt><dd class="num">${int(moves.n)} <span class="muted">· ${Math.round((moves.shot / moves.n) * 100)}% came to a shot${moves.pct != null ? ` (${ordinal(Math.round(moves.pct))} pct)` : ""}</span></dd>` : null}
          <dt>Moves that ended with him losing the ball</dt><dd class="num">${o.lost} <span class="muted">· ${per90(o.lost)} per 90</span></dd>
          <dt>Opponents' moves he ended</dt><dd class="num">${o.broken} <span class="muted">· ${per90(o.broken)} per 90</span></dd>
        </dl>
        <p class="xsmall muted">The percentile beside a bar compares that share with other ${peers}. A low share is not a verdict: a pass can be the right one and the next player can still waste it. Carries are estimated from the order of events.</p>
      </div>
    </div>
  </${Card}>`;
}

function RoleFacts({ d, ctx }) {
  const p = d.player;
  const how = { minutes: "The position he lined up in most (from match line-ups)", listed: "Understat's listed position", favorite: "Understat's favourite position", inferred: "His minutes profile (position unknown)" }[p.group_source] || p.group_source;
  const mins = Object.entries(p.pos_min || {}).sort((a, b) => b[1] - a[1]);
  return html`<${Card} title="Role" sub="How the app decides who he is compared with">
    <div class="role-facts"><div><dl class="kv">
      <dt>Compared as</dt><dd>${d.group_label}</dd>
      ${p.pos2 ? html`<dt>Detailed position</dt><dd>${ctx?.positions?.labels?.[p.pos2] || p.pos2}</dd>` : null}
      <dt>Decided by</dt><dd>${how}</dd>
      ${p.favorite ? html`<dt>Favourite position</dt><dd>${p.favorite}</dd>` : null}
      <dt>Peer group</dt><dd>${p.pool_n} ${d.group_label.toLowerCase()}s</dd>
      <dt>Small-sample rule</dt><dd>${p.in_pool ? "Passed" : "Below the minimum"}</dd>
    </dl>
    ${p.group_source === "inferred" ? html`<div class="notice" style=${{ marginTop: "12px" }}><${Icon} name="info" size="sm" /><div>His position is uncertain, so the app assigns the role whose typical profile his minutes resemble. It sharpens once position data arrives from the match pages.</div></div>` : null}
    </div>
    ${mins.length ? html`<div><div class="label" style=${{ marginBottom: "8px" }}>Minutes by position</div>
      <div class="stack" style=${{ "--gap": "6px" }}>${mins.map(([pos, m]) => html`<div class="row between small" key=${pos}><span class="muted">${pos}</span><span class="num">${int(m)} min</span></div>`)}</div></div>` : null}
    </div>
  </${Card}>`;
}

// ------------------------------------------------------------------ match log

function MinutesStrip({ matches }) {
  return html`<div class="minutes-strip" role="img" aria-label="Minutes played in each match">
    ${matches.map((m) => html`<i key=${m.i} class=${m.started ? "start" : "sub"} style=${{ height: Math.max(4, Math.min(100, (m.minutes / 90) * 100)) + "%" }}
      onMouseMove=${(e) => tooltip.move(e, html`<div><div class="tt-title">${m.home ? "vs" : "at"} ${m.opp}</div><div class="tt-sub">${dateShort(m.date)} · ${m.started ? "started" : "substitute"}</div><div class="tt-row"><span class="k">Minutes</span><span class="v">${m.minutes}</span></div></div>`)} onMouseLeave=${tooltip.hide}></i>`)}
  </div>`;
}

function PlayerMatches({ id, league, season }) {
  const q = useApi(`/api/maps/player/${id}`, { league, season });
  return html`<${Async} q=${q}>${(d) => {
    const ms = d.matches || [];
    if (!ms.length) return html`<${Card} title="Match log"><${EmptyState} compact icon="calendar" title="No match log yet" text="The match log comes from the stored event data and match pages. It appears once matches he played have been fetched: see the Data page." /></${Card}>`;
    const starts = ms.filter((m) => m.started).length;
    const total = ms.reduce((a, m) => a + m.minutes, 0);
    const cols = [
      { key: "date", label: "Date", firstDir: "desc", render: (m) => dateShort(m.date) },
      { key: "opp", label: "Opponent", firstDir: "asc", render: (m) => html`<span><span class="muted xsmall">${m.home ? "vs" : "at"}</span> ${m.opp}</span>` },
      { key: "minutes", label: "Minutes", num: true, render: (m) => m.minutes },
      { key: "started", label: "Role", value: (m) => (m.started ? 1 : 0), render: (m) => (m.started ? "Started" : "Substitute") },
      { key: "report", label: "", sortable: false, render: (m) => (m.match_id ? html`<a class="link xsmall" href=${`#/match/${m.match_id}`} onClick=${(e) => e.stopPropagation()}>Match report</a>` : null) },
    ];
    return html`<div class="stack" style=${{ "--gap": "16px" }}>
      <div class="tiles">
        <${Stat} label="Matches" value=${ms.length} sub="with event data" />
        <${Stat} label="Starts" value=${starts} sub=${`${ms.length - starts} from the bench`} />
        <${Stat} label="Minutes per match" value=${nf(total / ms.length, 0)} sub=${`${int(total)} in total`} />
        <${Stat} label="Full matches" value=${ms.filter((m) => m.minutes >= 88).length} sub="88 minutes or more" />
      </div>
      <${Card} title="Minutes in each match" sub="One bar per match, oldest on the left. Darker bars are starts, lighter ones are appearances from the bench."><${MinutesStrip} matches=${ms} /></${Card}>
      <${Card} flush title="Match log"><${DataTable} columns=${cols} rows=${ms} rowKey=${(m) => m.i} initialSort=${{ key: "date", dir: "desc" }} dense caption="Matches played" onRowClick=${(m) => m.match_id && navigate(`/match/${m.match_id}`)} /></${Card}>
    </div>`;
  }}</${Async}>`;
}

// ------------------------------------------------------------------ running

const isoOf = (seconds) => new Date(seconds * 1000).toISOString().slice(0, 10);

/** His running (Sofascore's tracking): the season's running metrics against his role, then every tracked match. */
function PlayerRunning({ d, league, season }) {
  const r = d.running;
  const peers = `${d.group_label.toLowerCase()}s`;
  const ms = useMemo(() => (r?.matches || []).map((m, i) => ({ ...m, i, date: isoOf(m.kickoff), km90: m.min >= 30 ? (m.km * 90) / m.min : null })), [r]);
  if (!r?.available) return null;
  const pick = (k) => findMetric(d.blocks, k);
  const ranked = (m) => (m?.pct != null ? `${ordinal(Math.round(m.pct))} percentile` : r.goalkeeper ? "goalkeepers are not ranked" : "not ranked");
  const km = pick("km90"), hsr = pick("hsr90"), spr = pick("sprints90"), top = pick("top_speed");
  const total = ms.reduce((a, m) => a + m.km, 0);
  const cols = [
    { key: "date", label: "Date", firstDir: "desc", render: (m) => dateShort(m.date) },
    { key: "opp", label: "Opponent", firstDir: "asc", render: (m) => html`<span><span class="muted xsmall">${m.home ? "vs" : "at"}</span> ${m.opp}</span>` },
    { key: "min", label: "Min", num: true, render: (m) => int(m.min) },
    { key: "km", label: "Distance", num: true, render: (m) => `${nf(m.km, 1)} km` },
    { key: "km90", label: "km/90", num: true, render: (m) => (m.km90 == null ? html`<span class="muted" title="Under 30 minutes: per 90 would mislead">–</span>` : nf(m.km90, 1)) },
    { key: "run_km", label: "Running km", num: true, render: (m) => nf(m.run_km, 2) },
    { key: "hsr_km", label: "High-speed km", num: true, render: (m) => nf(m.hsr_km, 2) },
    { key: "sprint_km", label: "Sprint km", num: true, render: (m) => nf(m.sprint_km, 2) },
    { key: "sprints", label: "Sprints", num: true, render: (m) => int(m.sprints) },
    { key: "top", label: "Top speed", num: true, render: (m) => `${nf(m.top, 1)} km/h` },
  ];
  return html`<div class="stack" style=${{ "--gap": "16px" }}>
    <div class="tiles">
      <${Stat} label="Distance per 90" value=${km ? `${nf(km.value, 1)} km` : "–"} sub=${ranked(km)} title="More is not better or worse by itself: it depends on the role and how the side plays." />
      <${Stat} label="High-speed running per 90" value=${hsr ? `${nf(hsr.value, 2)} km` : "–"} sub=${ranked(hsr)} />
      <${Stat} label="Sprints per 90" value=${spr ? nf(spr.value, 1) : "–"} sub=${ranked(spr)} />
      <${Stat} label="Top speed" value=${top ? `${nf(top.value, 1)} km/h` : "–"} sub=${ranked(top)} title="The fastest of his tracked matches: more matches can only raise it." />
    </div>
    <p class="xsmall muted">${plural(ms.length, "tracked match", "tracked matches")}, ${int(r.minutes)} minutes, ${nf(total, 1)} km in all.${r.goalkeeper ? " Goalkeepers are not ranked on running." : ` Ranked among the ${r.pool_n} ${peers} with at least ${r.pool_minutes} tracked minutes${r.in_pool ? "" : `; he has fewer, so his rankings are pulled toward the average`}.`}</p>
    <${Card} flush title="Running in each match" sub="From Sofascore's tracking, one row per match. A match it did not track, or one not read yet, is not listed: running data is read for at most about 20 matches a week, newest first.">
      <${DataTable} columns=${cols} rows=${ms} rowKey=${(m) => m.i} initialSort=${{ key: "date", dir: "desc" }} dense caption="Running in each tracked match" onRowClick=${(m) => navigate(`/match/${m.match_id}`, { league, season, view: "running" })} />
    </${Card}>
    <p class="xsmall muted">${r.credit}. The speed bands (running, high speed, sprinting) are Sofascore's own.</p>
  </div>`;
}

// ------------------------------------------------------------------ finishing

function FinishingTables({ f }) {
  const [tab, setTab] = useState("by_situation");
  const NAME = { OpenPlay: "Open play", FromCorner: "Corners", SetPiece: "Set pieces", DirectFreekick: "Free kicks", Penalty: "Penalties", RightFoot: "Right foot", LeftFoot: "Left foot", Head: "Header", OtherBodyPart: "Other" };
  const rows = (f[tab] || []).map((r) => ({ ...r, label: NAME[r.name] || r.name, xgps: r.shots ? r.xg / r.shots : null, diff: r.goals - r.xg }));
  const cols = [
    { key: "label", label: "Type", sortable: false, className: "strong" },
    { key: "shots", label: "Shots", num: true, sortable: false },
    { key: "goals", label: "Goals", num: true, sortable: false },
    { key: "xg", label: "xG", num: true, sortable: false, render: (r) => nf(r.xg, 1) },
    { key: "xgps", label: "xG/shot", num: true, sortable: false, render: (r) => (r.xgps == null ? "–" : nf(r.xgps, 3)) },
    { key: "diff", label: "G − xG", num: true, sortable: false, render: (r) => html`<${Delta} value=${r.diff} />` },
  ];
  return html`<${Card} flush title="Where the shots come from" actions=${html`<${Segmented} small label="Breakdown" value=${tab} onChange=${setTab} options=${[{ value: "by_situation", label: "Situation" }, { value: "by_foot", label: "Body part" }, { value: "by_zone", label: "Zone" }]} />`}>
    <${DataTable} columns=${cols} rows=${rows} rowKey=${(r) => r.name} dense caption="Shot breakdown" />
  </${Card}>`;
}

function Finishing({ d }) {
  const f = d.finishing, shots = d.shots || [];
  const npShots = shots.filter((s) => s.situation !== "Penalty" && s.xg != null);
  const pmf = useMemo(() => poissonBinomial(npShots.map((s) => s.xg)), [shots]);
  const seasons = [...new Set(shots.map((s) => s.season))].sort();
  const [season, setSeason] = useState("all");
  const visible = useMemo(() => shots.filter((s) => season === "all" || String(s.season) === season).map((s) => ({ ...s, side: 0 })), [shots, season]);
  const lacking = Math.max(0, (d.totals?.shots ?? 0) - shots.length);    // his total counts them, but their match page is not stored
  const board = html`<${Card} title="Every shot" sub=${f ? "Each shot he took, on the pitch and in a list. Pick one for what it was worth, how it came about and the match it was in." : "Each shot he took, on the pitch and in a list. Pick one for how it came about and the match it was in."}>
      ${lacking ? html`<${Notice} icon="clock">${plural(lacking, "more shot")} of his ${lacking === 1 ? "is" : "are"} in matches whose page is not stored yet.</${Notice}>` : null}
      <${ShotBoard} shots=${visible} sides=${[{ label: d.player?.name || "His shots", color: "var(--c1)" }]} layout="half" multi hasXg=${Boolean(f)} sort=${f ? "xg" : "time"} maxWidth=${520}
        matchHref=${(s) => (s.match_id ? matchHref(s.match_id, { league: d.scope?.league || undefined, season: s.season }) : undefined)}
        controls=${seasons.length > 1 ? html`<${Select} compact label="Season" value=${season} options=${[{ value: "all", label: "All seasons" }, ...seasons.map((x) => ({ value: String(x), label: seasonLabel(x) }))]} onChange=${setSeason} />` : null} />
    </${Card}>`;
  // without xG there is nothing to judge his finishing by: the shots are still his shots
  if (!f) return shots.length ? board : html`<${Card} title="Every shot"><${EmptyState} compact icon="scatter" title="No shots to show" text="He has taken none in the matches stored here." /></${Card}>`;
  const unrated = shots.length - f.shots;
  const luck = f.luck_np;
  const actual = f.np_goals;
  const t = tails(pmf, actual);
  const z = luck?.z ?? 0;
  const verdict = Math.abs(z) < 1
    ? `That is in line with the chances: a typical finisher lands close to here, so there is little to explain.`
    : z >= 1
      ? `With these chances, a finisher of average luck scores this many or more about ${pct(t.atLeast, t.atLeast < 0.1 ? 1 : 0)} of the time. ${z >= 2 ? "That is rare: some of it is quality, but expect it to cool." : "Notable, though within what a good season can look like."}`
      : `With these chances, a finisher of average luck scores this few or fewer about ${pct(t.atMost, t.atMost < 0.1 ? 1 : 0)} of the time. ${z <= -2 ? "That is rare: either the finishing is poor or the goals are overdue." : "Below par, though within what a quiet season can look like."}`;
  return html`<div class="stack">
    ${/* one card, read left to right: the spread of goals these chances could have given, then the verdict and the shots it rests on */""}
    <${Card} title="How unusual is his finishing?" sub=${`${actual} non-penalty ${actual === 1 ? "goal" : "goals"} from ${nf(f.np_xg, 1)} xG over ${f.np_shots} shots.${unrated > 0 ? ` ${unrated === 1 ? "One more shot has" : `${unrated} more shots have`} no xG yet and are left out here.` : ""}`}>
      <div class="finish-lead">
        <div>
          ${npShots.length ? html`<${GoalsDistribution} pmf=${pmf} actual=${actual} expected=${f.np_xg} />` : html`<${EmptyState} compact icon="scatter" title="No shot data" />`}
          <p class="xsmall muted" style=${{ marginTop: "10px" }}>Bars: the exact chance of each goal tally given the quality of every shot he took. Highlighted bar: what he scored. Tinted bars: tallies at least as extreme.</p>
        </div>
        <div>
          <p class="finish-verdict">${verdict}</p>
          <div class="evidence" style=${{ marginTop: "10px" }}>
            <span>Significance (z)<b>${signed(z, 1)}</b></span>
            <span>Expected<b>${nf(luck?.expected, 1)} ± ${nf(luck?.sd, 1)}</b></span>
            ${f.penalties?.taken ? html`<span>Penalties (excluded)<b>${f.penalties.scored}/${f.penalties.taken}</b></span>` : null}
          </div>
          <div class="divider" style=${{ margin: "16px 0 12px" }}></div>
          <div class="label" style=${{ marginBottom: "8px" }}>Shot quality <${Info} text=${helpFor("Shot quality")} label="About: Shot quality" /></div>
          <dl class="kv">
            <dt>Shots</dt><dd>${f.shots}</dd>
            <dt>On target</dt><dd>${f.on_target} (${pct(f.shots ? f.on_target / f.shots : 0)})</dd>
            <dt>xG per shot</dt><dd>${nf(f.xg_per_shot, 3)}</dd>
            <dt>Average distance</dt><dd>${f.avg_distance_m != null ? nf(f.avg_distance_m, 1) + " m" : "–"}</dd>
            <dt>Big chances (0.30+ xG)</dt><dd>${f.big_chances}</dd>
          </dl>
        </div>
      </div>
    </${Card}>
    ${board}
    <${FinishingTables} f=${f} />
  </div>`;
}

// ------------------------------------------------------------------ seasons

function Seasons({ career, own }) {
  const rows = [...career].sort((a, b) => a.season - b.season);
  const labels = seasonTicks(rows);
  const cur = rows.length - 1;
  const cols = [
    { key: "season", label: "Season", sortable: false, className: "strong", render: (r) => seasonLabel(r.season) },
    { key: "team", label: "Team", sortable: false, render: (r) => r.team },
    { key: "age", label: "Age", num: true, sortable: false },
    { key: "games", label: "Apps", num: true, sortable: false },
    { key: "minutes", label: "Min", num: true, sortable: false },
    { key: "goals", label: "G", num: true, sortable: false },
    { key: "xg", label: "xG", num: true, sortable: false, render: (r) => html`${nf(r.xg, 1)}${xgGames(r) ? html`<span class="muted small" title="Understat has published this many of the games"> in ${xgGames(r)}</span>` : null}` },
    { key: "assists", label: "A", num: true, sortable: false },
    { key: "xa", label: "xA", num: true, sortable: false, render: (r) => nf(r.xa, 1) },
    { key: "npxg90", label: "npxG/90", num: true, sortable: false, render: (r) => nf(r.npxg90, 2) },
    { key: "xa90", label: "xA/90", num: true, sortable: false, render: (r) => nf(r.xa90, 2) },
    { key: "xgchain90", label: "xGChain/90", num: true, sortable: false, render: (r) => nf(r.xgchain90, 2) },
    { key: "g_xg", label: "G − xG", num: true, sortable: false, render: (r) => html`<${Delta} value=${r.g_xg} />` },
  ];
  const series = [
    { label: "npxG per 90", key: "npxg90", digits: 2 }, { label: "xA per 90", key: "xa90", digits: 2 },
    { label: "xGChain per 90", key: "xgchain90", digits: 2 }, { label: "Minutes", key: "minutes", digits: 0 },
  ];
  return html`<div class="stack">
    ${rows.length > 1 ? html`<div class="grid cols-4">${series.map((s) => html`<${Card} key=${s.key} title=${s.label} sub="By season">
      <${MiniBars} labels=${labels} values=${rows.map((r) => r[s.key])} format=${(v) => nf(v, s.digits)} highlight=${cur} />
    </${Card}>`)}</div>` : null}
    <${Card} flush title="Season by season" sub=${careerNote(rows, own)}>
      <${DataTable} columns=${cols} rows=${[...rows].reverse()} rowKey=${(r) => `${r.season} ${r.team}`} dense caption="Career" />
    </${Card}>
  </div>`;
}

// ------------------------------------------------------------------ similar

function SimilarCard({ s, scope, onCompare }) {
  return html`<a class="similar" href=${playerHref(s.id, { league: s.league, season: scope.season })}>
    <div class="sim-score"><b class="figure">${Math.round(s.similarity)}</b><span>similarity</span></div>
    <div class="stack" style=${{ "--gap": "6px", minWidth: 0 }}>
      <div class="row between"><b class="truncate">${s.name}</b><${Star} player=${s} /></div>
      <div class="muted small truncate">${s.team} · ${s.league}${s.age != null ? ` · ${s.age}` : ""} · ${s.minutes} min</div>
      <div class="small"><span class="muted">Both strong on </span>${s.shared_strengths?.length ? s.shared_strengths.join(", ") : "nothing in particular"}</div>
      <div class="small"><span class="muted">Differs most on </span>${s.biggest_difference}</div>
      <div class="row" style=${{ gap: "6px", flexWrap: "wrap" }}>${(s.tags || []).slice(0, 2).map((t) => html`<span class="tag" key=${t}>${t}</span>`)}<span class="muted xsmall">Role score ${s.output != null ? Math.round(s.output) : "–"}</span></div>
    </div>
  </a>`;
}

function Similar({ d, scope, meta, id }) {
  const [maxAge, setMaxAge] = useState("");
  const [others, setOthers] = useState(false);
  const controlled = maxAge !== "" || others;
  const q = useApi(`/api/player/${id}/similar`, { league: d.scope.league || scope.league, seasons: d.scope.seasons, max_age: maxAge || undefined, other_leagues: others ? meta.leagues.map((l) => l.code).filter((c) => c !== (d.scope.league || scope.league)) : undefined, limit: 12 }, { enabled: controlled });
  const list = controlled ? q.data?.similar : d.similar;
  const agesKnown = (list || []).some((s) => s.age != null);
  return html`<div class="stack">
    <${Card} title="Players with a similar profile" sub="Nearest neighbours in percentile space across the metrics that define the role, so a high-volume and a low-volume player of the same style still match.">
      <div class="row wrap" style=${{ gap: "16px", marginBottom: "16px" }}>
        <${Field} label="Age"><${Select} value=${maxAge} label="Maximum age" options=${[{ value: "", label: "Any age" }, { value: "21", label: "21 or younger" }, { value: "23", label: "23 or younger" }, { value: "26", label: "26 or younger" }, { value: "29", label: "29 or younger" }]} onChange=${setMaxAge} /></${Field}>
        <div style=${{ alignSelf: "end", paddingBottom: "6px" }}><${Switch} checked=${others} onChange=${setOthers}>Search other leagues too</${Switch}></div>
        ${controlled && q.loading ? html`<span class="muted small" style=${{ alignSelf: "end", paddingBottom: "8px" }}>Searching…</span>` : null}
      </div>
      ${maxAge && !agesKnown && list?.length === 0 ? html`<${Notice} icon="clock">No one matched, possibly because ages are still loading in the background.</${Notice}>` : null}
      ${list?.length ? html`<div class="similar-grid">${list.map((s) => html`<${SimilarCard} key=${s.id} s=${s} scope=${scope} />`)}</div>` : html`<${EmptyState} compact title="No close matches" text="Loosen the filters or include other leagues." />`}
    </${Card}>
  </div>`;
}

// ------------------------------------------------------------------ maps

function PlayerMaps({ id, league, season }) {
  const q = useApi(`/api/maps/player/${id}`, { league, season });
  return html`<div class="stack" style=${{ "--gap": "16px" }}>
    <${Card} title="Maps" sub="Where he touches the ball, passes, defends and carries it, across every match he played. Drawn from the stored event data, so it needs no further download.">
      <${Async} q=${q}>${(m) => html`<${MapLab} data=${m} kind="player" />`}</${Async}>
    </${Card}>
    ${q.data?.moves ? html`<${PlayerMoves} moves=${q.data.moves} matches=${q.data.matches} name=${q.data.name} />` : null}
  </div>`;
}

// ------------------------------------------------------------------ page

function PlayerView({ d, id, tab, span, setSpan }) {
  const scope = useScope();
  const metaState = useMeta();
  const meta = metaState.meta;
  const { detail, insights, shortlisted } = d;
  const p = detail.player;
  const t = detail.totals;
  const contrib = findMetric(detail.blocks, "contrib90");
  const rated = t.xg != null;                                          // whether Understat has any xG for him,
  const part = rated && p.xg_minutes < p.minutes ? p.xg_minutes : null;   // ... and the minutes it covers when that is not all of them
  const npxg90 = findMetric(detail.blocks, "npxg90");
  const profile = detail.profile;
  const slices = pizzaSlices(detail.blocks);
  const dScope = d.scope;
  useEffect(() => { rememberVisit({ kind: "player", href: playerHref(id, { league: dScope.league, season: dScope.seasons?.length === 1 ? dScope.seasons[0] : scope.season }), label: p.name, sub: `${p.team} · ${detail.group_label}` }); }, [id]);

  const tabs = [{ value: "profile", label: "Profile" }, { value: "trend", label: "Match trend" }, { value: "maps", label: "Maps" }, { value: "matches", label: "Match log" },
    ...(detail.running?.available ? [{ value: "running", label: "Running", count: detail.running.matches.length }] : []),
    { value: "finishing", label: "Finishing and shots", count: (detail.shots || []).length }, { value: "seasons", label: "Seasons", count: detail.career.length }, { value: "similar", label: "Similar players" }];
  const mapSeason = dScope.seasons?.length === 1 ? dScope.seasons[0] : scope.season;
  const teamLinks = (p.teams || [p.team]).map((tm, i) => html`${i ? " / " : ""}<a class="link" href=${teamHref(tm)} key=${tm}>${tm}</a>`);
  return html`
    <${PageHead} lead=${html`<${Avatar} name=${p.name} />`} eyebrow=${`${detail.group_label} · ${dScope.league_name}`} title=${p.name}
      sub=${html`${teamLinks}${p.age != null ? ` · ${p.age} years old${p.dob_basis === "name" ? " (unconfirmed: matched by name only)" : p.dob ? ` (born ${dateLong(p.dob)})` : ""}` : ""} · ${int(p.minutes)} minutes in ${plural(p.games, "game")} (${dScope.labels.join(", ")})`}
      actions=${html`<div class="row wrap" style=${{ gap: "8px" }}>
        <${Select} compact label="Seasons included" value=${String(span)} options=${[{ value: "1", label: "This season" }, { value: "2", label: "Last two seasons" }, { value: "3", label: "Last three seasons" }]} onChange=${setSpan} />
        <${Star} player=${{ id: p.id, name: p.name, team: p.team, league: dScope.league }} />
        <${Button} icon="compare" onClick=${() => navigate("/compare", { ids: String(p.id) })}>Compare</${Button}>
      </div>`} />
    <${DataNotices} scope=${dScope} meta=${d.meta} extra=${(d.meta?.warnings || []).slice(0, 2)} />
    ${p.tags?.length ? html`<div class="row wrap" style=${{ gap: "8px" }}>${p.tags.map((tg) => html`<span class="tag strong-tag" key=${tg.key} title=${tg.why}><span class="tag-name">${tg.label}</span><span class="muted"> · ${tg.why}</span></span>`)}${!p.in_pool ? html`<${Badge} tone="warn" title="Fewer minutes than the ranking pool requires">Small sample</${Badge}>` : null}</div>` : (!p.in_pool ? html`<${Badge} tone="warn">Small sample</${Badge}>` : null)}
    <div class="tiles">
      ${p.output == null && p.score_full != null
        ? html`<${Stat} label="All-data score" value=${Math.round(p.score_full)} sub=${`among ${detail.group_label.toLowerCase()}s`} title="Average percentile across the measures that define his role, without the ones that need xG." />`
        : html`<${Stat} label="Role score" value=${p.output != null ? Math.round(p.output) : "–"} sub=${p.score_full != null ? `All-data score ${Math.round(p.score_full)}` : `vs ${p.pool_n} ${detail.group_label.toLowerCase()}s`} title="Average percentile across the metrics that define his role (Understat). The all-data score also uses the event metrics." />`}
      ${/* without xG the tiles say what is known: how often he scores, shoots, sets up a shot and plays */""}
      <${Stat} label="Goals" value=${t.goals} sub=${!rated ? `${nf((t.goals * 90) / Math.max(1, p.minutes), 2)} per 90` : part ? `${nf(t.xg, 1)} xG in his first ${int(part)} min` : `${nf(t.xg, 1)} xG · ${signed(t.g_xg, 1)}`} tone=${part ? "" : t.g_xg > 1 ? "up" : t.g_xg < -1 ? "down" : ""} />
      <${Stat} label="Assists" value=${t.assists} sub=${!rated ? `${nf((t.kp * 90) / Math.max(1, p.minutes), 1)} key passes per 90` : part ? `${nf(t.xa, 1)} xA in his first ${int(part)} min` : `${nf(t.xa, 1)} xA`} />
      ${rated ? html`<${Stat} label="npxG + xA per 90" value=${contrib ? nf(contrib.value, 2) : "–"} sub=${contrib?.pct != null ? `${ordinal(Math.round(contrib.pct))} percentile` : ""} />
      <${Stat} label="Share of team chain" value=${pct(detail.team_context.chain_share)} sub=${`${pct(detail.team_context.share_npxg)} of team npxG`} title="How much of the team's attacking play runs through him" />`
        : html`<${Stat} label="Shots per 90" value=${nf((t.shots * 90) / Math.max(1, p.minutes), 1)} sub=${`${plural(t.shots, "shot")} in all`} />
      <${Stat} label="Minutes per game" value=${nf(p.minutes / Math.max(1, p.games), 0)} sub=${`${int(p.minutes)} in ${plural(p.games, "game")}`} />`}
    </div>
    <${Tabs} tabs=${tabs} value=${tab} onChange=${(v) => setQuery({ tab: v === "profile" ? null : v }, { replace: false })} label="Player sections" />

    ${tab === "profile" ? html`<div class="stack">
      ${/* the findings open the Profile, as they open a team's Overview: on the other tabs they pushed the tab's own content below the fold */""}
      <${Insights} items=${insights} scope=${dScope} limit=${3} expandable />
      <div class=${"grid fill " + (slices.length >= 8 ? "cols-2" : "cols-wide-narrow")}>
        ${slices.length >= 8 ? html`<${Card} title="Profile at a glance" sub=${`Where he stands among the ${p.pool_n} ${detail.group_label.toLowerCase()}s in the ${dScope.league_name} with at least ${dScope.pool_minutes} minutes, on ${slices.length} measures. A slice that reaches the rim is the best of them; the dashed ring is the typical one.`}>
          <${Pizza} slices=${slices} valueOf=${(x) => metricValue(x, x.value)} peers=${`${detail.group_label.toLowerCase()}s`} poolN=${p.pool_n} />
        </${Card}>` : null}
        <${Card} title=${`Against ${detail.group_label.toLowerCase()}s with enough minutes`} sub=${`Compared with the ${p.pool_n} ${detail.group_label.toLowerCase()}s in the ${dScope.league_name} who have played at least ${dScope.pool_minutes} minutes. A full bar is the best of them, the tick the typical one; “72” means better than 72 of every 100.`}>
          ${profile.length ? html`<${PercentileBars} axis items=${profile.map((x) => ({ key: x.key, label: x.short, pct: x.pct, raw: metricValue(x, x.value),
            tip: html`<${Tip} title=${x.label} sub=${readBar(x, `${detail.group_label.toLowerCase()}s`) || `${detail.group_label}s with enough minutes`} rows=${[{ label: "Value", value: metricValue(x, x.value) }, { label: "Percentile", value: x.pct == null ? "–" : Math.round(x.pct) }, { label: "Rank", value: x.rank ? `${x.rank} of ${p.pool_n}` : "–" }]} />` }))} />` : html`<${EmptyState} compact title="Not ranked" text="Goalkeepers and players under the minute threshold are not ranked." />`}
        </${Card}>
      </div>
      <${Outcomes} d=${detail} />
      <${EventNote} ev=${detail.events} />
      ${detail.blocks.length ? html`<${AllMetrics} blocks=${detail.blocks} group=${detail.group_label.toLowerCase()} catalog=${metaState.catalog} pool=${{ n: p.pool_n, minutes: dScope.pool_minutes, league: dScope.league_name }} onTrend=${(k) => setQuery({ tab: "trend", tm: k })} />` : null}
      ${/* how he was classified is reference, not a finding: it closes the page */""}
      <${RoleFacts} d=${detail} ctx=${metaState.catalog} />
    </div>` : null}
    ${tab === "trend" ? html`<${PlayerTrend} id=${id} league=${dScope.league} defaultSeason=${mapSeason} career=${detail.career_own ? detail.career : []} group=${p.group} groupLabel=${detail.group_label} catalog=${metaState.catalog} />` : null}
    ${tab === "maps" ? html`<${PlayerMaps} id=${id} league=${dScope.league} season=${mapSeason} />` : null}
    ${tab === "matches" ? html`<${PlayerMatches} id=${id} league=${dScope.league} season=${mapSeason} />` : null}
    ${tab === "running" ? (detail.running?.available ? html`<${PlayerRunning} d=${detail} league=${dScope.league} season=${mapSeason} />`
      : html`<${Card} title="Running"><${EmptyState} compact icon="clock" title="No running data for him here" text="Running data comes from Sofascore's tracking, for the Premier League and Serie A, and only where you have Sofascore's consent (see the Data page)." /></${Card}>`) : null}
    ${tab === "finishing" ? html`<div class="stack" style=${{ "--gap": "16px" }}><${Finishing} d=${detail} /><${PlayerGoalMouth} id=${id} league=${dScope.league} season=${mapSeason} name=${detail.player?.name} /></div>` : null}
    ${tab === "seasons" ? html`<${Seasons} career=${detail.career} own=${detail.career_own} />` : null}
    ${tab === "similar" ? html`<${Similar} d=${{ ...d, scope: dScope, similar: d.similar }} scope=${scope} meta=${meta} id=${id} />` : null}
  `;
}

export default function Player({ params }) {
  const scope = useScope();
  const { query } = useLocation();
  const id = Number(params.id);
  const league = query.league || scope.league;
  const season = query.season || scope.season;
  const span = Number(query.span || 1);
  const [resolved, setResolved] = useState(null);
  const seasons = span > 1 && resolved ? Array.from({ length: span }, (_, i) => resolved - i) : undefined;
  const q = useApi(`/api/player/${id}`, { league, season: seasons ? undefined : season, seasons });
  useEffect(() => { const s = q.data?.scope?.seasons; if (s?.length === 1) setResolved(s[0]); }, [q.data?.scope?.seasons?.join()]);
  const tab = ["trend", "maps", "matches", "running", "finishing", "seasons", "similar"].includes(query.tab) ? query.tab : "profile";
  useDocumentTitle(q.data?.detail?.player?.name || "Player");
  return html`<${Async} q=${q}>${(d) => html`<${PlayerView} d=${d} id=${id} tab=${tab} span=${span} setSpan=${(v) => setQuery({ span: v === "1" ? null : v })} />`}</${Async}>`;
}
