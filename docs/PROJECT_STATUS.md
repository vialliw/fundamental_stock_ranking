# Project Status

Short-form status. The PM updates this after each accepted milestone.

**Project:** Fundamental Stock Ranking
**Repo:** `vialliw/fundamental_stock_ranking` (branch `master`)
**Last accepted commit:** `a69df87` — P0.3 (closed); P0.4 at `bdecf0c` pending follow-up fixes
**Last QA result:** PASS WITH FOLLOW-UP (P0.4 — 3 P2 defects to fix)
**Current milestone:** P0.4 — Filing / data provenance (PASS WITH FOLLOW-UP, fixes pending)
**Current blocking issues:** None (follow-up fixes are in-scope, not blocking)
**Active task spec:** `docs/tasks/P0.4_filing_provenance.md` (implemented); follow-up fix task pending

## Completed
- P0.1 Security identity — PASS (`b292685`)
- P0.2 Classification taxonomy — PASS (`cdd2c62`)
- P0.3 Benchmark integrity — PASS (`a69df87`)

## Current
- P0.4 Data / filing provenance — spec to be drafted by PM

## Next
- P0.5 Final data-quality validation
- (P1 is gated; see ROADMAP.md)

## Known design debt (see DESIGN_DEBT.md)
1. Small peer-group sample sizes (median peer n=15, industry n=17; min n=1).
2. Benchmark reliability not yet adjusted (must precede P2 screening).
3. Classification coverage incomplete (peer 48.5%, industry 60.2%).
4. Fundamental momentum not implemented (P1.2).

## Test baseline
- `pytest tests/unit -v` → 70 passed (as of P0.3)
- Full `rank` → 1,126 companies; securities/classification/benchmark reports
  all PASS; silent fallbacks = 0

## Local-only / untracked
- `config/universe_test.yaml`, `verf1.py`, `populate_companies.py`,
  `test_without_download.ps1`, and several `docs/chatgpt.review.*.md` files
  remain untracked. Not blocking.
