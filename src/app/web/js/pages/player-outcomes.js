// Player > Actions led to: what followed each kind of action, match by match, and how it compares with the league.
import { html } from "../lib/html.js";
import { useApi } from "../lib/api.js";
import { setQuery, useLocation } from "../lib/router.js";
import { cls, dateShort, int, nf, ordinal } from "../lib/format.js";
import { Card, EmptyState, Notice, Segmented, Select, Skeleton, Stat, matchHref, playerHref } from "../ui/common.js";
import { DataTable } from "../ui/table.js";
import { OutcomeCard, ReferenceStrip } from "../ui/outcomes.js";
import {
  adjustedPercentile, countShare, coverageSummary, entryShareText, hisText, impactSharePct, kindCounts, leaderVolume,
  normalizeItem, pctText, posLabel, shortSeason, spanTotalLabel, summaryForKind, xgImpact,
} from "../lib/outcomes.js";

const RESULT = { w: "W", d: "D", l: "L" };
const resultLetter = (r) => RESULT[r] || "–";
const shareText = (impact, kind) => {
  const pct = impactSharePct(impact, kind);
  return pct == null ? "–" : `${pct}%`;
};
const bestVolume = (entry) => `${entry?.shot ?? entry?.lost ?? 0}/${entry?.n ?? 0}`;

/** One shared select for the six action kinds. */
function kindPicker(kinds, value, onChange, label = "Kind of action") {
  return html`<${Select} compact label=${label} value=${value} options=${kinds.map((k) => ({ key: k.key, value: k.key, label: k.label }))} onChange=${onChange} />`;
}

const minTitle = (r) => {
  if (!r.events || r.event_minutes == null) return "Min: lineup/appearance minutes";
  if (r.event_only) return `Min: event minutes (${nf(r.event_minutes, 1)}) from the event log, with no matching lineup appearance. Per-90 rates and coverage use event minutes.`;
  return `Min: lineup/appearance minutes; ${nf(r.event_minutes, 1)} event minutes are used for per-90 rates and coverage.`;
};

/** One sticky fixture column: date and opponent stay identifiable while the table scrolls, with a short year on multi-season rows. */
function fixtureColumn(d, band) {
  const multiSeason = (d.scope.seasons || []).length > 1;
  return {
    key: "date", label: "Match", band, sticky: true,
    sorts: [
      { key: "date", label: "Date", value: (r) => r.date, firstDir: "desc" },
      { key: "opp", label: "Opponent", value: (r) => r.opp, firstDir: "asc" },
    ],
    render: (r) => html`<span class="fx-cell">
      ${multiSeason && r.season != null ? html`<span class="fx-season muted">${shortSeason(r.season)}</span> ` : null}
      <span class="fx-date">${dateShort(r.date) || "–"}</span>
      <span class="fx-opp"><span class="muted">${r.home ? "vs" : "at"}</span> ${r.opp || "–"}</span>
      ${r.event_only ? html` <span class="fx-event" title="Event-log match without a listed lineup appearance">event-only</span>` : null}
    </span>`,
  };
}

/** Result and minutes: shared by the match-by-match and impact tables. */
function matchInfoColumns(d, band) {
  return [
    fixtureColumn(d, band),
    { key: "result", label: "Result", band, value: (r) => r.result, render: (r) => resultLetter(r.result) },
    {
      key: "minutes", label: "Min", band, num: true,
      title: "Min: lineup/appearance minutes (event-only rows use event minutes). Per-90 rates and coverage use event minutes.",
      value: (r) => r.minutes,
      render: (r) => html`<span title=${minTitle(r)}>${int(r.minutes)}</span>`,
    },
  ];
}

const reportColumn = (d, band) => ({
  key: "report", label: "", sortable: false, ...(band !== undefined ? { band } : {}),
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

/** Contribution summary and coverage first: the four existing impact stats, then event coverage against profile games. */
function ContributionSummary({ d, profile }) {
  const imp = d.summary?.impact || {};
  const eventRows = d.matches.filter((m) => m.events);
  const shotRows = eventRows.filter((m) => m.impact && m.impact.shots != null);
  const hasShotData = shotRows.length > 0;
  const partial = hasShotData && shotRows.length < eventRows.length;
  const xg = xgImpact(imp, { available: hasShotData });
  const per90 = (n) => (d.player.minutes ? nf((n * 90) / d.player.minutes, 1) : "–");
  const cov = coverageSummary({
    coverage: d.coverage,
    matches: d.matches,
    seasons: d.scope?.seasons,
    profileGames: profile?.detail?.player?.games,
    profileSeasons: profile?.scope?.seasons,
  });
  const profileSub = cov.profileTotal == null
    ? "not available"
    : !cov.profileSameScope
      ? "different scope"
      : cov.listedExceedsProfile
        ? "listed > profile"
        : `${cov.profileNotListed} not listed`;
  const profileWarn = cov.profileTotal != null && (!cov.profileSameScope || cov.listedExceedsProfile);
  const missingText = cov.missingSeasons.length
    ? `missing ${cov.missingSeasons.map((s) => shortSeason(s)).join(", ")}`
    : cov.seasonCount ? "all selected seasons" : "no seasons";
  const coverageNote = !hasShotData
    ? "No shot impact data"
    : partial
      ? `Shot impact data: ${shotRows.length} of ${eventRows.length} matches with shot data`
      : null;
  return html`<${Card} class="contrib-card" title="Contribution summary">
    <div class="contrib-body">
      <div class="cov-strip" role="group" aria-label="Event data coverage">
        <div class="cov-cell cov-event-rows" title="Every match row with event data: listed appearances plus event-only rows, counted once">
          <span class="cov-label">Event rows</span><b class="cov-value num">${int(cov.eventRows)}</b><span class="cov-sub xsmall muted">listed + event-only</span>
        </div>
        <div class="cov-cell cov-listed" title="Lineup/appearance rows listed in the table, with or without event data">
          <span class="cov-label">Listed appearances</span><b class="cov-value num">${int(cov.listed)}</b><span class="cov-sub xsmall muted">${int(cov.listedWithEvents)} with events · ${int(cov.listedNoEvents)} without</span>
        </div>
        <div class="cov-cell cov-event-only" title="Event-log matches without a listed lineup appearance; unlinked records are included">
          <span class="cov-label">Event-only</span><b class="cov-value num">${int(cov.eventOnly)}</b><span class="cov-sub xsmall muted">unlinked included</span>
        </div>
        <div class="cov-cell cov-profile-games" title="Profile total across the selected span; listed appearances are only compared when the scope matches">
          <span class="cov-label">Profile games</span><b class="cov-value num">${cov.profileTotal == null ? "–" : int(cov.profileTotal)}</b><span class=${cls("cov-sub xsmall", profileWarn ? "warn-text" : "muted")}>${profileSub}</span>
        </div>
        <div class="cov-cell cov-seasons" title="Seasons with at least one match row with event data, out of the selected seasons">
          <span class="cov-label">Seasons with events</span><b class="cov-value num">${cov.representedCount} / ${cov.seasonCount}</b><span class="cov-sub xsmall muted">${missingText}</span>
        </div>
      </div>
      <div class="tiles impact-tiles">
        <${Stat} label="Shots from his moves" value=${hasShotData ? int(imp.shots ?? 0) : "–"}
          sub=${!hasShotData ? "no shot impact data" : (imp.shots ?? 0) === 0 ? "no shots from his moves" : "moves he was part of"}
          title="Involvement: the shots his side took after moves he was part of." />
        <${Stat} label="xG from his moves" value=${hasShotData ? xg.value : "–"} sub=${xg.note}
          title="Understat's shot xG for the shots his moves came to; unknown xG is never shown as zero." />
        <${Stat} label="Share of his side's shots" value=${hasShotData ? shareText(imp, "shot") : "–"}
          sub=${hasShotData ? "whole team · all minutes" : "no shot impact data"}
          title="His side's whole-match shots after moves he was part of, including minutes he was off the pitch." />
        <${Stat} label="Moves lost / ended per 90" value=${`${per90(d.summary.lost)} / ${per90(d.summary.broken)}`} sub="per 90 event minutes"
          title="Moves that ended with him losing the ball, and opponents' moves he ended, per 90 minutes of event data." />
      </div>
      ${coverageNote ? html`<p class="impact-coverage xsmall muted">${coverageNote}</p>` : null}
    </div>
  </${Card}>`;
}

/** The match-by-match breakdown for one kind, with a reconciled total whose label names the season span. */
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
      key: "shot", label: "Shot", num: true,
      title: "Came to a shot: the move ended in a shot, or won a corner, free kick or penalty that did.",
      value: (r) => counts(r)?.shot ?? null,
      render: (r) => (counts(r) ? counts(r).shot : dash),
    },
    {
      key: "share", label: "Share", num: true,
      title: "Share of this kind of action that came to a shot. Shares from under 5 actions are faded.",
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
      key: "lost", label: "Lost ≤3", num: true,
      title: "His side lost the ball within three more actions after it (team loss, not necessarily his error).",
      value: (r) => counts(r)?.lost ?? null,
      render: (r) => (counts(r) ? (counts(r).lost ?? "–") : dash),
    }] : []),
    {
      key: "other", label: kind.counters.lost ? "Neither" : "No shot", num: true,
      title: kind.counters.lost ? "Neither came to a shot nor was lost within three actions." : "Did not come to a shot (shot-only remainder).",
      value: (r) => counts(r)?.other ?? null,
      render: (r) => (counts(r) ? counts(r).other : dash),
    },
    reportColumn(d),
  ];
  const item = summaryForKind(d.summary, ok);
  const total = item ? normalizeItem(item) : null;
  const seasons = (d.scope.seasons || []).length;
  return html`<${Card} flush title="Match by match" actions=${kindPicker(d.kinds, ok, setOk)}>
    <${DataTable} columns=${cols} rows=${d.matches} rowKey=${(r) => r.i} initialSort=${{ key: "date", dir: "desc" }} dense maxHeight="460px"
      caption=${`${kind.label}, match by match`} rowClass=${(r) => (r.events ? "" : "row-muted")} />
    <div class="table-total xsmall">
      <b class="tt-label">${spanTotalLabel(seasons)}</b>
      ${total ? html`
        <span class="tt-item"><span class="muted">Total</span> <b class="num">${int(total.n)}</b></span>
        <span class="tt-item"><span class="muted">Shot</span> <b class="num">${countShare(total.shot, total.n).text}</b></span>
        ${total.lost != null
          ? html`<span class="tt-item"><span class="muted">Lost ≤3</span> <b class="num">${countShare(total.lost, total.n).text}</b></span>
              <span class="tt-item"><span class="muted">Neither</span> <b class="num">${countShare(total.other, total.n).text}</b></span>`
          : html`<span class="tt-item"><span class="muted">No shot</span> <b class="num">${countShare(total.other, total.n).text}</b></span>`}
        <span class="tt-note muted">shares under 5 actions faded</span>`
        : html`<span class="tt-item muted">No actions of this kind in the event data</span>`}
    </div>
  </${Card}>`;
}

/** His moves' shots and xG match by match, against his side's whole-match totals. Headline stats live in the top summary. */
function Impact({ d }) {
  const dash = html`<span class="muted">–</span>`;
  const cols = [
    ...matchInfoColumns(d, "Match"),
    {
      key: "moves", label: "Moves", band: "Moves he was part of", num: true,
      title: "Moves he was part of.",
      value: (r) => (r.events ? (r.impact?.moves ?? r.counters?.mv_in ?? null) : null),
      render: (r) => (r.events ? (r.impact?.moves ?? r.counters?.mv_in ?? "–") : html`<span class="muted xsmall">no event data</span>`),
    },
    {
      key: "moves_shot", label: "Moves → shot", band: "Moves he was part of", num: true,
      title: "Moves that came to a shot (counts moves).",
      value: (r) => (r.events ? (r.impact?.moves_shot ?? r.counters?.mv_shot_in ?? null) : null),
      render: (r) => (r.events ? (r.impact?.moves_shot ?? r.counters?.mv_shot_in ?? "–") : dash),
    },
    {
      key: "shots", label: "Shots", band: "Moves he was part of", num: true,
      title: "Shots (unique): the shots those moves came to, counted once.",
      value: (r) => (r.events ? (r.impact?.shots ?? null) : null),
      render: (r) => (r.events && r.impact?.shots != null ? r.impact.shots : dash),
    },
    {
      key: "xg", label: "xG", band: "Moves he was part of", num: true,
      title: "Understat shot xG for the shots those moves came to.",
      value: (r) => (r.events ? (r.impact?.xg ?? null) : null),
      render: (r) => {
        if (!r.events || !r.impact || r.impact.shots == null) return dash;
        const x = xgImpact(r.impact, { available: true });
        if (x.state === "no-shots") return html`<span class="muted" title="No shots from his moves">–</span>`;
        if (x.state === "no-xg") return html`<span class="muted" title="No Understat xG recorded for these shots">no xG yet</span>`;
        return html`${x.value} <span class="muted xsmall" title=${`known for ${r.impact.xg_known ?? 0} of ${r.impact.shots} shots`}>known ${r.impact.xg_known ?? 0}/${r.impact.shots}</span>`;
      },
    },
    {
      key: "shot_share", label: "Shot share", band: "Team context · whole match", num: true,
      title: "Share of his side's shots in the whole match, including minutes he was off the pitch.",
      value: (r) => (r.events ? (r.impact?.shot_share ?? null) : null),
      render: (r) => {
        if (!r.events || !r.impact) return dash;
        const text = shareText(r.impact, "shot");
        return text === "–" ? dash : text;
      },
    },
    {
      key: "xg_share", label: "xG share", band: "Team context · whole match", num: true,
      title: "Share of his side's known xG in the whole match, including minutes he was off the pitch.",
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
      key: "moves_lost", label: "Lost", band: "Lost / won", num: true,
      title: "Moves he lost (mv_lost): moves that ended with him losing the ball.",
      value: (r) => (r.events ? (r.impact?.moves_lost ?? r.counters?.mv_lost ?? null) : null),
      render: (r) => (r.events ? (r.impact?.moves_lost ?? r.counters?.mv_lost ?? "–") : dash),
    },
    {
      key: "moves_broken", label: "Ended", band: "Lost / won", num: true,
      title: "Opponents' moves he ended (mv_broken).",
      value: (r) => (r.events ? (r.impact?.moves_broken ?? r.counters?.mv_broken ?? null) : null),
      render: (r) => (r.events ? (r.impact?.moves_broken ?? r.counters?.mv_broken ?? "–") : dash),
    },
    reportColumn(d, ""),
  ];
  return html`<${Card} flush title="His impact on each match">
    <${DataTable} columns=${cols} rows=${d.matches} rowKey=${(r) => r.i} initialSort=${{ key: "date", dir: "desc" }} dense compact maxHeight="460px"
      caption="His impact on each match" rowClass=${(r) => (r.events ? "" : "row-muted")} />
    <div class="card-foot xsmall impact-foot">Team shares: whole match, all minutes · Moves → shot counts moves; Shots counts unique shots · Understat xG only, known count shown.</div>
  </${Card}>`;
}

function BestCell({ pool, roleLabel, unit, league = false }) {
  if (!pool || pool.median == null || !pool.best) return html`<span class="muted cmp-none" title="Not enough qualified players">not enough qualified</span>`;
  const best = pool.best;
  const title = league
    ? `League leader: ${best.team ? `${best.name}, ${best.team}` : best.name}, ${entryShareText(best)}, ${leaderVolume(best, unit)}`
    : `Best ${roleLabel}: ${best.name}, ${entryShareText(best)}, ${leaderVolume(best, unit)}`;
  return html`<span class="cmp-best" title=${title}>
    <span class="cmp-med muted">${pctText(pool.median)}</span> <span class="muted">·</span>
    <b>${entryShareText(best)}</b> <span class="cmp-best-name">${best.name}</span>
    <span class="muted xsmall">${bestVolume(best)}</span>
  </span>`;
}

/** Every kind of action against qualified role and league peers: one aligned matrix, shot view or lost view. */
function Compare({ d, oc, setOc }) {
  const groupLabel = d.player.group_label;
  const roleLabel = String(groupLabel || "role").toLowerCase();
  const rows = [];
  for (const baseline of Object.values(d.baselines || {})) {
    const view = baseline[oc];
    if (!view) continue;
    const his = view.his || {};
    const pct = adjustedPercentile(view, baseline, { lowerIsBetter: oc === "lost" });
    const hisFraction = his.n > 0 && Number.isFinite(his.num) ? his.num / his.n : his.value;
    const best = view.league?.best || null;
    const bestCount = best ? (best.shot ?? best.lost) : null;
    const bestFraction = best && best.n > 0 && Number.isFinite(bestCount) ? bestCount / best.n : best?.value;
    const min = baseline.min_attempts;
    const roleN = view.role?.n;
    const leagueN = view.league?.n;
    const poolText = `${roleN ?? "–"} / ${leagueN ?? "–"} · min ${min ?? "–"}`;
    const poolTitle = `Qualified: ${roleN ?? 0} ${roleLabel} · ${leagueN ?? 0} league · min. ${min ?? "–"}${baseline.unit ? ` ${baseline.unit}` : ""}`;
    const actionLabel = baseline.key === "progact_shot_pct" ? "Passes + carries" : baseline.label;
    rows.push(html`<div class="cmp-mrow" role="row" key=${baseline.key} data-key=${baseline.key}>
      <span class="cmp-action" role="cell" title=${baseline.label}>${actionLabel}${baseline.estimate ? html` <span class="oc-est" title="Estimated from the order of events">(est.)</span>` : null}</span>
      <span class="cmp-player num" role="cell">${hisText(view, baseline)}</span>
      <span class="cmp-role" role="cell"><${BestCell} pool=${view.role} roleLabel=${roleLabel} unit=${baseline.unit} /></span>
      <span class="cmp-league" role="cell"><${BestCell} pool=${view.league} roleLabel=${roleLabel} unit=${baseline.unit} league=${true} /></span>
      <span class=${cls("cmp-pct num", pct.state !== "adjusted" && "muted")} role="cell" title=${pct.title} data-state=${pct.state}>${pct.short}</span>
      <span class="cmp-pool" role="cell" title=${poolTitle}>${poolText}</span>
      <span class="cmp-dist" role="cell"><${ReferenceStrip} his=${hisFraction} p25=${view.league?.p25} median=${view.league?.median} p75=${view.league?.p75}
        best=${bestFraction} name=${best?.name} unit=${baseline.unit} lowerIsBetter=${oc === "lost"} /></span>
    </div>`);
  }
  return html`<${Card} title="Compared with the league"
    actions=${html`<${Segmented} small label="What came of it" value=${oc} onChange=${setOc}
      options=${[{ value: "shot", label: "Came to a shot" }, { value: "lost", label: "Lost within 3 actions" }]} />`}>
    ${rows.length ? html`<div class="cmp-matrix" role="table" aria-label="League comparison">
      <div class="cmp-mhead" role="row">
        <span role="columnheader">Action</span>
        <span role="columnheader">Player <span class="muted">n · %</span></span>
        <span role="columnheader">Role med · best</span>
        <span role="columnheader">League med · best</span>
        <span role="columnheader" class="num" title="Adjusted role percentile (shrinkage and shared ties; not a raw share rank)">Adj pct</span>
        <span role="columnheader" title="Qualified pool: role / league · minimum attempts">Pool R/L · min</span>
        <span role="columnheader">Distribution</span>
      </div>
      ${rows}
    </div>` : html`<${EmptyState} compact title="No comparison to show" text="None of the action kinds has a baseline for this view yet." />`}
    <div class="cmp-legend xsmall muted">
      <span class="cmp-key band"></span>middle half 25–75
      <span class="cmp-key median"></span>median
      <span class="cmp-key best"></span>league best
      <span class="cmp-key him"></span>him
      ${oc === "lost" ? html`<span class="cmp-lower">lower is better</span>` : null}
      <span class="cmp-legend-note">Adj pct = adjusted role percentile (shrinkage, shared ties), not raw rank; raw league rank is in the leaders table below.</span>
    </div>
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
    sub=${`Top 10 qualified · raw share${lv === "lost" ? " (lowest is best)" : ""}`}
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
      <p class="muted">Raw league rank: qualified pool + min. attempts. Adjusted role pct (comparison) uses shrinkage and shared ties.</p>
    </div>
  </${Card}>`;
}

function OutcomesView({ d, query, profile }) {
  const kinds = d.kinds;
  const defaultKind = kinds.find((k) => (summaryForKind(d.summary, k.key)?.n || 0) > 0)?.key || kinds[0].key;
  const ok = kinds.some((k) => k.key === query.ok) ? query.ok : defaultKind;
  const kind = kinds.find((k) => k.key === ok) || kinds[0];
  const setOk = (k) => setQuery({ ok: k === defaultKind ? null : k });
  const oc = query.oc === "lost" ? "lost" : "shot";
  const setOc = (v) => setQuery({ oc: v === "shot" ? null : v });
  const c = d.coverage || {};
  const hasItems = Boolean(d.summary?.items?.length);
  return html`<div class="stack" style=${{ "--gap": "16px" }}>
    ${d.scope?.note ? html`<${Notice} icon="info">${d.scope.note}</${Notice}>` : null}
    <${ContributionSummary} d=${d} profile=${profile} />
    ${hasItems
      ? html`<${OutcomeCard} o=${{ ...d.summary, baselines: d.baselines }} events=${{ minutes: d.player.minutes, matches: c.events ?? d.player.matches }}
          groupLabel=${d.player.group_label} showAction=${false} />`
      : html`<${Card} title="What his actions led to">
          <p class="xsmall muted">No recorded progressive passes, carries, take-ons, crosses or final-third entries in the event data.</p>
        </${Card}>`}
    <${Compare} d=${d} oc=${oc} setOc=${setOc} />
    <${MatchByMatch} d=${d} ok=${ok} kind=${kind} setOk=${setOk} />
    <${Impact} d=${d} />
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
  return html`<${OutcomesView} d=${d} query=${query} profile=${profile} />`;
}
