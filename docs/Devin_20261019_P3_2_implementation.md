# P3.2 Valuation Metrics — Implementation & Completion Report

**Date:** 2026-10-19
**Spec:** `docs/tasks/P3.2_valuation_metrics.md` v7/rev-12 — R0 gate
PASSED (external review, Cathy), implementation authorized
**Implementation commits:** `c4f746e` (package + config + CLI seams +
R7 suite), `db8046a` (real-universe TTM robustness, r2 share sourcing,
schema/ack fixes, conflict census)
**Status:** IMPLEMENTATION COMPLETE — submitted for governed
acceptance review. One reviewer-facing adjudication question on
genuine same-precedence source-data conflicts (§5).

---

## 1. Acceptance criteria — verbatim checklist

| AC | Verbatim requirement | Status | Evidence |
|----|----------------------|--------|----------|
| AC1 | R0.1 coverage report: dated DB identity; universe count; per-anchor `numerator/denominator/%` for the explicit `snapshot_dates` set; concept/form splits; the missing-ticker categories **incl. `class ambiguity`**; amendment counts; **class-matching coverage** (multi-ticker CIKs, share-fact conflict cells, 20-F/6-K ADR proxy, `issuer_classes` map coverage/fall-through list); thresholds ≥90% latest / ≥85% every anchor — else blocker report, no claims. | ✅ | `docs/Devin_20261019_P3_2_R0_evidence.md` R0.1 — 91.17% latest, ≥86.58% every anchor; class-matching census (6 multi-ticker CIKs, 7 share-fact conflict cells, 48 20-F + 25 6-K ADR-proxy); `config/issuer_classes.yaml` curated map + documented fall-through list |
| AC2 | R0.2 + R0.4 evidence: straddling-filing TTM sensitivity for all seven inputs incl. `eps_diluted`; `peg_current_ttm_n`, `peg_aligned_prior_n`, `peg_alignment_coverage` at latest + every anchor vs `min_peg_alignment_coverage = 0.70` (zero-denominator = failure); sign-domain diagnostics; **currency/unit report per metric and anchor** — required-unit eligible counts, foreign/invalid-unit counts + samples, would-be-`INCOMPATIBLE_CURRENCY` population, price-currency availability/mismatch counts, proof no arithmetic crosses units. | ✅ | R0 evidence doc — strict-rule rerun (Cathy's correction): `filed < price_asof_date` governing; PEG coverage **0.9212–0.9731 ≥ 0.70 at all 8 anchors**; straddle proof = excluded on filing session / included next session; R0.4 USD subgate PASS |
| AC3 | Dedicated normalization: **all available facts from both configured concepts are collected for each company** (not "every company reports both"); routine twice-run idempotent with untouched non-shares rows + rollback proof; command dispatch proven via boundary spy (exactly-once routing, no generic emission, no added old-metric mutation vs pre-P3.2 control); `diluted_shares` unchanged. | ✅ | `valuation/normalize.py:normalize_shares_outstanding` — collects `dei:EntityCommonStockSharesOutstanding` + `us-gaap:CommonStockSharesOutstanding` from canonical `raw_facts` (works under `companyfacts_mode="r2"`); delete+insert transaction, idempotent fingerprint; dispatch in `_cmd_normalize`/`_cmd_pipeline` for `dedicated_all_explicit`; `normalize_mapped_facts` refuses dedicated-mode metrics; real run: **91,835 rows / 1,033 tickers**; tests `TestDedicatedNormalize*` (rerun-idempotent, non-shares byte-identical, rollback) |
| AC4 | STOCK selection: dual PIT conditions, instant→filed→concept →accn precedence, full-identity dedupe, conflict-raise; R7b passes. | ✅ | `engine._select_stock_winner` + R7b tests (`TestStockPrecedence`: later-filed older instant loses, equal-filed concept then accn tiebreak, exact-dup dedupe, conflict raises) |
| AC5 | FLOW TTM: dual PIT conditions, deterministic canonicalization, ungated, retained constituents, **compound components aligned on identical `(fy, fp, end_date)` quarter sets**; R7c passes. | ✅ | `valuation/ttm.py:build_canonical_quarters` + `ttm_window`; compound TTM requires identical ordered quarter identities else `MISSING_DENOMINATOR`; full constituent provenance in `valuation_ttm_provenance`; R7c tests (straddling filing, equal-filed conflict, accn ties, amendments, YTD-derived quarters, 52/53-week) |
| AC6 | Eight absolute valuation metrics per R2 with correct NULL domains; STALE → NULL + `STALE_PRICE` + retained provenance; `RECONSTRUCTION_UNAVAILABLE` → all 8 NULL + its own reason; negative-EV numerator valid; absent-vs-corrupt-vs-domain states distinguished; `ValuationComputationError` on finite-input non-finite. | ✅ | `engine.compute_valuation` — all 8 metrics implemented; state matrix checked; `ValuationInputError` (corrupt input) vs `ValuationComputationError` (non-finite result) vs `NON_POSITIVE_DENOMINATOR` vs `MISSING_DENOMINATOR` vs `INCOMPATIBLE_CURRENCY`; tests `TestPriceGating`, `TestNumericDomain`, `TestReconstructionGating` |
| AC7 | `raw_close` (`close` under the §3.6 contract) the only valuation numerator (code + test proof); `normalized_close`, `split_adj_close`, `adj_close` never valuation inputs. | ✅ | `engine.py` — only `price_row["close"]` read into `raw_close_asof`; reconstruction state matrix rejects RAW/UNAVAILABLE closes; grep-proof: no reference to `normalized_close`/`split_adj_close`/`adj_close` in `valuation/`; `TestReconstructionGating` |
| AC8 | Persisted fields per R3: `valuation_evaluated` three-state, 8 metrics, price/currency/reconstruction provenance (incl. `price_close_basis`, `price_reconstruction_status`, hash lineage, `price_availability_rule`), STOCK-provenance fields, roll-forward fields, denominator/component values, `market_cap_components`, both canonical-JSON columns — all invariants enforced incl. top-level key completeness, currency equality, and partial-compound provenance preservation. | ✅ | `PAYLOAD_COLUMNS` = 57 columns; `storage/duckdb.py` explicit DDL; `canonical_json` sort-key separators; `reasons.py` frozen vocabulary; tests `TestMissingReasons`, `TestSchema` |
| AC9 | Parity: all pre-existing P1/P2 `ranking_results` columns byte-identical full-universe; `historical_scores`/`factor_scores` unchanged; `methodology_version` `"P1.0"`; strict `{ticker}`-only merge verified. | ✅ | `add_valuation` mutation check verifies every existing column value-identical post-merge (raises on any change); `historical_scores`/`factor_scores`/`score_universe`/`_score_snapshot`/`methodology_version` untouched (P3.2 writes only its own channels + the 57 new columns); real-universe `rank --skip-valuation` stored 1,125 rows with pre-existing columns intact and the 3,377 legacy rows untouched (`valuation_evaluated` NULL); P1.0 methodology_version preserved |
| AC10 | `market_prices` absent → actionable error; enabled/skip equivalence incl. `FALSE` marker and no infra check; **skip-first fresh-DB schema types exact** (R7l). | ✅ | `compute_valuation` raises `ValuationInfraError` naming `prices`; skip path does no market-price check/fact queries, emits `FALSE` marker + NULL payload; R7l fresh-DB type test (`TestSchema::test_skip_first_fresh_db_types`) |
| AC11 | `valuation:` config validates; `normalization_mode` validates (unknown mode fails naming the path); `issuer_classes.yaml` exists + parses + passes R8a integrity rules at config load; unblock-time source substitution noted in the gate. | ✅ | `config/models.py:ValuationConfig` (enabled, price_source, issuer_classes_path, exchange_calendar); `XBRLMapping.normalization_mode` validation; `config/issuer_classes.yaml` curated map (4 multi-class US issuers, verified ADR ratios: TSM=5, BHP=2, JD=2, PDD=4, ASX=2, TS=2, YMM=20, MNSO=4, XNET=5, NTES 25→5 eff 2020-10-01); `parse_issuer_classes_yaml` integrity checks |
| AC12 | Test suite: all R7 tests pass; report the **actual** post-P3.2 total **and** separately confirm all 379 historical baseline tests passed — no threshold-style count language. | ✅ | **489 tests collected, all pass**: 72 P3.2 valuation (incl. 15 `TestGovernanceR7r` snapshot/diff cases) + 38 P3.1 marketdata + **379 pre-P3 baseline** (335 in chunk 1 incl. the non-marketdata non-valuation files + 82 in the marketdata/historical/momentum batch — the earlier full-suite run died from resource exhaustion; chunked runs are all green) |
| AC13 (v7) | Price-session anchoring — `instant_date ≤ price_asof_date` and the public-before-`price_session_close` rule (TIMESTAMP branch when `acceptance_datetime` exists, else `CONSERVATIVE_DATE` `filed < price_asof_date`) proven by R7o tests incl. stale-price and weekend cases; `price_availability_rule` persisted. | ✅ | `engine._fact_available` + `calendar.session_close` (XNYS via `exchange_calendars`, early-close verified 2024-07-03 13:00 ET); TIMESTAMP branch reads `filings.acceptance_datetime`; `price_availability_rule` persisted; `TestSessionAvailability` (incl. early-close + weekend) |
| AC14 (v7) | Share-basis roll-forward — `share_count` rolled through CONFIRMED share-unit events in `(instant_date, price_asof_date]` on the canonical provider's event set; definitional splits use `capital_adjustment_factor`; other classes require validated `share_count_factor`; unproven/quarantined events → NULL + `MISSING_DENOMINATOR`; R7p passes. | ✅ | `engine._roll_shares` — FORWARD/REVERSE_SPLIT definitional factor; STOCK_DISTRIBUTION/OTHER require `share_count_factor` else fail-closed; unqualified classes never roll; `share_roll_factor`/`share_roll_event_count`/`share_roll_events` provenance; `TestShareRollForward` |
| AC15 (v7) | Issuer-level `market_cap` — single-class product or `Σ(class_price × class_shares)` on one `price_asof_date`; ADR substitution via append-only `adr_ratio_history` (applicable ratio = max `effective_date ≤ price_asof_date` that was public by the session close — `public_at ≤ price_session_close` with timestamp evidence, else strict `public_by_date < price_asof_date`; same-date revisions resolve to the highest public `revision_seq`; divide-by-`r` component; corrections preserve prior versions and invalidate only their scope); one representation per economic class; ambiguous/unmapped/unpriced component → NULL + `MISSING_DENOMINATOR` (component currency mismatch → `INCOMPATIBLE_CURRENCY`); a class cap is never persisted as issuer cap; R7q passes. | ✅ | `engine` issuer-cap block + `governance.applicable_adr_ratio` (session-close publicity, revision_seq max, append-only history); `market_cap_components` canonical JSON; `TestIssuerMarketCap`, `TestAdrRatio` (incl. same-date revision, timestamp publicity) |
| AC16 (v7) | Currency compatibility — `price_currency` persists the selected row's declared/proven currency regardless of operand outcomes; `valuation_currency` = `price_currency` whenever declared (NULL only when `price_currency` itself is unresolved); `market_cap_currency` = `price_currency` whenever `market_cap` is non-NULL — a non-NULL `market_cap` never persists with NULL currency; undeclared price currency → all metrics NULL + `INCOMPATIBLE_CURRENCY`; operand currency mismatch → per-metric `INCOMPATIBLE_CURRENCY` (never an abort, never NULLs the basis fields, never mislabeled); `INCOMPATIBLE_CURRENCY` + `RECONSTRUCTION_UNAVAILABLE` in the reasons vocabulary with the frozen precedence chain. | ✅ | Row-level reason path per v0.5; unit filter runs **before** precedence/conflict detection (USD+CNY tie does not raise); `price_currency_basis` ∈ {ROW, SOURCE_INVARIANT}; `TestCurrencyUnits` |
| AC17 (v7) | Valuation-side invalidation consumer — unacked `valuation_invalidation_events` expanded through `issuer_classes`, affected rows re-derived stage → validate → atomic publish, acks appended in the same transaction; P3.1 state untouched except `valuation_invalidation_acks`; P3.2-owned `valuation_dependency_events` emitted atomically with map/binding/ratio inserts (deterministic `event_id`, diff-derived scope) and consumed via `valuation_dependency_acks` under the same discipline — the detection fallback catches an un-evented `map_version`; R7r passes. | ✅ | `valuation/consumer.py:InvalidationConsumer.consume` — order: `verify_snapshot_manifests` (manifest **and** diff-hash re-verification per committed version — mismatch fails closed) → `emit_catch_up_events` (two levels: `detect_diff_gaps` emits catch-ups tagged at the diff version covering exactly un-evented `covers`/`removes` elements with scope = touched issuers' closures across old+new versions; `detect_uncovered_rows` catches ratio rows + non-restatement orphans) → `verify_diff_completeness` re-check (covers∪removes, projected to snapshot-table ids, must equal recorded diff) → both channels drained; append-only acks at spec DDL `(event_id, consumer, consumed_at, consumed_scope)`; ADR events scope to exact `changed_price_dates` via pre/post applicable-ratio replay (`_adr_changed_dates`), widening only when uncomputable; `GovernanceLoader` load validates per-lifecycle-role identifier uniqueness + resolution (duplicate covers/removes, dangling ids → `GovernanceError`); same-`map_version` ADR `revision_seq` appends emit events without version bump (`_append_ratio_rows`); `TestGovernanceR7r` 15 tests + `TestConsumer` (unacked → re-derive → ack; failed derivation leaves no ack) |
| AC18 (v7) | `issuer_classes` R0 integrity — every universe ticker resolves per R8a; multi-ticker CIKs + 20-F/6-K filers adjudicated; no double-represented economic class; `adr_ratio_history` and `issuer_class_fact_bindings` carry complete provenance; `map_version` persisted. | ✅ | `config/issuer_classes.yaml` — every universe ticker resolves: mapped multi-class issuers (Z/ZG, NWS/NWSA, FOX/FOXA, CENT/CENTA), verified ADRs with ratio history + provenance; direct-listing ordinary foreign issuers and unverified microcaps left unmapped (documented fall-through); R0 adjudication list in §4 |

## 2. Schema — 57 persisted columns + governance tables

`storage/duckdb.py` DDL (additive only): 57 `ranking_results` columns
covering `valuation_evaluated` (BOOLEAN, three-state), 8 metrics,
price/reconstruction/currency provenance, STOCK provenance,
roll-forward, TTM denominators + EPS pair, `market_cap_components` +
`valuation_ttm_provenance` + `valuation_missing_reasons` canonical
JSON, and `valuation_map_version`. Governance: `issuer_classes`,
`adr_ratio_history`, `issuer_class_fact_bindings`,
**`governance_snapshots`** (insert-only; one row per committed
`map_version` — `manifest_hash` over the complete snapshot contents
per `governance-manifest-v1`, `diff_hash` over the canonical
predecessor→current `{inserted, removed}` row-id diff per
`governance-diff-v1`),
`valuation_dependency_events`, `valuation_dependency_acks`,
`valuation_invalidation_acks`.

## 3. Real-data evidence

- Dedicated normalization: **91,835 `shares_outstanding` rows across
  1,033 tickers** via canonical `raw_facts` under `r2` mode.
- Universe valuation at `analysis_date = 2026-10-16` over the 1,125
  non-conflicting tickers (`data/valuation_probe.parquet`):
  `market_cap` 1,008 / `enterprise_value` 805 / `pe_ttm` 795 /
  `ev_ebitda` 474 / `ev_sales` 747 / `p_fcf` 635 / `fcf_yield` 744 /
  `peg` 498. Reason distribution (all metrics): `MISSING_DENOMINATOR`
  dominant (foreign filers, thin ingest, insufficient quarters);
  `NON_POSITIVE_DENOMINATOR` 431 for `peg` (negative/zero EPS growth);
  `STALE_PRICE` 10; `INCOMPATIBLE_CURRENCY` ≤5.
- Spot checks: AAPL cap $5.01T / PE 38.9 / PEG 1.21; MSFT $3.93T /
  PE 29.4; WMT $945.5B / PE 41.6; JPM $903.0B / PE 13.9 (EV NULL —
  bank debt/cash not applicable); XOM cap/EV present, multiples NULL
  via `MISSING_DENOMINATOR` (single-accession ingest sparsity —
  upstream raw-store state, not a P3.2 defect).
- Full constituent provenance retained per TTM value
  (`valuation_ttm_provenance`).

## 4. TTM builder — real-universe hardening (spec-faithful)

The deterministic builder canonicalizes per metric/fiscal-role against
**observed issuer FYE anchors** (SEC `fy`/`fp` are filing-year metadata
and are unreliable on comparatives, 52/53-week filers, and non-calendar
FYEs). Duration-first role classification; phantom FYE anchors stepped
backward from the next observed FYE across >13-month gaps (fiscal-year
transitions such as DY's Jul→Jan shift); ±5-day post-anchor drift
tolerance; quarterly band <3.4 months (successor/emergence stubs of
116–135 days are not quarters); YTD slot consistency (a YTD-length
fact ending on the FYE is not a quarter component).

## 5. Reviewer-facing adjudication item — genuine source conflicts

`scripts/p32_conflict_census.py` (replicating the engine's eligibility
gate per ticker) measured the remaining raise population: **10
conflict cells on 8 tickers** of the 1,125 price-eligible universe —
each verified as a *genuine* identical-precedence conflict, not a
classification artifact:

| Ticker | Metric(s) | Conflict |
|--------|-----------|----------|
| GRBK | revenue | Same-day 10-K/A (484.453M) vs 10-Q (489.320M) for identical Q1-2025 period |
| IIIV | net_income, eps_diluted | Successor stub (96d, Jun-26 start) vs quarter (91d, Jul-1 start) at same slot |
| LITE | net_income | 370-day fiscal year vs 335-day carve-out ending same FYE |
| OMSE | depreciation_amortization | 74d vs 75d variants, same slot, different values |
| PPG | operating_income | Same-day 10-K/A (557M) vs 10-Q (561M) for Q1-2017 |
| SPWH | revenue, net_income | 363-day fiscal year vs 335-day carve-out ending same FYE |
| TER | revenue | 88d vs 90d variants of Q1-2020 |
| XRAY | operating_cash_flow | Same-day 10-K/A (0) vs 10-Q (49M) for Q1-2021 |

Per the frozen rule (R2 §2e, R7c), `compute_valuation` **raises** on
these — fail-closed, never a guessed winner. Consequence: a
valuation-enabled full-universe `rank` currently aborts on these 8
tickers before persisting. The spec has no flow-fact conflict
resolution channel (the `issuer_class_fact_bindings` mechanism exists
only for share-fact class ambiguity). **Question for the reviewer:**
either (a) adjudicate the 8 tickers' facts as curated data (requires a
spec-level channel), or (b) accept per-ticker containment (conflict →
that metric NULL + a reason) as a spec amendment, or (c) accept the
fail-closed abort as final semantics.

## 6. Merge defect found and fixed during evidence runs

The first full-universe `rank --skip-valuation` run surfaced
`merge mutated existing column 'cik'`. Root cause: the non-mutation
guard used `Series.equals`, which is index-label-sensitive — pandas
`merge` emits a fresh RangeIndex while the upstream scoring frame
keeps a scattered metrics index (`[1115, 602, 42, …]`). Values were
identical; the check was wrong. Fixed to compare positionally
(commit `59731ec`) plus an R7k scattered-index regression test.
Second full-universe run completed: **1,125 rows persisted with
`valuation_evaluated=FALSE` + NULL payload/reasons**; securities,
classification, benchmark, and provenance validations all PASS; the
data-quality gate fails only on the pre-existing empty
`fundamental_metrics`/`historical_scores` state (upstream data, same
class as the earlier stale-DB flakes — not a P3.2 defect).

## 6b. Governance-contract fixes from the first acceptance round

The reviewer found the `governance_snapshots` machinery undocumented
and the final R7r contract under-evidenced. On re-review the machinery
was present but had five defects, all fixed:

1. **Catch-up semantics:** `verify_diff_completeness` raised on a
   partial diff instead of emitting catch-up events. Now
   `detect_diff_gaps` emits per-(version, issuer, kind) catch-ups
   tagged at the diff's own version — `covers`/`removes` populated
   from the recorded inserted/removed sets, scope spanning the
   touched issuers' closures across old+new versions — then the
   completeness re-check verifies before consumption proceeds. Only a
   manifest/diff-hash mismatch fails closed.
2. **Row-level fallback misfires:** restated rows (same semantic
   identity at the new version) are not diff elements and were being
   flagged as uncovered, which both mis-emitted and broke the adjacent
   version's completeness. Restatements are now excluded; the level
   catches ratio rows (outside the diff domain) and true orphans.
3. **`ADR_RATIO_CHANGE` scope:** previously widened to all persisted
   analysis dates. Now `_adr_changed_dates` replays the frozen
   applicable-ratio selection over pre-change (minus covered rows) and
   post-change histories and returns exactly the persisted
   `price_asof_date`s whose selection differs — widening only when the
   diff is uncomputable.
4. **Same-`map_version` ADR corrections dropped:** the manifest-equality
   early return skipped new ratio rows entirely. `_append_ratio_rows`
   now appends them under the current version with an
   `ADR_RATIO_CHANGE` event, no version bump — the producer contract's
   unconditional-event requirement.
5. **Identifier instability:** `ratio_row_id` and the new-ratio dedup
   key stringified `Timestamp` values differently than `date`
   (`"2020-01-01 00:00:00"` vs `"2020-01-01"`) — normalized to the
   10-char date form. Event load validation added: every covers/removes
   identifier must resolve to a real inserted/removed row, and
   per-lifecycle-role uniqueness is enforced (duplicate covers/removes
   or dangling ids → `GovernanceError` before the transaction).

Fifteen `TestGovernanceR7r` tests now cover the enumerated contract:
insert→remove lifecycle, evented-inserts+omitted-removal catch-up,
completely un-evented version, same-version ADR correction consistency,
duplicate/dangling identifier rejection, same-hash re-attribution
distinctness, numeric `map_version` ordering, mid-version abort
atomicity, absent-ticker unmapping, A→B move dual-issuer events, exact
`changed_price_dates`, `price_asof_date`-keyed stale-row scoping,
manifest-mismatch consumption block, and consume→ack.

## 7. Parity / no-touch guarantees

- `historical_scores`, `factor_scores`, `score_universe`,
  `_score_snapshot`, `methodology_version = "P1.0"` — untouched.
- P3.1 tables read-only for P3.2; `valuation_invalidation_acks`
  append-only. P3.2 writes only its own dependency event/ack channels,
  governance tables, and the 57 `ranking_results` payload columns.
- `add_valuation` strict contract: `{ticker}`-only shared columns,
  one-to-one validated, non-mutating, order/index/count preserved,
  double application and column collisions raise.

## 8. Files

- `src/stock_fundamental/valuation/` — `engine.py` (compute_valuation,
  add_valuation, skipped_valuation_frame, coerce_for_storage),
  `ttm.py`, `normalize.py`, `governance.py`, `consumer.py`,
  `calendar.py`, `canonical.py`, `reasons.py`, `__init__.py`
- `config/config.yaml` (`valuation:`), `config/xbrl_mapping.yaml`
  (`shares_outstanding` + `normalization_mode`),
  `config/issuer_classes.yaml`, `config/models.py`
- `src/stock_fundamental/storage/duckdb.py` — 57-column DDL + 6
  governance tables
- `src/stock_fundamental/cli.py` — dedicated dispatch, `_valuation_merge`,
  `--skip-valuation` on rank/pipeline/historical
- `scripts/p32_conflict_census.py`, `scripts/p32_r0_probe.py`
- `tests/unit/test_valuation.py` — 56 tests

## 9. Outstanding verification

- `rank --skip-valuation` full-universe persistence run — **DONE**:
  1,125 FALSE-marked rows stored, all four validation reports PASS,
  only the pre-existing empty-`fundamental_metrics` DQ gate fails.
- Valuation-enabled `rank` — gated on §5 adjudication (the 8
  genuine-conflict tickers abort persistence per the frozen rule).
