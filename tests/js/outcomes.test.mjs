import test from "node:test";
import assert from "node:assert/strict";
import {
  countOf, normalizeItem, kindCounts, pctText, sharePct, ratioPct, impactSharePct,
  xgText, xgKnownText, summaryForKind, niceAxisMax, stripPositions, viewOf,
  baselineTitle, qualificationText, leaderVolume,
  hisText, entryShareText, qualifiedNote, posLabel, groupNoun, groupPlural,
} from "../../src/app/web/js/lib/outcomes.js";
import * as O from "../../src/app/web/js/lib/outcomes.js";

const shotBaseline = {
  key: "progpass_shot_pct",
  label: "Progressive passes",
  unit: "progressive passes",
  estimate: false,
  min_attempts: 15,
  shot: {
    his: { n: 125, num: 24, value: 0.192, qualified: true, rank: 3, pct: 78 },
    role: {
      n: 40, p25: 0.1, median: 0.16, p75: 0.24,
      best: { id: 1, name: "Name", team: "Club", group: "MID", n: 60, value: 0.38, shot: 23 },
    },
    league: {
      n: 286, p25: 0.08, median: 0.14, p75: 0.2,
      best: { id: 4, name: "Name", team: "Team", group: "ATT", n: 50, value: 0.44, shot: 22 },
    },
  },
  lost: null,
};

const lostBaseline = {
  key: "progact_shot_pct",
  label: "Progressive passes and carries",
  unit: "progressive passes and carries",
  estimate: true,
  min_attempts: 20,
  shot: {
    his: { n: 164, num: 29, value: 0.177, qualified: true, rank: 10, pct: 61 },
    role: {
      n: 35, p25: 0.1, median: 0.18, p75: 0.26,
      best: { id: 2, name: "Role Lead", team: "Club", group: "MID", n: 55, value: 0.31, shot: 17 },
    },
    league: {
      n: 300, p25: 0.1, median: 0.16, p75: 0.24,
      best: { id: 5, name: "League Lead", team: "Team", group: "ATT", n: 60, value: 0.4, shot: 24 },
    },
  },
  lost: {
    his: { n: 164, num: 54, value: 0.329, qualified: true, rank: 12, pct: 44 },
    role: {
      n: 35, p25: 0.15, median: 0.2, p75: 0.3,
      best: { id: 2, name: "Safe", team: "Club", group: "MID", n: 40, value: 0.15, lost: 6 },
    },
    league: {
      n: 300, p25: 0.15, median: 0.25, p75: 0.35,
      best: { id: 5, name: "Lead", team: "Team", group: "ATT", n: 50, value: 0.16, lost: 8 },
    },
  },
};

test("countOf sums string or array counter names and ignores missing and non-numeric values", () => {
  assert.equal(countOf({ prog: 125, carry_prog: 39 }, "prog"), 125);
  assert.equal(countOf({ prog: 125, carry_prog: 39 }, ["prog", "carry_prog"]), 164);
  assert.equal(countOf(null, ["prog"]), 0);
  assert.equal(countOf({ prog: null, other: "4", n: 5, nan: NaN, inf: Infinity }, ["prog", "other", "n", "nan", "inf", "missing"]), 5);
  assert.equal(countOf({ prog: 1 }, []), 0);
  assert.equal(countOf({ prog: 1 }, null), 0);
});

test("normalizeItem fills legacy fields without mutating the item", () => {
  const legacy = { n: 10, shot: 2, lost: null };
  assert.deepEqual(normalizeItem(legacy), {
    n: 10, shot: 2, lost: null, other: 8, shotShare: 0.2, lostShare: null, otherShare: 0.8,
  });
  assert.deepEqual(legacy, { n: 10, shot: 2, lost: null });
  assert.notEqual(normalizeItem(legacy), legacy);

  assert.deepEqual(normalizeItem({ n: 10, shot: 2, lost: 3 }), {
    n: 10, shot: 2, lost: 3, other: 5, shotShare: 0.2, lostShare: 0.3, otherShare: 0.5,
  });

  assert.deepEqual(normalizeItem({
    n: 10, shot: 2, lost: 1, other: 7, shot_share: 0.9, lost_share: 0.1, other_share: 0,
  }), {
    n: 10, shot: 2, lost: 1, other: 7, shot_share: 0.9, lost_share: 0.1, other_share: 0,
    shotShare: 0.2, lostShare: 0.1, otherShare: 0.7,
  });

  assert.deepEqual(normalizeItem({ n: 0, shot: 0, lost: null }), {
    n: 0, shot: 0, lost: null, other: 0, shotShare: null, lostShare: null, otherShare: null,
  });
});

test("kindCounts computes single, combined, no-lost and missing-counter kinds", () => {
  const progKind = { counters: { total: ["prog"], shot: ["prog_shot"], lost: ["prog_lost"] } };
  assert.deepEqual(kindCounts(progKind, { prog: 125, prog_shot: 24, prog_lost: 43 }), {
    n: 125, shot: 24, lost: 43, other: 58, shotShare: 0.192, lostShare: 0.344, otherShare: 0.464,
  });
  assert.deepEqual(kindCounts({ counters: { total: "prog", shot: "prog_shot", lost: "prog_lost" } }, {
    prog: 125, prog_shot: 24, prog_lost: 43,
  }), {
    n: 125, shot: 24, lost: 43, other: 58, shotShare: 0.192, lostShare: 0.344, otherShare: 0.464,
  });

  const combinedKind = {
    counters: {
      total: ["prog", "carry_prog"],
      shot: ["prog_shot", "carry_prog_shot"],
      lost: ["prog_lost", "carry_prog_lost"],
    },
  };
  assert.deepEqual(kindCounts(combinedKind, {
    prog: 100, carry_prog: 64, prog_shot: 20, carry_prog_shot: 9,
    prog_lost: 30, carry_prog_lost: 24,
  }), {
    n: 164, shot: 29, lost: 54, other: 81, shotShare: 29 / 164, lostShare: 54 / 164, otherShare: 81 / 164,
  });

  const noLostKind = { counters: { total: ["crosses"], shot: ["crosses_shot"], lost: null } };
  assert.deepEqual(kindCounts(noLostKind, { crosses: 5, crosses_shot: 1 }), {
    n: 5, shot: 1, lost: null, other: 4, shotShare: 0.2, lostShare: null, otherShare: 0.8,
  });

  assert.deepEqual(kindCounts(progKind, {}), {
    n: 0, shot: 0, lost: 0, other: 0, shotShare: null, lostShare: null, otherShare: null,
  });
  assert.deepEqual(kindCounts(noLostKind, null), {
    n: 0, shot: 0, lost: null, other: 0, shotShare: null, lostShare: null, otherShare: null,
  });
});

test("countShare formats aligned counts and shares and suppresses shares on small samples", () => {
  assert.deepEqual(O.countShare(24, 125), { pct: 19, text: "24 · 19%", small: false });
  assert.deepEqual(O.countShare(1, 5), { pct: 20, text: "1 · 20%", small: false });
  assert.deepEqual(O.countShare(2, 4), { pct: null, text: "2", small: true });
  assert.deepEqual(O.countShare(0, 4), { pct: null, text: "0", small: true });
  assert.deepEqual(O.countShare(1196, 1504), { pct: 80, text: "1,196 · 80%", small: false });
  assert.deepEqual(O.countShare(null, 5), { pct: null, text: "–", small: false });
  assert.deepEqual(O.countShare(0, 0), { pct: null, text: "–", small: false });
  assert.deepEqual(O.countShare(2, 4, { minN: 3 }), { pct: 50, text: "2 · 50%", small: false });
});

test("shortSeason and spanTotalLabel keep multi-season totals unambiguous", () => {
  assert.equal(O.shortSeason(2025), "25/26");
  assert.equal(O.shortSeason(1999), "99/00");
  assert.equal(O.spanTotalLabel(1), "Season total");
  assert.equal(O.spanTotalLabel(0), "Season total");
  assert.equal(O.spanTotalLabel(2), "2-season total");
  assert.equal(O.spanTotalLabel(3), "3-season total");
});

test("adjusted percentile wording never claims a raw share beat a percentage of peers", () => {
  assert.equal(
    O.adjustedPctTitle(16.2),
    "Adjusted role percentile: 16th (small-sample adjustment, shared ties; not a raw share rank)",
  );
  assert.equal(
    O.adjustedPctTitle(44, { lowerIsBetter: true }),
    "Adjusted role percentile: 44th (small-sample adjustment, shared ties; not a raw share rank; lower is better)",
  );
  for (const pct of [5.8, 16.2, 99]) {
    const title = O.adjustedPctTitle(pct);
    assert.ok(title.includes("small-sample") && title.includes("ties"));
    assert.ok(!/shrinkage/i.test(title), title);
    assert.ok(!/higher than|lower than|beating|% of (role )?peers/i.test(title), title);
    assert.ok(!/higher than|lower than|beating|\d+% of/i.test(title), title);
  }
});

test("adjustedPercentile separates adjusted, unavailable, pool and unranked states", () => {
  const takeOn = {
    key: "takeon_shot_pct", label: "Take-ons won", unit: "take-ons won", min_attempts: 8,
    shot: { his: { n: 42, num: 0, value: 0, qualified: true, pct: 5.8 }, role: { n: 120, median: 0.014 }, league: { n: 280 } },
  };
  const adjusted = O.adjustedPercentile(takeOn.shot, takeOn);
  assert.equal(adjusted.state, "adjusted");
  assert.equal(adjusted.text, "6th pct");
  assert.equal(adjusted.short, "6th");
  assert.equal(adjusted.title, "Adjusted role percentile: 6th (small-sample adjustment, shared ties; not a raw share rank)");
  assert.ok(!/higher than|of peers|% of/i.test(adjusted.title));

  const lost = O.adjustedPercentile({ his: { n: 10, qualified: true, pct: 44 } }, { unit: "moves", min_attempts: 5 }, { lowerIsBetter: true });
  assert.equal(lost.text, "44th pct");
  assert.ok(lost.title.endsWith("lower is better)"));

  const n0 = O.adjustedPercentile({ his: { n: 0, qualified: false } }, { unit: "crosses attempted", min_attempts: 10 });
  assert.equal(n0.state, "unranked");
  assert.equal(n0.text, "no actions");
  assert.equal(n0.title, "no crosses attempted yet");

  const min = O.adjustedPercentile({ his: { n: 7, qualified: false, role_applies: true, in_pool: true, meets_min: false } }, { unit: "crosses attempted", min_attempts: 10 });
  assert.equal(min.state, "unranked");
  assert.equal(min.text, "needs ≥10");
  assert.equal(min.short, "needs ≥10");
  assert.equal(min.title, "not ranked: needs at least 10 crosses attempted");

  const minutes = O.adjustedPercentile({ his: { n: 20, qualified: false, role_applies: true, in_pool: false, meets_min: true } }, { unit: "moves", min_attempts: 50 });
  assert.equal(minutes.text, "needs minutes");
  assert.equal(minutes.title, "not ranked: needs more event minutes (event-minute pool)");

  const role = O.adjustedPercentile({ his: { n: 20, qualified: false, role_applies: false, in_pool: false, meets_min: true } }, { unit: "moves", min_attempts: 50 });
  assert.equal(role.text, "role n/a");
  assert.equal(role.title, "not ranked: this role is not ranked here");

  const unavailable = O.adjustedPercentile({ his: { n: 164, qualified: true, pct: null }, role: { n: 35 } }, { unit: "progressive passes and carries", min_attempts: 20 });
  assert.equal(unavailable.state, "unavailable");
  assert.equal(unavailable.text, "–");
  assert.equal(unavailable.title, "No adjusted role percentile for this view");

  const noPool = O.adjustedPercentile({ his: { n: 20, qualified: true, pct: null }, role: null }, { unit: "moves", min_attempts: 50 });
  assert.equal(noPool.state, "pool");
  assert.equal(noPool.text, "–");
  assert.equal(noPool.title, "not enough qualified players yet");

  const blank = O.adjustedPercentile(null, takeOn);
  assert.equal(blank.state, "none");
  assert.equal(blank.text, "–");
});

test("xgImpact distinguishes missing shot data, no shots and missing Understat xG", () => {
  assert.deepEqual(O.xgImpact({ shots: 3, xg: 0.46, xg_known: 3 }), {
    state: "known", value: "0.46", note: "known for 3 of 3",
  });
  assert.deepEqual(O.xgImpact({ shots: 3, xg: null, xg_known: 0 }), {
    state: "no-xg", value: "no xG yet", note: "no Understat xG for these shots",
  });
  assert.deepEqual(O.xgImpact({ shots: 0, xg: null, xg_known: 0 }), {
    state: "no-shots", value: "–", note: "no shots",
  });
  assert.deepEqual(O.xgImpact({ shots: null, xg: null, xg_known: null }), {
    state: "unavailable", value: "–", note: "no shot impact data",
  });
  assert.deepEqual(O.xgImpact({ shots: 3, xg: 0.46, xg_known: 3 }, { available: false }), {
    state: "unavailable", value: "–", note: "no shot impact data",
  });
  assert.deepEqual(O.xgImpact(null), {
    state: "unavailable", value: "–", note: "no shot impact data",
  });
});

test("coverageSummary shows scope gaps without implying full coverage or double counting event-only rows", () => {
  const matches = [
    ...Array.from({ length: 36 }, () => ({ season: 2025, events: true })),
    ...Array.from({ length: 29 }, () => ({ season: 2026, events: true })),
    { season: 2023, events: true }, // out-of-scope event season must not be counted
  ];
  const gap = O.coverageSummary({
    coverage: { appearances: 65, roster_events: 65, no_events: 0, event_only: 0, events: 65 },
    matches, seasons: [2024, 2025, 2026], league: "EPL", profileLeague: "EPL",
    profileGames: 101, profileSeasons: [2024, 2025, 2026],
  });
  assert.deepEqual(gap, {
    eventRows: 65, listed: 65, listedWithEvents: 65, listedNoEvents: 0, eventOnly: 0,
    eventSeasons: [2025, 2026], scopeSeasons: [2024, 2025, 2026], missingSeasons: [2024],
    seasonCount: 3, representedCount: 2, profileTotal: 101, profileSameLeague: true, profileSameSeasons: true,
    profileSameScope: true, profileComparable: true, profileNotListed: 36, listedExceedsProfile: false,
  });
  assert.equal(O.coverageLine(gap), "Event data: 65 of 101 games · 2 of 3 seasons · Missing: 2024/25");
  assert.equal(O.coverageHasDetails(gap), true);
  const gapDetails = O.coverageDetails(gap);
  assert.ok(gapDetails.some((d) => d.label === "Profile total" && d.text.includes("101 games") && d.text.includes("36 not listed")), JSON.stringify(gapDetails));
  assert.ok(gapDetails.some((d) => d.label === "Event rows" && d.text.includes("65")));

  const simpleMatches = Array.from({ length: 29 }, () => ({ season: 2026, events: true }));
  const simple = O.coverageSummary({
    coverage: { appearances: 29, roster_events: 29, no_events: 0, event_only: 0, events: 29 },
    matches: simpleMatches, seasons: [2026], league: "EPL", profileLeague: "EPL",
    profileGames: 29, profileSeasons: [2026],
  });
  assert.equal(O.coverageLine(simple), "Event data: 29 of 29 games");
  assert.equal(O.coverageHasDetails(simple), false);
  assert.deepEqual(O.coverageDetails(simple), [
    { label: "Event rows", text: "29: 29 listed with events" },
    { label: "Profile total", text: "29 games · 0 not listed" },
  ]);

  const listedWithEventRows = [...Array.from({ length: 36 }, () => ({ season: 2025, events: true })),
    ...Array.from({ length: 27 }, () => ({ season: 2026, events: true })),
    { season: 2025, events: false }];
  const withEventOnly = O.coverageSummary({
    coverage: { appearances: 65, roster_events: 63, no_events: 2, event_only: 2, events: 65 },
    matches: [...listedWithEventRows, { season: 2025, events: true }, { season: 2026, events: true }, { season: 2025, events: false }],
    seasons: [2024, 2025, 2026], league: "EPL", profileLeague: "EPL",
    profileGames: 101, profileSeasons: [2024, 2025, 2026],
  });
  assert.equal(withEventOnly.eventRows, 65);
  assert.equal(withEventOnly.listedWithEvents + withEventOnly.eventOnly, withEventOnly.eventRows);
  assert.equal(withEventOnly.eventOnly, 2);
  assert.equal(withEventOnly.listedNoEvents, 2);
  assert.equal(withEventOnly.profileNotListed, 36);
  assert.equal(withEventOnly.representedCount, 2);
  assert.deepEqual(withEventOnly.missingSeasons, [2024]);
  assert.equal(O.coverageLine(withEventOnly), "Event data: 63 of 101 games · 2 event-only rows · 2 listed without event data · 2 of 3 seasons · Missing: 2024/25");
  const eventOnlyDetails = O.coverageDetails(withEventOnly);
  assert.ok(eventOnlyDetails.some((d) => d.label === "Event-only" && d.text.includes("not counted as profile games") && d.text.includes("unlinked included")), JSON.stringify(eventOnlyDetails));
  assert.equal(eventOnlyDetails.find((d) => d.label === "Event rows")?.text, "65: 63 listed with events · 2 event-only");
  assert.ok(!eventOnlyDetails.find((d) => d.label === "Event rows")?.text.includes("without event data"));
  assert.equal(eventOnlyDetails.find((d) => d.label === "Listed appearances")?.text, "65: 63 with events · 2 without event data");

  const listedNoEvents = O.coverageSummary({
    coverage: { appearances: 10, roster_events: 8, no_events: 2, event_only: 0, events: 8 },
    matches: Array.from({ length: 8 }, () => ({ season: 2026, events: true })), seasons: [2026], league: "EPL", profileLeague: "EPL",
    profileGames: 10, profileSeasons: [2026],
  });
  assert.equal(O.coverageLine(listedNoEvents), "Event data: 8 of 10 games · 2 listed without event data");
  const listedDetails = O.coverageDetails(listedNoEvents);
  assert.equal(listedDetails.find((d) => d.label === "Event rows")?.text, "8: 8 listed with events");
  assert.equal(listedDetails.find((d) => d.label === "Listed appearances")?.text, "10: 8 with events · 2 without event data");
  assert.equal(listedDetails.find((d) => d.label === "Profile total")?.text, "10 games · 0 not listed");
  // Reported components reconcile: event rows = listed with events + event-only; listed = with + without events.
  const eventRow = withEventOnly.eventRows;
  const evMatch = /^(\d+): (\d+) listed with events · (\d+) event-only$/.exec(eventOnlyDetails.find((d) => d.label === "Event rows").text);
  assert.ok(evMatch && Number(evMatch[2]) + Number(evMatch[3]) === Number(evMatch[1]) && Number(evMatch[1]) === eventRow);
  const listedMatch = /^(\d+): (\d+) with events · (\d+) without event data$/.exec(eventOnlyDetails.find((d) => d.label === "Listed appearances").text);
  assert.ok(listedMatch && Number(listedMatch[2]) + Number(listedMatch[3]) === Number(listedMatch[1]) && Number(listedMatch[1]) === withEventOnly.listed);

  const otherSeasons = O.coverageSummary({
    coverage: { appearances: 65, roster_events: 65, no_events: 0, event_only: 0, events: 65 },
    matches, seasons: [2024, 2025, 2026], league: "EPL", profileLeague: "EPL",
    profileGames: 101, profileSeasons: [2025, 2026],
  });
  assert.equal(otherSeasons.profileSameSeasons, false);
  assert.equal(otherSeasons.profileSameScope, false);
  assert.equal(otherSeasons.profileComparable, false);
  assert.equal(otherSeasons.profileNotListed, null);
  assert.equal(otherSeasons.profileTotal, 101);
  assert.ok(O.coverageLine(otherSeasons).includes("Profile scope differs"));

  const otherLeague = O.coverageSummary({
    coverage: { appearances: 65, roster_events: 65, no_events: 0, event_only: 0, events: 65 },
    matches, seasons: [2024, 2025, 2026], league: "EPL", profileLeague: "La_liga",
    profileGames: 101, profileSeasons: [2024, 2025, 2026],
  });
  assert.equal(otherLeague.profileSameLeague, false);
  assert.equal(otherLeague.profileSameSeasons, true);
  assert.equal(otherLeague.profileSameScope, false);
  assert.equal(otherLeague.profileComparable, false);
  assert.equal(otherLeague.profileTotal, 101);
  assert.ok(O.coverageLine(otherLeague).includes("Profile scope differs"));
  assert.ok(O.coverageDetails(otherLeague).some((d) => d.label === "Profile total" && d.text.includes("scope differs; not compared")));

  const inverted = O.coverageSummary({
    coverage: { appearances: 65, roster_events: 65, no_events: 0, event_only: 0, events: 65 },
    matches, seasons: [2024, 2025, 2026], league: "EPL", profileLeague: "EPL",
    profileGames: 60, profileSeasons: [2024, 2025, 2026],
  });
  assert.equal(inverted.profileComparable, true);
  assert.equal(inverted.profileNotListed, 0);
  assert.equal(inverted.listedExceedsProfile, true);
  assert.equal(O.coverageLine(inverted), "Event data: 65 event rows · Profile total below listed rows · 2 of 3 seasons · Missing: 2024/25");
  assert.ok(O.coverageDetails(inverted).some((d) => d.label === "Profile total" && d.text.includes("below listed appearances")));

  const noProfile = O.coverageSummary({ coverage: { appearances: 3, roster_events: 2, no_events: 1, event_only: 0 }, matches: [], seasons: [2026] });
  assert.equal(noProfile.eventRows, 2);
  assert.equal(noProfile.profileTotal, null);
  assert.equal(noProfile.profileComparable, false);
  assert.equal(noProfile.profileNotListed, null);
  assert.equal(noProfile.representedCount, 0);
  assert.deepEqual(noProfile.missingSeasons, [2026]);
  assert.equal(O.coverageLine(noProfile), "Event data: 2 event rows · 1 listed without event data · 0 of 1 seasons · Missing: 2026/27");
});

test("poolQualification never turns a suppressed pool into zero qualifiers", () => {
  const baseline = { unit: "progressive passes", min_attempts: 15 };
  assert.deepEqual(O.poolQualification({ role: { n: 40 }, league: { n: 286 } }, baseline, "midfielder"), {
    text: "40 / 286 · min 15",
    title: "Qualified: 40 midfielder · 286 league · min. 15 progressive passes",
  });
  const none = O.poolQualification({ role: null, league: null }, baseline, "midfielder");
  assert.equal(none.text, "– / – · min 15");
  assert.equal(none.title, "Qualified: insufficient role qualifiers · insufficient league qualifiers · min. 15 progressive passes");
  assert.ok(!/\b0\b/.test(none.title), none.title);
  const one = O.poolQualification({ role: null, league: { n: 286 } }, baseline, "midfielder");
  assert.equal(one.text, "– / 286 · min 15");
  assert.equal(one.title, "Qualified: insufficient role qualifiers · 286 league · min. 15 progressive passes");
  const noView = O.poolQualification(null, baseline, "midfielder");
  assert.equal(noView.text, "– / – · min 15");
  assert.equal(O.poolQualification({ role: { n: 3 }, league: null }, { min_attempts: 8 }, "attacker").title,
    "Qualified: 3 attacker · insufficient league qualifiers · min. 8");
});

test("pctText and sharePct format valid fractions and guard non-numbers", () => {
  assert.equal(pctText(0.19), "19%");
  assert.equal(pctText(0.192), "19%");
  assert.equal(pctText(0), "0%");
  assert.equal(pctText(1), "100%");
  assert.equal(pctText(null), "–");
  assert.equal(pctText(undefined), "–");
  assert.equal(pctText(NaN), "–");
  assert.equal(pctText("0.2"), "–");

  assert.equal(sharePct(0.192), 19);
  assert.equal(sharePct(0.195), 20);
  assert.equal(sharePct(0), 0);
  assert.equal(sharePct(null), null);
  assert.equal(sharePct(undefined), null);
  assert.equal(sharePct(NaN), null);
  assert.equal(sharePct(Infinity), null);
  assert.equal(sharePct("0.5"), null);
});

test("impact percentages come from raw numerators and denominators without double rounding", () => {
  assert.equal(ratioPct(51, 101), 50);
  assert.notEqual(ratioPct(51, 101), 51);
  assert.equal(ratioPct(0, 5), 0);
  assert.equal(ratioPct(5, 5), 100);
  assert.equal(ratioPct(null, 5), null);
  assert.equal(ratioPct(5, null), null);
  assert.equal(ratioPct(5, 0), null);
  assert.equal(ratioPct(5, -1), null);
  assert.equal(ratioPct(NaN, 5), null);
  assert.equal(ratioPct(5, Infinity), null);
  assert.equal(ratioPct("5", 10), null);

  assert.equal(impactSharePct({ shots: 51, side_shots: 101, shot_share: 0.505 }, "shot"), 50);
  assert.equal(impactSharePct({ shots: 1, side_shots: 0, shot_share: 0.512 }, "shot"), 51);
  assert.equal(impactSharePct({ shots: 0, side_shots: 0, shot_share: null }, "shot"), null);
  assert.equal(impactSharePct({}, "shot"), null);
  assert.equal(impactSharePct(null, "shot"), null);

  assert.equal(impactSharePct({ xg: 0.51, side_xg: 1.01, xg_known: 2, side_xg_known: 2, xg_share: 0.505 }, "xg"), 50);
  assert.equal(impactSharePct({ xg: 0.5, side_xg: 0, xg_known: 1, side_xg_known: 1, xg_share: null }, "xg"), null);
  assert.equal(impactSharePct({ xg: 0.5, side_xg: 1, xg_known: 0, side_xg_known: 1, xg_share: null }, "xg"), null);
  assert.equal(impactSharePct({ xg: 0.5, side_xg: 1, xg_known: 1, side_xg_known: 0, xg_share: null }, "xg"), null);
  assert.equal(impactSharePct({ xg: 0.5, side_xg: 1, xg_known: 1, side_xg_known: 1, xg_share: null }, "xg"), 50);
  assert.equal(impactSharePct({ xg: 0, side_xg: 1, xg_known: 1, side_xg_known: 1, xg_share: null }, "xg"), 0);
  assert.equal(impactSharePct({ xg: 0.5, side_xg: 1, xg_known: 0, side_xg_known: 1, xg_share: 0.4 }, "xg"), 40);
  assert.equal(impactSharePct({}, "unknown"), null);
});

test("xG wording handles missing values, decimals and known counts", () => {
  assert.equal(xgText(null), "no xG yet");
  assert.equal(xgText(undefined), "no xG yet");
  assert.equal(xgText(0.75), "0.75");
  assert.equal(xgText(0), "0.00");
  assert.equal(xgText(1.2), "1.20");
  assert.equal(xgText(NaN), "–");

  assert.equal(xgKnownText(2, 3), "known for 2 of 3");
  assert.equal(xgKnownText(0, 5), "known for 0 of 5");
  assert.equal(xgKnownText(null, 3), "known for 0 of 3");
  assert.equal(xgKnownText(undefined, undefined), "known for 0 of 0");
  assert.equal(xgKnownText(2, null), "known for 2 of 0");
});

test("summaryForKind resolves combined by key and items by lookup", () => {
  const a = { key: "progpass_shot_pct", n: 125 };
  const combined = { key: "progact_shot_pct", n: 164 };
  const summary = { items: [a, { key: "cross_shot_pct", n: 5 }], combined };
  assert.equal(summaryForKind(summary, "progpass_shot_pct"), a);
  assert.equal(summaryForKind(summary, "cross_shot_pct"), summary.items[1]);
  assert.equal(summaryForKind(summary, "progact_shot_pct"), combined);
  assert.equal(summaryForKind(summary, "missing"), null);
  assert.equal(summaryForKind(null, "progact_shot_pct"), null);
  assert.equal(summaryForKind({ items: [] }, "progact_shot_pct"), null);
  assert.equal(summaryForKind({}, "progpass_shot_pct"), null);
});

test("niceAxisMax picks the first readable step and clamps bad input", () => {
  assert.equal(niceAxisMax(-1), 0.05);
  assert.equal(niceAxisMax(0), 0.05);
  assert.equal(niceAxisMax(NaN), 0.05);
  assert.equal(niceAxisMax(Infinity), 0.05);
  assert.equal(niceAxisMax(null), 0.05);
  assert.equal(niceAxisMax(undefined), 0.05);
  assert.equal(niceAxisMax(0.03), 0.05);
  assert.equal(niceAxisMax(0.05), 0.05);
  assert.equal(niceAxisMax(0.1), 0.1);
  assert.equal(niceAxisMax(0.15), 0.2);
  assert.equal(niceAxisMax(0.2), 0.2);
  assert.equal(niceAxisMax(0.25), 0.25);
  assert.equal(niceAxisMax(0.26), 0.5);
  assert.equal(niceAxisMax(0.44), 0.5);
  assert.equal(niceAxisMax(0.5), 0.5);
  assert.equal(niceAxisMax(0.51), 0.75);
  assert.equal(niceAxisMax(0.75), 0.75);
  assert.equal(niceAxisMax(0.8), 1);
  assert.equal(niceAxisMax(1), 1);
  assert.equal(niceAxisMax(2), 1);
});

test("stripPositions maps fractions to percentages, clamps markers and band width", () => {
  assert.deepEqual(stripPositions({ his: 0.25 }, 0.5), {
    his: 50, best: null, median: null, bandLeft: null, bandWidth: null,
  });
  assert.deepEqual(stripPositions({}, 0.5), {
    his: null, best: null, median: null, bandLeft: null, bandWidth: null,
  });
  assert.deepEqual(stripPositions({ his: null, best: null, median: null, p25: null, p75: null }, 0.5), {
    his: null, best: null, median: null, bandLeft: null, bandWidth: null,
  });
  assert.deepEqual(stripPositions({ his: 0.75, best: 0.4, median: 0.3 }, 0.5), {
    his: 100, best: 80, median: 60, bandLeft: null, bandWidth: null,
  });
  assert.equal(stripPositions({ his: -0.1 }, 0.5).his, 0);
  assert.deepEqual(stripPositions({
    his: 0.25, p25: 0.125, median: 0.25, p75: 0.375, best: 0.375,
  }, 0.5), {
    his: 50, best: 75, median: 50, bandLeft: 25, bandWidth: 50,
  });
  assert.deepEqual(stripPositions({ his: 0.25, p25: 0.125 }, 0.5), {
    his: 50, best: null, median: null, bandLeft: null, bandWidth: null,
  });
  assert.deepEqual(stripPositions({ his: 0.25, p75: 0.375 }, 0.5), {
    his: 50, best: null, median: null, bandLeft: null, bandWidth: null,
  });
  assert.deepEqual(stripPositions({ p25: 0.45, p75: 0.75 }, 0.5), {
    his: null, best: null, median: null, bandLeft: 90, bandWidth: 10,
  });
  assert.deepEqual(stripPositions({ p25: 0.375, p75: 0.125 }, 0.5), {
    his: null, best: null, median: null, bandLeft: 75, bandWidth: 0,
  });
});

test("stripPositions derives a nice axis when axisMax is not positive", () => {
  assert.deepEqual(stripPositions({ his: 0.25, p25: 0.125, p75: 0.375 }), {
    his: 50, best: null, median: null, bandLeft: 25, bandWidth: 50,
  });
  assert.deepEqual(stripPositions({ his: 0.25, p25: 0.125, p75: 0.375 }, 0), {
    his: 50, best: null, median: null, bandLeft: 25, bandWidth: 50,
  });
  assert.deepEqual(stripPositions({ his: 0 }, 0), {
    his: 0, best: null, median: null, bandLeft: null, bandWidth: null,
  });
});

test("viewOf selects a view and defaults to shot", () => {
  assert.equal(viewOf(shotBaseline), shotBaseline.shot);
  assert.equal(viewOf(shotBaseline, "shot"), shotBaseline.shot);
  assert.equal(viewOf(lostBaseline, "lost"), lostBaseline.lost);
  assert.equal(viewOf(shotBaseline, "lost"), null);
  assert.equal(viewOf(null), null);
  assert.equal(viewOf(undefined, "lost"), null);
});

test("baselineTitle names role best, league leader and qualification", () => {
  assert.equal(
    baselineTitle(shotBaseline, { groupLabel: "Midfielder" }),
    "Best midfielder: Name, 38%, 23 of 60 progressive passes · League leader: Name, Team, 44%, 22 of 50 progressive passes · min. 15 progressive passes",
  );
  assert.equal(
    baselineTitle({ ...shotBaseline, shot: { ...shotBaseline.shot, role: null } }, { groupLabel: "Midfielder" }),
    "League leader: Name, Team, 44%, 22 of 50 progressive passes · min. 15 progressive passes",
  );
  assert.equal(
    baselineTitle({ ...shotBaseline, shot: { ...shotBaseline.shot, league: null } }, { groupLabel: "Midfielder" }),
    "Best midfielder: Name, 38%, 23 of 60 progressive passes · min. 15 progressive passes",
  );
  assert.equal(
    baselineTitle(lostBaseline, { groupLabel: "Midfielder", view: "lost" }),
    "Best midfielder: Safe, 15%, 6 of 40 progressive passes and carries · League leader: Lead, Team, 16%, 8 of 50 progressive passes and carries · min. 20 progressive passes and carries",
  );
  assert.equal(
    baselineTitle({ ...shotBaseline, shot: { ...shotBaseline.shot, role: null, league: null } }, { groupLabel: "Midfielder" }),
    "",
  );
  assert.equal(baselineTitle(null, { groupLabel: "Midfielder" }), "");
  assert.equal(baselineTitle(shotBaseline, { groupLabel: "Midfielder", view: "lost" }), "");
});

test("qualificationText and leaderVolume format sample wording", () => {
  assert.equal(qualificationText({ min_attempts: 15, unit: "progressive passes" }), "min. 15 progressive passes");
  assert.equal(qualificationText({ min_attempts: 8, unit: "take-ons won" }), "min. 8 take-ons won");
  assert.equal(qualificationText(null), "");
  assert.equal(qualificationText({ min_attempts: 15 }), "min. 15");

  assert.equal(leaderVolume({ n: 50, shot: 22 }, "progressive passes"), "22 of 50 progressive passes");
  assert.equal(leaderVolume({ n: 60, lost: 8 }, "take-ons won"), "8 of 60 take-ons won");
  assert.equal(leaderVolume({ n: 10, shot: 0, lost: 5 }, "crosses attempted"), "0 of 10 crosses attempted");
  assert.equal(leaderVolume({ n: 50, shot: 22 }), "22 of 50");
  assert.equal(leaderVolume({ n: 10, lost: 5 }, "moves"), "5 of 10 moves");
  assert.equal(leaderVolume({ n: 10 }, "moves"), "0 of 10 moves");
});

test("hisText shows volume and share, or a dash with no actions", () => {
  assert.equal(hisText(shotBaseline.shot, shotBaseline), "24 of 125 · 19%");
  assert.equal(hisText(lostBaseline.lost, lostBaseline), "54 of 164 · 33%");
  assert.equal(hisText({ his: { n: 31, num: 2, value: 0.065 } }, shotBaseline), "2 of 31 · 6%");
  assert.equal(hisText({ his: { n: 0, num: 0, value: null } }, shotBaseline), "–");
  assert.equal(hisText(null, shotBaseline), "–");
  assert.equal(entryShareText({ n: 31, shot: 2, value: 0.065 }), "6%");
  assert.equal(entryShareText({ n: 31, lost: 3, value: 0.097 }), "10%");

  const rounded = {
    ...shotBaseline,
    shot: {
      ...shotBaseline.shot,
      league: {
        ...shotBaseline.shot.league,
        best: { id: 4, name: "Boundary", team: "Team", group: "ATT", n: 31, value: 0.065, shot: 2 },
      },
    },
  };
  assert.ok(baselineTitle(rounded, { groupLabel: "Midfielder" }).includes("League leader: Boundary, Team, 6%, 2 of 31 progressive passes"));
});

test("qualifiedNote explains missing data and qualification, and is null when qualified", () => {
  const baseline = { unit: "progressive passes", min_attempts: 15 };
  const role = { n: 10, median: 0.1, best: { n: 20, shot: 4 } };
  assert.equal(qualifiedNote({ his: { n: 125, qualified: true }, role }, baseline), null);
  assert.equal(qualifiedNote({ his: { n: 125, qualified: true }, role }, baseline), null);
  assert.equal(qualifiedNote({ his: { n: 0, qualified: false } }, baseline), "no progressive passes yet");
  assert.equal(qualifiedNote({ his: { n: 0, qualified: true } }, baseline), "no progressive passes yet");
  assert.equal(
    qualifiedNote({ his: { n: 10, qualified: false, role_applies: true, in_pool: true, meets_min: false }, role }, baseline),
    "not ranked: needs at least 15 progressive passes",
  );
  assert.equal(
    qualifiedNote({ his: { n: 20, qualified: false, role_applies: true, in_pool: false, meets_min: true }, role }, baseline),
    "not ranked: needs more event minutes (event-minute pool)",
  );
  assert.equal(
    qualifiedNote({ his: { n: 20, qualified: false, role_applies: false, in_pool: false, meets_min: true }, role }, baseline),
    "not ranked: this role is not ranked here",
  );
  assert.equal(
    qualifiedNote({ his: { n: 20, qualified: true, role_applies: true, in_pool: true, meets_min: true, pct: null }, role }, baseline),
    null,
  );
  assert.equal(
    qualifiedNote({ his: { n: 20, qualified: true, role_applies: true, in_pool: true, meets_min: true, pct: null }, role: null }, baseline),
    "not enough qualified players yet",
  );
  assert.equal(
    qualifiedNote({ his: { n: 20, qualified: false } }, baseline),
    "not ranked: needs the event-minute pool and at least 15 progressive passes",
  );
  assert.equal(qualifiedNote(null, baseline), null);
});

test("position labels and group nouns are lowercased and null-safe", () => {
  assert.equal(posLabel("ATT"), "Attacker");
  assert.equal(posLabel("MID"), "Midfielder");
  assert.equal(posLabel("DEF"), "Defender");
  assert.equal(posLabel("GK"), "Goalkeeper");
  assert.equal(posLabel("FWD"), "FWD");
  assert.equal(posLabel(null), null);

  assert.equal(groupNoun("Midfielder"), "midfielder");
  assert.equal(groupNoun("midfielder"), "midfielder");
  assert.equal(groupNoun("Attacker"), "attacker");
  assert.equal(groupNoun(null), "");
  assert.equal(groupNoun(undefined), "");

  assert.equal(groupPlural("Midfielder"), "midfielders");
  assert.equal(groupPlural("midfielder"), "midfielders");
  assert.equal(groupPlural("Defender"), "defenders");
});
