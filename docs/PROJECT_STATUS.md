# Project Status

Short-form status. The PM updates this after each accepted milestone.

**Project:** Fundamental Stock Ranking
**Repo:** `vialliw/fundamental_stock_ranking` (branch `master`)
**Last accepted commit:** `98fe945` — P2.4: machine-readable reason codes (derived `Reason` objects; leader/categorical/red-detail invariants; REASONS block + `reasons` JSON in stock profile)
**Last QA result:** PASS (P2.4 — external review APPROVED round 1; 53 new tests; 348 tests verified incl. standalone parity rerun; real 2026-08-29 QLYS/SNDK runs; `methodology_version` P1.0 preserved)
**Current milestone:** P1 milestone COMPLETE. P2.1 COMPLETE. P2.2 COMPLETE. P2.3 COMPLETE. P2.4 COMPLETE; P2.5 Output Design is NEXT.
**Current blocking issues:** None
**Active task spec:** P2.5 task-spec derivation pending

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
- P2.2 Screening engine — PASS (`3edcd1b`) — 8 config-driven screens; `notna()`-masked predicates; ordinal `BenchmarkReliability` via `value_from` (single source); `screen --date/--only` → `screen_results/` CSVs; 58 new tests; 266 unit tests; real run: BEST_IN_CLASS 35, EMERGING_WINNERS 14, INSUFFICIENT_DATA 161, TOP_QUALITY/FUNDAMENTALLY_BROKEN 0 (calibration obs → DEBT-010).
- P2.3 Stock profile — PASS (`361ddf4`) — persisted-row-only reporting layer; native-type normalization; group percentiles `100*(n-r+1)/n` from stored rank/n; strict reliability contract (Unknown→INVALID rendered, corrupt→raise); persisted `why_good`/`why_bad` only; single-row `ScreeningEngine.apply_all` membership (proven equivalent); `stock-profile --ticker/--date/--format` → `stock_profile_{T}_{D}.{txt,json}`; JSON-only stdout; 29 new tests; 295 unit tests; real run: QLYS Known-peer (BEST_IN_CLASS) + SNDK Unknown-peer (N/A + INVALID).
- P2.4 Explainability extensions — PASS (`98fe945`) — `ranking/reasons.py` derived `Reason` objects (fixed §6.3 vocabulary, `kind` polarity, red-flag enrichment from persisted `red_flag_details`); strict invariants (impossible leaders raise, categorical drift raises, absent column→`KeyError` vs NULL→legitimate); leader caution suffix via ordinal reliability vs config min; `REASONS` text block + `reasons` JSON in profile; 53 new tests; 348 tests verified (resource-interrupted full run + standalone parity pass); real run: QLYS (BEST_PEER_GROUP n=69 STRONG) + SNDK (no peer leader, enriched DILUTION, WEAK_QUALITY).

## Current
- None (P2.4 complete; P2.5 task-spec derivation next)

## Next
- P2.5 Output design (task-spec derivation, then implementation)
- P2 design debt resolution: DEBT-001/002 RESOLVED by P2.1; DEBT-003 (classification coverage), DEBT-007 (filings table), DEBT-009 (trajectory provenance) deferred

## Known design debt (see DESIGN_DEBT.md)
1. ~~Small peer-group sample sizes (median peer n=15, industry n=17; min n=1).~~ RESOLVED — P2.1 reliability bands (`7038351`).
2. ~~Benchmark reliability not yet adjusted (must precede P2 screening).~~ RESOLVED — P2.1 (`7038351`).
3. Classification coverage incomplete (peer 48.5%, industry 60.2%).
4. ~~Fundamental momentum not implemented (P1.2).~~ RESOLVED — P1.2 implemented (`c5e9453`).
5. `historical_scores` does not store `analysis_date` / `trajectory_id` (P2 design debt, see P1.2 spec).
6. Screen-threshold calibration: `TOP_QUALITY`/`FUNDAMENTALLY_BROKEN` select 0 on 2026-08-29 — monitor across snapshots (DEBT-010); no threshold change without review.

## Test baseline
- `pytest tests/unit` → 348 passed as of P2.4 (includes full-universe parity gate; verified via full run + standalone parity rerun after a transient system MemoryError)
- Full `rank` → 1,125 companies; securities/classification/benchmark reports
  all PASS; silent fallbacks = 0
- Historical integration → 15 passed (1:45:48); full-universe parity 0.00e+00

## Local-only / untracked
- `config/universe_test.yaml`, `verf1.py`, `populate_companies.py`,
  `test_without_download.ps1`, and several `docs/chatgpt.review.*.md` files
  remain untracked. Not blocking.
