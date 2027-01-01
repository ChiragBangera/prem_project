#!/usr/bin/env node
// End-to-end behaviour checks against a running server (use --demo so the data is deterministic).
//
//   prem serve --demo --no-open --port 8765 --today 2027-03-10 &
//   node tools/e2e.mjs --base http://127.0.0.1:8765
//
// Every check drives the real UI in headless Chromium. Exit code 1 if any check fails. The demo world fills in its own match pages and
// event data in the background (a few minutes); the script waits for the Premier League's current season before it checks anything
// that needs them. Pass --chromium /path/to/chrome to use a browser Playwright did not install, and --only "some words" to run just the checks
// whose name contains them. Set E2E_SLOW_API=900 to delay every API answer by that many milliseconds, as a slow machine would.
import { createRequire } from "node:module";

const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, all) => (a.startsWith("--") ? [...acc, [a.slice(2), all[i + 1]]] : acc), []));
const base = args.base || "http://127.0.0.1:8765";

function loadPlaywright() {
  for (const root of [process.env.PLAYWRIGHT_MODULE, "/opt/node22/lib/node_modules/", process.cwd() + "/"].filter(Boolean)) {
    try { return createRequire(root)("playwright"); } catch (_) { /* next */ }
  }
  throw new Error("Playwright not found. Install it with `npm i -D playwright` or set PLAYWRIGHT_MODULE.");
}
const { chromium } = loadPlaywright();

const results = [];
let page, ctx, consoleErrors;

async function fresh(viewport = { width: 1440, height: 900 }, colorScheme = "light") {
  if (ctx) await ctx.close();
  ctx = await browser.newContext({ viewport, colorScheme });
  // E2E_SLOW_API=900 holds every API answer back that many milliseconds, which is how a slow CI machine behaves: it is how the checks were made to survive one
  if (process.env.E2E_SLOW_API) await ctx.route("**/api/**", async (route) => { await new Promise((done) => setTimeout(done, Number(process.env.E2E_SLOW_API))); await route.continue(); });
  page = await ctx.newPage();
  consoleErrors = [];
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
  page.on("pageerror", (e) => consoleErrors.push(String(e)));
}

const settled = async () => {
  await page.waitForFunction(() => !document.querySelector(".skeleton, [aria-busy='true']"), null, { timeout: 30000 });
  // a page drawn from a stored copy asks again and re-draws when the answer lands, which can shift the layout (and a scroll hides a tooltip): let it finish
  await page.waitForFunction(() => !document.querySelector(".is-refetching"), null, { timeout: 30000 });
  await page.waitForTimeout(250);
};
const go = async (hash) => { await page.keyboard.press("Escape"); await page.goto(`${base}/#${hash}`); await settled(); };
/**
 * Hover as a person does: bring the control into view first, let the page's scroll event come and go, then point at it. The tooltip hides on any
 * scroll (it should: it would be left hanging off something that moved), and Playwright's own scroll-into-view lands just after the pointer does.
 */
const hoverSteadily = async (locator) => {
  await locator.scrollIntoViewIfNeeded();
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
  await locator.hover();
};
const h1 = () => page.locator("h1.page-title, .dk-railhead h1").first().innerText();   // a desk page (Scout, Teams) carries its title in the rail
const bodyText = () => page.locator("main").innerText();
const noBug = async () => expect(!(await bodyText()).includes("This page hit a bug"), "the page crashed: " + (await bodyText()).slice(0, 160));
/** "587 players" / "Top 10 of 27" at the head of the results bar -> the number of rows the list is about. */
const resultCount = async () => {
  const lead = (await page.locator(".results-bar").first().innerText()).split("\n")[0];
  const m = /(\d[\d,]*)\s+(?:players|teams)/.exec(lead) || /of\s+(\d[\d,]*)/.exec(lead);
  return { lead, n: m ? Number(m[1].replace(/,/g, "")) : NaN };
};

async function check(name, fn) {
  if (args.only && !name.includes(args.only)) return;
  try {
    await fn();
    results.push({ name, ok: true });
    console.log(`  ok    ${name}`);
  } catch (err) {
    results.push({ name, ok: false, err });
    console.log(`  FAIL  ${name}\n        ${String(err.message || err).split("\n")[0]}`);
    if (args.debug) console.log("        page says:", JSON.stringify((await page.evaluate(() => (document.querySelector(".palette-list") || document.querySelector("main"))?.innerText.slice(0, 240))) || ""));
  }
}
const expect = (cond, msg) => { if (!cond) throw new Error(msg); };

const ordinalOf = (n) => {
  const s = ["th", "st", "nd", "rd"];
  const v = n % 100;
  return n + (s[(v - 20) % 10] || s[v] || s[0]);
};

/** Expected single coverage line, derived from the exact profile/outcomes JSON the page consumes. */
function coverageLineFrom(profile, outcomes) {
  const c = outcomes?.coverage || {};
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const fmt = (n) => Math.round(n).toLocaleString("en-GB");
  const listedWithEvents = num(c.roster_events) ?? 0;
  const eventOnly = num(c.event_only) ?? 0;
  const fromMatches = (outcomes.matches || []).filter((m) => m?.events).length;
  const eventRows = num(c.events) ?? (fromMatches || listedWithEvents + eventOnly);
  const listed = num(c.appearances) ?? 0;
  const listedNoEvents = num(c.no_events) ?? Math.max(0, listed - listedWithEvents);
  const scopeSeasons = [...new Set((outcomes.scope?.seasons || []).map(Number).filter(Number.isFinite))].sort((a, b) => a - b);
  const allEventSeasons = [...new Set((outcomes.matches || [])
    .filter((m) => m?.events && m.season != null)
    .map((m) => Number(m.season))
    .filter(Number.isFinite))].sort((a, b) => a - b);
  const eventSeasons = allEventSeasons.filter((s) => scopeSeasons.includes(s));
  const missing = scopeSeasons.filter((s) => !eventSeasons.includes(s));
  const profileSeasons = profile?.scope?.seasons;
  const profileSameSeasons = Array.isArray(profileSeasons)
    && profileSeasons.length === scopeSeasons.length
    && [...profileSeasons].map(Number).sort((a, b) => a - b).every((s, i) => s === scopeSeasons[i]);
  const outLeague = outcomes.scope?.league;
  const profileLeague = profile?.scope?.league;
  const profileSameLeague = outLeague == null && profileLeague == null
    ? true
    : Boolean(outLeague && profileLeague && String(outLeague) === String(profileLeague));
  const profileSameScope = profileSameSeasons && profileSameLeague;
  const profileTotal = num(profile?.detail?.player?.games);
  const profileComparable = profileSameScope && profileTotal != null;
  const listedExceedsProfile = profileComparable && listed > profileTotal;
  const main = profileComparable && !listedExceedsProfile
    ? `${fmt(listedWithEvents)} of ${fmt(profileTotal)} games`
    : `${fmt(eventRows)} event rows`;
  const extras = [];
  if (profileTotal != null && !profileSameScope) extras.push("Profile scope differs");
  else if (listedExceedsProfile) extras.push("Profile total below listed rows");
  if (eventOnly > 0) extras.push(`${fmt(eventOnly)} event-only ${eventOnly === 1 ? "row" : "rows"}`);
  if (listedNoEvents > 0) extras.push(`${fmt(listedNoEvents)} listed without event data`);
  if (missing.length) {
    extras.push(`${eventSeasons.length} of ${scopeSeasons.length} seasons`);
    extras.push(`Missing: ${missing.map((s) => `${s}/${String(s + 1).slice(-2)}`).join(", ")}`);
  }
  return [`Event data: ${main}`, ...extras].join(" · ");
}

/** Record the exact profile/outcomes JSON the page consumes and serve that same snapshot on any repeat request. */
async function snapshotPlayerApi(id, transform = {}) {
  const snap = {};
  await page.route(new RegExp(`/api/player/${id}(?:/outcomes)?(?:\\?|$)`), async (route) => {
    const u = new URL(route.request().url());
    const key = u.pathname.endsWith("/outcomes") ? "outcomes" : "profile";
    if (!snap[key]) {
      const res = await route.fetch();
      const raw = await res.json();
      snap[key] = transform[key] ? await transform[key](raw) : raw;
    }
    await route.fulfill({ json: snap[key] });
  });
  return snap;
}

function adjustedTakeTitleFrom(outcomes) {
  const his = outcomes?.baselines?.takeon_shot_pct?.shot?.his;
  if (!his || his.pct == null) throw new Error("take-ons fixture has no adjusted percentile: " + JSON.stringify(his));
  return `Adjusted role percentile: ${ordinalOf(Math.round(his.pct))} (small-sample adjustment, shared ties; not a raw share rank)`;
}

const browser = await chromium.launch({ executablePath: args.chromium || process.env.CHROMIUM_PATH || undefined });
await fresh();

// The demo world writes its own match pages and event data in the background. Wait until the Premier League's current season has both.
console.log("Waiting for the demo world's background data (Premier League, current season)");
{
  const deadline = Date.now() + 240000;
  let ready = false;
  while (Date.now() < deadline && !ready) {
    const status = await (await page.request.get(`${base}/api/data/status`)).json();
    const epl = (status.events || []).filter((e) => e.league === "EPL").sort((a, b) => b.season - a.season)[0];
    ready = Boolean(epl && epl.status && !epl.status.running && epl.status.finished && epl.matches > 20);
    if (!ready) await page.waitForTimeout(2000);
  }
  if (!ready) { console.log("  the demo world did not finish its event data in time; checks that need it will fail"); }
}

console.log("Boot and navigation");
await check("briefing loads with findings, results with scorers, and no console errors", async () => {
  await go("/");
  expect((await h1()) === "Briefing", "H1 should be Briefing");
  expect((await page.locator(".insight").count()) >= 3, "expected at least three insight cards");
  expect((await page.locator(".mc").count()) >= 3, "expected the latest results as match cards");
  expect((await page.locator(".mc .mc-scorer").count()) >= 1, "match cards should name their scorers");
  expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
});
await check("rail navigation reaches every section", async () => {
  for (const [label, title] of [["League", "League table"], ["Matches", "Matches"], ["Scout", "Scout"], ["Teams", "Teams"], ["Compare", "Players side by side"], ["Shortlist", "Players you are tracking"],
    ["Dictionary", "Data dictionary"], ["Guide", "Where to find things"], ["Data", "Data"], ["Briefing", "Briefing"]]) {
    await page.locator(".rail .nav-item", { hasText: label }).first().click();
    await settled();
    expect((await h1()) === title, `${label}: H1 was "${await h1()}"`);
    await noBug();
  }
});
await check("the retired forecast and method addresses still land somewhere useful", async () => {
  await go("/forecast");
  await page.waitForFunction(() => document.querySelector("h1.page-title")?.textContent === "Briefing", null, { timeout: 8000 });
  await go("/method");
  await page.waitForFunction(() => document.querySelector("h1.page-title")?.textContent === "Data dictionary", null, { timeout: 8000 });
});
await check("unknown route shows a friendly page", async () => {
  await go("/nowhere");
  expect((await page.locator("main").innerText()).includes("No such page"), "missing 404 message");
});

await check("back and forward return to the same tab, the same point down the page and the same league", async () => {
  const hash = () => decodeURIComponent(new URL(page.url()).hash);
  const league = () => page.locator(".scope-controls select").first().inputValue();
  await go("/league");
  await page.locator("table tbody tr").nth(3).click();
  await settled();
  const teamPage = hash();
  await page.locator(".tabs button", { hasText: "Matches" }).click();
  await settled();
  await page.locator(".tabs button", { hasText: "Players" }).click();
  await settled();
  await page.goBack(); await settled();
  expect(hash().includes("tab=matches"), "Back from a tab should open the tab before it, not leave the page: " + hash());
  await page.goBack(); await settled();
  expect(hash() === teamPage, "a second Back should be the team's first tab: " + hash());
  await page.goBack(); await settled();
  expect(hash() === "#/league", "a third Back should be the league table: " + hash());
  await go("/scout");
  await page.locator(".dk-scroll").evaluate((el) => { el.scrollTop = 1400; });   // the list scrolls in its own box
  await page.waitForTimeout(400);
  const y = await page.locator(".dk-scroll").evaluate((el) => Math.round(el.scrollTop));
  await page.locator("main a[href*='#/player/']").nth(32).click();
  await settled();
  await page.goBack(); await settled();
  await page.waitForTimeout(300);
  const back = await page.locator(".dk-scroll").evaluate((el) => Math.round(el.scrollTop));
  expect(y > 300 && Math.abs(back - y) < 40, `Back to Scout should land where the list was left (${y}), not at ${back}`);
  await go("/league");
  const before = await league();
  await page.locator(".scope-controls select").first().selectOption({ index: 1 });
  await settled();
  expect((await league()) !== before, "the league should have changed");
  await page.goBack(); await settled();
  expect((await league()) === before, `Back should undo the league switch (${before}), not keep ${await league()}`);
});
console.log("Search palette");
await check("Ctrl+K finds a team and opens it", async () => {
  await go("/");
  await page.keyboard.press("Control+k");
  await page.locator(".palette input").fill("everton");
  await page.locator(".palette-item", { hasText: "Everton" }).first().waitFor();
  await page.keyboard.press("Enter");
  await settled();
  expect((await h1()) === "Everton", "should land on the Everton page");
});
await check("palette finds a player by partial name and a page by its name", async () => {
  await go("/");
  await page.keyboard.press("/");
  await page.locator(".palette input").fill("milov");
  await page.locator(".palette-item", { hasText: "Luka Milović" }).first().waitFor();
  await page.locator(".palette-item", { hasText: "Luka Milović" }).first().click();
  await settled();
  expect((await h1()).includes("Milović"), "should land on the player page");
  await page.keyboard.press("Control+k");
  await page.locator(".palette input").fill("dictionary");
  await page.locator(".palette-item", { hasText: "Dictionary" }).first().waitFor();
  await page.keyboard.press("Escape");
  expect((await page.locator(".palette").count()) === 0, "Escape should close the palette");
});

console.log("League");
await check("table views and venue filter change the data", async () => {
  await go("/league");
  const first = await page.locator("table.dk-sheet tbody tr").first().innerText();
  expect((await page.locator("table.dk-sheet tbody tr").count()) === 20, "20 teams expected");
  await page.locator(".dk-sets").getByRole("tab", { name: "Expected" }).click();
  await settled();
  expect(page.url().includes("view=expected"), "the table view should be in the address");
  expect(await page.locator("table.dk-sheet thead th", { hasText: "Pts-xPts" }).count(), "the expected view should show points minus expected points");
  await page.locator("table.dk-sheet thead th", { hasText: "xPts rank" }).click();
  await page.waitForSelector(".dk-menu");
  expect((await page.locator(".dk-menu h3").innerText()) === "Rank on expected points", "a heading's menu names the measure in full");
  expect((await page.locator(".dk-menu .dk-hist i").count()) >= 8, "and draws its spread across the league");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Home", exact: true }).click();
  await settled();
  expect(page.url().includes("venue=h"), "venue should be in the URL");
  const played = await page.locator("table.dk-sheet tbody tr").first().innerText();
  expect(played !== first, "home-only table should differ");
});
await check("clicking a team row opens the team page", async () => {
  await go("/league");
  await page.locator("table.dk-sheet tbody tr").first().click();
  await settled();
  expect((await page.locator(".tabs button", { hasText: "Style & maps" }).count()) === 1, "team tabs missing");
});

console.log("Scout: nothing is pre-selected and every control is yours");
await check("it lists everyone, with no filter, lens or sort chosen for you", async () => {
  await go("/scout");
  const { n, lead } = await resultCount();
  expect(n > 300, "everyone should be listed: " + lead);
  expect(!page.url().includes("?"), "no filter should be in the address: " + page.url());
  const pressed = await page.locator(".dk-rail [aria-label=Role] .chip[aria-pressed=true]").allInnerTexts();
  expect(pressed.length === 1 && pressed[0].trim() === "All", "only the All role chip is on, saw: " + pressed.join(" | "));
  expect((await page.locator(".dk-ready-btn.lens[aria-pressed=true]").count()) === 0, "no ready-made search should be on");
  expect((await page.locator(".dk-rule").count()) === 0 && (await page.locator(".fchip").count()) === 0, "no rule and no filter chip to start with");
  expect((await page.locator(".results-bar").innerText()).includes("no filters"), "the bar should say nothing is filtered");
  const widths = await page.locator("table.dk-sheet thead th").evaluateAll((ths) => [...new Set(ths.slice(1).map((t) => Math.round(t.getBoundingClientRect().width)))]);
  expect(widths.length === 1, "every measure column should be the same width, saw: " + widths.join(", "));
  expect((await page.locator("table.dk-sheet tbody tr").first().evaluate((tr) => tr.getBoundingClientRect().top)) < 420, "the table should start near the top of the screen");
});
await check("a lens is an explained quick filter that leaves your other choices alone", async () => {
  await go("/scout");
  const all = (await resultCount()).n;
  await page.locator(".dk-ready-btn.lens", { hasText: "Goal threats" }).click();
  await settled();
  expect(page.url().includes("lens=goal_threats"), "the lens should be in the address");
  const lensOnly = (await resultCount()).n;
  expect(lensOnly > 5 && lensOnly < all, `the lens should narrow the list (${all} -> ${lensOnly})`);
  const panel = await page.locator(".dk-ready-item.on").innerText();
  expect(panel.includes("Non-penalty xG per 90") && /Edit these rules/.test(panel), "the search should say which rules it applies and offer them for editing");
  expect(page.url().includes("sort=") && page.url().includes("cols="), "it should also show its measures and rank by its main one: " + page.url());
  await page.locator(".dk-rail .chip", { hasText: /^Attackers/ }).click();
  await settled();
  const both = (await resultCount()).n;
  expect(both > 0 && both < lensOnly, `a role on top of the lens should narrow it further (${lensOnly} -> ${both})`);
  expect(page.url().includes("lens=goal_threats") && page.url().includes("r=ATT"), "both choices should be in the address");
  await page.getByRole("button", { name: "Switch off" }).first().click();
  await settled();
  expect(!page.url().includes("lens=") && page.url().includes("r=ATT"), "switching the lens off should keep the role");
});
await check("a metric filter, the profile filter and Top N each narrow the list on their own", async () => {
  await go("/scout?f=npxg90>=p80");
  const rule = await resultCount();
  expect(rule.n > 20 && rule.n < 200, "a top-20% npxG rule should keep a fifth or so: " + rule.lead);
  expect((await page.locator(".fchip", { hasText: "npxG/90" }).count()) === 1, "the rule should show as a chip");
  await go("/scout?tag=poacher");
  const tagged = (await resultCount()).n;
  expect(tagged > 3 && tagged < 80 && (await page.locator(".fchip", { hasText: "Poacher" }).count()) === 1, "the profile filter should narrow the list and show as a chip: " + tagged);
  await page.locator("table.dk-sheet tbody tr").first().click();
  await page.waitForSelector(".dk-peek");
  expect((await page.locator(".dk-peek .tag", { hasText: "Poacher" }).count()) === 1 && (await page.locator(".dk-peek .dk-pbar").count()) >= 4, "a row opens the player beside the list, with his profile and ranked bars");
  expect(page.url().includes("/scout"), "opening the panel should not leave the list");
  await go("/scout?top=10");
  expect((await page.locator("table.dk-sheet tbody tr").count()) === 10, "Top 10 should show ten rows");
  expect((await resultCount()).lead.startsWith("Top 10 of"), "the results bar should say it is the top ten");
});
await check("any metric can be a column and a sort, blanks never sort as zero", async () => {
  await go("/scout?cols=defending&sort=tackles90");
  const heads = await page.locator("table.dk-sheet thead th").allInnerTexts();
  expect(heads.some((t) => t.startsWith("Tackles/90")) && heads.some((t) => t.startsWith("Int/90")), "the defending columns should be shown: " + heads.join(" | ").slice(0, 200));
  expect((await page.locator("table.dk-sheet thead th.sorted").innerText()).startsWith("Tackles/90"), "the table should be sorted by tackles");
  expect((await page.locator(".dk-foot").innerText()).includes("Sorted by tackles per 90, highest first"), "the foot of the table should say how the list is sorted");
  await page.locator("table.dk-sheet thead th", { hasText: "Tackle %" }).first().hover();
  await page.waitForTimeout(200);
  expect((await bodyText()).includes("Tackle success"), "pointing at a short heading should give the measure's full name");
  await page.locator("table.dk-sheet thead th", { hasText: "Tackle %" }).first().click();    // a heading opens its menu: meaning, spread, sort, keep
  await page.waitForSelector(".dk-menu");
  expect((await page.locator(".dk-menu .dk-hist i").count()) > 10, "the menu should draw the measure's spread");
  await page.locator(".dk-menu").getByRole("button", { name: "Highest first" }).click();
  await settled();
  expect(!page.url().includes("sort=tackles90") && page.url().includes("sort="), "clicking another heading should change the sort: " + page.url());
});
await check("player rows carry event metrics once event data is stored", async () => {
  await go("/scout?cols=passing");
  const cells = await page.locator("table.dk-sheet tbody tr").evaluateAll((rows) => rows.slice(0, 40).map((r) => r.innerText));
  expect(cells.some((t) => /\d+%/.test(t)), "pass accuracy should have values for players with event data");
});
await check("text search narrows the list and a role chip and reset bring it back", async () => {
  await go("/scout");
  const everyone = (await resultCount()).n;
  await page.getByPlaceholder("Search by player or club").fill("everton");
  await page.waitForTimeout(500);
  const teams = await page.locator("table.dk-sheet tbody tr .cell-player .sub").allInnerTexts();
  expect(teams.length > 3 && teams.every((t) => t.startsWith("Everton")), "search should keep Everton players only");
  await page.getByRole("button", { name: /Clear all|Reset/ }).first().click();
  await settled();
  expect((await resultCount()).n === everyone, "clearing should bring everyone back");
});
await check("the map draws every player in the selection and honours Top N", async () => {
  await go("/scout?view=map");
  await page.waitForSelector(".chart svg circle");
  expect((await page.locator(".chart svg .dot-mark").count()) > 100, "expected a dot for most players");
  await go("/scout?view=map&top=20");
  expect((await page.locator(".chart svg .dot-mark").count()) <= 20, "Top 20 should limit the map as well as the table");
});
await check("the map starts from a question, and a trend names who stands off it", async () => {
  await go("/scout?view=map");
  await page.waitForSelector(".map-questions .chip");
  expect((await page.locator(".chart svg .trend-line").count()) === 0, "no trend until a question asks for one");
  await page.getByRole("button", { name: "Busy, or productive?" }).click();
  await page.waitForSelector(".chart svg .trend-line");
  expect((await page.locator(".chart svg .trend-line").count()) >= 2, "one trend line per role");
  expect((await page.locator(".map-off .map-off-col").count()) === 2 && (await page.locator(".map-off li").count()) >= 1, "who is furthest below and above the line");
  await page.getByText("Draw the trend and name who is furthest from it").click();
  expect((await page.locator(".chart svg .trend-line").count()) === 0, "the trend can be switched off");
});
await check("ticking two players enables Compare", async () => {
  await go("/scout");
  await page.locator("table.dk-sheet tbody tr input[type=checkbox]").nth(0).check();
  await page.locator("table.dk-sheet tbody tr input[type=checkbox]").nth(1).check();
  await page.locator(".tray").getByRole("button", { name: /Compare 2/ }).click();
  await settled();
  expect(page.url().includes("/compare?ids="), "should be on compare");
  await page.waitForSelector(".radar .rd-shape");
  expect((await page.locator(".radar .rd-shape").count()) >= 2, "one shape per player on the radar");
  expect((await page.locator(".cmp-head").count()) === 2, "two player cards expected");
});
await check("age filter narrows to known ages", async () => {
  await go("/scout?age=16-22&unk=0");
  const subs = await page.locator("table.dk-sheet tbody tr .cell-player .sub").allInnerTexts();
  expect(subs.length > 0, "some young players expected in the demo world");
  expect(subs.every((t) => Number(t.split(" · ").pop()) <= 22), "everyone should be 22 or younger: " + subs.slice(0, 3).join(" | "));
});

console.log("Teams: the same explorer, one level up");
await check("every team is listed, lenses explain themselves, and event measures are filled in", async () => {
  await go("/teams");
  expect((await resultCount()).n === 20, "20 teams expected");
  await page.locator(".dk-ready-btn.lens", { hasText: "High press" }).click();
  await settled();
  const pressing = (await resultCount()).n;
  expect(pressing > 0 && pressing < 20, "the lens should keep some of the teams: " + pressing);
  expect(page.url().includes("lens="), "the lens should be in the address");
  await go("/teams?cols=possession&sort=poss");
  const poss = await page.locator("table.dk-sheet tbody tr").evaluateAll((rows) => rows.slice(0, 20).map((r) => r.innerText));
  expect(poss.filter((t) => /\d+%/.test(t)).length >= 15, "possession should be known for the teams with event data");
});
await check("a formation narrows the teams, and the rail says what it keeps", async () => {
  await go("/teams");
  const chips = page.locator(".dk-rail [aria-label=Formation] .chip");
  expect((await chips.count()) >= 2, "the usual formations should be listed with their counts");
  const label = await chips.first().innerText();
  const n = Number(label.trim().split(/\s+/).pop());
  await chips.first().click();
  await settled();
  expect(page.url().includes("form="), "the formation should be in the address");
  expect((await resultCount()).n === n, `the count on the chip should be the count of the list (${label})`);
  expect((await page.locator(".fchip").count()) === 1, "and it should show as a filter pill");
});
await check("the team map plots all twenty, and a row opens the team beside the list", async () => {
  await go("/teams?view=map");
  await page.waitForSelector(".chart svg circle");
  expect((await page.locator(".chart svg .dot-mark").count()) === 20, "20 dots expected");
  await go("/teams");
  await page.locator("table.dk-sheet tbody tr").first().click();
  await page.waitForSelector(".dk-peek");
  expect((await page.locator(".dk-peek .dk-pbar").count()) >= 6 && page.url().includes("/teams"), "a row opens the team's ranks beside the list, without leaving it");
  await page.locator(".dk-peek a", { hasText: "Open team page" }).click();
  await settled();
  expect(page.url().includes("/team/"), "should open a team page");
});

console.log("Team page");
await check("every tab opens", async () => {
  await go("/team/Arsenal");
  for (const tab of ["Players", "Style & maps", "Chances", "Matches", "History", "Overview"]) {
    await page.locator(".tabs button", { hasText: tab }).first().click();
    await settled();
    await noBug();
    expect((await page.locator("main .card").count()) >= 1, `${tab}: no content`);
  }
});
await check("player maps: a player the event data has nothing for gets a notice, not a crash", async () => {
  // the server answers {available: false, reason} when he is not in the event data yet (a half-fetched season, or no safe match); the map lab used to read grids off it
  await page.route("**/api/maps/player/100007*", (route) => route.fulfill({ json: { scope: {}, player_id: 100007, available: false, reason: "He has no matches in the event data." } }));
  await go("/player/100007?tab=maps");                                    // another player than the next check uses: a page is drawn from its stored copy first
  await noBug();
  expect((await bodyText()).includes("He has no matches in the event data."), "the reason should be shown");
  await page.unroute("**/api/maps/player/100007*");
});
await check("player maps: passes can be shown completed, not completed or both, and the lost ones end in a cross", async () => {
  await go("/player/100844?tab=maps");
  await page.waitForSelector(".maplab svg");
  await page.locator(".maplab-tabs button", { hasText: /^Passes$/ }).click();
  await page.locator(".chip", { hasText: "All open play" }).click();      // the layer opens on Progressive, which is completed passes only
  await page.waitForTimeout(200);
  const which = (name) => page.getByRole("button", { name, exact: true }).first();
  const lost = () => page.locator(".maplab svg .pass-lost-end").count();
  const arrows = () => page.locator(".maplab svg line[marker-end]").count();
  const asked = parseInt((await page.locator(".mapfacts").innerText()).match(/NOT COMPLETED\s+(\d+)/i)?.[1] ?? "-1", 10);
  expect((await lost()) > 0 && (await arrows()) > 0, "both kinds should be drawn at first");
  expect((await lost()) === asked, `the Not completed fact (${asked}) should match the crosses drawn (${await lost()})`);
  await which("Completed").click();
  expect((await lost()) === 0 && (await arrows()) > 0, "Completed: arrows only");
  await which("Not completed").click();
  expect((await lost()) === asked && (await arrows()) === 0, "Not completed: crosses only");
  await which("Both").click();
  await page.locator(".chip", { hasText: "Into the final third" }).click();
  await which("Not completed").click();
  expect((await arrows()) === 0 && (await lost()) > 0, "the choice also works on the other filters");
  await page.locator(".chip", { hasText: "Progressive" }).click();
  expect((await which("Not completed").count()) === 0, "progressive passes are all completed: no choice");
});
await check("player maps: take-ons and defensive actions can be narrowed to the ones that worked, or did not", async () => {
  await go("/player/100844?tab=maps");
  await page.waitForSelector(".maplab svg");
  const which = (name) => page.getByRole("button", { name, exact: true }).first();
  const marks = () => page.locator(".maplab svg circle:not(.mark):not(.spot)").count();
  await page.locator(".maplab-tabs button", { hasText: /^Take-ons$/ }).click();
  await page.waitForTimeout(200);
  const both = await marks();
  await which("Won").click();
  const won = await marks();
  await which("Lost").click();
  const lostOnes = await marks();
  expect(won > 0 && lostOnes > 0 && won < both && lostOnes < both, `take-ons: won ${won}, lost ${lostOnes}, both ${both}`);
  await page.locator(".maplab-tabs button", { hasText: /^Defending$/ }).click();
  await page.waitForTimeout(200);
  expect((await which("Unsuccessful").count()) === 1 && (await which("Successful").count()) === 1, "defending offers the same choice");
});
await check("team maps: the passes that were not completed are a map of their own, not what is left of a sample of everything", async () => {
  await go("/team/Arsenal?tab=maps");
  await page.waitForSelector(".maplab svg");
  await page.locator(".maplab-tabs button", { hasText: /^Passes$/ }).click();
  await page.locator(".chip", { hasText: "All open play" }).click();
  await page.getByRole("button", { name: "Not completed", exact: true }).first().click();
  await page.waitForTimeout(300);
  const crosses = await page.locator(".maplab svg .pass-lost-end").count();
  expect(crosses > 150, `only ${crosses} lost passes drawn for a whole team`);
  const shown = parseInt((await page.locator(".mapfacts").innerText()).match(/NOT COMPLETED\s+([\d,]+)/i)?.[1].replace(/,/g, "") ?? "-1", 10);
  expect(shown > crosses, `the Not completed fact (${shown}) should be the real total, more than the ${crosses} drawn`);
});
await check("style & maps draws every layer from the stored events", async () => {
  await go("/team/Arsenal?tab=maps");
  await page.waitForSelector(".maplab svg");
  for (const layer of ["Touches", "Passes", "Pass network", "Defending", "Carries", "Take-ons", "Shots", "Goalkeeper"]) {
    await page.locator(".maplab-tabs button", { hasText: new RegExp(`^${layer}$`) }).click();
    await page.waitForTimeout(200);
    await noBug();
    expect((await page.locator(".maplab svg").count()) >= 1, `${layer}: nothing drawn`);
  }
  expect((await bodyText()).toLowerCase().includes("attacking left to right"), "the maps should say which way they attack");
  // the same moves the match page lists, summed over the season: how they end, where the ball is lost, who lost and who won it
  await page.waitForSelector(".people .people-row");
  expect((await bodyText()).includes("How their moves end"), "the card about how the team's moves end is missing");
  expect((await page.locator(".stackbar i").count()) >= 3 && (await page.locator(".outcome-bars .ob-row").count()) >= 6, "moves by how they ended, and by where and how they began");
  expect((await page.locator(".people").count()) === 2 && (await page.locator(".people .people-row").count()) >= 6, "who lost the ball most and who took it most");
});
await check("chances tab: one chart area with toggles, and the chart changes", async () => {
  await go("/team/Arsenal?tab=chances");
  expect((await page.locator(".chart-toggles button").count()) >= 8, "the break-downs and the chart types should be toggles");
  const before = await page.locator("main").innerHTML();
  await page.locator(".chart-toggles button", { hasText: "Versus the league" }).click();
  await settled();
  expect((await page.locator("main").innerHTML()) !== before, "choosing another chart should redraw it");
  await page.locator(".chart-toggles button", { hasText: "Timing" }).click();
  await settled();
  await noBug();
});
await check("players tab lists the squad on the desk, with filters and one player beside it", async () => {
  await go("/team/Arsenal?tab=players");
  const rows = () => page.locator(".desk.inset table.dk-sheet tbody tr").count();
  const squad = await rows();
  expect(squad >= 15, "the squad should be listed: " + squad);
  expect((await page.locator("h1").count()) === 1, "the desk inside the page adds no second page title");
  await page.locator(".dk-rail .chip", { hasText: /^Defenders/ }).click();
  await settled();
  const defenders = await rows();
  expect(defenders > 2 && defenders < squad, `a role should narrow the squad (${squad} -> ${defenders})`);
  expect(page.url().includes("tab=players") && page.url().includes("r=DEF"), "the tab and the filter should both be in the address: " + page.url());
  await page.locator(".desk.inset table.dk-sheet tbody tr").first().click();
  await page.waitForSelector(".dk-peek");
  expect((await page.locator(".dk-peek .dk-pbar").count()) >= 4, "a row opens the player beside the list");
});
await check("manager stints render as a table when managers.json has them", async () => {
  await page.route("**/api/team?*", async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    body.profile.eras = [
      { manager: "Test Manager A", start: "2026-08-01", end: "2026-11-30", played: 12, pts_pg: 1.5, xpts_pg: 1.6, xg_pg: 1.7, xga_pg: 1.3, xgd_pg: 0.4 },
      { manager: "Test Manager B", start: "2026-12-01", end: null, played: 18, pts_pg: 1.1, xpts_pg: 1.5, xg_pg: 1.5, xga_pg: 1.5, xgd_pg: 0.0 },
    ];
    await route.fulfill({ response: res, json: body });
  });
  await go("/team/Everton");
  // a team opened in the last 20 seconds is drawn from memory without asking again, so the answer with the stints would never be asked for (it passed
  // or failed on how long ago Everton was last opened): a reload empties that memory, and the page asks
  await page.reload();
  // the page may draw a stored copy first and then the answer it asked for (the one with the stints): wait for that, instead of reading at once
  await page.waitForFunction(() => /Test Manager A/.test(document.querySelector("main")?.innerText || ""), null, { timeout: 30000 });
  const text = await page.locator("main").innerText();
  expect(text.includes("Test Manager A") && text.includes("Test Manager B") && text.includes("now"), "manager table missing");
  // the request the reload dropped may still be with the handler above: answering it after this is an error nobody waits for, and ended the whole run
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

console.log("Player");
const eventPlayer = async () => {
  const ps = await (await fetch(`${base}/api/players?leagues=EPL&min_minutes=1`)).json();
  const rows = ps.rows || [];
  const row = rows.find((r) => r.group !== "GK" && r.ev_minutes > 0 && r.ev_in_pool)
    || rows.find((r) => r.group !== "GK" && r.ev_minutes > 0);
  return row ? row.id : null;
};
await check("profile, every-metric search, maps, match log, finishing, similar players", async () => {
  await go("/player/100844");
  expect((await page.locator(".pbar").count()) >= 6, "percentile bars missing");
  await page.getByPlaceholder("Find a metric").fill("tackle");
  await page.waitForTimeout(300);
  expect((await bodyText()).toLowerCase().includes("tackles per 90"), "the metric search should find the tackle metrics");
  await page.locator(".tabs button", { hasText: "Maps" }).click();
  await settled();
  await page.waitForSelector(".maplab svg");
  await page.waitForSelector(".moves-grid .pitchmap svg");
  expect((await bodyText()).includes("Where he lost the ball") && (await page.locator(".moves-grid .pitchmap").count()) === 2, "where he lost the ball and where he took it, one pitch each");
  expect((await page.locator(".moves-grid .pitchmap circle[style*='fill-opacity']").count()) >= 5, "each loss and each ball won is a dot");
  await page.locator(".tabs button", { hasText: "Match log" }).click();
  await settled();
  expect((await page.locator("table.data tbody tr").count()) > 5, "match log rows missing");
  await page.locator(".tabs button", { hasText: "Finishing" }).click();
  await settled();
  expect((await page.locator(".shotmap svg circle.shot").count()) > 20, "shots missing");
  await page.locator(".shotboard .shotrow button").first().click();
  expect((await page.locator(".shotboard .shotrow.sel .sr-links a").count()) >= 1, "a player's shot should link to the match it was in");
  expect((await page.locator("svg[aria-label^='Chance of each possible goal tally'] rect").count()) > 5, "distribution bars missing");
  await page.locator(".tabs button", { hasText: "Similar" }).click();
  await settled();
  expect((await page.locator(".similar").count()) >= 4, "similar players missing");
});
await check("the (i) beside a metric explains it and reads where he stands", async () => {
  await go("/player/100844");
  await hoverSteadily(page.locator(".metric-table .info").first());
  await page.waitForFunction(() => (document.querySelector(".tooltip.on")?.innerText || "").length > 80, null, { timeout: 5000 });
  const tip = await page.locator(".tooltip.on").innerText();
  expect(/Minutes/.test(tip) && /Where he stands/.test(tip) && /Better than \d+ of every 100 attackers/.test(tip), "the tooltip should explain the metric and read the bar: " + tip.slice(0, 160));
});
await check("the percentile bars say who he is compared with and what a bar means", async () => {
  await go("/player/100844");
  const key = await page.locator(".bar-key").innerText();
  expect(/the \d+ attackers in the Premier League who have played at least \d+ minutes/.test(key), "who he is compared with: " + key.slice(0, 200));
  expect(/full bar is the best of them/.test(key) && /Grey bars/.test(key) && /flipped/.test(key), "what the bar means: " + key.slice(0, 300));
  expect((await page.locator(".metric-table th.bar-col").innerText()).includes("Where he stands among the"), "the column should say who the bar compares him with");
  expect((await page.locator(".pbars .pbar-axis").count()) === 1, "the profile card should carry the scale (lowest, typical, best)");
  const card = await page.locator(".card", { hasText: "Against attackers" }).first().innerText();
  expect(/better than \d+ of every 100/.test(card), "the card should say what a number means: " + card.slice(0, 200));
});
await check("profile actions card explains what followed each action", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  const outcomeCalls = [];
  const onRequest = (r) => {
    const u = new URL(r.url());
    if (u.pathname.startsWith("/api/player/") && u.pathname.endsWith("/outcomes")) outcomeCalls.push(u.pathname);
  };
  page.on("request", onRequest);
  try {
    await go("/player/" + id);
    await page.waitForSelector(".outcome-card .oc-row", { timeout: 30000 });
    const card = page.locator(".card", { hasText: "What his actions led to" }).first();
    const text = await card.innerText();
    expect(/Action/i.test(text) && /Total/i.test(text) && /Team shot/i.test(text) && /Team loss ≤3/i.test(text) && /Neither/i.test(text) && /No shot/i.test(text) && /Adj role pct/i.test(text),
      "the compact outcome sheet should carry short aligned labels with team scope: " + text.slice(0, 500));
    expect(/\b\d+ matches? with event data\b/.test(text), "the profile card should keep the visible event match count: " + text.slice(0, 200));
    expect((await card.locator(".outcome-side").count()) === 0 && (await card.locator(".outcome-lead").count()) === 0 && (await card.locator(".outcome-stat").count()) === 0 && (await card.locator(".oc-note").count()) === 0,
      "narrative sidebar, footnote and lead sentences should be gone");
    const legend = card.locator(".ob-legend");
    const legendText = await legend.first().innerText();
    expect((await legend.count()) === 1 && /Team shot/.test(legendText) && /Team loss ≤3/.test(legendText) && /Neither \/ no shot/.test(legendText) && /volume/i.test(legendText),
      "the small legend should name team shot, team loss, remainder and volume: " + legendText);
    const actionRows = card.locator(".oc-row:not(.oc-combined):not(.oc-moves)");
    expect((await actionRows.count()) >= 4, "each action kind should be a compact row");
    const trackLabels = await card.locator(".oc-track").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label") || ""));
    expect(trackLabels.length === (await actionRows.count()) && trackLabels.every((t) => /^.+: \d+ of \d+ led to a team shot$/.test(t) && !/team shots$/i.test(t)),
      "each bar should describe actions that led to a team shot, not a denominator of team shots: " + trackLabels.join(" | "));
    expect((await card.locator(".oc-bar .ob-fill").count()) === (await actionRows.count()), "every action row should keep its volume bar");
    expect((await card.locator(".oc-row:not(.oc-combined):not(.oc-moves) .oc-base").count()) === (await actionRows.count()), "every action row should carry its inline role and league baseline");
    const firstBaseline = await card.locator(".oc-base").first().innerText();
    expect(/\d+% · \d+% .+/.test(firstBaseline), "inline baseline should give the role median and named league best: " + firstBaseline);
    const baselineTitle = await card.locator(".oc-base").first().getAttribute("title");
    const leaderName = (/League leader: ([^,]+),/.exec(baselineTitle || "") || [])[1];
    expect(leaderName && firstBaseline.includes(leaderName), "the inline baseline should name the league best: " + firstBaseline);
    expect(baselineTitle && baselineTitle.includes("min.") && baselineTitle.includes("Best "), "the baseline should explain its role best and qualification on hover: " + baselineTitle);
    const parseCount = (t) => { const m = /^(\d[\d,]*)/.exec(t.trim()); return m ? Number(m[1].replace(/,/g, "")) : null; };
    const cells = async (row, cls) => (await row.locator("." + cls).innerText()).trim();
    const prog = card.locator('.oc-row[data-key="progpass_shot_pct"]').first();
    expect((await prog.count()) === 1, "progressive passes row missing");
    const pTotal = parseCount(await cells(prog, "oc-total"));
    const pShot = parseCount(await cells(prog, "oc-shot"));
    const pLost = parseCount(await cells(prog, "oc-lost"));
    const pNeither = parseCount(await cells(prog, "oc-neither"));
    expect(pTotal > 0 && pShot + pLost + pNeither === pTotal, `row components must sum to the total (${pShot}+${pLost}+${pNeither} vs ${pTotal})`);
    for (const [cls, count] of [["oc-shot", pShot], ["oc-lost", pLost], ["oc-neither", pNeither]]) {
      const cellText = await cells(prog, cls);
      expect(cellText.includes(`${Math.round((count / pTotal) * 100)}%`), `${cls} should show its share from raw counts: ${cellText} for ${count} of ${pTotal}`);
    }
    expect((await cells(prog, "oc-noshot")) === "–", "a row with a lost counter should leave No shot blank");
    const cross = card.locator('.oc-row[data-key="cross_shot_pct"]').first();
    if (await cross.count()) {
      const cTotal = parseCount(await cells(cross, "oc-total"));
      const cShot = parseCount(await cells(cross, "oc-shot"));
      const cNoShot = parseCount(await cells(cross, "oc-noshot"));
      expect(cShot + cNoShot === cTotal, `shot-only remainder should sum with shot to total (${cShot}+${cNoShot} vs ${cTotal})`);
      expect((await cells(cross, "oc-lost")) === "–" && (await cells(cross, "oc-neither")) === "–", "crosses have no lost counter and no Neither cell");
      expect((await cross.getAttribute("class")).includes("faint") || cTotal >= 5, "small samples keep the faded rule");
    }
    const small = card.locator(".oc-row.faint").first();
    if (await small.count()) {
      const shareCells = (await small.locator(".oc-shot, .oc-lost, .oc-neither, .oc-noshot").allInnerTexts()).map((x) => x.trim());
      const applicable = shareCells.filter((x) => x !== "–");
      expect(applicable.length > 0 && applicable.every((t) => !t.includes("%") && /^\d[\d,]*$/.test(t)),
        "every applicable small-sample cell should show a count without a share: " + shareCells.join(" | "));
      const fillOpacity = await small.locator(".ob-fill").evaluate((el) => Number(getComputedStyle(el).opacity));
      expect(fillOpacity < 1, "the faded row should fade its bar, not the text: " + fillOpacity);
    }
    const carryRow = card.locator('.oc-row[data-key="carryprog_shot_pct"]').first();
    const carryEst = carryRow.locator(".oc-est");
    expect((await carryEst.count()) === 1 && /est\./i.test(await carryEst.innerText()) && /estimated/i.test(await carryEst.getAttribute("title") || ""),
      "estimated carries should be labelled with an accessible title");
    const combined = card.locator('.oc-row[data-key="progact_shot_pct"]').first();
    expect((await combined.count()) === 1 && /Prog\. passes \+ carries/.test(await combined.innerText()), "combined row must visibly specify progressive passes and carries");
    const combTotal = parseCount(await cells(combined, "oc-total"));
    const combShot = parseCount(await cells(combined, "oc-shot"));
    const combLost = parseCount(await cells(combined, "oc-lost"));
    const combNeither = parseCount(await cells(combined, "oc-neither"));
    expect(combShot + combLost + combNeither === combTotal && combTotal >= 20, "combined passes and carries keep their breakdown: " + [combTotal, combShot, combLost, combNeither].join("/"));
    const moves = card.locator(".oc-row.oc-moves").first();
    expect((await moves.count()) === 1 && /Moves he was part of/.test(await moves.innerText()), "move participation row missing");
    expect(/\d+ · \d+%/.test(await cells(moves, "oc-shot")), "move participation should show shots with share");
    const movesFoot = await card.locator(".oc-moves-foot").innerText();
    expect(/Moves lost/.test(movesFoot) && /Opponents' moves ended/.test(movesFoot) && /\/90/.test(movesFoot), "moves lost and opponents' moves ended should keep counts and per-90 rates: " + movesFoot);
    const info = card.locator(".card-title .info").first();
    expect((await info.count()) === 1, "the card should keep concise definitions in its help disclosure");
    await hoverSteadily(info);
    await page.waitForFunction(() => /completion/i.test(document.querySelector(".tooltip.on")?.innerText || ""), null, { timeout: 5000 });
    const tip = await page.locator(".tooltip.on").innerText();
    expect(/completion/i.test(tip) && /not necessarily his error/i.test(tip) && /estimated/i.test(tip) && /same move/i.test(tip) && /rows under 5 actions/i.test(tip) && /hide shares/i.test(tip),
      "the help should preserve the outcome definitions and caveats: " + tip.slice(0, 300));
    await page.mouse.move(0, 0);
    const more = page.locator(".outcome-more");
    expect((await more.count()) === 1 && (await more.innerText()).includes("Match by match and league comparison"), "the card should link to the match-by-match tab");
    expect((await more.evaluate((el) => el.tagName)) === "BUTTON", "the profile card action should be a button");
    expect(outcomeCalls.length === 0, "the profile should not request /outcomes before the tab opens: " + outcomeCalls.join(", "));
    await noBug();
    expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
  } finally {
    page.off("request", onRequest);
  }
});
await check("actions led to tab reconciles and compares with the league", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  await go("/player/" + id);
  await page.waitForSelector(".outcome-card .oc-row", { timeout: 30000 });
  const sharedRow = async () => (await page.locator('.outcome-card .oc-row[data-key="progpass_shot_pct"]').first().innerText()).trim();
  const firstRow = await sharedRow();
  expect(firstRow.length > 0, "the profile should show a compact breakdown row");
  await page.locator(".outcome-more").click();
  await settled();
  expect(page.url().includes("tab=outcomes"), "the card action should open the outcomes tab: " + page.url());
  const selectedTab = page.locator(".tabs button[aria-selected='true']");
  expect((await selectedTab.count()) === 1 && (await selectedTab.first().innerText()).includes("Actions led to"), "the Actions led to tab should be selected");
  await page.waitForSelector(".outcome-card .oc-row", { timeout: 30000 });
  expect((await sharedRow()) === firstRow, "the tab should show the same shared breakdown row as the profile: " + firstRow);
  const tabText = await bodyText();
  expect(!/What happened after each kind|came to a shot is what the move did next|Ranked by raw share among qualified players/.test(tabText), "old narrative copy should be gone from the tab");
  expect((await page.locator(".oc-note, .cmp-legend-note, .impact-foot, .tt-note").count()) === 0, "narrative footnotes and tt-note prose should be removed");

  const cardTitles = (await page.locator("main .card .card-title").allInnerTexts()).map((t) => t.trim());
  const order = ["Contribution summary", "What his actions led to", "Compared with the league", "Match by match", "His impact on each match", "League leaders"];
  const positions = order.map((t) => cardTitles.findIndex((x) => x.includes(t)));
  expect(positions.every((p) => p >= 0), "all tab cards should be present in order: " + JSON.stringify(cardTitles));
  expect(positions.every((p, i) => i === 0 || p > positions[i - 1]), "tab order should be summary/coverage, breakdown, comparison, match tables, leaders: " + JSON.stringify(cardTitles));
  const contrib = page.locator(".contrib-card");
  expect((await contrib.locator(".cov-strip, .cov-cell").count()) === 0, "the five-cell coverage inspector should be gone");
  expect((await contrib.locator(".cov-line").count()) === 1, "one compact coverage line should sit under the contribution metrics");
  const simpleCov = await contrib.locator(".cov-line").innerText();
  expect(/Event data: \d+ of \d+ games/.test(simpleCov), "simple scopes should read as event data of games: " + simpleCov);
  expect((await contrib.locator(".cov-more").count()) === 0, "simple scopes without exceptions should not show coverage details: " + simpleCov);
  expect((await contrib.locator(".impact-tiles .tile").count()) === 4, "the top summary should reuse the four impact stats");
  expect(((await contrib.innerText()).match(/known for/g) || []).length <= 1, "known xG coverage should not be repeated in the top summary");
  const tileTexts = (await contrib.locator(".impact-tiles .tile").allInnerTexts()).map((t) => t.replace(/\n/g, " | "));
  expect(tileTexts[0].trim().split(" | ").length === 2, "Shots from his moves should not repeat 'moves he was part of' as a sublabel: " + tileTexts[0]);
  expect(tileTexts[3].trim().split(" | ").length === 2, "per-90 tile should not repeat 'per 90 event minutes' as a sublabel: " + tileTexts[3]);
  await noBug();

  const matchCard = page.locator(".card", { hasText: "Match by match" }).first();
  expect((await matchCard.locator("table.data tbody tr").count()) > 3, "the match-by-match table should list his matches");
  expect((await matchCard.locator(".table-total").count()) === 1, "the match table should carry a totals footer");
  const headers = (await matchCard.locator("thead tr:last-child th").allInnerTexts()).map((t) => t.trim().toLowerCase());
  const totalCol = headers.findIndex((t) => t === "total");
  expect(totalCol >= 0, "the match table should carry a Total column: " + headers.join(" | "));
  const rows = matchCard.locator("table.data tbody tr");
  const rowCount = await rows.count();
  let rowIdx = 0;
  for (let i = 0; i < rowCount; i++) {
    const t = (await rows.nth(i).locator("td").nth(totalCol).innerText()).trim();
    if (/^\d[\d,]*$/.test(t)) { rowIdx = i; break; }
  }
  const totalCell = async () => (await rows.nth(rowIdx).locator("td").nth(totalCol).innerText()).trim();
  const before = await totalCell();
  await matchCard.locator("select").selectOption("carryprog_shot_pct");
  await settled();
  const after = await totalCell();
  expect(/^\d[\d,]*$/.test(before) && /^\d[\d,]*$/.test(after), "the picked row should carry event totals: " + before + " -> " + after);
  expect(after !== before, `changing the kind should change the Total cell (${before} -> ${after})`);
  const shareCol = headers.findIndex((t) => t === "share");
  expect(shareCol >= 0, "the match table should carry a Share column: " + headers.join(" | "));
  const kindSelect = matchCard.locator("select");
  const kindValues = await kindSelect.locator("option").evaluateAll((opts) => opts.map((o) => o.value));
  let small = null;
  for (const kv of kindValues) {
    if ((await kindSelect.inputValue()) !== kv) {
      await kindSelect.selectOption(kv);
      await settled();
    }
    const nRows = await rows.count();
    for (let i = 0; i < nRows; i++) {
      const cells = rows.nth(i).locator("td");
      const totalText = (await cells.nth(totalCol).innerText()).trim();
      if (!/^\d+$/.test(totalText)) continue;
      const total = Number(totalText);
      if (total < 1 || total > 4) continue;
      small = { kv, total, cell: cells.nth(shareCol) };
      break;
    }
    if (small) break;
  }
  expect(small != null, "the demo fixture should include a match with 1–4 actions to check the per-match share caveat");
  if (small) {
    const faded = small.cell.locator(".small-share");
    expect((await faded.count()) === 1, `a match with ${small.total} ${small.kv} actions (1–4) must fade its Share cell with .small-share`);
    const title = await faded.getAttribute("title");
    expect(title === "Too few to read a share from", "the faded share should say why on hover: " + title);
    const shareText = (await faded.innerText()).trim();
    expect(/^\d+%$/.test(shareText), "the faded share should still show its share: " + shareText);
  }
  await kindSelect.selectOption("progpass_shot_pct");
  await settled();
  const payload = await (await page.request.get(`${base}/api/player/${id}/outcomes?league=EPL`)).json();
  const progItem = payload.summary.items.find((x) => x.key === "progpass_shot_pct");
  const footerText = await matchCard.locator(".table-total").innerText();
  expect(/Season total/i.test(footerText) && footerText.includes(String(progItem.n)) && footerText.includes(String(progItem.shot)), "the totals footer should reconcile with the summary counts: " + footerText);
  expect(footerText.includes(`${Math.round((progItem.shot / progItem.n) * 100)}%`), "the totals footer should show shares from raw counts: " + footerText);

  const impactCard = page.locator(".card", { hasText: "His impact on each match" }).first();
  expect((await impactCard.locator(".tile").count()) === 0, "impact tiles should live once in the top summary, not duplicate in the table card");
  const impactText = await impactCard.innerText();
  expect(/known \d+\/\d+|no xG yet/.test(impactText), "each xG cell should say how much xG is known: " + impactText.slice(0, 300));
  const impactHeaders = (await impactCard.locator("thead tr:last-child th").allInnerTexts()).map((t) => t.trim());
  for (const h of ["Shots", "Shot share", "xG share"]) {
    expect(impactHeaders.includes(h), `the impact table should carry the short column "${h}": ${impactHeaders.join(" | ")}`);
  }
  const impactHead = await impactCard.locator("thead").innerText();
  expect(/Team context/i.test(impactHead) && /Moves he was part of/i.test(impactHead), "impact bands should keep moves and team context: " + impactHead);
  const impactInfo = impactCard.locator(".card-title .info").first();
  await hoverSteadily(impactInfo);
  await page.waitForFunction(() => /unique shots/i.test(document.querySelector(".tooltip.on")?.innerText || ""), null, { timeout: 5000 });
  const impactTip = await page.locator(".tooltip.on").innerText();
  expect(/whole-match|whole match/i.test(impactTip) && /unique shots/i.test(impactTip) && /off the pitch/i.test(impactTip) && !/mv_lost|mv_broken/i.test(impactTip),
    "impact definitions (whole-match shares, unique shots) belong in accessible help without internal keys: " + impactTip.slice(0, 300));
  await page.mouse.move(0, 0);
  const matchInfo = matchCard.locator(".card-title .info").first();
  await hoverSteadily(matchInfo);
  await page.waitForFunction(() => /italic/i.test(document.querySelector(".tooltip.on")?.innerText || ""), null, { timeout: 5000 });
  const matchTip = await page.locator(".tooltip.on").innerText();
  expect(/italic/i.test(matchTip) && /too few/i.test(matchTip) && !/aria-sort|reconciles|instead of a readable share|not assumed/i.test(matchTip),
    "match table help should describe italic small-sample shares without developer phrasing: " + matchTip.slice(0, 300));
  await page.mouse.move(0, 0);
  expect((await impactCard.locator("table.data tbody tr").count()) > 3, "the impact table should list his matches");

  const cmpCard = page.locator(".card", { hasText: "Compared with the league" }).first();
  expect((await cmpCard.locator(".cmp-mrow").count()) === 7, "the shot view should keep all seven action rows");
  expect((await cmpCard.locator(".ref-strip").count()) === 7, "the shot comparison should show a reference strip for each row");
  const stripAria = await cmpCard.locator(".ref-strip").first().getAttribute("aria-label");
  expect(/Middle half 25% to 75% \(\d+%–\d+%\)/.test(stripAria) && /Median \d+%/.test(stripAria) && /Him \d+%/.test(stripAria) && /Best .+ \d+%/.test(stripAria),
    "the reference strip should describe the quartiles, median, him and best: " + stripAria);
  const cmpText = await cmpCard.innerText();
  expect(/Action/i.test(cmpText) && /Player/i.test(cmpText) && /Role/i.test(cmpText) && /League/i.test(cmpText) && /Adj pct/i.test(cmpText) && /Pool/i.test(cmpText), "the comparison matrix should have aligned headers: " + cmpText.slice(0, 400));
  expect((await cmpCard.locator(".cmp-sentence").count()) === 0 && (await cmpCard.locator(".ref-caption").count()) === 0 && (await cmpCard.locator(".cmp-legend-note").count()) === 0,
    "duplicate per-row sentences, captions and legend prose should be gone");
  const cmpLegend = await cmpCard.locator(".cmp-legend").innerText();
  expect(/middle half/i.test(cmpLegend) && /median/i.test(cmpLegend) && /best/i.test(cmpLegend) && /him/i.test(cmpLegend), "the distribution legend should stay concise and complete: " + cmpLegend);
  expect((await cmpCard.locator(".cmp-mhead > span").nth(1).evaluate((el) => getComputedStyle(el).textAlign)) === "right", "the Player heading should align right with its numbers");
  const scales = (await cmpCard.locator(".ref-scale").allInnerTexts()).map((t) => t.trim().replace(/\s+/g, " "));
  expect(scales.length === 7 && scales.every((s) => /^0% \d+%$/.test(s)), "every distribution strip should show its visible scale maximum: " + scales.join(", "));
  expect(new Set(scales.map((s) => s.split(" ")[1])).size >= 2, "per-row scale maxima should show where axes differ: " + scales.join(", "));
  const markerBounds = await cmpCard.evaluate((card) => {
    const out = [];
    for (const dist of card.querySelectorAll(".cmp-dist")) {
      const box = dist.getBoundingClientRect();
      for (const m of dist.querySelectorAll(".ref-him, .ref-best")) {
        const b = m.getBoundingClientRect();
        if (b.width > 0) out.push({ left: b.left, right: b.right, boxLeft: box.left, boxRight: box.right });
      }
    }
    return out;
  });
  expect(markerBounds.length > 0 && markerBounds.every((b) => b.left >= b.boxLeft - 0.5 && b.right <= b.boxRight + 0.5),
    "0/100% markers should not be clipped by the comparison cell: " + JSON.stringify(markerBounds.slice(0, 3)));
  expect(/Progressive/i.test(await cmpCard.locator('.cmp-mrow[data-key="progact_shot_pct"] .cmp-action').innerText()), "combined comparison row must visibly specify progressive passes and carries");
  const poolTitles = await cmpCard.locator(".cmp-pool").evaluateAll((els) => els.map((e) => e.getAttribute("title") || ""));
  expect(poolTitles.every((t) => !/\b0 (role|league)\b/.test(t)), "suppressed pools should never become zero qualifiers: " + poolTitles.join(" | "));
  const progBase = payload.baselines.progpass_shot_pct.shot;
  expect(cmpText.includes(progBase.role.best.name) && cmpText.includes(`${progBase.role.best.shot}/${progBase.role.best.n}`), "role best should show its name and volume: " + cmpText.slice(0, 400));
  expect(cmpText.includes(progBase.league.best.name) && cmpText.includes(`${progBase.league.best.shot}/${progBase.league.best.n}`), "league best should show its name and volume");
  const progRow = cmpCard.locator('.cmp-mrow[data-key="progpass_shot_pct"]');
  expect(/min\s*15/i.test(await progRow.locator(".cmp-pool").innerText()), "each comparison row should show the qualified pool and minimum attempts: " + (await progRow.locator(".cmp-pool").innerText()));
  expect(/progressive passes/i.test(await progRow.locator(".cmp-pool").getAttribute("title") || ""), "the qualification title should name the minimum in full");
  const takeRow = cmpCard.locator('.cmp-mrow[data-key="takeon_shot_pct"]');
  const takeTitle = await takeRow.locator(".cmp-pct").getAttribute("title");
  expect(!/higher than|lower than|beating|% of/i.test(takeTitle), "take-ons percentile tooltip must not claim a raw share beat peers: " + takeTitle);
  const adjustedTitle = await cmpCard.locator('.cmp-mrow .cmp-pct[data-state="adjusted"]').first().getAttribute("title");
  expect(/Adjusted role percentile/i.test(adjustedTitle) && /small-sample/i.test(adjustedTitle) && /ties/i.test(adjustedTitle) && !/shrinkage/i.test(adjustedTitle),
    "an adjusted percentile must explain small-sample adjustment and ties without jargon: " + adjustedTitle);
  const pctTitles = await cmpCard.locator(".cmp-pct").evaluateAll((els) => els.map((e) => e.getAttribute("title") || ""));
  expect(pctTitles.every((t) => !/higher than|lower than|beating|\d+% of/i.test(t)), "no adjusted percentile tooltip should claim a raw share beat peers: " + pctTitles.join(" | "));
  await cmpCard.getByRole("button", { name: "Lost within 3 actions" }).click();
  await settled();
  expect(page.url().includes("oc=lost"), "the picked outcome should be in the address: " + page.url());
  expect((await cmpCard.locator(".cmp-mrow").count()) === 4, "the lost view should show the four lost kinds");
  expect(!(await cmpCard.innerText()).includes("Moves he was part of"), "the moves row has no lost view and should disappear");
  const lostAria = await cmpCard.locator(".ref-strip").first().getAttribute("aria-label");
  expect(lostAria.includes("lower is better"), "the lost view's strip should say lower is better: " + lostAria);
  expect(/lower is better/i.test(await cmpCard.locator(".cmp-legend").innerText()), "the lost view legend should say lower is better");
  const lostTitles = await cmpCard.locator(".cmp-pct").evaluateAll((els) => els.map((e) => e.getAttribute("title") || ""));
  expect(lostTitles.every((t) => !/higher than|lower than|beating|\d+% of/i.test(t)), "lost view adjusted percentile tooltips must stay truthful: " + lostTitles.join(" | "));

  const leaders = page.locator(".card", { hasText: "League leaders" }).first();
  const leaderRows = await leaders.locator("table.data tbody tr").count();
  expect(leaderRows >= 1 && leaderRows <= 10, "league leaders should show at most 10 rows: " + leaderRows);
  await leaders.locator("select").selectOption("progpass_shot_pct");
  await settled();
  const leaderText = await leaders.innerText();
  expect((await leaders.locator(".his-row").count()) > 0 || /His place:/.test(leaderText), "the leaders table should mark his row or say his place: " + leaderText.slice(0, 200));
  expect(!/Raw league rank:|shrinkage/i.test(leaderText) && (await leaders.locator(".leaders-foot p.muted").count()) === 0, "the repeated leaders footer explanation should be gone: " + leaderText.slice(-260));
  const topLeaderRow = await leaders.locator("table.data tbody tr").first().innerText();
  expect(/\d+ of \d+/.test(topLeaderRow) && !/progressive passes/i.test(topLeaderRow), "leader volume should not repeat the unit on every row: " + topLeaderRow);
  const leaderInfo = leaders.locator(".card-title .info").first();
  await hoverSteadily(leaderInfo);
  await page.waitForFunction(() => /raw league ranks/i.test(document.querySelector(".tooltip.on")?.innerText || ""), null, { timeout: 5000 });
  const leaderTip = await page.locator(".tooltip.on").innerText();
  expect(/adjusted role percentile/i.test(leaderTip) && /small-sample/i.test(leaderTip) && /ties/i.test(leaderTip) && !/shrinkage/i.test(leaderTip),
    "leaders help should keep raw ranks distinct from adjusted percentiles: " + leaderTip.slice(0, 300));
  await page.mouse.move(0, 0);
  await leaders.locator("select").selectOption("cross_shot_pct");
  await settled();
  const lostBtn = leaders.getByRole("button", { name: "Lost within 3 actions" });
  expect(await lostBtn.isDisabled(), "Lost within 3 actions should be disabled for crosses");
  const lostTitle = await lostBtn.getAttribute("title");
  expect(lostTitle && lostTitle.includes("Crosses (attempts)"), "the disabled toggle should say why: " + lostTitle);
  const crossText = await leaders.innerText();
  expect(crossText.includes("Not ranked: needs at least 10 crosses attempted"), "crosses under the minimum should name the threshold: " + crossText.slice(-240));
  const crossLeaders = payload.baselines?.cross_shot_pct?.shot?.leaders || [];
  expect(crossLeaders.length > 0, "the demo world should have shot leaders for crosses");
  const firstLeaderRow = await leaders.locator("table.data tbody tr").first().innerText();
  expect(firstLeaderRow.includes(crossLeaders[0].name), `the leaders should show the shot view for crosses (${firstLeaderRow} vs ${crossLeaders[0].name})`);
  await noBug();
  expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
});
await check("actions led to shows coverage gaps against profile games and event-only rows", async () => {
  const id = 100844;
  const seasonText = (s) => `${s}/${String(s + 1).slice(-2)}`;
  await fresh();
  const snap = await snapshotPlayerApi(id);
  try {
    await go(`/player/${id}?league=EPL&season=2026&span=3&tab=outcomes`);
    await page.waitForSelector(".contrib-card .cov-line", { timeout: 30000 });
    expect(snap.profile && snap.outcomes, "the page should have consumed the profile and outcomes snapshot");
    const profile = snap.profile;
    const out = snap.outcomes;
    const profileGames = profile.detail.player.games;
    const eventRows = out.coverage.events;
    const scopeSeasons = out.scope.seasons;
    const eventSeasons = [...new Set(out.matches.filter((m) => m.events && scopeSeasons.includes(m.season)).map((m) => m.season))].sort();
    const missing = scopeSeasons.filter((s) => !eventSeasons.includes(s));
    expect(profileGames > eventRows, `the demo fixture should have profile games beyond event rows: ${profileGames} vs ${eventRows}`);
    expect(scopeSeasons.length > eventSeasons.length, "the demo fixture should have a season without event rows");
    expect(out.coverage.event_only === 0 && out.coverage.no_events === 0, "the base coverage fixture should have no event-only or no-event exceptions: " + JSON.stringify(out.coverage));
    const expectedLine = `Event data: ${out.coverage.roster_events} of ${profileGames} games · ${eventSeasons.length} of ${scopeSeasons.length} seasons · Missing: ${missing.map(seasonText).join(", ")}`;
    const snapshotLine = coverageLineFrom(profile, out);
    expect(snapshotLine === expectedLine, `coverage helper should match expected line: ${JSON.stringify(snapshotLine)} vs ${JSON.stringify(expectedLine)}`);
    const covLine = (await page.locator(".contrib-card .cov-line").innerText()).trim();
    expect(covLine === expectedLine, `coverage should be one compact line: ${JSON.stringify(covLine)} vs ${JSON.stringify(expectedLine)}`);
    expect((await page.locator(".cov-strip, .cov-cell").count()) === 0, "the five-cell coverage inspector should be gone");
    const covDetails = page.locator(".cov-more");
    expect((await covDetails.count()) === 1 && (await covDetails.getAttribute("open")) === null, "coverage details should be collapsed on demand");
    await covDetails.locator("summary").click();
    const detailText = await covDetails.innerText();
    expect(detailText.includes("Profile total") && detailText.includes(`${profileGames} games`) && detailText.includes(`${profileGames - out.coverage.appearances} not listed`), "details should state profile games not listed: " + detailText);
    expect(detailText.includes(`${eventRows}`) && detailText.includes(`${out.coverage.roster_events} listed with events`), "details should break down event rows: " + detailText);
    const expectedTakeTitle = adjustedTakeTitleFrom(out);
    const ocTake = await page.locator('.outcome-card .oc-row[data-key="takeon_shot_pct"] .oc-adj').getAttribute("title");
    expect(ocTake === expectedTakeTitle && !/shrinkage|higher than|of peers|% of/i.test(ocTake), "profile/card take-ons adjusted percentile should match the consumed API percentile: " + ocTake + " vs " + expectedTakeTitle);
    const cmpTake = await page.locator('.cmp-mrow[data-key="takeon_shot_pct"] .cmp-pct').getAttribute("title");
    expect(cmpTake === expectedTakeTitle && !/shrinkage|higher than|of peers|% of/i.test(cmpTake), "comparison take-ons adjusted percentile should match the consumed API percentile: " + cmpTake + " vs " + expectedTakeTitle);
    const tabText = await bodyText();
    expect(!/covers \d+ of his \d+ appearances|\b\d+ of \d+ appearances\b/.test(tabText), "old appearance-only coverage wording should be gone");
    expect(!new RegExp(`${eventRows} of ${eventRows}`).test(tabText), "never imply full coverage via event rows alone");
    expect(!/shrinkage|mv_lost|mv_broken/i.test(tabText), "surface copy should avoid shrinkage and internal keys");
    await noBug();
  } finally {
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }

  await fresh();
  const mismatchSnap = await snapshotPlayerApi(id, {
    outcomes: (body) => {
      if (!body.available) return body;
      return {
        ...body,
        scope: { ...body.scope, seasons: [2023, 2024, 2025], labels: ["2023/24", "2024/25", "2025/26"] },
        matches: [...body.matches, { ...body.matches[0], i: 999, season: 2022, events: true }], // out-of-scope season must not count
      };
    },
  });
  try {
    await go(`/player/${id}?league=EPL&season=2026&span=3&tab=outcomes`);
    await page.waitForSelector(".contrib-card .cov-line", { timeout: 30000 });
    expect(mismatchSnap.profile && mismatchSnap.outcomes, "the mismatch fixture should have consumed profile and outcomes snapshots");
    const line = (await page.locator(".contrib-card .cov-line").innerText()).trim();
    const expectedMismatch = coverageLineFrom(mismatchSnap.profile, mismatchSnap.outcomes);
    const mScope = [...mismatchSnap.outcomes.scope.seasons].map(Number).sort((a, b) => a - b);
    const mEventSeasons = [...new Set(mismatchSnap.outcomes.matches
      .filter((m) => m.events && mScope.includes(Number(m.season)))
      .map((m) => Number(m.season)))].sort((a, b) => a - b);
    const mMissing = mScope.filter((s) => !mEventSeasons.includes(s));
    expect(expectedMismatch.includes(`${mEventSeasons.length} of ${mScope.length} seasons`) && expectedMismatch.includes(`Missing: ${mMissing.map(seasonText).join(", ")}`),
      "mismatch fixture should compute exact represented and missing seasons, including zero represented: " + expectedMismatch);
    expect(line === expectedMismatch, `mismatched scope should show exact coverage from the consumed snapshot: ${JSON.stringify(line)} vs ${JSON.stringify(expectedMismatch)}`);
    const more = page.locator(".cov-more");
    expect((await more.count()) === 1, "a mismatched scope should have coverage details");
    await more.locator("summary").click();
    const details = await more.innerText();
    const mismatchProfileGames = mismatchSnap.profile.detail.player.games;
    expect(details.includes(`Profile total ${mismatchProfileGames} games · scope differs; not compared`), "details should say the profile scope differs and is not compared: " + details);
    expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
  } finally {
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});
await check("actions led to coverage details separate listed appearances without events", async () => {
  const id = 100844;
  await fresh();
  await page.route("**/api/player/*/outcomes*", async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    if (body.available) {
      body.coverage = { ...body.coverage, appearances: 65, roster_events: 63, no_events: 2, event_only: 2, events: 65 };
    }
    await route.fulfill({ json: body });
  });
  try {
    await go(`/player/${id}?league=EPL&season=2026&span=3&tab=outcomes`);
    await page.waitForSelector(".contrib-card .cov-line", { timeout: 30000 });
    const line = (await page.locator(".cov-line").innerText()).trim();
    expect(/Event data: 63 of 101 games · 2 event-only rows · 2 listed without event data/.test(line), "the compact line should show both exceptions separately: " + line);
    const more = page.locator(".cov-more");
    await more.locator("summary").click();
    const rows = await more.locator(".cov-detail-item").evaluateAll((els) => els.map((e) => e.innerText.replace(/\s+/g, " ").trim()));
    const eventRow = rows.find((r) => r.startsWith("Event rows"));
    const listedRow = rows.find((r) => r.startsWith("Listed appearances"));
    expect(eventRow === "Event rows 65: 63 listed with events · 2 event-only", "event-row breakdown should reconcile with its total and exclude listed no-event appearances: " + eventRow);
    expect(listedRow === "Listed appearances 65: 63 with events · 2 without event data", "listed appearances without events should be a separate reconciling row: " + listedRow);
    expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
  } finally {
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});
await check("actions led to match tables are compact with sticky fixture and keyboard sorting", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  await fresh({ width: 1280, height: 900 });
  await go(`/player/${id}?tab=outcomes`);
  await page.waitForSelector(".card table.data", { timeout: 30000 });
  const matchCard = page.locator(".card", { hasText: "Match by match" }).first();
  const impactCard = page.locator(".card", { hasText: "His impact on each match" }).first();
  for (const [name, card] of [["match", matchCard], ["impact", impactCard]]) {
    const wrap = card.locator(".table-wrap");
    const maxH = await wrap.evaluate((el) => parseFloat(getComputedStyle(el).maxHeight));
    expect(maxH > 200 && maxH <= 520, `${name} table should have a reasonable max height: ${maxH}`);
    const scrollable = await wrap.evaluate((el) => el.scrollHeight > el.clientHeight);
    expect(scrollable, `${name} table should scroll vertically inside its box instead of sprawling`);
    const headPos = await card.locator("thead th").first().evaluate((el) => getComputedStyle(el).position);
    expect(headPos === "sticky", `${name} table header should stay sticky`);
    const stickyRows = await card.locator("tbody td.sticky-col").count();
    expect(stickyRows > 3, `${name} table should keep one sticky fixture column`);
    const fxText = await card.locator("tbody td.sticky-col").first().innerText();
    expect(/\d/.test(fxText) && /(vs|at)/.test(fxText), `${name} sticky fixture should show date and opponent: ${fxText}`);
  }
  const dateBtn = matchCard.locator("thead th.sticky-col button.th-sort", { hasText: "Date" }).first();
  const oppBtn = matchCard.locator("thead th.sticky-col button.th-sort", { hasText: "Opponent" }).first();
  expect((await dateBtn.count()) === 1 && (await oppBtn.count()) === 1, "the sticky fixture header should offer separate date and opponent sort buttons");
  expect((await dateBtn.evaluate((el) => el.tagName)) === "BUTTON" && (await oppBtn.evaluate((el) => el.tagName)) === "BUTTON", "sorting controls should be real buttons");
  const stickyTh = matchCard.locator("thead th.sticky-col").first();
  expect((await stickyTh.getAttribute("aria-sort")) === "descending", "the match table should start sorted by date descending with aria-sort set");
  const alphaOf = (c) => { const m = /rgba?\([^)]*,\s*([\d.]+)\)$/.exec(c) || /\/\s*([\d.]+)\)$/.exec(c); return m ? Number(m[1]) : 1; };
  const stickyCss = await matchCard.locator("tbody td.sticky-col").first().evaluate((el) => { const s = getComputedStyle(el); return { bg: s.backgroundColor, img: s.backgroundImage }; });
  expect(alphaOf(stickyCss.bg) === 1 && stickyCss.img === "none", "the date-sorted sticky fixture must have an opaque background: " + JSON.stringify(stickyCss));
  await dateBtn.focus();
  await page.keyboard.press("Tab");
  const active = await page.evaluate(() => ({ cls: document.activeElement?.className, tag: document.activeElement?.tagName }));
  expect(active.tag === "BUTTON" && String(active.cls).includes("th-sort"), "Tab should move between the sort buttons: " + JSON.stringify(active));
  const focusStyle = await page.evaluate(() => { const s = getComputedStyle(document.activeElement); return { style: s.outlineStyle, width: parseFloat(s.outlineWidth) }; });
  expect(focusStyle.style !== "none" && focusStyle.width >= 1, "keyboard focus on a sort button should be visible: " + JSON.stringify(focusStyle));
  const firstFx = async () => (await matchCard.locator("tbody td.sticky-col").first().innerText()).trim();
  const beforeOpp = await firstFx();
  await page.keyboard.press("Enter");
  await settled();
  expect((await stickyTh.getAttribute("aria-sort")) === "ascending", "Enter on the opponent sort button should sort ascending with aria-sort updated");
  const afterEnter = await firstFx();
  expect(afterEnter !== beforeOpp, "sorting by opponent should reorder the fixture rows");
  await page.keyboard.press("Space");
  await settled();
  expect((await stickyTh.getAttribute("aria-sort")) === "descending", "Space should toggle the sort direction and update aria-sort");
  const totalTh = matchCard.locator("thead tr:last-child th", { hasText: "Total" }).first();
  await totalTh.click();
  await settled();
  expect((await totalTh.getAttribute("aria-sort")) === "descending", "clicking a table heading with the mouse should sort it descending");
  const totalCol = (await matchCard.locator("thead tr:last-child th").allInnerTexts()).map((t) => t.trim().toLowerCase()).findIndex((t) => t.startsWith("total"));
  const numbers = [];
  const trows = matchCard.locator("tbody tr");
  for (let i = 0; i < (await trows.count()); i++) {
    const txt = (await trows.nth(i).locator("td").nth(totalCol).innerText()).trim();
    if (/^\d+$/.test(txt)) numbers.push(Number(txt));
  }
  expect(numbers.length > 3 && numbers.every((n, i) => i === 0 || n <= numbers[i - 1]), "mouse sort by Total should order the rows descending: " + numbers.join(","));
  await totalTh.click();
  await settled();
  expect((await totalTh.getAttribute("aria-sort")) === "ascending", "a second click should reverse the sort");
  const headers = (await matchCard.locator("thead tr:last-child th").allInnerTexts()).map((t) => t.trim().toLowerCase());
  expect(headers.includes("team shot") && headers.includes("team loss ≤3") && headers.includes("neither"), "match headers should be compact and name team scope: " + headers.join(" | "));
  expect(!headers.includes("came to a shot") && !headers.includes("lost within 3 actions"), "long match headers should be simplified: " + headers.join(" | "));

  // Sticky identity during horizontal scroll, on the wider impact table.
  const wrap = impactCard.locator(".table-wrap");
  await page.setViewportSize({ width: 1280, height: 900 });
  const overflow = await wrap.evaluate((el) => el.scrollWidth > el.clientWidth);
  expect(overflow, "the impact table should scroll horizontally at 1280 when it is wider than the card");
  const stickyCell = impactCard.locator("tbody td.sticky-col").first();
  const impactStickyCss = await stickyCell.evaluate((el) => { const s = getComputedStyle(el); return { bg: s.backgroundColor, img: s.backgroundImage }; });
  expect(alphaOf(impactStickyCss.bg) === 1 && impactStickyCss.img === "none", "the sorted sticky impact fixture must have an opaque background while scrolling: " + JSON.stringify(impactStickyCss));
  const before = await stickyCell.boundingBox();
  const otherBefore = await impactCard.locator("tbody tr").first().locator("td").nth(1).boundingBox();
  await wrap.evaluate((el) => { el.scrollLeft = 120; });
  await page.waitForTimeout(150);
  const after = await stickyCell.boundingBox();
  const otherAfter = await impactCard.locator("tbody tr").first().locator("td").nth(1).boundingBox();
  expect(Math.abs(after.x - before.x) < 2, `sticky fixture column should stay in place during horizontal scroll (${before.x} -> ${after.x})`);
  expect(otherAfter.x < otherBefore.x - 20, `non-sticky columns should move while the fixture stays put (${otherBefore.x} -> ${otherAfter.x})`);
  expect(/vs|at/.test(await stickyCell.innerText()), "the sticky impact fixture should stay readable");
  await noBug();
  expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
});
await check("actions led to fits desktop 1088 without clipped numbers or scales", async () => {
  await fresh({ width: 1088, height: 900 });
  const snap = await snapshotPlayerApi(100844);
  try {
    await go("/player/100844?league=EPL&season=2026&span=3&tab=outcomes");
    await page.waitForSelector(".oc-table", { timeout: 30000 });
    await page.waitForSelector(".cmp-matrix", { timeout: 30000 });
    expect(snap.profile && snap.outcomes, "the page should have consumed the profile and outcomes snapshot");
    const fit = await page.evaluate(() => {
      const scroll = document.querySelector(".oc-scroll");
      const table = document.querySelector(".oc-table");
      const ocCells = [...document.querySelectorAll(".oc-table th, .oc-table td")].filter((c) => c.scrollWidth > c.clientWidth + 1).map((c) => `${c.className}:${c.innerText}`);
      const numericClipped = [...document.querySelectorAll(".oc-table td.num")].filter((c) => c.scrollWidth > c.clientWidth + 1 || getComputedStyle(c).textOverflow === "ellipsis").map((c) => c.innerText);
      const cmp = document.querySelector(".cmp-matrix");
      const cmpCells = [...document.querySelectorAll(".cmp-mhead > span, .cmp-mrow > span")].filter((c) => c.scrollWidth > c.clientWidth + 1).map((c) => `${c.className}:${c.innerText}`);
      const namesClipped = [...document.querySelectorAll(".cmp-best-name")].filter((c) => c.scrollWidth > c.clientWidth + 1).map((c) => c.innerText);
      const scales = [...document.querySelectorAll(".ref-scale")].map((e) => e.innerText.replace(/\s+/g, " ").trim());
      const markerOut = [];
      for (const dist of document.querySelectorAll(".cmp-dist")) {
        const box = dist.getBoundingClientRect();
        for (const m of dist.querySelectorAll(".ref-him, .ref-best")) {
          const b = m.getBoundingClientRect();
          if (b.width > 0 && (b.left < box.left - 0.5 || b.right > box.right + 0.5)) markerOut.push(m.className);
        }
      }
      const covEl = document.querySelector(".cov-line");
      const covCs = getComputedStyle(covEl);
      const covLh = parseFloat(covCs.lineHeight) || parseFloat(covCs.fontSize) * 1.4;
      const range = document.createRange();
      range.selectNodeContents(covEl);
      const covRects = [...range.getClientRects()].filter((r) => r.width > 0.5);
      const covTops = [...new Set(covRects.map((r) => Math.round(r.top)))];
      return {
        ocScrollW: scroll.scrollWidth, ocClientW: scroll.clientWidth, tableW: table.scrollWidth, tableCW: table.clientWidth, ocCells, numericClipped,
        cmpScrollW: cmp.scrollWidth, cmpClientW: cmp.clientWidth, cmpCells, namesClipped, scales, markerOut,
        playerAlign: getComputedStyle(document.querySelector(".cmp-mhead > span:nth-child(2)")).textAlign,
        cov: {
          text: covEl.innerText.trim(), lines: covTops.length, height: covEl.getBoundingClientRect().height, lh: covLh,
          sw: covEl.scrollWidth, cw: covEl.clientWidth,
        },
      };
    });
    expect(fit.ocScrollW <= fit.ocClientW + 1 && fit.tableW <= fit.tableCW + 1, "outcome sheet should fit 1088 without horizontal scroll: " + JSON.stringify(fit));
    expect(fit.ocCells.length === 0 && fit.numericClipped.length === 0, "no outcome sheet number or label should be clipped at 1088: " + JSON.stringify(fit));
    expect(fit.cmpScrollW <= fit.cmpClientW + 1 && fit.cmpCells.length === 0 && fit.namesClipped.length === 0, "comparison matrix should not clip numbers, thresholds or names at 1088: " + JSON.stringify(fit));
    expect(fit.scales.length === 7 && fit.scales.every((s) => /^0% \d+%$/.test(s)), "each comparison row should show its scale maximum: " + fit.scales.join(", "));
    expect(fit.markerOut.length === 0, "distribution markers should stay inside their cells at 1088: " + fit.markerOut.join(","));
    expect(fit.playerAlign === "right", "Player heading should align right with numbers");
    const expectedCov = coverageLineFrom(snap.profile, snap.outcomes);
    expect(fit.cov.text === expectedCov, "coverage line should show the exact consumed coverage at 1088: " + JSON.stringify(fit.cov.text) + " vs " + JSON.stringify(expectedCov));
    expect(fit.cov.lines === 1 && fit.cov.height <= fit.cov.lh * 1.5 && fit.cov.sw <= fit.cov.cw + 1,
      "coverage should render on one compact line at 1088: " + JSON.stringify(fit.cov));
    await go("/player/100844?league=EPL&season=2026&span=3");
    await page.waitForSelector(".outcome-card .oc-table", { timeout: 30000 });
    const prof = await page.evaluate(() => {
      const s = document.querySelector(".oc-scroll"), t = document.querySelector(".oc-table");
      return { sw: s.scrollWidth, cw: s.clientWidth, tw: t.scrollWidth, tcw: t.clientWidth, clipped: [...document.querySelectorAll(".oc-table td.num")].filter((c) => c.scrollWidth > c.clientWidth + 1).length };
    });
    expect(prof.sw <= prof.cw + 1 && prof.tw <= prof.tcw + 1 && prof.clipped === 0, "profile outcome sheet should fit 1088 without clipped numbers: " + JSON.stringify(prof));
    await noBug();
    expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
  } finally {
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});
await check("actions led to distinguishes no shots from missing xG", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  for (const mode of ["no-shots", "no-xg"]) {
    await fresh();
    await page.route("**/api/player/*/outcomes*", async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      if (body.available) {
        body.matches = body.matches.map((m) => {
          if (!m.events || !m.impact) return m;
          return { ...m, impact: { ...m.impact, shots: mode === "no-shots" ? 0 : 3, xg: null, xg_known: 0, shot_share: mode === "no-shots" ? 0 : m.impact.shot_share, xg_share: null } };
        });
        body.summary.impact = {
          ...body.summary.impact,
          shots: mode === "no-shots" ? 0 : 3,
          xg: null,
          xg_known: 0,
          shot_share: mode === "no-shots" ? 0 : body.summary.impact.shot_share,
          xg_share: null,
        };
      }
      await route.fulfill({ json: body });
    });
    try {
      await go(`/player/${id}?tab=outcomes`);
      await page.waitForSelector(".contrib-card .impact-tiles .tile", { timeout: 30000 });
      const xgTile = page.locator(".contrib-card .tile", { hasText: "xG from his moves" });
      const tileText = await xgTile.innerText();
      const impact = page.locator(".card", { hasText: "His impact on each match" }).first();
      const firstEventRow = impact.locator("table.data tbody tr", { hasText: /\d/ }).first();
      const xgCol = (await impact.locator("thead tr:last-child th").allInnerTexts()).map((t) => t.trim()).findIndex((t) => t.toLowerCase() === "xg");
      expect(xgCol >= 0, "impact table should keep the xG column");
      let xgCell = null;
      const itRows = impact.locator("table.data tbody tr");
      for (let i = 0; i < (await itRows.count()); i++) {
        const row = itRows.nth(i);
        const cell = row.locator("td").nth(xgCol);
        const txt = (await cell.innerText()).trim();
        if (txt) { xgCell = { cell, txt }; break; }
      }
      expect(xgCell, "an event row should show something in the xG column");
      if (mode === "no-shots") {
        expect(/no shots/i.test(tileText), "with shot data but zero shots, the xG tile should say no shots: " + tileText);
        expect(!/no xG yet/i.test(tileText), "zero shots is not missing xG: " + tileText);
        const xgTitle = await xgCell.cell.locator("[title]").first().getAttribute("title");
        expect(xgCell.txt === "–" && /no shots/i.test(xgTitle || ""), "a zero-shot match should show – (no shots), not no xG yet: " + xgCell.txt + " / " + xgTitle);
      } else {
        expect(/no xG yet/i.test(tileText), "with shots but no Understat xG, the tile should say no xG yet: " + tileText);
        expect(xgCell.txt.includes("no xG yet"), "a match with shots but no recorded xG should say no xG yet: " + xgCell.txt);
      }
      expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
    } finally {
      await page.unrouteAll({ behavior: "ignoreErrors" });
    }
  }
});
await check("actions led to handles suppressed pools and zero combined totals", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  await fresh();
  await page.route("**/api/player/*/outcomes*", async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    if (body.available) {
      const cross = body.baselines?.cross_shot_pct?.shot;
      if (cross) { cross.role = null; cross.league = null; }
      const c = body.summary.combined;
      if (c) body.summary.combined = { ...c, n: 0, shot: 0, lost: 0, other: 0, shot_share: null, lost_share: null, other_share: null, pct: null };
    }
    await route.fulfill({ json: body });
  });
  try {
    await go(`/player/${id}?tab=outcomes`);
    await page.waitForSelector(".cmp-matrix", { timeout: 30000 });
    const poolCell = page.locator('.cmp-mrow[data-key="cross_shot_pct"] .cmp-pool');
    const poolText = (await poolCell.innerText()).trim();
    const poolTitle = (await poolCell.getAttribute("title")) || "";
    expect(poolText === "– / – · min 10", "suppressed pools should show dashes, not zero: " + poolText);
    expect(/insufficient role qualifiers/i.test(poolTitle) && /insufficient league qualifiers/i.test(poolTitle) && !/\b0 (role|league)\b/.test(poolTitle),
      "suppressed pool tooltip should say insufficient qualifiers, never zero: " + poolTitle);
    const matchCard = page.locator(".card", { hasText: "Match by match" }).first();
    await matchCard.locator("select").selectOption("progact_shot_pct");
    await settled();
    const foot = await matchCard.locator(".table-total").innerText();
    expect(/No actions of this kind in the event data/.test(foot), "zero combined total should use the no-actions footer: " + foot);
    expect(!/Total\s+0\b/.test(foot), "zero combined total should not render Total 0 with unavailable cells: " + foot);
    expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
  } finally {
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});
await check("an event row without a match page has no report link", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  await fresh();
  await page.route("**/api/player/*/outcomes*", async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    if (body.available) {
      const firstRow = (body.matches || []).find((r) => r.events && r.counters && r.impact);
      if (firstRow) {
        body.matches = [...body.matches, {
          ...firstRow, i: 999, match_id: null, round: null, page: false, date: "2020-01-01",
          opp: "No Link FC", opp_short: "NLF", events: true, event_only: true,
          counters: { ...firstRow.counters }, impact: firstRow.impact,
        }];
        body.coverage = { ...body.coverage, event_only: (body.coverage.event_only || 0) + 1, events: (body.coverage.events || 0) + 1 };
      }
    }
    await route.fulfill({ json: body });
  });
  try {
    await go(`/player/${id}?tab=outcomes`);
    await page.waitForSelector("table.data tbody tr", { timeout: 30000 });
    await page.waitForSelector(".contrib-card .cov-line", { timeout: 30000 });
    const row = page.locator("table.data tbody tr", { hasText: "No Link FC" }).first();
    expect((await row.count()) === 1, "the extra event row should be listed");
    expect((await row.locator("a.link").count()) === 0, "a row without a match page should carry no Match report link");
    expect((await row.locator(".fx-event").count()) === 1, "an event-only row should be identified separately");
    const covText = (await page.locator(".contrib-card .cov-line").innerText()).trim();
    const covMatch = /^Event data: (\d+) of (\d+) games · 1 event-only row$/.exec(covText);
    expect(covMatch && covMatch[1] === covMatch[2], "coverage should name the event-only row separately without adding it to profile games: " + covText);
    const listedGames = Number(covMatch[1]);
    const tableRows = await page.locator("main table.data").first().locator("tbody tr").count();
    expect(tableRows === listedGames + 1, `the fixture should list ${listedGames + 1} match rows after the event-only row: ${tableRows}`);
    const more = page.locator(".cov-more");
    expect((await more.count()) === 1, "an event-only exception should have coverage details");
    await more.locator("summary").click();
    const detailText = await more.innerText();
    expect(detailText.includes("Event rows") && detailText.includes(`${listedGames + 1}: ${listedGames} listed with events · 1 event-only`), "details should include the event-only row once in event rows: " + detailText);
    expect(/not counted as profile games; unlinked included/.test(detailText), "details should say event-only rows are not profile games and include unlinked records: " + detailText);
    expect((await page.locator("table.data tbody tr a.link", { hasText: "Match report" }).count()) > 0, "rows with a match page should still link to it");
    await noBug();
    expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
  } finally {
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});
await check("actions led to tab empty state when no events", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  await fresh();
  await page.route("**/api/player/*/outcomes*", (route) => route.fulfill({ json: {
    available: false,
    reason: "No event data has been stored for this league and season yet. The Data page shows what is being fetched.",
    scope: { league: "EPL", seasons: [2020], labels: ["2020/21"], note: null },
    player: { name: "Test" },
  } }));
  try {
    await go("/player/" + id);
    await page.locator(".tabs button", { hasText: "Actions led to" }).click();
    await settled();
    const text = await bodyText();
    expect(text.includes("No event data") && text.includes("Nothing to show yet"), "the empty state should explain why: " + text.slice(0, 300));
    const link = page.locator("main a.btn", { hasText: "Open the Data page" });
    expect((await link.count()) === 1 && (await link.getAttribute("href")) === "#/data", "the empty state should link to the Data page");
    await noBug();
    expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
  } finally {
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});

await check("actions led to match report links keep the league and earlier season", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  const meta = await (await fetch(`${base}/api/meta`)).json();
  const current = meta.current_season;
  const prior = current - 1;
  const priorMatchId = 10000000 + (prior - 2000) * 10000 + 3;
  const priorReport = await (await fetch(`${base}/api/match/${priorMatchId}?league=EPL&season=${prior}`)).json();
  expect(!priorReport.error, "the chosen earlier-season fixture should exist: " + JSON.stringify(priorReport).slice(0, 120));
  await fresh();
  await page.route("**/api/player/*/outcomes*", async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    if (body.available) {
      const firstRow = (body.matches || []).find((r) => r.events && r.counters && r.impact);
      expect(Boolean(firstRow), "the payload needs an event row to copy");
      body.scope = { ...body.scope, seasons: [prior, current], labels: [`${prior}/${String(prior + 1).slice(2)}`, `${current}/${String(current + 1).slice(2)}`] };
      body.matches = [{
        ...firstRow, i: -1, season: prior, match_id: priorMatchId, round: 1,
        date: `${prior}-08-16`, opp: "Earlier Season FC", opp_short: "EAR", home: true, gf: 2, ga: 1, result: "w",
        events: true, event_only: false, minutes: 90, event_minutes: 90,
        counters: { ...firstRow.counters }, impact: firstRow.impact,
      }, ...(body.matches || []).map((m, i) => ({ ...m, i }))];
    }
    await route.fulfill({ json: body });
  });
  try {
    await go(`/player/${id}?league=EPL&season=${current}&span=2&tab=outcomes`);
    await page.waitForSelector("table.data tbody tr", { timeout: 30000 });
    const card = page.locator(".card", { hasText: "Match by match" }).first();
    const earlier = card.locator("tbody tr", { hasText: "Earlier Season FC" }).first();
    expect((await earlier.count()) === 1, "the earlier-season row should be listed");
    const shortYear = `${String(prior).slice(-2)}/${String(prior + 1).slice(-2)}`;
    expect((await earlier.locator("td.sticky-col").innerText()).includes(shortYear), "the sticky fixture should carry the short season year on multi-season rows: " + (await earlier.locator("td.sticky-col").innerText()));
    expect((await earlier.locator("td.sticky-col").innerText()).includes("Earlier Season FC"), "the sticky fixture should keep the opponent visible");
    expect((await card.locator("thead").innerText()).includes("Opponent"), "the sticky fixture header should keep opponent sorting available");
    expect((await card.locator(".table-total").innerText()).includes("2-season total"), "the multi-season totals footer should say 2-season total");
    expect((await card.locator("tbody td.sticky-col").count()) > 3, "the multi-season table should carry sticky fixture cells");
    const link = earlier.locator("a.link", { hasText: "Match report" });
    expect((await link.count()) === 1, "the earlier-season row should carry a match report link");
    const href = await link.getAttribute("href");
    expect(href.includes(`/match/${priorMatchId}`) && href.includes("league=EPL") && href.includes(`season=${prior}`),
      "the match report link should keep the league and row season: " + href);
    await link.click();
    await page.waitForFunction((mid) => location.hash.includes(`/match/${mid}`), priorMatchId, { timeout: 10000 });
    await settled();
    expect(page.url().includes("league=EPL") && page.url().includes(`season=${prior}`), "the match page should keep the league and season in its address: " + page.url());
    await page.waitForSelector("h1.page-title", { timeout: 15000 });
    const text = await bodyText();
    expect(!/No such page|could not|not in/i.test(text) && /Matchweek/.test(text), "the earlier-season match page should load: " + text.slice(0, 200));
    expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
  } finally {
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});
await check("leader links with an explicit season and span keep the requested window", async () => {
  const meta = await (await fetch(`${base}/api/meta`)).json();
  const current = meta.current_season;
  const hist = current - 1;
  const windowSeasons = [hist - 1, hist];
  const labels = windowSeasons.map((s) => `${s}/${String(s + 1).slice(2)}`);
  const scout = await (await fetch(`${base}/api/players?leagues=EPL&seasons=${hist}&min_minutes=1`)).json();
  const picked = (scout.rows || []).find((r) => r.group !== "GK") || (scout.rows || [])[0];
  expect(picked, `no player with minutes in the historical season ${hist}`);
  const id = picked.id;
  const sameWindow = (value) => String(value || "").split(",").map(Number).filter(Number.isFinite).sort((a, b) => a - b).join(",") === windowSeasons.join(",");
  await fresh();
  const profileRequests = [];
  const outcomeRequests = [];
  const onRequest = (req) => {
    const u = new URL(req.url());
    if (u.pathname === `/api/player/${id}`) profileRequests.push({ season: u.searchParams.get("season"), seasons: u.searchParams.get("seasons") });
    if (u.pathname === `/api/player/${id}/outcomes`) outcomeRequests.push({ season: u.searchParams.get("season"), seasons: u.searchParams.get("seasons") });
  };
  page.on("request", onRequest);
  const profileResponse = page.waitForResponse((res) => {
    const u = new URL(res.url());
    return u.pathname === `/api/player/${id}` && res.request().method() === "GET";
  }, { timeout: 30000 });
  const outcomesResponse = page.waitForResponse((res) => {
    const u = new URL(res.url());
    return u.pathname === `/api/player/${id}/outcomes` && res.request().method() === "GET";
  }, { timeout: 30000 });
  try {
    await go(`/player/${id}?league=EPL&season=${hist}&span=2&tab=outcomes`);
    const profileRes = await profileResponse;
    const profileBody = await profileRes.json();
    const outcomesRes = await outcomesResponse;
    const outcomesBody = await outcomesRes.json();
    expect(profileRequests.length > 0, "the profile should have requested the player");
    expect(profileRequests[0].season === String(hist), `the profile request should use the explicit historical season ${hist}, not the current season: ${JSON.stringify(profileRequests[0])}`);
    expect(profileRequests.every((r) => r.season === String(hist) && sameWindow(r.seasons)), "every profile request should preserve the historical window " + JSON.stringify(windowSeasons) + ": " + JSON.stringify(profileRequests));
    expect(outcomeRequests.length > 0, "the outcomes tab should have requested the outcomes endpoint");
    expect(outcomeRequests[0].season === String(hist), `the outcomes request should use the explicit historical season ${hist}: ${JSON.stringify(outcomeRequests[0])}`);
    expect(outcomeRequests.every((r) => r.season === String(hist) && sameWindow(r.seasons)), "the outcomes request should preserve the historical window " + JSON.stringify(windowSeasons) + ": " + JSON.stringify(outcomeRequests));
    expect(JSON.stringify(profileBody.scope?.seasons) === JSON.stringify(windowSeasons), "the profile scope should carry the historical window: " + JSON.stringify(profileBody.scope?.seasons));
    expect(profileBody.scope?.labels?.every((label, i) => label === labels[i]), "the profile scope should carry the historical labels: " + JSON.stringify(profileBody.scope?.labels));
    expect(profileBody.scope?.note == null, "the profile scope should carry no auto-resolution fallback note: " + String(profileBody.scope?.note));
    expect(JSON.stringify(outcomesBody.scope?.seasons) === JSON.stringify(windowSeasons), "the outcomes scope should carry the historical window: " + JSON.stringify(outcomesBody.scope?.seasons));
    expect(outcomesBody.scope?.labels?.every((label, i) => label === labels[i]), "the outcomes scope should carry the historical labels: " + JSON.stringify(outcomesBody.scope?.labels));
    expect(outcomesBody.scope?.note == null, "the outcomes scope should carry no auto-resolution fallback note: " + String(outcomesBody.scope?.note));
    await page.waitForSelector(".tabs", { timeout: 30000 });
    const head = await page.locator(".page-head .page-sub").first().innerText();
    expect(labels.every((label) => head.includes(label)), "the rendered profile scope should show the historical labels " + labels.join(", ") + ": " + head);
    expect(!head.includes(`${current}/${String(current + 1).slice(2)}`), "the rendered profile scope should not show the current season instead of the explicit historical window: " + head);
    const text = await bodyText();
    expect(!/has only \d+ rounds? played|is not available yet, so showing|minutes in this league, so showing/.test(text),
      "no unrelated fallback notice should show above the explicit historical span: " + text.slice(0, 300));
    expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
  } finally {
    page.off("request", onRequest);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});
await check("partial impact coverage shows unavailable tiles and a coverage caveat", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  const strip = (row) => ({
    ...row,
    impact: { ...row.impact, shots: null, xg: null, xg_known: null, side_shots: null, side_xg: null, side_xg_known: null, shot_share: null, xg_share: null },
  });
  for (const mode of ["all", "mixed"]) {
    await fresh();
    await page.route("**/api/player/*/outcomes*", async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      if (body.available) {
        const eventRows = body.matches.filter((m) => m.events);
        const partialRows = mode === "all" ? eventRows : eventRows.slice(Math.max(1, eventRows.length - 1));
        if (mode === "mixed") expect(partialRows.length >= 1, "the demo player should have at least two event matches for mixed coverage");
        const partialIds = new Set(partialRows.map((r) => r.i));
        body.matches = body.matches.map((r) => (partialIds.has(r.i) ? strip(r) : r));
        const measurable = body.matches.filter((m) => m.events && m.impact && m.impact.shots != null);
        const sum = (key) => measurable.reduce((n, m) => n + (m.impact[key] ?? 0), 0);
        const shots = sum("shots"), sideShots = sum("side_shots");
        const xgKnown = sum("xg_known"), sideXgKnown = sum("side_xg_known");
        const xgSum = measurable.reduce((n, m) => n + (m.impact.xg || 0), 0);
        const sideXgSum = measurable.reduce((n, m) => n + (m.impact.side_xg || 0), 0);
        const xg = xgKnown ? Math.round(xgSum * 100) / 100 : null;
        const sideXg = sideXgKnown ? Math.round(sideXgSum * 100) / 100 : null;
        body.summary.impact = {
          matches: eventRows.length, shots, xg, xg_known: xgKnown, side_shots: sideShots, side_xg: sideXg, side_xg_known: sideXgKnown,
          shot_share: sideShots > 0 ? Math.round((shots / sideShots) * 10000) / 10000 : null,
          xg_share: xgKnown && sideXgKnown && sideXg > 0 ? Math.round((xgSum / sideXgSum) * 10000) / 10000 : null,
        };
      }
      await route.fulfill({ json: body });
    });
    try {
      await go(`/player/${id}?tab=outcomes`);
      const contrib = page.locator(".contrib-card");
      await contrib.waitFor({ timeout: 30000 });
      await page.waitForSelector(".contrib-card .impact-tiles .tile", { timeout: 30000 });
      const impact = page.locator(".card", { hasText: "His impact on each match" }).first();
      const text = await contrib.innerText();
      if (mode === "all") {
        expect(!/known for 0 of 0/.test(text), "all-partial coverage must not show known for 0 of 0: " + text.slice(0, 300));
        expect(/no shot impact data/i.test(text), "all-partial coverage should explain there is no shot impact data: " + text.slice(0, 300));
        const valueOf = async (label) => (await contrib.locator(".tile", { hasText: label }).locator(".value").innerText()).trim();
        const shotsValue = await valueOf("Shots from his moves");
        const xgValue = await valueOf("xG from his moves");
        const shareValue = await valueOf("Share of his side's shots");
        expect(shotsValue === "–" && xgValue === "–" && shareValue === "–", `all-partial tiles should be unavailable, not zero: ${shotsValue} / ${xgValue} / ${shareValue}`);
        const moved = await valueOf("Moves lost / ended per 90");
        expect(/\d/.test(moved), "the moves lost / ended tile should still come from the event counters: " + moved);
        const cells = await impact.locator("table.data tbody tr").first().locator("td").allInnerTexts();
        expect(cells.some((c) => c.trim() === "–"), "partial rows should show – for missing shot cells: " + cells.join(" | "));
      } else {
        expect(/\d+ of \d+ matches with shot data/.test(text), "mixed coverage should state how many matches have shot data: " + text.slice(0, 400));
        expect(!/known for 0 of 0/.test(text), "mixed coverage must not show known for 0 of 0");
      }
      expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
    } finally {
      await page.unrouteAll({ behavior: "ignoreErrors" });
    }
  }
});
await check("actions led to keeps coverage when summary items are empty or moves only", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  for (const mode of ["empty", "move"]) {
    await fresh();
    await page.route("**/api/player/*/outcomes*", async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      if (body.available) {
        const move = (body.summary.items || []).find((i) => i.key === "move_shot_pct");
        body.summary.items = mode === "empty" ? [] : (move ? [move] : []);
      }
      await route.fulfill({ json: body });
    });
    try {
      await go(`/player/${id}?tab=outcomes`);
      await page.waitForSelector("main .card", { timeout: 30000 });
      await settled();
      await page.waitForSelector(".contrib-card .cov-line", { timeout: 30000 });
      const covText = (await page.locator(".contrib-card .cov-line").innerText()).trim();
      expect(/Event data: \d+ of \d+ games/.test(covText), `${mode}: tab should keep the compact coverage line: ` + covText);
      expect((await page.locator(".ob-legend").count()) === 0, `${mode}: should not render an empty outcome legend`);
      if (mode === "move") expect((await page.locator(".outcome-moves").count()) === 1, "moves-only summary should keep the moves row");
      expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join(" | "));
    } finally {
      await page.unrouteAll({ behavior: "ignoreErrors" });
    }
  }
});
await check("accessibility contrast and quartile labels hold in light and dark", async () => {
  const id = await eventPlayer();
  expect(id != null, "no outfield player with event data in the demo world");
  const results = [];
  for (const scheme of ["light", "dark"]) {
    await fresh({ width: 1440, height: 900 }, scheme);
    await page.route("**/api/player/*/outcomes*", async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      if (body.available) {
        const item = (body.summary.items || []).find((i) => i.key !== "move_shot_pct");
        if (item) {
          item.n = 3; item.shot = 1; item.other = item.lost != null ? 1 : 2; if (item.lost != null) item.lost = 1;
          item.shot_share = item.shot / item.n; item.other_share = item.other / item.n;
          if (item.lost != null) item.lost_share = item.lost / item.n;
        }
        const firstRow = (body.matches || []).find((r) => r.events);
        if (firstRow) {
          body.matches = [...body.matches, {
            ...firstRow, i: 999, events: false, event_only: false, counters: null, impact: null,
            event_minutes: null, match_id: null, round: null, page: false, date: "2019-01-01", opp: "No Event FC", opp_short: "NEF",
          }];
        }
      }
      await route.fulfill({ json: body });
    });
    try {
      await go(`/player/${id}?tab=outcomes`);
      await page.waitForSelector(".ref-strip .ref-band", { timeout: 30000 });
      await page.waitForSelector(".row-muted .muted", { timeout: 30000 });
      await page.waitForSelector(".oc-row.faint .oc-adj", { timeout: 30000 });
      const got = await page.evaluate(() => {
        const parse = (value) => {
          const s = String(value || "").trim();
          const rgb = s.match(/^rgba?\(([^)]+)\)$/i);
          if (rgb) {
            const p = rgb[1].split(/[,\s/]+/).filter(Boolean).map(Number);
            return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
          }
          const srgb = s.match(/^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\)$/i);
          if (srgb) return { r: Number(srgb[1]) * 255, g: Number(srgb[2]) * 255, b: Number(srgb[3]) * 255, a: srgb[4] != null ? Number(srgb[4]) : 1 };
          return null;
        };
        const over = (fg, bg) => ({ r: fg.r * fg.a + bg.r * (1 - fg.a), g: fg.g * fg.a + bg.g * (1 - fg.a), b: fg.b * fg.a + bg.b * (1 - fg.a), a: 1 });
        const lum = ({ r, g, b }) => {
          const f = (v) => { const x = v / 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; };
          return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
        };
        const ratio = (one, two) => {
          const a = lum(one), b = lum(two);
          return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
        };
        const styleOf = (el) => getComputedStyle(el);
        const band = document.querySelector(".ref-band");
        const track = document.querySelector(".ref-track");
        const bandStyle = styleOf(band), trackStyle = styleOf(track);
        const trackBg = parse(trackStyle.backgroundColor);
        const bandBg = parse(bandStyle.backgroundColor);
        const bandRatio = ratio(over({ ...bandBg, a: bandBg.a * Number(bandStyle.opacity || 1) }, trackBg), trackBg);
        const mutedRow = document.querySelector(".row-muted");
        const mutedText = mutedRow.querySelector(".muted");
        const rowStyle = styleOf(mutedRow);
        const rowBg = parse(rowStyle.backgroundColor);
        const cardBg = parse(styleOf(mutedRow.closest(".card")).backgroundColor);
        const rowSurface = rowBg && rowBg.a > 0 ? over(rowBg, cardBg) : cardBg;
        const rowRatio = ratio(over(parse(styleOf(mutedText).color), rowSurface), rowSurface);
        const faintRow = document.querySelector(".oc-row.faint");
        const breakdown = faintRow.querySelector(".oc-adj");
        const card = faintRow.closest(".card");
        const cardBackground = parse(styleOf(card).backgroundColor);
        const breakdownRatio = ratio(over(parse(styleOf(breakdown).color), cardBackground), cardBackground);
        const sortedSticky = document.querySelector("table.data tbody td.sticky-col");
        const stickyStyle = styleOf(sortedSticky);
        const stickyBg = parse(stickyStyle.backgroundColor);
        return {
          bandRatio, rowRatio, breakdownRatio,
          faintRowOpacity: Number(styleOf(faintRow).opacity),
          fillOpacity: Number(styleOf(faintRow.querySelector(".ob-fill")).opacity),
          rowOpacity: Number(styleOf(mutedRow).opacity),
          stickyAlpha: stickyBg ? stickyBg.a : 1,
          stickyImg: stickyStyle.backgroundImage,
        };
      });
      expect(got.bandRatio >= 3, `${scheme}: ref band vs track contrast ${got.bandRatio.toFixed(2)} < 3`);
      expect(got.rowRatio >= 4.5 && got.rowOpacity === 1, `${scheme}: muted no-event row contrast ${got.rowRatio.toFixed(2)} < 4.5 or faded`);
      expect(got.breakdownRatio >= 4.5 && got.faintRowOpacity === 1 && got.fillOpacity < 1, `${scheme}: faint breakdown text contrast ${got.breakdownRatio.toFixed(2)} < 4.5 or row/fill opacity wrong`);
      expect(got.stickyAlpha === 1 && got.stickyImg === "none", `${scheme}: sorted sticky fixture background must be opaque (${got.stickyAlpha}, ${got.stickyImg})`);
      results.push({ scheme, ...got });
    } finally {
      await page.unrouteAll({ behavior: "ignoreErrors" });
    }
  }
  console.log(`        contrast ratios: ${results.map((r) => `${r.scheme} band ${r.bandRatio.toFixed(2)}, no-event ${r.rowRatio.toFixed(2)}, breakdown ${r.breakdownRatio.toFixed(2)}`).join("; ")}`);
});
console.log("Match: deep analytics");
await check("match centre: momentum, the numbers of one half, passing, defending and line-ups", async () => {
  const league = await (await fetch(`${base}/api/matches?league=EPL`)).json();
  const played = league.rounds.flatMap((r) => r.matches).filter((m) => m.played).pop();
  await go(`/match/${played.id}`);
  await page.waitForSelector(".momentum svg .mo-min");
  expect(page.url().includes("league=EPL"), "a match's address should say which league it is in, so the link works anywhere: " + page.url());
  expect((await page.locator(".scoreboard .sb-meter").count()) >= 2, "the scoreboard should carry xG and shots");
  expect((await page.locator(".momentum .mo-min").count()) >= 90, "a bar for every minute");
  expect((await page.locator(".momentum .mo-ev").count()) >= 1, "goals, cards and substitutions sit on the clock");
  const passes = () => page.locator(".numgroups .tug", { hasText: "Passes" }).first().innerText();
  const whole = await passes();
  await page.locator(".numgroups").locator("xpath=ancestor::section[1]").getByRole("button", { name: "First half" }).click();
  expect((await passes()) !== whole, "picking the first half should change the numbers");
  expect((await page.locator(".leaders .leader").count()) >= 6, "who led the match at what");
  await page.getByRole("tab", { name: "Passing" }).click();
  await page.waitForSelector(".duo .pitchmap svg");
  expect((await page.locator(".duo .pitchmap").count()) === 2, "one pitch per side");
  expect((await page.locator(".duo .pm-label").count()) >= 16, "the players of both networks should be named");
  await page.getByRole("button", { name: "Touches", exact: true }).click();
  await page.waitForSelector(".duo .heat-img");
  await page.getByRole("button", { name: "Into the box" }).click();
  expect((await page.locator(".duo .pitchmap line").count()) > 6, "passes into the box should be drawn");
  expect((await page.locator(".channels").count()) === 2 && (await page.locator(".blockbars .bb-row").count()) === 6, "attacks by side and control by quarter-hour");
  await page.getByRole("tab", { name: "Moves" }).click();
  await page.waitForSelector(".move-list .move-row");
  expect((await page.locator(".move-row[aria-selected='true']").count()) === 1, "one move is picked from the start");
  expect((await page.locator(".movepitch .mv-badge").count()) >= 1 && (await page.locator(".move-lines li").count()) >= 2, "the picked move is drawn and written out, action by action");
  const shown = await page.locator(".move-row").count();
  await page.getByRole("button", { name: "Show every move" }).click();
  expect((await page.locator(".move-row").count()) > shown, "short moves are hidden until asked for");
  await page.getByRole("button", { name: "Lost it" }).click();
  await page.locator(".move-row").first().click();
  expect(/Lost|lost/.test(await page.locator(".move-endline").innerText()), "a lost move says who lost it");
  await page.locator(".move-row[aria-selected='true']").press("ArrowDown");
  expect((await page.locator(".move-row").nth(1).getAttribute("aria-selected")) === "true", "the arrow keys step through the moves");
  expect((await page.locator(".mv-breaks").count()) === 2 && (await page.locator(".moveboard").count()) === 2, "where moves broke down, and who lost and won the ball");
  await page.getByRole("tab", { name: "Players" }).click();
  await page.getByRole("button", { name: "By half" }).click();
  await page.waitForSelector(".outcome-bars .ob-row");
  expect((await page.locator(".outcome-bars .ob-row").count()) >= 4, "each busy player's forward actions, split by whether the move came to a shot");
  await page.getByRole("tab", { name: "Defending" }).click();
  await page.waitForSelector(".def-line");
  expect((await page.locator(".def-line").count()) === 2, "each side's line of engagement");
  await page.getByRole("tab", { name: "Line-ups" }).click();
  await page.waitForSelector(".formation .fp-player");
  expect((await page.locator(".formation .fp-player").count()) === 22, "eleven a side on the pitch");
  await page.getByRole("tab", { name: "Shots" }).click();
  await page.waitForSelector(".goalmouth");
  expect((await page.locator(".goalmouth").count()) === 2 && (await page.locator(".shotmap.wide .shot").count()) > 5, "the shot map and both goal mouths");
  // the shot board: one player's shots, then one shot's detail, with its circle ringed on the pitch
  const everyShot = await page.locator(".shotboard .shotmap .shot").count();
  // a few takers are chips; a match with many of them offers a "Taken by" list instead
  const chips = (await page.locator(".shotboard .sbd-takers .chip").count()) > 0;
  const takenBy = page.locator(".shotboard").getByLabel("Taken by");
  if (chips) await page.locator(".shotboard .sbd-takers .chip").nth(1).click();
  else await takenBy.selectOption({ index: 1 });
  expect((await page.locator(".shotboard .shotmap .shot").count()) < everyShot, "picking a taker should leave only his shots");
  expect((await page.locator(".shotboard .shotrow").count()) === (await page.locator(".shotboard .shotmap .shot").count()), "the list and the pitch show the same shots");
  await page.locator(".shotboard .shotrow button").first().click();
  expect((await page.locator(".shotboard .shotrow.sel .sr-detail dt").count()) >= 4 && (await page.locator(".shotboard .shot-ring.sel").count()) === 1, "a picked shot opens its detail and is ringed on the pitch");
  if (chips) await page.locator(".shotboard .sbd-takers .chip").first().click();
  else await takenBy.selectOption({ index: 0 });
  await noBug();
});
await check("a match not played yet opens onto how the two sides compare this season", async () => {
  const league = await (await fetch(`${base}/api/matches?league=EPL`)).json();
  const next = league.rounds.flatMap((r) => r.matches).filter((m) => !m.played).pop();
  await go(`/match/${next.id}`);
  await page.waitForSelector(".pv-grid .tug");
  expect((await page.locator(".pv-grid .tug").count()) >= 6 && (await page.locator(".pv-grid .xgd-strip").count()) === 2, "the season numbers and each side's run of xG difference");
  expect((await page.locator(".mc-xg").count()) === 0, "no card of another page should be here");
  await noBug();
});
await check("match deep analytics: both teams in one table, filters, and who leads", async () => {
  const league = await (await fetch(`${base}/api/matches?league=EPL`)).json();
  const played = league.rounds.flatMap((r) => r.matches).filter((m) => m.played).pop();
  await go(`/match/${played.id}`);
  await page.waitForSelector(".tabs [role=tab]");
  await page.getByRole("tab", { name: "Players" }).click();
  expect((await page.locator(".grid.cols-2 table.data").count()) === 2, "the quick view keeps one table per team");
  await page.getByRole("button", { name: "Deep analytics" }).click();
  await page.waitForSelector(".desk.inset table.dk-sheet tbody tr");
  expect(page.url().includes("tab=deep"), "the tab should be in the address: " + page.url());
  const count = () => page.locator(".desk.inset table.dk-sheet tbody tr").count();
  const ranked = await count();
  expect((await page.locator(".fchip", { hasText: "30+ minutes" }).count()) === 1, "it opens on the players who are ranked, and says so as a filter that can be removed");
  await page.locator(".dk-rail .chip", { hasText: /^Any$/ }).click();
  const all = await count();
  expect(all >= 18 && all >= ranked, "every player who played should be listed, from both teams: " + all);
  expect((await page.locator(".desk.inset .dk-who .dk-dot").evaluateAll((els) => new Set(els.map((e) => e.title)).size)) === 2, "both teams in the one table");
  await page.locator(".dk-rail [aria-label=Team] .chip").nth(1).click();
  const home = await count();
  expect(home > 0 && home < all, `one team only should show fewer players: ${home} of ${all}`);
  await page.locator(".dk-rail [aria-label=Team] .chip").first().click();
  await page.locator(".dk-rail .chip", { hasText: /^Started$/ }).click();
  const starters = await count();
  expect(starters > 10 && starters <= all, `starters only: ${starters} of ${all}`);
  expect((await page.locator(".desk.inset .dk-c.mk-best").count()) >= 3, "the best of each measure should be ringed");
  await page.locator(".dk-sets button", { hasText: "Defending" }).click();
  await page.locator("table.dk-sheet thead th", { hasText: "Tackles/90" }).first().click();
  await page.waitForSelector(".dk-menu");
  await page.locator(".dk-menu").getByRole("button", { name: "Highest first" }).click();
  await page.waitForSelector("table.dk-sheet thead th.sorted");
  expect((await page.locator("table.dk-sheet thead th.sorted").first().innerText()).startsWith("Tackles/90"), "the table should sort by the chosen measure");
  expect(!page.url().includes("sort="), "the table keeps its state to itself: the match's address is left alone: " + page.url());
});

console.log("Player: match trend");
await check("match trend: the chart, the lines, and the opponent behind each match", async () => {
  await go("/player/100844?tab=trend");
  await page.waitForSelector(".trend-chart svg");
  expect((await page.locator(".trend-chart .mark").count()) >= 20, "a mark for each match he played");
  expect((await page.locator(".trend-chart .trend-line").count()) === 2, "the season line and the form line");
  expect((await page.locator(".trend-chart .slot-label").count()) >= 25, "every match should be labelled with its opponent");
  await hoverSteadily(page.locator(".trend-chart rect.hit").nth(7));
  await page.waitForFunction(() => /by expected points/.test(document.querySelector(".tooltip.on")?.innerText || ""), null, { timeout: 5000 });
  const tip = await page.locator(".tooltip.on").innerText();
  expect(/Matchweek \d+/.test(tip) && /Season so far/.test(tip) && /(top|middle|bottom)-third side/.test(tip), "the tooltip should name the match, the season figure and how strong the opponent was: " + tip.slice(0, 220));
  const reads = await page.locator(".reads .read").allInnerTexts();
  expect(reads.length >= 2, "what stands out should say something: " + reads.join(" | "));
  expect((await page.locator("table.splits tbody tr").count()) >= 7, "who he played: three tiers, home and away");
  expect((await page.locator("table.data:not(.splits) tbody tr").count()) >= 25, "every match should be listed");
});
await check("match trend: metric, quick picks, colouring, season and the match report", async () => {
  await go("/player/100844?tab=trend");
  await page.waitForSelector(".trend-chart svg");
  await page.locator("main select[aria-label='Metric']").selectOption("pass_acc");
  await page.waitForFunction(() => [...document.querySelectorAll("h2.card-title")].some((h) => h.innerText.includes("Pass accuracy")), null, { timeout: 10000 });
  expect((await page.locator(".trend-chart .mark.dot").count()) >= 10, "a share is drawn as dots, not as bars from zero");
  expect(page.url().includes("tm=pass_acc"), "the metric should be in the address: " + page.url());
  await page.locator(".quick .chip").first().click();
  await page.waitForFunction(() => document.querySelector(".quick .chip")?.getAttribute("aria-pressed") === "true", null, { timeout: 5000 });
  expect((await page.locator(".trend-chart rect.mark").count()) >= 10, "a rate is drawn as bars");
  await page.locator(".segmented button", { hasText: "Home or away" }).click();
  await page.waitForFunction(() => /Venue/.test(document.querySelector(".trend-legend")?.innerText || ""), null, { timeout: 5000 });
  // the demo world stores last season after every league's current one, so on a fresh start it is not there yet: wait until it is
  // (polled here, not in waitForFunction: Playwright does not wait for a promise that a page function returns)
  for (const deadline = Date.now() + 420000; ; await page.waitForTimeout(3000)) {
    let stored = null;
    try {
      // a slow runner can take longer than the request context's 30s default to answer while the demo feed writes last season's pages
      stored = await (await page.request.get(`${base}/api/player/100844/trend?league=EPL&season=2025`, { timeout: 120000 })).json();
    } catch (_) { /* timed out while still filling in: the loop polls again until the deadline */ }
    if (stored?.available === true) break;
    expect(Date.now() < deadline, "the demo world never stored last season's matches");
  }
  await page.locator("main select[aria-label='Season']").selectOption("2025");
  await page.waitForFunction(() => document.querySelector("main").innerText.includes("through the 2025/26 season"), null, { timeout: 15000 });
  expect((await page.locator(".trend-chart .slot-label").count()) >= 36, "last season has its own matches");
  await page.locator(".trend-chart rect.hit.go").nth(3).click();
  await page.waitForFunction(() => location.hash.startsWith("#/match/"), null, { timeout: 5000 });
});
await check("match trend: arrow keys walk the matches and show each one", async () => {
  await go("/player/100844?tab=trend");
  await page.waitForSelector(".trend-chart svg");
  await page.locator(".trend-scroll").focus();
  await page.keyboard.press("ArrowLeft");
  await page.waitForFunction(() => /Matchweek/.test(document.querySelector(".tooltip.on")?.innerText || ""), null, { timeout: 10000 });
  const last = await page.locator(".tooltip.on").innerText();
  await page.keyboard.press("ArrowLeft");
  await page.waitForFunction((before) => { const t = document.querySelector(".tooltip.on")?.innerText || ""; return t.includes("Matchweek") && t !== before; }, last, { timeout: 10000 });
});
await check("a metric in the profile table opens its match-by-match trend", async () => {
  await go("/player/100844");
  const skipped = page.locator(".metric-table tr", { hasText: "Appearances" }).first();
  expect((await skipped.locator(".trend-link").count()) === 0, "a season-long metric has no match-by-match view");
  await page.locator(".metric-table tr", { hasText: "Non-penalty xG per 90" }).first().locator(".trend-link").click();
  await page.waitForSelector(".trend-chart svg");
  expect(page.url().includes("tab=trend") && page.url().includes("tm=npxg90"), "the link should open that metric's trend: " + page.url());
  expect((await page.locator("h2.card-title", { hasText: "Non-penalty xG per 90" }).count()) >= 1, "the chart should be about that metric");
});
await check("the Every metric table sorts by every column, flat or inside each kind, and clears", async () => {
  await go("/player/100844");
  const table = () => page.locator(".metric-table tbody tr:not(.group-row)").evaluateAll((trs) => trs.map((tr) => {
    const cells = tr.querySelectorAll("td");
    const pct = Number(cells[2].querySelector("b.num")?.innerText);
    return { name: cells[0].querySelector(".row").firstChild.textContent.trim(), pct, style: Boolean(cells[2].querySelector(".bar-inline i[style*='--ink-3']")), rank: Number((/^(\d+) of/.exec(cells[3].innerText) || [])[1]) };
  }));
  const groups = () => page.locator(".metric-table .group-row").count();
  const header = (text) => page.locator(".metric-table thead th", { hasText: text });
  const initial = await table();
  expect((await groups()) >= 5, "the table starts grouped by kind");

  await header("Where he stands").click();                                             // percentile: best first, the whole table at once
  await page.waitForFunction(() => document.querySelectorAll(".metric-table .group-row").length === 0, null, { timeout: 5000 });
  let rows = await table();
  const ranked = rows.filter((r) => !r.style && Number.isFinite(r.pct));
  expect(ranked.length > 40 && ranked.every((r, i) => i === 0 || ranked[i - 1].pct >= r.pct), "percentile should run from the highest down");
  const firstStyle = rows.findIndex((r) => r.style);
  expect(firstStyle >= ranked.length - 1 && rows.slice(firstStyle).every((r) => r.style || !Number.isFinite(r.pct)), "style metrics come after every ranked metric");
  expect((await header("Where he stands").getAttribute("aria-sort")) === "descending" && /percentile, highest first/.test(await page.locator(".sort-note").innerText()), "the heading and the note say how it is sorted");

  await header("Where he stands").click();                                             // the same heading again: lowest first, style metrics still last
  rows = await table();
  const low = rows.filter((r) => !r.style && Number.isFinite(r.pct));
  expect(low.every((r, i) => i === 0 || low[i - 1].pct <= r.pct) && rows.findIndex((r) => r.style) >= low.length - 1, "turned round, the style metrics stay at the end");

  await header("Rank").click();                                                        // rank: best (1) first
  rows = await table();
  const placed = rows.filter((r) => !r.style && Number.isFinite(r.rank));
  expect(placed.length > 40 && placed.every((r, i) => i === 0 || placed[i - 1].rank <= r.rank) && placed[0].rank <= 3, "rank should run from the best down");

  await header("Metric").click();                                                      // name: A to Z, by the browser's own collation
  const named = await page.locator(".metric-table tbody tr:not(.group-row)").evaluateAll((trs) => {
    const names = trs.map((tr) => tr.querySelector("td .row").firstChild.textContent.trim());
    return { names, sorted: [...names].sort((a, b) => a.localeCompare(b, "en", { sensitivity: "base", numeric: true })) };
  });
  expect(JSON.stringify(named.names) === JSON.stringify(named.sorted), "names should be in alphabetical order");

  await page.locator("label.switch", { hasText: "Group by kind" }).locator("input").check();       // the kinds come back and each is sorted inside itself
  expect((await groups()) >= 5 && (await header("Metric").getAttribute("aria-sort")) === "ascending", "grouped again, still sorted by name");
  const inGroups = await page.locator(".metric-table tbody").evaluate((body) => {
    const out = []; let current = null;
    for (const tr of body.querySelectorAll("tr")) {
      if (tr.classList.contains("group-row")) { current = []; out.push(current); } else if (current) current.push(tr.querySelector("td .row").firstChild.textContent.trim());
    }
    return out.map((names) => JSON.stringify(names) === JSON.stringify([...names].sort((a, b) => a.localeCompare(b, "en", { sensitivity: "base", numeric: true }))));
  });
  expect(inGroups.length >= 5 && inGroups.every(Boolean), "each kind should be sorted inside itself");

  await page.locator(".sort-note .link").click();                                      // clear: the table as it was
  await page.waitForFunction(() => !document.querySelector(".sort-note") && !document.querySelector(".metric-table thead th[aria-sort]"), null, { timeout: 5000 });
  const again = await table();
  expect((await groups()) >= 5 && JSON.stringify(again.map((r) => r.name)) === JSON.stringify(initial.map((r) => r.name)), "clearing the sort should restore the original order and the groups");
});
await check("match trend: a season with nothing stored says so instead of drawing nothing", async () => {
  await go("/player/100844?tab=trend&ts=2024");
  await page.waitForFunction(() => /Nothing to draw yet/.test(document.querySelector("main").innerText), null, { timeout: 15000 });
  expect((await page.locator("main select[aria-label='Season']").count()) === 1, "the season choice must stay, so there is a way back");
});
await check("shortlist: star, note, persist, remove", async () => {
  await go("/player/100844");
  const star = page.locator(".page-actions .star");
  if ((await star.getAttribute("aria-pressed")) === "true") await star.click();
  await star.click();
  await page.waitForFunction(() => document.querySelector(".page-actions .star")?.getAttribute("aria-pressed") === "true", null, { timeout: 5000 });
  await go("/shortlist");
  const note = page.getByLabel("Note on Luka Milović");
  await note.fill("e2e note");
  await page.waitForTimeout(900);
  await page.reload();
  await settled();
  expect((await page.getByLabel("Note on Luka Milović").inputValue()) === "e2e note", "note should persist");
  await page.getByLabel("Remove Luka Milović").first().click();
  await page.waitForTimeout(400);
  expect((await page.locator("main").innerText()).includes("Nobody yet") || (await page.getByLabel("Note on Luka Milović").count()) === 0, "player should be removed");
});

console.log("Compare, matches");
await check("team compare shows both teams, their style and the head to head", async () => {
  await go("/compare?mode=teams&a=Everton&b=Arsenal");
  expect((await page.locator(".pdot-row").count()) >= 6, "profile rows missing");
  const text = await bodyText();
  expect(text.includes("Head to head") && text.includes("Style compared"), "head to head or style comparison missing");
});
await check("matches: day-grouped cards with scorers, round navigation and flagged results", async () => {
  await go("/matches");
  expect((await page.locator(".day-title").count()) >= 2, "matches should be grouped by day");
  expect((await page.locator(".mc").count()) >= 8, "a matchweek of cards expected");
  expect((await page.locator(".mc .mc-scorer").count()) >= 1, "scorers should be on the cards");
  const stats = await page.locator(".mc .mc-stats").first().innerText();
  expect(/XG/i.test(stats) && /POSSESSION/i.test(stats) && /SHOTS/i.test(stats), "cards should show xG, possession and shots: " + stats.replace(/\n/g, " "));
  const before = await page.locator(".mc").first().innerText();
  await page.getByRole("button", { name: "Previous matchweek" }).click();
  await settled();
  expect((await page.locator(".mc").first().innerText()) !== before, "previous round should change the cards");
  await page.getByRole("button", { name: /Results that lied/ }).click();
  await settled();
  expect((await page.locator(".mc.flagged").count()) > 3, "flagged matches expected");
});
await check("matches: one team's season, its next games and then its results", async () => {
  await go("/matches");
  await page.locator("main select[aria-label='Team']").selectOption("Arsenal");
  await settled();
  expect(page.url().includes("team=Arsenal"), "the team should be in the address");
  expect((await page.locator(".round-head h2").innerText()) === "Arsenal", "the season is headed with the team's name");
  const cards = await page.locator(".mc").allInnerTexts();
  expect(cards.length >= 10 && cards.every((t) => t.includes("Arsenal")), "every card should be one of Arsenal's matches");
  expect((await page.locator(".day-title").allInnerTexts()).some((t) => t.startsWith("Results, latest first")), "its results should be listed");
  await page.getByRole("button", { name: /Results that lied/ }).click();
  await settled();
  expect((await page.locator(".mc").allInnerTexts()).every((t) => t.includes("Arsenal")), "the results that lied are Arsenal's only");
});
await check("match report: scoreboard with scorers, xG race, shot map and how the game was played", async () => {
  await go("/matches");
  await page.locator("a.mc").first().click();
  await settled();
  expect((await page.locator(".scoreboard").count()) === 1, "scoreboard missing");
  expect((await page.locator("svg[aria-label^='Cumulative xG']").count()) === 1, "xG race missing");
  // "The match in numbers" takes the place of "How the game was played" when the match's events arrive, a moment after the page: wait for it.
  // (Asking for the one and then the other could miss both, when the swap came between the two questions.)
  await page.waitForSelector(".numgroups");
  await page.getByRole("tab", { name: "Shots" }).click();
  await page.waitForSelector(".shotboard");
  expect((await page.locator(".shotmap svg circle.shot").count()) > 4, "shots missing");
});

console.log("Dictionary, guide, data");
await check("dictionary: search finds a metric and every section opens", async () => {
  await go("/dictionary");
  await page.getByPlaceholder(/Search \d+ metrics/).fill("tackle");
  await page.waitForTimeout(300);
  expect((await bodyText()).toLowerCase().includes("tackles per 90"), "searching should find tackles per 90");
  for (const tab of ["Raw data", "Events and qualifiers", "Profiles and lenses", "How to read the numbers", "Metrics"]) {
    await page.locator(".tabs button", { hasText: tab }).click();
    await settled();
    await noBug();
  }
  await page.locator(".tabs button", { hasText: "Profiles and lenses" }).click();
  await settled();
  expect((await bodyText()).includes("Poacher") && (await bodyText()).includes("Goal threats"), "tags and lenses should be explained");
});
await check("guide opens", async () => {
  await go("/guide");
  await noBug();
  expect((await page.locator("main .card").count()) >= 3, "guide cards missing");
});
await check("data page: sources, coverage and the folded parts are shown, nothing crashes while the demo fills in", async () => {
  await go("/data");
  await noBug();
  const text = await bodyText();
  expect(text.includes("Demo world"), "demo source tile missing");
  expect(text.includes("What is on this computer") && text.includes("Actions") && text.includes("Storage and tools"), "coverage or the folded parts missing");
  expect((await page.locator("main table.data tbody tr").count()) >= 1, "coverage table empty");
});

/** Watches the page for `ms`: in how many frames it was dimmed, showed the loading bar or an empty skeleton, and whether the note of a failed refresh was there. */
const watch = (ms) => page.evaluate((ms) => new Promise((done) => {
  const seen = { flicker: 0, notice: new Set() }, end = performance.now() + ms;
  const step = () => {
    seen.flicker += Number(document.querySelector("main .is-refetching, main .skeleton, .progress-line") !== null);
    seen.notice.add(document.querySelector("main").textContent.includes("Could not refresh"));
    if (performance.now() < end) requestAnimationFrame(step); else done({ ...seen, notice: [...seen.notice] });
  };
  step();
}), ms);
/** Watches for `ms`, and on until `enough()` (at most 45 s more): on a slow machine an answer can take longer than the pause between two looks. */
const watchUntil = async (ms, enough) => {
  const seen = await watch(ms), end = Date.now() + 45000;
  while (!enough() && Date.now() < end) {
    const more = await watch(1000);
    seen.flicker += more.flicker;
    seen.notice = [...new Set([...seen.notice, ...more.notice])];
  }
  return seen;
};
/** Runs `fn` with every answer to `url` `late` ms late, passed through `reply` (route) => ...; counts the requests. */
const slowly = async (url, reply, fn, late = 700) => {
  const asked = { n: 0 };
  const handler = async (route) => { asked.n += 1; await new Promise((r) => setTimeout(r, late)); await reply(route).catch(() => {}); };
  await page.route(url, handler);
  try { await fn(asked); } finally { await page.unroute(url, handler); }
};
await check("data page: stays still while it looks for news by itself, also when the app does not answer", async () => {
  await go("/data");
  let answer = true;
  await slowly("**/api/data/status*", (route) => (answer ? route.continue() : route.abort()), async (asked) => {
    const calm = await watchUntil(9500, () => asked.n >= 2);
    expect(asked.n >= 2, `it should have looked for news at least twice, not ${asked.n} times`);
    expect(calm.flicker === 0, `the page flickered in ${calm.flicker} frames`);
    answer = false;
    await page.getByText("Could not refresh").waitFor({ timeout: 15000 });
    const down = await watch(9500);
    expect(down.flicker === 0 && down.notice.length === 1, "the note that the app does not answer came and went");
  });
});
await check("data page: opens also when an answer takes longer than the pause between two looks", async () => {
  await go("/guide");
  await page.reload();
  await settled();
  await slowly("**/api/data/status*", (route) => route.continue(), async (asked) => {
    await page.goto(`${base}/#/data`);
    await page.getByText("What is on this computer").first().waitFor({ timeout: 20000 });
    expect(asked.n === 1, `it asked ${asked.n} times before the first answer was there`);
  }, 5000);
});
await check("scout: stays still while ages are looked up in the background", async () => {
  const busy = async (route) => {
    const res = await route.fetch(), body = await res.json();
    body.enrichment = { ...body.enrichment, ages: { ...body.enrichment?.ages, running: true }, roles: { running: false }, rosters: { running: false } };
    await route.fulfill({ response: res, json: body });
  };
  await slowly("**/api/players?*", busy, async (asked) => {
    await page.goto(`${base}/#/guide`);
    await page.reload();                                            // nothing remembered from an earlier visit: the answer below is the first
    await go("/scout");
    await page.locator("main table tbody tr").first().waitFor({ timeout: 30000 });
    await page.waitForFunction(() => !document.querySelector("main .is-refetching, .progress-line"), null, { timeout: 15000 });
    const before = asked.n, calm = await watchUntil(8000, () => asked.n > before);
    expect(asked.n > before, "it should have asked again by itself");
    expect(calm.flicker === 0, `the page flickered in ${calm.flicker} frames`);
  });
});

console.log("Scope and theme");
await check("changing the season reloads the briefing for a finished year", async () => {
  await go("/");
  const season = page.locator('select[aria-label="Season"]');
  await season.selectOption("2025");
  await page.waitForFunction(() => document.querySelector(".page-sub")?.textContent.includes("won the 2025/26 title"), null, { timeout: 30000 });
  await season.selectOption("auto");
  await settled();
});
await check("theme toggle cycles light, dark and system", async () => {
  await go("/");
  const btn = page.locator(".topbar button[title^='Theme']");
  const seen = new Set();
  const current = () => page.evaluate(() => document.documentElement.dataset.theme || "system");
  for (let i = 0; i < 3; i++) {
    const before = await current();
    await btn.click();
    await page.waitForFunction((b) => (document.documentElement.dataset.theme || "system") !== b, before, { timeout: 5000 });
    seen.add(await current());
  }
  expect(seen.has("light") && seen.has("dark") && seen.has("system"), "themes seen: " + [...seen].join(","));
});

console.log("Accessibility basics");
const AUDIT = () => {
  const name = (el) => (el.getAttribute("aria-label") || el.getAttribute("aria-labelledby") || el.innerText || el.textContent || el.title || "").trim();
  const bad = [];
  for (const b of document.querySelectorAll("button, [role=button]")) if (!name(b)) bad.push(`a button with no name (${b.className})`);
  for (const i of document.querySelectorAll("input, select, textarea")) {
    const lab = i.id && document.querySelector(`label[for="${i.id}"]`);
    if (!(i.getAttribute("aria-label") || i.getAttribute("aria-labelledby") || lab || i.closest("label") || i.title)) bad.push(`a ${i.type || i.tagName} with no label (${i.placeholder || i.className})`);
  }
  for (const a of document.querySelectorAll("a")) if (!name(a)) bad.push(`a link with no text (${a.getAttribute("href")})`);
  for (const s of document.querySelectorAll("svg[role=img]")) if (!(s.getAttribute("aria-label") || s.querySelector("title"))) bad.push("a chart with no description");
  const ids = new Set();
  for (const e of document.querySelectorAll("[id]")) { if (ids.has(e.id)) bad.push(`a repeated id (${e.id})`); ids.add(e.id); }
  const levels = [...document.querySelectorAll("h1,h2,h3,h4")].map((h) => Number(h.tagName[1]));
  for (let i = 1; i < levels.length; i++) if (levels[i] - levels[i - 1] > 1) bad.push(`a heading level skipped (h${levels[i - 1]} to h${levels[i]})`);
  if (document.querySelectorAll("h1").length !== 1) bad.push("the page should have exactly one h1");
  return bad;
};
for (const route of ["/", "/league", "/league?view=expected", "/matches", "/matches?team=Arsenal&view=flagged", "/scout", "/teams", "/team/Arsenal", "/team/Arsenal?tab=players", "/team/Arsenal?tab=maps", "/player/100844", "/player/100844?tab=trend", "/compare?mode=teams&a=Everton&b=Arsenal", "/dictionary", "/guide", "/data", "/shortlist"]) {
  await check(`controls are labelled and headings are in order: ${route}`, async () => {
    await go(route);
    const bad = await page.evaluate(AUDIT);
    expect(bad.length === 0, bad.slice(0, 4).join("; "));
  });
}

console.log("Phone layout");
await fresh({ width: 390, height: 844 });
for (const route of ["/", "/league", "/matches", "/matches?team=Everton", "/scout", "/scout?view=map", "/teams", "/team/Everton", "/team/Everton?tab=players", "/team/Everton?tab=maps", "/player/100844", "/player/100844?tab=trend", "/match/10260292", "/dictionary", "/data", "/shortlist"]) {
  await check(`no horizontal scroll at 390px: ${route}`, async () => {
    await go(route);
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(over <= 1, `page overflows by ${over}px`);
    expect((await page.locator(".rail").isVisible()), "bottom navigation missing");
  });
}

await browser.close();
const failed = results.filter((r) => !r.ok);
console.log(`\n${results.length - failed.length}/${results.length} checks passed`);
process.exit(failed.length ? 1 : 0);
