# Project Status

Short-form status. The PM updates this after each accepted milestone.

**Project:** Fundamental Stock Ranking
**Repo:** `vialliw/fundamental_stock_ranking` (branch `master`)
**Last accepted commit:** `7038351` — P2.1: benchmark reliability bands (IntEnum, group-level n, INVALID on missing)
**Last QA result:** PASS (P2.1 — external review APPROVED round 2; 208 unit tests; full-universe parity + persistence read-back; 1125 tickers)
**Current milestone:** P1 milestone COMPLETE. P2.1 COMPLETE; P2.2 Screening Engine is NEXT.
**Current blocking issues:** None
**Active task spec:** P2.2 task-spec derivation pending

## Completed
- P0.1 Security identity — PASS (`b292685`)
- P0.2 Classification taxonomy — PASS (`cdd2c62`)
- P0.3 Benchmark integrity — PASS (`a69df87`)
- P0.4 Data / filing provenance — PASS (`8ddf042`)
- P0.5 Final data-quality validation — PASS (`5fde20c`)
- P0.6 Stability fixes regression tests — PASS (`2c814cf`)
- **P0 milestone COMPLETE** — 107 tests; 1125 tickers; 5-layer validation all PASS; P0 exit criteria met
- P1 architecture spec v5 — APPROVED (`9f3f8b4`, DEC-008 PASSED)
- P1.5 Meaningful leader fields — PASS (`14fc00c`) — 113/113 tests
- P1.3 Quality/risk separation — PASS (`6ad627e`) — 123/123 tests
- P1.4 Confidence model — PASS (`664a826`) — 130/130 tests
- P1.1 Historical reconstruction engine — PASS (`e243a07`) — 145/145 tests; full-universe parity 0.00e+00 deviation
- P1.2 Fundamental momentum, slope, quadrant, confidence — PASS (`c5e9453`) — external review APPROVED; 181 passed + 15 historical integration; 1125 tickers; 0 NaN momentum; 4.56s runtime
- P2 architecture spec v0.5 — APPROVED (DEC-022, 5 external review rounds)
- P2.1 Benchmark reliability bands — PASS (`7038351`) — 208 unit tests; full-universe parity + `ranking_results` persistence read-back; VARCHAR enum names; `methodology_version` P1.0 preserved. DEBT-001/002 resolved.

## Current
- None (P2.1 complete; P2.2 task-spec derivation next)

## Next
- P2.2 Screening engine (task-spec derivation, then implementation). Carry forward: inspect actual P1 status vocabularies from code/DB before predicates; convert persisted reliability strings to `BenchmarkReliability` for ordinal comparison.
- P2.3–P2.5 per P2 spec sequencing
- P2 design debt resolution: DEBT-001/002 RESOLVED by P2.1; DEBT-003 (classification coverage), DEBT-007 (filings table), DEBT-009 (trajectory provenance) deferred

## Known design debt (see DESIGN_DEBT.md)
1. ~~Small peer-group sample sizes (median peer n=15, industry n=17; min n=1).~~ RESOLVED — P2.1 reliability bands (`7038351`).
2. ~~Benchmark reliability not yet adjusted (must precede P2 screening).~~ RESOLVED — P2.1 (`7038351`).
3. Classification coverage incomplete (peer 48.5%, industry 60.2%).
4. ~~Fundamental momentum not implemented (P1.2).~~ RESOLVED — P1.2 implemented (`c5e9453`).
5. `historical_scores` does not store `analysis_date` / `trajectory_id` (P2 design debt, see P1.2 spec).

## Test baseline
- `pytest tests/unit -q` → 181 passed, 3 deselected (slow integration) as of P1.2
- Full `rank` → 1,125 companies; securities/classification/benchmark reports
  all PASS; silent fallbacks = 0
- Historical integration → 15 passed (1:45:48); full-universe parity 0.00e+00

## Local-only / untracked
- `config/universe_test.yaml`, `verf1.py`, `populate_companies.py`,
  `test_without_download.ps1`, and several `docs/chatgpt.review.*.md` files
  remain untracked. Not blocking.
