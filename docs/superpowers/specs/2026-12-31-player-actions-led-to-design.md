# Player "What his actions led to": clarity, match-by-match tab and league baselines

Date: 2026-12-31
Status: approved design, revised after independent review (GPT-6.3 Astra), ready for implementation plan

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
- **No stored counter changes**: no gold/silver version bump, no new data layer, no new stored fields. Everything is
  derived offline from stored `ws_gold`/`ws_silver` and stored Understat match pages. The endpoint reads data through
  the same workbench path the Profile and Match trend use (which may refresh a stale league or rebuild an out-of-date
  silver/gold layer from stored raw under the app's existing rules; offline mode never fetches).

## 3. WhoScored coverage audit (context for scope)

The raw match-centre document is stored untouched in `ws_raw` for all 873 stored matches (~1.36M events). All 39 event
types and all 114 qualifier names in those documents are known to `app.events.schema`; every `ws_silver` document has
`unknown: []`. So no event type or qualifier is being silently dropped at parse time.

Gaps are only in what downstream code uses; all remain recoverable offline from `ws_raw` without refetching:

- **In silver but unused by counters/analytics**: 49 qualifier flags (notably `LayOff` 15,010; `IntentionalAssist`
  22,035; `Volley` 2,681; `LastMan` 1,304; `OneOnOne` 427; `BlockedCross` 2,421; `SixYardBlock` 850;
  `GoalDisallowed` 235; `Obstruction` 30; goalkeeper save technique flags; shot placement flags), and event types
  `CornerAwarded` (17,352), `ChanceMissed` (60), `ShieldBallOpp` (1,216) — `BallTouch`, `GoodSkill` and `OffsidePass`
  are read by the moves builder (`events/possessions.py`). `ShotAssist` (16,247) nearly duplicates `KeyPass`.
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
| Crosses (attempts) | `crosses` | `crosses_shot` | — | `cross_shot_pct` | 10 | no |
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
- A kind with `n = 0` is omitted from the Profile bars (same as the card today). The "Compared with the league"
  comparison rows still list every defined kind for the selected view (all seven in the shot view, four in the lost
  view), showing `–` / "no {unit} yet" for a kind he has none of, so every baseline stays visible.
- A kind with `n < 5` is drawn faded / marked "too few to read shares" (existing `OutcomeBars` rule).

Moves: `mv_in` moves he took part in; `mv_shot_in` of those came to a shot; `mv_lost` moves that ended with him losing
the ball; `mv_broken` opponents' moves he ended. `mv_lost` and `mv_broken` are not a split of `mv_in`: there is no
"lost share" or "broken share" of his moves. Per-90 rates use event minutes (`events.minutes`, the rounded dataset
minutes, matching the Profile card).

Shares are fractions in 0–1 (`shot_share`, `lost_share`, `other_share`), as every registry share value is; percentiles
(`pct`, `lost_pctile`, `broken_pctile`) are 0–100 from `full_pct`.

Percentiles exist in the registry only for the shot-share metrics and for two move rates (`move_shot_pct`,
`movelost90`, `movebroken90`) plus the combined lost share (`progact_lost_pct`). Individual lost shares for progressive
passes, carries and take-ons have no registered percentile; their lost baselines (typical, middle half, best, rank,
leaders) still use the same raw-share calculation, with no percentile shown.

xG: Understat shot xG stored on Understat match pages only, matched to WhoScored shot events by the existing
`match_centre.shot_xg`/`workbench.pages.mapdata.xg_reader`; sums carry `known` counts (`known for N of M`). Never zero
filled: when `known == 0` the xG is `null` (the existing `movestats` reports `0.0` with `known == 0`). Per-match xG
totals are the existing `movestats` values rounded to 2 decimals; scope totals sum those values and shares are computed
from the summed values, never as an average of per-match shares.

### 4.2 Impact metrics (new tab)

For each match with event data, and summed for the scope:

- **Shots the moves he was part of came to** — unique shot events (`movestats.player_moves["shots"]`; one shot counted
  once even if the move won a corner and the corner came to the same shot) and their Understat xG (`shot_xg`,
  `shot_xg_known`). `mv_shot_in` counts moves; `shots` counts the shots those moves came to, once. The UI says so.
- **Team context** (clearly labelled as the whole match, including minutes he was off the pitch): his side's shots from
  its moves (`movestats.team_moves["shots"]`), his side's known xG (`shot_xg`, `shot_xg_known`); **share of his side's
  shots** = his unique shots ÷ his side's shots when the side had shots; **share of his side's known xG** = his known xG
  ÷ his side's known xG when the side's known xG is positive and his known count is positive, displayed with the
  known-count caveat on both sides (`known for N of M`). If no xG is known for him or the side, the xG share is `–`,
  never 0.
- **Moves he was part of** (`mv_in`), **moves → shot** (`mv_shot_in`), **moves he lost** (`mv_lost`), **opponents' moves
  he ended** (`mv_broken`) from gold counters; per 90 over event minutes.
- All per-match rows reconcile with season totals. The event rows are built from the same WhoScored match log that
  feeds `ev_c` (§7.1), so the sum of the per-match outcome counters equals the Profile's `ev_c` counters; summary
  outcome numbers match the Profile card because both use `outcome_breakdown` over the same `ev_c`/`full_pct`; per-match
  event rows sum to the same totals (tested).

### 4.3 Baseline qualification

- Source: the existing scout dataset (`ds.rows`) for the same league and the same selected seasons (page span). Player
  totals may be merged across those seasons as the dataset already does.
- Qualified = row has `ev_c` (event data) **and** `ev_in_pool` true (event-minute pool used by every event percentile)
  **and** the metric applies to his role (`analytics.players.applies(metric, group)`; this excludes goalkeepers) **and**
  the kind's denominator `>= min_den` from the table above (combined uses `progact_shot_pct` min 20; lost views use
  the same kind's minimum attempts as their shot view).
- **Role pool** = qualified players with the same group as him (ATT/MID/DEF); **League pool** = all qualified players
  in the selected league/seasons in the scout dataset (rows are already merged over the selected seasons).
- Role and league pools are evaluated separately, each needing at least **8** qualified players:
  - A pool under 8 makes its typical/median/band/best `null` ("not enough qualified players") while the other pool may
    still be shown.
  - The league pool under 8 also makes raw rank, leaders and his place `null`; the role pool under 8 makes his
    percentile `null`.
  - The dataset's own `full_pct` is computed over a different mask (not gated by `ev_in_pool` or the eight-peer
    minimum), so baselines gate independently: his percentile is `full_pct[metric_key]` only when he is qualified and
    the role pool has at least 8; for lost views only `progact_lost_pct` exists (combined), so the other kinds show no
    percentile.
- **Shares** are raw counter ratios (fraction 0–1, computed from unrounded counters, rounded to 3 decimals in the
  payload). **Rank** is a competition rank on the raw ratio among qualified league players: 1 + the number of players
  strictly better (ties share a rank; sort tie-break share → name → id). Registry percentiles use the shrunk estimate
  and mid-ranks; they are shown beside the raw baselines and never replace them.
- **Shot share baselines** (higher is better): `n`, 25th/50th/75th percentiles (linear interpolation like
  `player_trend.role_reference`), **best** = highest raw share among qualified players, with `id, name, team, group,
  n, shot`, `value` (deterministic tie-break: share → name → id; sort key for lost: share ascending → name → id).
- **Lost-soon baselines** (lower is better), only for progressive passes, carries, take-ons won, combined: same
  structure, **best** = lowest raw lost share; `n`, `lost` in the volume; his existing `progact_lost_pct` percentile is
  `lost_pctile` (combined only).
- His raw rank among qualified league players is computed for the leaderboard placement. If he is not qualified (below
  event pool or minimum attempts), he has no rank/percentile/leaders place and the UI says so while still showing his
  raw numbers and the pool baselines.
- **League leaders**: top 10 qualified league players sorted by raw share (highest for shot; lowest for lost; tie-break
  share → name → id); each entry `rank`, `id`, `name`, `team`, `group`, `n`, `shot` or `lost`, `value`, `is_player`.
  Ties at the 10th place are cut deterministically by the name/id tie-break after the value sort. Raw ordering is shown
  with minimum attempts and volumes beside every name; the note says the raw ranking is among qualified players and the
  percentile elsewhere uses the shrunk estimate (not that shrinkage prevents raw leaders).

## 5. Profile card changes

Card title stays **"What his actions led to"**. Keep the split bars, explicit breakdown lines, sidebar and baselines.
The bar's **length is how often he did it (volume)**; its parts are what followed.

- **Subtitle**: "What happened after each kind of action in N matches with event data: came to a shot (the move ended in
  a shot, or won a corner, free kick or penalty that did), lost within 3 actions (his side lost the ball within three
  more actions), or neither."
- **Legend**: solid `came to a shot`; dark `lost within 3 actions` (only where counted); hatched `neither` (for kinds
  without a lost counter, `did not come to a shot`).
- **Each row** shows the explicit breakdown (e.g.):
  - Progressive passes: `125 total — 24 came to a shot (19%) · 43 lost within 3 actions (34%) · 58 neither (46%)`
  - Progressive carries (estimate): `39 total — 5 came to a shot (13%) · 11 lost within 3 actions (28%) · 23 neither (59%)`
  - Take-ons won: `3 total — 0 came to a shot · 2 lost within 3 actions · 1 neither` (faded, "too few to read shares")
  - Crosses (attempts): `5 total — 1 came to a shot (20%) · 4 did not come to a shot (80%)`
  - Final-third entries (estimate): `90 total — 13 came to a shot (14%) · 77 did not come to a shot (86%)`
  - The existing right-hand percentile (`55th pct`) stays; its tooltip says "higher than X% of role peers with
    enough event data". When the baseline block is present, the percentile shown for a row (and for the moves row) is
    the baseline's qualified percentile (`baselines[key].shot.his.pct`), which is `null` when he is below the event
    pool, minimum attempts or an 8-peer role pool — even if the dataset's own `full_pct` has a value. Older cached
    payloads without baselines fall back to the item's existing `pct`.
- **Combined lead** rewritten: `Of 164 progressive passes and carries: 29 (18%) were in a move that came to a shot ·
  54 (33%) were followed by his side losing the ball within three more actions · 81 (49%) were in moves that did
  neither.` Keep the existing `n >= 20` guard: the sentence is shown only when there are at least 20 combined progressive
  actions (the bars already mark small samples).
- **Visible note**: "Came to a shot is what the move did next, not a pass success rate — progressive passes are
  completed by definition, and the next player can still waste the move. Lost within three actions describes his side,
  not necessarily his error. Carries are estimated from the order of events."
- **Sidebar**: `Moves he was part of: 438 — 63 came to a shot (14%, 60th pct)`; `Moves that ended with him losing the
  ball: 67 · 8.1 per 90 of event minutes`; `Opponents' moves he ended: 121 · 14.6 per 90 of event minutes`; existing
  percentiles for moves-lost and moves-ended where the registry provides them (`moves_summary.lost_pctile` /
  `broken_pctile` from `full_pct["movelost90"]` / `full_pct["movebroken90"]`; lower is better is flipped by the
  registry; tooltip explains). The existing top-level `moves` (int), `lost` and `broken` stay so nothing reading them
  breaks.
- **Inline baselines** under each row: `Typical midfielder 16% · Best in league 44% (Name)`; tooltip gives role best,
  league leader's team and volume (`22 of 50 progressive passes`), and qualification (`min. 15 progressive passes`).
  Moves row gets its `move_shot_pct` baseline; unavailable pool → "not enough qualified players". The Profile shows
  the shot-share baseline; the lost-soon baselines live in the new tab's "Compared with the league" card. Baselines are
  looked up by metric key in `detail.outcomes.baselines`; old cached payloads without it simply omit the line.
- **Card action link**: "Match by match and league comparison →" opens `?tab=outcomes` on the player page (keeps
  league, season and span in the URL).

## 6. New tab: "Actions led to" (`?tab=outcomes`)

Registered in the player tabs (valid tab list and tab buttons). Uses the player page's selected seasons (`d.scope.seasons`,
i.e. the span selector), so totals reconcile with the Profile card. Fetches `/api/player/{id}/outcomes` only when
opened; local pickers live in the URL (`ok` for action kind, `oc` for comparison outcome).

1. **Summary card** — the shared `OutcomeCard` (same wording, breakdown and baselines as the Profile card) plus a
   coverage line: `Event data covers X of his Y appearances (Z without event data are shown as "no event data").`
   where X/Y are rostered appearances with/without event data; when event-only rows exist (gold matches with no
   stored/changed roster line for him) the line adds `Plus N matches from the event log without a stored lineup page.`
   Unlinked event matches have no match report link.
2. **Match by match — what his actions led to** — kind picker: progressive passes, progressive carries, take-ons won,
   crosses (attempts), final-third entries, combined progressive passes + carries. Sortable `DataTable`, one row per
   match: Date, Opponent (home/away), Result, Min, Total, Came to a shot, Share, Lost within 3 actions (where counted),
   Neither (for kinds with a lost counter) / Did not come to a shot (crosses and final-third entries), Match report
   link. Played matches without event data are listed with `no event data` in the measure cells, excluded from totals
   (never zero). Season totals in the table footer. Shares from fewer than 5 actions in one match are visibly faded
   with a title. For crosses/F3 entries the lost column is absent. Matches with event data but no stored match page (a
   gold game not linked to a fixture) are listed with the date from the event record and no report link.
3. **His impact on each match** — headline tiles (season scope): shots the moves he was part of came to; their xG (with
   known count); share of his side's shots (context); moves lost / moves ended per 90. Sortable banded table per match:
   - Match info: Date, Opponent, Result, Min.
   - Moves he was part of: `Moves`, `Moves → shot`, `Shots (unique)`, `xG` (`known for N of M`, blank/`no xG yet` when
     none).
   - Team context: `Share of his side's shots`, `Share of his side's known xG` (with known-count title; `–` if not
     computable). The card says these are his side's whole-match totals in his appearances, including minutes he was
     off the pitch, and that `Moves → shot` counts moves while `Shots (unique)` counts the shots those moves came to
     once (a corner won and the corner taken can be two moves to one shot).
   - `Moves he lost`, `Opponents' moves he ended`, match report link.
   Rows without event data shown muted with `no event data`. Season totals reconcile with the tiles.
4. **Compared with the league** — `Came to a shot` / `Lost within 3 actions` toggle (`oc`), one row per defined kind
   (shot view: all seven kinds including moves; lost view: prog passes, carries, combined, take-ons won; kinds he has
   none of still appear with `–`):
   - label, his volume/share (`24 of 125 · 19%`), percentile among role peers where the registry has one (shot shares
     and combined lost), or "not ranked" when below the event pool/minimum attempts; qualified kinds without a
     registered lost percentile show no percentile, only the raw rank in the leaders card;
   - **reference strip** (league distribution): 0-to-axis scale, shaded league middle-half band (p25–p75), league
     median tick, `Him` marker, `Best` marker labelled with the league leader's name and share; labelled "lower is
     better" in the lost view; accessible text/aria-label; axis max scales to the largest of his share / league best /
     p75 (rounded to a readable step, with a floor so an all-zero distribution still has an axis);
   - baseline sentence: `Midfielders: typical 16% · best 38% (Name, 23 of 60) · League: typical 14% · best 44% (Name,
     22 of 50) · 286 qualified (min. 15)`; "not enough qualified players" when a pool is under 8 (independently for
     role and league).
5. **League leaders** — kind picker (the six action kinds) + outcome toggle; when a shot-only kind (crosses, final-
   third entries) is selected the lost option renders disabled (existing `Segmented` gains disabled-option support)
   with a title saying lost within 3 actions is not counted for that kind, and the shot view is shown. Sortable table
   of the top 10 qualified league players: Rank, Player (link to
   profile preserving league, the latest selected season and span), Team, Role, Share, Volume (`24 of 125`). Current
   player's row highlighted when in the top 10, otherwise a separated `His place` row shows his raw rank among
   qualified players, share and volume; if he is not qualified, or the league pool is under 8, say so. Note under the
   table: "Ranked by raw share among qualified players (event-minute pool + minimum attempts). The percentile in the
   comparison card uses the registry's small-sample-adjusted ranking."

Empty/error states: if he has no event data for the scope, or could not be matched safely to event data, show a clear
reason and an "Open the Data page" link — never empty charts. Loading skeleton mirrors Match trend/Maps.

## 7. API and backend

### 7.1 New analytics module `app/analytics/player_outcomes.py`

Pure functions (no I/O):

- Shared outcome kind definitions (`KINDS`, `KINDS_BY_KEY`): each `{key, label, unit, estimate, action, metric_key,
  lost_metric, counters: {total, shot, lost}}` where counter lists may name one counter or several (combined);
  `min_attempts` is read from `PLAYER_METRICS[metric_key].min_den` (`progact_lost_pct.min_den` for combined lost).
  Labels/units: Crosses has unit "crosses attempted"; moves has unit "moves".
- `outcome_breakdown(counts, pct=None)` → `{items: [{key, label, estimate, n, shot, lost, other, shot_share,
  lost_share, other_share, pct}], combined: {key, label, n, shot, lost, other, shot_share, lost_share, other_share,
  pct, lost_pctile}, moves: int, lost: int, broken: int, moves_summary: {n, shot, lost, broken, shot_share, pct,
  lost_pctile, broken_pctile}}` used by `player_detail.outcomes` and the new endpoint. `items` omits kinds with `n == 0`
  and keeps the move item (`key: "move_shot_pct"`). `lost` is `null` for kinds without a lost counter, else an int;
  `other = n − shot − (lost or 0)`; shares are fractions rounded to 3 decimals. `pct` is `pct.get(metric_key)` and
  `lost_pctile` is `pct.get("progact_lost_pct")`; `moves_summary.pct/lost_pctile/broken_pctile` come from
  `pct["move_shot_pct"]` / `pct["movelost90"]` / `pct["movebroken90"]`. Top-level `moves` (int), `lost`, `broken` match
  the existing `outcomes()` keys. There is no `lost_share`/`broken_share` for moves.
- `outcome_impact(pm, tm)` → `{shots, xg, xg_known, side_shots, side_xg, side_xg_known, shot_share, xg_share}` from the
  `movestats.player_moves` / `team_moves` dicts for one match: `xg` is `None` when `shot_xg_known` is 0 (the existing
  `0.0` placeholder is never shown as zero), same for `side_xg`; `shot_share` is `shots / side_shots` when the side had
  shots; `xg_share` is `pm.shot_xg / tm.shot_xg` only when `pm.shot_xg_known > 0`, `tm.shot_xg_known > 0` and
  `tm.shot_xg > 0`, else `None`; shares rounded to 4 decimals.
- `sum_impact(impacts)` → the same keys summed over matches that have events (`xg` and `side_xg` are `None` when the
  total known count is 0; shares computed from the summed totals, `None` under the same rules; adds `matches`).
- `outcome_baselines(rows, group, player_id, *, minimum_peers=8, top=10)` → `{metric_key: {key, label, unit,
  estimate, min_attempts, shot: view, lost: view | null}}`; `view = {his: {n, num, value, qualified, rank, pct}, role:
  pool | null, league: pool | null, leaders?: [entry]}` where `pool = {n, p25, median, p75, best}` and `entry = {id,
  name, team, group, n, value, shot|lost}`; `leaders` (only when `top > 0`) entries add `rank` and `is_player`.
  `his.pct` is `full_pct[metric_key]` (or `progact_lost_pct` for combined lost) only when qualified and the role pool
  has at least 8; `his.rank`, `league` and `leaders` are `null`/absent when the league pool has fewer than 8. All
  shares 0–1 rounded to 3 decimals; percentiles 0–100 unchanged.
- `build_match_outcomes(player_id, ls, pages, *, event_of, event_games=())` builds one season's rows from two
  sources so every gold counter sums back to `row["ev_c"]`:
  - appearances from `player_trend.his_matches(player_id, ls, pages)` with `entry is not None` (called by the workbench
    with `fill.pages` so WhoScored-rebuilt pages count), each with fixture metadata, `page`, `minutes`;
  - `event_of(fixture_id)` → `None` or `{counters, impact}` for the gold row of that fixture;
  - `event_games`: extra event-only rows supplied by the workbench for gold games the appearance list does not cover
    (linked to a fixture where the page/roster lacked him, or unlinked to any fixture), each carrying `{match_id
    (int|None), round (int|None), page (bool), date, opp, opp_short, home, gf, ga, result, minutes, counters,
    impact}`. Unlinked rows have `match_id: None`, so the UI shows no match report link; their score/date/opponent come
    from gold + the club alias. `round` and `page` come from the full season fixture when linked.
  - The workbench's event backbone is **every stored gold match** (`events.match_ids(code, s)` → `events.gold`) that
    has a row for his WhoScored id with `min > 0` **or any `OUTCOME_COUNTERS` non-zero** — not `agg["players"][wid]
    ["log"]`, which omits zero-minute rows that still contribute counters. Rows with neither are dropped.
  - Rows keep `events: false, counters: null, impact: null` for appearances without event data. Output rows: `{i,
    season, match_id, round, date, opp, opp_short, home, gf, ga, result, minutes, page, events, counters, impact}` plus
    `totals` (sum of counters over event rows) returned alongside for tests. Multi-season scopes call it per season,
    concatenate and re-index `i` 0..n-1 across the whole scope (seasons ascending, rows chronological inside each).
    Scope summary uses `row["ev_c"]`/`full_pct` so it matches the Profile card, and tests assert the per-match event
    counters sum to `ev_c`.

### 7.2 Workbench `PlayerPage.outcomes(...)` and API

- `PlayerPage.outcomes(player_id, league, season, seasons=None)` resolves code/seasons like `page()` (locating from
  the search index when `league` is absent, `resolve(code, season)`, `want = sorted(set(seasons or [resolved]))`),
  maps current Understat id via `wb.fill.current_id(code, want[-1], player_id)`, loads
  `wb.datasets.players([(code, s) for s in want])` for the rows/baselines and full seasons, raises `NotFound` like
  `page()` when the player has no minutes in the scope, and computes in
  `wb.memo(("player-outcomes", code, tuple(want), player_id), version, compute)`:
  - `version` is exactly the dataset version tuple `Datasets.players` uses for the same targets:
    `(*wb.seasons.version(*[(code, s) for s in want]), *(self.events.version(code, s) for s in want),
    *(wb.running.version(code, s) for s in want), self.repo.epochs.get("match", 0), wb.ages.roster_version())`
    (so manual links, new matches, match pages, gold/silver versions, season refreshes and roles invalidate it);
  - `player_id` is canonicalised once with `wb.fill.current_id(code, want[-1], player_id)` before the dataset lookup;
    every season's `info["players"].get(player_id)` uses that canonical id (works for OFFSET players too).
  - `compute()` (worker thread) per season: `info = wb.links.for_season(ls)`; if `info` is None or
    `info["players"].get(player_id)` is None the season has no event data for him; else build `xg_of =
    xg_reader(info, wb.matchbook.pages(ls))` (Understat match pages only). Per gold match: find his gold row; compute
    the xG map once (`xg_map = xg_of(match)`) and pass the same closure (`lambda m: xg_map`) to both
    `movestats.player_moves([(0, match)], wid, xg_of=...)` and `movestats.team_moves([match],
    match.teams[me["tm"]]["name"], xg_of=...)`; `impact` merges `outcome_impact(pm, tm)` with
    `moves/moves_shot/moves_lost/moves_broken` from his gold counters. Join by fixture id using
    `info["all_fixtures"]` and the completed `ls.fixtures` by id (since `links.for_season` unwraps `ls.base`):
    `event_of(fixture_id)` serves appearance fixtures from the gold row; gold games not covered by an appearance become
    `event_games` (same metadata rules; unlinked games use gold `tm`/`teams`/`score`/`date` + `info["alias"]`/`ML.club`).
    Event minutes stay fractional in rows; only coverage sums are rounded. Multi-season rows are concatenated and
    re-indexed.
  - returns `scope` (league, league_name, seasons, labels, note, coverage, ev_pool_minutes), `player` (id, name, team,
    group, group_label, pool_n, minutes=ev_minutes, matches=ev_matches, in_pool, ev_in_pool, seasons), `kinds` (public
    action-kind definitions with counter-name lists for the frontend), `summary` (`outcome_breakdown(ev_c, full_pct)` +
    `impact: sum_impact(event impacts)`), `matches`, `baselines`, `coverage` (`appearances` = rostered appearance rows,
    `roster_events` = those with events, `no_events` = those without, `event_only` = event rows not in the roster
    list, `events` = all event rows, `pages` = appearance rows with a stored/rebuilt page, `minutes` = sum of event
    rows' event minutes, rounded 1 dp); outer wrapper adds `meta`.
  - `available: false` with a specific `reason` (and `matches: []`) when no event data is stored for the scope, he
    could not be linked to it, or he has no event matches; `meta`/`scope`/`player` are still returned; no exception for
    the empty case.
- API route `GET /api/player/{player_id}/outcomes` with `league`, `season`, `seasons` (same parsing as
  `/api/player/{player_id}`: `_ints(seasons) or None`), returning `ok(...)`.
- `PlayerPage.page()` attaches compact baselines to `detail["outcomes"]` computed from `ds.rows` (already loaded) with
  `outcome_baselines(ds.rows, row["group"], player_id, top=0)` (no leader lists in the Profile payload). No change to
  stored counters or versions.
- Bump `CACHE_FORMAT` in `src/app/web/js/lib/cache.js` from 4 to 5 (the `/api/player/{id}` response gains keys, so
  the browser must not reuse old stored copies). Headless cache/ETag otherwise follows existing middleware.

## 8. Frontend files

- `src/app/web/js/lib/outcomes.js` (new): pure helpers — counts from counter lists, breakdown sentences, combined
  progressive summary, percent formatting, reference-strip scale and positions, baseline/leader labels, fallbacks for
  older `outcomes.items` without `other`/shares. Unit tested.
- `src/app/web/js/charts/bars.js`: `OutcomeBars` gains an opt-in `detailed` mode (rows with `lost`/`other`, explicit
  breakdown line, optional baseline slot) while default rendering stays unchanged for Match centre, Team moves and
  PlayerMoves.
- `src/app/web/js/ui/outcomes.js` (new): shared `OutcomeCard` (Profile + tab summary) with legend, detailed rows,
  sidebar, note, coverage and action link; `ReferenceStrip` component.
- `src/app/web/js/pages/player-outcomes.js` (new): the "Actions led to" tab (summary, match table, impact tiles/table,
  "Compared with the league" card, leaders card; URL params `ok`, `oc`; loading/empty/error states).
- `src/app/web/js/pages/player.js`: register tab (valid list + tabs button), render `PlayerOutcomes`, Profile card uses
  shared `OutcomeCard` with baselines and the "Match by match and league comparison →" action.
- CSS in `components.css` / `pages.css` for detailed breakdown lines, baselines, reference strip, faded small-sample
  shares, banded impact table; phone layout (stack strips/rows, tables scroll as elsewhere).

## 9. Tests and verification

- **Python** — new `tests/test_player_outcomes.py`:
  - breakdown math: kinds with lost counter vs without, `other`, shares, combined progressive line, omitted zero kinds,
    `player_detail.outcomes` compatibility (top-level int `moves`/`lost`/`broken`, `moves_summary` percentiles);
  - impact math: known counts vs genuine zero xG (`None` not 0), side with no shots, side known xG 0, his known count
    0 with side known > 0, sum from totals not averages, empty list; corner-linked duplicate shot counted once in
    `shots` while `mv_shot_in` counts two moves (fixture through `movestats` + `_events` kit);
  - per-match builder: synthetic fixtures/pages/event callbacks; appearance without events `events: false`; gold
    game without fixture (`event_games`, `match_id: None`, meta from gold) included in totals; missing page ≠ zero;
    total sums equal `totals` and (via builder fixture) `ev_c`; multi-season concatenation; transfers across clubs;
  - baselines: `ev_in_pool`/`ev_c`/`min_den`/`applies` qualification (GK excluded even with `ev_c`), role vs league
    medians/quantiles/best, lost direction, tie-breaking and competition rank, top-10 boundary ties, `is_player`,
    not-qualified player with populated `full_pct` (percentile suppressed), 7 vs 8 qualified boundaries independently
    for role and league (rank/leaders/percentile null), `top=0` omits leaders, combined lost uses `progact_lost_pct`
    while per-kind lost views have no percentile;
  - endpoint/API test with stored event data (demo feed into a temp store then app on that store): payload shape,
    reconciliation of per-match counters with `summary` and Profile `outcomes`, baselines leaders/his rank, coverage;
    `available: false` reasons (no event data; unlinked via `links.set_override`); unknown player 404, unknown league
    422; memo invalidation after manual link / new page (a second request rebuilds).
- **JS** — new `tests/js/outcomes.test.mjs` for helpers (breakdown sentences, combined text, counters, scale/positions,
  labels, edge values, fallback for old items); existing `tests/js/modules.test.mjs` covers imports/syntax.
- **e2e** — add checks in `tools/e2e.mjs`: Profile card shows explicit breakdown, bar-length note and baselines;
  opening the profile never requests `/outcomes`; card link opens the new tab; summary reconciles with Profile;
  match-by-match table and kind switch; impact table and xG known label; "Compared with the league" strips with named
  leader; leaders table with `His place`/highlight; lost toggle disables for crosses; empty event-data state (route
  interception).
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
- Gold matches with no roster line for him (missing/rebuilt page or unlinked fixture) still appear as event rows with
  the event date (and no match report link when unlinked), so per-match counters still sum to `ev_c`; zero-minute gold
  rows that carry outcome counters are included in the backbone too. Coverage distinguishes rostered appearances from
  event-only rows.
- Profile percentiles shown beside the bars come from the qualified baseline (`baselines[key].shot.his.pct`) when
  baselines are present, so a player outside the event pool / minimum attempts / 8-peer role pool shows no percentile;
  older payloads without baselines fall back to the item's stored `pct`.
- No stored Understat xG for some/all shots: sums with `known for N of M`; no xG → blank/`no xG yet`; xG share `–` when
  not computable.
- Player below event pool or minimum attempts: raw numbers still shown; no percentile/rank; "below the minimum" note.
- Pool smaller than 8 qualified players: that pool's baseline `null` → "not enough qualified players"; a small league
  pool also hides leaders and rank and the role pool hides his percentile.
- Eligible player with a populated `full_pct` outside `ev_in_pool` or under 8 role peers: percentile still suppressed
  in this card (the baselines gate independently of the dataset's own percentile mask).
- Multi-season scope: match table includes Season; baselines use merged dataset rows over the selected seasons; labels
  state the seasons; a gold game from a non-Understat match appears with its event date and no match report link.
- Small per-match samples: shares faded/marked too few; counts still shown.
- Percentile/leaderboards must be deterministic under ties (competition rank on raw ratio; share → name → id sort) and
  consistent with existing shrunk percentiles.
- No stored counter changes and no new fetching path: the endpoint reads through the same workbench/repository path as
  the Profile and Match trend (normal app refresh/rebuild rules; offline mode never fetches); memo invalidates when new
  matches/gold/silver versions, manual links, match pages, running versions, roles or datasets change.

## 12. Out of scope / future opportunities

- WhoScored season-only Opta xG tables and any xG fallback layer (decided against).
- Using the currently unused WhoScored data found in the audit (`CornerAwarded` corners won, `LayOff`, `Volley`,
  `LastMan`, `OneOnOne`, goalkeeper save technique flags, throw-in/corner accuracy from raw aggregate stats,
  `ChanceMissed`, event `text`); all remain recoverable offline from `ws_raw`.
- Match page changes, other pages' outcome cards, new stored counters or data fetching.
