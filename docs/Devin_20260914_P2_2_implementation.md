# P2.2 Screening Engine — Implementation Report

Date: 2026-09-14
Task spec: `docs/tasks/P2.2_screening_engine.md` (v2, APPROVED at commit `2ff1757`)
Methodology: unchanged (`methodology_version = "P1.0"`)

## 1. R0 — P1 vocabulary re-verification

Re-checked producing code and the latest stored `ranking_results` snapshot
(`analysis_date = 2026-08-29`, 1125 rows) before implementation:

| Column | Verified vocabulary (producer) | Observed in snapshot |
|--------|-------------------------------|----------------------|
| `quality_status` | EXCEPTIONAL, EXCELLENT, GOOD, AVERAGE, WEAK, POOR, INSUFFICIENT_DATA | all except EXCEPTIONAL |
| `risk_status` | CRITICAL, HIGH_RISK, CAUTION, NORMAL, INSUFFICIENT_DATA | all |
| `quality_trend` | IMPROVING, STABLE, DETERIORATING, INSUFFICIENT_HISTORY | IMPROVING, STABLE, DETERIORATING |
| `quadrant` | HIGH/LOW_QUALITY × IMPROVING/DETERIORATING, INSUFFICIENT_HISTORY | 4 quality quadrants |
| `investment_status` | EXCEPTIONAL, GOOD, WATCH, WEAK, HIGH_RISK, INSUFFICIENT_DATA | all except EXCEPTIONAL |
| `fundamental_bucket` | TOP 1/5/10/20%, MID, BOTTOM 20/10/5/1% | all |
| `*_benchmark_reliability` | INVALID, LOW, MODERATE, GOOD, STRONG | all |

No vocabulary drift versus the approved spec; absent values are data
observations, not producer changes.

## 2. Files changed

| File | Change |
|------|--------|
| `config/screens.yaml` | NEW — eight screens from spec §4.2; `BEST_IN_CLASS` uses `value_from: benchmark_reliability.min_reliability_for_best_in_class` |
| `src/stock_fundamental/config/models.py` | `STATUS_VOCABULARY`, `RELIABILITY_COLUMN_SUFFIX`, `BOOLEAN_SCREEN_COLUMNS`, `ScreenCondition`, `ScreenConfig`, `ScreensConfig` |
| `src/stock_fundamental/config/loader.py` | `load_screens_config()` — validates canonical `{"screens": {...}}` shape |
| `src/stock_fundamental/ranking/screens.py` | NEW — `ScreeningEngine` (`apply_screen`, `apply_all`, `screen_summary`) |
| `src/stock_fundamental/cli.py` | `screen` subcommand (`--date`, `--only`), writes CSV outputs |
| `tests/unit/test_screens.py` | NEW — 58 tests (R5a–R5k) |
| `docs/Devin_20260914_P2_2_implementation.md` | this report |

## 3. Configuration design

- All eight screens live in `config/screens.yaml`; zero thresholds in Python.
- Canonical shape: `screens: {NAME: {description, logic, conditions: [...]}}`
  — the loader validates the root `screens:` key directly
  (`ScreensConfig.model_validate(data)`; no `data.get("screens")` stripping).
- `INSUFFICIENT_DATA` uses `logic: any`; all other screens `logic: all`.
- Condition model: `column`, `op` (`==`, `!=`, `>`, `>=`, `<`, `<=`, `IN`,
  `NOT IN`), exactly one of `value` / `value_from`.
- `value_from` resolves a dotted path on `RankingFullConfig` at engine
  construction (eager fail-fast on bad paths). `BEST_IN_CLASS` thus consumes
  the single-source P2.1 threshold
  `ranking.benchmark_reliability.min_reliability_for_best_in_class`;
  it is not duplicated in `screens.yaml`.
- Load-time validation rejects: boolean columns with ordering/membership ops
  or non-bool values; ordering ops with non-numeric values on numeric columns;
  status values outside the verified P1 vocabulary; unknown
  `BenchmarkReliability` names; `value`+`value_from` together; list values for
  scalar ops and scalar values for `IN`/`NOT IN`.

## 4. Engine behavior

- Screens are independent and overlapping — no exclusivity.
- Every predicate mask is `series.notna() & comparison` — missing values can
  never satisfy any operator, including `NOT IN` and `!=` (bare
  `~isin()`/`!=` would wrongly admit them).
- Ordering ops on `*_benchmark_reliability` columns map stored enum names to
  `BenchmarkReliability` IntEnum members and compare ordinals — never lexical
  string comparison. `IN`/`NOT IN`/`==`/`!=` on those columns remain plain
  string membership/equality, which is correct for names.
- Missing condition column → `KeyError` (fail fast). Unknown screen name →
  `KeyError` listing valid names.
- The engine returns row subsets; it never mutates the input frame
  (verified by `test_input_frame_unmodified`).

## 5. CLI / outputs

```
stock-fundamental screen --date 2026-08-29
stock-fundamental screen --date 2026-08-29 --only TOP_QUALITY,BEST_IN_CLASS
```

- Loads persisted `ranking_results` for the date (default: latest); **no
  re-scoring** — reads the stored snapshot only.
- `--only` accepts a comma-separated subset; unknown names exit 1 with the
  valid list.
- Writes per-screen CSV `screen_results/screen_{NAME}_{date}.csv` under the
  configured `output_directory` (ticker/identity columns, score/status fields,
  plus the screen's own condition columns as reason fields).
- Writes `screen_results/screen_summary_{date}.csv` with
  `screen,count,pct_of_universe`.

## 6. Tests

`tests/unit/test_screens.py` — 58 tests, all offline pandas fixtures:

- R5a/R5e — 15 config-model validation tests (scalar/list, mutual
  exclusivity, op/type compatibility, vocabulary, reliability names).
- R5k — canonical loader shape, root `screens:` required, `value_from` used
  by `BEST_IN_CLASS`.
- R5b — operators (`>=`, `<`, `==`, `!=`, `IN`, `NOT IN`, boolean `==`).
- R5d — `logic: all` vs `any`.
- R5f — missing condition column → `KeyError`.
- R5c — production `BEST_IN_CLASS` path: ordinal `>=` via `value_from`;
  raising the configured minimum MODERATE→STRONG narrows the cohort;
  LOW and missing reliability excluded.
- R5i — missing-value safety: `NaN NOT IN`, `pd.NA !=`, `pd.NA` reliability
  `NOT IN`, `NaN` numeric comparison — all excluded.
- R5g/R5h — `apply_all`, overlapping membership, summary counts/pct,
  zero-universe edge.
- R5j — all eight real screens against a fixture; `INSUFFICIENT_DATA` both
  sides of the OR; NaN row leaks into no screen.
- No-mutation of input frame; `methodology_version == "P1.0"`.
- R4 — CLI end-to-end on a temp DuckDB + temp output dir (files written,
  `--only` subset honored).

Dedicated suite: `pytest tests/unit/test_screens.py -v` → **58 passed**.
Full unit suite: `pytest tests/unit -v` → **266 passed, 0 failed**
(3314 s; includes `test_current_date_parity_full_universe`, the P1
regression gate on the real DB). All P1/P2.1 tests pass unmodified.

## 7. Real run — 2026-08-29 snapshot (1125 tickers)

Executed `screen --date 2026-08-29` against the runtime DB:

| Screen | Count | % of universe |
|--------|------:|--------------:|
| TOP_QUALITY | 0 | 0.00 |
| BEST_IN_CLASS | 35 | 3.11 |
| QUALITY_IMPROVING | 1 | 0.09 |
| EMERGING_WINNERS | 14 | 1.24 |
| QUALITY_WITH_RISK | 3 | 0.27 |
| QUALITY_DETERIORATING | 6 | 0.53 |
| FUNDAMENTALLY_BROKEN | 0 | 0.00 |
| INSUFFICIENT_DATA | 161 | 14.31 |

Diagnostic notes (not pass/fail):

- `TOP_QUALITY = 0` is data-correct: `MAX(composite_score)` in the snapshot
  is 74.12 — nothing reaches the ≥75 threshold.
- `INSUFFICIENT_DATA = 161`: 77 rows matched **only** via
  `confidence_multiplier < 0.5` (dq ≥ 30), confirming the OR-clause is not
  redundant (spec §12 item 7).
- Outputs at `data/output/screen_results/screen_*_2026-08-29.csv`.

## 8. Acceptance criteria

- [x] AC1: All eight screens from spec §4.2 implemented in `config/screens.yaml`.
- [x] AC2: Predicates use verified P1 vocabularies (§1 above); config load
  validates status values against them.
- [x] AC3: No screening threshold hard-coded in Python — all in
  `screens.yaml` or resolved from `ranking.yaml` (`value_from`).
- [x] AC4: `VALUE_TRAP` not implemented (deferred to P3).
- [x] AC5: Screens independent and overlapping (`test_screens_overlap_independently`).
- [x] AC6: Reliability ordering converts names → `BenchmarkReliability`
  ordinals; never lexical.
- [x] AC7: `screen --date` / `--only` work against the persisted snapshot;
  verified on the real DB.
- [x] AC8: Per-screen CSV + `screen_summary_{date}.csv` under
  `output_directory/screen_results/`.
- [x] AC9: Missing condition column → `KeyError`; unknown screen →
  `KeyError` with valid names; CLI `--only` unknown → exit 1.
- [x] AC10: `INSUFFICIENT_DATA` implements `dq < 30 OR multiplier < 0.5`;
  both sides tested; real run shows 77 right-side-only rows.
- [x] AC11: No changes to `ranking_results` schema, `score_universe`, or any
  P1 logic; `methodology_version = "P1.0"` asserted in tests.
- [x] AC12: Existing tests unmodified; `test_screens.py` adds 58 tests.
- [x] AC13: R0 re-verification documented in §1.
- [x] AC14: `load_screens_config` validates the canonical
  `{"screens": {...}}` shape — root key required.
- [x] AC15: `BEST_IN_CLASS` consumes
  `benchmark_reliability.min_reliability_for_best_in_class` via `value_from`;
  no duplicated threshold in `screens.yaml`.
- [x] AC16: Explicit `notna()` masking on every condition evaluation.
- [x] AC17: Type/op compatibility validated at config load.

## 9. Methodology freeze

`methodology_version` remains `"P1.0"`. No changes to factor definitions,
transformations, winsorization, percentiles, group weights, composite
scoring, confidence, quality/risk logic, momentum, quadrant, or benchmark
reliability. Screening is a read-only consumer of `ranking_results`.

## 10. Commit

Implementation commit: TBD (filled at commit time)
