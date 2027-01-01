// Shared outcome card and reference strip: what a player's actions led to, with inline baselines.
import { html } from "../lib/html.js";
import { int, nf, ordinal } from "../lib/format.js";
import {
  adjustedPctTitle, adjustedPercentile, baselineTitle, countShare, entryShareText, niceAxisMax, pctText, stripPositions,
} from "../lib/outcomes.js";
import { Card } from "./common.js";

const EST = html`<span class="oc-est" title="Estimated from the order of events">(estimate)</span>`;

function baselineFor(baseline, groupLabel, view = "shot") {
  const v = baseline?.[view];
  if (!v) return { text: null, title: "" };
  const title = baselineTitle(baseline, { groupLabel, view });
  const role = v.role?.median != null ? pctText(v.role.median) : null;
  const best = v.league?.best ? `${entryShareText(v.league.best)} ${v.league.best.name}` : null;
  if (role == null && best == null) return { text: "not enough qualified players", title };
  return { role, best, title };
}

function pctFor(item, baseline, view = "shot") {
  if (baseline) return adjustedPercentile(baseline[view] || null, baseline);
  if (item?.pct != null) {
    return {
      state: "adjusted", text: `${ordinal(Math.round(item.pct))} pct`, short: ordinal(Math.round(item.pct)),
      title: adjustedPctTitle(item.pct),
    };
  }
  return { state: "none", text: "–", short: "–", title: "No adjusted role percentile for this view" };
}

function barCell(item) {
  const { n, shot, lost } = item;
  if (!n) return html`<span class="oc-bar"></span>`;
  const share = shot / n;
  const lostShare = lost != null && n ? Math.min(1 - share, lost / n) : 0;
  return html`<span class="oc-bar" title="Bar length = volume; solid = came to a shot${lost != null ? "; dark = lost within 3 actions" : ""}">
    <span class="oc-track" role="img" aria-label=${`${item.label}: ${shot} of ${n} came to a shot`}>
      <span class="ob-fill" style=${{ width: `${Math.max(3, (n / item.max) * 100)}%` }}>
        <span class="ob-solid" style=${{ width: `${share * 100}%` }}></span>
        ${lost != null ? html`<span class="ob-lost" style=${{ width: `${lostShare * 100}%` }}></span>` : null}
      </span>
    </span>
  </span>`;
}

function pctCell(pct) {
  return html`<td class=${"oc-adj num" + (pct.state === "adjusted" ? "" : " muted")} title=${pct.title}>${pct.text}</td>`;
}

function baselineCell(base) {
  if (!base.text && base.role == null && base.best == null) return html`<td class="oc-base"></td>`;
  return html`<td class="oc-base xsmall muted" title=${base.title}>
    ${base.text || html`${base.role != null ? html`<span class="oc-med">${base.role}</span>` : null}${base.role != null && base.best != null ? html` · ` : null}${base.best != null ? html`<b class="oc-best">${base.best}</b>` : null}`}
  </td>`;
}

/**
 * What his actions led to: one compact sheet of every kind of action against how often it happened, what came next
 * and how that compares with qualified role and league peers. `o` is `detail.outcomes`; `events` gives event minutes.
 */
export function OutcomeCard({ o, events, groupLabel, title = "What his actions led to", sub, action, showAction = true, onOpen, id }) {
  if (!o || !o.items?.length) return null;
  const per90 = (n) => (events?.minutes ? nf((n * 90) / events.minutes, 1) : "–");
  const moves = o.items.find((x) => x.key === "move_shot_pct");
  const actionItems = o.items.filter((x) => x.key !== "move_shot_pct");
  const maxAction = Math.max(1, ...actionItems.map((x) => x.n || 0));
  const rows = actionItems.map((item) => {
    const baseline = o.baselines?.[item.key] ?? null;
    return {
      ...item,
      max: maxAction,
      lost: item.lost,
      other: item.other ?? (item.n ?? 0) - (item.shot ?? 0) - (item.lost ?? 0),
      base: baselineFor(baseline, groupLabel),
      pct: pctFor(item, baseline),
      faint: (item.n ?? 0) > 0 && (item.n ?? 0) < 5,
    };
  });
  const combined = o.combined && (o.combined.n ?? 0) >= 20 ? o.combined : null;
  const combinedBase = o.baselines?.progact_shot_pct ?? null;
  const moveBase = o.baselines?.move_shot_pct ?? null;
  const lostPctile = o.moves_summary?.lost_pctile;
  const brokenPctile = o.moves_summary?.broken_pctile;
  const more = showAction && onOpen
    ? html`<button type="button" class="link outcome-more" onClick=${onOpen}>Match by match and league comparison →</button>`
    : action || null;

  const renderActionRow = (r) => {
    const shot = countShare(r.shot, r.n);
    const lost = r.lost != null ? countShare(r.lost, r.n) : null;
    const other = countShare(r.other, r.n);
    return html`<tr key=${r.key} data-key=${r.key} class=${"oc-row" + (r.faint ? " faint" : "")} title=${r.faint ? "Too few to read a share from" : undefined}>
      <td class="oc-action">${r.label}${r.estimate ? html` ${EST}` : null}</td>
      <td class="oc-bar-cell">${barCell(r)}</td>
      <td class="oc-total num">${int(r.n)}</td>
      <td class="oc-shot num">${shot.text}</td>
      <td class="oc-lost num">${lost ? lost.text : html`<span class="muted">–</span>`}</td>
      <td class="oc-neither num">${lost ? other.text : html`<span class="muted">–</span>`}</td>
      <td class="oc-noshot num">${lost ? html`<span class="muted">–</span>` : other.text}</td>
      ${pctCell(r.pct)}
      ${baselineCell(r.base)}
    </tr>`;
  };

  const renderCombinedRow = () => {
    if (!combined) return null;
    const c = {
      ...combined,
      other: combined.other ?? (combined.n ?? 0) - (combined.shot ?? 0) - (combined.lost ?? 0),
    };
    return html`<tr data-key="progact_shot_pct" class="oc-row oc-combined">
      <td class="oc-action" title="Progressive passes and carries combined">Passes + carries ${EST}</td>
      <td class="oc-bar-cell"></td>
      <td class="oc-total num">${int(c.n)}</td>
      <td class="oc-shot num">${countShare(c.shot, c.n).text}</td>
      <td class="oc-lost num">${countShare(c.lost, c.n).text}</td>
      <td class="oc-neither num">${countShare(c.other, c.n).text}</td>
      <td class="oc-noshot num"><span class="muted">–</span></td>
      ${pctCell(pctFor(c, combinedBase))}
      ${baselineCell(baselineFor(combinedBase, groupLabel))}
    </tr>`;
  };

  const renderMovesRow = () => {
    if (!moves) return null;
    const m = {
      ...moves,
      other: moves.other ?? (moves.n ?? 0) - (moves.shot ?? 0),
    };
    const base = baselineFor(moveBase, groupLabel);
    return html`<tr data-key="move_shot_pct" class="oc-row oc-moves outcome-moves">
      <td class="oc-action" title=${moves.label}>${moves.label}</td>
      <td class="oc-bar-cell"></td>
      <td class="oc-total num">${int(m.n)}</td>
      <td class="oc-shot num">${countShare(m.shot, m.n).text}</td>
      <td class="oc-lost num"><span class="muted">–</span></td>
      <td class="oc-neither num"><span class="muted">–</span></td>
      <td class="oc-noshot num">${countShare(m.other, m.n).text}</td>
      ${pctCell(pctFor(m, moveBase))}
      ${baselineCell(base)}
    </tr>`;
  };

  const pctSpan = (value, lower) => value == null ? null
    : html`<span class="oc-move-pct" title=${adjustedPctTitle(value, { lowerIsBetter: lower })}>${ordinal(Math.round(value))} pct</span>`;

  return html`<${Card} title=${title} sub=${sub} id=${id}>
    <div class="outcome-card">
      ${rows.length ? html`<div class="ob-legend xsmall muted">
        <span class="ob-key solid"></span>Shot
        <span class="ob-key lost"></span>Lost ≤3
        <span class="ob-key hatch"></span>Neither / no shot
        <span class="oc-bar-key">bar = volume</span>
      </div>` : null}
      <div class="oc-scroll">
        <table class="oc-table">
          <thead><tr>
            <th>Action</th>
            <th title="Bar length = number of actions; solid = came to a shot; dark = lost within 3 actions">Volume</th>
            <th class="num">Total</th>
            <th class="num" title="Came to a shot: the move ended in a shot, or won a corner, free kick or penalty that did">Shot</th>
            <th class="num" title="His side lost the ball within three more actions; team loss, not necessarily his error">Lost ≤3</th>
            <th class="num" title="Neither came to a shot nor was lost within 3 actions">Neither</th>
            <th class="num" title="Did not come to a shot (shot-only remainder for crosses and final-third entries)">No shot</th>
            <th class="num" title="Adjusted role percentile (shrinkage and shared ties; not a raw share rank)">Adj role pct</th>
            <th title="Role median and named league best; hover a row for qualification and volumes">Role med · League best</th>
          </tr></thead>
          <tbody>
            ${rows.map(renderActionRow)}
            ${renderCombinedRow()}
            ${renderMovesRow()}
          </tbody>
        </table>
      </div>
      <p class="oc-note xsmall muted">Shot = next-move outcome, not a completion · Lost ≤3 = team loss, not individual error · carries ${rows.some((r) => r.estimate) ? "and final-third entries " : ""}estimated from event order</p>
      ${moves || o.lost != null || o.broken != null ? html`<div class="oc-moves-foot">
        <div class="oc-move-stat" title="Moves that ended with him losing the ball, per 90 minutes of event data">
          <span class="oc-move-name">Moves lost</span><b class="num">${int(o.lost ?? 0)}</b><span class="muted xsmall">${per90(o.lost ?? 0)} /90 event min</span>${pctSpan(lostPctile, true)}
        </div>
        <div class="oc-move-stat" title="Opponents' moves he ended, per 90 minutes of event data">
          <span class="oc-move-name">Opponents' moves ended</span><b class="num">${int(o.broken ?? 0)}</b><span class="muted xsmall">${per90(o.broken ?? 0)} /90 event min</span>${pctSpan(brokenPctile, false)}
        </div>
      </div>` : null}
      ${more ? html`<div class="oc-foot">${more}</div>` : null}
    </div>
  </${Card}>`;
}

/**
 * One measure against its peer distribution: the p25-p75 band, median tick, best marker and where he stands.
 * `his` and `best` are fractions; renders only when there is at least one of his value, a band low or a best to show.
 */
export function ReferenceStrip({ his, p25, median, p75, best, name, unit, lowerIsBetter = false }) {
  if (his == null && best == null && p25 == null) return null;
  const present = [his, best, p25, p75].filter((v) => typeof v === "number" && Number.isFinite(v));
  const axisMax = niceAxisMax(present.length ? Math.max(...present) : 0.05);
  const pos = stripPositions({ his, p25, median, p75, best }, axisMax);
  const bestName = name || "leader";
  const ariaParts = [];
  if (p25 != null && p75 != null) ariaParts.push(`Middle half 25% to 75% (${pctText(p25)}–${pctText(p75)})`);
  if (median != null) ariaParts.push(`Median ${pctText(median)}`);
  if (his != null) ariaParts.push(`Him ${pctText(his)}`);
  if (best != null) ariaParts.push(`Best ${bestName} ${pctText(best)}`);
  if (lowerIsBetter) ariaParts.push("lower is better");
  if (!ariaParts.length) ariaParts.push("no values");
  const aria = `${unit ? `${unit}: ` : ""}${ariaParts.join(", ")}`;
  return html`<div class="ref-strip" role="img" aria-label=${aria} title=${aria}>
    <div class="ref-track">
      ${pos.bandLeft != null && pos.bandWidth != null ? html`<span class="ref-band" style=${{ left: `${pos.bandLeft}%`, width: `${pos.bandWidth}%` }}></span>` : null}
      ${pos.median != null ? html`<span class="ref-median" style=${{ left: `${pos.median}%` }}></span>` : null}
      ${pos.best != null ? html`<span class="ref-best" style=${{ left: `${pos.best}%` }}></span>` : null}
      ${pos.his != null ? html`<span class="ref-him" style=${{ left: `${pos.his}%` }}></span>` : null}
    </div>
  </div>`;
}
