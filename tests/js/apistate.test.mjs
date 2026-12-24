import test from "node:test";
import assert from "node:assert/strict";
import { asking, failed, landed } from "../../src/app/web/js/lib/apistate.js";

const epl = landed("epl", { name: "EPL" });
const down = new Error("Understat is down");

test("while another league loads, the last one stays on screen; if it cannot be loaded, it goes", () => {
  const waiting = asking(epl, "ligue1", { previous: epl.data });
  assert.equal(waiting.data.name, "EPL");                                      // no flash of an empty page
  assert.equal(waiting.refetching, true);
  const after = failed(waiting, "ligue1", down);
  assert.equal(after.data, null);                                              // never one league's numbers under another's name
  assert.equal(after.error, down);
});

test("a refresh that fails keeps what the page already showed for the same question", () => {
  const after = failed(asking(epl, "epl", { previous: epl.data }), "epl", down);
  assert.equal(after.data.name, "EPL");
  assert.equal(after.error, down);
  const again = failed(asking(after, "epl", { previous: after.data }), "epl", down);
  assert.equal(again.data.name, "EPL");
});

test("a copy from the cache is the page's own", () => {
  const after = failed(asking(epl, "ligue1", { hit: { data: { name: "Ligue 1" } }, previous: epl.data }), "ligue1", down);
  assert.equal(after.data.name, "Ligue 1");
});

test("with nothing to show meanwhile it is loading", () => {
  const first = asking(failed(asking(epl, "ligue1", { previous: epl.data }), "ligue1", down), "ligue1", { previous: null });
  assert.equal(first.loading, true);
  assert.equal(first.data, null);
});
