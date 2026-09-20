# P3 Architecture Amendment Proposal — Corporate-Action Reconstruction of Raw Close

**Version:** proposal v1 — FOR REVIEW
**Date:** 2026-09-20
**Status:** PROPOSAL — requires architecture-level review before any spec or code change
**Context:** P3.1 Stage 1 R0 executed 2026-09-17 — **R0.3 FAILED**: yfinance 1.7.0 `Close` is split-normalized to current basis (`docs/Devin_20260917_P3_1_R0_blocker.md`, approved as accurate at review-7). P3.1 is `BLOCKED / NOT IMPLEMENTED`; P3.2 implementation remains transitively blocked.
**Reviewer's PM advice (review-7):** prefer an alternate raw provider; reopen architecture for reconstruction **only if no acceptable raw provider exists**.

---

## 1. Why this proposal exists

The free-provider landscape (researched 2026-09-20, recorded in the blocker report) shows **no free candidate cleanly satisfies all requirements** — 1,133-ticker universe × daily cadence × ≥3.5y history × provably raw close:

| Candidate | Free fit fails on |
|-----------|-------------------|
| Alpaca Basic | IEX-only feed (~2.5% volume) — venue deviation from consolidated close, measurable but a real quality question |
| FMP free | 250 calls/day — daily cadence for 1,133 tickers unproven (batch EOD support on free tier unverified) |
| Polygon/Massive Basic | ~2y history cap — insufficient for 3Y anchors |
| Tiingo Starter | 500 unique symbols/month < 1,133 universe |
| Alpha Vantage / Twelve Data / Finnhub | rate caps or premium-gated candles |

Cheapest fully-qualifying paid path: Polygon/Massive Starter (~$29/mo) or Tiingo Power (~$30/mo).

This proposal presents the **alternative**: a corporate-action reconstruction contract that uses the provider we already have (yfinance 1.7.0) to recover provably as-traded closes — with the caveat that it requires an explicit architecture amendment, new evidence gates, and must not be adopted silently.

## 2. New empirical evidence (2026-09-20, yfinance 1.7.0)

### 2.1 The normalization basis is *capital-change* adjustment, not just splits

`Ticker.splits` / `history()["Stock Splits"]` on the pinned version:

```text
AAPL: 2020-08-31 → 4.0                    (4:1 split)
NVDA: 2024-06-10 → 10.0                   (10:1 split)
TSLA: 2022-08-25 → 3.0                    (3:1 split)
GE:   2021-08-02 → 0.125                  (1:8 reverse split)
      2023-01-04 → 1.281                  (GEHC spin-off — pseudo-factor)
      2024-04-02 → 1.253                  (GEV spin-off — pseudo-factor)
      2019-02-26 → 1.04                   (Wabtec distribution)
```

`Close` is continuous through **all** of these events — splits, reverse
splits, AND spin-off/distribution factors. Yahoo's `Close` is a
**capital-change-normalized** series; the `Stock Splits` stream is the
complete factor set used to normalize it.

### 2.2 Dividends do NOT enter `Close`

TSLA (no dividends): `Close` ≡ `Adj Close` in the sampled window. AAPL:
`Close` ≠ `Adj Close` by the dividend factor only. → The `Close`
normalization basis is exactly the `Stock Splits` factor stream —
nothing else. (Version-specific; must be re-verified per pinned
version.)

### 2.3 Reconstruction is a mechanical inverse — verified

```text
norm_close(D) = raw_close(D) ÷ Π factors with ex-date > D
raw_close(D)  = norm_close(D) × Π factors with ex-date > D
```

Checks against documented as-traded tape closes:

| Ticker | Date | norm_close | Π factors after D | Reconstructed | Tape close |
|--------|------|-----------|-------------------|---------------|------------|
| AAPL | 2020-08-28 | 124.8075 | 4.0 | 499.23 | ≈ $499.23 |
| NVDA | 2024-06-07 | 120.888 | 10.0 | 1,208.88 | ≈ $1,208.88 |
| TSLA | 2022-08-24 | 297.0967 | 3.0 | 891.29 | ≈ $891.29 |
| GE | 2021-07-30 | 64.54 | 0.125 × 1.281 × 1.253 | ≈ 12.95 | ≈ $12.95 (pre-1:8-reverse basis, incl. pre-spin entities) |

All reconstructions match documented tape values — including GE, where
the product inverts reverse-split AND spin-off factors.

## 3. The proposal

```text
market_prices.close      = reconstructed raw as-traded close
                           = provider norm_close × Π(capital factors after price_date)
market_prices.split_adj_close = provider's normalized close as emitted
market_prices.adj_close  = provider's Adj Close (total-return basis)
+ persisted per-row: factor product used, factor event count,
  factor-stream provenance (provider, version, retrieved_at)
```

`PriceSemantics.close = "raw"` is declared from **reconstruction
evidence** — the R0.3 gate is re-run against *reconstructed* values
(discontinuity preserved + values match tape), not the provider field
directly.

All eight P3.2 metrics stay **bit-identical in form**:
`market_cap = close_asof × shares_outstanding_asof` uses reconstructed
raw × as-filed shares — both on the same as-of-D basis. No P3.2 formula
change; only the meaning of `close` and its provenance change.

## 4. PIT-leakage analysis (the reviewer's required proof)

**Claim: reconstruction introduces zero future-information leakage into
valuation metrics.**

Argument:

1. Every P3.2 metric is a function of `price(D) × shares(D)` products
   or ratios of them — **basis-invariant**:
   `norm_price(D) × [filed_shares(D) × Π splits]` ≡
   `raw_price(D) × filed_shares(D)`. The computed metric value is
   identical to what a true raw feed produces, up to factor precision.
2. The capital factors are **unit metadata** (share-count relabeling),
   not economic data — analogous to converting shares between units.
   Using a post-D factor to re-express the D-time price carries no
   signal about D-time economics; it is a deterministic transform.
3. Contrast with true leakage: using a post-D *price* or *fundamental*
   value would change the metric. Factor application changes only the
   unit basis of inputs whose product is invariant.

**Residual PIT-relevant risk is completeness, not leakage:** if the
provider's factor stream omits an event, reconstruction silently
propagates a wrong close. That is a data-integrity risk handled by
validation (§5), not lookahead.

**Persistence semantics stay PIT:** factor streams and closes are
fetched at time T, persisted append-only with `retrieved_at`; once
written, rows are never rewritten by later factor corrections. (If the
provider retro-corrects a factor, the *persisted* close remains the
point-in-time record; re-derivation drift is a data-version question —
flagged for reviewer decision.)

## 5. Required validation gates (if approved)

The existing R0.3 harness is reused, applied to **reconstructed** values:

- **G1 (was R0.3):** reconstructed closes must reproduce documented
  as-traded values on all three split windows AND show the raw
  discontinuity (pre-split ≈ ratio × post-split).
- **G2 — factor completeness:** reconstructed series must exhibit a
  step at every recorded factor date; independently sample-verify the
  factor stream for N universe members against an external split
  calendar (Nasdaq split history / filed notices) — any missing event
  → ticker flagged, not silently persisted.
- **G3 — factor precision:** pseudo-factors (spin-offs: 1.281-style)
  may be rounded; reconstruction error vs documented closes must be
  within a frozen tolerance (proposal: ≤0.5%); exceed → flag.
- **G4 — version pinning:** `Close`-basis + `Stock Splits` stream
  semantics re-verified per pinned provider version (R0.4-style).
- **G5 — dividends-excluded proof:** `Close` vs `Adj Close` divergence
  must be dividend-only (repeat of §2.2 check per version).

## 6. Risks the reviewer must weigh

| Risk | Severity | Mitigation |
|------|----------|------------|
| Missing/incorrect factor event → silently wrong raw close | High | G2 completeness checks + G3 tolerance + flag-not-persist |
| Rounded pseudo-factors (spin-offs) | Medium | G3 tolerance; exact-Decimal accumulation; store factors verbatim |
| Provider retro-corrects factors → re-derivation drift | Medium | Append-only persistence; factor provenance per row |
| Symbol/ticker changes across history | Medium | Document factor stream follows current symbol; flag ambiguous |
| Delisted tickers have no history | Known | Unchanged `MISSING_PRICE` semantics |
| Conceptual drift: `close` now means *reconstructed* raw | Doc | `PriceSemantics` + schema column + provenance make it explicit |

## 7. Impact surface if approved

- **Architecture:** new amendment section (capital-action
  reconstruction contract); `PriceSemantics(close="raw")` redefined as
  reconstruction-derived; validation gates added. → **P3 architecture
  v0.5**.
- **P3.1 spec (v4 → v5):** fetch contract must capture the `Stock
  Splits` factor stream with the price rows; reconstruction step in the
  adapter or persistence layer (implementer detail); R0.3 becomes
  reconstruction-validation; `market_prices` gains factor-provenance
  columns (schema delta listed for review).
- **P3.2 spec (v6):** formula unchanged; unblock checklist adds
  factor-stream verification; `price_currency`/`price_currency_basis`
  contract unchanged (currency is unaffected by split normalization).
- **P3.3/P3.4:** untouched — they consume `close` only through the
  valuation engine.
- **methodology_version:** remains `P1.0` (no scoring change).

## 8. Alternatives preserved

This proposal does not eliminate the provider path: **Alpaca Basic**
remains the leading free candidate pending a user-supplied API key and
R0 re-qualification; **Massive Starter ($29/mo)** remains the cheapest
fully-qualifying paid path. Reconstruction may also serve as the
*validation cross-check* for any chosen provider (G2's independent
factor stream already exists in yfinance data).

## 9. Decisions requested from the reviewer

1. Approve or reject reopening the architecture for a reconstruction
   contract — given the free-provider landscape in §1.
2. If approved: canonical basis choice — reconstructed as-traded
   (recommended: preserves the approved P3.2 formula literally) vs
   capital-adjusted-entity basis (requires re-opening P3.2 formulas).
3. Where reconstruction lives: provider adapter emits reconstructed
   `close`, vs a pipeline step over stored normalized+factor data
   (recommended: adapter-level keeps `PriceSemantics` honest).
4. G3 tolerance value and G2 sample size/source for factor-stream
   cross-validation.
5. Persisted-schema delta: `close_basis`, factor-product, and factor
   provenance columns as listed vs alternative layout.

## 10. What this proposal is NOT

- Not permission to persist yfinance `Close` as `close` directly
  (that stays forbidden — the R0.3 evidence stands).
- Not a P3.1/P3.2 spec change by itself — an approved amendment is
  required first; then specs are revised through the normal cycle.
- Not a claim that reconstruction is superior to a true raw provider —
  it is the contingency path, per review-7 PM advice.
