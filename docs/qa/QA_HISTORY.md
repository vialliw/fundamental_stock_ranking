# QA History

Chronological log of QA outcomes. The PM appends an entry after each
milestone decision. P0.1–P0.3 were reviewed by the external senior reviewer
(ChatGPT) acting as QA before the three-agent structure was formalized
(DEC-007); from P0.4 onward the independent Devin QA agent performs validation
and the human may escalate to ChatGPT for methodology review.

## Format
```
## YYYY-MM-DD — <milestone>
QA: <agent> | Status: PASS/FAIL/PASS WITH FOLLOW-UP
Evidence: ...
Commit: ...
```

---

## 2026-08-29 — P0.1 Security identity
QA: External senior reviewer (ChatGPT) | Status: PASS
Evidence: 1,126 rows; 0 duplicate `(cik,ticker)`; 6 multi-ticker CIK groups
documented; `validate_securities` PASS; 63 unit tests pass.
Commit: `b292685`

## 2026-08-29 — P0.2 Classification taxonomy
QA: External senior reviewer (ChatGPT) | Status: PASS
Evidence: 1,126 rows; securities + classification validation PASS; fake
Unknown peer groups = 0; coverage sector 91.0% / industry 60.2% / peer 48.5%;
67 unit tests pass.
Commit: `cdd2c62`

## 2026-08-29 — P0.3 Benchmark integrity
QA: External senior reviewer (ChatGPT) | Status: PASS / CLOSED
Evidence: 25,737 relative-metric cells + 3 rank columns = 27,981 reconciled;
silent fallbacks = 0; benchmark distribution PEER_GROUP 11,031 / INDUSTRY
13,580 / GLOBAL 1,126; sample sizes peer median 15, industry median 17;
percentile direction-neutral (DEC-004); 70 unit tests pass.
Follow-up recorded as design debt: DEBT-001 (small samples), DEBT-002
(reliability weighting).
Commit: `a69df87`

## 2026-08-30 — P0.4 Filing / data provenance (first validation round)
QA: Independent Devin QA subagent | Status: PASS WITH FOLLOW-UP
Evidence: 81 unit tests pass (70 prior + 11 new). Regression clean
(composite_score max abs diff 7.1e-15 vs P0.3 baseline; 1126/1126 tickers
match). No-silent-change holds (zero diffs on scorer/peer/benchmark/flags/
quadrant/explain/ranking.yaml). R1 pivot-source-matches-value verified
legitimate (test uses two filings, different accn, different values; asserts
source_accn matches winning value's accn). validate_provenance all gates 0;
18835 metric rows; 1126/1126 tickers with primary_source. _load_facts SQL
pre-filter verified equivalent to old pandas filter (0 NULL fy/filed; SQL
count == SQL+NOT NULL count).
Defects (all P2, all independently re-verified by PM against runtime DB):
- D1: 6008 rows have source_form='TTM' but period_type='annual' (derived TTM
  metrics get TTM source_form but annual period_type because only the 5 raw
  TTM metrics are in ttm_metrics). validate_provenance does not check
  source_form/period_type consistency, so this passes silently.
- D2: fy and fp columns are absent from fundamental_metrics (DEC-009 and AC7
  require them). A user cannot recover fiscal year/period without joining to
  normalized_facts.
- D3: filings table is empty (pre-existing — DB built without populating it).
  171 amendment-sourced metrics exist (108 10-K/A + 63 20-F/A by source_form)
  but validate_provenance reports 0 because its amendment count joins to the
  empty filings table. AC8 not met end-to-end (only via unit test).
Commit: `bdecf0c`
PM verdict: PASS WITH FOLLOW-UP — three P2 defects must be fixed before final
milestone closure. Follow-up task P0.4-fix issued.

## 2026-08-30 — P0.4-fix Filing / data provenance follow-up (D1/D2/D3)
QA: Independent Devin QA subagent | Status: PASS
Evidence: 85 unit tests pass (81 prior + 4 new). All three defects fixed and
independently verified by PM against runtime DB:
- D1 fixed: 0 rows with source_form='TTM' AND period_type!='ttm' (all 6716
  TTM rows now period_type='ttm'). validate_provenance reports
  ttm_period_type_inconsistency=0, included in is_valid.
- D2 fixed: fy (INTEGER) and fp (TEXT) columns exist in fundamental_metrics;
  0 NULLs across all 18835 rows. fp distribution: FY=12119, TTM=6716.
  Spot-check (AAPL/JPM/MSFT): 0 fy/fp mismatches vs normalized_facts.
- D3 fixed: validate_provenance reports amendment_sourced_count=171
  (108 10-K/A + 63 20-F/A) via source_form-fallback (filings table empty).
  filings-join path retained for when filings is populated (DEBT-007).
No-silent-change: zero diffs on scorer/peer/benchmark/flags/quadrant/explain/
periods/ranking.yaml. Only 5 files changed (metrics/duckdb/provenance + 2
test files).
Regression: PM independently verified full runtime DB (1126/1126 tickers,
max abs diff = 0.00e+00, 0 diffs > 1e-9). QA subagent verified 20-ticker
subset (max abs diff = 0.0) due to MemoryError in subagent; PM resolved
this by querying ranking_results directly via DuckDB.
Commit: `8ddf042`
PM verdict: PASS — P0.4 CLOSED. All acceptance criteria met (AC-D1a/b,
AC-D2a/b, AC-D3a/b, AC-REGRESSION, AC-TESTS). P0.5 unblocked.

## 2026-08-30 — P0.5 Final data-quality validation (first validation round)
QA: Independent Devin QA subagent | Status: PASS WITH FOLLOW-UP
Evidence: 99 unit tests pass (85 prior + 14 new). R1-R7 all match spec.
No-silent-change holds (zero diffs on scorer/peer/benchmark/flags/quadrant/
explain/periods/metrics/ranking.yaml). No schema changes. DataQualityReport
aggregation logic correct (is_valid iff all 5 sub-reports valid). Lightweight
mode verified skipping R2/R3. inf/NaN hard gate verified working. AC5
PARTIAL: 2 of 4 hard gates fail on runtime DB — both are real data-quality
issues correctly surfaced by the validation layer (NOT implementation defects):
- D1 (P2): R4 universe_mismatch gate too strict — counts 7 companies with
  zero metrics (BOBS, EQR, HMH, SPCX, TRAX, XOM, XPRO) as mismatches when
  their absence from ranking is expected (can't rank without data).
- D2 (P2): CPER (commodity ETF) in ranking_results with composite=50.0 but
  0 metrics — pre-existing ranking pipeline bug (zero-metric ticker should
  not be ranked). P0.5 correctly surfaces it via tickers_with_zero_metrics
  gate. PM independently verified: CPER in companies, 0 metrics, composite
  =50.0, dq=0.0.
PM independently verified both defects against runtime DB. companies=1133,
ranking=1126, metrics tickers=1125. Orphans (ranking->companies)=0.
Metrics->ranking mismatch=0.
Commit: `c8b972c`
PM verdict: PASS WITH FOLLOW-UP — two P2 defects to fix before final P0
milestone closure. Follow-up task P0.5-fix issued.

## 2026-08-31 — P0.5-fix Data-quality validation follow-up (D1/D2)
QA: Independent Devin QA subagent | Status: PASS
Evidence: 103 unit tests pass (99 prior + 6 new - 2 removed). Both defects
fixed and independently verified by PM against runtime DB:
- D1 fixed: universe_mismatch_count=0. R4 gate refined to distinguish
  companies_not_ranked_no_metrics (8: BOBS, CPER, EQR, HMH, SPCX, TRAX, XOM,
  XPRO — reported, not a gate) from companies_not_ranked_with_metrics (0,
  hard gate). ranking_orphans=0, metrics_not_ranked=0.
- D2 fixed: CPER NOT in ranking_results (0 rows). Ranking count=1125 (down
  from 1126). Zero-metric filter in score_universe removes all-NaN tickers
  before scoring. tickers_with_zero_metrics=0.
Regression: PM independently verified full runtime DB — 1125/1125 tickers
matched, composite_score max abs diff = 0.0 vs P0.3 baseline. CPER (baseline
score 50.0) correctly removed. No-silent-change holds (scorer.py only change
is the 19-line D2 filter; zero diffs on all other scoring files).
Full DataQualityReport on runtime DB: PASS | 1125 tickers | 5 sub-reports |
all hard gates 0.
DEBT-008 recorded (7 no-metric companies, P0.1 universe follow-up).
Commit: `5fde20c`
PM verdict: PASS — P0.5 CLOSED. P0 milestone COMPLETE.

## 2026-08-31 — P0.6 Stability fixes regression tests
QA: Independent Devin QA subagent | Status: PASS
Evidence: 107 unit tests pass (103 prior + 4 new). All 4 tests genuine:
- test_cagr_negative_revenue_is_nan_not_complex: 3 edge cases (revenue_ago<0,
  revenue<0, both negative). Verifies NaN not complex128. Exercises CAGR guard
  at metrics.py:343-349 (confirmed non-TTM path via latest_fiscal_period check).
- test_export_empty_ranking_returns_none: all 3 formats return None, no file.
- test_export_all_empty_ranking_no_crash: export_all returns {}, no exception.
- test_export_nat_in_date_columns_no_crash: NaT in date columns, to_csv works.
No production code changed (tests only). No bugs found — existing stability
fixes confirmed correct.
P3 observation (non-blocking): CAGR test loops 3 cases against single temp DB;
facts accumulate but verified empirically correct. Mildly fragile against
future pivot sort changes; recommend fresh DB per case in future.
Commit: `2c814cf`
PM verdict: PASS — P0.6 CLOSED. P0 exit criteria fully met.
