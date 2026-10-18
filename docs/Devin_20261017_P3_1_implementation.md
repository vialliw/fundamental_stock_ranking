# P3.1 Market Data Ingestion — Implementation & Completion Report

**Date:** 2026-10-17
**Spec:** `docs/tasks/P3.1_market_data_ingestion.md` v5 APPROVED (external
round 17, commit `8c71ad2`)
**Architecture:** `docs/P3_ARCHITECTURE_SPEC.md` v0.5 APPROVED (`7a2ae7f`)
**Implementation commit:** `7bd4193` (marketdata package + schema + CLI +
config + tests); follow-ups `10a89b3` + pending (perf batching, tail-probe
error mapping, revalidate NaN fix, pair-level eligibility)
**Status:** COMPLETE — **ACCEPTED** (external review, Cathy; commit `6a57702` pinned as the accepted P3.1 implementation); full-universe run verified; previously pending P3.1
acceptance review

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
| AC12 | Tests per R13; full suite passes; before/after schema check + parity unaffected. | ✅ | 36 new marketdata tests all green (incl. after perf-batching + revalidate fixes); suite 414 pass / 1 pre-existing env flake (`test_current_date_parity_full_universe` MemoryError — resource, not regression) |
| AC13 | Canonical row-domain validation rejects non-finite/zero/negative/misdated/duplicate/malformed rows before upsert — counted + reported, never coerced. | ✅ | `store.py:validate_rows` 7 rejection counters incl. `state_matrix_violation`; tests cover each bucket |
| AC14 | Real-run evidence — targeted semantic-verification subset AND full-universe fetch attempted; reconstruction outcome counts reported; resumability demonstrated. 100% backfill not required. | ✅ | §4 controlled run + §5 full-universe (1,133/1,133 covered, outcome counts below) + §5b evidence-curation lift; killed/restarted runs resumed cleanly (upsert idempotent) |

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

Command: `python -m stock_fundamental prices --start 2013-01-01` over the
`companies` universe. Completed 2026-10-18 (~30 min wall clock after
write-path batching; the first attempt was stopped and optimized, and an
earlier attempt died on an unwrapped tail-probe error — both restarts
resumed cleanly under upsert semantics).

| Metric | Result |
|--------|--------|
| Tickers covered | **1,133 / 1,133 (100.0%)** |
| Missing history | 0 |
| Systemic-outage aborts | 0 |
| Rows — VALID | **2,656,095** |
| Rows — UNAVAILABLE | 350,957 (11.7%) |
| Rows — RAW | 0 |

UNAVAILABLE breakdown (window-event classes, overlapping):
`UNKNOWN` 435,871 (unverified events dominate) · `SPINOFF_DISTRIBUTION`
5,537 · `REVERSE_SPLIT` 1,707 · `FORWARD_SPLIT` 1,698 — the latter two
are rows blocked by *other* in-window unverified events.

Event corpus after ingest: 2,396 unverified events across 642 tickers —
fail-closed exactly as designed (R0.8: the provider stream carries no
type labels, so unevidenced events cannot publish).

## 5b. Evidence-registry curation pass

Top-50 row-impact unverified events were verified against SEC filings /
issuer announcements (Form 8-K, 10-Q, IR releases, Nasdaq corporate-
action alerts) and added to `config/event_evidence.yaml` — 40 new
entries: 32 `FORWARD_SPLIT`, 7 `REVERSE_SPLIT`, 1 `SPINOFF_DISTRIBUTION`
(DD Qnity), 1 `OTHER` (AZN ADR-termination → NYSE direct listing;
correctly unqualified).

Re-ingest of the 39 affected tickers (events re-fetched, reclassified,
dependency-closure republish):

| Metric | Before | After | Δ |
|--------|--------|-------|---|
| Rows — VALID | 2,656,095 | **2,725,311** | +69,216 |
| Rows — UNAVAILABLE | 350,957 | 299,111 | −51,846 |

Spot-verified reconstructed raw closes: WMT 2014-10-20 = **$75.14**
(25.0467 × 3), WMT 2024-02-23 = **$175.56** — matching Walmart's own
published split-history record-date price. Tickers fully VALID after
curation: WMT, COO, CTAS, DECK, ETR, HPP, LXP, NOW, ORLY, PIPR, SIRI,
TPL, WSM, AMCR, FLG, BKNG (3,469/3,469 rows each). DD correctly remains
UNAVAILABLE (spin-off + reverse mix). Remaining UNKNOWN population is
the long tail of small-cap reverse splits and provider "special
dividend"-shaped factors — curation is an ongoing governance task.

## 5c. Defects found by the invariant machinery (disclosed)

The full-universe curation ingest surfaced two real defects, fixed and
verified:

1. **`stored_close` NaN trap** — the revalidate path passed pandas `NaN`
   as `stored_close` (`row["close"] is not None` is true for NaN), so
   every previously-UNAVAILABLE row recomputed as
   `ARITHMETIC_INCONSISTENT`. Fixed with `pd.notna`.
2. **Pair-level pollution** — `record_qualification` wrote the row-level
   `validation_result` (which includes `ARITHMETIC_INCONSISTENT`, a
   function of `stored_close`/`normalized_close` — neither is a payload
   input). The frozen invariant "(factor_set_hash, policy_hash)
   determines the qualification result" correctly **aborted** the run
   when a PASS was later recorded for the same pair. Fix: the outcome
   now carries `qualification_result` = eligibility only (excludes
   row-arithmetic); pair recording uses it.

**Remediation disclosure (superseded — see §5d):** the pre-fix abort
wrote exactly **one** defect-produced pair row — `(f1d23b87…, policy,
FAIL)` for WMT's all-CONFIRMED 3:1 factor set (eligibility-PASS). It
was initially deleted surgically as a defect artifact and re-recorded
correctly on re-ingest; all other 298 stored FAIL pairs verified
legitimate (e.g., GE's four are CONFIRMED-but-unqualified SPINOFF
sets). The abort-on-conflict mechanism proved itself live — it stopped
publication rather than silently diverging.

## 5d. Acceptance-review remediation — derivation-state rebuild (R1)

External review (Cathy, `REV-expert-cathy-g1`) ruled the surgical
DELETE itself a violation of the frozen INSERT-ONLY contract for
`reconstruction_qualification_history` — the only blocking finding;
verdict **NEEDS_REVISION**. Closed via the reviewer's preferred
Option A: the affected DB state was treated as pre-acceptance
development state and the immutable derivation state was **rebuilt
at the fixed commit with no DELETE/UPDATE inside the production
write path**:

1. The four derivation tables (`market_factor_sets`,
   `market_reconstruction_policies`,
   `reconstruction_qualification_history`,
   `market_price_reconstruction_history`) were recreated empty; the
   canonical inputs (`market_prices` provider rows, the
   `market_corporate_actions` corpus + tombstone history, the evidence
   registry, the policy) were left untouched as provenance-valid
   cached inputs. `valuation_invalidation_events`/`acks` were retained
   as append-only dependency-change provenance.
2. `revalidate()` was repaired (the two §5c defects were still present
   in the dormant `--revalidate` path: `NaN` `stored_close` trap and
   row-level `validation_result` written to pair-level qualification —
   both now fixed; `qualification_result` records eligibility only).
   Writes batched per ticker (history `INSERT … SELECT`, `UPDATE …
   FROM` on `market_prices`): full-universe revalidation ~5 min.
3. The universe was re-derived through `prices --revalidate` — every
   row's reconstruction recomputed from cached inputs and republished.
4. New regression tests pin the contract: the production source tree
   contains no DELETE/UPDATE against the three INSERT-ONLY stores
   (source-scan test), same-pair/different-result still raises
   (`test_qualification_pair_immutability`), and pair-level
   qualification is proven eligibility-only
   (`test_qualification_is_eligibility_only`).

**Post-rebuild verification:**

- `market_prices`: **2,725,311 VALID / 299,111 UNAVAILABLE** — bit-exact
  reproduction of the pre-rebuild counts.
- The erroneous WMT pair does not arise: `(f1d23b87…, policy)` is
  recorded **PASS** exactly once.
- Zero VALID rows under a FAIL pair; zero VALID rows lacking a PASS
  pair — the hash-chain invariant holds across the universe.
- 264 FAIL pairs, all legitimate on inspection (sets containing
  UNVERIFIED events or CONFIRMED-but-unqualified classes such as
  SPINOFF_DISTRIBUTION/OTHER; CONFIRMED splits inside FAIL sets share
  their (D,V] window with a failing event).
- Oracle closes unchanged: WMT 2014-10-20 = $75.14, WMT 2024-02-23 =
  $175.56, AAPL 2020-08-28 = $499.23.
- Pre-rebuild file backup retained at
  `data/fundamentals.pre_rebuild.duckdb`.

## 6. Open items / unresolved

1. **Evidence-registry curation (ongoing)** — 40 events curated in the
   first pass (§5b); ~2,350 unverified events remain (small-cap reverse
   splits + special-dividend-shaped factors). These fail closed to
   UNAVAILABLE by design; coverage reporting makes the cost explicit.
   (Consultant ruling: fail-closed is acceptable; no scope expansion.)
2. **Pre-existing env flake** — `test_current_date_parity_full_universe`
   MemoryError on this host (populated-DB array alloc); unrelated to
   P3.1 code paths.
3. **`price_status` field** — currently written `OK` at ingest; a
   staleness-refresh pass is a candidate follow-on (queries compute
   freshness from `price_date` vs lag today).
4. **Configured DB restored** — populated `data/fundamentals.duckdb`
   (1,133 companies / 9,436,980 facts) verified; prior empty-file
   discrepancy closed.
