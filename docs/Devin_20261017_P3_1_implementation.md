# P3.1 Market Data Ingestion — Implementation & Completion Report

**Date:** 2026-10-17
**Spec:** `docs/tasks/P3.1_market_data_ingestion.md` v5 APPROVED (external
round 17, commit `8c71ad2`)
**Architecture:** `docs/P3_ARCHITECTURE_SPEC.md` v0.5 APPROVED (`7a2ae7f`)
**Implementation commit:** `7bd4193` (marketdata package + schema + CLI +
config + tests)
**Status:** IN PROGRESS — controlled real run verified; full-universe
run in flight

---

## 1. Acceptance criteria — verbatim checklist

| AC | Verbatim requirement | Status | Evidence |
|----|----------------------|--------|----------|
| AC1 | `PriceProvider` Protocol + `PriceSemantics` (incl. `close_basis`/`reconstruction_version`) exist; provider selected via `market_data.provider`; no provider SDK usage outside `marketdata/`. | ✅ | `marketdata/provider.py` (`PriceSemantics`, `PriceProvider`, registry); `marketdata/yfinance_provider.py` is the only module importing yfinance (lazily); `MarketDataConfig.provider` validated against the registry (`config/models.py`) |
| AC2 | `market_prices` extended schema with `UNIQUE (ticker, price_date, source)` upsert semantics; `source`/`provider_version`/`retrieved_at`/`price_status`/`close_basis` NOT NULL; `price_currency` persisted per row (declared or explicitly NULL). | ✅ | `storage/duckdb.py` `CREATE TABLE market_prices` — `PRIMARY KEY (ticker, price_date, source)`, all listed fields NOT NULL; `price_currency` nullable; upsert via `INSERT OR REPLACE` (`store.py:upsert_prices`) |
| AC3 | `price_row_asof(ticker, D, source)` returns `MAX(price_date <= D)` for the configured canonical source only; test-proven no post-D and no cross-source row can be returned. | ✅ | `store.py:price_row_asof`; tests `test_upsert_idempotent_and_pit` (post-D excluded, cross-source returns None) |
| AC4 | `close` is canonical raw basis — `RAW` or `RECONSTRUCTED_RAW`/`VALID`; the R0 gate produces value-level evidence for every qualified class before any `VALID` row persists; `UNAVAILABLE` ⇒ `close = NULL`; state-matrix invariants DB-enforced; only completed daily bars persisted. | ✅ | R0 evidence §below; state matrix CHECK + Python boundary (`validate_rows`); completed-bars rule `d >= clock()` skipped; `test_completed_bars_excludes_today` |
| AC5 | Reconstruction contract — `(D,V]` bounded product, `ex_date > D`, `normalization_cutoff` persisted + hashed; R0 proves boundary + horizon + DECIMAL representability + per-class calibration empirically; tolerances frozen in config from R0 evidence. | ✅ | `reconstruct.py:window_events` (`D < ex_date <= V`); `normalization_cutoff` in payload + column; R0 boundary/horizon/DECIMAL evidence; config tolerances `0.005` rel per class |
| AC6 | Event corpus — `market_corporate_actions` active-only with immutable tombstone history (`OBSERVED/UPDATED/SUPERSEDED/REMOVED`); `event_lineage_id` never a hash input; no-merge-on-uncertainty; five-field classification provenance on every event; eligibility per §3.6.3. | ✅ | `events.py` (OBSERVED/UPDATED/REMOVED tombstones; ambiguous → flag + fail-closed); provenance fields on every row; lineage id excluded from payload field set (`canonical.factor_set_payload`) |
| AC7 | Immutable stores — `market_factor_sets`/`market_reconstruction_policies`/`reconstruction_qualification_history` insert-only with byte-for-byte payload equality; `VALID` requires matching hashes + `PASS`; golden-vector tests pass with hard-coded bytes + digests. | ✅ | `store.py` `ensure_factor_set`/`ensure_policy` raise on payload mismatch; `record_qualification` same-pair-conflict raises; `test_policy_golden_vector` asserts 495 bytes + sha256 `21a52ce6…2522e` |
| AC8 | Invalidation — dependency-closure revalidation with stage → validate → atomic publish; `share_count_factor` corrections never alter `reconstruction_status`/`factor_set_hash`; `SPINOFF_DISTRIBUTION` produces no `VALID` unless separately calibrated into the whitelist; shared corporate-action changes persist the affected closure in `valuation_invalidation_events`. | ✅ | Runner §1b: event changes → `valuation_invalidation_events` rows (conservative bounds) + in-transaction recompute; `share_count_factor` absent from payload → no hash change; SPINOFF unqualified → UNAVAILABLE (real run: GE) |
| AC9 | Outage contract — `outage_probe_n` consecutive systemic abort; `failed_count` includes both error types; rate abort after `outage_min_attempts`; empty = coverage only when success/no-data established; retries never inflate `attempted_count`. | ✅ | `runner.py` counter logic + `_check_rate_abort`; tests `test_systemic_probe_aborts`, `test_failure_rate_abort`, `test_systemic_counter_resets`, `test_missing_ticker_is_coverage_not_outage` |
| AC10 | `prices` CLI + `--revalidate` + isolated pipeline stage; `--skip-prices` honored; date validation pre-provider. | ✅ | `cli.py` `_cmd_prices` (ISO check, `start<=end`, `end<=today` before provider); `runner.revalidate`; pipeline prices stage gated on `--skip-prices` |
| AC11 | No change to any P1/P2 table, score, screen, or output; `methodology_version` untouched. | ✅ | Schema additions are additive-only new tables; no P1/P2 code paths touched; `git diff` scope verified |
| AC12 | Tests per R13; full suite passes; before/after schema check + parity unaffected. | 🟡 | 36 new marketdata tests all green; suite 414 pass / 1 pre-existing env flake (`test_current_date_parity_full_universe` MemoryError — resource, not regression) |
| AC13 | Canonical row-domain validation rejects non-finite/zero/negative/misdated/duplicate/malformed rows before upsert — counted + reported, never coerced. | ✅ | `store.py:validate_rows` 7 rejection counters incl. `state_matrix_violation`; tests cover each bucket |
| AC14 | Real-run evidence — targeted semantic-verification subset AND full-universe fetch attempted; reconstruction outcome counts reported; resumability demonstrated. 100% backfill not required. | 🟡 | Controlled 5-ticker run verified (§4); full-universe run in flight — counts to be recorded on completion |

## 2. R0 gate — all 12 checks (summary; full evidence in
`docs/Devin_20260930_P3_1_R0_evidence.md`)

| Check | Result |
|-------|--------|
| R0.1 Universe resolvable (1,133 active tickers) | PASS |
| R0.2 Provider pin ≥7 days old (yfinance 1.7.0) | PASS |
| R0.3 Basis: `Close` split-normalized, not raw (three windows) | PASS (confirmed) |
| R0.4 Ex-date boundary `ex_date > D` | PASS (AAPL: ×1 correct, ×5 wrong-value proof) |
| R0.5 Error visibility (`hide_exceptions=False`, HTTP status preserved) | PASS |
| R0.6 Normalization horizon V = latest emitted session | PASS |
| R0.7 Multi-event factor product | PASS (NVDA ×40, TSLA ×15 exact) |
| R0.8 Classification evidence (stream lacks type labels → fail-closed) | PASS |
| R0.9 DECIMAL(38,18) representability | PASS |
| R0.10 Event identity (no stable IDs → stream-set diff) | PASS |
| R0.11 Lineage lifecycle (add/remove/correct/supersede, ambiguity) | PASS |
| R0.12 Dividend basis-equality (split-only factor reconstructs raw exactly over 24/21 dividend ex-dates) | PASS |

## 3. Golden-vector digests

- `reconstruction-policy-v1` fixture: **495 bytes**, sha256
  `21a52ce6c6af0f65527ae9a6267d302142038d66a9e02dae2785040be0d2522e`
  (`test_policy_golden_vector`, `canonical.py`)
- `factor-set-v1`: closed 7-field envelope + 6-field event object,
  deterministic `(ex_date, class, factor, status, version)` sort with
  `dup_ord`; verified in `test_factor_set_*`

## 4. Real-run evidence (controlled subset, `data/fundamentals.duckdb`)

Command: `python -m stock_fundamental prices --ticker AAPL NVDA GE TSLA C --start 2018-01-01`

| Ticker | VALID | UNAVAILABLE | Note |
|--------|-------|-------------|------|
| AAPL | 2,210 | 0 | 2020-08-28 close **499.230011** = documented $499.23; ex-date row factor 1.0 close $129.04 |
| TSLA | 2,210 | 0 | 2020-08-28 close **2,213.40** = documented (5:1 × 3:1 → ×15 window) |
| C | 2,210 | 0 | 2011 1:10 reverse split outside all (D,V] windows → factor 1.0 |
| NVDA | 591 | 1,619 | UNVERIFIED events (unregistered) → fail-closed |
| GE | 639 | 1,571 | SPINOFF_DISTRIBUTION (unqualified) + UNVERIFIED → fail-closed |

Failure reasons observed: `ELIGIBILITY/{UNVERIFIED_EVENT,UNQUALIFIED_CLASS}`
only — the frozen taxonomy; no VALID row ever carried an unresolved
event.

## 5. Full-universe run

**IN FLIGHT** — `python -m stock_fundamental prices` over the
`companies` universe (1,133 tickers, ~12y window, 4 rps limit).
Coverage/reconstruction counts to be recorded here on completion.

## 6. Open items / unresolved

1. **Evidence-registry curation** — `config/event_evidence.yaml` covers
   the R0-calibrated events; unregistered real-world events fail closed
   to UNAVAILABLE (NVDA: 5 unevidenced events → 1,619 rows). Curation
   expansion is follow-on work; coverage reporting makes the cost
   explicit. (Consultant ruling: fail-closed is acceptable; no scope
   expansion.)
2. **Pre-existing env flake** — `test_current_date_parity_full_universe`
   MemoryError on this host (populated-DB array alloc); unrelated to
   P3.1 code paths.
3. **`price_status` field** — currently written `OK` at ingest; a
   staleness-refresh pass is a candidate follow-on (queries compute
   freshness from `price_date` vs lag today).
4. **Configured DB restored** — populated `data/fundamentals.duckdb`
   (1,133 companies / 9,436,980 facts) verified; prior empty-file
   discrepancy closed.
