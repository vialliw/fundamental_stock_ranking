# Data Quality Validation

The P0 milestone uses a 5-layer validation stack to verify that the universe is
trustworthy end-to-end before P1 (ranking intelligence) begins. Each layer
checks one dimension; the unified `DataQualityReport` (P0.5) rolls all 5 into a
single PASS/FAIL sign-off.

## Validation layers

### 1. Securities identity (P0.1 — `validation/securities.py`)

Verifies ticker/CIK identity integrity.

- **Checks:** companies table has a unique ticker identity; no duplicate
  `(cik, ticker)` rows in `ranking_results`; multi-share-class CIK groups are
  reported.
- **Hard gate:** no duplicate tickers in companies; no duplicate `(cik, ticker)`
  in ranking.
- **Report:** `SecuritiesValidationReport`

### 2. Classification coverage (P0.2 — `validation/classification.py`)

Verifies that the universe is mapped to the investment taxonomy.

- **Checks:** sector / industry / peer_group coverage; SIC description
  coverage; no fake Unknown peer groups (a peer_group=Unknown with
  peer_group_count > 1 indicates a silent fallback).
- **Hard gate:** no fake Unknown peer groups.
- **Report:** `ClassificationCoverageReport`

### 3. Benchmark integrity (P0.3 — `validation/benchmarks.py`)

Verifies that every relative benchmark metric has provenance.

- **Checks:** every relative metric column (`*_median`, `*_percentile`,
  `*_rank`) has a corresponding `*_level` and `*_n` column; the actual
  benchmark level matches the expected level (no silent fallbacks from
  peer_group → industry → sector → global).
- **Hard gate:** no silent benchmark fallbacks.
- **Report:** `BenchmarkValidationReport`

### 4. Filing provenance (P0.4 — `validation/provenance.py`)

Verifies that every metric row is traceable to an SEC filing.

- **Checks:** every non-TTM metric has a non-null `source_accn`;
  `source_form`, `source_filing_date`, `period_end`, `period_type` are
  non-null; TTM rows are consistently marked (`source_form=TTM` implies
  `period_type=ttm`); `ranking_results.primary_source_*` is populated for
  every ticker.
- **Hard gates:** missing `source_form`/`source_accn` (non-TTM)/
  `source_filing_date`/`period_end`/`period_type` == 0; TTM period_type
  inconsistency == 0; tickers missing `primary_source` == 0.
- **Report:** `ProvenanceValidationReport`

### 5. Data quality — capstone (P0.5 — `validation/data_quality.py`)

The cross-cutting capstone that checks whether the data is **complete enough
to rank**. This is the final sign-off for the P0 milestone.

#### R1 — Metric coverage

- Per-ticker non-null metric count distribution (min, p25, median, p75, max).
- Low-coverage tickers: those with fewer than N non-null metrics, where
  N = (number of factors in `ranking.yaml`) // 2, rounded down. These are
  reported (up to 20 examples), not rejected.
- Per-metric coverage: count and % of tickers with non-null values for each
  `metric_name`. Metrics with < 50% coverage are flagged (reported, not a
  hard gate).
- **Hard gate:** `tickers_with_zero_metrics == 0` — every ticker in
  `ranking_results` must have at least one non-null metric in
  `fundamental_metrics`.

#### R2 — Data freshness

- Distribution of `source_filing_date` (min, median, max).
- Stale data: tickers whose latest `source_filing_date` is older than 18
  months from the analysis date. Reported (up to 20 examples).
- Very stale data: older than 24 months. Reported separately.
- **Hard gate:** `tickers_with_zero_filing_date == 0` — every ticker with
  metrics must have at least one non-null `source_filing_date`. Stale data is
  reported but NOT a hard gate (it may be legitimate for sparse filers, e.g.
  foreign private issuers filing 20-F annually).

#### R3 — Value sanity

Checks for implausible metric values. These are **heuristic thresholds** —
they flag values for manual review but do NOT reject them (a company with
negative equity can legitimately have negative ROE).

- Negative revenue (`revenue < 0`): count and tickers (up to 10).
- Gross margin outside [-1, 1] (`gross_margin < -1` or `> 1`): count and
  tickers.
- ROE / ROA / ROIC outside [-5, 5] (i.e., -500% to 500%): count and tickers.
- Negative debt_to_equity (`debt_to_equity < 0`): count and tickers.
- Negative current_ratio (`current_ratio < 0`): count and tickers.
- Any metric with `inf` or `NaN` in `metric_value`: count.
- **Hard gate:** `inf_or_nan_metric_count == 0`. Other sanity violations are
  reported (not hard gates).

#### R4 — Universe completeness

- Every ticker in `companies` is in `ranking_results` for the analysis date.
- Every ticker in `ranking_results` is in `companies` (no orphans).
- Every ticker in `fundamental_metrics` is in `ranking_results` (no metrics
  without a ranking row).
- **Hard gate:** `universe_mismatch_count == 0` (all three sets must agree).

## Unified sign-off (`DataQualityReport`)

The `DataQualityReport` dataclass (in `validation/data_quality.py`) aggregates
all 5 sub-reports:

- `is_valid` is True iff ALL 5 sub-reports are valid.
- `summary_line()` returns a single-line sign-off, e.g.:
  `DATA QUALITY: PASS | 1126 tickers | 5 tests | 0 defects | all gates 0`
- `to_text()` / `to_markdown()` produces a unified summary (one line per
  sub-report) followed by the detailed sub-reports.

## CLI usage

### `validate --date YYYY-MM-DD`

Runs all 5 validations and produces the unified `DataQualityReport`. Prints
the summary line and detailed sub-reports. Returns 0 iff all 5 pass.

### `rank --date YYYY-MM-DD`

After scoring, runs a **lightweight** `validate_data_quality` (coverage + R1
and completeness + R4 only; freshness and sanity are skipped). Included in
the pass/fail condition — the rank command returns non-zero if any validation
fails.

### `pipeline`

Includes the unified `DataQualityReport` (lightweight data-quality) at the
validation stage. Returns non-zero if any sub-report fails.

## Known risks

- **Value sanity thresholds are heuristic.** ROE outside [-5, 5] may be
  legitimate for distressed companies. The report flags these for review but
  does NOT reject them. The thresholds are documented here and can be tuned
  via config in a future task.
- **Stale data may be legitimate.** Some filers (e.g., foreign private issuers
  filing 20-F annually) may have filing dates > 18 months old if the analysis
  date is chosen adversarially. Stale data is reported, not rejected.
- **Low-coverage tickers may still be rankable.** A ticker with 5 of 16
  metrics is technically rankable but not investment-useful. P0.5 reports
  this; P1.4 (confidence model) will eventually weight scoring by coverage.
