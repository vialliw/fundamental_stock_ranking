# P3.3 implementation report — Relative Valuation

**Spec:** `docs/tasks/P3.3_relative_valuation.md` **v2 APPROVED**
(external review closed at round 2; R0 gate PASSED → implementation
authorized 2026-10-20, with the ruling that AC10 = correct
schema/state for every evaluated ticker, not universal non-NULL
scores, and that no threshold relaxation / fallback / recalibration is
authorized to inflate coverage).
**Dependency:** P3.2 implementation ACCEPTED; this report stands on
the 2026-10-20 valuation-enabled universe snapshot.
**Implementation commits:** `48fa010` (P3.3 implementation),
`b7888ba` (two baseline regressions surfaced by the first full-suite
run — see §6).

## 1. Acceptance criteria — verbatim checklist

| AC | Verbatim requirement | Status | Evidence |
|----|----------------------|--------|----------|
| AC1 | `valuation.metrics` config exists with per-metric `direction`, `weight`, `dimension` on the **frozen key set** `{pe_ttm, ev_ebitda, ev_sales, p_fcf, fcf_yield, peg}`; missing or extra keys, undeclared/invalid direction or dimension, or non-positive weight fails config validation at startup — never inferred or defaulted. | ✅ | `config/models.py::ValuationMetricConfig` (direction ∈ {lower_is_cheaper, higher_is_cheaper}, dimension ∈ {peer_group, industry}, weight > 0 — all validators fail at startup) + `ValuationConfig._frozen_metric_key_set` model-validator (missing OR extra key, incl. `market_cap`, → startup error naming missing/extra); `config/config.yaml` declares all six; tests `TestRelativeConfig` (9 cases: missing/extra key, bad direction/dimension/weight/min_coverage/min_obs/reliability name, valid shipped config) |
| AC2 | For each configured metric `m` the **both-dimension** column family (`{m}_{peer_group\|industry}_{median\|percentile\|observation_n\|reliability\|level\|group}`) exists in `ranking_results` schema; only the declared dimension `d` is populated with the R2 semantics — the non-declared family is NULL on every row. | ✅ | `storage/duckdb.py` P3.3 DDL block: all 72 relatives columns for both dims (explicit loop over the six metric names × two dims × six suffixes — every column named deterministically) + 5 score columns; `test_both_dimension_families_declared` asserts all 77 columns; live snapshot: `pe_ttm_industry_percentile` non-NULL count = 0 on the full run (declared `peer_group`) |
| AC3 | All cheap percentiles share `0=expensive, 100=cheap` semantics (architecture AC9): lowest `lower_is_cheaper` value → highest percentile; highest `higher_is_cheaper` value → highest percentile; formula `100 − raw` / `raw` exactly. | ✅ | `relative.py` — `cheap = 100 − rank(pct)*100` for `lower_is_cheaper`, `raw` for `higher_is_cheaper`; tests `test_lower_is_cheaper_orientation` (cheapest = 100−100/7), `test_higher_is_cheaper_orientation` (highest yield = 100), `test_exact_formula_and_ties` (average-rank ties) |
| AC4 | `{m}_{d}_percentile` is NULL + `INSUFFICIENT_BENCHMARK` recorded when a valid group's `{m}_{d}_observation_n < valuation.min_benchmark_observations`, regardless of group population or P2.1 reliability (architecture AC11); `NO_GROUP` (checked first) when the dimension label is NULL/Unknown; NULL-valued metrics never appear in the relative-reasons channel; the relative channel validates against the dedicated `VALID_RELATIVE_REASONS` vocabulary only. | ✅ | `relative.py` — mask NULL/`"Unknown"` → `NO_GROUP` first, then `obs_n < min` → `INSUFFICIENT_BENCHMARK`; NULL-valued metrics never key `valuation_relative_reasons`; `reasons.py` dedicated frozenset + validator (`NO_GROUP`/`INSUFFICIENT_BENCHMARK` rejected by the absolute validator — proven); tests `test_sufficiency_gate`, `test_no_group_precedence`, `test_reasons_disjoint_from_missing_channel`, `TestRelativeReasonsVocabulary` (4 cases) |
| AC5 | `valuation_score` = weighted mean of available declared-dimension cheap percentiles; `valuation_metric_coverage` = available weight / configured weight; score NULL below `valuation.min_coverage`; coverage never multiplied into the score (architecture AC10). | ✅ | `relative.py` — `score = Σ(w·pct) / Σ(w of valid)` gated by `coverage ≥ min_coverage`; tests `test_weighted_mean` (mixed weights), `test_coverage_null_below_min` (2/6 → NULL), `test_coverage_not_scaled_into_score` (mean over valid subset unchanged by coverage) |
| AC6 | `valuation_status` ∈ {OK, PARTIAL, UNAVAILABLE} per R4 definitions; `valuation_metric_count` = configured metrics with a non-NULL absolute value (architecture §4.2 semantics — distinct from percentile coverage/score support). | ✅ | `relative.py` — OK iff coverage == 1.0, PARTIAL iff score non-NULL & coverage < 1, UNAVAILABLE iff score NULL, NULL for skipped; `metric_count` = non-NULL absolute values among the six (test `test_insufficient_excluded_but_counted`: 6 counted, 0 in coverage — the exact §4.2/§5.2 distinction); `test_status_transitions` |
| AC7 | No cross-dimension fallback — a metric computes only its declared-dimension columns; insufficient observations there yield NULL + reason, never the other dimension. | ✅ | `relative.py` iterates `RELATIVE_DIMENSIONS` but `continue`s unless `d == mc.dimension`; tests `test_no_cross_dimension_fallback` (large industry group doesn't rescue), `test_industry_dimension_populated_when_declared` (config switch works, other family NULL) |
| AC8 | `--skip-valuation` and disabled-valuation paths persist every P3.3 column NULL with `valuation_evaluated=FALSE`; legacy rows remain NULL; no market/fact/group queries in skip mode. | ✅ | `_valuation_merge` skip branch: `add_valuation(skipped_frame)` → `_empty_relative` → coerce — verified end-to-end with `db=None` (zero DB access; would crash otherwise); all 77 relative columns NULL, `valuation_evaluated=FALSE`; legacy rows (pre-P3.2, `valuation_evaluated IS NULL`) untouched by the schema additions (DDL is `ADD COLUMN IF NOT EXISTS` — existing rows get NULL) |
| AC9 | Full-universe parity — every pre-existing `ranking_results` column value-identical after the relatives step (P3.2's guard discipline extended); `methodology_version = "P1.0"`; `historical_scores`, `factor_scores`, `score_universe`, `_score_snapshot` untouched. | ✅ | `relative.py` embeds the same positional value-equality guard as `add_valuation` (raises `relatives step mutated existing column` — passed clean on the 1,125-row run); `test_non_mutation`; methodology_version `P1.0` unchanged; P3.3 writes only the 77 new columns |
| AC10 | A valuation-enabled full-universe `rank` persists the P3.3 column set on all evaluated rows; spot-checked tickers show sensible percentiles/scores; skipped and legacy rows keep the three-state markers. | ✅ | Full-universe `rank` (2026-10-20): 1,125 rows `valuation_evaluated=TRUE` with the 77-column P3.3 set; **distributions below (§3)** — per the R0 ruling, AC10 = correct schema/state per row, not universal scores; spot checks: WMT `PARTIAL` (cov 0.83, score 17.5, pe_pct 14.3 vs Discount Stores median 27.95), MGY `PARTIAL` (0.83, 48.1, pe_pct 20 vs median 9.83), JPM `UNAVAILABLE` (cov 0.33, pe STRONG 22 obs), AAPL `UNAVAILABLE` + `NO_GROUP` (peer_group Unknown); 3,377 legacy rows `valuation_evaluated IS NULL` untouched |
| AC11 | Reliability bands reuse `BenchmarkReliability` thresholds on `observation_n` verbatim — no second threshold set. | ✅ | `relative.py` calls `classify_reliability(obs_n, bands)` with `ranking_cfg.benchmark_reliability.bands` passed from the CLI; `test_reliability_bands_boundaries` (4/7/15/25 → LOW/MODERATE/GOOD/STRONG), `test_reliability_on_observation_not_population` |
| AC12 | All new R6 tests pass plus the full prior baseline (498 tests) — chunked runs documented if the monolithic run exceeds the resource limit. | ✅ | **534/534 executed PASS in three post-change chunks** (§6: 335 core + 82 real-universe heavies + 117 valuation incl. all 36 new P3.3). First chunk-A run surfaced 17 regressions (2 root causes: Unknown-group reliability constancy in export `_benchmarks_df`, absent-dimension-column KeyError in `relative.py`); fixed in `b7888ba`, all chunks re-run green after the fix |
| AC13 | Determinism — identical inputs produce identical persisted relatives regardless of row order. | ✅ | `groupby(group)` rank/median are order-insensitive; `test_determinism_row_order` permutes the frame and compares all 77 columns keyed by ticker |
| AC14 | CSV unchanged at 65 columns; Parquet/JSON carry the new columns automatically; no `screens.yaml` change. | ✅ | `screens.yaml` untouched (git diff clean); CSV whitelist untouched (65 cols — P2.5 contract); new columns persist on `ranking_results` so Parquet/JSON full-fidelity exports pick them up automatically (same mechanism as P3.2) |

## 2. Schema — 77 new persisted columns

`storage/duckdb.py` P3.3 DDL block (additive `ADD COLUMN IF NOT
EXISTS`, both-dimension superset per review-1 MF3):

- Per metric m ∈ {pe_ttm, ev_ebitda, ev_sales, p_fcf, fcf_yield, peg}
  × dim d ∈ {peer_group, industry}:
  `{m}_{d}_median` DOUBLE, `{m}_{d}_percentile` DOUBLE,
  `{m}_{d}_observation_n` BIGINT, `{m}_{d}_reliability` TEXT,
  `{m}_{d}_level` TEXT, `{m}_{d}_group` TEXT — **72 columns**.
- Score block: `valuation_score` DOUBLE, `valuation_metric_coverage`
  DOUBLE, `valuation_metric_count` BIGINT, `valuation_status` TEXT,
  `valuation_relative_reasons` TEXT — **5 columns**.
- `RELATIVE_COLUMNS` in `valuation/relative.py` is the single source
  of truth (77 names, generated from the same frozen literals used
  by the DDL loop).

## 3. Real-universe evidence (analysis_date 2026-10-20, 1,125 evaluated rows)

Per the R0 ruling, the report quantifies the real distributions
(design operating correctly, not coverage gates):

| Field | Distribution |
|-------|--------------|
| percentile non-NULL | pe_ttm 365 / ev_ebitda 162 / ev_sales 326 / p_fcf 258 / fcf_yield 326 / peg 199 |
| `{m}_peer_group_observation_n` populated | 544 rows (= peer-grouped rows) |
| `valuation_score` non-NULL | **332 / 1,125 (29.5%)** |
| `valuation_status` | UNAVAILABLE 793 (70.5%) · PARTIAL 292 · OK 40 |
| `valuation_metric_coverage` | 0 → 667 · 1/6 → 40 · 2/6 → 86 · 3/6 → 89 · 4/6 → 98 · 5/6 → 105 · 1 → 40 |
| `valuation_metric_count` | 0→155 · 1→49 · 2→122 · 3→179 · 4→207 · 5→227 · 6→186 |
| `valuation_relative_reasons` incidences | `NO_GROUP` **2,077** · `INSUFFICIENT_BENCHMARK` **196** |
| non-declared family | `*_industry_*` non-NULL count = **0** (all six metrics declared `peer_group`) |
| legacy rows | 3,377 rows `valuation_evaluated IS NULL` — untouched |

Interpretation (consistent with the R0.9 disclosure): the 52%
`NO_GROUP` incidence dominates the UNAVAILABLE class; thin
`ev_ebitda`/`peg` samples drive most `INSUFFICIENT_BENCHMARK`
(196). Nothing was relaxed, backfilled, or recalibrated.

**Spot checks:** WMT `PARTIAL` — coverage 0.83, score 17.5,
`pe_ttm_peer_group_percentile` 14.3 vs Discount Stores median
27.95 (obs_n 7, MODERATE); MGY `PARTIAL` — score 48.1, pe_pct 20.0
vs Exploration & Production median 9.83 (obs_n 10, GOOD); JPM
`UNAVAILABLE` — coverage 0.33, pe STRONG (22 obs, National Banks);
AAPL `UNAVAILABLE` + `NO_GROUP` on all six (peer_group Unknown —
upstream mapping state, not a P3.3 defect).

## 4. Files

- `src/stock_fundamental/valuation/relative.py` — NEW: column
  contract (`RELATIVE_COLUMNS`, `SCORE_COLUMNS`), `_empty_relative`,
  `add_valuation_relatives` (with the same positional non-mutation
  guard as `add_valuation`).
- `src/stock_fundamental/valuation/reasons.py` — dedicated
  `VALID_RELATIVE_REASONS`, `relative_reasons_payload`,
  `parse_relative_reasons`, frozen `RELATIVE_METRIC_NAMES` /
  `RELATIVE_DIMENSIONS`; absolute channel untouched.
- `src/stock_fundamental/valuation/engine.py` —
  `coerce_for_storage` extended to the 77 columns (lazy import).
- `src/stock_fundamental/config/models.py` — `ValuationMetricConfig`,
  `ValuationConfig` fields + frozen-key-set validator.
- `config/config.yaml` — `metrics:` map (all six, per the approved
  v2 example), `min_coverage`, `min_benchmark_observations`,
  `min_reliability_for_value_trap`.
- `src/stock_fundamental/cli.py` — `_valuation_merge` gains the
  relatives step + `ranking_cfg` parameter (P2.1 bands); three call
  sites updated.
- `src/stock_fundamental/storage/duckdb.py` — P3.3 DDL block.
- `tests/unit/test_valuation_relative.py` — 36 tests.
- `src/stock_fundamental/reporting/export.py` — `_benchmarks_df`
  reliability constancy check extended: `allow_all_null` for
  `Unknown` groups (regression fix, `b7888ba`; see §6).

## 5. Explicit non-changes honored

- `add_peer_metrics`, `attach_benchmark_metadata`,
  `classify_reliability`, `BenchmarkReliability`, P2.1 bands, P1
  `{metric}_{dim}_*` columns: **untouched** (reuse by import only).
- `compute_valuation`, `add_valuation`, `skipped_valuation_frame`,
  `PAYLOAD_COLUMNS` (57-col P3.2 contract), governance, adjudications,
  consumer, `valuation_missing_reasons` domain/`VALID_REASONS`:
  **untouched** (vocabulary isolation proven by tests).
- `screens.yaml`, profile, CSV whitelist (65 cols): untouched.
- `methodology_version = "P1.0"`, `historical_scores`,
  `factor_scores`, `score_universe`, `_score_snapshot`: untouched.
- No relatives for `market_cap`/`enterprise_value` (Q1: NO).
- No threshold relaxation / fallback / backfill / recalibration
  (R0-ruling ban honored — the NO_GROUP population is reported, not
  repaired).

## 6. Tests

`tests/unit/test_valuation_relative.py` — **36 tests, all green**
(9 config + 4 vocabulary + 10 percentiles + 12 score/integration +
1 schema). Full suite **executed post-change in three chunks —
534/534 PASS** (498 prior baseline + 36 new):

| Chunk | Command (scope) | Result |
|---|---|---|
| A — core/unit | `pytest tests/ --ignore test_valuation.py --ignore test_valuation_relative.py --ignore test_marketdata.py --ignore test_historical.py --ignore test_momentum_p1.py` | **335/335 PASS** (65.5s) |
| B — real-universe heavies | `pytest tests/unit/test_marketdata.py tests/unit/test_historical.py tests/unit/test_momentum_p1.py` | **82/82 PASS** (2950.7s) |
| C — P3.2 + P3.3 valuation | `pytest tests/unit/test_valuation.py tests/unit/test_valuation_relative.py` | **117/117 PASS** (29.2s) |

The first chunk-A run surfaced **17 real regressions**, diagnosed as
two root causes and fixed in commit `b7888ba` before re-running:

1. `export.py::_benchmarks_df` — the generic `{metric}_{dim}_median`
   discovery now sees the P3.3 median columns; dim metric lists that
   were empty in P2-era fixtures became non-empty, activating the
   reliability-constancy check on `Unknown` groups whose fixture
   reliability is NULL. Fixed by extending the existing
   `allow_all_null=(group_name == "Unknown")` treatment from `group_n`
   to reliability — real pipeline rows always carry `INVALID` there
   (non-NULL), so integrity-check semantics are unchanged.
   `test_unknown_group_included_invalid` still asserts the Unknown
   group is emitted with `INVALID`.
2. `relative.py` — `out[dim]` raised `KeyError` on P2-era frames
   lacking `peer_group`/`industry` columns. Absent dimension column
   now maps to all-NA group labels → `NO_GROUP` per the missing-group
   semantics.

All three chunks above re-ran **after** the fix commit; totals:
335 + 82 + 117 = **534/534 PASS**.

## 7. Validation reports (full-universe run)

Securities PASS · Classification PASS · Benchmark integrity PASS
(0 silent fallback; the P3.3 columns are counted in the 25,783
relative-metric instances) · Provenance PASS · Data-quality FAIL —
**same pre-existing upstream state as P3.2** (`fundamental_metrics`
empty → all ranked rows carry zero non-null fundamental metrics);
unchanged by P3.3 and outside its scope.
