# Player "What his actions led to": clarity, match-by-match tab and league baselines

Date: 2026-12-31
Status: approved design, ready for implementation plan

## 1. Intent

The Profile card **"What his actions led to"** currently shows numbers such as `24 of 125 · 19% · 43 lost soon` and
`18% of his 164 progressive passes and carries…`. In review the owner read `19%` as "only 19% were successful" and
`43 lost soon` as unclear. The card is describing what followed each action, not an action success rate.

The owner asked for three things, keeping the existing card on the Profile:

1. **Make every number self-explanatory** in the existing card — what is the total, what "came to a shot" means, what
   "lost within three actions" means, and what the remaining actions are.
2. **A new tab on the player page** ("Actions led to") that expands this **match by match** at player level and adds
   other impact metrics that show how the player helped the team, so the numbers are not read as baseless face value.
   Everything is attributed to **what the player did and what followed**; team-context numbers are secondary and
   clearly labelled as context.
3. **Reference baselines**: best in the league and comparison with other players. Because raw shares on small samples
   are misleading, comparisons must use honest qualification (event-minute pool + minimum attempts), show volumes
   beside leaders, and separate role peers from the whole league.

A separate question — replacing Understat xG with WhoScored xG while Understat is down — was researched and decided:
**keep Understat as the sole xG source**. WhoScored's match documents contain no xG, and WhoScored's xG only exists
as a private, Cloudflare-protected **season statistics table** (Opta model) with no match-level, player-match or
per-shot xG. It cannot restore match pages, shot maps, finishing luck, xG race/deserved points, xA, xGChain or
xGBuildup. Mixing it into Understat-defined metrics or percentile pools would be apples-to-oranges; xG stays blank
where no stored Understat shot xG exists, never zero.

## 2. Decisions taken in brainstorming

- **Baselines appear inline and in full**: compact typical/best references beside each Profile bar, plus a full
  "Compared with the league" section in the new tab (reference strips + league leaders table).
- **Full impact set** in the new tab: outcome counters plus shots and xG the moves came to, his share of his side's
  shots and known xG from moves he was part of, and moves lost/broken per 90.
- **xG source**: Understat only. No WhoScored season-table xG fetch, no fallback layer. Document the limitation.
- **Existing Profile card stays**, same title; the new tab is called **"Actions led to"** (`?tab=outcomes`).
- **No stored counter changes**: no gold/silver version bump, no new data layer, no network calls. Everything is
  derived offline from stored `ws_gold`/`ws_silver` and stored Understat match pages.

## 3. WhoScored coverage audit (context for scope)

The raw match-centre document is stored untouched in `ws_raw` for all 873 stored matches (~1.36M events). All 39 event
types and all 114 qualifier names in those documents are known to `app.events.schema`; every `ws_silver` document has
`unknown: []`. So no event type or qualifier is being silently dropped at parse time.

Gaps are only in what downstream code uses; all remain recoverable offline from `ws_raw` without refetching:

- **In silver but unused by counters/analytics**: 49 qualifier flags (notably `LayOff` 15,010; `IntentionalAssist`
  22,035; `Volley` 2,681; `LastMan` 1,304; `OneOnOne` 427; `BlockedCross` 2,421; `SixYardBlock` 850;
  `GoalDisallowed` 235; `Obstruction` 30; goalkeeper save technique flags; shot placement flags), and event types
  `CornerAwarded` (17,352), `ChanceMissed` (60), `ShieldBallOpp` (1,216), `GoodSkill` (179), `OffsidePass` (3,055).
  `ShotAssist` (16,247) nearly duplicates `KeyPass`.
- **In raw, not parsed into silver**: event `text` (~20 events/match), `satisfiedEventsTypes`/`satisfiers` (opt
  metadata), team/player pre-aggregated stat tables (38 + 42 keys, minute-indexed; most are derivable from events but
  e.g. throw-in accuracy and corner accuracy have no equivalent yet), `incidentEvents`, `shotZones`, `commonEvents`
  (empty), `pkScore`, some period/formation/substitution metadata.
- **Not in match documents at all**: match/player-match/shot xG, and WhoScored season tables (private feed).

These are recorded as future opportunities at the end of this spec; they are **out of scope** for this change.

## 4. Definitions

### 4.1 Outcome kinds

One shared definition list, used by the Profile card, the new tab and the baselines (consolidating today's
`OUTCOMES` in `app/analytics/player_detail.py`). Minimum attempts come from the existing metric declarations in
`app/metrics/player.py` (`min_den`), not duplicated constants.

| Kind | Total counter | Came-to-a-shot counter | Lost-soon counter | Metric key | Min attempts | Estimate |
|---|---|---|---:|---|---:|---|
| Progressive passes | `prog` | `prog_shot` | `prog_lost` | `progpass_shot_pct` | 15 | no |
| Progressive carries | `carry_prog` | `carry_prog_shot` | `carry_prog_lost` | `carryprog_shot_pct` | 15 | yes |
| Take-ons won | `takeons_won` | `takeons_won_shot` | `takeons_won_lost` | `takeon_shot_pct` | 8 | no |
| Crosses | `crosses` | `crosses_shot` | — | `cross_shot_pct` | 10 | no |
| Final-third entries | `f3_entry` | `f3_entry_shot` | — | `f3entry_shot_pct` | 15 | yes |
| Moves he was part of | `mv_in` | `mv_shot_in` | — (`mv_lost` & `mv_broken` are separate move endpoints) | `move_shot_pct` | 50 | no |
| Progressive passes + carries | `prog + carry_prog` | `prog_shot + carry_prog_shot` | `prog_lost + carry_prog_lost` | `progact_shot_pct` | 20 | carries estimated |

For each action kind with `n > 0`:

- `shot` = actions in a move that came to a shot: the move ended in a shot, or won a corner, free kick or penalty and
  that set piece was the side's next move and came to a shot (`possessions.led_to_shot`; already counted in gold).
- `lost` = actions followed by his side losing the ball within the next three actions of the move
  (`possessions.lost_soon`; already counted in gold). Only for the three kinds that have the counter. Not his fault
  necessarily — the side's loss.
- `other` = `n − shot − lost` when `lost` is counted, else `n − shot`.
- `shot` and `lost` are disjoint by construction. Shares are `shot / n`, `lost / n`, `other / n` (percentages rounded to
  whole numbers in the UI).
- A kind with `n = 0` is omitted from bars/baselines (same as the card today).
- A kind with `n < 5` is drawn faded / marked "too few to read shares" (existing `OutcomeBars` rule).

Moves: `mv_in` moves he took part in; `mv_shot_in` of those came to a shot; `mv_lost` moves that ended with him losing
the ball; `mv_broken` opponents' moves he ended. Per-90 rates use event minutes (`events.minutes`, existing behaviour).

xG: Understat shot xG stored on Understat match pages only, matched to WhoScored shot events by the existing
`match_centre.shot_xg`/`workbench.pages.mapdata.xg_reader`; sums carry `known` counts (`known for N of M`). Never zero
filled; blank where no stored Understat xG exists.

### 4.2 Impact metrics (new tab)

For each match with event data, and summed for the scope:

- **Shots the moves he was part of came to** — unique shot events (`movestats.player_moves["shots"]`; one shot counted
  once even if the move won a corner and the corner came to the same shot) and their Understat xG (`shot_xg`,
  `shot_xg_known`).
- **Team context** (clearly labelled): his side's shots from its moves (`movestats.team_moves["shots"]`), his side's
  known xG (`shot_xg`, `shot_xg_known`); **share of his side's shots** = his unique shots ÷ his side's shots when the
  side had shots; **share of his side's known xG** = his known xG ÷ his side's known xG when positive, displayed with the
  known-count caveat (`known for N of M`). If no xG is known for him or the side, the xG share is `–`, never 0.
- **Moves he was part of** (`mv_in`), **moves → shot** (`mv_shot_in`), **moves he lost** (`mv_lost`), **opponents' moves
  he ended** (`mv_broken`) from gold counters; per 90 over event minutes.
- All per-match rows reconcile with season totals. The summary outcome numbers match the Profile card because both use
  the same builder over the same `ev_c`/gold counters; per-match event rows sum to the same totals (tested).

### 4.3 Baseline qualification

- Source: the existing scout dataset (`ds.rows`) for the same league and the same selected seasons (page span). Player
  totals may be merged across those seasons as the dataset already does.
- Qualified = row has `ev_c` (event data) **and** `ev_in_pool` true (event-minute pool used by every event percentile)
  **and** the kind's denominator `>= min_den` from the table above (combined uses `progact_shot_pct` min 20).
- Goalkeepers are naturally excluded (the end-product metrics do not apply to them).
- **Role pool** = qualified players with the same group as him (ATT/MID/DEF); **League pool** = all qualified outfield
  players in the selected league/seasons.
- Role and league pools are evaluated separately: if a pool has fewer than **8** qualified players, that pool's
  typical/best is `null` ("not enough qualified players") while the other pool may still be shown; his existing
  percentile needs its own role pool and is `null` when unavailable.
- **Shot share baselines** (higher is better): `n`, 25th/50th/75th percentiles (linear interpolation like
  `player_trend.role_reference`), **best** = highest raw share among qualified players, with `id, name, team, group,
  n, shot` (deterministic tie-break: share, then name, then id).
- **Lost-soon baselines** (lower is better), only for progressive passes, carries, take-ons won, combined: same
  structure, **best** = lowest raw lost share; `n`, `lost` in the volume.
- His existing role percentile (`full_pct[metric_key]`, shrunk estimate) is reused; his raw rank among qualified league
  players is computed for the leaderboard placement. If he is not qualified (below event pool or minimum attempts), he
  has no rank/percentile there and the UI says so while still showing his raw numbers.
- **League leaders**: top 10 qualified league players sorted by raw share (highest for shot; lowest for lost; tie-break
  share → name → id), with `rank`, `id`, `name`, `team`, `group`, `n`, `shot`/`lost`, `value`, `is_player`. Raw ordering
  is shown with minimum attempts and volumes beside every name; the percentile elsewhere uses the shrunk estimate.

## 5. Profile card changes

Card title stays **"What his actions led to"**. Keep the split bars, explicit breakdown lines, sidebar and baselines.

- **Subtitle**: "What happened after each kind of action in N matches with event data: came to a shot (the move ended in
  a shot, or won a corner, free kick or penalty that did), lost within 3 actions (his side lost the ball within three
  more actions), or neither."
- **Legend**: solid `came to a shot`; dark `lost within 3 actions` (only where counted); hatched `neither` (for kinds
  without a lost counter, `did not come to a shot`).
- **Each row** shows the explicit breakdown (e.g.):
  - Progressive passes: `125 total — 24 came to a shot (19%) · 43 lost within 3 actions (34%) · 58 neither (46%)`
  - Progressive carries (estimate): `39 total — 5 came to a shot (13%) · 11 lost within 3 actions (28%) · 23 neither (59%)`
  - Take-ons won: `3 total — 0 came to a shot · 2 lost within 3 actions · 1 neither` (faded, "too few to read shares")
  - Crosses: `5 total — 1 came to a shot (20%) · 4 did not (80%)`
  - Final-third entries (estimate): `90 total — 13 came to a shot (14%) · 77 did not (86%)`
  - The existing right-hand percentile (`55th pct`) stays; its tooltip says "higher than X% of role peers with enough
    event data".
- **Combined lead** rewritten: `Of 164 progressive passes and carries: 29 (18%) were in a move that came to a shot ·
  54 (33%) were followed by his side losing the ball within three more actions · 81 (49%) were in moves that did
  neither.` Keep the existing `n >= 20` guard: the sentence is shown only when there are at least 20 combined progressive
  actions (the bars already mark small samples).
- **Visible note**: "Came to a shot is what the move did next, not a pass success rate — progressive passes are
  completed by definition, and the next player can still waste the move. Lost within three actions describes his side,
  not necessarily his error. Carries are estimated from the order of events."
- **Sidebar**: `Moves he was part of: 438 — 63 came to a shot (14%, 60th pct)`; `Moves that ended with him losing the
  ball: 67 · 8.1 per 90 of event minutes`; `Opponents' moves he ended: 121 · 14.6 per 90 of event minutes`; existing
  percentiles for moves-lost and moves-ended where the registry provides them (lower is better is flipped by the
  registry; tooltip explains).
- **Inline baselines** under each row: `Typical midfielder 16% · Best in league 44% (Name)`; tooltip gives role best,
  league leader's team and volume (`22 of 50 progressive passes`), and qualification (`min. 15 progressive passes`).
  Moves row gets its `move_shot_pct` baseline; unavailable pool → "not enough qualified players".
- **Card action link**: "Match by match and league comparison →" opens `?tab=outcomes` on the player page.

## 6. New tab: "Actions led to" (`?tab=outcomes`)

Registered in the player tabs (valid tab list and tab buttons). Uses the player page's selected seasons (`d.scope.seasons`,
i.e. the span selector), so totals reconcile with the Profile card. Fetches `/api/player/{id}/outcomes` only when
opened; local pickers live in the URL (`ok` for action kind, `oc` for comparison outcome).

1. **Summary card** — the shared `OutcomeCard` (same wording, breakdown and baselines as the Profile card) plus a
   coverage line: `Event data covers X of his Y appearances with a stored match page (Z without event data are shown as
   "no event data").`
2. **Match by match — what his actions led to** — kind picker: progressive passes, progressive carries, take-ons won,
   crosses, final-third entries, combined progressive passes + carries. Sortable `DataTable`, one row per match:
   Date, Opponent (home/away), Result, Min, Total, Came to a shot, Share, Lost within 3 actions (where counted),
   Neither, Match report link. Played matches without event data are listed with `no event data` in the measure cells,
   excluded from totals (never zero). Season totals in the table footer. Shares from fewer than 5 actions in one match
   are visibly faded with a title. For crosses/F3 entries the lost column is absent / "—".
3. **His impact on each match** — headline tiles (season scope): shots the moves he was part of came to; their xG (with
   known count); share of his side's shots (context); moves lost / moves ended per 90. Sortable banded table per match:
   - Match info: Date, Opponent, Result, Min.
   - Moves he was part of: `Moves`, `Moves → shot`, `Shots (unique)`, `xG` (`known for N of M`, blank/`no xG yet` when
     none).
   - Team context: `Share of his side's shots`, `Share of his side's known xG` (with known-count title; `–` if not
     computable).
   - `Moves he lost`, `Opponents' moves he ended`, match report link.
   Rows without event data shown muted with `no event data`. Season totals reconcile with the tiles.
4. **Where he stands among the league** — `Came to a shot` / `Lost within 3 actions` toggle (`oc`), one row per
   qualifying kind (shot view includes the moves row; lost view has only prog passes, carries, combined, take-ons won):
   - label, his volume/share, percentile among role peers (or "not ranked: below the event pool / minimum attempts");
   - **reference strip**: 0-to-axis scale, shaded middle-half band (p25–p75), median tick, `Him` marker, `Best` marker
     labelled with the leader's name and share; accessible text/aria-label; axis max scales to the largest of his
     share / league best / p75 (rounded to a readable step);
   - baseline sentence: `Midfielders: typical 16% · best 38% (Name, 23 of 60) · League: typical 14% · best 44% (Name,
     22 of 50) · 286 qualified (min. 15)`; "not enough qualified players" when pools are too small.
5. **League leaders** — kind picker + outcome toggle (lost only for kinds that have it); sortable table of the top 10
   qualified league players: Rank, Player (link to profile with league/season), Team, Role, Share, Volume
   (`24 of 125`). Current player's row highlighted when in the top 10, otherwise a separated `His place` row shows his
   raw rank among qualified players, share and volume; if he is not qualified, say so. Note under the table: "Ranked by
   raw share among qualified players (event pool + minimum attempts shown); percentiles elsewhere use the shrunk
   estimate so small samples do not top the list."

Empty/error states: if he has no event data for the scope, or could not be matched safely to event data, show a clear
reason and an "Open the Data page" link — never empty charts. Loading skeleton mirrors Match trend/Maps.

## 7. API and backend

### 7.1 New analytics module `app/analytics/player_outcomes.py`

Pure functions (no I/O):

- Shared outcome kind definitions (total/shot/lost counters, label, metric key, estimate flag, lost metric key where
  declared) and kind groups: action kinds, moves, combined progressive.
- `outcome_breakdown(counts)` → `{items: [{key, label, estimate, n, shot, lost, other, shot_pct, lost_pct, other_pct,
  pct}], combined: {key, label, n, shot, lost, other, shot_pct, lost_pct, other_pct, pct}, moves: {n, shot, lost,
  broken, shot_pct, lost_pct, broken_pct, pct, lost_pctile, broken_pctile}}` used by `player_detail.outcomes` and the
  new endpoint. `items` keeps the existing move item (`key: "move_shot_pct"`) for compatibility; `lost`/`other`/shares
  are added; `pct` is `full_pct.get(metric_key)` (and `full_pct.get("movelost90"/"movebroken90")` for the move
  percentiles).
- `build_match_outcomes(player_id, ls, pages, *, event_of)` → match rows for one league season plus the scope totals:
  uses `player_trend.his_matches` for appearances (called with `fill.pages` so WhoScored-rebuilt match pages count for
  appearances/minutes/results), where `event_of(fixture_id)` is the workbench's per-match callback returning either
  `None` (no event data) or `{counters, impact}` (gold player counters + the movestats/xG/team-share values). Rows with
  no event data are kept with `events: false`; missing match pages are gaps not zeros; multi-season scopes call it per
  season and concatenate. Scope totals come from `outcome_breakdown` over the aggregated scope counters and are tested
  equal to the sum of the per-match event rows.
- `outcome_baselines(rows, group, player_id, *, minimum_peers=8)` → per-kind baseline data (shot and lost) and top-10
  leaders, as described in §4.3. Deterministic, rounding consistent with existing JSON cleaning.
- `outcome_impact` assembly helper for shots/xG/team share math (including known-count handling).

### 7.2 Workbench `PlayerPage.outcomes(...)` and API

- `PlayerPage.outcomes(player_id, league, season, seasons=None)` resolves code/seasons like `page()`, loads
  `wb.datasets.players([(code, s) for s in want])` for the dataset rows/baselines and `wb.fill.cached`/`wb.seasons.full`
  seasons, current Understat id via `wb.fill.current_id`, and computes in `wb.memo(("player-outcomes", code,
  tuple(want), player_id), version, compute)`:
  - version tokens: seasons/league versions per `(code, s)`, `events.version(code, s)` per season (includes manual
    links), matchbook epoch, and the same dataset version ingredients used by `datasets.players` (running included as
    in that dataset so baselines invalidate when the dataset does);
  - `compute()` (worker thread) builds per match: gold player counters via `events.gold`; if gold/silver available,
    `movestats.player_moves` + `movestats.team_moves` on `events.silver`, with `xg_reader(info, wb.matchbook.pages(ls))`
    (Understat match pages only); team name from the silver/gold player's side;
  - returns `scope` (league, league_name, seasons, labels, note, coverage), `player` (id, name, team, group,
    group_label, pool_n, events minutes/matches/in_pool), `summary`, `matches`, `baselines`, `coverage`.
  - `available: false` with `reason` when he has no event data in the scope or cannot be matched to the event data
    (e.g. unlinked); no exception for the empty case.
- API route `GET /api/player/{player_id}/outcomes` with `league`, `season`, `seasons` (same parsing as
  `/api/player/{player_id}`), returning `ok(...)`.
- `PlayerPage.page()` attaches compact baselines to `detail["outcomes"]` computed from `ds.rows` (already loaded), used
  by the Profile card inline references. No change to stored counters or versions.

## 8. Frontend files

- `src/app/web/js/lib/outcomes.js` (new): pure helpers — breakdown pieces/sentences, combined progressive summary,
  percent formatting, reference-strip scale and positions, baseline/leader labels. Unit tested.
- `src/app/web/js/charts/bars.js`: `OutcomeBars` gains an opt-in `detailed` mode (rows with `lost`/`other`, explicit
  breakdown line, optional baseline slot) while default rendering stays unchanged for Match centre, Team moves and
  PlayerMoves.
- `src/app/web/js/ui/outcomes.js` (new): shared `OutcomeCard` (Profile + tab summary) with legend, detailed rows,
  sidebar, note, coverage and action link; `ReferenceStrip` component.
- `src/app/web/js/pages/player-outcomes.js` (new): the "Actions led to" tab (summary, match table, impact tiles/table,
  comparison card, leaders card; URL params `ok`, `oc`; loading/empty/error states).
- `src/app/web/js/pages/player.js`: register tab (valid list + tabs button), render `PlayerOutcomes`, Profile card uses
  shared `OutcomeCard` with baselines and the "Match by match and league comparison →" action.
- CSS in `components.css` / `pages.css` for detailed breakdown lines, baselines, reference strip, faded small-sample
  shares, banded impact table; phone layout (stack strips/rows, tables scroll as elsewhere).

## 9. Tests and verification

- **Python** — new `tests/test_player_outcomes.py`:
  - breakdown math: kinds with lost counter vs without, `other`, shares, combined progressive line, omitted zero kinds,
    `player_detail.outcomes` compatibility;
  - per-match builder: synthetic fixtures/pages/event callbacks; missing event rows excluded from sums; totals equal
    scope `outcome_breakdown` / `ev_c`; match page missing ≠ zero; impact shots/xG known counts; team share edges
    (no team shots, unknown xG → None, not 0); multi-season aggregation;
  - baselines: `ev_in_pool`/`ev_c`/`min_den` qualification, role vs league medians/quantiles/best, lost direction,
    tie-breaking, top-10 leaders, `is_player`, not qualified player, fewer than 8 peers → null;
  - endpoint/API test with event data stored (demo feed or synthetic store) checking payload shape, reconciliation and
    `available: false` reason.
- **JS** — new `tests/js/outcomes.test.mjs` for helpers (breakdown sentences, scale/positions, labels/edge values);
  existing `tests/js/modules.test.mjs` covers imports/syntax.
- **e2e** — add checks in `tools/e2e.mjs`: Profile card shows explicit breakdown and baselines; card link opens the new
  tab; summary reconciles with Profile; match-by-match table and kind switch; impact table and xG known label;
  comparison strips with named leader; leaders table with `His place`/highlight; empty event-data state.
- **Run**: `uv run pytest`, `ruff`, `mypy`, `node --test`, `node --expose-internals --test tests/js/`, e2e with
  Playwright if available; visual check (light/dark/phone) on demo or a copy of real data.
- **Review**: GPT-6.3 Astra high as independent reviewer of the spec/plan and of the implementation diff.

## 10. Docs

- `docs/features.md`: player page bullet + new "Actions led to" tab; update the "Volume against end product" paragraph
  with the explicit breakdown, baselines and new tab.
- `docs/architecture.md`: new `analytics/player_outcomes.py` / `/api/player/{id}/outcomes` in the "From dataset to
  screen" section.
- `docs/data.md`: outcome breakdown definitions (came to a shot, lost soon, neither), baseline qualification/minimum
  attempts/role-vs-league rule, and a note that WhoScored match documents contain no xG (only season tables exist in a
  private feed and are not used; Understat remains the xG source, blank where missing).
- `src/app/web/js/pages/guide.js`: update the split-bar explanation (three-part legend, baselines, new tab).

## 11. Edge cases

- No event data for the player, or player unlinked: tab shows reason + Data link; Profile card remains hidden as today;
  endpoint returns `available: false` with reason.
- Played matches without event data: listed as `no event data`, excluded from totals/shares, never zero; coverage line
  states how many.
- No stored Understat xG for some/all shots: sums with `known for N of M`; no xG → blank/`no xG yet`; xG share `–` when
  not computable.
- Player below event pool or minimum attempts: raw numbers still shown; no percentile/rank; "below the minimum" note.
- Pool smaller than 8 qualified players: baseline `null` → "not enough qualified players".
- Multi-season scope: match table includes Season; baselines use merged dataset rows over the selected seasons; labels
  state the seasons.
- Small per-match samples: shares faded/marked too few; counts still shown.
- Percentile/leaderboards must be deterministic under ties and consistent with existing shrunk percentiles.
- No writes, no network; memo invalidates when new matches/gold/silver versions, manual links, match pages or datasets
  change.

## 12. Out of scope / future opportunities

- WhoScored season-only Opta xG tables and any xG fallback layer (decided against).
- Using the currently unused WhoScored data found in the audit (`CornerAwarded` corners won, `LayOff`, `Volley`,
  `LastMan`, `OneOnOne`, goalkeeper save technique flags, throw-in/corner accuracy from raw aggregate stats,
  `ChanceMissed`, event `text`); all remain recoverable offline from `ws_raw`.
- Match page changes, other pages' outcome cards, new stored counters or data fetching.
