// Shared outcome card and reference strip: what a player's actions led to, with inline baselines.
import { html } from "../lib/html.js";
import { int, nf, ordinal, plural } from "../lib/format.js";
import { baselineLine, baselineTitle, combinedText, groupPlural, niceAxisMax, pctText, stripPositions } from "../lib/outcomes.js";
import { OutcomeBars } from "../charts/bars.js";
import { Card } from "./common.js";

/**
 * What his actions led to: each kind of action against how often it happened, what came next and how that compares with
 * qualified role and league peers. `o` is the profile's `detail.outcomes`; `events` gives the match count and event minutes.
 */
export function OutcomeCard({ o, events, groupLabel, title = "What his actions led to", sub, coverage, action, showAction = true, onOpen, id, view = "shot" }) {
  if (!o || !o.items?.length) return null;
  const peers = groupPlural(groupLabel);
  const per90 = (n) => (events?.minutes ? nf((n * 90) / events.minutes, 1) : "–");
  const moves = o.items.find((x) => x.key === "move_shot_pct");
  const rows = o.items.filter((x) => x.key !== "move_shot_pct").map((x) => {
    const b = o.baselines?.[x.key];
    const pct = b ? (b[view]?.his?.qualified ? b[view].his.pct : null) : x.pct;
    return {
      ...x,
      baseline: b ?? null,
      groupLabel,
      view,
      note: x.estimate ? "(estimate)" : "",
      pct,
      pctSuppressed: Boolean(b && pct == null),
      pctQualified: Boolean(b?.[view]?.his?.qualified),
    };
  });
  const moveBaseline = o.baselines?.move_shot_pct;
  const movePct = moveBaseline
    ? (moveBaseline.shot?.his?.qualified ? moveBaseline.shot.his.pct : null)
    : moves?.pct;
  const moveBaselineLine = moveBaseline ? baselineLine(moveBaseline, { groupLabel, view: "shot" }) : null;
  const moveBaselineTitle = moveBaseline ? baselineTitle(moveBaseline, { groupLabel, view: "shot" }) : "";
  const lead = combinedText(o.combined);
  const lostPctile = o.moves_summary?.lost_pctile;
  const brokenPctile = o.moves_summary?.broken_pctile;
  const cardSub = sub ?? `What happened after each kind of action in ${plural(events?.matches ?? 0, "match", "matches")} with event data: came to a shot (the move ended in a shot, or won a corner, free kick or penalty that did), lost within 3 actions (his side lost the ball within three more actions), or neither. The bar's length is how often he did it (volume), and the solid part is how often the move came to a shot.`;
  const more = showAction && onOpen
    ? html`<button type="button" class="link outcome-more" onClick=${onOpen}>Match by match and league comparison →</button>`
    : action || null;
  return html`<${Card} title=${title} sub=${cardSub} id=${id}>
    <div class=${rows.length ? "outcome-card" : "outcome-card solo"}>
      ${rows.length ? html`<${OutcomeBars} rows=${rows} detailed view=${view} peers=${peers} />` : null}
      <div class="outcome-side">
        ${lead ? html`<p class="outcome-lead">${lead}</p>` : null}
        <div class="outcome-lines">
          ${moves ? html`<div class="outcome-moves">
            <p class="outcome-stat">Moves he was part of: <b class="num">${int(moves.n)}</b> — <b class="num">${int(moves.shot)}</b> came to a shot (${pctText(moves.n ? moves.shot / moves.n : null)}${movePct != null ? `, ${ordinal(Math.round(movePct))} pct` : ""})</p>
            ${moveBaselineLine ? html`<p class="outcome-subline xsmall muted" title=${moveBaselineTitle}>${moveBaselineLine}</p>` : null}
          </div>` : null}
          <p class="outcome-stat">Moves that ended with him losing the ball: ${o.lost} · ${per90(o.lost)} per 90 of event minutes${lostPctile != null ? html`<span class="outcome-pct" title=${`His loss rate is lower than ${Math.round(lostPctile)}% of role peers with enough event data; lower is better`}> (${ordinal(Math.round(lostPctile))} pct)</span>` : null}</p>
          <p class="outcome-stat">Opponents' moves he ended: ${o.broken} · ${per90(o.broken)} per 90 of event minutes${brokenPctile != null ? html`<span class="outcome-pct" title=${`He ended more opponents' moves than ${Math.round(brokenPctile)}% of role peers with enough event data; higher is better`}> (${ordinal(Math.round(brokenPctile))} pct)</span>` : null}</p>
        </div>
        <p class="outcome-note xsmall muted">Came to a shot is what the move did next, not a pass success rate — progressive passes are completed by definition, and the next player can still waste the move. Lost within three actions describes his side, not necessarily his error. Carries are estimated from the order of events.</p>
        ${coverage ? html`<p class="outcome-coverage xsmall muted">${coverage}</p>` : null}
        ${more}
      </div>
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
  return html`<div class="ref-strip" role="img" aria-label=${aria}>
    <div class="ref-track">
      ${pos.bandLeft != null && pos.bandWidth != null ? html`<span class="ref-band" style=${{ left: `${pos.bandLeft}%`, width: `${pos.bandWidth}%` }}></span>` : null}
      ${pos.median != null ? html`<span class="ref-median" style=${{ left: `${pos.median}%` }}></span>` : null}
      ${pos.best != null ? html`<span class="ref-best" style=${{ left: `${pos.best}%` }}></span>` : null}
      ${pos.his != null ? html`<span class="ref-him" style=${{ left: `${pos.his}%` }}></span>` : null}
    </div>
    <div class="ref-scale xsmall muted"><span>0%</span><span>${Math.round(axisMax * 100)}%</span></div>
    <p class="ref-caption xsmall muted">Him ${pctText(his)}${best != null ? ` · Best ${bestName} ${pctText(best)}` : ""}</p>
  </div>`;
}
