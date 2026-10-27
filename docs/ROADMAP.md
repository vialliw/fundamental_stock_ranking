# Roadmap

Source of truth for milestone status. Updated by the PM after each accepted
milestone. `DECISION_LOG.md` records the rationale; this file records the
position.

## Status legend
- PASS / CLOSED — accepted against acceptance criteria; do not reopen without
  new contradicting evidence.
- NEXT — highest-priority pending task.
- Pending — scheduled, not started.
- In progress — task issued to coding agent, awaiting report/QA.
- PASS WITH FOLLOW-UP — core accepted, defects to fix before final closure.
- Blocked — cannot proceed until a dependency is resolved.

## P0 — Data integrity (can we trust the data and comparisons?)

| ID | Milestone | Status | Commit | Notes |
|----|-----------|--------|--------|-------|
| P0.1 | Security identity / duplicate handling | PASS | `b292685` | 1,126 rows; 0 dup `(cik,ticker)`; 6 multi-ticker CIK groups documented |
| P0.2 | Classification taxonomy | PASS | `cdd2c62` | Investment taxonomy; Unknown explicit; coverage sector 91.0% / industry 60.2% / peer 48.5% |
| P0.3 | Benchmark integrity | PASS | `a69df87` | Per-metric `_level/_group/_n`; silent fallbacks = 0; 70 tests |
| P0.4 | Filing / data provenance | PASS | `8ddf042` | Core + 3 P2 defect fixes (D1/D2/D3). 85 tests; regression clean (max abs diff 0.0). Closed. |
| P0.5 | Final data-quality validation | PASS | `5fde20c` | 5-layer validation + unified DataQualityReport; 103 tests; regression clean; CPER removed (1125 tickers). P0 milestone COMPLETE. |
| P0.6 | Stability fixes regression tests | PASS | `2c814cf` | 4 tests (CAGR complex128, empty export NaT); 107 tests total; no production code changed |

## P1 — Ranking intelligence (can we trust the investment score?)

| ID | Milestone | Status | Commit | Notes |
|----|-----------|--------|--------|-------|
| P1.1 | Historical factor scores | PASS | `e243a07` | 8 snapshots, 8805 rows, full-universe parity 0.00e+00; 145/145 tests |
| P1.2 | Fundamental momentum, slope, quadrant, confidence | PASS | `c5e9453` | External review APPROVED; 181 passed + 15 historical integration; 1125 tickers; 0 NaN momentum |
| P1.3 | Quality vs risk separation | PASS | `6ad627e` | 123/123 tests |
| P1.4 | Confidence model | PASS | `664a826` | 130/130 tests; piecewise-linear model |
| P1.5 | Meaningful leader fields | PASS | `14fc00c` | 113/113 tests |

## P2 — Explainability / screening

| ID | Milestone | Status | Notes |
|----|-----------|--------|-------|
| P2.1 | Benchmark reliability bands (DEBT-001/002) | PASS | `7038351` — IntEnum bands, group-level `*_rank_n`, INVALID on missing; 208 tests; persistence read-back verified; methodology P1.0 frozen |
| P2.2 | Screening engine | PASS | `3edcd1b` — 8 screens in `config/screens.yaml`; null-safe predicates; ordinal reliability via `value_from`; CLI `screen` → `screen_results/` CSVs; 58 tests; methodology P1.0 frozen |
| P2.3 | Stock profile | PASS | `361ddf4` — `reporting/profile.py` + `stock-profile` CLI; persisted-row only; group percentiles from stored rank/n; strict reliability/explanation contracts; text+JSON; 29 tests; 295 suite; methodology P1.0 frozen |
| P2.4 | Explainability extensions | PASS | `98fe945` — `ranking/reasons.py` derived `Reason` objects; fixed vocabulary + strict invariants; REASONS block + `reasons` JSON in profile; 53 tests; methodology P1.0 frozen |
| P2.5 | Output design | PASS | `660887a` + `cd49b17` — 65-col curated CSV; derived `screens`/`reason_codes`; `_latest` parquet set (fundamentals/benchmarks/historical); NULL-aware benchmark echo; stage-then-publish; pre-P2.1 snapshots fail fast w/ reconstruction guidance; 31 tests; 379 suite; methodology P1.0 frozen |

Spec: `P2_ARCHITECTURE_SPEC.md` v0.5 (APPROVED — P2 methodology gate passed in review round 5). **P2 milestone COMPLETE.**

## P3 — Valuation / investment ranking

| ID | Milestone | Status | Notes |
|----|-----------|--------|-------|
| P3 | Valuation + investment ranking | In progress | P3.1–P3.4 + **P3.6** ACCEPTED; **P3.7** consolidated classification adoption → `methodology_version P2.0` (implementation complete 2026-10-27: canonical Finviz+Yahoo labels, 588/1,125 scored = 52.3% vs 29.5%, NO_GROUP 51.6%→1.5%, cold-start momentum; acceptance review pending). **P3.5: gate APPROVED (CONDITIONAL-GO), impl spec v3 APPROVED, R0 NOT-AUTHORIZED — DORMANT** — OD4 re-measured under P2.0: 52.3% coverage / 1.5% NO_GROUP / 5-sector-fails / 1 snapshot → still FAIL (needs ≥70%, 2 consecutive). |

## Sequencing rules
- P0.5 cannot start until P0.4 is fully closed (follow-up defects fixed).
- P1 is gated by a PM-produced P1 architecture spec and external
  (ChatGPT) methodology review.
- Benchmark-reliability design debt (DESIGN_DEBT.md #1) must be addressed
  before peer/industry-relative metrics materially influence investment status
  or "best-in-class" screening (P2).

## Delivery path (2026-10-27)

Current state: ranking pipeline produces P2.0 snapshots with canonical
consolidated classification (98.5% universe coverage) and full
per-dimension provider provenance. Remaining work to "delivered":

| # | Item | Status | Blocker |
|---|------|--------|---------|
| 1 | P3.7 acceptance | submitted (external review pending) | — |
| 2 | OD4 activation gate (P3.0 composite) | DORMANT — 52.3% coverage < 70% | needs 2 consecutive P2.0 snapshots ≥70% coverage + ≤20% NO_GROUP + all qualifying sectors ≥50%; sector fails are the open gap |
| 3 | Production cadence | `prices` + `classification-reconcile` + `rank` per snapshot | prices refresh resolved the 10-16 staleness that zeroed valuation |
| 4 | Momentum cold-start | INSUFFICIENT_HISTORY (authorized) | resolves automatically as P2.0 anchors accrete (needs ~4 quarters for full 1y momentum) |
| 5 | Coverage push toward 70% | 52.3% now | remaining UNAVAILABLE = thin-industry groups + missing metric data — measure which gap dominates |
| 6 | P4+ (TBD) | — | post-delivery scope |
