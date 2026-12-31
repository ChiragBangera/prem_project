// Player > Actions led to: what followed each kind of action, match by match, and how it compares with the league.
import { html } from "../lib/html.js";
import { useApi } from "../lib/api.js";
import { setQuery, useLocation } from "../lib/router.js";
import { cls, dateShort, int, nf, ordinal, plural, seasonLabel } from "../lib/format.js";
import { Card, EmptyState, Notice, Segmented, Select, Skeleton, Stat, matchHref, playerHref } from "../ui/common.js";
import { DataTable } from "../ui/table.js";
import { OutcomeCard, ReferenceStrip } from "../ui/outcomes.js";
import {
  baselineSentence, breakdownText, entryShareText, hisText, impactSharePct, kindCounts, leaderVolume, pctText, posLabel,
  qualifiedNote, summaryForKind, xgKnownText, xgText,
} from "../lib/outcomes.js";

const RESULT = { w: "W", d: "D", l: "L" };
const resultLetter = (r) => RESULT[r] || "–";
const shareText = (impact, kind) => {
  const pct = impactSharePct(impact, kind);
  return pct == null ? "–" : `${pct}%`;
};

/** One shared select for the six action kinds. */
function kindPicker(kinds, value, onChange, label = "Kind of action") {
  return html`<${Select} compact label=${label} value=${value} options=${kinds.map((k) => ({ value: k.key, label: k.label }))} onChange=${onChange} />`;
}

const minTitle = (r) => {
  if (!r.events || r.event_minutes == null) return "Min: lineup/appearance minutes";
  if (r.event_only) return `Min: event minutes (${nf(r.event_minutes, 1)}) from the event log, with no matching lineup appearance. Per-90 rates and coverage use event minutes.`;
  return `Min: lineup/appearance minutes; ${nf(r.event_minutes, 1)} event minutes are used for per-90 rates and coverage.`;
};

/** Season (when more than one), date, opponent, result and minutes: shared by the match-by-match and impact tables. */
function matchInfoColumns(d, band) {
  const multiSeason = (d.scope.seasons || []).length > 1;
  return [
    ...(multiSeason ? [{ key: "season", label: "Season", band, value: (r) => r.season, render: (r) => seasonLabel(r.season) }] : []),
    { key: "date", label: "Date", band, firstDir: "desc", value: (r) => r.date, render: (r) => dateShort(r.date) },
    { key: "opp", label: "Opponent", band, value: (r) => r.opp, render: (r) => html`<span><span class="muted xsmall">${r.home ? "vs" : "at"}</span> ${r.opp}</span>` },
    { key: "result", label: "Result", band, value: (r) => r.result, render: (r) => resultLetter(r.result) },
    { key: "minutes", label: "Min", band, num: true, title: "Min: lineup/appearance minutes (event-only rows use event minutes). Per-90 rates and coverage use event minutes.", value: (r) => r.minutes, render: (r) => html`<span title=${minTitle(r)}>${int(r.minutes)}</span>` },
  ];
}

const reportColumn = (d) => ({
  key: "report", label: "", sortable: false,
  render: (r) => (r.match_id ? html`<a class="link xsmall" href=${matchHref(r.match_id, { league: d.scope.league, season: r.season })} onClick=${(e) => e.stopPropagation()}>Match report</a>` : null),
});

/** Why he is not in the leaders table: the role, the event-minute pool or the minimum attempts. */
function notRankedReason(view, baseline) {
  const his = view?.his || {};
  const min = baseline?.min_attempts;
  const unit = baseline?.unit || "";
  const threshold = min == null ? "the minimum attempts" : `at least ${min}${unit ? ` ${unit}` : ""}`;
  if (his.role_applies === false) return "Not ranked: this role is not ranked here";
  if (his.in_pool === false) return "Not ranked: needs more event minutes (event-minute pool)";
  if (his.meets_min === false) return `Not ranked: needs ${threshold}`;
  if (min == null) return "Not ranked: needs the event-minute pool and minimum attempts";
  return `Not ranked: needs the event-minute pool and ${threshold}`;
}

/** The match-by-match breakdown for one kind, with a season total that reconciles with the summary card. */
function MatchByMatch({ d, ok, kind, setOk }) {
  const counts = (r) => (r.events && r.counters ? kindCounts(kind, r.counters) : null);
  const dash = html`<span class="muted">–</span>`;
  const cols = [
    ...matchInfoColumns(d),
    {
      key: "total", label: "Total", num: true,
      title: `${kind.label} in the match.`,
      value: (r) => counts(r)?.n ?? null,
      render: (r) => {
        const c = counts(r);
        return c ? c.n : html`<span class="muted xsmall">no event data</span>`;
      },
    },
    {
      key: "shot", label: "Came to a shot", num: true,
      title: "His side took a shot after it (or won a corner, free kick or penalty that did).",
      value: (r) => counts(r)?.shot ?? null,
      render: (r) => (counts(r) ? counts(r).shot : dash),
    },
    {
      key: "share", label: "Share", num: true,
      title: "The share of this kind of action that came to a shot.",
      value: (r) => {
        const c = counts(r);
        return c && c.shotShare != null ? c.shotShare : null;
      },
      render: (r) => {
        const c = counts(r);
        if (!c || c.shotShare == null) return dash;
        const few = c.n < 5;
        return html`<span class=${cls(few && "small-share")} title=${few ? "Too few to read a share from" : undefined}>${pctText(c.shotShare)}</span>`;
      },
    },
    ...(kind.counters.lost ? [{
      key: "lost", label: "Lost within 3 actions", num: true,
      title: "His side lost the ball within three more actions after it.",
      value: (r) => counts(r)?.lost ?? null,
      render: (r) => (counts(r) ? (counts(r).lost ?? "–") : dash),
    }] : []),
    {
      key: "other", label: kind.counters.lost ? "Neither" : "Did not come to a shot", num: true,
      title: kind.counters.lost ? "Neither came to a shot nor was lost within three actions." : "The move did not come to a shot.",
      value: (r) => counts(r)?.other ?? null,
      render: (r) => (counts(r) ? counts(r).other : dash),
    },
    reportColumn(d),
  ];
  const item = summaryForKind(d.summary, ok);
  const total = item ? breakdownText(item) : "";
  return html`<${Card} flush title="Match by match"
    sub="What each kind of action led to in every match he played. A match with no event data says so, never zero; the season total under the table matches the summary above."
    actions=${kindPicker(d.kinds, ok, setOk)}>
    <${DataTable} columns=${cols} rows=${d.matches} rowKey=${(r) => r.i} initialSort=${{ key: "date", dir: "desc" }} dense
      caption=${`${kind.label}, match by match`} rowClass=${(r) => (r.events ? "" : "row-muted")} />
    <div class="table-total xsmall">${total ? `Season total: ${total}` : "Season total: no actions of this kind in the event data."}</div>
  </${Card}>`;
}

/** His moves' shots and xG match by match, against his side's whole-match totals. */
function Impact({ d }) {
  const imp = d.summary.impact || {};
  const eventRows = d.matches.filter((m) => m.events);
  const shotRows = eventRows.filter((m) => m.impact && m.impact.shots != null);
  const hasShotData = shotRows.length > 0;
  const partialCoverage = hasShotData && shotRows.length < eventRows.length;
  const coverageNote = !hasShotData
    ? "No shot impact data for these matches: shots, xG and shares are unavailable. Moves lost and ended still come from the event counters."
    : partialCoverage
      ? `Shot and xG totals are from ${shotRows.length} of ${eventRows.length} matches with shot data; the others are shown as –.`
      : null;
  const per90 = (n) => (d.player.minutes ? nf((n * 90) / d.player.minutes, 1) : "–");
  const shotsSub = !hasShotData
    ? "no shot impact data"
    : imp.xg != null
      ? `xG ${xgText(imp.xg)} · ${xgKnownText(imp.xg_known, imp.shots)}`
      : "no xG yet";
  const dash = html`<span class="muted">–</span>`;
  const cols = [
    ...matchInfoColumns(d, "Match"),
    {
      key: "moves", label: "Moves", band: "Moves he was part of", num: true,
      value: (r) => (r.events ? (r.impact?.moves ?? r.counters?.mv_in ?? null) : null),
      render: (r) => (r.events ? (r.impact?.moves ?? r.counters?.mv_in ?? "–") : html`<span class="muted xsmall">no event data</span>`),
    },
    {
      key: "moves_shot", label: "Moves → shot", band: "Moves he was part of", num: true,
      value: (r) => (r.events ? (r.impact?.moves_shot ?? r.counters?.mv_shot_in ?? null) : null),
      render: (r) => (r.events ? (r.impact?.moves_shot ?? r.counters?.mv_shot_in ?? "–") : dash),
    },
    {
      key: "shots", label: "Shots (unique)", band: "Moves he was part of", num: true,
      value: (r) => (r.events ? (r.impact?.shots ?? null) : null),
      render: (r) => (r.events && r.impact?.shots != null ? r.impact.shots : dash),
    },
    {
      key: "xg", label: "xG", band: "Moves he was part of", num: true,
      value: (r) => (r.events ? (r.impact?.xg ?? null) : null),
      render: (r) => {
        if (!r.events || !r.impact || r.impact.shots == null) return dash;
        return html`${xgText(r.impact.xg)}${r.impact.xg != null ? html` <span class="muted xsmall">${xgKnownText(r.impact.xg_known, r.impact.shots)}</span>` : null}`;
      },
    },
    {
      key: "shot_share", label: "Share of his side's shots", band: "Team context", num: true,
      value: (r) => (r.events ? (r.impact?.shot_share ?? null) : null),
      render: (r) => {
        if (!r.events || !r.impact) return dash;
        const text = shareText(r.impact, "shot");
        return text === "–" ? dash : text;
      },
    },
    {
      key: "xg_share", label: "Share of his side's known xG", band: "Team context", num: true,
      value: (r) => (r.events ? (r.impact?.xg_share ?? null) : null),
      render: (r) => {
        if (!r.events || !r.impact) return dash;
        const x = r.impact;
        const parts = [];
        if (x.shots != null) parts.push(`his ${x.xg_known ?? 0} of ${x.shots} shots`);
        if (x.side_shots != null) parts.push(`side ${x.side_xg_known ?? 0} of ${x.side_shots} shots`);
        return html`<span title=${parts.length ? parts.join(", ") : undefined}>${shareText(x, "xg")}</span>`;
      },
    },
    {
      key: "moves_lost", label: "Moves he lost", band: "Lost and won", num: true,
      value: (r) => (r.events ? (r.impact?.moves_lost ?? r.counters?.mv_lost ?? null) : null),
      render: (r) => (r.events ? (r.impact?.moves_lost ?? r.counters?.mv_lost ?? "–") : dash),
    },
    {
      key: "moves_broken", label: "Opponents' moves he ended", band: "Lost and won", num: true,
      value: (r) => (r.events ? (r.impact?.moves_broken ?? r.counters?.mv_broken ?? null) : null),
      render: (r) => (r.events ? (r.impact?.moves_broken ?? r.counters?.mv_broken ?? "–") : dash),
    },
    reportColumn(d),
  ];
  return html`<${Card} flush title="His impact on each match"
    sub="The shots and xG from moves he was part of, against his side's totals in the same matches.">
    <div class="impact-body">
      <div class="tiles impact-tiles">
        <${Stat} label="Shots from his moves" value=${hasShotData ? int(imp.shots ?? 0) : "–"} sub=${shotsSub}
          title="The shots his side took after moves he was part of." />
        <${Stat} label="xG from his moves" value=${hasShotData ? xgText(imp.xg) : "–"} sub=${hasShotData ? xgKnownText(imp.xg_known ?? 0, imp.shots ?? 0) : "no shot impact data"}
          title="Understat's xG for the shots his moves came to." />
        <${Stat} label="Share of his side's shots" value=${hasShotData ? shareText(imp, "shot") : "–"} sub=${hasShotData ? "team context" : "no shot impact data"}
          title="His side's shots after his moves as a share of all its shots in those matches." />
        <${Stat} label="Moves lost / ended per 90" value=${`${per90(d.summary.lost)} / ${per90(d.summary.broken)}`} sub="per 90 of event minutes"
          title="Moves that ended with him losing the ball, and opponents' moves he ended, per 90 minutes of event data." />
      </div>
      ${coverageNote ? html`<p class="impact-coverage xsmall muted">${coverageNote}</p>` : null}
    </div>
    <${DataTable} columns=${cols} rows=${d.matches} rowKey=${(r) => r.i} initialSort=${{ key: "date", dir: "desc" }} dense
      caption="His impact on each match" rowClass=${(r) => (r.events ? "" : "row-muted")} />
    <div class="card-foot xsmall">Team context is his side's whole-match total, including the minutes he was off the pitch. Moves → shot counts moves while Shots (unique) counts the shots those moves came to once, so a corner won and the corner taken can be two moves to one shot.</div>
  </${Card}>`;
}

/** Every kind of action against qualified role and league peers, shot view or lost view. */
function Compare({ d, oc, setOc }) {
  const rows = [];
  for (const baseline of Object.values(d.baselines || {})) {
    const view = baseline[oc];
    if (!view) continue;
    const his = view.his || {};
    const note = qualifiedNote(view, baseline);
    const pctLabel = his.pct != null ? `${ordinal(Math.round(his.pct))} pct` : (note || "–");
    const pctTitle = his.pct != null
      ? (oc === "lost"
        ? `His loss rate is lower than ${Math.round(his.pct)}% of role peers with enough event data; lower is better`
        : `His share is higher than ${Math.round(his.pct)}% of role peers with enough event data`)
      : (note || (his.qualified ? "No percentile for this view" : "Not ranked"));
    const hisFraction = his.n > 0 && Number.isFinite(his.num) ? his.num / his.n : his.value;
    const best = view.league?.best || null;
    const bestCount = best ? (best.shot ?? best.lost) : null;
    const bestFraction = best && best.n > 0 && Number.isFinite(bestCount) ? bestCount / best.n : best?.value;
    rows.push(html`<div class="cmp-row" key=${baseline.key}>
      <span class="cmp-label">${baseline.label}${baseline.estimate ? " (estimate)" : ""}</span>
      <span class="cmp-his">${hisText(view, baseline)}</span>
      <span class=${cls("cmp-pct", his.pct == null && "muted")} title=${pctTitle}>${pctLabel}</span>
      <${ReferenceStrip} his=${hisFraction} p25=${view.league?.p25} median=${view.league?.median} p75=${view.league?.p75}
        best=${bestFraction} name=${best?.name} unit=${baseline.unit} lowerIsBetter=${oc === "lost"} />
      <p class="cmp-sentence xsmall muted">${baselineSentence(baseline, { groupLabel: d.player.group_label, view: oc })}</p>
    </div>`);
  }
  return html`<${Card} title="Compared with the league"
    sub="Each kind of action against qualified role and league peers: what he did, where he stands, and the spread of qualified peers. Lower is better for lost within 3 actions."
    actions=${html`<${Segmented} small label="What came of it" value=${oc} onChange=${setOc}
      options=${[{ value: "shot", label: "Came to a shot" }, { value: "lost", label: "Lost within 3 actions" }]} />`}>
    ${rows.length ? html`<div class="cmp-rows">${rows}</div>` : html`<${EmptyState} compact title="No comparison to show" text="None of the action kinds has a baseline for this view yet." />`}
    <p class="cmp-note xsmall muted">The shaded band is the middle half of qualified peers (25th to 75th percentile), the line the median, the ring the league's best, and the blue dot him. A player is qualified with enough event minutes and attempts.</p>
  </${Card}>`;
}

/** The top qualified players for the picked kind; his own place when he is not in the top ten. */
function Leaders({ d, ok, kind, setOk, oc, setOc }) {
  const baseline = d.baselines?.[ok] || null;
  const lv = oc === "lost" && baseline?.lost ? "lost" : "shot";
  const view = baseline ? baseline[lv] : null;
  const leaders = view?.leaders || [];
  const league = view?.league ?? null;
  const his = view?.his || null;
  const inLeaders = Boolean(his && leaders.some((e) => e.id === d.player.id));
  const seasons = d.scope.seasons || [];
  const season = seasons.length ? Math.max(...seasons) : undefined;
  const span = seasons.length > 1 ? seasons.length : undefined;
  const cols = [
    { key: "rank", label: "Rank", num: true, value: (e) => e.rank, render: (e) => e.rank },
    {
      key: "player", label: "Player", value: (e) => e.name,
      render: (e) => html`<a class="link" href=${playerHref(e.id, { league: d.scope.league, season, span })} onClick=${(ev) => ev.stopPropagation()}>${e.name}</a>`,
    },
    { key: "team", label: "Team", value: (e) => e.team, render: (e) => e.team },
    { key: "role", label: "Role", value: (e) => posLabel(e.group), render: (e) => posLabel(e.group) },
    { key: "share", label: "Share", num: true, value: (e) => e.value, render: (e) => entryShareText(e) },
    { key: "volume", label: "Volume", num: true, value: (e) => (lv === "lost" ? e.lost : e.shot) ?? 0, render: (e) => leaderVolume(e, baseline?.unit) },
  ];
  let status = null;
  if (!view || league == null) status = html`<p class="muted">Not enough qualified players yet.</p>`;
  else if (!leaders.length) status = html`<p class="muted">No qualified players yet.</p>`;
  else if (his?.qualified && his.rank != null && !inLeaders) {
    status = html`<p class="his-place">His place: ${ordinal(his.rank)} of ${league.n} · ${hisText(view, baseline)}</p>`;
  } else if (his?.qualified && inLeaders) status = null;
  else status = html`<p class="muted">${notRankedReason(view, baseline)}</p>`;
  return html`<${Card} flush title="League leaders"
    sub=${`Top qualified players by share${lv === "lost" ? " lost within 3 actions (lowest is best)" : " that came to a shot"}.`}
    actions=${html`<div class="row wrap" style=${{ gap: "8px" }}>
      ${kindPicker(d.kinds, ok, setOk)}
      <${Segmented} small label="What came of it" value=${lv} onChange=${setOc} options=${[
        { value: "shot", label: "Came to a shot" },
        { value: "lost", label: "Lost within 3 actions", disabled: !kind.counters.lost, title: !kind.counters.lost ? `Lost within 3 actions is not counted for ${kind.label}` : undefined },
      ]} />
    </div>`}>
    ${leaders.length ? html`<${DataTable} columns=${cols} rows=${leaders} rowKey=${(r) => `${r.rank}-${r.id}`} dense
      caption=${`League leaders: ${baseline?.label || kind.label}`} rowClass=${(r) => (r.is_player ? "his-row" : "")} />` : null}
    <div class="card-foot xsmall leaders-foot">
      ${status}
      <p class="muted">Ranked by raw share among qualified players (event-minute pool + minimum attempts). The percentile in the comparison card uses the registry's small-sample-adjusted ranking.</p>
    </div>
  </${Card}>`;
}

function OutcomesView({ d, query }) {
  const kinds = d.kinds;
  const defaultKind = kinds.find((k) => (summaryForKind(d.summary, k.key)?.n || 0) > 0)?.key || kinds[0].key;
  const ok = kinds.some((k) => k.key === query.ok) ? query.ok : defaultKind;
  const kind = kinds.find((k) => k.key === ok) || kinds[0];
  const setOk = (k) => setQuery({ ok: k === defaultKind ? null : k });
  const oc = query.oc === "lost" ? "lost" : "shot";
  const setOc = (v) => setQuery({ oc: v === "shot" ? null : v });
  const c = d.coverage || {};
  const coverageText = `Event data covers ${c.roster_events} of his ${c.appearances} appearances`
    + (c.no_events ? ` (${c.no_events} without event data are shown as "no event data")` : "") + "."
    + (c.event_only > 0 ? ` Plus ${plural(c.event_only, "match", "matches")} from the event log without a matching lineup appearance.` : "");
  const hasItems = Boolean(d.summary?.items?.length);
  return html`<div class="stack" style=${{ "--gap": "16px" }}>
    ${d.scope?.note ? html`<${Notice} icon="info">${d.scope.note}</${Notice}>` : null}
    ${hasItems
      ? html`<${OutcomeCard} o=${{ ...d.summary, baselines: d.baselines }} events=${{ minutes: d.player.minutes, matches: c.events ?? d.player.matches }}
          groupLabel=${d.player.group_label} coverage=${coverageText} showAction=${false} />`
      : html`<${Card} title="What his actions led to">
          <p class="outcome-coverage xsmall muted">${coverageText}</p>
          <p class="xsmall muted">No progressive passes, carries, take-ons, crosses or final-third entries were recorded for him in the event data; his moves and impact are listed below.</p>
        </${Card}>`}
    <${MatchByMatch} d=${d} ok=${ok} kind=${kind} setOk=${setOk} />
    <${Impact} d=${d} />
    <${Compare} d=${d} oc=${oc} setOc=${setOc} />
    <${Leaders} d=${d} ok=${ok} kind=${kind} setOk=${setOk} oc=${oc} setOc=${setOc} />
  </div>`;
}

/**
 * Player > Actions led to. `profile` is the profile payload; the endpoint answers with the breakdown he can check against
 * the profile, every match with its event counters and impact, and the qualified role and league baselines.
 */
export function PlayerOutcomes({ id, profile }) {
  const { query } = useLocation();
  const seasons = profile.scope.seasons || [];
  const season = seasons.length ? String(Math.max(...seasons)) : undefined;
  const q = useApi(`/api/player/${id}/outcomes`, { league: profile.scope.league, season, seasons }, { keepPrevious: false });
  const d = q.data;
  if (q.error && !d) {
    return html`<${Card}><${EmptyState} icon="alert" title="This view could not load" text=${q.error.message}
      action=${q.error.hint ? html`<p class="muted small">${q.error.hint}</p>` : null} /></${Card}>`;
  }
  if (!d) return html`<div aria-busy="true" aria-label="Loading"><${Skeleton} h=${420} /></div>`;
  if (!d.available) {
    return html`<${Card}><${EmptyState} compact icon="calendar" title="Nothing to show yet" text=${d.reason}
      action=${html`<a class="btn quiet" href="#/data">Open the Data page</a>`} /></${Card}>`;
  }
  return html`<${OutcomesView} d=${d} query=${query} />`;
}
