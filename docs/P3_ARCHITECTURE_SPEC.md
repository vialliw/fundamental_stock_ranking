# P3 Architecture Spec v0.4 — Valuation & Investment Ranking

**Status:** APPROVED v0.4 — P3 methodology gate passed at external review
round 3 (subject to the three required cleanups now applied); ready for
P3.1 task-spec derivation
**Author:** PM / System Architect
**Date:** 2026-09-15
**Predecessor:** P2 milestone COMPLETE (P2.1–P2.5 all PASS; `cd49b17`)
**Gating decision:** passed — P3 implementation proceeds through
task specs derived from this document.

> **v0.2 changes:** Addresses 5 MUST-FIX and 3 SHOULD-FIX items from
> external review round 1 (`P3_ARCHITECTURE_SPEC.review1.md`):
> (1) `adj_close × diluted_shares` market-cap contract rejected — explicit
> three-way price-adjustment semantics + share-basis contract (§3.4);
> (2) PIT fundamentals separated by accounting type — FLOW metrics get TTM
> construction, STOCK metrics get latest instant observation; empirical
> finding: `diluted_shares` is weighted-average, not shares outstanding
> (§4.0);
> (3) valuation percentile direction frozen — `0=expensive, 100=cheap`,
> explicit per-metric direction map in config (§5.1);
> (4) `valuation_score` coverage/confidence contract — count, coverage,
> minimum-coverage eligibility, formal missing-reason vocabulary (§5.2);
> (5) `VALUE_TRAP` requires minimum benchmark reliability, config-driven
> via ordinal `BenchmarkReliability` (§7);
> (6) `market_prices` is an idempotent canonical price cache, not
> append-only (§3.2);
> (7) provider outage quantified (§3.5);
> (8) price availability vs valuation eligibility persisted separately
> (§4.2).
> Reviewer rulings applied: Q2 → persist in `ranking_results`;
> Q3 → orthogonal axis, `P1.0` frozen through P3.1–P3.4;
> Q4 → 65-col CSV frozen until P3.4 coverage data; Q7 → NULL + reason.
> Regression strengthened to full-universe exact parity (AC8).
>
> **v0.3 changes:** Addresses 3 MUST-FIX and 1 SHOULD-FIX items from
> external review round 2 (`P3_ARCHITECTURE_SPEC.review2.md`):
> (1) market-cap basis reconciled — `raw_close_asof × shares_outstanding_asof`
> on the same historical basis; `split_adj_close` is stored/tested but is
> never a valuation numerator; `pe_ttm` derives basis-free from
> `market_cap / net_income_ttm` (§3.4, §4.1);
> (2) `shares_outstanding_asof(D)` PIT contract frozen — instant date ≤ D
> AND filing `available_date ≤ D`, deterministic normalized-fact precedence
> for amended/duplicate facts (§4.0);
> (3) metric-level benchmark sufficiency added — `{metric}_{dim}_observation_n`
> + `valuation.min_benchmark_observations`; P2.1 group-population
> reliability unchanged (§5.3);
> (4) `price_asof()` renamed to basis-neutral `price_row_asof()` returning
> the row; each metric selects its declared field (§3.3).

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
- `total_debt`, `cash`, `eps`/`net_income`, `revenue`, `fcf`, `ebitda`-proxies
  persisted in `ranking_results` — valuation denominators exist.
- **Verified (v0.2 R0): `diluted_shares` is weighted-average, NOT shares
  outstanding.** `normalized_facts` breakdown: 646,325 duration facts across
  1,086 tickers from `WeightedAverageNumberOfDilutedSharesOutstanding`
  (a flow statistic), versus only ~33 tickers with instant-dated
  `dei:EntityCommonStockSharesOutstanding` / `us-gaap:CommonStockSharesOutstanding`.
  Using it for market cap would multiply price by a period-average — wrong.
  P3 must ingest `EntityCommonStockSharesOutstanding` explicitly (§4.0).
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

### 3.2 `market_prices` table — idempotent canonical price cache

```text
ticker          TEXT
price_date      DATE          -- trading day
close           DOUBLE        -- as-reported close
split_adj_close DOUBLE        -- split-only adjusted (see §3.4)
adj_close       DOUBLE        -- provider's adjusted close (semantics
                              --   documented per provider, §3.4)
source          TEXT          -- provider name (auditability)
retrieved_at    TIMESTAMP     -- last-retrieved timestamp
UNIQUE (ticker, price_date, source)
```

This is a **canonical price cache**, not an append-only log: re-ingesting a
`(ticker, price_date, source)` key **upserts** (provider corrections and
restated adjustments legitimately overwrite — `retrieved_at` refreshes).
If provider-correction auditing is ever needed, it goes in a separate
ingestion-history table; this table does not pretend to be immutable.

### 3.3 Point-in-time price semantics — the core contract

For `analysis_date` D, the valuation price row is:

```text
price_row_asof(ticker, D) = the market_prices row where
    price_date = MAX(price_date ≤ D)
```

`price_row_asof` selects the **row**, not a price field — each valuation
metric then takes its explicitly declared basis from that row
(`raw_close`, `split_adj_close`) per §4.1's per-metric basis column. This
function never picks a field itself, so it cannot silently override the
§3.4/§4 basis contracts.

- **Never** a price after D (PIT leakage = the cardinal sin, same as
  `available_date` in fundamentals).
- Staleness tolerance: if `D − price_date > max_price_lag_days` (config,
  default ~7 calendar days covering holiday weekends) → `price_status =
  STALE` and valuation fields are NULL, **not** failed — a stale price is
  a data-availability fact, not corruption.
- Missing history entirely (delisted, provider gap) → `price_status =
  MISSING`, NULL valuation fields; never zero, never forward-filled from
  the future.

### 3.4 Price/share adjustment-basis contract — MUST-FIX 1

Three economically different series exist and must be distinguished
explicitly — a provider's generic `adj_close` must **never** be assumed to
mean "split-adjusted":

```text
raw_close                   as-traded price on price_date
split_adjusted_close        normalized for stock splits only
total_return_adjusted_close splits AND dividends/distributions
                            (a return series, NOT a price)
```

**Architecture contract:**

1. The `PriceProvider` adapter must **declare and document** the adjustment
   semantics of every price field it emits (`PriceSemantics` metadata:
   which field is raw / split-only / total-return). A provider that cannot
   document this cannot supply valuation prices.
2. Valuation calculations may use **only** a price series on the **same
   share basis as its denominator** (MUST-FIX 2 correction):
   - `total_return_adjusted_close` is **forbidden** for market cap and
     price-based multiples (it bakes in reinvested dividends — it is a
     cumulative-return index, not a historical price).
   - `split_adj_close` is normalized to the **current** share basis;
     pairing it with a **historical** share count puts the two sides on
     different bases (`$50 current-basis price × 10m pre-split shares =
     $500m` when the true historical cap was `$100 × 10m = $1.0bn`).
     It is stored and tested, but is **never a valuation numerator**.
   - Historical market cap uses **`raw_close_asof × PIT
     shares_outstanding`** — both on the same historical basis, so splits
     cancel correctly.
3. **Valuation-critical fields are `raw_close` + `price_date` +
   `source` + `retrieved_at`.** Split-adjusted fields
   (`split_adj_close`, provider `adj_close`, split events) are optional
   audit/analysis data. If `split_adj_close` is populated its semantics
   MUST be declared and empirically verified (per item 4) — but absence
   of split-adjusted history does **not** block valuation, since
   P3.1–P3.4 calculations use `raw_close` only. Corporate-action
   normalization is **not** a P3.2 prerequisite.
4. If the provider emits a split-adjusted series, its semantics are
   verified at P3.1 R0 against known split events (a ticker with a
   documented split must show `raw_close` discontinuity and
   `split_adj_close` continuity across the split date) — an empirical
   check, not a documentation-trust check — before the field is trusted
   for any audit use.

Q5/Q6 from v0.1 are resolved here at architecture level: the per-metric
numerator basis is defined in §4.1's metric table; the residual task-level
work is implementing the declared basis, not choosing it.

### 3.5 Ingestion mechanics

- CLI: `prices [--start --end --ticker]` subcommand + a `pipeline` step
  after universe resolution (market data sync is its own stage — it must
  not block or interleave with SEC ingestion).
- Rate limiting, retries, and per-ticker failure isolation (one bad ticker
  logs + continues; a provider outage fails the stage loudly).
- **Outage is defined quantitatively** (config keys): the stage fails when
  (a) a systemic error occurs — auth rejection, or HTTP 5xx/timeouts on the
  first `outage_probe_n` consecutive requests — or (b) per-ticker failure
  rate exceeds `max_failure_rate` (default ~10%) over the attempted batch.
  A single bad ticker is a coverage event, not an outage.
- Coverage report: tickers with no price data, stale prices, gaps —
  surfaced like the existing data-quality reports.

## 4. Valuation metrics

### 4.0 PIT fundamentals by accounting type — MUST-FIX 2

"Latest fact where `available_date ≤ D`" is **not** uniform semantics.
Valuation fundamentals split by accounting type:

```text
FLOW / duration metrics          STOCK / instant metrics
  revenue, net income, EPS,        cash, total_debt,
  FCF, EBITDA                      shares_outstanding
  → TTM constructed from           → latest PIT-available
    PIT-available periods            balance-sheet observation
    (period end_date ≤ D,            (instant_date ≤ D,
    fact available_date ≤ D)         fact available_date ≤ D)
```

**Shares outstanding — verified correction.** `diluted_shares` is a
weighted-average flow statistic (646k duration facts / 1,086 tickers), not
point-in-time shares. P3 must add a distinct `shares_outstanding` metric to
the XBRL mapping sourced from `dei:EntityCommonStockSharesOutstanding` +
`us-gaap:CommonStockSharesOutstanding` (cover-page facts, instant-dated —
near-universal coverage expected, verified at P3.2 R0). Market cap uses
`shares_outstanding`, never weighted-average `diluted_shares`.
`diluted_shares` remains correct only as the EPS denominator's own basis.

**`shares_outstanding_asof(D)` PIT contract (MUST-FIX 2):**

```text
shares_outstanding_asof(ticker, D) = value of the fact where
    instant_date ≤ D            -- the share count's own date
AND available_date ≤ D          -- the FILING's public availability
    (available_date = filing `filed` date, the existing convention)
```

- Availability comes from the **filing's** `available_date`, never inferred
  from the share fact's `instant_date` — a cover-page count dated near the
  filing date is only knowable once that filing is public.
- Multiple eligible facts (amendments, duplicate XBRL contexts) resolve via
  the **same deterministic normalized-fact precedence** the existing
  pipeline already applies (filing-date/period/fact precedence), never an
  arbitrary `MAX(value)` or `MAX(date)`.
- Fallback policy when no eligible `shares_outstanding` fact exists is a
  P3.2 task-spec decision (candidate: none — market cap stays NULL with
  `MISSING_DENOMINATOR`; do not silently substitute `diluted_shares`).

Per company per `analysis_date` — all PIT (price_asof × fundamentals_asof):

| Metric | Formula | Price basis | Notes |
|--------|---------|-------------|-------|
| `market_cap` | `raw_close_asof × shares_outstanding_asof` | raw (historical basis) | §3.4/§4.0 — both sides same historical basis |
| `enterprise_value` | `market_cap + total_debt − cash` | — | STOCK terms, latest instant ≤ D |
| `pe_ttm` | `market_cap / net_income_ttm` | — (basis-free) | NULL when NI ≤ 0; avoids per-share basis entirely |
| `ev_ebitda` | `enterprise_value / ebitda_ttm` | — | NULL when EBITDA ≤ 0 |
| `ev_sales` | `enterprise_value / revenue_ttm` | — | FLOW denominator TTM |
| `p_fcf` | `market_cap / fcf_ttm` | — | NULL when FCF ≤ 0 |
| `fcf_yield` | `fcf_ttm / market_cap` | — | positive-domain-safe inverse |
| `peg` | `pe_ttm / eps_growth_ttm` | — | NULL when growth ≤ 0 |

Every valuation numerator uses a price on the **same basis as its
denominator**: `raw_close` pairs with historical-basis shares (market cap);
per-share ratios are avoided by deriving `pe_ttm` from `market_cap /
net_income_ttm` — net income needs no share basis at all.
`split_adj_close` and `adj_close` are stored for audit/analysis but are
**never valuation inputs** — adjusting only one side of price × shares is
what breaks market cap across splits.

Negative-denominator ratios → **NULL with the domain recorded**, never a
meaningless negative multiple and never clamped — same discipline as
P0.3's "silent fallbacks = 0".

### 4.1 Persistence — reviewer ruling: extend `ranking_results` (Q2 = A)

Valuation columns persist **in `ranking_results`** — consistent with the
established "one wide row per company per snapshot" model; benchmark
medians/percentiles land alongside fundamentals medians; Parquet/JSON pick
them up automatically (full-fidelity surfaces); the curated CSV is
unaffected (explicit 65-col whitelist, §8).

### 4.2 Price availability vs valuation eligibility — separate fields

Two distinct states, both persisted (SHOULD-FIX: no broad single flag):

```text
price_asof_date          DATE   -- the price_date actually used
price_lag_days           INT    -- analysis_date − price_asof_date
price_status             TEXT   -- OK | STALE | MISSING

valuation_metric_count   INT    -- metrics with a valid value
valuation_metric_coverage DOUBLE-- available weight / configured weight (§5.2)
valuation_status         TEXT   -- OK | PARTIAL | UNAVAILABLE
                                 (+ per-metric missing reason, §5.2)
```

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

### 5.3 Metric-level benchmark sufficiency — MUST-FIX 3

P2.1 reliability measures **group population** (`{dim}_rank_n`) — correct
for its contract, but it does not measure how many peers have a *valid
value for this specific valuation metric*. A 50-member peer group where
P/FCF is valid for only 12 members would otherwise report STRONG
reliability on a thin sample.

P3 adds a **separate metric-observation layer** — P2.1
`BenchmarkReliability` is unchanged:

```text
{metric}_{dim}_observation_n  -- count of group members with a
                                 valid (non-NULL) metric value
```

```yaml
valuation:
  min_benchmark_observations: 5   # config; cheap percentile NULL below this
```

A metric's `cheap_percentile` is **NULL + `INSUFFICIENT_BENCHMARK`** when
its `{metric}_{dim}_observation_n < min_benchmark_observations` — even if
the overall group population is large and P2.1 reliability is STRONG.
Both signals coexist: group-population reliability (P2.1, unchanged) and
per-metric benchmark sufficiency (P3, new).

### 5.1 Percentile directionality — frozen at architecture level (MUST-FIX 3)

Valuation metrics have opposite economic directions (`pe_ttm` lower=cheap,
`fcf_yield` higher=cheap). All relative percentiles must share one
interpretation:

```text
cheap_percentile semantics:  0 = most expensive in group
                           100 = cheapest in group
```

Direction is **config-declared per metric**, never inferred from names:

```yaml
valuation:
  metrics:
    pe_ttm:    { direction: lower_is_cheaper, weight: 1.0 }
    ev_ebitda: { direction: lower_is_cheaper, weight: 1.0 }
    ev_sales:  { direction: lower_is_cheaper, weight: 1.0 }
    p_fcf:     { direction: lower_is_cheaper, weight: 1.0 }
    fcf_yield: { direction: higher_is_cheaper, weight: 1.0 }
    peg:       { direction: lower_is_cheaper, weight: 1.0 }
```

`lower_is_cheaper` → `cheap_percentile = 100 − raw_percentile`;
`higher_is_cheaper` → `cheap_percentile = raw_percentile`. An undeclared
metric direction fails config validation at startup — same ordered-partition
philosophy as the P2.1 reliability bands.

### 5.2 `valuation_score` — coverage/confidence contract (MUST-FIX 4)

Equal-weight-over-available makes a 6-metric score and a 1-metric score
non-comparable. The contract:

```text
valuation_score           = weighted mean of available cheap_percentiles
valuation_metric_coverage = sum(weights of valid metrics)
                          / sum(all configured weights)
valuation_score is NULL   when coverage < valuation.min_coverage (config)
```

`valuation_score` is **not** multiplied by coverage — economic valuation
and confidence stay separate (the P1 quality-vs-data-quality precedent).
Coverage travels alongside as `valuation_metric_count` /
`valuation_metric_coverage` (§4.2) so consumers can gate on it.

Every missing metric carries a **formal missing-reason vocabulary**
(satisfies AC11 — every NULL explainable):

```text
MISSING_PRICE              no price row at all
STALE_PRICE                price beyond max_price_lag_days
MISSING_DENOMINATOR        required fundamental absent
NON_POSITIVE_DENOMINATOR   denominator ≤ 0 (domain N/A)
INSUFFICIENT_BENCHMARK     metric observation_n below
                           valuation.min_benchmark_observations (§5.3) —
                           distinct from P2.1 group-population reliability
```

Persisted as a per-metric reason map (like `red_flag_details`' structured
JSON) so screens/profiles can explain why a stock has no valuation.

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
    - column: fcf_yield_peer_group_observation_n  # metric sample sufficiency
      op: ">="                                 # (§5.3 — explicit, not
      value_from: "valuation.min_benchmark_observations"  #  implicit NULL)
    - column: peer_benchmark_reliability        # cheapness must be reliable
      op: ">="                                 # ordinal BenchmarkReliability
      value_from: "valuation.min_reliability_for_value_trap"  # default MODERATE
    - column: quality_status
      op: "IN"
      value: ["EXCELLENT", "GOOD"]
    - column: quality_trend
      op: "=="
      value: "DETERIORATING"
```

**Reliability gate is architectural (MUST-FIX 5):** cheap-vs-5-peers is not
evidence of a trap — the screen may not fire on an unreliable benchmark.
The condition uses ordinal `BenchmarkReliability` comparison (the P2.2
lesson — never string comparison), threshold config-driven, default
`MODERATE`, recalibratable without Python changes.

**Both evidence requirements are explicit:** the `observation_n` condition
documents metric-sample sufficiency directly in the screen rather than
relying only on P3.3's NULL-percentile generation — `VALUE_TRAP` requires
cheapness AND metric sample sufficiency AND group reliability AND good
quality AND deteriorating trend, all auditable in the screen definition.

Exact cheapness/quality values are calibration decisions at task-spec time;
the architectural contract is: valuation percentile + explicit sufficiency
+ reliability gate + quality + trend, config-driven, independent and
overlapping like all P2.2 screens. If the screening engine's
`value_from`/ordinal-comparison support does not cover reliability columns
today, P3.4 extends the condition vocabulary — that is in-scope engine
work, not a workaround.

## 8. Output integration

- **Main CSV**: stays **frozen at 65 columns** through P3.1–P3.3 (reviewer
  ruling, Q4). The CSV is a stable consumer interface — additions are
  decided in P3.4 only after real valuation coverage is measured, and only
  if they buy something concrete (`value_trap` membership already flows
  through `screens` regardless).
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
| P3.1 | Market data ingestion: `PriceProvider` interface + `PriceSemantics` declaration, first provider impl, `market_prices` cache (`raw_close` required; split-adjusted fields optional/audit), `prices` CLI, pipeline stage, outage detection, coverage report | spec approval |
| P3.2 | Valuation metrics: `shares_outstanding` XBRL mapping + re-ingest; FLOW/STOCK PIT joins; 8 ratios on verified price basis; NULL-domain + missing-reason vocabulary; `ranking_results` extension | P3.1 |
| P3.3 | Relative valuation: industry/peer cheap-percentiles via frozen direction map + reliability bands; `valuation_score` + coverage fields | P3.2 |
| P3.4 | `VALUE_TRAP` screen (+ engine `value_from`/ordinal-reliability support if needed) + profile `VALUATION` block + CSV decision on real coverage | P3.3 |
| P3.5 | (gated, optional) composite integration → `methodology_version "P3.0"` | separate methodology review |

Sequencing: strict P3.1 → P3.2 → P3.3 → P3.4 — reviewer explicitly requires
P3.2 and P3.3 remain separate gates (PIT valuation correctness is proven
before relative normalization begins). P3.5 is a distinct methodology
decision, not part of the default sequence.

## 10. Reviewer rulings on open questions (round 1)

| # | Question | Ruling |
|---|----------|--------|
| Q1 | Price provider | **Abstraction approved; provider not frozen.** yfinance acceptable for development/prototyping, but only after its adjustment semantics are verified per §3.4. Provider behavior must not become methodology. PM still owns the licensing/ToS decision for production use. |
| Q2 | Persistence | **Extend `ranking_results`** (Option A) — settled. |
| Q3 | Methodology | **Orthogonal axis; `P1.0` frozen** through P3.1–P3.4 — settled. |
| Q4 | CSV | **Keep 65-column CSV frozen** through P3.1–P3.3; reconsider additions in P3.4 on measured coverage. |
| Q5 | Market-cap price basis | **Settled (v0.3):** `raw_close_asof × shares_outstanding_asof` — same historical basis; `split_adj_close` never a valuation numerator. |
| Q6 | Ratio numerator basis | **Settled (v0.3):** defined per metric in §4 — `pe_ttm` derives basis-free from `market_cap / net_income_ttm`; no per-share ratio uses `split_adj_close`. |
| Q7 | No-price tickers | **NULL + reason/coverage flag; never exclude** — settled. |

No open questions remain blocking; Q1's production-provider decision is a
PM licensing call, not an architecture blocker (development proceeds on
yfinance or an equivalent documented-semantics provider).

## 11. Acceptance criteria (draft — refined per review)

- AC1: `PriceProvider` interface exists with declared `PriceSemantics`
  (raw / split-adjusted / total-return per field); provider swappable via
  config; no provider SDK leaks outside the provider module.
- AC2: `market_prices` is an idempotent canonical cache — `(ticker,
  price_date, source)` unique + upsertable; `source` + `retrieved_at` on
  every row.
- AC3: **PIT correctness** — no price with `price_date > analysis_date`
  can influence any valuation field (test-proven; same discipline as
  `available_date`).
- AC4: Staleness tolerance configurable; stale/absent prices →
  `price_status` STALE/MISSING + NULL valuation inputs, never error,
  never forward-fill.
- AC5: All 8 valuation metrics per §4 formulas and pinned price bases;
  `total_return_adjusted_close` AND `split_adj_close` never valuation
  inputs (only same-historical-basis `raw_close`); negative
  denominators → NULL, never meaningless negatives or clamps.
- AC6: `market_cap` uses `raw_close_asof × shares_outstanding_asof` —
  both on the same historical basis; never weighted-average
  `diluted_shares`; `dei:EntityCommonStockSharesOutstanding` coverage
  verified at P3.2 R0.
- AC7: FLOW metrics are TTM-constructed from PIT-available periods;
  STOCK metrics use latest PIT instant observation — no generic
  "latest fact" join across accounting types. `shares_outstanding_asof`
  requires BOTH `instant_date ≤ D` AND filing `available_date ≤ D`, with
  deterministic normalized-fact precedence for amended/duplicate facts;
  availability is never inferred from `instant_date`.
- AC8: `methodology_version` stays `"P1.0"` through P3.1–P3.4 —
  **full-universe exact parity** of all existing P1/P2 ranking outputs
  (composite_score, percentiles, ranks, statuses, momentum, confidence)
  demonstrated before and after valuation enrichment; not merely
  "tests pass".
- AC9: All cheap-percentiles share `0=expensive, 100=cheap` semantics;
  per-metric direction declared in config; undeclared direction fails
  config validation at startup.
- AC10: `valuation_score` = weighted mean of available cheap percentiles;
  `valuation_metric_coverage` = available weight / configured weight;
  score NULL below `valuation.min_coverage`; coverage never multiplied
  into the score; per-metric missing reason from the §5.2 vocabulary.
- AC11: Per-metric `{metric}_{dim}_observation_n` persisted;
  `cheap_percentile` NULL + `INSUFFICIENT_BENCHMARK` when observation_n <
  `valuation.min_benchmark_observations`, regardless of group population;
  P2.1 `BenchmarkReliability` semantics unchanged.
- AC12: `VALUE_TRAP` requires explicit `observation_n` sufficiency AND
  benchmark reliability ≥
  `valuation.min_reliability_for_value_trap` (default MODERATE, ordinal
  `BenchmarkReliability`, config-driven); no Python thresholds.
- AC13: CSV stays at 65 columns through P3.1–P3.3; any P3.4 additions
  decided on measured coverage, hard cap 70.
- AC14: Provider outage is quantitatively defined (systemic error or
  failure-rate threshold); one bad ticker never aborts the batch;
  coverage report produced.
- AC15: New tests per task spec; existing 379-test suite passes
  unchanged; full-universe parity gate green.

## 12. Implementation-level notes for task-spec derivation

- **P3.1 spec must pin**: provider choice; table DDL (cache semantics);
  as-of query contract (`price_row_asof`); staleness + outage config keys;
  rate-limit/retry policy; coverage report shape; fake-provider test seam.
  `PriceSemantics` verification (empirical split-event check) applies only
  if a split-adjusted field is populated — it is not a P3.2 prerequisite.
- **P3.2 spec must pin**: `shares_outstanding` XBRL mapping +
  re-ingestion scope; the §4.0 dual-condition PIT contract
  (`instant_date ≤ D` AND `available_date ≤ D`, deterministic precedence);
  FLOW/STOCK TTM construction vs instant join; exact denominator column
  sources; the §5.2 missing-reason vocabulary; `ranking_results` column
  additions. **P3.2 R0 is a hard observation gate** — it must report:
  universe ticker count; tickers with PIT `shares_outstanding`; coverage
  %; coverage by SEC concept; coverage by filing type; missing-ticker
  sample/reasons; duplicate/amendment resolution counts. Materially poor
  coverage returns to architecture review — **never** silently substitute
  `diluted_shares`.
- **P3.3 spec must pin**: which metrics get relatives, the config
  direction map + weights, `min_coverage` default, `{metric}_{dim}_
  observation_n` derivation + `min_benchmark_observations` default,
  reliability-band reuse (same thresholds, new metric family).
- **P3.4 spec must pin**: `VALUE_TRAP` exact conditions + reliability
  gate (engine `value_from`/ordinal support if needed), the CSV-addition
  decision on measured coverage, profile block layout.
- Universal: PIT-leakage tests are mandatory for every valuation field
  (a test that backdates `analysis_date` and proves the price used is the
  as-of price, not latest).

## 13. Change log

| Version | Date | Changes |
|---------|------|---------|
| v0.1 | 2026-09-15 | Initial draft for external review |
| v0.2 | 2026-09-15 | Review 1: 5 MUST-FIX + 3 SHOULD-FIX resolved — price/share basis contract, FLOW/STOCK PIT semantics, frozen cheap-percentile direction, coverage/confidence contract, VALUE_TRAP reliability gate; Q1–Q7 rulings applied; parity AC strengthened |
| v0.3 | 2026-09-15 | Review 2: 3 MUST-FIX + 1 SHOULD-FIX resolved — market-cap same-historical-basis contract (raw_close × PIT shares), shares_outstanding dual-condition availability + precedence, metric-level observation_n sufficiency layer, basis-neutral price_row_asof |
| v0.4 | 2026-09-15 | Review 3: methodology gate APPROVED; 3 required cleanups applied — split normalization removed as P3.2 prerequisite (raw_close-only valuation), VALUE_TRAP explicit observation_n gate, ACs renumbered AC1–AC15; P3.2 R0 hard observation gate added |
