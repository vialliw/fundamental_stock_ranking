# Project Status

Short-form status. The PM updates this after each accepted milestone.

**Project:** Fundamental Stock Ranking
**Repo:** `vialliw/fundamental_stock_ranking` (branch `master`)
**Last accepted commit:** `cd49b17` — P2.5: output design (65-col curated CSV; derived `screens`/`reason_codes`; `_latest` Parquet set; historical-export compatibility boundary)
**Last QA result:** PASS (P2.5 — external review APPROVED round 2; 31 new tests; 379/379 full suite incl. parity gate; real 2026-08-29 export verified; `methodology_version` P1.0 preserved)
**Current milestone:** P1 milestone COMPLETE. **P2 milestone COMPLETE** (P2.1–P2.5 all PASS). **P3 architecture v0.5 APPROVED**; **P3.1 implementation COMPLETE — ACCEPTED** (external review, commit `6a57702` pinned). **P3.2 implementation COMPLETE — ACCEPTED** (external review, commits `28d2477`/`1789a6c`/`3593479`) — R0 hard gate PASSED, 38/38 marketdata tests green, full-universe run verified (1,133/1,133, 2.73M VALID).
**Current blocking issues:** none for P3.1 — full-universe run complete and reported (`Devin_20261017_P3_1_implementation.md`); evidence-registry coverage is curated (unregistered events fail closed → UNAVAILABLE, by design; ~2,350 events remain for follow-on curation).
**Active task spec:** `docs/tasks/P3.4_value_trap_valuation_surfaces.md` **v2 IN REVIEW** (v1 `6a326b7` → review-1 NEEDS_REVISION, 4 blocking + 2 minor applied in v2; resubmitted to expert-cathy thread 2026-10-21). Prior specs: `docs/tasks/P3.1_market_data_ingestion.md` **v5 APPROVED** — implementation ACCEPTED; `docs/tasks/P3.2_valuation_metrics.md` **v7 APPROVED** — implementation ACCEPTED; `docs/tasks/P3.3_relative_valuation.md` **v2 APPROVED** — **R0 gate PASSED → implementation ACCEPTED** (`48fa010` + regression-fix `b7888ba`; report `Devin_20261020_P3_3_implementation.md`, external acceptance verdict `STATUS: APPROVED` 2026-10-21).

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
- P2.5 Output design — PASS (`660887a` + `cd49b17`) — `MAIN_CSV_COLUMNS` 65-col curated whitelist (budget 70); derived `screens`/`reason_codes` at export via implemented P2.2/P2.4 APIs (never persisted); surface separation (CSV curated / Parquet schema+2 / JSON +2+structured `reasons`); `_latest` set (`ranking_latest.csv` byte-copy, `fundamentals_latest`/`benchmarks_latest`/`historical_scores` parquet) only on `MAX(analysis_date)` export, stage-then-publish; benchmarks long-format echo w/ NULL-aware constancy; `fundamental_metrics` single-date invariant; pre-P2.1 snapshots fail fast with actionable reconstruction error (AC12 boundary); 31 new tests; 379 unit tests; real run: QLYS BEST_IN_CLASS + 8 reason codes, benchmarks 960 rows industry+peer_group.
- **P2 milestone COMPLETE** — P2.1–P2.5 all PASS; methodology `"P1.0"` frozen throughout; derived-not-persisted architecture held end-to-end.

## Current
- P3 architecture spec **v0.5 APPROVED** — external review closed at round 10 (`7a2ae7f`)
- P3.1 Market Data Ingestion spec **v5 APPROVED** (`8c71ad2`); **R0 gate PASSED** (12/12 checks, `Devin_20260930_P3_1_R0_evidence.md`); **implementation ACCEPTED at `6a57702`** — `marketdata/` package landed (canonical serializers incl. verified 495-byte policy golden vector, yfinance adapter w/ fail-closed error taxonomy, evidence-registry classification, stream-set-diff lineage + tombstones, (D,V] reconstruction engine, immutable factor/policy/qualification/history stores, idempotent `market_prices` + state-matrix enforcement, runner with outage contract + invalidation closure, `prices` CLI + `--revalidate`, `market_data` config + `event_evidence.yaml` registry); 38/38 unit tests green; **full-universe real run complete** — 1,133/1,133 tickers covered, 2,656,095 VALID / 350,957 UNAVAILABLE; first curation pass (40 SEC-verified entries in `event_evidence.yaml`) lifted +69,216 rows to 2,725,311 VALID; oracle closes reproduce exactly (AAPL $499.23, TSLA $2,213.40, WMT $175.56); completion report `Devin_20261017_P3_1_implementation.md` — **ACCEPTED** at commit `6a57702` after Option-A derivation-state rebuild
- P3.2 PIT Valuation Metrics task spec **v7 APPROVED** (`9015f64`); **R0 GATE PASSED → IMPLEMENTATION AUTHORIZED** (P3.1 `6a57702`; evidence `Devin_20261019_P3_2_R0_evidence.md`); **implementation ACCEPTED** at `3593479` (revised report; `28d2477` R7r governance machinery + `1789a6c` fact_adjudications channel + `_select_role_winner` truncation fix) — `valuation/` package (engine, deterministic TTM builder w/ issuer-FYE anchoring + phantom-gap + stub exclusion, dedicated r2-sourced shares normalization 91,835 rows/1,033 tickers, governance map + ADR history + bindings, invalidation consumer, XNYS session calendar), 57-col DDL + 6 governance tables, CLI merge seams + `--skip-valuation`, 81/81 valuation tests (57 core + 15 TestGovernanceR7r + 9 TestAdjudication); real-universe evidence: 1,125-ticker probe (market_cap 1,008 / pe 795 / ev_ebitda 474 / peg 498 non-null), **valuation-enabled full-universe `rank` persisted 1,125 `valuation_evaluated=TRUE` rows** (market_cap 1,010 / EV 806 / pe_ttm 796 / peg 500 / ebitda_ttm 723 / revenue_ttm 1,029; adjudicated audit trails; 3,377 legacy rows untouched; `add_valuation` non-mutation guard passed — AC9); `rank --skip-valuation` persisted FALSE rows + 4/4 validation reports PASS; the 8 conflict tickers resolved via 14 curated `fact_adjudications` entries with per-cell documentary provenance (10-K/A restatements, SEC frame designations, successor/carve-out scopes, nil-tag artifacts); report `Devin_20261019_P3_2_implementation.md`
- Spec review-cycle skills + `docs/REVIEW_WORKFLOW.md` committed (`58d2a8a`, `d1eb7a3`); historical governance trail committed (`5a0f81c`)

## Next
- **P3.1 acceptance → P3.2**: P3.1 implementation ACCEPTED at `6a57702` (report `Devin_20261017_P3_1_implementation.md`) — P3.2 R0 gate PASSED — implementation authorized; follow-on = ongoing `event_evidence.yaml` curation. Then P3.2 → P3.3 → P3.4 (P3.5 = separate methodology gate). **Resolved**: P3.1 R0.3 normalized-basis finding was resolved by the approved reconstruction-contract amendment (provider landscape research preserved in `Devin_20260917_P3_1_R0_blocker.md` for future multi-source work). **Reconstruction-contract amendment APPROVED at architecture level**: `docs/tasks/P3_CA_reconstruction_proposal11_for_review.md` (v11; v10 = `53870e0` received APPROVE WITH REQUIRED CLEANUPS at review-10, all applied exactly — qualification-relation/immutable-store invariants, concrete canonical policy JSON, P3.1 v5 + P3.2 v7 version governance; R0.5 gate and policy scope preserved). Canonical `P3_ARCHITECTURE_SPEC.md` **v0.5 APPROVED** — external chatgpt-review cycle CLOSED at round 10 (`STATUS: APPROVED`; artifacts in `C:\Users\user\.devin\external_review\rev\P3_ARCHITECTURE_SPEC_v1–v10*`): amendment integrated (§3.6 reconstruction contract, §3.2 schema, `RECONSTRUCTION_UNAVAILABLE`, AC16–AC20) plus 10 rounds of added contracts — deterministic canonical-source price selection, class/currency/PIT price-session anchoring for shares + fundamentals, share-basis roll-forward with `share_count_factor` provenance, issuer-level market cap (single-class vs `Σ(class_price × class_shares)` on one session/currency, one representation per economic class, effective-dated ADR ratio), separate valuation-side invalidation, AC21–AC28, P3.2→v7 governance. **Status**: R0 gate PASSED (12/12 — `Devin_20260930_P3_1_R0_evidence.md`); P3.1 implementation ACCEPTED at `6a57702` (code + tests + full-universe run + Option-A derivation rebuild verified); **P3.2 R0 gate AUTHORIZED** — next: re-inspect actual P3.1 seams, update P3.2 header/Inputs to the accepted commit, run P3.2 R0 only (no P3.2 code before gate ruling). **Current**: P3.2 ACCEPTED (`d0b5956`); **P3.3 ACCEPTED** (v2 spec, `48fa010` + `b7888ba`, verdict `STATUS: APPROVED` 2026-10-21 — full-universe 1,125-row relatives persisted, 534/534 chunked tests green) — next: **P3.4 task spec** (VALUE_TRAP screen, profile `VALUATION` block, CSV-addition decision on measured coverage); P3.5 composite integration remains a separate methodology gate.
- P2 design debt resolution: DEBT-001/002 RESOLVED by P2.1; DEBT-003 (classification coverage), DEBT-007 (filings table), DEBT-009 (trajectory provenance) deferred

## Known design debt (see DESIGN_DEBT.md)
1. ~~Small peer-group sample sizes (median peer n=15, industry n=17; min n=1).~~ RESOLVED — P2.1 reliability bands (`7038351`).
2. ~~Benchmark reliability not yet adjusted (must precede P2 screening).~~ RESOLVED — P2.1 (`7038351`).
3. Classification coverage incomplete (peer 48.5%, industry 60.2%).
4. ~~Fundamental momentum not implemented (P1.2).~~ RESOLVED — P1.2 implemented (`c5e9453`).
5. `historical_scores` does not store `analysis_date` / `trajectory_id` (P2 design debt, see P1.2 spec).
6. Screen-threshold calibration: `TOP_QUALITY`/`FUNDAMENTALLY_BROKEN` select 0 on 2026-08-29 — monitor across snapshots (DEBT-010); no threshold change without review.

## Test baseline
- `pytest tests/` → **534 passed** (379 pre-P3 baseline + 38 P3.1 + 117 valuation = 81 P3.2 + 36 P3.3; chunked runs all green)
- Full `rank` → 1,125 companies; securities/classification/benchmark reports
  all PASS; silent fallbacks = 0; `rank --skip-valuation` persists FALSE markers + NULL payload
- Historical integration → 15 passed (1:45:48); full-universe parity 0.00e+00

## Local-only / untracked
- `config/universe_test.yaml`, `verf1.py`, `populate_companies.py`,
  `test_without_download.ps1`, and several `docs/chatgpt.review.*.md` files
  remain untracked. Not blocking.
