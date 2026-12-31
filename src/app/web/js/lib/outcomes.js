// Pure wording and reference-strip helpers for player outcomes. No DOM or data access.

import { nf, pct } from "./format.js";

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const isFiniteNumber = (v) => typeof v === "number" && Number.isFinite(v);
const AXIS_STEPS = [0.05, 0.1, 0.2, 0.25, 0.5, 0.75, 1];
const POSITION_LABELS = { ATT: "Attacker", MID: "Midfielder", DEF: "Defender", GK: "Goalkeeper" };

const volumeOf = (entry) => `${entry.shot ?? entry.lost ?? 0} of ${entry.n ?? 0}`;
const capitalize = (text) => (text ? text[0].toUpperCase() + text.slice(1) : text);

export function countOf(counters, names) {
  if (!counters || typeof counters !== "object") return 0;
  const list = typeof names === "string" ? [names] : Array.isArray(names) ? names : [];
  let total = 0;
  for (const name of list) {
    const value = counters[name];
    if (isFiniteNumber(value)) total += value;
  }
  return total;
}

export function normalizeItem(item) {
  const src = item || {};
  const n = src.n ?? 0;
  const shot = src.shot ?? 0;
  const lost = src.lost ?? null;
  const other = src.other ?? n - shot - (lost ?? 0);
  return {
    ...src,
    other,
    shotShare: n ? shot / n : null,
    lostShare: lost != null && n ? lost / n : null,
    otherShare: n ? other / n : null,
  };
}

export function kindCounts(kind, counters) {
  const spec = kind?.counters || {};
  const n = countOf(counters, spec.total);
  const shot = countOf(counters, spec.shot);
  const hasLost = spec.lost != null;
  const lost = hasLost ? countOf(counters, spec.lost) : null;
  const other = n - shot - (lost || 0);
  return {
    n,
    shot,
    lost,
    other,
    shotShare: n ? shot / n : null,
    lostShare: hasLost && n ? lost / n : null,
    otherShare: n ? other / n : null,
  };
}

export function sharePct(value) {
  return isFiniteNumber(value) ? Math.round(value * 100) : null;
}

export function pctText(value) {
  return pct(value);
}

export function ratioPct(num, den) {
  return isFiniteNumber(num) && isFiniteNumber(den) && den > 0 ? Math.round((num / den) * 100) : null;
}

export function impactSharePct(impact, kind) {
  const x = impact || {};
  if (kind === "shot") {
    const raw = ratioPct(x.shots, x.side_shots);
    return raw != null ? raw : sharePct(x.shot_share);
  }
  if (kind === "xg") {
    if (isFiniteNumber(x.xg_known) && x.xg_known > 0 && isFiniteNumber(x.side_xg_known) && x.side_xg_known > 0) {
      const raw = ratioPct(x.xg, x.side_xg);
      if (raw != null) return raw;
    }
    return sharePct(x.xg_share);
  }
  return null;
}

const wholePct = (count, total) => (isFiniteNumber(count) && isFiniteNumber(total) && total > 0 ? Math.round((count / total) * 100) : null);
const wholePctText = (count, total, fallback) => {
  const p = wholePct(count, total);
  return p != null ? `${p}%` : fallback;
};
const entryPctText = (entry) => {
  if (!entry) return pctText(null);
  const count = entry.shot ?? entry.lost;
  return wholePctText(count, entry.n, pctText(entry.value));
};

export function breakdownText(item) {
  const x = normalizeItem(item);
  if (!x.n) return "";
  const showPct = x.n >= 5;
  const shotPct = showPct ? ` (${wholePctText(x.shot, x.n, "–")})` : "";
  if (x.lost != null) {
    const lostPct = showPct ? ` (${wholePctText(x.lost, x.n, "–")})` : "";
    const otherPct = showPct ? ` (${wholePctText(x.other, x.n, "–")})` : "";
    return `${x.n} total — ${x.shot} came to a shot${shotPct} · ${x.lost} lost within 3 actions${lostPct} · ${x.other} neither${otherPct}`;
  }
  const otherPct = showPct ? ` (${wholePctText(x.other, x.n, "–")})` : "";
  return `${x.n} total — ${x.shot} came to a shot${shotPct} · ${x.other} did not come to a shot${otherPct}`;
}

export function combinedText(combined) {
  if (!combined || !isFiniteNumber(combined.n) || combined.n < 20) return null;
  const x = normalizeItem(combined);
  const lost = x.lost ?? 0;
  const shotPct = wholePct(x.shot, x.n);
  const lostPct = wholePct(lost, x.n);
  const otherPct = wholePct(x.other, x.n);
  return `Of ${x.n} progressive passes and carries: ${x.shot} (${shotPct}%) were in a move that came to a shot · ${lost} (${lostPct}%) were followed by his side losing the ball within three more actions · ${x.other} (${otherPct}%) were in moves that did neither.`;
}

export function xgText(xg) {
  return xg == null ? "no xG yet" : nf(xg, 2);
}

export function xgKnownText(known, total) {
  return `known for ${known ?? 0} of ${total ?? 0}`;
}

export function summaryForKind(summary, key) {
  if (!summary) return null;
  if (key === "progact_shot_pct") return summary.combined ?? null;
  return summary.items?.find((item) => item.key === key) || null;
}

export function niceAxisMax(value) {
  if (!isFiniteNumber(value) || value <= 0) return AXIS_STEPS[0];
  if (value > 1) return 1;
  return AXIS_STEPS.find((step) => step >= value) ?? 1;
}

export function stripPositions(input = {}, axisMax) {
  const raw = input || {};
  const candidates = [raw.his, raw.p25, raw.median, raw.p75, raw.best]
    .filter(isFiniteNumber)
    .map((v) => Math.max(0, v));
  const max = isFiniteNumber(axisMax) && axisMax > 0
    ? axisMax
    : niceAxisMax(candidates.length ? Math.max(...candidates) : 0);
  const position = (value) => (isFiniteNumber(value) ? clamp((value / max) * 100, 0, 100) : null);
  const his = position(raw.his);
  const best = position(raw.best);
  const median = position(raw.median);
  const p25 = position(raw.p25);
  const p75 = position(raw.p75);
  const hasBand = p25 != null && p75 != null;
  const bandLeft = hasBand ? p25 : null;
  const bandWidth = hasBand ? clamp(((raw.p75 - raw.p25) / max) * 100, 0, 100 - bandLeft) : null;
  return { his, best, median, bandLeft, bandWidth };
}

export function viewOf(baseline, view = "shot") {
  return baseline?.[view] ?? null;
}

export function posLabel(group) {
  return Object.prototype.hasOwnProperty.call(POSITION_LABELS, group) ? POSITION_LABELS[group] : group;
}

export function groupNoun(groupLabel) {
  return String(groupLabel ?? "").toLowerCase();
}

export function groupPlural(groupLabel) {
  return `${groupNoun(groupLabel)}s`;
}

export function qualificationText(baseline) {
  if (!baseline) return "";
  const min = baseline.min_attempts ?? 0;
  const unit = baseline.unit ?? "";
  return unit ? `min. ${min} ${unit}` : `min. ${min}`;
}

export function leaderVolume(entry, unit) {
  const base = volumeOf(entry || {});
  return unit ? `${base} ${unit}` : base;
}

export function baselineLine(baseline, { groupLabel, view = "shot" } = {}) {
  if (!baseline) return null;
  const v = viewOf(baseline, view);
  if (!v) return null;
  const parts = [];
  if (v.role && v.role.median != null) {
    parts.push(`Typical ${groupNoun(groupLabel)} ${pctText(v.role.median)}`);
  }
  if (v.league?.best) {
    parts.push(`Best in league ${entryPctText(v.league.best)} (${v.league.best.name})`);
  }
  return parts.length ? parts.join(" · ") : "Not enough qualified players yet";
}

export function baselineTitle(baseline, { groupLabel, view = "shot" } = {}) {
  if (!baseline) return "";
  const v = viewOf(baseline, view);
  if (!v) return "";
  const unit = baseline.unit ?? "";
  const parts = [];
  const roleBest = v.role?.best;
  const leagueBest = v.league?.best;
  if (roleBest) {
    parts.push(`Best ${groupNoun(groupLabel)}: ${roleBest.name}, ${entryPctText(roleBest)}, ${leaderVolume(roleBest, unit)}`);
  }
  if (leagueBest) {
    const leader = leagueBest.team ? `${leagueBest.name}, ${leagueBest.team}` : leagueBest.name;
    parts.push(`League leader: ${leader}, ${entryPctText(leagueBest)}, ${leaderVolume(leagueBest, unit)}`);
  }
  if (!parts.length) return "";
  const qual = qualificationText(baseline);
  if (qual) parts.push(qual);
  return parts.join(" · ");
}

export function baselineSentence(baseline, { groupLabel, view = "shot" } = {}) {
  if (!baseline) return "";
  const v = viewOf(baseline, view);
  if (!v) return "";
  const role = v.role;
  const league = v.league;
  const hasRole = Boolean(role && role.median != null && role.best);
  const hasLeague = Boolean(league && league.median != null && league.best);
  const roleLabel = capitalize(groupPlural(groupLabel));
  const rolePhrase = hasRole
    ? `${roleLabel}: typical ${pctText(role.median)} · best ${entryPctText(role.best)} (${role.best.name}, ${volumeOf(role.best)})`
    : `${roleLabel}: not enough qualified players`;
  const leaguePhrase = hasLeague
    ? `League: typical ${pctText(league.median)} · best ${entryPctText(league.best)} (${league.best.name}, ${volumeOf(league.best)})`
    : "League: not enough qualified players";
  let text = `${rolePhrase} · ${leaguePhrase}`;
  if (hasLeague) {
    const qual = qualificationText(baseline);
    text += ` · ${league.n ?? 0} qualified${qual ? ` (${qual})` : ""}`;
  }
  if (view === "lost") text += " · lower is better";
  return text;
}

export function hisText(view, baseline) {
  const his = view?.his;
  if (!his || !his.n) return "–";
  return `${his.num ?? 0} of ${his.n} · ${wholePctText(his.num, his.n, pctText(his.value))}`;
}

export function entryShareText(entry) {
  return entryPctText(entry);
}

export function qualifiedNote(view, baseline) {
  if (!view) return null;
  const his = view.his;
  if (!his) return null;
  const unit = baseline?.unit || "";
  const n = his.n ?? 0;
  if (n === 0) return unit ? `no ${unit} yet` : "no actions yet";
  if (his.qualified) {
    if (his.pct != null) return null;
    if (view.role == null) return "not enough qualified players yet";
    return null;
  }
  if (his.role_applies === false) return "not ranked: this role is not ranked here";
  if (his.in_pool === false) return "not ranked: needs more event minutes (event-minute pool)";
  const min = baseline?.min_attempts ?? 0;
  if (his.meets_min === false || (his.meets_min == null && isFiniteNumber(baseline?.min_attempts) && n < min)) {
    return `not ranked: needs at least ${min}${unit ? ` ${unit}` : ""}`;
  }
  return `not ranked: needs the event-minute pool and at least ${min}${unit ? ` ${unit}` : ""}`;
}
