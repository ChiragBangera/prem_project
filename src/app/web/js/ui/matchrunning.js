// The match page's Running section: how far and how fast each side and each player ran, from Sofascore's tracking.
import { html } from "../lib/html.js";
import { int, nf } from "../lib/format.js";
import { Card, playerHref } from "./common.js";
import { DataTable } from "./table.js";
import { Tug } from "./matchlive.js";

const POS = { G: "GK", D: "DEF", M: "MID", F: "FWD" };

function SideTable({ side, team, scope }) {
  const cols = [
    { key: "name", label: "Player", sticky: true, firstDir: "asc", render: (r) => {
      const name = html`<span class="name">${r.name}</span>`;
      return html`<span class="cell-inline">${r.id ? html`<a href=${playerHref(r.id, { league: scope.league, season: scope.season })}>${name}</a>` : html`<span title="Not matched to an Understat player with certainty">${name}</span>`}<span class="muted xsmall">${POS[r.pos] || r.pos || ""}${r.sub ? " · sub" : ""}</span></span>`;
    } },
    { key: "min", label: "Min", num: true, render: (r) => int(r.min) },
    { key: "km", label: "km", num: true, className: "strong", render: (r) => nf(r.km, 1) },
    { key: "hsr_km", label: "High-speed km", num: true, render: (r) => nf(r.hsr_km, 2) },
    { key: "sprint_km", label: "Sprint km", num: true, render: (r) => nf(r.sprint_km, 2) },
    { key: "sprints", label: "Sprints", num: true, render: (r) => int(r.sprints) },
    { key: "top", label: "Top km/h", num: true, render: (r) => nf(r.top, 1) },
  ];
  return html`<${Card} flush title=${team} sub=${side.missing ? `${side.missing} of its players were not tracked, so the side's totals are left out.` : null}>
    <${DataTable} columns=${cols} rows=${side.players} rowKey=${(r, i) => `${r.name}-${i}`} initialSort=${{ key: "km", dir: "desc" }} dense tight caption=${`${team}: running`} />
  </${Card}>`;
}

/** Each side's running, then every player's. `run` is the payload of /api/match/{id}/running. */
export function RunningSection({ run, f, scope }) {
  if (!run?.available) {
    const text = run?.reason === "not_tracked" ? "Sofascore has no tracking for this match, so there are no running numbers for it."
      : run?.reason === "league" ? "Running data is read only for the Premier League and Serie A."
      : "No running data is stored for this match. It is read from Sofascore after the final whistle, at most about 20 matches a week, newest first, and only where you have Sofascore's consent (see the Data page).";
    return html`<${Card} title="Running"><p class="small muted">${text}</p></${Card}>`;
  }
  const h = run.home.total, a = run.away.total;
  const both = h && a;
  const fastest = (side) => side.players.reduce((best, p) => (p.top > (best?.top ?? 0) ? p : best), null);
  const fh = fastest(run.home), fa = fastest(run.away);
  return html`<div class="stack" style=${{ "--gap": "16px" }}>
    ${both ? html`<${Card} title="How far each side ran" sub="Every player's distance added up, substitutes included. More running is not better by itself: a side that keeps the ball runs less.">
      <div class="stack" style=${{ "--gap": "12px" }}>
        <${Tug} neutral label="Distance (km)" home=${h.km} away=${a.km} format=${(v) => nf(v, 1)} />
        <${Tug} neutral label="Running (km)" home=${h.run_km} away=${a.run_km} format=${(v) => nf(v, 1)} />
        <${Tug} neutral label="High-speed running (km)" home=${h.hsr_km} away=${a.hsr_km} format=${(v) => nf(v, 2)} />
        <${Tug} neutral label="Sprint distance (km)" home=${h.sprint_km} away=${a.sprint_km} format=${(v) => nf(v, 2)} />
        <${Tug} neutral label="Sprints" home=${h.sprints} away=${a.sprints} />
        <${Tug} label="Fastest player (km/h)" home=${h.top} away=${a.top} values=${[nf(h.top, 1), nf(a.top, 1)]} lead=${h.top > a.top ? 0 : a.top > h.top ? 1 : null} />
      </div>
      <p class="xsmall muted" style=${{ marginTop: "10px" }}>Fastest: ${fh ? `${fh.name} ${nf(fh.top, 1)} km/h` : "–"} for ${f.home_short}, ${fa ? `${fa.name} ${nf(fa.top, 1)} km/h` : "–"} for ${f.away_short}.</p>
    </${Card}>` : null}
    <div class="grid cols-2">
      <${SideTable} side=${run.home} team=${f.home} scope=${scope} />
      <${SideTable} side=${run.away} team=${f.away} scope=${scope} />
    </div>
    <p class="xsmall muted">${run.credit}. The speed bands (running, high speed, sprinting) are Sofascore's own. A player shown without a link could not be matched to an Understat player with certainty.</p>
  </div>`;
}
