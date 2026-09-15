# P3 Architecture Spec v0.1 — Valuation & Investment Ranking

**Status:** DRAFT v0.1 — for external review
**Author:** PM / System Architect
**Date:** 2026-09-15
**Predecessor:** P2 milestone COMPLETE (P2.1–P2.5 all PASS; `cd49b17`)
**Gating decision:** P3 implementation cannot begin until this spec passes
external review (the "P3 methodology gate" — same process as P1's DEC-008
and P2's DEC-022).

> This spec settles the open architectural questions for P3: the market-data
> source, point-in-time valuation semantics, relative-valuation machinery,
> the deferred `VALUE_TRAP` screen, output integration, and — most
> importantly — whether valuation joins the composite score (methodology
> change) or remains an orthogonal axis (P1.0 preserved). It is the single
> source of truth for P3 implementation. The coding agent receives task
> specs derived from this document — never this document directly.

---

## 1. Objective

P0–P2 built a **fundamental intelligence layer**: point-in-time correct
fundamental ranking with momentum, quality/risk separation, confidence,
benchmark reliability, screening, profiles, explainability, and disciplined
outputs. Everything is derived from SEC filings — there is **no market data
anywhere in the system**.

P3 adds the missing dimension from Master Spec §23:

```text
FUNDAMENTAL QUALITY
+   FUNDAMENTAL MOMENTUM
+   VALUATION          ← P3
-----------
-   RISK
```

Concretely:

1. Ingest and store **daily market prices** for the universe (the first
   non-SEC data source).
2. Compute **valuation metrics** per company per analysis date, with full
   point-in-time correctness (prices as-of the analysis date, share counts
   as-of their filing `available_date`).
3. Normalize valuation **relative to peers/industry** using the existing
   benchmark machinery + P2.1 reliability bands.
4. Implement the deferred **`VALUE_TRAP` screen**: attractive valuation +
   good historical fundamentals + deteriorating momentum (P2 spec §6.2).
5. Surface valuation in outputs (profile, parquet exports, optionally the
   curated CSV) without breaking the 65/70 column discipline.

## 2. Prerequisites — all satisfied

- P0/P1/P2 complete and validated (Master Spec §23 precondition met).
- `diluted_shares` already ingested (`normalized_facts`: 649,680 facts /
  1,119 tickers; `fundamental_metrics`: 1,056 rows) — share counts available
  for market cap.
- `total_debt`, `cash`, `eps`/`net_income`, `revenue`, `fcf`, `ebitda`-proxies
  persisted in `ranking_results` — all valuation denominators exist.
- `requests` is the established HTTP client (`sec/client.py`).
- P1.1 historical reconstruction + P1.2 methodology-version isolation give
  the machinery P3 needs if the composite ever changes.

## 3. Market data ingestion (the new dependency)

### 3.1 Provider abstraction — REQUIRED

No hard-coded provider. A `PriceProvider` interface hides the source:

```python
class PriceProvider(Protocol):
    name: str
    def fetch_history(
        self, ticker: str, start: date, end: date
    ) -> pd.DataFrame:
        """Columns: price_date, close, adj_close, (optional) volume."""
```

First concrete implementation is a **PM decision** (§10, Q1). Candidates:
`yfinance` (free, unofficial Yahoo API), Stooq CSV (free, no key), or a
paid vendor. The interface must make swapping providers a config change.
Rationale: licensing/rate-limit/ToS risk lives behind one interface; tests
use a fake provider.

### 3.2 `market_prices` table (append-only, auditable)

```text
ticker          TEXT
price_date      DATE          -- trading day
close           DOUBLE        -- as-reported close
adj_close       DOUBLE        -- split/dividend-adjusted close
source          TEXT          -- provider name (auditability)
retrieved_at    TIMESTAMP     -- ingestion audit trail
PRIMARY KEY equivalent: (ticker, price_date, source)
```

Append-only like `raw_facts`/`normalized_facts`: ingestion is idempotent
re-pull (same key → overwrite or skip, never duplicate). No mutation of
prior rows once written.

### 3.3 Point-in-time price semantics — the core contract

For `analysis_date` D, the valuation price is:

```text
price_asof(ticker, D) = close/adj_close where price_date =
    MAX(price_date ≤ D)
```

- **Never** a price after D (PIT leakage = the cardinal sin, same as
  `available_date` in fundamentals).
- Staleness tolerance: if `D − price_date > max_price_lag_days` (config,
  default ~7 calendar days covering holiday weekends) → the row's
  valuation fields are NULL + flagged stale, **not** failed — a stale
  price is a data-availability fact, not corruption.
- Missing history entirely (delisted, provider gap) → NULL valuation
  fields, flagged; never zero, never forward-filled from the future.

### 3.4 Split-adjustment basis — must be consistent

Share counts come from filings (`diluted_shares`, as-reported for the
filing period). Prices must therefore be on a **split-adjusted basis
consistent with the share count's filing basis**, or market cap is wrong
by the split factor. Contract:

- Store both `close` (raw) and `adj_close` (split-adjusted).
- `market_cap = adj_close_asof × diluted_shares_asof` where share count is
  the latest fact with `available_date ≤ D` (same PIT join as metrics).
- Documented caveat: share-count drift between the price date and the
  share-count filing date is accepted (next filing corrects it); the
  alternative — restating shares per price date — is not feasible from
  SEC data alone. Recorded as a known limitation, not silently ignored.

### 3.5 Ingestion mechanics

- CLI: `prices [--start --end --ticker]` subcommand + a `pipeline` step
  after universe resolution (market data sync is its own stage — it must
  not block or interleave with SEC ingestion).
- Rate limiting, retries, and per-ticker failure isolation (one bad ticker
  logs + continues; a provider outage fails the stage loudly).
- Coverage report: tickers with no price data, stale prices, gaps —
  surfaced like the existing data-quality reports.

## 4. Valuation metrics

Per company per `analysis_date` — all PIT (price_asof × fundamentals_asof):

| Metric | Formula | Notes |
|--------|---------|-------|
| `market_cap` | `adj_close_asof × diluted_shares_asof` | §3.4 basis |
| `enterprise_value` | `market_cap + total_debt − cash` | persisted terms |
| `pe_ttm` | `close_asof / eps_diluted_ttm` | NULL when EPS ≤ 0 (meaningless, not error) |
| `ev_ebitda` | `enterprise_value / ebitda_ttm` | NULL when EBITDA ≤ 0 |
| `ev_sales` | `enterprise_value / revenue_ttm` | |
| `p_fcf` | `market_cap / fcf_ttm` | NULL when FCF ≤ 0 |
| `fcf_yield` | `fcf_ttm / market_cap` | inverse of P/FCF — positive-domain safe |
| `peg` | `pe_ttm / eps_growth` (or revenue growth fallback) | NULL when growth ≤ 0 |

Negative-denominator ratios → **NULL with the domain recorded**
(`value_domain_ok` flag or explicit NULL + reason), never a meaningless
negative multiple and never clamped — same discipline as P0.3's
"silent fallbacks = 0".

### 4.1 Persistence — flagged decision (§10, Q2)

Two options:

- **A (recommended):** extend `ranking_results` with valuation columns —
  consistent with the established "one wide row per company per snapshot"
  model; benchmark medians/percentiles land alongside fundamentals
  medians; the curated CSV is unaffected (explicit whitelist).
- **B:** separate `valuation_results(analysis_date, ticker, …)` table —
  keeps `ranking_results` frozen but introduces a second snapshot table
  and join surface everywhere.

Option A preserves the single-snapshot-row model and the derived-at-export
precedent; flagging for the reviewer.

## 5. Relative valuation (reuse, don't rebuild)

Valuation is only meaningful relative to peers — reuse the existing
benchmark machinery rather than inventing a second normalizer:

- `{metric}_{industry|peer_group}_{median|percentile}` for each valuation
  metric, computed by the same group-median/percentile path as P1 metrics.
- `{metric}_{dim}_*_reliability` via P2.1 `BenchmarkReliability` bands —
  cheap-vs-5-peers is weaker than cheap-vs-50; the bands already encode this.
- Sector medians: note P2.5 R0 found **no sector median columns** exist —
  P3 does not add sector benchmark symmetry for its own sake; valuation
  relatives follow the existing industry/peer_group dimensions.

A composite **`valuation_score`** (higher = cheaper relative to group) is
proposed as a weighted blend of the ratio percentiles (weights in config,
e.g. equal-weight over available metrics). Whether it feeds anything beyond
display/screens is §6's methodology question.

## 6. Methodology version — the central decision

`ranking.methodology_version` is frozen at `"P1.0"`. P3 faces the same
fork P2 resolved:

- **P3 keeps `"P1.0"`** iff `composite_score`, momentum, quality/risk,
  confidence, and ranking order are bit-identical — valuation stays an
  **orthogonal axis** feeding screens, profiles, and exports only.
- **Any composite integration** (the Master Spec formula QUALITY +
  MOMENTUM + VALUATION − RISK literally changing `composite_score`) → new
  `methodology_version` (`"P3.0"`), isolated `historical_scores` rows,
  separate momentum baselines — a deliberate, separately gated methodology
  change.

**Recommendation: P3 ships the orthogonal axis first** (screens + profile +
exports), and composite integration is deferred to an explicit P3.x
methodology gate — a valuation-blended composite is a methodology decision
needing its own review + backfill story, not an implementation detail.
Flagged as §10, Q3 for the reviewer's ruling.

## 7. `VALUE_TRAP` screen (deferred from P2)

P2 spec deferred it: *"attractive valuation + good historical fundamentals
+ deteriorating momentum."* Now implementable — **config-only** addition to
`screens.yaml` (no Python thresholds, per §4.1 of the P2 spec):

```yaml
VALUE_TRAP:
  description: "Cheap vs peers but fundamentals deteriorating"
  logic: all
  conditions:
    - column: fcf_yield_peer_group_percentile   # cheap vs peers
      op: ">="
      value: 75            # top-quartile cheap
    - column: quality_status
      op: "IN"
      value: ["EXCELLENT", "GOOD"]
    - column: quality_trend
      op: "=="
      value: "DETERIORATING"
```

Exact conditions/values are calibration decisions at task-spec time; the
architectural contract is only: valuation percentile + quality + trend,
config-driven, independent and overlapping like all P2.2 screens.

## 8. Output integration

- **Main CSV**: the 65-col whitelist + 70-col budget leave ~5 columns of
  headroom. Proposal: add **at most** `market_cap`, `fcf_yield`,
  `pe_ttm`, `valuation_score` (+ `value_trap` membership already flows
  through `screens`) — or keep CSV untouched and put valuation in
  Parquet/profile only. §10, Q4 — flagged.
- **Parquet/JSON**: valuation columns flow automatically (full-fidelity
  surfaces take all persisted columns).
- **Profile**: add a `VALUATION` block (market cap, EV, key multiples,
  peer-relative cheapness + reliability) — additive, same persisted-only
  contract as P2.3.
- **Benchmarks parquet**: valuation metric medians appear in
  `benchmarks_latest.parquet` automatically once `{metric}_{dim}_median`
  columns exist (the per-dimension discovery is already generic).

## 9. Task breakdown (proposed)

| ID | Task | Depends on |
|----|------|-----------|
| P3.1 | Market data ingestion: `PriceProvider` interface, first provider impl, `market_prices` table, `prices` CLI, pipeline stage, coverage report | spec approval |
| P3.2 | Valuation metrics: PIT as-of joins (price × shares × fundamentals), 8 ratios, NULL-domain discipline, persistence | P3.1 |
| P3.3 | Relative valuation: industry/peer medians + percentiles + reliability bands; `valuation_score` | P3.2 |
| P3.4 | `VALUE_TRAP` screen + profile `VALUATION` block + CSV/parquet export integration | P3.3 |
| P3.5 | (gated, optional) composite integration → `methodology_version "P3.0"` | separate methodology review |

Sequencing: strict P3.1 → P3.2 → P3.3 → P3.4; P3.5 is a distinct
methodology decision, not part of the default sequence.

## 10. Open questions — for external review

| # | Question | Current recommendation |
|---|----------|------------------------|
| Q1 | Which price provider first? | yfinance (free, daily history, split-adjusted `adj_close`); interface keeps it swappable. **PM decision** (licensing/ToS acceptable? paid vendor preferred?) |
| Q2 | Persist valuation into `ranking_results` (A) or separate table (B)? | A — consistent with wide-snapshot model; CSV unaffected |
| Q3 | Methodology: orthogonal axis only, or composite integration in P3? | Orthogonal only; composite integration = separate gated P3.5 |
| Q4 | Add ≤4 valuation columns to the 65-col CSV or keep it frozen? | Lean add (`market_cap`, `fcf_yield`, `pe_ttm`, `valuation_score`) — but budget is hard-capped at 70; if reviewer prefers frozen CSV, valuation lives in parquet/profile only |
| Q5 | `adj_close` vs `close` for `market_cap`? | `adj_close` × filing-basis shares (§3.4); share-drift caveat documented |
| Q6 | Raw close or adjusted for ratio numerators? | P/E-style ratios should use the **same basis** as their denominators — raw `close` vs split-basis EPS needs care; spec the basis per metric at task time |
| Q7 | Delisted/no-price tickers? | NULL valuation fields + coverage-flagged; never exclude silently from the universe |

## 11. Acceptance criteria (draft — refined per review)

- AC1: `PriceProvider` interface exists; provider swappable via config; no
  provider SDK leaks outside the provider module.
- AC2: `market_prices` append-only with `(ticker, price_date, source)`
  uniqueness; `source` + `retrieved_at` on every row (auditability).
- AC3: **PIT correctness** — no price with `price_date > analysis_date`
  can influence any valuation field (test-proven; same discipline as
  `available_date`).
- AC4: Staleness tolerance configurable; stale/absent prices → NULL +
  flag, never error, never forward-fill.
- AC5: All 8 valuation metrics computed per the §4 formulas; negative
  denominators → NULL, never meaningless negatives or clamps.
- AC6: Valuation relatives reuse the existing benchmark machinery
  (industry/peer_group median + percentile + P2.1 reliability); no second
  normalizer.
- AC7: `VALUE_TRAP` exists in `screens.yaml` only — no Python thresholds;
  independent + overlapping like all screens.
- AC8: `methodology_version` stays `"P1.0"` unless/until a separately gated
  composite-integration spec changes it; P3.1–P3.4 change no existing
  score, status, momentum, or rank.
- AC9: Column budget respected — CSV stays ≤ 70 whether or not valuation
  columns are added (§10 Q4 ruling).
- AC10: One bad ticker's price failure never aborts the batch; provider
  outage fails the stage loudly; coverage report produced.
- AC11: No silent fallbacks — every valuation NULL is explainable
  (missing price / missing fundamental / negative domain / stale).
- AC12: New tests per task spec; existing 379-test suite passes unchanged;
  full-universe parity gate still green.

## 12. Implementation-level notes for task-spec derivation

- **P3.1 spec must pin**: provider choice (Q1 resolved), table DDL, as-of
  query contract, staleness config key, rate-limit/retry policy, coverage
  report shape, fake-provider test seam.
- **P3.2 spec must pin**: exact per-metric formulas + denominator sources
  (which persisted column is TTM basis), share-count basis consistency
  (Q5/Q6), NULL-domain enumeration, persistence target (Q2).
- **P3.3 spec must pin**: which valuation metrics get relatives, weight
  config for `valuation_score`, reliability-band reuse (same thresholds,
  new metric family).
- **P3.4 spec must pin**: `VALUE_TRAP` exact conditions (calibration), CSV
  columns if Q4=add, profile block layout.
- Universal: PIT-leakage tests are mandatory for every valuation field
  (a test that backdates `analysis_date` and proves the price used is the
  as-of price, not latest).

## 13. Change log

| Version | Date | Changes |
|---------|------|---------|
| v0.1 | 2026-09-15 | Initial draft for external review |
