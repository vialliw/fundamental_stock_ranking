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
