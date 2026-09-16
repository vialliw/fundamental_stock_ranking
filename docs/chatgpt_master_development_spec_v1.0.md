# Fundamental Stock Ranking — Remediation & Enhancement Plan

## Master Development Specification v1.0

### 1. Mission

Improve the existing Fundamental Stock Ranking pipeline so that it becomes a reliable, auditable and useful stock-discovery system.

The immediate goal is **NOT to add more financial metrics or valuation**.

The immediate goal is to make the existing ranking data correct, internally consistent, explainable and useful for identifying:

1. high-quality companies;
2. best-in-class companies within their peers;
3. improving companies;
4. high-quality companies with significant risks;
5. fundamentally weak/broken companies;
6. companies with insufficient data.

The ticker universe remains configuration-driven. Do not hard-code the universe into Python source code.

---

# 2. Current baseline

Latest generated output:

`C:\Intel\parquet\Fundamental_stock_ranking\output\ranking_2026-08-27.csv`

Expected universe:

* 1,126 ranking rows currently
* no `SIC ####` industry labels
* `latest_fiscal_period` populated

Existing functionality includes:

* confidence_adjusted_score
* fundamental_percentile
* investment_status
* quadrant
* quadrant_intensity
* latest_fiscal_period
* sector
* industry
* peer_group
* sector_rank / count
* industry_rank / count
* peer_group_rank / count
* best_in_industry
* best_in_peer_group
* best_in_sector
* why_good
* why_bad
* red_flags / positive flags
* pipeline --skip-ingest
* external STOCK_FUNDAMENTAL_CONFIG
* local testing scripts

---

# 3. Development rule

Work in priority order.

DO NOT implement lower-priority features until the current priority has passed its acceptance criteria.

Priority order:

P0 = correctness / data integrity
P1 = ranking model correctness
P2 = usability / explainability
P3 = future investment intelligence

If an existing feature is currently broken, fix it rather than adding another layer around it.

Do not silently hide errors with fallbacks.

When required data is unavailable, explicitly mark the output as unavailable/insufficient and report the reason.

---

# 4. P0 — DATA INTEGRITY

## P0.1 Unique security/ticker validation

The latest CSV contains 1,126 rows but only 1,118 unique tickers.

Investigate all duplicate tickers.

Do NOT blindly drop duplicates.

Determine whether each duplicate represents:

* accidental duplicate ingestion;
* multiple securities/share classes;
* legitimate distinct securities;
* duplicate database records.

Define a canonical security identity using the strongest available identifiers, such as:

* ticker;
* CIK;
* security identifier;
* issuer identity.

The final ranking output must contain one row per intended ranking security.

Add an explicit validation step.

Acceptance criteria:

* No accidental duplicate securities in final ranking output.
* Legitimate multiple share classes are handled deliberately and documented.
* Validation reports:

  * total rows;
  * unique securities;
  * duplicate groups;
  * reason/action for each duplicate class.
* Pipeline should fail or explicitly flag unresolved duplicate-security conditions.

---

# 5. P0.2 Investment sector classification

The current sector classification contains economically incorrect mappings for some companies.

Do NOT assume SIC description = investment sector.

Maintain separate concepts:

* sic_code
* sic_description
* investment_sector
* investment_industry
* peer_group

Use a documented investment-oriented sector taxonomy.

The exact taxonomy may be implemented using configuration rather than hard-coded logic.

Minimum requirement:

* sector assignments must be economically sensible;
* mapping must be deterministic;
* unknown/unmapped companies must be explicitly reported;
* do not silently assign an incorrect sector.

Produce a classification coverage report.

Acceptance criteria:

* 100% of ranking securities have either a valid investment sector or explicit `UNKNOWN`.
* No raw `SIC ####` strings in investment classification fields.
* Classification logic is documented.
* Include validation examples covering at least:

  * technology/software;
  * semiconductor;
  * financial/bank;
  * insurance;
  * healthcare/biotech;
  * industrial;
  * energy;
  * consumer;
  * REIT/real estate;
  * utilities;
  * communication services.

---

# 6. P0.3 Peer-group classification

Current output has `peer_group = Unknown` for effectively the entire universe.

This means peer-group ranking is currently non-functional.

Investigate why the bundled `sic_sectors.yaml` mapping does not match the actual classifications.

Do not simply map every Unknown company to a generic fallback.

Required hierarchy:

investment_sector
-> investment_industry
-> peer_group

Peer group should represent economically comparable businesses.

Acceptance criteria:

* Peer-group mapping coverage >= 95% for companies where classification data is available.
* Unknown classifications are explicitly reported.
* `peer_group_rank` and `peer_group_count` are only calculated within the actual peer group.
* No peer-group ranking may silently fall back to global ranking.
* Add `peer_group_mapping_coverage` to validation output.
* If coverage falls below the configured threshold, report a clear warning/error.

---

# 7. P0.4 Benchmark provenance

For every industry/peer/sector-relative statistic, record:

* benchmark_source
* benchmark_sample_size

Possible benchmark_source values:

* PEER_GROUP
* INDUSTRY
* SECTOR
* GLOBAL
* NONE

Do not silently substitute global statistics for a peer/industry statistic.

If a fallback is necessary, make the fallback explicit.

Example:

benchmark_source = GLOBAL
benchmark_sample_size = 1126

is acceptable.

Pretending that this is an INDUSTRY benchmark is not.

Acceptance criteria:

* Every relative metric has identifiable benchmark provenance.
* Sample size is available.
* Tests cover:

  * sufficiently large peer group;
  * small peer group;
  * missing peer group;
  * missing metric.

---

# 8. P0.5 Fiscal-period and filing provenance

`latest_fiscal_period` is now populated. Preserve this improvement.

Add/verify the following metadata wherever available:

* latest_fiscal_period
* period_end
* period_type
* filing_date
* filing_form
* accession_number

The objective is to make every ranking result auditable back to the SEC filing/source observation.

Acceptance criteria:

A user can select a stock and determine which reporting period and filing generated the fundamental data.

---

# 9. P0.6 Existing stability fixes

Preserve and regression-test:

* negative revenue CAGR must not create complex128;
* empty ranking export must not crash because of NaT.

Add regression tests for both.

---

# 10. P0 EXIT CRITERIA

Do not proceed to P1 until all of the following are true:

[ ] No unresolved accidental duplicate securities
[ ] Investment sector classification validated
[ ] Peer-group mapping functional
[ ] No silent benchmark fallback
[ ] Benchmark provenance available
[ ] Fiscal-period provenance available
[ ] Existing stability fixes have regression tests
[ ] Full local pipeline completes successfully
[ ] Output validation report generated

---

# 11. P1 — FUNDAMENTAL MOMENTUM

The latest CSV contains:

* score_change_1q
* score_change_1y
* quality_trend
* fundamental_momentum
* quadrant
* quadrant_intensity

but these fields are currently null.

Do not generate quadrants until the underlying momentum data is valid.

The system must distinguish:

CURRENT QUALITY
from
FUNDAMENTAL TREND

Historical financial statements already exist, so investigate how to reconstruct historical factor/composite scores.

Do not simply compare today's raw revenue with last year's revenue and call that fundamental momentum.

The preferred conceptual model is:

historical financial observations
-> historical factor scores
-> historical composite scores
-> score trajectory
-> fundamental momentum

Required outputs:

* score_change_1q
* score_change_1y
* quality_trend
* fundamental_momentum
* quadrant
* quadrant_intensity

Definitions must be documented.

At minimum distinguish:

* IMPROVING
* STABLE
* DETERIORATING
* INSUFFICIENT_HISTORY

Quadrant should be based on:

X = fundamental momentum
Y = current fundamental quality

Conceptually:

HIGH QUALITY + IMPROVING = strongest quality candidates
HIGH QUALITY + DETERIORATING = quality deterioration
LOW QUALITY + IMPROVING = emerging/turnaround
LOW QUALITY + DETERIORATING = weakest candidates

Acceptance criteria:

* No null momentum fields for securities with sufficient historical data.
* Securities without sufficient history explicitly receive INSUFFICIENT_HISTORY.
* Quadrant is never silently generated from missing data.
* Historical score calculation is reproducible.
* Add unit/integration tests using known historical data.

---

# 12. P1 — Separate QUALITY from RISK

The current `investment_status` mixes quality and risk.

Replace the conceptual model with two independent classifications:

quality_status
risk_status

Suggested quality values:

* EXCEPTIONAL
* EXCELLENT
* GOOD
* AVERAGE
* WEAK
* POOR
* INSUFFICIENT_DATA

Suggested risk values:

* NORMAL
* CAUTION
* HIGH_RISK
* CRITICAL
* INSUFFICIENT_DATA

Do not force these exact labels if a better taxonomy is justified, but preserve the separation.

Example:

A company can be:

quality_status = EXCELLENT
risk_status = HIGH_RISK

This is preferable to calling the company simply `WATCH`.

Acceptance criteria:

* Quality and risk are independently calculated.
* Thresholds are configuration-driven.
* Distribution statistics are reported after a full run.
* Status thresholds are justified/documented.

---

# 13. P1 — Confidence model

Keep:

* composite_score
* data_quality_score
* confidence_adjusted_score

However, review whether the current linear multiplication:

composite_score * data_quality_score / 100

is economically appropriate.

Prefer a model where:

1. data quality affects confidence;
2. extremely poor data can make a security ineligible;
3. moderate data incompleteness does not automatically destroy the fundamental score.

A possible approach is a soft confidence multiplier plus a hard data-quality eligibility threshold.

Do not blindly implement this example if analysis shows a better model.

Document the chosen formula.

Acceptance criteria:

* raw fundamental quality remains available;
* confidence-adjusted quality remains available;
* low-data securities cannot silently become top research candidates;
* data quality has a measurable effect;
* thresholds/formula are configuration-driven;
* tests cover DQ = 100, 80, 60, 40 and very low DQ.

---

# 14. P1 — Relative ranking hierarchy

Provide:

* global rank / percentile
* sector rank / percentile
* industry rank / percentile
* peer-group rank / percentile

Also provide counts.

`best_in_industry`, `best_in_sector`, and `best_in_peer_group` must have meaningful definitions.

Do not consider a one-company industry meaningful best-in-class evidence.

Add meaningful leader fields if appropriate, e.g.:

best_in_industry
best_in_industry_meaningful

where meaningfulness requires a configurable minimum group size.

Suggested default:

minimum meaningful group size = 5

but make it configuration-driven.

---

# 15. P1 EXIT CRITERIA

Do not proceed to P2 until:

[ ] Fundamental momentum is populated correctly
[ ] Historical score trajectory works
[ ] Quadrants are valid
[ ] Quality/risk are separate
[ ] Confidence model documented/tested
[ ] Global/sector/industry/peer ranks are semantically correct
[ ] Benchmark provenance works
[ ] Full 1,126-security test run passes

---

# 16. P2 — FUNDAMENTAL FINGERPRINT

Add factor-level percentiles:

* growth_percentile
* profitability_percentile
* cash_generation_percentile
* balance_sheet_percentile
* shareholder_quality_percentile
* stability_percentile

The objective is to expose the company's fundamental profile rather than only its composite score.

Example conceptual output:

Growth             97
Profitability      98
Cash Generation    91
Balance Sheet      72
Shareholder        18
Stability          42

This allows users to distinguish:

* compounders;
* growth-at-any-cost;
* mature quality;
* turnaround;
* value trap;
* financially distressed.

Do not hard-code these labels unless they are supported by measurable rules.

---

# 17. P2 — Red flags

Red flags must become structured machine-readable reason codes.

Examples:

* HIGH_LEVERAGE
* NEGATIVE_FCF
* DILUTION
* COLLAPSING_REVENUE
* LOW_DATA_CONFIDENCE
* DECLINING_PROFITABILITY
* WEAK_CASH_CONVERSION

Each flag should have:

* code
* severity
* supporting metric(s)
* threshold/condition

Suggested severity:

* LOW
* MEDIUM
* HIGH
* CRITICAL

Add:

* red_flag_count
* high_or_critical_flag_count

Do not rely on parsing natural-language `why_bad`.

---

# 18. P2 — Positive signals

Similarly create structured positive reason codes:

* HIGH_GROWTH
* HIGH_PROFITABILITY
* HIGH_ROIC
* STRONG_FCF
* LOW_LEVERAGE
* STRONG_BALANCE_SHEET
* SHARE_BUYBACK
* IMPROVING_MARGINS
* IMPROVING_FCF

Narrative should be generated from these reason codes.

Machine-readable reason codes are the source of truth.

Narrative is presentation.

---

# 19. P2 — Explainability

Improve:

* why_good
* why_bad

Every important statement should be traceable to an underlying metric.

Example:

Instead of:

"High leverage"

prefer a structured explanation such as:

HIGH_LEVERAGE:
Debt/Equity = X
Industry percentile = Y
Benchmark sample = Z

Do not hard-code individual company explanations.

Generate explanations from data and reason codes.

---

# 20. P2 — Stock profile

Create a reusable stock-profile function or command.

Example conceptual output:

Ticker: DUOL

QUALITY
Overall percentile: 99.x
Sector percentile: xx
Industry percentile: xx
Peer percentile: xx

FACTORS
Growth: xx
Profitability: xx
Cash Generation: xx
Balance Sheet: xx
Shareholder Quality: xx
Stability: xx

MOMENTUM
Fundamental Momentum: xx
Quality Trend: IMPROVING
Quadrant: HIGH_QUALITY_IMPROVING

RISK
Data Quality: xx
Risk Status: NORMAL
Red Flags: 0

CLASSIFICATION
Sector: ...
Industry: ...
Peer Group: ...

WHY GOOD
...

WHY BAD
...

The profile must use the same underlying ranking data. Do not create a second independent scoring implementation.

---

# 21. P2 — Screening layer

Create predefined screening concepts, preferably configuration-driven.

Initial screens:

TOP_QUALITY
BEST_IN_CLASS
QUALITY_IMPROVING
EMERGING_WINNERS
QUALITY_WITH_RISK
VALUE_TRAP
FUNDAMENTALLY_BROKEN
INSUFFICIENT_DATA

Examples:

TOP_QUALITY:
high fundamental percentile
AND sufficient data quality
AND no critical red flags

BEST_IN_CLASS:
high industry/peer percentile
AND meaningful peer-group size
AND sufficient data quality

QUALITY_IMPROVING:
high quality
AND positive fundamental momentum

QUALITY_WITH_RISK:
high quality
AND high/critical risk

FUNDAMENTALLY_BROKEN:
low quality
AND significant negative factors
AND/or multiple high-severity red flags
AND preferably deteriorating momentum

Do not hard-code arbitrary thresholds without documenting and testing them.

---

# 22. P2 OUTPUT DESIGN

Do not allow the main CSV to become an unmanageable 100+ column interface.

Keep detailed raw financial metrics in a detailed dataset.

Recommended conceptual outputs:

ranking_latest.csv
concise screening/ranking fields

fundamentals_latest.parquet
detailed fundamental metrics

benchmarks_latest.parquet
sector/industry/peer benchmark statistics

historical_scores.parquet
historical factor/composite scores

screen_results/
predefined screening outputs

The exact storage format can follow the existing architecture if there is a strong reason.

---

# 23. P3 — DO NOT IMPLEMENT YET

Do not implement valuation until P0/P1/P2 are complete and validated.

Future valuation work may include:

* market capitalization
* enterprise value
* P/E
* EV/EBITDA
* EV/Sales
* P/FCF
* FCF yield
* PEG

The eventual investment framework should conceptually become:

FUNDAMENTAL QUALITY
+
FUNDAMENTAL MOMENTUM
+
VALUATION
---------

RISK

But this is future work.

---

# 24. Mandatory engineering requirements

### Configuration

Do not hard-code:

* ticker universe;
* sector thresholds;
* peer thresholds;
* quality thresholds;
* risk thresholds;
* minimum group sizes;
* screening thresholds.

Use the existing configuration architecture.

### Reproducibility

A ranking run must be reproducible from:

* configuration;
* database/data snapshot;
* code version.

### Tests

Add/maintain:

* unit tests;
* integration tests;
* regression tests;
* output validation.

### Fail loudly

Do not silently convert:

* missing classification;
* missing benchmark;
* insufficient historical data;
* duplicate securities;

into apparently valid values.

### Backward compatibility

Do not unnecessarily break:

`pipeline --skip-ingest`

or:

`STOCK_FUNDAMENTAL_CONFIG`

or existing local test workflow.

---

# 25. Required validation report

After each completed phase, run the full local pipeline and generate a concise validation report containing:

Universe:

* configured securities
* ingested securities
* ranked securities

Data integrity:

* duplicate securities
* missing fiscal period
* missing filing provenance
* missing critical metrics

Classification:

* sector coverage
* industry coverage
* peer-group coverage
* unknown classifications

Ranking:

* score distribution
* percentile distribution
* quality-status distribution
* risk-status distribution

Momentum:

* historical-score coverage
* momentum coverage
* quadrant distribution

Benchmarks:

* benchmark source distribution
* fallback count
* benchmark sample-size distribution

Flags:

* positive flag counts
* red flag counts
* critical flag counts

Output:

* row count
* unique security count
* duplicate count
* null count for mandatory columns

---

# 26. Agent operating procedure

For each priority phase:

1. Inspect the existing implementation before changing it.
2. Identify the root cause.
3. Explain the proposed implementation briefly.
4. Implement the smallest coherent change.
5. Add/update tests.
6. Run focused tests.
7. Run the full local test.
8. Inspect the generated CSV/data.
9. Produce the validation report.
10. Only then proceed to the next task.

Do not make unrelated refactors while fixing a P0/P1 issue.

If a requirement is ambiguous, prefer:

* configuration;
* explicit validation;
* documented assumptions;
  rather than silently choosing a behaviour.

---

# 27. Completion report format

After each phase, report:

PHASE:
P0.x / P1.x / P2.x

ROOT CAUSE:
...

CHANGES:

1. ...
2. ...

FILES CHANGED:
...

TESTS:
...

FULL PIPELINE:
PASS / FAIL

OUTPUT:
rows = ...
unique securities = ...
duplicates = ...
...

ACCEPTANCE CRITERIA:
[PASS] ...
[PASS] ...
[FAIL] ...

KNOWN LIMITATIONS:
...

NEXT RECOMMENDED TASK:
...

Do not claim completion if an acceptance criterion has not been demonstrated.
