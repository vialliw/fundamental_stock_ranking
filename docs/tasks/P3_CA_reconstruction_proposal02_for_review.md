# P3 Architecture Amendment Proposal v2 — Corporate-Action Reconstruction of Raw Close

**Version:** proposal v2 — FOR REVIEW (addresses review-01 comment)
**Date:** 2026-09-20
**Status:** PROPOSAL — requires architecture-level approval before any spec or code change
**Prior:** v1 (`8bfaed7`) — verdict HOLD (4 MUST-FIX + 2 SHOULD-FIX), `P3_CA_reconstruction_proposal01_comment.md`
**Context:** P3.1 R0.3 FAILED 2026-09-17 — yfinance 1.7.0 `Close` is capital-normalized, not raw (`docs/Devin_20260917_P3_1_R0_blocker.md`, approved at review-7). P3.1 `BLOCKED / NOT IMPLEMENTED`; P3.2 transitively blocked.

---

## 1. What changed in v2 (review-01 resolutions)

| Review item | Resolution |
|---|---|
| **MF1** — PIT proof invalid for spin-offs | §4 rewritten: reconstruction validity = **equivalence to independently observable tape close**, not share-unit-metadata/basis-invariance reasoning |
| **MF2** — don't make `market_prices` append-only | §6: `market_prices` stays a **canonical upsertable cache**; provider corrections revalidate/upsert; optional separate immutable audit table |
| **MF3** — factor product/count insufficient | §6/§7: first-class `market_corporate_actions` event-level lineage + per-row reconstruction metadata incl. `factor_set_hash` |
| **MF4** — split calendar insufficient | §8: **event-class-aware stratified validation**; R0 calibration study precedes frozen tolerances; no universal step-ratio oracle |
| **SF1** — terminology | stream events are `provider_capital_event`s carrying `capital_adjustment_factor`; provider field name `Stock Splits` retained only as provenance |
| **SF2** — explicit unsupported state | `price_status = RECONSTRUCTION_UNAVAILABLE` defined (§8.4), never collapsed into `MISSING_PRICE` |

Reviewer rulings adopted: reopen architecture **conditionally YES**;
canonical basis = **reconstructed as-traded raw**; reconstruction lives
**inside the provider-adapter boundary**; universal 0.5% tolerance
**not approved** — stratified calibration first.

## 2. Context — why this proposal exists

Same as v1: no free provider cleanly satisfies 1,133 tickers × daily
cadence × ≥3.5y history × provably raw close (landscape table unchanged
— Alpaca Basic remains the best free candidate pending an API key;
Massive Starter $29/mo is the cheapest fully-qualified paid path).
Reconstruction is proposed as a **provider-specific decoding
strategy**, not general valuation methodology.

## 3. Empirical evidence (unchanged from v1, terminology corrected)

yfinance 1.7.0 `history()["Stock Splits"]` emits the complete
**provider capital-event stream** — each event carries a
`capital_adjustment_factor`:

```text
AAPL: 2020-08-31 → 4.0     ordinary split
NVDA: 2024-06-10 → 10.0    ordinary split
TSLA: 2022-08-25 → 3.0     ordinary split
GE:   2021-08-02 → 0.125   reverse split (1:8)
      2023-01-04 → 1.281   spin-off pseudo-factor (GEHC)
      2024-04-02 → 1.253   spin-off pseudo-factor (GEV)
      2019-02-26 → 1.04    distribution pseudo-factor (Wabtec)
```

`Close` is continuous through every event — it is a
**capital-change-normalized** series. `Close` excludes dividends
(TSLA `Close` ≡ `Adj Close`; AAPL diverges by dividend factor only) —
version-specific behavior re-verified per pinned version (§8 G4/G5).

**Reconstruction verified** (v1 §2.3): `norm_close(D) × Π factors after D`
recovered documented tape closes exactly — AAPL 499.23, NVDA 1,208.88,
TSLA 891.29, GE ≈12.95 (inverting reverse-split + spin-off factors).

## 4. Corrected definition and PIT justification (MF1)

**What reconstruction is:**

> A deterministic **decoding** of a provider-transformed historical
> series back to the historical **as-traded tape close** — an
> independently observable datum.

**What it is not:** the proposal does **not** claim that every provider
capital factor is share-unit metadata, and does **not** claim
`price × shares` basis invariance under spin-off/distribution factors.
That reasoning is valid only for true splits; a spin-off changes the
economic asset represented by the parent share and has no mechanical
share-count counterpart.

**PIT correctness therefore rests on observability, not invariance:**

```text
The raw close at date D was observable at D.

The later factor stream is used only to recover that already-
observable historical datum from the vendor's transformed
representation — a deterministic decode of representation, not the
incorporation of future economic information into the D-time metric.

Acceptance criterion (hard gate, not assumption):
reconstructed_close(D) == independently observed raw_close(D)
within the event-class tolerance frozen from the R0 calibration
study (§8).
```

Until that equivalence is demonstrated for a ticker's factor classes,
the row is `RECONSTRUCTION_UNAVAILABLE` — never silently persisted.

**Consequence of the as-traded basis (reviewer ruling 2):** for a date
before a spin-off, the reconstructed close includes the value later
distributed — matching the filed `shares_outstanding` at D and yielding
the as-reported market cap of the pre-spin entity. This is exactly the
approved P3.2 contract: `market_cap = raw_close_asof ×
shares_outstanding_asof`, unchanged.

## 5. Where reconstruction lives (reviewer ruling 3)

```text
YFinance API
    ↓
YFinance adapter (fetch_history: normalized close + factor stream)
    ↓
yfinance-specific reconstruction + event-class validation
    ↓
emits: close = reconstructed raw, close_basis = RECONSTRUCTED_RAW
    ↓
MarketPriceStore → market_prices (canonical, upsertable)
```

Downstream code (valuation engine, P3.2) sees only `close` +
`close_basis` + provenance — it must not know provider normalization
quirks. Reconstruction is a property of the yfinance adapter; a future
provider with a native raw field sets `close_basis = RAW` and skips it.

## 6. Persistence model (MF2 + MF3)

**`market_prices` remains the canonical upsertable cache** — identity
`(ticker, price_date, source)` unchanged; provider factor/price
corrections revalidate and upsert the canonical row. A known-wrong
reconstruction is never preserved in canonical storage merely because
it was previously retrieved.

Per-row reconstruction metadata added to `market_prices`:

```text
close_basis              TEXT   -- RAW | RECONSTRUCTED_RAW
normalized_close         DOUBLE -- provider series as emitted (input)
reconstruction_factor    DOUBLE -- Π factors applied to this row
factor_event_count       INT    -- events contributing to the factor
factor_set_hash          TEXT   -- hash of the exact factor-set snapshot
reconstruction_version   TEXT   -- reconstruction impl version
```

**`market_corporate_actions`** — first-class event-level lineage
(replaces factor-product-only provenance):

```text
ticker, provider_symbol, ex_date,
capital_adjustment_factor          DOUBLE
provider_event_type                TEXT   -- raw provider field/value as emitted
canonical_event_class              TEXT   -- A..E per §8
source, source_version, retrieved_at,
source_event_id                    TEXT   -- when the provider exposes one
```

Two chains `4.0` vs `1.25 × 3.2` share a product but differ in lineage —
the event table is what makes reconstruction forensically reproducible.

**Optional `market_price_reconstruction_history`** — immutable audit
table (normalized_close, reconstruction_factor, factor_set_hash,
reconstructed_close, provider_version, retrieved_at) for retaining
vendor vintages when a provider correction occurs: audit preserved,
canonical row revalidated/upserted. Inclusion is a reviewer decision —
it is explicitly optional, not required for correctness.

## 7. Event-class model (SF1 + MF4 setup)

Every `provider_capital_event` is classified at ingestion into:

```text
A — ordinary forward split
B — reverse split
C — stock distribution / stock dividend (if represented)
D — spin-off / special distribution / provider pseudo-factor
E — any other factor type encountered
```

`canonical_event_class` is persisted per event. The adapter's supported
class set is **explicit** (whitelist in config) — an event of an
unsupported class marks the affected ticker/date-range
`RECONSTRUCTION_UNAVAILABLE` rather than guessing.

## 8. Validation contract (MF4)

### 8.1 No universal step oracle

The v1 "step at every recorded factor date" check is dropped — real
markets move on ex-dates. Acceptance is **reconstruction equivalence to
independently observed raw prices**, stratified by event class. The
ratio check survives only as a sanity diagnostic for class-A splits.

### 8.2 Stratified R0 calibration study (replaces frozen 0.5%)

```text
R0 builds a stratified validation set covering EVERY event class
present in the universe's factor streams (not random-N alone).

For each class report:
    event count tested
    absolute reconstruction error
    relative reconstruction error
    max error, p95 error
    source of independent raw-close / corporate-action evidence

Tolerances are frozen per event class ONLY after this evidence is
reviewed. No universal tolerance is pre-approved.
```

### 8.3 Independent evidence requirement

For every accepted event class: either independent corporate-action
evidence (split calendar alone is **insufficient** — it cannot cover
class D) or independent historical raw-close evidence. A class that
cannot be independently validated → its tickers/ranges are
`RECONSTRUCTION_UNAVAILABLE`, not best-effort.

### 8.4 New explicit state (SF2)

```text
price_status += RECONSTRUCTION_UNAVAILABLE

triggered when: factor stream incomplete; unsupported event class;
ambiguous symbol history; independent verification fails; factor
provenance unavailable.

Semantics: a price EXISTS but its raw basis cannot be established
safely — never collapsed into MISSING_PRICE.
```

### 8.5 Version pinning (unchanged)

`Close` normalization basis and `Stock Splits` semantics are
re-verified per pinned provider version (G4), incl. dividends-excluded
proof (G5).

## 9. Impact surface if approved

- **Architecture → v0.5:** new section defining provider-side
  reconstruction, the corrected PIT justification (observability, not
  invariance), event classes, canonical-cache preservation, and the
  calibration-gated tolerance contract.
- **P3.1 spec → v5:** `fetch_history` contract returns normalized close
  + capital-event stream; adapter performs reconstruction + class
  validation; R0.3 becomes *reconstruction-validation* + stratified
  calibration; `market_prices` gains the §6 reconstruction columns;
  `market_corporate_actions` added to `_ensure_schema`.
- **P3.2 spec (v6):** formula text unchanged; unblock checklist adds
  verification of `close_basis` + factor lineage; currency contract
  untouched (currency is unaffected by capital normalization).
- **P3.3/P3.4:** untouched — consume `close` via the valuation engine.
- **`methodology_version`:** remains `P1.0` — this changes source-data
  reconstruction/provenance, not ranking methodology.

## 10. Risks (revised)

| Risk | Severity | Mitigation |
|------|----------|------------|
| Missing/incorrect capital event → wrong reconstruction | High | §8.3 independent evidence per class + `RECONSTRUCTION_UNAVAILABLE` flagging — never silent persist |
| Rounded pseudo-factors (class D) | High | calibration study measures actual error before tolerance freeze (§8.2) |
| Provider retro-corrects factors | Medium | canonical upsert revalidates; optional audit table preserves vintages |
| Symbol/ticker changes | Medium | ambiguous history → `RECONSTRUCTION_UNAVAILABLE` |
| Delisted tickers absent | Known | unchanged `MISSING_PRICE` semantics |
| `close` semantics drift | Doc | `close_basis` + lineage persisted; provider boundary isolates it |

## 11. Decisions — reviewer rulings applied

| # | Question | Ruling |
|---|----------|--------|
| 1 | Reopen architecture? | **YES, conditionally** — reconstruction as provider-specific decoding strategy only |
| 2 | Canonical basis | **Reconstructed as-traded raw** — P3.2 formula preserved verbatim |
| 3 | Location | **Inside provider adapter** — downstream sees `close` + `close_basis` only |
| 4 | Tolerance/sample | **Calibration first** — stratified R0 study, then frozen per-class tolerances; no universal 0.5% |
| 5 | Schema | **Two-layer approved**: `market_prices` canonical + `market_corporate_actions` lineage; audit table optional |

**Still open for the reviewer:**
- Whether `market_price_reconstruction_history` (immutable audit) is
  required at v0.5 or deferred.
- The exact `canonical_event_class` whitelist for yfinance (proposal:
  A/B/D initially — C only if observed; E always unsupported).
- Independent-evidence sources per class (split calendar suffices for
  A/B; class D needs raw-close or distribution-record evidence —
  proposal: Nasdaq corporate-actions pages + filed 8-Ks on the
  calibration set).

## 12. What this proposal is NOT

- Not permission to persist provider `Close` as `close` directly —
  the R0.3 evidence stands; reconstruction evidence is required first.
- Not a spec change by itself — approval yields architecture v0.5,
  then P3.1 v5 through the normal cycle.
- Not a claim of superiority over a native raw provider — it remains
  the contingency path per review-7 PM advice, and its factor stream
  doubles as the independent cross-check for any provider later chosen.
