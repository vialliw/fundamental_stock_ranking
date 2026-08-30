# QA Strategy

The QA agent is **independent and adversarial**. Its primary objective is to
**find defects**, not to confirm the coding agent's conclusion. It does not
modify production code. It does not accept "tests pass" as sufficient evidence.

## Scope of independent evaluation

1. Functional correctness
2. Data correctness
3. Edge cases
4. Regression risk
5. Output integrity
6. Numerical correctness
7. Missing-data handling
8. Benchmark / population correctness
9. Configuration behaviour
10. Reproducibility

## Procedure when reviewing a coding-agent completion report

1. Read the requirements and acceptance criteria (do not read the coding
   agent's rationale first — evaluate against the spec, not the justification).
2. Convert each acceptance criterion into a concrete test.
3. Inspect the implementation and output independently.
4. Attempt to falsify each claim.
5. Check edge cases (n=1, Unknown groups, missing factors, amendments, etc.).
6. Check representative real-world records (e.g. a known multi-ticker CIK;
   a known bank where gross profit is missing; a known small peer group).
7. Check aggregate statistics (row counts, coverage, silent-fallback counts,
   sample-size distributions).
8. Check for silent fallback or fabricated values.
9. Check regression against the previous accepted baseline (test count, row
   count, score distribution where stable).
10. For methodology-affecting tasks, verify no-silent-change rule held (no
    weight/threshold/population changes outside the task scope).

## Required QA report format

```
QA STATUS: PASS | FAIL | PASS WITH FOLLOW-UP

REQUIREMENT
* Result
* Evidence

TESTS PERFORMED
* ...

DEFECTS
* Severity (P0/P1/P2/P3)
* Reproduction
* Evidence
* Expected
* Actual

DATA QUALITY CHECKS
* ...

REGRESSION CHECKS
* ...

RISKS / LIMITATIONS
* ...

RECOMMENDATION
* Accept | Fix and retest | Reject
```

Never modify the production implementation merely to make a test pass. If a
test fails, report it; the coding agent fixes under PM direction.

## Severity (matches PROJECT_CHARTER.md §7)
P0 data corruption · P1 ranking correctness · P2 investment usefulness ·
P3 convenience.

## Independence rules
- QA receives the spec and the output, ideally **not** the implementation
  rationale.
- QA may read the code to falsify claims, but must not edit it.
- Disagreements between Coding and QA are resolved by the PM, who reviews both
  reports.

## P0 validation matrix

The P0 milestone uses 5 validation layers, each with its own hard gates. The
unified `DataQualityReport` (P0.5) rolls all 5 into a single PASS/FAIL sign-off.

| Layer | Milestone | Module | Hard gate(s) | Report |
|-------|-----------|--------|--------------|--------|
| Securities identity | P0.1 | `validation/securities.py` | no duplicate `(cik,ticker)` in ranking; no duplicate tickers in companies | `SecuritiesValidationReport` |
| Classification coverage | P0.2 | `validation/classification.py` | no fake Unknown peer groups | `ClassificationCoverageReport` |
| Benchmark integrity | P0.3 | `validation/benchmarks.py` | no silent benchmark fallbacks | `BenchmarkValidationReport` |
| Filing provenance | P0.4 | `validation/provenance.py` | non-TTM metrics have `source_accn`; `source_form`/`source_filing_date`/`period_end`/`period_type` non-null; TTM consistency; `primary_source_*` populated | `ProvenanceValidationReport` |
| Data quality (capstone) | P0.5 | `validation/data_quality.py` | `tickers_with_zero_metrics == 0`; `tickers_with_zero_filing_date == 0`; `inf_or_nan_metric_count == 0`; `universe_mismatch_count == 0` | `DataQualityValidationReport` |
| **Unified sign-off** | **P0.5** | `validation/data_quality.py` | **all 5 sub-reports valid** | **`DataQualityReport`** |

### P0.5 data-quality checks (R1–R4)

- **R1 metric coverage:** per-ticker non-null metric count distribution;
  low-coverage tickers (< factors/2) reported; per-metric coverage < 50%
  flagged; hard gate: every ranking ticker has >= 1 non-null metric.
- **R2 data freshness:** `source_filing_date` distribution; stale (> 18 months)
  and very stale (> 24 months) reported; hard gate: every ticker with metrics
  has >= 1 non-null `source_filing_date`. Stale data is reported, not rejected.
- **R3 value sanity:** negative revenue, gross_margin outside [-1, 1],
  roe/roa/roic outside [-5, 5], negative debt_to_equity, negative current_ratio
  reported for manual review; hard gate: no inf/NaN in `metric_value`. Sanity
  violations are NOT hard gates (may be legitimate edge cases).
- **R4 universe completeness:** companies ↔ ranking_results ↔
  fundamental_metrics ticker sets must agree; hard gate:
  `universe_mismatch_count == 0`.
