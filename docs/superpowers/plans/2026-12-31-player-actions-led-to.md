# Player "Actions led to" Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Profile card "What his actions led to" self-explanatory, add the "Actions led to" player tab with per-match impact and league baselines/leaders, and keep Understat as the sole xG source.

**Architecture:** A pure analytics module `app/analytics/player_outcomes.py` owns the outcome definitions, breakdown math, impact math, per-match builder and baseline/leader comparisons. A memoised `PlayerPage.outcomes(...)` method serves `GET /api/player/{id}/outcomes`; `PlayerPage.page()` attaches compact baselines (no leaders) to the existing `outcomes` block. Frontend adds a shared `OutcomeCard`, a detailed `OutcomeBars` mode and a new `PlayerOutcomes` tab page, with pure helpers in `lib/outcomes.js`.

**Tech Stack:** Python 3.11+ (FastAPI, numpy, pytest), vanilla ES modules (no build step, node `--test`), Playwright e2e, SQLite store.

**Spec:** `docs/superpowers/specs/2026-12-31-player-actions-led-to-design.md` (revised after GPT-6.3 Astra review, commit `105dd51`). Read it before starting; where this plan states exact shapes/copy, the plan is authoritative for implementation.

## Global Constraints

- No changes to stored `ws_raw`/`ws_silver`/`ws_gold` definitions or versions; no new stored fields or counters; no new data-fetching path or stored data. Only reads via the existing workbench/repository path (`PlayerPage.page()`/`PlayerPage.trend()` pattern); offline mode never fetches.
- Understat is the only xG source; WhoScored season-table xG and any fallback are out of scope.
- Shares are fractions 0–1 rounded to 3 decimals (breakdown/baselines) or 4 decimals (impact shares); percentiles are 0–100 from `full_pct`. Never mix units.
- Baseline qualification: `ev_c` present, `ev_in_pool` true, metric applies to role (`analytics.players.applies`), and denominator `>= min_den` from `PLAYER_METRICS` (progpass 15, carryprog 15, takeon 8, cross 10, f3entry 15, move 50, progact 20 / progact_lost 20). Minimum 8 qualified players per pool, role and league evaluated independently.
- Existing Profile outcome keys stay: top-level `moves` (int), `lost` (int), `broken` (int); `items` entries keep `key,label,n,shot,lost,estimate,pct`.
- No xG zero fill: `null` when `known == 0`; display `known for N of M`; xG share `–` when not computable.
- New tab name **"Actions led to"** (`?tab=outcomes`); comparison card title **"Compared with the league"**; Profile card title stays **"What his actions led to"**.
- Keep existing rendering paths unchanged for non-detailed `OutcomeBars` call sites (match centre, moves, team moves).
- Bump `CACHE_FORMAT` (4 → 5) in `src/app/web/js/lib/cache.js`.
- Tests before code in every task; commit after each task passes. Commands: `uv run pytest <file> -v`, `npm test` (runs `node --test "tests/js/*.test.mjs"`), e2e against `uv run prem serve --demo --no-open --port 8765` with `node tools/e2e.mjs --base http://127.0.0.1:8765 --only "<text>"`.

## Review Focus

Inputs/conditions implied by the spec that are not obvious from normal tests, each pinned to a test in the task that owns the code:

1. **Old cached `/api/player/{id}` payload** (items without `other`/`share` fields, or without `baselines`): must render breakdown text from `n/shot/lost` and omit baseline lines instead of crashing (Task 5 JS fallback test; Task 4 cache bump).
2. **Gold match with no matched fixture/page** (event row with `match_id: null`): must be listed with the event date, no match-report link, and still reconcile with `ev_c` totals (Task 3 builder test; Task 4 endpoint test; Task 7 UI renders no link when `match_id` null).
3. **Eligible-looking player with populated `full_pct` but outside `ev_in_pool`, below `min_den`, or a pool under 8**: percentile, rank and leaders must be suppressed by the baseline rules even though the dataset row has percentiles (Task 2 baseline tests).
4. **xG unknown vs genuine zero** (`shot_xg_known == 0` but `movestats` returns `0.0`; side known xG 0; side with no shots): xG blank / "no xG yet", shares `null` / `–`, never 0 (Task 2 impact tests; Task 5 helper tests; Task 7 rendering).
5. **Ties and small samples**: equal shares at leaderboard boundaries, 7 vs 8 pool boundary, and per-match shares with fewer than 5 actions must be deterministic and visibly faded/marked (Task 2 baseline tests; Task 5 helper tests; Task 7 e2e).

---

### Task 1: Outcome definitions and breakdown math

**Files:**
- Create: `src/app/analytics/player_outcomes.py`
- Modify: `src/app/analytics/player_detail.py` (replace `OUTCOMES`/`outcomes` body, lines 52–74)
- Test: `tests/test_player_outcomes.py`

**Interfaces:**
- Consumes: `app.metrics.player.PLAYER_METRICS` (`min_den`), `app.analytics.players.applies` (later tasks).
- Produces:
  - `KINDS`: tuple of dicts `{key, label, unit, estimate, action, metric_key, lost_metric, counters: {total: tuple[str,...], shot: tuple[str,...], lost: tuple[str,...] | None}}`; keys in order `progpass_shot_pct`, `carryprog_shot_pct`, `takeon_shot_pct`, `cross_shot_pct`, `f3entry_shot_pct`, `move_shot_pct`, `progact_shot_pct`. Labels: Progressive passes / Progressive carries / Take-ons won / **Crosses (attempts)** / Final-third entries / Moves he was part of / Progressive passes and carries. Units: `progressive passes`, `progressive carries`, `take-ons won`, `crosses attempted`, `final-third entries`, `moves`, `progressive passes and carries`. `estimate` true for carries, f3 entries, combined. `action` true for all except moves. `lost_metric` `"progact_lost_pct"` only for combined, else `None`.
  - `KINDS_BY_KEY`: dict key → spec; `_METRICS_BY_KEY = {m.key: m for m in PLAYER_METRICS}` built once (PLAYER_METRICS is a tuple).
  - `outcome_breakdown(counts: dict, pct: dict | None = None) -> dict` returning spec §7.1 shape (`items`, `combined`, `moves` int, `lost`, `broken`, `moves_summary`).
  - `player_detail.outcomes(row)` returns `outcome_breakdown(row["ev_c"], row.get("full_pct", {}))`, `None` when `ev_c` missing/falsy.

- [ ] **Step 1: Write the failing tests** in `tests/test_player_outcomes.py`:

```python
from app.analytics.player_detail import outcomes as detail_outcomes
from app.analytics.player_outcomes import KINDS_BY_KEY, outcome_breakdown

COUNTS = {"prog": 125, "prog_shot": 24, "prog_lost": 43, "carry_prog": 39, "carry_prog_shot": 5, "carry_prog_lost": 11,
          "takeons_won": 3, "takeons_won_shot": 0, "takeons_won_lost": 2, "crosses": 5, "crosses_shot": 1,
          "f3_entry": 0, "f3_entry_shot": 0, "mv_in": 10, "mv_shot_in": 2, "mv_lost": 3, "mv_broken": 4}

def test_breakdown_splits_kinds_and_omits_zero_kinds():
    got = outcome_breakdown(COUNTS, {"progpass_shot_pct": 55.0, "move_shot_pct": 40.0, "progact_lost_pct": 33.0})
    items = {i["key"]: i for i in got["items"]}
    assert "f3entry_shot_pct" not in items
    prog = items["progpass_shot_pct"]
    assert (prog["n"], prog["shot"], prog["lost"], prog["other"]) == (125, 24, 43, 58)
    assert (prog["shot_share"], prog["lost_share"], prog["other_share"]) == (0.192, 0.344, 0.464)
    assert prog["pct"] == 55.0 and prog["estimate"] is False
    cross = items["cross_shot_pct"]
    assert cross["lost"] is None and cross["other"] == 4 and cross["lost_share"] is None and cross["other_share"] == 0.8
    takeon = items["takeon_shot_pct"]
    assert (takeon["n"], takeon["shot"], takeon["lost"], takeon["other"]) == (3, 0, 2, 1)
    assert items["carryprog_shot_pct"]["estimate"] is True
    assert got["moves"] == 10 and got["lost"] == 3 and got["broken"] == 4
    ms = got["moves_summary"]
    assert (ms["n"], ms["shot"], ms["lost"], ms["broken"], ms["shot_share"]) == (10, 2, 3, 4, 0.2)
    assert (ms["pct"], ms["lost_pctile"], ms["broken_pctile"]) == (40.0, None, None)
    assert "lost_share" not in ms and "broken_share" not in ms
    comb = got["combined"]
    assert (comb["key"], comb["n"], comb["shot"], comb["lost"], comb["other"]) == ("progact_shot_pct", 164, 29, 54, 81)
    assert (comb["shot_share"], comb["lost_share"], comb["other_share"]) == (0.177, 0.329, 0.494)
    assert comb["pct"] is None and comb["lost_pctile"] == 33.0 and comb["estimate"] is True

def test_outcomes_for_profile_keeps_existing_shape_and_percentiles():
    assert detail_outcomes({"ev_c": None}) is None and detail_outcomes({}) is None
    got = detail_outcomes({"ev_c": COUNTS, "full_pct": {"progpass_shot_pct": 55.0, "movelost90": 61.0, "movebroken90": 70.0}})
    assert got["moves"] == 10 and got["lost"] == 3 and got["broken"] == 4
    assert [i["key"] for i in got["items"]] == ["progpass_shot_pct", "carryprog_shot_pct", "takeon_shot_pct", "cross_shot_pct", "move_shot_pct"]
    assert got["moves_summary"]["lost_pctile"] == 61.0 and got["moves_summary"]["broken_pctile"] == 70.0
    assert KINDS_BY_KEY["progact_shot_pct"]["counters"]["total"] == ("prog", "carry_prog")
    assert KINDS_BY_KEY["cross_shot_pct"]["lost_metric"] is None
```

- [ ] **Step 2: Run test to verify it fails**: `uv run pytest tests/test_player_outcomes.py -v` → FAIL (`ModuleNotFoundError` / `ImportError`).
- [ ] **Step 3: Implement `player_outcomes.py` definitions + `outcome_breakdown`; update `player_detail.outcomes` to delegate** (remove `OUTCOMES`, import `outcome_breakdown`). Shares: `round(v / n, 3) if n else None`; `other = n - shot - (lost or 0)`; `pct` pulled only from the passed `pct` dict (never invented). `moves_summary` percentiles from `pct.get("move_shot_pct")`, `"movelost90"`, `"movebroken90"`; combined `lost_pctile` from `pct.get("progact_lost_pct")`.
- [ ] **Step 4: Run tests**: `uv run pytest tests/test_player_outcomes.py tests/test_player_trend.py tests/test_events_dataset.py -v` → PASS.
- [ ] **Step 5: Commit**:
```bash
git add src/app/analytics/player_outcomes.py src/app/analytics/player_detail.py tests/test_player_outcomes.py
git commit -m "feat(analytics): shared outcome definitions and explicit breakdown"
```

---

### Task 2: Impact math and league baselines

**Files:**
- Modify: `src/app/analytics/player_outcomes.py`
- Test: `tests/test_player_outcomes.py`

**Interfaces:**
- Consumes: `KINDS`, `KINDS_BY_KEY`, `app.metrics.player.PLAYER_METRICS`, `app.analytics.players.applies`.
- Produces:
  - `outcome_impact(pm: dict, tm: dict | None) -> dict` → `{shots, xg, xg_known, side_shots, side_xg, side_xg_known, shot_share, xg_share}` (spec §7.1; `pm`/`tm` are `movestats.player_moves`/`team_moves` outputs).
  - `sum_impact(impacts: Sequence[dict]) -> dict` → same keys + `matches`, computed from summed totals.
  - `outcome_baselines(rows: Sequence[dict], group: str, player_id: int, *, minimum_peers: int = 8, top: int = 10) -> dict` keyed by metric key; `view = {his: {n, num, value, qualified, rank, pct}, role: pool|None, league: pool|None}` + optional `leaders` (only when `top > 0`); `pool = {n, p25, median, p75, best}`; entries `{id, name, team, group, n, value, shot|lost}`; leader entries add `rank`, `is_player`.
  - `public_kinds() -> list[dict]` → the six action kinds for the frontend: `{key, label, unit, estimate, min_attempts, counters: {total: [...], shot: [...], lost: [...] | None}}` (counter names as lists so they are JSON-native).

- [ ] **Step 1: Write the failing tests** (append to `tests/test_player_outcomes.py`):
  - `test_impact_keeps_unknown_xg_blank_and_computes_shares`:
    - `pm = {"shots": 3, "shot": 4, "n": 10, "shot_xg": 0.75, "shot_xg_known": 2}`, `tm = {"shots": 12, "shot_xg": 1.5, "shot_xg_known": 6}` → `outcome_impact` gives `shots=3, xg=0.75, xg_known=2, side_shots=12, side_xg=1.5, side_xg_known=6, shot_share=0.25, xg_share=0.5`.
    - `pm` with `shot_xg=0.0, shot_xg_known=0` → `xg is None`; `pm` with genuine `shot_xg=0.0, shot_xg_known=1` → `xg == 0.0` (blank vs genuine zero); `tm=None` → side fields `None`, shares `None`; `tm` with `shots=0` → `shot_share is None`; `tm` with `shot_xg=0.0, shot_xg_known=0` → `side_xg is None, xg_share is None`; `tm` with `shot_xg=0.0, shot_xg_known=2` → `side_xg == 0.0, xg_share is None` (positive side known count with zero side xG); his known 0 with side known > 0 → `xg_share is None`; partial coverage (known < shots) keeps the known xG and known count.
  - `test_sum_impact_adds_totals_before_shares`: two impacts with **unequal** ratios and denominators: `(shots 3, xg 0.75, xg_known 2, side_shots 12, side_xg 1.5, side_xg_known 6)` and `(shots 1, xg 0.5, xg_known 1, side_shots 8, side_xg 4.0, side_xg_known 4)` → `matches 2, shots 4, xg 1.25, xg_known 3, side_shots 20, side_xg 5.5, side_xg_known 10, shot_share 0.2, xg_share 0.2273` (average-of-shares would be 0.1875 / 0.3125); `sum_impact([])` → `matches 0, shots 0, xg None, side_xg None, shot_share None, xg_share None`.
  - `test_corner_linked_move_counts_two_moves_one_unique_shot`: reuse the corner-shot scenario from `tests/test_possessions.py::test_an_action_came_to_a_shot_when_its_move_did_or_the_corner_it_won_did` built with `tests/events_kit.py` (`ev`, `silver`, `Match`); run `movestats.player_moves([(0, m)], 3, xg_of=lambda _m: {shot_index: 0.3})` and assert `mv_shot_in`/gold counter `mv_shot_in` counts both moves while `player_moves` `shots` is 1 (`shot_xg == 0.3, shot_xg_known == 1`).
  - `test_baselines_qualify_by_pool_attempts_and_role`: helper `row(id, group="MID", *, ev=True, in_pool=True, pct=None, **counters)` building a dict `{id, name: f"Player {id}", team: "Club", group, ev_c: {...} if ev else None, ev_in_pool: in_pool, full_pct: pct or {}}`. Build 10 qualified MID + 5 qualified DEF rows with varied prog/shot shares (prog 20..60, shots varying), plus excluded rows: `ev=None` with populated `full_pct`; `in_pool=False` with `full_pct`; GK with prog 50 shot 25; MID with prog 14 (below 15); one MID exactly prog 15 (included). Assert: role pool counts only same-group qualified; league includes DEF; excluded rows absent from `leaders` and `best`; p25/median/p75 match `np.percentile(values, (25,50,75))` rounded; best is max shot share with id/name/team/n/shot/value; lost view best is `lost["league"]["best"]` (lowest lost share); his row (qualified MID) has `qualified True`, `rank` = 1 + count strictly better, `pct == pct["progpass_shot_pct"]`, `value` raw fraction rounded 3; the current player with `in_pool=False` and `full_pct={"progpass_shot_pct": 99.0}` has `qualified False`, `pct None`, `rank None`, while his raw `n/num/value` are still present.
  - `test_baselines_gate_small_pools_and_suppress_percentiles`: 7 qualified MID + 3 qualified ATT (10 total) for progpass: his MID row with `full_pct={"progpass_shot_pct": 88.0}` → `his["qualified"] is True`, `his["pct"] is None`, `role is None`, `league["n"] == 10`, rank/leaders present. With only 7 qualified total → `league is None`, `his["rank"] is None`, `leaders` absent/empty. 8 qualified → pools appear. Also test a current player with `ev_in_pool=False`/below min carrying populated `full_pct` → `qualified False`, `pct None`, `rank None`.
  - `test_baselines_rank_ties_top10_cut_and_rounding_boundary`: equal ratios at ranks 1 (three players) share `rank == 1` with order name then id; 11 qualified, 10th/11th tied → sorted by name/id and cut at `top=10`; `top=0` → `"leaders" not in view`; two ratios differing only after 3-decimal rounding (e.g. 1/6 vs 0.1671) sort/rank on raw value (distinct ranks).
  - `test_baselines_lost_views_and_missing_percentiles`: `baselines["cross_shot_pct"]["lost"] is None`, `baselines["move_shot_pct"]["lost"] is None`; `baselines["progpass_shot_pct"]["lost"]["league"]["best"]` is the lowest lost share; qualified his `["pct"] is None` for per-kind lost; combined lost `his["pct"] == full_pct["progact_lost_pct"]`; `baselines["progact_shot_pct"]["min_attempts"] == 20`.
  - `test_public_kinds_lists_action_kinds_with_min_attempts`: keys `progpass_shot_pct, carryprog_shot_pct, takeon_shot_pct, cross_shot_pct, f3entry_shot_pct, progact_shot_pct`; min attempts `15, 15, 8, 10, 15, 20`; `progact` counters total `["prog", "carry_prog"]`; no `move_shot_pct`; JSON-serialisable.
- [ ] **Step 2: Run tests to fail**: `uv run pytest tests/test_player_outcomes.py -v` → FAIL (`ImportError`/attribute).
- [ ] **Step 3: Implement** `outcome_impact`, `sum_impact`, `outcome_baselines`, `public_kinds` in `player_outcomes.py`. Rules: qualification uses `r.get("ev_c")`, `r.get("ev_in_pool")`, `applies(metric, r["group"])`, and total denominator `>= metric.min_den` (lost views use `lost_metric`'s min when present else the kind's shot metric min). Sort raw ratio: shot `(-value, name, id)`, lost `(value, name, id)` with unrounded ratios; `value = round(num / n, 3)` for display; rank = competition rank (1 + strictly better count) on the league list; `leaders` = first `top` sorted entries; `pool` summary uses `np.percentile(values, (25, 50, 75))` on unrounded values rounded to 3 decimals, `best = sorted_entries[0]`, `None` when `len < minimum_peers`; `his.pct` only when qualified, role pool exists, and the corresponding `full_pct` key exists (`progact_lost_pct` for combined lost; per-kind lost views `None`); `his.rank` and league/leaders only when league pool exists; his row look-up by `player_id`; kind entries include `unit`, `estimate`, `min_attempts` from registry.
- [ ] **Step 4: Run tests**: `uv run pytest tests/test_player_outcomes.py -v` → PASS.
- [ ] **Step 5: Commit**:
```bash
git add src/app/analytics/player_outcomes.py tests/test_player_outcomes.py
git commit -m "feat(analytics): impact math and qualified league baselines"
```

---

### Task 3: Per-match outcome builder

**Files:**
- Modify: `src/app/analytics/player_outcomes.py`
- Test: `tests/test_player_outcomes.py`

**Interfaces:**
- Consumes: `app.analytics.player_trend.his_matches`, `app.data.models.LeagueSeason`, `MatchPage`.
- Produces: `build_match_outcomes(player_id: int, ls, pages: dict[int, MatchPage], *, event_of: Callable[[int], dict | None], event_games: Sequence[dict] = ()) -> dict` → `{"rows": [row...], "totals": {counter: total}}`; row keys `{i, season, match_id, round, date, opp, opp_short, home, gf, ga, result, minutes, page, events, counters, impact}`. Appearances are `his_matches(player_id, ls, pages)` rows with `entry is not None`; `event_of(fixture.id)` supplies `{counters, impact}` or `None`; `event_games` are extra event-only rows with meta `{match_id, date, opp, opp_short, home, gf, ga, result, minutes, counters, impact}` appended and merged chronologically by `(date or "", match_id or 0)`. Event-only rows have `page: False`, `events: True`. `totals` sums every counter over all rows with `events` true (all keys from `counters`, missing = 0).

- [ ] **Step 1: Write the failing tests** using the tiny league helper from `tests/test_player_trend.py` (`from .conftest import raw_league`, `normalize_league(raw_league(played=True), "EPL", 2025)`, `MatchPage`/`RosterEntry` helpers):
  - `test_match_rows_keep_appearances_without_events_and_sum_event_counters`: player `BO=102`, pages for fixtures 1000 (home, 90 min), 1002 (away, 30 min), 1006 (away, 90 min, he is not in the roster; fixture has a page for OTHER), fixture 1004 has no page; `event_of` returns counters+impact for 1000 only; `event_games` contains fixture 1006 (linked gold game without an appearance; pass `{"match_id": 1006, "round": 4, "page": True, "date": ..., "opp": ..., ...}`) and an unlinked row `{"match_id": None, "round": None, "page": False, "date": "2025-09-01", "opp": "Delta Town", "opp_short": "Del", "home": True, "gf": 1, "ga": 0, "result": "w", "minutes": 90, "counters": {...}, "impact": {...}}`. Assert:
    - chronological order is `[1000, 1002, None, 1006]`, `i` re-indexed `[0, 1, 2, 3]`, 1004 (no page) not present;
    - row 1000 `events True, page True, counters/impact set`; row 1002 `events False, page True, counters None, impact None`; 1006 `match_id 1006, page True, round 4`; unlinked row `match_id None, page False, round None, events True, opp "Delta Town"`;
    - `totals` equals sum of counters of event rows (not 1002), and every row has `season == 2025`, `minutes` numeric (fractional allowed), `result` in `("w","l","d",None)`.
  - `test_builder_handles_player_with_no_appearances`: no pages for BO → `{"rows": [], "totals": {}}`.
  - `test_builder_lists_a_transferred_players_matches_from_both_clubs`: copy the CY fixture pattern from `tests/test_player_trend.py` (`CY=103`, pages 1003/1004 at Beta United, 1007/1011 at Gamma City, no pages for 1001/1008) with `event_of` on 1003 and 1011; assert all four appearances appear in date order, clubs/opponents resolved (`his_matches` semantics), and only event rows contribute to `totals`.
- [ ] **Step 2: Run tests to fail**: `uv run pytest tests/test_player_outcomes.py -v` → FAIL (`ImportError` for `build_match_outcomes`).
- [ ] **Step 3: Implement `build_match_outcomes`** in `player_outcomes.py`. Appearance rows: for each `(f, side, page, entry)` from `his_matches` with `entry is not None` build `{i, season: ls.season, match_id: f.id, round: f.round, date: f.date, opp: f.away if side == "h" else f.home, opp_short: f.away_short if side == "h" else f.home_short, home: side == "h", gf: f.hg if side == "h" else f.ag, ga: f.ag if side == "h" else f.hg, result: ..., minutes: entry.minutes, page: page is not None, events: ev is not None, counters: ev["counters"] if ev else None, impact: ev["impact"] if ev else None}` where `ev = event_of(f.id)`. Add event_games rows (ensure all keys, `round` None, `page False`, `events True`, `season: ls.season`, counters/impact copied), sort by `(date or "", match_id or 0)` with stable order, re-index `i` 0..n-1. Sum counters over event rows with `defaultdict(int)` / int-safe addition.
- [ ] **Step 4: Run tests**: `uv run pytest tests/test_player_outcomes.py -v` → PASS.
- [ ] **Step 5: Commit**:
```bash
git add src/app/analytics/player_outcomes.py tests/test_player_outcomes.py
git commit -m "feat(analytics): per-match outcome rows from appearances and event log"
```

---

### Task 4: Workbench endpoint, Profile baselines, API route, cache bump

**Files:**
- Modify: `src/app/analytics/player_outcomes.py` (helper `reason` strings if useful), `src/app/workbench/pages/player.py`, `src/app/api.py`, `src/app/web/js/lib/cache.js`
- Test: `tests/test_player_outcomes.py`

**Interfaces:**
- Consumes: Tasks 1–3 (`outcome_breakdown`, `outcome_baselines`, `outcome_impact`, `sum_impact`, `build_match_outcomes`, `public_kinds`), existing `wb.datasets.players`, `wb.links.for_season`, `wb.fill.pages`, `wb.matchbook.pages`, `workbench.pages.mapdata.xg_reader`, `events.gold/silver`, `movestats.player_moves/team_moves`, `wb.memo`.
- Produces:
  - `PlayerPage.outcomes(self, player_id: int, league: str | None, season, seasons: list[int] | None = None) -> dict` returning `{scope, player, meta, available, reason?, matches, kinds?, summary?, baselines?, coverage?}` per spec §7.2.
  - `PlayerPage.page()` attaches `detail["outcomes"]["baselines"] = outcome_baselines(ds.rows, row["group"], player_id, top=0)` when `detail["outcomes"]` is not `None`.
  - Reliability note for Task 4's endpoint test: the event backbone is every stored gold match where his row has minutes > 0 or any outcome counter (not `agg["players"][wid]["log"]`, which drops zero-minute gold rows), so the sum of outcome counters over matches equals `row["ev_c"]` even with no Understat page or no matching appearance; unlinked games get `match_id: None` and never fabricate a report link.
  - API `GET /api/player/{player_id}/outcomes` (params `league`, `season`, `seasons` like player page route) → `ok(await wb(request).player.outcomes(...))`.
  - `CACHE_FORMAT = 5` in `src/app/web/js/lib/cache.js`.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_player_outcomes.py`; import `asyncio`, `time`, `pytest`, `date`, `TestClient`, `create_app`, `Settings`, `DemoEventFeed`, `Workbench`, `OFFSET`):
  - Module fixture `events_client(tmp_path_factory)` reusing the `test_player_trend.py::world` pattern (EPL-only feed, wait for `finished`, enrichment settled via a local `scout(client)` helper copied from `tests/test_player_trend.py`):
    ```python
    @pytest.fixture(scope="module")
    def events_client(tmp_path_factory):
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(DemoEventFeed, "targets", lambda self: [("EPL", 2020)])
            app = create_app(Settings(data_dir=tmp_path_factory.mktemp("outcomes"), demo=True, demo_events=True, min_interval=0), today=date(2021, 1, 15))
            with TestClient(app) as c:
                deadline = time.time() + 180
                while time.time() < deadline:
                    rows = [e for e in c.get("/api/data/status").json()["events"] if e["league"] == "EPL" and e["season"] == 2020]
                    if rows and rows[0]["status"] and not rows[0]["status"]["running"] and rows[0]["status"].get("finished"):
                        break
                    time.sleep(0.5)
                else:
                    raise AssertionError("the demo event feed did not finish the EPL season in time")
                yield c
    ```
    Helper `_qualified(c)` (like `test_player_trend.scout`): wait until `/api/players?leagues=EPL&seasons=2020&min_minutes=1` enrichment `roles`/`ages` not running, then pick an **outfielder** with `group != "GK"`, `ev_in_pool` true and a non-null `progpass_shot_pct` value (highest `ev_minutes`), and fetch `/api/player/{pid}?league=EPL&season=2020` first (the Profile can update role knowledge once), before requesting `/outcomes`.
  - `test_outcomes_endpoint_shape_reconciles_with_profile_and_baselines`:
    - GET `/api/player/{pid}/outcomes?league=EPL&season=2020` → 200, `available True`, keys `scope, player, meta, kinds, summary, matches, baselines, coverage`.
    - Profile GET (fetched before outcomes): `detail["outcomes"]["items"] == summary["items"]`, `combined` equal, top-level `moves/lost/broken` equal; `detail["outcomes"]["baselines"]["progpass_shot_pct"]["shot"]` has no `"leaders"` and its `his`/`role`/`league` equal `body["baselines"]["progpass_shot_pct"]["shot"]`'s.
    - Recomputed sums from event match rows equal summary for every kind (use `KINDS` counters over `m["counters"]` for `m["events"]`): e.g. sum `prog` == summary item `progpass_shot_pct.n`, sum `prog_shot`, `prog_lost`, `other`; combined sums; `mv_in/mv_lost/mv_broken` equal; rows also equal the Profile outcome numbers (so per-match sums == `ev_c` for this complete world).
    - `coverage["appearances"] == sum(1 for m in matches if m["match_id"] is not None or ...)` — use the defined keys: `coverage["roster_events"] + coverage["no_events"] == coverage["appearances"]`, `coverage["events"] == sum(m["events"] for m in matches)`, `coverage["events"] == coverage["roster_events"] + coverage["event_only"]`, `coverage["minutes"] == round(sum(m["counters"].get("min", 0) for m in matches if m["events"]), 1)`.
    - Baselines: for each view present, `leaders` length ≤ 10, every leader has `n >= min_attempts` and required keys; if `his["qualified"]` and `his["pct"]` not None then equals the profile item `pct` for that metric key (shot); combined lost `pct` equals profile `combined["lost_pctile"]`; `role`/`league` `None` or contain `n >= 8` and `p25 <= median <= p75`; `his["rank"]` equals the entry position among qualified entries when present (or competition rank consistent with leaders).
    - Summary impact: sums of per-match impact (`shots, xg_known, side_shots`) equal `summary["impact"]`; `xg is None` iff `xg_known == 0`; `shot_share == round(shots/side_shots, 4)` when side shots > 0 else None; `xg_share` same rule.
    - `kinds` keys and `min_attempts` match `public_kinds()`.
  - `test_outcomes_multi_season_reconciles_and_reindexes`: GET `/api/player/{pid}/outcomes?league=EPL&seasons=2019,2020` → `scope["seasons"] == [2019, 2020]`, `[m["i"] for m in matches] == list(range(len(matches)))`, every row has `season in (2019, 2020)`, event-row sums equal `summary` for every kind and top-level moves/lost/broken, and any 2019 rows have `events False` (the fixture only feeds 2020).
  - `test_outcomes_resolves_offset_ids`: from `wb = events_client.app.state.wb`, `info = wb.links.for_season(wb.fill.cached("EPL", 2020))`, `wid = info["players"][pid]`; GET `/api/player/{OFFSET + wid}/outcomes?league=EPL&season=2020` → `player["id"] == pid` and payload equal to the canonical request (available True).
  - `test_outcomes_unavailable_without_events_and_unlinked`:
    - plain demo app (`Settings(data_dir=tmp, demo=True, demo_events=False, min_interval=0)`): GET for a scouting row id → 200, `available False`, reason contains `"No event data"` and `"Data page"`, `matches == []`, `player`/`scope` present.
    - separate temp store filled with a small EPL-only feed (`class EPLFeed(DemoEventFeed): def targets(self): return [("EPL", 2020)]`, `limit=40`, run inside `async def fill()` with `feed.start(); await feed.wait(); await wb.close()`), then app on that dir (`demo_events=False`): pick an eligible linked player from `info["players"]` (Understat id **uid**; override maps **Understat id → WhoScored id**), GET outcomes available True; `wb.links.set_override("EPL", 2020, "players", wid, 0)` where `wid = info["players"][uid]`; GET outcomes for `uid` again → 200, `available False`, reason contains `"matched safely"` (also proves the memo invalidates on manual links).
  - `test_outcomes_memo_invalidates_when_match_epoch_changes`: in `events_client`, get outcomes for `pid`; bump `wb.repo.epochs["match"] = wb.repo.epochs.get("match", 0) + 1` and temporarily set `wb.fill.pages = lambda ls: {}`; next outcomes call recomputes (appearance coverage drops to event rows only, `coverage["appearances"]` changes); restore `wb.fill.pages` and bump the epoch again so later tests rebuild with the real pages.
  - `test_outcomes_route_refuses_unknown_player_and_bad_params`: `/api/player/999999999/outcomes?league=EPL&season=2020` → 404; `/api/player/{pid}/outcomes?league=Nowhere` → 422; `season=1999` → 404 or 422.
- [ ] **Step 2: Run tests to fail**: `uv run pytest tests/test_player_outcomes.py -v` → FAIL (404 / missing method).
- [ ] **Step 3: Implement**:
  - In `PlayerPage` add `async def outcomes(...)` exactly as spec §7.2; mirror `page()`'s code resolution/NotFound message (`f"Player {player_id} has no minutes in {code} for {', '.join(season_label(s) for s in want)}."`); canonicalise `player_id = await asyncio.to_thread(wb.fill.current_id, code, want[-1], player_id)` before `wb.datasets.players(...)`; use the dataset version tuple; define `compute()` inside `outcomes` using `self.wb`, `self.events`, `movestats`, `xg_reader`, `ML.club`.
  - Event backbone per season (not the `agg` log): iterate `self.events.match_ids(code, s)`; `gold = self.events.gold(code, s, game)`; find `rec` with `rec["id"] == wid`; keep only if `rec["c"].get("min", 0) > 0` or any `OUTCOME_COUNTERS` key has a non-zero value. Map game → fixture id via `{game: f.id for game, f in info["all_fixtures"].items()}`; for fixture/round/date metadata use the completed season's `ls.fixtures` looked up by fixture id (because `links.for_season` unwraps `ls.base`). Gold games whose fixture id is not among the appearance fixture ids (`his_matches` entries with `entry is not None`) go into `event_games` (with `round`/`page` from the completed fixture, `page` = fixture.id in `fill_pages`; for unlinked games `match_id/round = None`, `page = False`, meta from gold `tm`/`teams`/`score`/`date` + `info["alias"]`/`ML.club`); all other gold games are served by `event_of(fixture_id)`.
  - Per event match: `match = self.events.silver(code, s, game)`; `me = match.by_id[wid]`; compute `xg_map = xg_of(match)` once and pass `lambda m: xg_map` to both `movestats.player_moves([(0, match)], wid, xg_of=...)` and `movestats.team_moves([match], match.teams[me["tm"]]["name"], xg_of=...)`; `impact = {**outcome_impact(pm, tm), "moves": c.get("mv_in", 0), "moves_shot": c.get("mv_shot_in", 0), "moves_lost": c.get("mv_lost", 0), "moves_broken": c.get("mv_broken", 0)}`; keep fractional event minutes (`c["min"]`).
  - Season loop over `want` aligned with `fetched`; call `build_match_outcomes` per season; concatenate rows, re-index `i` 0..n-1 after sorting by `(season, date or "", match_id or 0)` (seasons ascending, rows chronological inside each); `coverage` keys per spec §7.2 (`appearances`, `roster_events`, `no_events`, `event_only`, `events`, `pages`, `minutes` rounded 1 dp); `summary = {**outcome_breakdown(row.get("ev_c"), row.get("full_pct", {})), "impact": sum_impact([m["impact"] for m in rows if m["events"]])}`; `baselines = outcome_baselines(ds.rows, row["group"], player_id)`; unavailable reasons per spec §7.2; outer returns `{"scope": ..., "player": ..., "meta": fetched[-1].meta.to_dict(), **out}`; `ls_latest.coverage` in scope.
  - `PlayerPage.page()` attach baselines (call synchronously; pure, rows already loaded).
  - Add API route in `src/app/api.py` after the trend route.
  - Set `CACHE_FORMAT = 5` in `cache.js`.
- [ ] **Step 4: Run tests**:
```bash
uv run pytest tests/test_player_outcomes.py tests/test_player_trend.py tests/test_api.py -v
```
→ PASS. Also check `uv run pytest tests/test_workbench_parts.py -v`.
- [ ] **Step 5: Commit**:
```bash
git add src/app/analytics/player_outcomes.py src/app/workbench/pages/player.py src/app/api.py src/app/web/js/lib/cache.js tests/test_player_outcomes.py
git commit -m "feat(api): player outcomes endpoint, profile baselines and cache bump"
```

---

### Task 5: Pure JavaScript helpers

**Files:**
- Create: `src/app/web/js/lib/outcomes.js`
- Test: `tests/js/outcomes.test.mjs`

**Interfaces:**
- Consumes: `nf`, `ordinal`, `plural` from `lib/format.js` (formatting helpers; `nf` for xG).
- Produces (all named exports):
  - `countOf(counters, names)` → sum of counter values (accepts string or array; missing/null counters → 0).
  - `kindCounts(kind, counters)` → `{n, shot, lost, other, shotShare, lostShare, otherShare}` using `kind.counters.{total,shot,lost}` (lost `null` when `kind.counters.lost == null`; shares rounded to 4 decimals or null when n 0). `shotShare = shot/n` etc; `other = n - shot - (lost || 0)`.
  - `normalizeItem(item)` → `{...item, other: item.other ?? item.n - item.shot - (item.lost ?? 0), shotShare: item.shot_share ?? (item.n ? item.shot/item.n : null), lostShare: item.lost_share ?? (item.lost != null && item.n ? item.lost/item.n : null), otherShare: item.other_share ?? ...}` (fallback for old cached payloads; when lost is `null` otherShare from other/n).
  - `breakdownText(item)` → string per spec: `"125 total — 24 came to a shot (19%) · 43 lost within 3 actions (34%) · 58 neither (46%)"`; no-lost kinds: `"5 total — 1 came to a shot (20%) · 4 did not come to a shot (80%)"`; when `n < 5` omit every percentage; empty string when `n == 0`.
  - `combinedText(combined)` → `null` unless `n >= 20`; `"Of 164 progressive passes and carries: 29 (18%) were in a move that came to a shot · 54 (33%) were followed by his side losing the ball within three more actions · 81 (49%) were in moves that did neither."` (rounding: `Math.round(shot/n*100)`).
  - `pctText(value)` → `"19%"` or `"–"` (value fraction 0–1), delegating to `pct()` from `lib/format.js` for numeric formatting; `sharePct(value)` → whole number or null.
  - `xgText(xg)` → `"0.75"` (2 decimals) or `"no xG yet"` when `xg == null`; `xgKnownText(known, total)` → `"known for 2 of 3"`; `summaryForKind(summary, key)` → `summary.combined` when `key === "progact_shot_pct"`, else `summary.items.find(i => i.key === key) || null`.
  - `niceAxisMax(value)` → fraction axis max from `[0.05, 0.1, 0.2, 0.25, 0.5, 0.75, 1]` first ≥ value (0/negative → 0.05).
  - `stripPositions({ his, p25, median, p75, best }, axisMax)` → `{his, best, median, bandLeft, bandWidth}` as 0–100 percentages clamped, `bandLeft/bandWidth` null when p25/p75 missing, each marker null when missing; `best`/`his` accept fractions; positions are `fraction / axisMax * 100` clamped to 0..100 (`0.25` with `axisMax 0.5` → `50`).
  - `baselineLine(baseline, { groupLabel, view = "shot" })` receives the **complete** baseline object (kind), resolves `viewOf(baseline, view)` → e.g. `"Typical midfielder 16% · Best in league 44% (Name)"`; role missing → `"Best in league 44% (Name)"`; league missing → `"Typical midfielder 16%"`; both missing → `"Not enough qualified players yet"`; null baseline → null.
  - `baselineTitle(baseline, { groupLabel, view = "shot" })` → tooltip text with role best (name, share, volume), league leader (name, team, share, volume) and `qualificationText(baseline)`; returns `""` when both pools missing.
  - `baselineSentence(baseline, { groupLabel, view = "shot" })` → `"Midfielders: typical 16% · best 38% (Name, 23 of 60) · League: typical 14% · best 44% (Name, 22 of 50) · 286 qualified (min. 15)"`; a missing pool says `"not enough qualified players"`; includes `(min. N unit)` from `baseline.min_attempts`/`unit`; appends `" · lower is better"` when `view === "lost"`.
  - `qualificationText(baseline)` → `"min. 15 progressive passes"`; `leaderVolume(entry, unit)` → `"22 of 50 progressive passes"` using `entry.shot ?? entry.lost` and `entry.n`; `viewOf(baseline, view)` → `baseline?.[view] ?? null`; `hisText(view, baseline)` → `"24 of 125 · 19%"`, `"–"` when `view.his.n === 0` or the view is missing; `qualifiedNote(view, baseline)` → `null` when qualified; `"no {unit} yet"` when `his.n === 0`; `"not ranked: needs the event-minute pool and at least 15 progressive passes"` when not qualified; when qualified but no percentile exists (lost views without a registry metric) the caller shows `–`.
  - `posLabel(group)` → `{ATT: "Attacker", MID: "Midfielder", DEF: "Defender", GK: "Goalkeeper"}[group] || group`; `groupNoun(groupLabel)` → singular lowercase (`"Midfielder"` → `"midfielder"`), `groupPlural` → + "s".
- [ ] **Step 1: Write failing tests** in `tests/js/outcomes.test.mjs` with `node:test`/`assert/strict`:
  - `kindCounts` for `{counters: {total: ["prog"], shot: ["prog_shot"], lost: ["prog_lost"]}}` with `{prog: 125, prog_shot: 24, prog_lost: 43}` → `{n:125, shot:24, lost:43, other:58, shotShare:0.192, lostShare:0.344, otherShare:0.464}`; combined kind with arrays; no-lost kind gives `lost: null, lostShare: null, other: n - shot`; missing counters all zeros.
  - `breakdownText` exact strings for the four cases (lost counted, no lost, `n = 4` no percentages, `n = 0` → `""`); fallback old item `{n: 10, shot: 2, lost: null}` renders `10 total — 2 came to a shot (20%) · 8 did not come to a shot (80%)`.
  - `combinedText` returns `null` for `n < 20` and the exact sentence for `{n: 164, shot: 29, lost: 54, other: 81}`.
  - `baselineLine` / `baselineTitle` / `baselineSentence` / `qualificationText` / `leaderVolume` exact strings incl. missing role/league/pool and lost view; complete baseline object input.
  - `niceAxisMax(0) === 0.05`, `niceAxisMax(0.44) === 0.5`, `niceAxisMax(0.8) === 1`; `stripPositions` maps his `0.25` to **50** with axisMax 0.5; clamps > max to 100; band `{bandLeft: 25, bandWidth: 50}` for p25 0.125/p75 0.375 (axis 0.5); missing p25/p75 → null band; null his/best → null.
  - `hisText` (incl. `n == 0` → `"–"`), `qualifiedNote` (`n == 0` → `"no {unit} yet"`, not qualified message, qualified → null), `pctText(null) === "–"`, `posLabel`, `groupNoun`, `summaryForKind` edges; `xgText(null) === "no xG yet"`, `xgText(0.75) === "0.75"`, `xgKnownText(2, 3) === "known for 2 of 3"`.
- [ ] **Step 2: Run test to fail**: `node --test tests/js/outcomes.test.mjs` → FAIL (module not found).
- [ ] **Step 3: Implement `lib/outcomes.js`** (pure, no DOM imports).
- [ ] **Step 4: Run tests**: `node --test tests/js/outcomes.test.mjs` and `npm test` → PASS (modules test validates imports/exports).
- [ ] **Step 5: Commit**:
```bash
git add src/app/web/js/lib/outcomes.js tests/js/outcomes.test.mjs
git commit -m "feat(web): pure outcome wording and reference-strip helpers"
```

---

### Task 6: Detailed OutcomeBars, shared OutcomeCard, Profile card wiring

**Files:**
- Modify: `src/app/web/js/charts/bars.js` (`OutcomeBars` opt-in `detailed`)
- Create: `src/app/web/js/ui/outcomes.js` (`OutcomeCard`, `ReferenceStrip`)
- Modify: `src/app/web/js/pages/player.js` (remove local `Outcomes`, import `OutcomeCard`, use baselines + tab link; leave other tabs)
- Modify: `src/app/web/css/components.css`, `src/app/web/css/pages.css`
- Test: `tests/js/outcomes.test.mjs` (if adding helper checks), `tools/e2e.mjs`

**Interfaces:**
- Consumes: `lib/outcomes.js` helpers, existing `OutcomeBars`, `Card`, `Segmented`, `Select`, `Stat`, `EmptyState`, `Info`, `Skeleton`, `useApi`, `setQuery`.
- Produces:
  - `OutcomeBars({ rows, minN = 5, peers = "", solid = "came to a shot", hatched = "did not", detailed = false, view = "shot" })`: default output unchanged; with `detailed` each row renders `breakdownText(normalizeItem(row))` in `<span class="ob-breakdown xsmall muted">` (grid-column 1/-1) and, when `row.baseline`, `baselineLine(row.baseline, { groupLabel: row.groupLabel, view })` in `<span class="ob-baseline xsmall muted">` with `title=${baselineTitle(row.baseline, { groupLabel: row.groupLabel, view })}`. The detailed `.ob-num` cell shows only `24 of 125` (no `· %` and no `lost soon` wording — the breakdown line carries those); percentile title: `higher than ${Math.round(pct)}% of role peers with enough event data`; when `pct == null` and `row.pctSuppressed` show muted "not ranked". Legend in detailed mode: solid `came to a shot`; dark `lost within 3 actions` when any row has `lost != null`; hatch `neither` when all rows have lost, `did not come to a shot` when none do, else `neither / did not come to a shot`.
  - `OutcomeCard({ o, events, groupLabel, title = "What his actions led to", sub, coverage, action, showAction = true, onOpen, id, view = "shot" })` in `ui/outcomes.js`: returns null when `!o || !o.items?.length`. Renders Card with detailed OutcomeBars on `o.items` excluding `move_shot_pct`. Row `pct` is computed from baselines when present: `const b = o.baselines?.[x.key]; const pct = b ? (b[view]?.his?.qualified ? b[view].his.pct : null) : x.pct;` with `pctSuppressed = Boolean(b && pct == null)`; rows include `baseline: b` (the **complete** baseline object, not `.shot`), `groupLabel`, `view`, `note: x.estimate ? "(estimate)" : ""`. Sidebar: `combinedText(o.combined)`; move item percentile also gated by `o.baselines?.move_shot_pct` (fallback `x.pct`); moves line `Moves he was part of: 438 — 63 came to a shot (14%, 60th pct)` (pct optional) followed by its inline baseline line + title from `o.baselines?.move_shot_pct` (`baselineLine`/`baselineTitle` with `view="shot"`); `Moves that ended with him losing the ball: 67 · 8.1 per 90 of event minutes` with `moves_summary?.lost_pctile` tooltip; `Opponents' moves he ended: ...` with `moves_summary?.broken_pctile`; visible note (spec §5), coverage line when passed, and action link/button "Match by match and league comparison →" calling `onOpen` when `showAction` (or rendering `action`). Subtitle uses `events.matches` (`events.minutes` for per-90) and says the bar's length is how often he did it (volume).
  - `ReferenceStrip({ his, p25, median, p75, best, name, unit, lowerIsBetter = false })` where `his` and `best` are fractions and `name` is the league leader's name: uses helpers `niceAxisMax`/`stripPositions`; renders `.ref-strip` with track, band, median tick, `Him` marker, `Best` marker, scale ends `0%` and `axisMax%`, caption with `Him` and best name/share, `role="img"` + `aria-label` including lower-is-better; renders only when `his != null || best != null || p25 != null` (axis floor still applies when all are 0).
  - `player.js`: `Outcomes` component removed; profile renders `<${OutcomeCard} o=${detail.outcomes} events=${detail.events} groupLabel=${detail.group_label} onOpen=${() => setQuery({ tab: "outcomes" })} />`; keep tab list unchanged in this task (registered in Task 7); remove now-unused `OutcomeBars` import; keep `PercentileBars`.
- [ ] **Step 1: Add e2e checks** in `tools/e2e.mjs` after the Player profile checks (demo server pinned `--today 2027-03-10` per the script header):
  - Helper `eventPlayer()`: `fetch(`${base}/api/players?leagues=EPL&min_minutes=1`)` (default `seasons=auto`), pick an outfielder (`group !== "GK"`) with `ev_minutes > 0` (prefer the first with `ev_in_pool`), return its `id`. Use this player for both Profile and tab checks.
  - "profile actions card explains what followed each action": before `go("/player/"+id)` install `const outcomeCalls = []; page.on("request", (r) => { const u = new URL(r.url()); if (u.pathname.startsWith("/api/player/") && u.pathname.endsWith("/outcomes")) outcomeCalls.push(u.pathname); });` then go and wait for `.outcome-card .ob-breakdown`. Assert `.outcome-card` text matches `/\d+ total — \d+ came to a shot \(\d+%\)/` and `/lost within 3 actions/`, contains "length" / "how often he did it", a baseline `.ob-baseline` matching `/Typical \w+ \d+% · Best in league \d+% \(.+\)/`, the combined sentence pattern when present, and the action button/link text "Match by match and league comparison"; assert `outcomeCalls.length === 0` (Profile never requests `/outcomes` before the tab opens); `await noBug()` and `expect(consoleErrors.length === 0, "console errors: " + consoleErrors.join("; "))`.
  - Note e2e runs against the demo world with `demo_events=True`, so event data exists after the feed; use `--only "profile actions card"` for iteration.
- [ ] **Step 2: Run check to see it fail** (server running demo): `node tools/e2e.mjs --base http://127.0.0.1:8765 --only "profile actions card"` → FAIL (no `.ob-breakdown`, no baselines).
- [ ] **Step 3: Implement** bars detailed mode, `ui/outcomes.js`, player.js wiring, CSS:
  - `components.css`: `.ob-row.detailed`, `.ob-breakdown, .ob-baseline { grid-column: 1 / -1; }`, phone layout keeps breakdown readable.
  - `pages.css`: `.outcome-note`, `.ref-strip`, `.ref-track`, `.ref-band`, `.ref-median`, `.ref-best`, `.ref-him`, `.ref-caption`, `.ref-scale`, `.ob-baseline` muted styles; light/dark use existing tokens.
- [ ] **Step 4: Run tests**: `npm test`, then e2e check above → PASS; visually check the profile card on demo (`node tools/shoot.mjs` or browser screenshot).
- [ ] **Step 5: Commit**:
```bash
git add src/app/web/js/charts/bars.js src/app/web/js/ui/outcomes.js src/app/web/js/pages/player.js src/app/web/css/components.css src/app/web/css/pages.css tools/e2e.mjs
git commit -m "feat(web): explicit profile outcome breakdown and inline baselines"
```

---

### Task 7: "Actions led to" tab

**Files:**
- Create: `src/app/web/js/pages/player-outcomes.js`
- Modify: `src/app/web/js/pages/player.js` (tab registration + render)
- Modify: `src/app/web/js/ui/common.js` (`Segmented` gains disabled option support: option `{value, label, disabled, title}` renders `<button disabled=${opt.disabled} title=${opt.title}>`; existing callers unchanged)
- Modify: `src/app/web/css/pages.css` (comparison rows, strips, small-share fade, his row/place, muted rows)
- Test: `tools/e2e.mjs`

**Interfaces:**
- Consumes: endpoint `/api/player/{id}/outcomes` (Task 4), `ui/outcomes.js` (`OutcomeCard`, `ReferenceStrip`), `lib/outcomes.js`, `DataTable`, `useApi`, `useLocation`, `setQuery`, `Card`, `EmptyState`, `Skeleton`, `Segmented`, `Select`, `Stat`, `Notice`, `Tip`.
- Produces: `export function PlayerOutcomes({ id, profile })` where `profile` is the Profile payload (`profile.scope`: `league`, `seasons`, `note`); inside use `const d = q.data` for the endpoint response (do not shadow the prop). `player.js` registers `"outcomes"` in the valid `tab` list and `tabs` array (`{ value: "outcomes", label: "Actions led to" }` after Profile) and renders `<${PlayerOutcomes} id=${id} profile=${d} />` when `tab === "outcomes"`.

- [ ] **Step 1: Add e2e checks** in `tools/e2e.mjs` under Player (reuse `eventPlayer()` helper; demo server pinned `--today 2027-03-10`):
  - "actions led to tab reconciles and compares with the league": open profile for the event-data player, capture the Profile `.ob-breakdown` text for the first row, click the card's "Match by match and league comparison" → URL contains `tab=outcomes` and `.tabs button` "Actions led to" active; wait for summary `.outcome-card`; assert summary text contains the same breakdown line as Profile; record the Total cell of the first match row, change kind `<Select>` to "Progressive carries" and assert the Total cell **value** changes; match table rows > 3, at least one `.small-share` where a kind has < 5 actions in a match (or skip if none), `.table-total` footer present; "His impact on each match" card has tiles and banded table headers "Share of his side's shots", "Share of his side's known xG", "Shots (unique)" and body text includes `known for` or `no xG yet`; "Compared with the league" card has `.ref-strip` count ≥ 4 (shot view) with baseline sentences matching `/qualified \(min\. \d+ /` and a named best `/best \d+% \(.+/`; toggle to "Lost within 3 actions" → `.ref-strip` rows reduce to 4 and the moves row disappears; "League leaders" table rows ≤ 10, has `.his-row` or `.his-place` text; select "Crosses (attempts)" while lost is active → the lost option is disabled (has `disabled` + title) and the leaders table shows shot view; `await noBug()` and `expect(consoleErrors.length === 0, ...)`.
  - "an event row without a match page has no report link": on the same tab (after the previous check or fresh), intercept `**/api/player/*/outcomes*` and clone the response with one extra row `{...firstRow, i: 999, match_id: null, round: null, page: false, date: "2020-01-01", opp: "No Link FC", opp_short: "NLF", events: true, counters: {...firstEventRow.counters}, impact: firstEventRow.impact}`; go/reload the tab, find the row containing "No Link FC" and assert it has no `Match report` link (`a.link` count 0 in that row); `unrouteAll({ behavior: "ignoreErrors" })`.
  - "actions led to tab empty state when no events": use `await fresh()` (fresh context so `useApi` cache is empty), intercept `**/api/player/*/outcomes*` to return `{available: false, reason: "No event data has been stored for this league and season yet. The Data page shows what is being fetched.", scope: {league: "EPL", seasons: [2020], labels: ["2020/21"], note: null}, player: {name: "Test"}}`, open the player profile, click the "Actions led to" tab, expect EmptyState text with "No event data" and link "Open the Data page"; `unrouteAll({ behavior: "ignoreErrors" })`.
- [ ] **Step 2: Run e2e to fail**: `node tools/e2e.mjs --base http://127.0.0.1:8765 --only "actions led to tab"` → FAIL (tab missing).
- [ ] **Step 3: Implement `pages/player-outcomes.js`** per spec §6:
  - Load: `const q = useApi(`/api/player/${id}/outcomes`, { league: profile.scope.league, seasons: profile.scope.seasons }, { keepPrevious: false });` then `const d = q.data;`. States: error → Card + `EmptyState` (title "This view could not load", message); loading no data → Skeleton `h=420`; `!d.available` → Card with `EmptyState title="Nothing to show yet" text=${d.reason} action=<a class="btn quiet" href="#/data">Open the Data page</a>`; `d.scope.note` → Notice.
  - Summary: `OutcomeCard` with `o={{ ...d.summary, baselines: d.baselines }}`, `events={{ minutes: d.player.minutes, matches: d.player.matches }}`, `groupLabel=${d.player.group_label}`, `coverage` line from `d.coverage`: `Event data covers ${d.coverage.roster_events} of his ${d.coverage.appearances} appearances${d.coverage.no_events ? ` (${d.coverage.no_events} without event data are shown as "no event data")` : ""}.` plus when `d.coverage.event_only > 0`: `Plus ${plural(d.coverage.event_only, "match", "matches")} from the event log without a stored lineup page.`; `showAction=${false}`.
  - Kind from URL: `const kinds = d.kinds; const ok = kinds.some(k => k.key === query.ok) ? query.ok : (kinds.find(k => (summaryForKind(d.summary, k.key)?.n || 0) > 0)?.key || kinds[0].key);` `setOk(k) => setQuery({ ok: k === defaultKind ? null : k })`. `oc = query.oc === "lost" ? "lost" : "shot"`; `setOc(v) => setQuery({ oc: v === "shot" ? null : v })`. Leaders kind defaults to `ok`; when `oc === "lost"` and the selected kind has no lost counter (`!k.counters.lost`), leaders show the shot view and the lost option is rendered disabled (`Segmented` option `{value:"lost", disabled:true, title:"Lost within 3 actions is not counted for " + k.label}`); comparison card always has both toggles enabled.
  - Match-by-match card: DataTable with rows `d.matches`, columns Season (only if `d.scope.seasons.length > 1`), Date, Opponent (`vs/at` + opp), Result (`W/D/L` or "–"), Min, Total, Came to a shot, Share (faded `.small-share` when `n < 5`, title "Too few to read a share from"), Lost within 3 actions (only when kind has lost; "–" if no events), Neither / Did not come to a shot, Match report link (only `m.match_id`); every derived column has an explicit numeric `value` function (e.g. `value: r => counts(r)?.n ?? null`) so sorting works; rows with `events: false` render `no event data` in Total cell and muted "–" elsewhere; footer `<div class="table-total xsmall">` with season totals from summary item/combined (`summaryForKind`) using `breakdownText`; `rowKey=${r => r.i}`; caption.
  - Impact card: 4 `Stat` tiles (`Shots from his moves`, `xG from his moves` value `xgText(xg)` with sub `xgKnownText(xg_known, shots)`, `Share of his side's shots` with "team context" sub, `Moves lost / ended per 90` using `d.player.minutes` and top-level `d.summary.lost` / `d.summary.broken`); DataTable banded columns with numeric `value` accessors: band "Match" (Date, Opponent, Result, Min, Season if multi), band "Moves he was part of" (`Moves` `mv_in`, `Moves → shot` `mv_shot_in`, `Shots` impact.shots, `xG` `xgText(impact.xg)` with `xgKnownText(impact.xg_known, impact.shots)` subtitle/title), band "Team context" (`Share of his side's shots`, `Share of his side's known xG` as `pctText` or "–" with title including both known counts), band "Lost and won" (`Moves he lost`, `Opponents' moves he ended`), report link only when `m.match_id`; event-less rows muted with "no event data"; `rowClass` muted; card note about whole-match team totals and moves vs unique shots.
  - "Compared with the league" card: header actions `Segmented` (`Came to a shot` / `Lost within 3 actions`); for each baseline kind in order: `view = baseline[oc]`; skip when null; row: label (+ "(estimate)"), `hisText(view, baseline)`, percentile (`view.his.qualified && view.his.pct != null ? ${ordinal(Math.round(pct))} pct : qualifiedNote(view, baseline) || "–"`) with title role peers, `ReferenceStrip` built from `view.league` (p25, median, p75, best.value / best) + `view.his.value`, name=`view.league?.best?.name`, `lowerIsBetter=${oc === "lost"}`, baseline; baseline sentence `baselineSentence(baseline, { groupLabel: d.player.group_label, view: oc })`; all seven rows (shot view incl. moves) / four (lost view) rendered even when his n is 0.
  - "League leaders" card: pickers `Select` (kinds, `ok`) + `Segmented` small toggle for outcome; when current kind has no lost counter the lost option is disabled with the title; otherwise `oc` toggles. Effective view `lv = oc === "lost" && baseline.lost ? "lost" : "shot"`. Table columns Rank, Player (`playerHref(e.id, { league: d.scope.league, season: Math.max(...d.scope.seasons), span: d.scope.seasons.length > 1 ? d.scope.seasons.length : undefined })`), Team, Role (`posLabel(e.group)`), Share `pctText(e.value)`, Volume `leaderVolume(e, baseline.unit)`; numeric `value` accessors; `rowClass=${r => r.is_player ? "his-row" : ""}`; if `leaders` present and player qualified but not in leaders → `.his-place` footer line `His place: 37th of 286 · 19% (24 of 125)`; if not qualified → "Not ranked: needs the event-minute pool and at least N unit"; if league pool null → "Not enough qualified players yet"; note per spec §6.5.
  - CSS for `.cmp-row`, `.cmp-his`, `.cmp-pct`, `.cmp-sentence`, `.ref-strip` details, `.small-share`, `.his-row`, `.his-place`, `.table-total`, `.row-muted`; phone layout stack comparison rows.
  - Register tab in `player.js` (valid list + tabs array + conditional render).
- [ ] **Step 4: Run tests**: `npm test`; e2e checks `--only "actions led to tab"` plus existing Player e2e checks; visual screenshot light/dark/phone.
- [ ] **Step 5: Commit**:
```bash
git add src/app/web/js/pages/player-outcomes.js src/app/web/js/pages/player.js src/app/web/css/pages.css tools/e2e.mjs
git commit -m "feat(web): Actions led to player tab with match impact and league comparison"
```

---

### Task 8: Documentation and final verification

**Files:**
- Modify: `docs/features.md`, `docs/architecture.md`, `docs/data.md`, `src/app/web/js/pages/guide.js`, `src/app/web/js/lib/help.js`
- Verify: full test suite, lint, e2e, visual check

- [ ] **Step 1: Update docs**
  - `docs/features.md`: "Volume against end product" paragraph — explicit total/came-to-a-shot/lost/neither breakdown, bar length is volume, baselines, new "Actions led to" tab (match-by-match, impact, Compared with the league, league leaders); note Understat is the sole xG source and WhoScored match documents contain no xG.
  - `docs/architecture.md`: add `analytics/player_outcomes.py`, `/api/player/{id}/outcomes` and `PlayerPage.outcomes` to the player/analytics/API sections; note memoisation version and `fill.pages`/`matchbook.pages` split (gold backbone from stored gold matches; Understat-only xG reader).
  - `docs/data.md`: outcome definitions (came to a shot, lost within 3 actions, neither; moves vs unique shots), baseline qualification (ev_c + ev_in_pool + role + min attempts; 8-peer minimum; role vs league; raw rank vs shrunk percentile), WhoScored no-xG note.
  - `guide.js`: update split-bar card with three-part legend, baselines, new tab, and the "not a success rate" note. `help.js`: add FEATURES entry "Actions led to, match by match".
- [ ] **Step 2: Run the full verification**
```bash
uv run pytest -q
uv run ruff check src tests
uv run mypy src
npm test
```
(If ruff reports pre-existing unrelated issues, report them; fix only issues introduced by this branch.)
- [ ] **Step 3: Run e2e against a fresh demo server**:
```bash
uv run prem serve --demo --no-open --port 8765 --today 2027-03-10 &
# wait until /api/health answers
node tools/e2e.mjs --base http://127.0.0.1:8765
# optional visual: node tools/shoot.mjs --base http://127.0.0.1:8765
```
Stop the demo server afterwards. Also run the profile/outcomes e2e on a copy of real data if convenient (read-only copy; never write the live `.prem-data/prem.sqlite`).
- [ ] **Step 4: Independent review of the implementation diff with GPT-6.3 Astra (high)** via `subagent` model `openai/gpt-6.3-astra#high`, giving it `git diff 105dd51..HEAD -- src tests tools` context and asking for bugs/regressions against the spec; address any valid findings with tests, then re-run verification.
- [ ] **Step 5: Commit** docs and any review fixes:
```bash
git add docs/features.md docs/architecture.md docs/data.md src/app/web/js/pages/guide.js src/app/web/js/lib/help.js
git commit -m "docs: document actions-led-to breakdown, tab and league baselines"
```
