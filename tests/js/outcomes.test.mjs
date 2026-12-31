import test from "node:test";
import assert from "node:assert/strict";
import {
  countOf, normalizeItem, kindCounts, breakdownText, combinedText, pctText, sharePct, ratioPct, impactSharePct,
  xgText, xgKnownText, summaryForKind, niceAxisMax, stripPositions, viewOf,
  baselineLine, baselineTitle, qualificationText, leaderVolume, baselineSentence,
  hisText, entryShareText, qualifiedNote, posLabel, groupNoun, groupPlural,
} from "../../src/app/web/js/lib/outcomes.js";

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

test("breakdownText writes exact breakdown lines and respects the small-sample rule", () => {
  assert.equal(
    breakdownText({ n: 125, shot: 24, lost: 43, other: 58 }),
    "125 total — 24 came to a shot (19%) · 43 lost within 3 actions (34%) · 58 neither (46%)",
  );
  assert.equal(
    breakdownText({ n: 5, shot: 1, lost: null, other: 4 }),
    "5 total — 1 came to a shot (20%) · 4 did not come to a shot (80%)",
  );
  assert.equal(
    breakdownText({ n: 4, shot: 2, lost: null, other: 2 }),
    "4 total — 2 came to a shot · 2 did not come to a shot",
  );
  assert.equal(
    breakdownText({ n: 4, shot: 2, lost: 1, other: 1 }),
    "4 total — 2 came to a shot · 1 lost within 3 actions · 1 neither",
  );
  assert.equal(breakdownText({ n: 0, shot: 0, lost: null }), "");
  assert.equal(breakdownText({}), "");
  assert.equal(
    breakdownText({ n: 10, shot: 2, lost: null }),
    "10 total — 2 came to a shot (20%) · 8 did not come to a shot (80%)",
  );
  assert.equal(
    breakdownText({ n: 10, shot: 2, lost: null, shot_share: 0.25, other_share: 0.75 }),
    "10 total — 2 came to a shot (20%) · 8 did not come to a shot (80%)",
  );
  assert.equal(
    breakdownText({ n: 31, shot: 2, lost: null, shot_share: 0.065, other_share: 0.935 }),
    "31 total — 2 came to a shot (6%) · 29 did not come to a shot (94%)",
  );
  assert.equal(
    breakdownText({ n: 31, shot: 2, lost: 3, other: 26, shot_share: 0.065, lost_share: 0.097, other_share: 0.838 }),
    "31 total — 2 came to a shot (6%) · 3 lost within 3 actions (10%) · 26 neither (84%)",
  );
});

test("combinedText guards n >= 20 and writes the exact combined sentence", () => {
  assert.equal(
    combinedText({ n: 164, shot: 29, lost: 54, other: 81 }),
    "Of 164 progressive passes and carries: 29 (18%) were in a move that came to a shot · 54 (33%) were followed by his side losing the ball within three more actions · 81 (49%) were in moves that did neither.",
  );
  assert.equal(combinedText({ n: 19, shot: 1, lost: 4, other: 14 }), null);
  assert.equal(combinedText(null), null);
  assert.equal(combinedText({}), null);
  assert.equal(
    combinedText({ n: 20, shot: 5, lost: 5 }),
    "Of 20 progressive passes and carries: 5 (25%) were in a move that came to a shot · 5 (25%) were followed by his side losing the ball within three more actions · 10 (50%) were in moves that did neither.",
  );
  assert.equal(
    combinedText({ n: 31, shot: 2, lost: 3, other: 26, shot_share: 0.065, lost_share: 0.097, other_share: 0.838 }),
    "Of 31 progressive passes and carries: 2 (6%) were in a move that came to a shot · 3 (10%) were followed by his side losing the ball within three more actions · 26 (84%) were in moves that did neither.",
  );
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

test("baselineLine joins available role and league phrases with exact wording", () => {
  assert.equal(
    baselineLine(shotBaseline, { groupLabel: "Midfielder" }),
    "Typical midfielder 16% · Best in league 44% (Name)",
  );
  assert.equal(
    baselineLine(shotBaseline, { groupLabel: "midfielder" }),
    "Typical midfielder 16% · Best in league 44% (Name)",
  );
  assert.equal(
    baselineLine({ ...shotBaseline, shot: { ...shotBaseline.shot, role: null } }, { groupLabel: "Midfielder" }),
    "Best in league 44% (Name)",
  );
  assert.equal(
    baselineLine({ ...shotBaseline, shot: { ...shotBaseline.shot, league: null } }, { groupLabel: "Midfielder" }),
    "Typical midfielder 16%",
  );
  assert.equal(
    baselineLine({ ...shotBaseline, shot: { ...shotBaseline.shot, role: null, league: null } }, { groupLabel: "Midfielder" }),
    "Not enough qualified players yet",
  );
  assert.equal(
    baselineLine({ ...shotBaseline, shot: { ...shotBaseline.shot, role: { median: null, best: { name: "Name" } }, league: null } }, { groupLabel: "Midfielder" }),
    "Not enough qualified players yet",
  );
  assert.equal(baselineLine(shotBaseline, { groupLabel: "Midfielder", view: "lost" }), null);
  assert.equal(
    baselineLine(lostBaseline, { groupLabel: "Midfielder", view: "lost" }),
    "Typical midfielder 20% · Best in league 16% (Lead)",
  );
  assert.equal(baselineLine(null, { groupLabel: "Midfielder" }), null);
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

test("baselineSentence writes the full comparison sentence and handles missing pools", () => {
  assert.equal(
    baselineSentence(shotBaseline, { groupLabel: "Midfielder" }),
    "Midfielders: typical 16% · best 38% (Name, 23 of 60) · League: typical 14% · best 44% (Name, 22 of 50) · 286 qualified (min. 15 progressive passes)",
  );
  assert.equal(
    baselineSentence(lostBaseline, { groupLabel: "Midfielder", view: "lost" }),
    "Midfielders: typical 20% · best 15% (Safe, 6 of 40) · League: typical 25% · best 16% (Lead, 8 of 50) · 300 qualified (min. 20 progressive passes and carries) · lower is better",
  );
  assert.equal(
    baselineSentence({ ...shotBaseline, shot: { ...shotBaseline.shot, role: null } }, { groupLabel: "Midfielder" }),
    "Midfielders: not enough qualified players · League: typical 14% · best 44% (Name, 22 of 50) · 286 qualified (min. 15 progressive passes)",
  );
  assert.equal(
    baselineSentence({ ...shotBaseline, shot: { ...shotBaseline.shot, league: null } }, { groupLabel: "Midfielder" }),
    "Midfielders: typical 16% · best 38% (Name, 23 of 60) · League: not enough qualified players",
  );
  assert.equal(
    baselineSentence({ ...shotBaseline, shot: { ...shotBaseline.shot, role: null, league: null } }, { groupLabel: "Midfielder" }),
    "Midfielders: not enough qualified players · League: not enough qualified players",
  );
  assert.equal(baselineSentence(null, { groupLabel: "Midfielder" }), "");
  assert.equal(baselineSentence(shotBaseline, { groupLabel: "Midfielder", view: "lost" }), "");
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
  assert.equal(baselineLine(rounded, { groupLabel: "Midfielder" }), "Typical midfielder 16% · Best in league 6% (Boundary)");
  assert.ok(baselineSentence(rounded, { groupLabel: "Midfielder" }).includes("best 6% (Boundary, 2 of 31)"));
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
