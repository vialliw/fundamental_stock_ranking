# Decision Log

Permanent record of decisions that affect methodology, data semantics, or
architecture. Append-only. Never delete an entry; supersede with a new entry
that references the old one.

Format:
```
## DEC-NNN
Date: YYYY-MM-DD
Decision: <one line>
Reason: <why>
Approved by: PM / Human
Status: Accepted | Superseded by DEC-NNN | Rejected
Supersedes: DEC-NNN (optional)
```

---

## DEC-001
Date: 2026-08-29
Decision: Canonicalize securities by `(cik, ticker)`; one ranking row per
ticker even when multiple share classes share a CIK.
Reason: A `cik`-only key produced a Cartesian product with the `companies`
table (e.g. CANE/CORN/SOYB/WEAT under one CIK), creating 14 duplicate output
rows.
Approved by: PM / Human
Status: Accepted
Reference: P0.1 (`b292685`)

## DEC-002
Date: 2026-08-29
Decision: Replace raw-SIC labels with an investment-oriented taxonomy
(Agriculture, Materials, Energy, Industrials, Consumer Discretionary, Consumer
Staples, Healthcare, Technology, Financials, Real Estate, Utilities,
Communication Services, Services, Public Administration). Unknown SICs stay
explicitly `Unknown`.
Reason: Raw SIC descriptions are too coarse for investment comparison; silent
fallbacks to SIC text would contaminate peer groups.
Approved by: PM / Human
Status: Accepted
Reference: P0.2 (`cdd2c62`)

## DEC-003
Date: 2026-08-29
Decision: `Unknown` peer groups are excluded from peer-relative metrics; their
peer median/percentile/rank/count are `NaN` with `level=NONE`.
Reason: Prevent fake whole-universe peer groups and silent population
substitution.
Approved by: PM / Human
Status: Accepted
Reference: P0.2 / P0.3

## DEC-004
Date: 2026-08-29
Decision: Percentile calculation remains economically direction-neutral.
Economic direction (higher-is-better vs lower-is-better) is applied only in
the scoring layer, never inside the statistical percentile.
Reason: Statistical normalization must be separated from investment
interpretation. `debt_to_equity` percentile = 90 means "higher than 90% of the
group", not "good".
Approved by: PM / Human
Status: Accepted
Reference: P0.3 (`a69df87`)

## DEC-005
Date: 2026-08-29
Decision: Every relative metric carries explicit benchmark provenance columns
`*_level` (PEER_GROUP/INDUSTRY/SECTOR/GLOBAL/NONE), `*_group`, and `*_n`.
Reason: Auditability of the comparison population; eliminates silent
fallbacks.
Approved by: PM / Human
Status: Accepted
Reference: P0.3 (`a69df87`)

## DEC-006
Date: 2026-08-30
Decision: Small-sample peer/industry percentiles remain statistically
calculated (including n=1) but are flagged via sample size, not discarded.
Reliability weighting is deferred to a dedicated design task before P2.
Reason: Discarding would lose information; the downstream screening layer can
decide "do not use peer percentile when n < minimum meaningful size". Keeps
flexibility. The distinction between *statistically calculable* and
*investment-useful* must be preserved.
Approved by: PM / Human
Status: Accepted
Reference: P0.3 review (`chatgpt.review.v0.3after.md`)

## DEC-007
Date: 2026-08-30
Decision: Adopt the three-agent governance structure (PM / Coding / QA) with
the rules in `PROJECT_CHARTER.md`. PM does not modify production code.
Reason: Prevent confirmation bias (same agent designs→codes→tests→declares
PASS) and methodological drift.
Approved by: PM / Human
Status: Accepted
Reference: `docs/chatgpt_multi_agents_advices.md`

## DEC-008
Date: 2026-08-30
Decision: P1 implementation is gated. The PM must produce a P1 architecture
specification and the human must obtain independent (ChatGPT) methodology
review before any P1 task is issued to the coding agent.
Reason: P1 changes the investment score itself; the spec must settle
historical snapshots, annual vs TTM, restatements, missing-history handling,
normalization, look-ahead/survivorship bias, and that momentum measures change
in fundamentals rather than price.
Approved by: PM / Human
Status: Accepted

## DEC-012
Date: 2026-08-30
Decision: The PM orchestrates the three-agent workflow by spawning subagents
directly. The PM is the human's sole contact point: PM spawns a coding
subagent (`subagent_general`) to implement an approved task, then spawns a
separate QA subagent to independently validate, and returns the PASS/FAIL
verdict to the human. The human does not relay between tabs.
Reason: The human wants a single contact point and the PM has the capability
to spawn subagents. Tradeoff accepted: spawned coding subagents start fresh
(no accumulated P0.1–P0.3 context), mitigated by the committed control docs
(`docs/*.md`) which capture repo architecture, data model, methodology, and
decisions in writing. The no-silent-change rule and AC-gated acceptance still
hold; QA remains independent and adversarial.
Approved by: PM / Human
Status: Accepted

## DEC-013
Date: 2026-08-30
Decision: P0.4 is PASS WITH FOLLOW-UP. The core implementation (commit
`bdecf0c`) is accepted: R1 pivot-source-matches-value is correct and tested;
regression is clean (composite_score unchanged vs P0.3); no-silent-change
holds; validate_provenance gates pass. Three P2 defects must be fixed before
final milestone closure:
- D1: 6008 rows have source_form='TTM' but period_type='annual' (derived TTM
  metrics). validate_provenance must check source_form/period_type consistency.
- D2: fy and fp columns are absent from fundamental_metrics (DEC-009/AC7
  require them).
- D3: filings table is empty (pre-existing); 171 amendment-sourced metrics
  exist but validate_provenance reports 0. Need a source_form-based fallback
  for amendment detection when filings is empty, AND a follow-up to populate
  the filings table via re-ingestion.
Reason: The defects are P2 (metadata/provenance completeness), not P0/P1 —
scores are unaffected and the core auditability (source_accn → filing) works.
But AC3 (TTM consistency), AC7 (fy/fp recoverable), and AC8 (amendment
counting) are not fully met end-to-end. Closing P0.4 with these unfixed would
leave the provenance metadata internally inconsistent.
Approved by: PM
Status: Accepted (follow-up task P0.4-fix to be issued)

## DEC-014
Date: 2026-08-30
Decision: P0.4 is CLOSED (PASS). The P0.4-fix (commit `8ddf042`) resolved all
three P2 defects from DEC-013:
- D1: TTM period_type inconsistency fixed (0 rows with source_form='TTM' and
  period_type!='ttm'). validate_provenance now includes a consistency guard.
- D2: fy/fp columns added to fundamental_metrics (0 NULLs, all 18835 rows).
- D3: amendment count uses source_form-fallback when filings is empty
  (171 amendments counted). filings-join path retained (DEBT-007).
Regression: PM independently verified full runtime DB — 1126/1126 tickers,
composite_score max abs diff = 0.00e+00 vs P0.3 baseline. No-silent-change
holds (zero diffs on all scoring files). 85 tests pass.
Reason: All acceptance criteria (AC-D1a/b, AC-D2a/b, AC-D3a/b, AC-REGRESSION,
AC-TESTS) independently verified by QA subagent + PM. P0.4 is the final
provenance milestone — every ranking result is now auditable back to its SEC
filing/source observation.
Approved by: PM
Status: Accepted — P0.4 CLOSED. P0.5 (final data-quality validation) unblocked.

## DEC-015
Date: 2026-08-30
Decision: P0.5 is PASS WITH FOLLOW-UP. The validation layer (commit `c8b972c`)
is correctly implemented: R1-R7 all match spec, 99 tests pass, no-silent-change
holds, DataQualityReport aggregation correct. Two P2 defects must be fixed
before final P0 milestone closure:
- D1: R4 universe_mismatch gate too strict — counts 7 companies with zero
  metrics as mismatches when their absence from ranking is expected. Fix:
  refine gate to distinguish "no metrics (expected)" from "has metrics but
  not ranked (bug)".
- D2: CPER (commodity ETF) in ranking_results with composite=50.0 but 0
  metrics — pre-existing ranking pipeline bug. Fix: skip zero-metric tickers
  in ranking pipeline. Track 7 no-metric companies as DEBT-008.
Reason: The defects are P2 (gate design + pre-existing ranking bug), not P0/P1.
The validation layer itself is correct — it surfaces real data-quality issues.
But AC5 (all hard gates pass) is not met end-to-end. Closing P0.5 with these
unfixed would leave the validation gate failing on the runtime DB.
Approved by: PM
Status: Accepted (follow-up task P0.5-fix to be issued)

## DEC-016
Date: 2026-08-31
Decision: P0.5 is CLOSED (PASS). The P0.5-fix (commit `5fde20c`) resolved
both P2 defects from DEC-015:
- D1: R4 universe-completeness gate refined — distinguishes
  companies_not_ranked_no_metrics (8, reported) from
  companies_not_ranked_with_metrics (0, hard gate). universe_mismatch_count=0.
- D2: Zero-metric ticker filter added to score_universe — CPER (commodity ETF
  with no financial data) removed from ranking_results. Ranking count
  1126 → 1125. DEBT-008 records 7 no-metric companies (P0.1 universe
  follow-up).
Regression: PM independently verified full runtime DB — 1125/1125 tickers,
composite_score max abs diff = 0.0 vs P0.3 baseline. No-silent-change holds.
103 tests pass. Full DataQualityReport: PASS (all 5 sub-reports, all gates 0).
**P0 milestone is COMPLETE.** All data-integrity requirements (REQ-001 through
REQ-010) are met. The universe is trustworthy end-to-end: identity (P0.1),
classification (P0.2), benchmarks (P0.3), provenance (P0.4), and data-quality
validation (P0.5) all pass. P1 (ranking intelligence) is next but gated by
DEC-008 (PM architecture spec + external methodology review).
Approved by: PM
Status: Accepted — P0.5 CLOSED. P0 milestone COMPLETE. P1 gated.

## DEC-017
Date: 2026-08-31
Decision: P0.6 is CLOSED (PASS). The ChatGPT master spec §9 lists P0.6
(stability fixes regression tests) as part of the P0 exit criteria. Both
stability fixes were already in the codebase (CAGR complex128 guard at
metrics.py:343-349; empty export NaT handling at export.py:32-34) but lacked
targeted regression tests. Commit `2c814cf` adds 4 tests:
- test_cagr_negative_revenue_is_nan_not_complex (3 edge cases: revenue_ago<0,
  revenue<0, both negative — verifies NaN not complex128, exercises non-TTM
  CAGR guard path).
- test_export_empty_ranking_returns_none (all 3 formats return None, no file).
- test_export_all_empty_ranking_no_crash (export_all returns {}, no exception).
- test_export_nat_in_date_columns_no_crash (NaT in date columns, to_csv works).
No production code changed. No bugs found — existing fixes confirmed correct.
107 tests pass (103 prior + 4 new). P0 exit criteria fully met.
Approved by: PM
Status: Accepted — P0.6 CLOSED. P0 exit criteria complete. P1 gated.

## DEC-018
Date: 2026-08-31
Decision: P1 architecture spec v2 methodology decisions. External review
(chatgpt.review.P1_ARCHITECTURE_SPEC.md) identified 8 MUST-FIX and 3
STRONGLY RECOMMENDED items in v1. All are corrected in v2. Key methodology
decisions recorded:

1. **Confidence model (P1.4):** PM recommends Candidate B (piecewise linear):
   no penalty for DQ≥80, linear ramp 0.3→1.0 for DQ 25–80, ineligible below
   DQ=25. Replaces the current linear `0.5 + 0.5*dq/100` which never makes
   securities ineligible and is too gentle at low DQ. Pending final external
   approval of curve choice.

2. **Historical reconstruction (P1.1):** Option A (per-ticker with frozen
   reference distribution). Survivorship bias is intentionally accepted for
   the historical company set; additional bias from historical universe
   reconstruction is avoided. Frozen reference = current universe's
   winsorization bounds + empirical CDF for percentile mapping. No new
   normalization formula introduced.

3. **Trajectory anchors (P1.1):** 7 irregularly-spaced anchors (1Q, 2Q, 1Y,
   1Y+1Q, 1Y+2Q, 2Y, 3Y), NOT "quarterly." Terminology corrected.

4. **Momentum formula (P1.2):** `0.5*score_change_1q + 0.3*(score_change_1y/4)
   + 0.2*slope` — all components normalized to points/quarter. Slope uses
   actual elapsed time (quarters), not snapshot index.

5. **Momentum confidence (P1.2):** Three fields: momentum_observation_count,
   momentum_history_years, and composite momentum_confidence (not just
   fraction non-NaN).

6. **Quality/risk separation (P1.3):** Two independent classifications.
   quality_status = absolute thresholds (kept simple). risk_status =
   severity-weighted (LOW=1, MEDIUM=2, HIGH=4, CRITICAL=8), not count-based.

7. **Methodology version (§9):** `methodology_version` field added to
   ranking_results and historical_scores for auditability.

8. **Sequencing:** P1.5 → P1.3 → P1.4 → P1.1 → P1.2 (per reviewer).

9. **PIT guarantee (P1.1):** Every underlying fact in a historical metric
   must satisfy filed ≤ snapshot_date. Test required with 10-K/A fixture.

10. **Meaningful leaders (P1.5):** `rank_meaningful` = passes min group size
    rule (default 5). Statistical reliability is separate (future DEBT-001/002).

Spec: docs/P1_ARCHITECTURE_SPEC.md (v2)
Approved by: PM (pending final external methodology gate)
Status: Pending — awaiting final ChatGPT review of v2 before P1 coding begins.

## DEC-019
Date: 2026-08-31
Decision: P1 architecture spec v3 methodology decisions. Second external
review (chatgpt.review.P1_ARCHITECTURE_SPEC2.md) identified 5 MUST-FIX and
2 RECOMMENDED items. All corrected in v3. Key decisions:

1. **Confidence model boundary (P1.4):** `dq <= 25 → ineligible` (not
   `dq < 25`). Boundary tests added for 24.9, 25.0, 25.1, 79.9, 80.0.

2. **Historical percentile mapping (P1.1):** Exact `historical_percentile()`
   procedure defined — average-rank tie handling (matches pandas default),
   (N+1) denominator, below-min/above-max behavior, NaN handling. No
   ambiguity remains.

3. **Current-date parity test (P1.1):** Added as P1.1 acceptance criterion.
   Historical reconstruction at current analysis_date must reproduce
   current scorer's factor scores + composite_score for full universe
   within ≤1e-9 tolerance. Proves no second scoring implementation.

4. **Momentum confidence (P1.2):** Replaced additive formula with
   multiplicative `observation_factor * history_factor`. 2 obs/3Y → 0.50
   (not 0.75). <2 obs → 0.0. Intuitive table added.

5. **Status precedence (P1.3):** Quality: INSUFFICIENT_DATA checked first
   (dq < 30). Risk: genuine flags take precedence over INSUFFICIENT_DATA
   (CRITICAL risk visible even at low DQ); INSUFFICIENT_DATA is fallback
   when no flags AND dq < 30.

6. **Momentum weights (P1.2):** Explicitly labeled as "initial heuristic,
   NOT empirically validated." No optimization in P1.

7. **Confidence dimensions (P1.4):** Documented that data_quality_score,
   confidence_adjusted_score, eligible, and momentum_confidence are
   distinct concepts and must not be collapsed into one measure.

Reviewer's "DO NOT CHANGE" list (v2 decisions accepted as-is):
trajectory anchors, elapsed-time slope, PIT guarantee, frozen reference,
survivorship wording, quality/risk separation, severity-weighted risk,
rank_meaningful, benchmark reliability as future work, methodology_version,
P1 sequencing.

Spec: docs/P1_ARCHITECTURE_SPEC.md (v3)
Approved by: PM (pending final external methodology gate)
Status: Pending — awaiting final ChatGPT review of v3 before P1 coding begins.

## DEC-020
Date: 2026-08-31
Decision: P1 architecture spec v4 — final methodology corrections. Third
external review (chatgpt.review.P1_ARCHITECTURE_SPEC3.md) identified 1
BLOCKER and 3 minor items. All corrected in v4.

1. **BLOCKER — Historical percentile formula (P1.1):** v3 used
   `average_rank / (N+1) * 100` but claimed it matched pandas
   `rank(pct=True)`. It does NOT — pandas uses `/N`. This would make the
   P1.1 current-date parity test impossible to pass (systematic
   discrepancy in every historical factor score). Corrected to
   `average_rank / N * 100`. Added deterministic fixture test
   (reference=[10,20,20,30,40]: x=10→20%, x=20→50%, x=30→80%, x=40→100%).
   Added implementation requirement: refactor current scorer's percentile
   into reusable function shared by current + historical scoring (one
   implementation, not two).

2. **Minor — "less than 25%" wording:** Changed to "25% or less" to match
   `dq <= 25 → ineligible`.

3. **Minor — `eligible` definition:** Explicitly defined as "eligible for
   confidence-adjusted ranking, NOT excluded from dataset." Ineligible
   securities retain `composite_score` and appear in output.

4. **Minor — Confidence model validation report:** Added to §15: DQ
   distribution, multiplier distribution, rank-change counts (>10/>25/>50
   positions), newly-ineligible count.

Reviewer approved all other methodology decisions as P1 defaults (Candidate
B, momentum weights, thresholds, severity weights, quadrant threshold,
trajectory anchors, slope method, investment_status deprecation). No
further debate on these before implementation.

Spec: docs/P1_ARCHITECTURE_SPEC.md (v4)
Approved by: PM (pending final external methodology gate)
Status: Pending — awaiting final ChatGPT review of v4. If no new
methodological issues, expected verdict is APPROVED FOR P1 IMPLEMENTATION.

## DEC-021
Date: 2026-08-31
Decision: P1 architecture spec v5 — final clarifications. Fourth external
review (chatgpt.review.P1_ARCHITECTURE_SPEC4.md) identified 2 important
issues and 7 clarifications. All corrected in v5.

1. **Percentile out-of-range semantics (P1.1):** Removed claim that
   out-of-range behavior matches pandas for external observations. Parity
   guarantee covers in-range values only. Out-of-range is deterministic
   fallback (should not occur after winsorization clipping). Renamed to
   single `percentile_from_reference()` function shared by current +
   historical scoring.

2. **`filed` vs `available_date` (P1.1):** Declared `available_date` as
   canonical PIT accessibility field. `filed` is provenance metadata. All
   historical filtering MUST use `available_date <= snapshot_date`.
   Verified in code: `metrics.py:94` sets `available_date = filed` (correct
   for SEC data). The distinction is maintained for future data sources.

3. **Parity test strengthened (P1.1):** Now compares 6 stages: raw factor
   values → winsorized → percentile → inverse → group → composite.

4. **Historical DQ is PIT (P1.1):** DQ at each snapshot uses only info
   available at that snapshot date. A company with 10 years today but 2
   years in 2023 gets DQ based on 2 years at the 2023 snapshot.

5. **Risk flags deduplicated (P1.3):** `risk_score` sums severity for
   UNIQUE flag codes. One NEGATIVE_EQUITY = 8, not 8+8+8.

6. **Methodology version semantics:** P1.0 = complete P1 methodology.
   Component versions (P1.1, P1.2) are task names, NOT methodology releases.
   PM increments, not coding agent.

7. **Benchmark provenance exit criterion:** Changed to "existing benchmark
   provenance remains intact" (P0 feature, not re-implemented in P1).

8. **`momentum_history_years` defined:** = analysis_date - earliest
   snapshot_date (span to now).

9. **Quadrant + momentum_confidence:** Quadrant reflects calculated signal;
   momentum_confidence indicates reliability. Both surfaced to users.

Reviewer stated: "Once those points are corrected, I would be comfortable
giving v4 the final methodology gate and moving to implementation."

Spec: docs/P1_ARCHITECTURE_SPEC.md (v5)
Approved by: External reviewer (ChatGPT) + PM
Status: **APPROVED — DEC-008 PASSED.** Three final textual corrections applied
(parity wording, risk definition, confidence units). v5 is the final
methodology specification. P1 implementation may proceed.
Sequencing: P1.5 → P1.3 → P1.4 → P1.1 → P1.2.

## DEC-009
Date: 2026-08-30
Decision: Provenance surface — `fundamental_metrics` (long table) holds
per-metric `source_accn`, `source_form`, `source_filing_date`, `period_end`,
`period_type`, `fy`, `fp`. `ranking_results` gets a per-ticker
`primary_source_accn`, `primary_source_form`, `primary_source_filing_date`
(the filing that sourced the most metrics for that ticker; ties broken by
latest `filing_date`). The ranking CSV stays narrow; every metric is auditable
via `fundamental_metrics` queried by `(ticker, analysis_date, metric_name)`.
Reason: Per-metric columns on the ranking CSV would bloat it; the long table
already exists for per-metric auditability. The per-ticker summary gives a
quick "which filing drove this ranking" without per-metric CSV columns.
Approved by: PM / Human
Status: Accepted
Reference: P0.4

## DEC-010
Date: 2026-08-30
Decision: TTM provenance — TTM metrics get `source_accn = NULL`,
`source_form = "TTM"`, `period_type = "ttm"`, with `period_end` = the last
quarter's end date and `source_filing_date` = the latest-filed quarter's
`filed` date. Validation treats `source_form = "TTM"` as a known composite
gap, NOT as missing provenance. Derived ratios whose primary input was
TTM-overridden are also marked `source_form = "TTM"`.
Reason: A TTM value is a composite of up to four quarters from potentially
different filings; fabricating a single accn would be misleading. Honest
NULL accn with an explicit "TTM" marker preserves auditability without
inventing provenance.
Approved by: PM / Human
Status: Accepted
Reference: P0.4

## DEC-011
Date: 2026-08-30
Decision: Amendment handling — the latest-filed fact for a given
`(cik, metric, fy, fp)` wins (existing `_pivot_yearly` sort-by-`filed` +
`aggfunc="last"` semantics). A 10-K/A filed later supersedes the original
10-K. `validate_provenance` reports how many metrics are sourced from
amendments (`is_amendment = true` via `filings` join) so the influence is
auditable, but amendments are NOT rejected.
Reason: Restatements are a legitimate data reality; rejecting amendments would
lose corrected information. P0.4 makes amendment influence auditable; whether
to reject amendments is a separate methodology decision.
Approved by: PM / Human
Status: Accepted
Reference: P0.4

## DEC-022
Date: 2026-09-13
Decision: P2 architecture spec v0.5 methodology decisions — APPROVED via
external methodology gate (review rounds 1–5). Key decisions:

1. **Methodology version unchanged:** P2 does NOT change
   `methodology_version` from `"P1.0"`. Methodology version changes only
   when the numerical ranking/momentum methodology changes. Screening,
   explainability, presentation, and reliability metadata do not create a
   new scoring methodology version. (Critical: changing it would break
   P1.2's `historical_scores` trajectory filtering.)

2. **Benchmark reliability (resolves DEBT-001/002):** Five operational
   bands (INVALID/LOW/MODERATE/GOOD/STRONG) over group-level population `n`
   (cutoffs 2/5/10/20, configurable). Group-level, NOT per-metric. Unknown/
   missing groups → `INVALID`. Reliability gates screening and
   explainability ONLY — never scoring, quality, risk, confidence, or
   momentum (DEC-004 percentile unchanged).

3. **Reliability enum is ordinal:** `BenchmarkReliability` IntEnum
   INVALID=0..STRONG=4; ordinal comparisons only. Persisted as enum name
   VARCHAR (e.g. `"MODERATE"`), never integer. Band config validated as
   ordered partition at startup (fail fast).

4. **Screening:** Config-driven (`config/screens.yaml`), independent and
   overlapping screens (no exclusivity). Initial screens: TOP_QUALITY,
   BEST_IN_CLASS, QUALITY_IMPROVING, EMERGING_WINNERS, QUALITY_WITH_RISK,
   QUALITY_DETERIORATING, FUNDAMENTALLY_BROKEN, INSUFFICIENT_DATA.
   VALUE_TRAP deferred to P3 (requires valuation dimension).

5. **Stock profile:** Presentation layer over `ranking_results` row (no
   second scorer). Text + JSON. Explicit null/N/A for genuinely missing
   values; reliability renders `INVALID` (a computed value), not null.

6. **Explainability:** Structured machine-readable reason codes internally;
   flattened to semicolon-separated strings only at CSV export.

7. **P2 task-spec safeguards:** P2.1 must inspect existing `*_n` semantics
   before coding (no modification of P1 calculation). P2.2 must verify
   actual P1 `quality_status`/`risk_status`/`quality_trend`/`quadrant`
   vocabulary from the implementation — not inferred from the spec.

Reason: P2 adds decision-actionable output (screening, profiles,
explainability) on top of the P1 intelligence layer without contaminating
the approved P1 methodology.
Approved by: External reviewer (ChatGPT) + PM
Status: Accepted — P2 methodology gate PASSED
Spec: docs/P2_ARCHITECTURE_SPEC.md (v0.5)
Sequencing: P2.1 → P2.2 → P2.3 → P2.4 → P2.5
