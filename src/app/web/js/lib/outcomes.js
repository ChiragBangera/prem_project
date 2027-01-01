// Pure wording and reference-strip helpers for player outcomes. No DOM or data access.

import { int, nf, ordinal, pct, seasonLabel } from "./format.js";

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const isFiniteNumber = (v) => typeof v === "number" && Number.isFinite(v);
const AXIS_STEPS = [0.05, 0.1, 0.2, 0.25, 0.5, 0.75, 1];
const POSITION_LABELS = { ATT: "Attacker", MID: "Midfielder", DEF: "Defender", GK: "Goalkeeper" };

const volumeOf = (entry) => `${entry.shot ?? entry.lost ?? 0} of ${entry.n ?? 0}`;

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

/** A count with its whole-percent share beside it; shares under minN actions are suppressed, never read as a share. */
export function countShare(count, total, { minN = 5 } = {}) {
  if (!isFiniteNumber(count) || !isFiniteNumber(total) || total <= 0) return { pct: null, text: "–", small: false };
  const p = wholePct(count, total);
  const small = total < minN;
  return { pct: small ? null : p, text: small ? int(count) : `${int(count)} · ${p}%`, small };
}

export function shortSeason(season) {
  const n = Number(season);
  return Number.isFinite(n) ? `${String(n).slice(-2)}/${String(n + 1).slice(-2)}` : String(season ?? "");
}

export function spanTotalLabel(seasonCount) {
  const n = Math.max(0, Math.round(Number(seasonCount) || 0));
  return n > 1 ? `${n}-season total` : "Season total";
}

/** Adjusted role percentiles come from the registry's shrunk estimate with shared ties: never a raw-share rank. */
export function adjustedPctTitle(pct, { lowerIsBetter = false } = {}) {
  const p = ordinal(Math.round(pct));
  return `Adjusted role percentile: ${p} (small-sample adjustment, shared ties; not a raw share rank${lowerIsBetter ? "; lower is better" : ""})`;
}

/** One cell for the comparison matrix: adjusted percentile when available, else a concise qualification state with full detail on hover. */
export function adjustedPercentile(view, baseline, { lowerIsBetter = false } = {}) {
  const his = view?.his;
  if (!his) return { state: "none", pct: null, text: "–", short: "–", title: "No comparison data" };
  if (his.pct != null) {
    const pct = Math.round(his.pct);
    return {
      state: "adjusted", pct: his.pct, text: `${ordinal(pct)} pct`, short: ordinal(pct),
      title: adjustedPctTitle(his.pct, { lowerIsBetter }),
    };
  }
  if (his.qualified) {
    const note = qualifiedNote(view, baseline);
    if (note) return { state: "pool", pct: null, text: "–", short: "–", title: note };
    return { state: "unavailable", pct: null, text: "–", short: "–", title: "No adjusted role percentile for this view" };
  }
  const title = qualifiedNote(view, baseline) || "Not ranked";
  let short = "not ranked";
  if (!his.n) short = "no actions";
  else if (his.role_applies === false) short = "role n/a";
  else if (his.in_pool === false) short = "needs minutes";
  else {
    const min = baseline?.min_attempts;
    if (isFiniteNumber(min) && (his.meets_min === false || his.meets_min == null)) short = `needs ≥${min}`;
  }
  return { state: "unranked", pct: null, text: short, short, title };
}

/** Understat shot xG: keep missing shot data, no shots and missing xG distinct, and never fill an unknown with zero. */
export function xgImpact(impact, { available = true } = {}) {
  if (!available || !impact || impact.shots == null) {
    return { state: "unavailable", value: "–", note: "no shot impact data" };
  }
  if (impact.shots === 0) return { state: "no-shots", value: "–", note: "no shots" };
  if (impact.xg == null) return { state: "no-xg", value: "no xG yet", note: "no Understat xG for these shots" };
  return { state: "known", value: nf(impact.xg, 2), note: `known for ${impact.xg_known ?? 0} of ${impact.shots}` };
}

/**
 * Event-data coverage against the profile total on the same resolved scope. Event-only rows are part of the event rows
 * (never added twice) and are reported separately; games with no listed row are counted from the profile total instead of
 * being assumed to have identified rows.
 */
export function coverageSummary({
  coverage, matches = [], seasons = [], league = null, profileGames = null, profileSeasons = null, profileLeague = null,
} = {}) {
  const c = coverage || {};
  const listedWithEvents = isFiniteNumber(c.roster_events) ? c.roster_events : 0;
  const eventOnly = isFiniteNumber(c.event_only) ? c.event_only : 0;
  const fromMatches = (matches || []).filter((m) => m?.events).length;
  const eventRows = isFiniteNumber(c.events) ? c.events : (fromMatches || listedWithEvents + eventOnly);
  const listed = isFiniteNumber(c.appearances) ? c.appearances : 0;
  const listedNoEvents = isFiniteNumber(c.no_events) ? c.no_events : Math.max(0, listed - listedWithEvents);
  const scopeSeasons = [...new Set((seasons || []).map(Number).filter(Number.isFinite))].sort((a, b) => a - b);
  const allEventSeasons = [...new Set((matches || [])
    .filter((m) => m?.events && m.season != null)
    .map((m) => Number(m.season))
    .filter(Number.isFinite))].sort((a, b) => a - b);
  // Represented seasons are those with event rows inside the selected scope: out-of-scope rows never count.
  const eventSeasons = allEventSeasons.filter((s) => scopeSeasons.includes(s));
  const missingSeasons = scopeSeasons.filter((s) => !eventSeasons.includes(s));
  const profileTotal = isFiniteNumber(profileGames) ? profileGames : null;
  const profileSameSeasons = Array.isArray(profileSeasons)
    && profileSeasons.length === scopeSeasons.length
    && [...profileSeasons].map(Number).sort((a, b) => a - b).every((s, i) => s === scopeSeasons[i]);
  const profileSameLeague = league == null && profileLeague == null
    ? true
    : Boolean(league && profileLeague && String(league) === String(profileLeague));
  const profileSameScope = profileSameSeasons && profileSameLeague;
  const profileComparable = profileSameScope && profileTotal != null;
  const profileNotListed = profileComparable ? Math.max(0, profileTotal - listed) : null;
  const listedExceedsProfile = profileComparable && listed > profileTotal;
  return {
    eventRows, listed, listedWithEvents, listedNoEvents, eventOnly,
    eventSeasons, scopeSeasons, missingSeasons, seasonCount: scopeSeasons.length, representedCount: eventSeasons.length,
    profileTotal, profileSameLeague, profileSameSeasons, profileSameScope, profileComparable, profileNotListed, listedExceedsProfile,
  };
}

/** One compact line of event coverage: profile games when comparable, otherwise event rows, plus only the exceptions needed. */
export function coverageLine(cov) {
  const comparableGames = cov.profileComparable && !cov.listedExceedsProfile;
  const main = comparableGames
    ? `${int(cov.listedWithEvents)} of ${int(cov.profileTotal)} games`
    : `${int(cov.eventRows)} event rows`;
  const extras = [];
  if (cov.profileTotal != null && !cov.profileSameScope) extras.push("Profile scope differs");
  else if (cov.listedExceedsProfile) extras.push("Profile total below listed rows");
  if (cov.eventOnly > 0) extras.push(`${int(cov.eventOnly)} event-only ${cov.eventOnly === 1 ? "row" : "rows"}`);
  if (cov.listedNoEvents > 0) extras.push(`${int(cov.listedNoEvents)} listed without event data`);
  if (cov.missingSeasons.length) {
    extras.push(`${cov.representedCount} of ${cov.seasonCount} seasons`);
    extras.push(`Missing: ${cov.missingSeasons.map((s) => seasonLabel(s)).join(", ")}`);
  }
  return [`Event data: ${main}`, ...extras].join(" · ");
}

/** Extra coverage counts, shown only on demand when there is something beyond the compact line. */
export function coverageDetails(cov) {
  const rows = [];
  const eventBits = [`${int(cov.listedWithEvents)} listed with events`];
  if (cov.eventOnly > 0) eventBits.push(`${int(cov.eventOnly)} event-only`);
  rows.push({ label: "Event rows", text: `${int(cov.eventRows)}: ${eventBits.join(" · ")}` });
  if (cov.listedNoEvents > 0) {
    rows.push({ label: "Listed appearances", text: `${int(cov.listed)}: ${int(cov.listedWithEvents)} with events · ${int(cov.listedNoEvents)} without event data` });
  }
  if (cov.eventOnly > 0) rows.push({ label: "Event-only", text: "not counted as profile games; unlinked included" });
  if (cov.profileTotal != null) {
    if (!cov.profileSameScope) rows.push({ label: "Profile total", text: `${int(cov.profileTotal)} games · scope differs; not compared` });
    else if (cov.listedExceedsProfile) rows.push({ label: "Profile total", text: `${int(cov.profileTotal)} games · below listed appearances` });
    else rows.push({ label: "Profile total", text: `${int(cov.profileTotal)} games · ${int(cov.profileNotListed)} not listed` });
  }
  return rows;
}

export function coverageHasDetails(cov) {
  return cov.eventOnly > 0 || cov.listedNoEvents > 0
    || (cov.profileTotal != null && (!cov.profileSameScope || cov.listedExceedsProfile || (cov.profileComparable && cov.profileNotListed > 0)));
}

/** Suppressed pools (under 8 qualifiers) are unavailable, never shown as zero qualifiers. */
export function poolQualification(view, baseline, roleLabel = "role") {
  const min = baseline?.min_attempts;
  const roleN = view?.role?.n;
  const leagueN = view?.league?.n;
  const text = `${roleN ?? "–"} / ${leagueN ?? "–"} · min ${min ?? "–"}`;
  const rolePart = roleN != null ? `${roleN} ${roleLabel}` : "insufficient role qualifiers";
  const leaguePart = leagueN != null ? `${leagueN} league` : "insufficient league qualifiers";
  const unit = baseline?.unit ? ` ${baseline.unit}` : "";
  const title = `Qualified: ${rolePart} · ${leaguePart} · min. ${min ?? "–"}${unit}`;
  return { text, title };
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
