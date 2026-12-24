import test from "node:test";
import assert from "node:assert/strict";
import { allowance, progressText } from "../../src/app/web/js/lib/running.js";

test("a used-up week is full, and no weekly number is never full", () => {
  assert.deepEqual(allowance({ weekly_limit: 20, left: 6 }), { every: false, full: false });
  assert.deepEqual(allowance({ weekly_limit: 20, left: 0 }), { every: false, full: true });
  assert.deepEqual(allowance({ weekly_limit: null, left: null }), { every: true, full: false });   // null <= 0 is true in JavaScript
});

test("how far a season is, with the matches Sofascore did not track named", () => {
  assert.equal(progressText({ stored: 14, tracked: 14 }, 160), "14 of 160 matches");
  assert.equal(progressText({ stored: 14, tracked: 12 }, 160), "14 of 160 matches, 12 with tracking");
  assert.equal(progressText({ stored: 0, tracked: 0 }, 1), "0 of 1 match");
  assert.equal(progressText({ stored: 3, tracked: 3 }, undefined), "3 matches");                  // the matches played are not known
});
