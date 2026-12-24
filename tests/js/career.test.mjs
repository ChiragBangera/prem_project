import test from "node:test";
import assert from "node:assert/strict";
import { careerNote, seasonTicks, xgGames } from "../../src/app/web/js/lib/career.js";

const full = { season: 2025, team: "Alpha FC", games: 30, xg_games: 30 };
const part = { season: 2026, team: "Alpha FC", games: 16, xg_games: 5 };
const none = { season: 2026, team: "Alpha FC", games: 9, xg_games: 0 };

test("a season says how many of its games have xG only when that is some of them", () => {
  assert.equal(xgGames(full), null);
  assert.equal(xgGames(part), 5);
  assert.equal(xgGames(none), null);                             // its xG is blank: there is nothing to qualify
});

test("the table says where its seasons come from and what xG covers", () => {
  assert.equal(careerNote([full], true), "Every league season Understat has for him. Rates use league minutes only.");
  assert.match(careerNote([full, part], true), /^Every league season Understat has for him\..* xG and its rates cover only the games Understat has published\.$/);
  assert.match(careerNote([full], false), /^The league seasons on this computer that are his for certain\. Rates/);
  assert.match(careerNote([none], false), /only the games Understat has published/);
});

test("the more seasons share a small chart, the shorter their labels", () => {
  const years = (n) => Array.from({ length: n }, (_, i) => ({ season: 2020 + i }));
  assert.equal(seasonTicks(years(4))[1], "2021/22");
  assert.equal(seasonTicks(years(6))[1], "21/22");
  assert.equal(seasonTicks(years(7))[1], "’21");
});
