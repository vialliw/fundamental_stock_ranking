# P3 Architecture Spec v0.5 — Valuation & Investment Ranking

**Status:** APPROVED v0.5 — integrates the APPROVED corporate-action
reconstruction amendment (`docs/tasks/P3_CA_reconstruction_proposal11_
for_review.md`, review cycle CLOSED at review-11, commits `45fd7bc` +
`5228c1a`); external chatgpt-review cycle CLOSED —
`STATUS: APPROVED` at round 10 (artifact
`P3_ARCHITECTURE_SPEC_v10.md`)
**Author:** PM / System Architect
**Date:** 2026-09-21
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
>
> **v0.5 changes:** Integrates the approved corporate-action
> reconstruction amendment — resolves the P3.1 R0.3 blocker (yfinance
> 1.7.0 `Close` is capital-event normalized, not raw) without changing
> the §4 valuation formulas or `methodology_version`:
> (1) `close_basis`/`reconstruction_status` added — canonical `close` is
> always raw-basis (`RAW` native or `RECONSTRUCTED_RAW` decoded inside
> the provider adapter); downstream never sees provider-normalized data
> (§3.6.1);
> (2) bounded reconstruction factor `Π events where D < ex_date ≤ V`
> with persisted `normalization_cutoff`; capital-event fetch horizon
> covers `(D_min, V]`, never the price window's `end` (§3.6.2);
> (3) forensic factor representation (raw text / authoritative DECIMAL /
> computational DOUBLE) + deterministic `factor_set_hash` over a closed
> payload; immutable `market_factor_sets` snapshot store (§3.6.4–3.6.5);
> (4) authoritative event classification with frozen semantic vocabulary
> and fail-safe eligibility — `UNVERIFIED`/`OTHER`/`UNKNOWN` events make
> dependent rows `UNAVAILABLE`, never guessed (§3.6.3);
> (5) immutable lineage: canonical `market_corporate_actions` (active
> events only) + `market_corporate_action_history` with lifecycle
> tombstones; `event_lineage_id` surrogate identity separated from
> deterministic hash identity (§3.6.6);
> (6) validity-policy versioning — immutable `market_reconstruction_
> policies` (`reconstruction-policy-v1` closed payload + verified golden
> vector) and `reconstruction_qualification_history`; `VALID` requires
> matching factor-set hash + policy hash + `PASS` qualification
> (§3.6.5, §3.6.7);
> (7) dependency-closure invalidation for factor/policy/semantic changes
> with staged validation and atomic publication (§3.6.7);
> (8) canonical state matrix — `RECONSTRUCTED_RAW` + `UNAVAILABLE`
> forces `close = NULL`; `RECONSTRUCTION_UNAVAILABLE` added to the §5.2
> missing-reason vocabulary (§3.6.1, §5.2);
> (9) R0 expanded to a stratified calibration + boundary + horizon +
> decimal-representability + error-visibility gate (§3.6.8, §12).
> Review rounds 1–9 (chatgpt-review cycle) added: `price_row_asof` reads
> only the configured canonical `source` (§3.3); security-class basis +
> share-basis roll-forward + issuer-level market-cap/ADR contract for
> `shares_outstanding` (§4.0); single-currency operand contract +
> `INCOMPATIBLE_CURRENCY` with persisted `price_currency` +
> `valuation_currency` derivation (§3.2, §4.0, §5.2); timestamp-level
> availability for price-paired fundamentals (§4.0);
> split-adjusted-vs-canonical prerequisite wording corrected (§3.4);
> frozen per-metric score `dimension`, required — no default
> (§5.1/§5.2); provider/version/currency snapshot in valuation
> provenance (§3.3, §4.2); frozen `market_cap` formula — single-class
> product vs issuer-level `Σ(class_price × class_shares)` on one
> session/one currency, ADR `ADR_price × (underlying_shares / r)` with
> one representation per economic class; valuation-side invalidation
> separate from reconstruction closure; AC21–AC28.
> External review verdict: **STATUS: APPROVED** at round 10.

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

**v0.5:** for providers whose price series is capital-event normalized
rather than raw (verified for yfinance 1.7.0 at P3.1 R0.3), the adapter
additionally returns the provider's **capital-event factor stream**
fetched to the provider normalization horizon `V` — never bounded by the
requested price window's `end` — and reconstructs the as-traded raw
close internally (§3.6). Downstream consumers see only canonical `close`
+ `close_basis` + `reconstruction_status`; provider-normalization quirks
never leak past the adapter boundary.

### 3.2 `market_prices` table — idempotent canonical price cache

```text
ticker          TEXT
price_date      DATE          -- trading day
close           DOUBLE        -- canonical raw-basis close (as-traded;
                              --   see close_basis); NULL when
                              --   reconstruction_status = UNAVAILABLE
close_basis     TEXT          -- RAW | RECONSTRUCTED_RAW (§3.6.1)
reconstruction_status TEXT    -- NOT_REQUIRED | VALID | UNAVAILABLE
split_adj_close DOUBLE        -- split-only adjusted (see §3.4)
adj_close       DOUBLE        -- provider's adjusted close (semantics
                              --   documented per provider, §3.4)
normalized_close DOUBLE       -- provider-transformed series used as
                              --   reconstruction input (provenance;
                              --   NULL on native-raw rows)
reconstruction_factor  DOUBLE -- Π capital-event factors applied
factor_event_count     INT
normalization_cutoff   DATE   -- V used for this row (§3.6.2)
factor_set_hash        TEXT   -- FK → market_factor_sets (§3.6.5)
reconstruction_version TEXT
reconstruction_policy_version TEXT
reconstruction_policy_hash    TEXT  -- FK → market_reconstruction_
                              --   policies (§3.6.5)
price_currency  TEXT          -- ISO-4217 currency the provider prices
                              --   this row in; NULL when the provider
                              --   does not declare it (then
                              --   currency-compatibility checks fail
                              --   safe, §4.0)
source          TEXT          -- provider name (auditability)
provider_version TEXT         -- provider release/version at retrieval
                              --   (provenance for reproducibility;
                              --   snapshotted into valuation output,
                              --   §4.2)
retrieved_at    TIMESTAMP     -- last-retrieved timestamp
UNIQUE (ticker, price_date, source)
```

On `RAW`/`NOT_REQUIRED` rows every reconstruction-specific field is NULL
— never fabricated for schema completeness. The hash columns, whenever
non-NULL, are foreign keys to the two immutable stores (§3.6.5).

This is a **canonical price cache**, not an append-only log: re-ingesting a
`(ticker, price_date, source)` key **upserts** (provider corrections and
restated adjustments legitimately overwrite — `retrieved_at` refreshes).
If provider-correction auditing is ever needed, it goes in a separate
ingestion-history table; this table does not pretend to be immutable.

### 3.3 Point-in-time price semantics — the core contract

For `analysis_date` D, the valuation price row is:

```text
price_row_asof(ticker, D) = the market_prices row where
    source     = config.active_price_provider   -- configured canonical
                                              --   provider only
AND price_date = MAX(price_date ≤ D)
```

`market_prices` may retain rows from multiple sources per
`(ticker, price_date)` for audit/transition, but valuation reads **only
the configured canonical source** — a provider switch never blends
histories and rows from a de-configured source are invisible to
valuation (still auditable). The provider-switch case is tested: after
`active_price_provider` changes, as-of queries must return only the new
source's rows. Every valuation output snapshots **which** provider +
`provider_version` supplied the as-of row (§4.2) — a later provider
switch or upgrade can never make historical recomputation silently
non-reproducible.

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
     cancel correctly. `raw_close` here means the canonical raw-basis
     `close` (§3.6.1) — native `RAW` or `RECONSTRUCTED_RAW`/`VALID`;
     `UNAVAILABLE` rows carry `close = NULL` and yield
     `RECONSTRUCTION_UNAVAILABLE`, never a normalized value.
3. **Valuation-critical fields are the canonical raw-basis `close` +
   `price_date` + `source` + `retrieved_at`.** Split-adjusted fields
   (`split_adj_close`, provider `adj_close`, split events) are optional
   audit/analysis data. If `split_adj_close` is populated its semantics
   MUST be declared and empirically verified (per item 4) — but absence
   of split-adjusted history does **not** block valuation, since
   P3.1–P3.4 calculations use `raw_close` only. Optional
   split-adjusted/audit series are **not** a P3.2 prerequisite — but a
   valid canonical raw-basis `close` **is** mandatory: for providers
   requiring reconstruction (§3.6), only `RAW` or
   `RECONSTRUCTED_RAW`/`VALID` rows are valuation-eligible.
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

### 3.6 Corporate-action reconstruction of raw close (v0.5 amendment)

Motivation: yfinance 1.7.0 emits `Close` normalized by all
capital-change factors (empirically proven at P3.1 R0.3 — continuous
across AAPL 4:1, NVDA 10:1, TSLA 3:1, and GE's reverse-split/spin-off
pseudo-factors `0.125`/`1.281`/`1.253`/`1.04`), while emitting the
complete factor set in the same response. Reconstruction is
**deterministic decoding** of a vendor-transformed series back to an
independently observable as-traded tape close — the raw close at D was
observable at D; later factors decode the provider representation
rather than inject future economic information. Validity is proven by
equivalence to independent raw-price evidence within calibrated
per-class tolerances, never assumed from factor structure.

#### 3.6.1 Basis and status contract — canonical state matrix

`close` in `market_prices` is **always raw-basis**: `RAW` (native
as-traded provider) or `RECONSTRUCTED_RAW` (decoded inside the adapter).
Three orthogonal fields:

```text
price_status           OK | STALE | MISSING            (unchanged)
close_basis            RAW | RECONSTRUCTED_RAW
reconstruction_status  NOT_REQUIRED | VALID | UNAVAILABLE
```

| `close_basis` | `reconstruction_status` | `close` | `normalized_close` |
|---|---|---|---|
| `RAW` | `NOT_REQUIRED` | non-NULL | NULL (native-raw rows carry NULL reconstruction fields) |
| `RECONSTRUCTED_RAW` | `VALID` | non-NULL | non-NULL when a transformed series exists |
| `RECONSTRUCTED_RAW` | `UNAVAILABLE` | **NULL** | may remain populated for forensics — never the valuation close |

All other combinations are invariant failures. `UNAVAILABLE` ⇒
`close = NULL` — a downstream consumer that ignores
`reconstruction_status` can never consume a known-unverified value.
P3.2 receives `RECONSTRUCTION_UNAVAILABLE` as the missing reason
(§5.2), never collapsed into `MISSING_PRICE`.

#### 3.6.2 Reconstruction formula — bounded factor product

```text
reconstructed_close(D) = normalized_close(D) × reconstruction_factor(D, V)

reconstruction_factor(D, V) = Π E.factor
    over events E where  D < E.ex_date ≤ V
```

- **Boundary:** `ex_date > D` — an event does not apply on its own
  ex-date (empirically proven for `FORWARD_SPLIT` on AAPL 2020-08-31;
  including the event would yield a price that never traded). Per-class
  boundary proof (`ex−1`/`ex`/`ex+1` sessions) is an R0 requirement.
- **Normalization horizon `V`:** the provider's normalization basis
  (yfinance: latest emitted session at retrieval). The capital-event
  fetch horizon MUST cover `(D_min, V]` — never bounded by the price
  window's `end`. `normalization_cutoff` is persisted per row and
  inside the hashed factor-set payload. R0 must prove a price window
  ending before a known later event still applies that factor.

#### 3.6.3 Event classification — authoritative, fail-safe

`canonical_event_class` is never derived from factor magnitude
(forbidden heuristic). Every event carries:

```text
classification_source / classification_method / classification_version
classification_evidence_ref / classification_status (CONFIRMED|UNVERIFIED)
```

Frozen vocabulary:

```text
FORWARD_SPLIT          > 1; production-eligible after R0 calibration
REVERSE_SPLIT          < 1; production-eligible after R0 calibration
STOCK_DISTRIBUTION     framework only; qualifies only if observed +
                       separately calibrated
SPINOFF_DISTRIBUTION   framework support approved; production
                       qualification NOT YET — needs evidenced
                       classification + stratified calibration +
                       reviewed frozen tolerance
OTHER                  authoritatively identified, unsupported type
UNKNOWN                could not be authoritatively classified
```

Invariants: `UNKNOWN` ⇒ `UNVERIFIED`; `OTHER` ⇒ `CONFIRMED` (known but
unsupported). **Eligibility:** an event may participate in a `VALID`
factor set only when `CONFIRMED` AND in the production-qualified
whitelist AND its class passed R0 calibration AND provenance is
complete. Any `UNVERIFIED` participant ⇒ dependent rows `UNAVAILABLE`.
Support is scoped to the dependent date range `price_date < E.ex_date`,
never the whole ticker.

#### 3.6.4 Forensic factor representation + deterministic `factor_set_hash`

Per event, three representations:

```text
capital_adjustment_factor_raw      TEXT            provider-exact
capital_adjustment_factor_decimal  DECIMAL(38,18)  AUTHORITATIVE,
                                                 sole hash input
capital_adjustment_factor          DOUBLE          computational only,
                                                 never hashed
```

Decimal canonicalization frozen: no exponent notation; trailing zeroes
trimmed (`"4"`/`"4.0"`/`"4.000"` → `"4"`). R0 proves all observed
factors are DECIMAL(38,18)-representable (max integer/fractional digits,
non-representable count; on failure enlarge, never round).

`factor_set_hash` = SHA-256 (lowercase hex) over a canonically
serialized snapshot with a **closed** payload (`factor-set-v1`):
envelope = `schema_version, ticker, provider, provider_version,
reconstruction_version, normalization_cutoff`; per-event =
`ex_date, canonical_event_class, canonical decimal factor,
classification_status, classification_version, dup_ord` (duplicate
discriminator). Contains **deterministic current event semantics only**
— no lineage identifiers. UTF-8 no BOM, compact separators, fixed key
order, `null`/`[]` encodings. Same event semantics ⇒ same hash across
clean rebuilds; golden-vector unit test required.

#### 3.6.5 Immutable stores — factor sets, policies, qualification

```text
market_factor_sets          PK factor_set_hash; canonical serialized
                            snapshot + provider/provider_version/
                            reconstruction_version/normalization_cutoff
                            consistent with payload; created_at = first
                            insertion; INSERT-ONLY (re-encounter = no-op
                            after byte-for-byte payload equality;
                            retrieval timestamps live in history).
                            POLICY-INDEPENDENT — one snapshot can be
                            admitted under many policies.

market_reconstruction_policies   PK reconstruction_policy_hash;
                            reconstruction_policy_version; canonical
                            serialized policy; created_at = first
                            insertion; INSERT-ONLY. A stored
                            reconstruction_policy_version on a price or
                            history row MUST equal the version resolved
                            by its policy hash.

reconstruction_qualification_history
                            PK (factor_set_hash, reconstruction_
                            policy_hash); validation_result CHECK IN
                            ('PASS','FAIL'); validated_at;
                            validation_evidence_ref; INSERT-ONLY —
                            same-pair same-result is a no-op; a different
                            result requires a new hash (some validity-
                            affecting dependency changed).
```

`reconstruction_policy_hash` = SHA-256 over a **closed**
`reconstruction-policy-v1` payload — envelope order frozen:
`schema_version, provider, provider_version, reconstruction_version,
qualified_classes, classes, eligibility_rule_version`. The
provider/version fields are the policy's **applicability scope** — a
policy validates only factor sets matching its scope. Inner class-object
key order frozen: `tolerance_abs, tolerance_rel, calibration_version,
boundary_rule`. Same canonicalization rules as §3.6.4. Verified golden
vector (495 UTF-8 bytes):
`21a52ce6c6af0f65527ae9a6267d302142038d66a9e02dae2785040be0d2522e`.
Adding a field requires a `schema_version` bump.

`market_price_reconstruction_history` — append-only: one row per
reconstruction computation with all provenance fields.

#### 3.6.6 Corporate-action lineage — active canonical + tombstones

```text
market_corporate_actions   canonical ACTIVE events only, upsertable;
    PK (ticker, source, event_lineage_id); columns: ex_date,
    capital_adjustment_factor_raw/_decimal/DOUBLE, provider_event_type,
    canonical_event_class, the five classification fields,
    event_lineage_id, event_identity_method/version, retrieved_at,

    share_count_factor DECIMAL(38,18) NULL — validated share-count
    multiplier for roll-forward (§4.0); definitional for
    FORWARD_SPLIT/REVERSE_SPLIT (= capital_adjustment_factor), else
    NULL until separately validated, PLUS provenance fields:
    share_factor_source / share_factor_method / share_factor_version /
    share_factor_evidence_ref / share_factor_status
    (CONFIRMED|UNVERIFIED). Corrections follow the valuation-side
    invalidation rule (§4.0), NOT the reconstruction closure —
    scope = share roll-forward dependents.

market_corporate_action_history   IMMUTABLE; prior event versions +
    lifecycle tombstones: history_action ∈ {OBSERVED, UPDATED,
    SUPERSEDED, REMOVED}, reason, matching_outcome
```

`event_lineage_id` is a persisted surrogate tracking one event through
corrections — it may be ingestion-order dependent and is **never** a
`factor_set_hash` input. Provider date-proximity windows are candidate
generation only, never sufficient evidence to merge events; a match
requires deterministic corroborating evidence (stream-set diff, class,
factor semantics, external evidence). Uncertain correspondence ⇒ no
merge + dependent range `UNAVAILABLE`. Superseded/removed events are
deleted from canonical, retained permanently in history — stale and
replacement events never coexist as factor-set inputs.

#### 3.6.7 Validity invariant + dependency-closure invalidation

A canonical row may be `RECONSTRUCTED_RAW`/`VALID` only when ALL of:

```text
stored factor_set_hash      == currently expected factor-set hash
stored reconstruction_policy_hash == currently applicable policy hash
a PASS row exists in reconstruction_qualification_history for the pair
```

A missing or `FAIL` qualification may never produce `VALID`.

**General rule:** whenever any dependency participating in either
factor-set/reconstruction semantics or reconstruction-validity policy
changes — event identity/correspondence, ex_date, factor,
classification, provider semantics, `reconstruction_version`, or
policy —
determine the **complete affected dependency closure**, stage
re-derivation/revalidation, validate, and publish **atomically** (one
transaction; consumers never see mixed bases; rows failing revalidation
publish as `UNAVAILABLE` in the same transaction). This closure covers
**reconstruction validity only** — shared corporate-action dependency
changes additionally trigger the separate valuation-side invalidation
rule (§4.0) for the market-cap family, which never alters
`reconstruction_status`/`factor_set_hash`. Frozen per-change scopes:
ex_date correction → union of old+new dependent ranges; class
dequalified → dependent rows `UNAVAILABLE`; class newly qualified →
rows eligible; tolerance change → rows whose factor set includes that
class; provider-semantics/version change → all rows in the
`(provider, reconstruction_version)` scope unless narrower is proven.

#### 3.6.8 R0 hard gate (P3.1 v5)

All empirical — nothing is assumed: provider version pinning +
re-verification; independent **raw-price observations** (full
provenance) are the acceptance oracle for every supported class
(corporate-action notices verify event identity only); ex-date boundary
cases; multi-event tickers; normalization-horizon test; stratified
per-class calibration (abs/rel/max/p95 error + evidence source) —
tolerances frozen per class from evidence, never universal;
classification-evidence provenance; DECIMAL(38,18) representability;
lifecycle/correction tests (update/removal/supersession/ambiguous
nearby events/policy-version invalidation); **R0.5 provider
error/no-data differentiation preserved** — reconstruction resolves
only the raw-close basis failure; yfinance 1.7.0's deprecated
`raise_errors`/process-global `hide_exceptions` semantics still require
the reviewed adapter contract. `SPINOFF_DISTRIBUTION` stays
framework-only until separately calibrated and approved.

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

**`shares_outstanding_asof` PIT contract (MUST-FIX 2; v0.5 review-6
anchor correction):** when the count feeds a price-paired metric it is
selected against the **actual price session**, not `analysis_date`:

```text
shares_outstanding_asof(ticker, price_asof_date P) =
    value of the fact where
    instant_date ≤ P                       -- the share count's own
                                           --   date, on/before the
                                           --   actual price session
AND public before                        -- the FILING's availability:
    price_session_close(P)               --   accepted_at ≤
                                           --   price_session_close(P)
                                           --   when a timestamp exists,
                                           --   else conservative
                                           --   available_date < P
```

(The general convention `instant_date ≤ D AND available_date ≤ D` still
governs non-price-paired PIT uses; see the timestamp-level rule below
for the full eligibility contract.)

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

**Security-class basis (v0.5 review-1, blocking):** `shares_outstanding`
must be the count for the **same security class the ticker prices**.
`EntityCommonStockSharesOutstanding`/`CommonStockSharesOutstanding` may
be class-level or issuer-aggregated for multi-class issuers, and ADRs
price a ratio of underlying shares — a class-level count paired with the
ticker's price produces a wrong market cap. P3.2 must deterministically
match the fact to the security class the ticker trades (or prove
issuer-level aggregation is correct for that listing); ambiguous cases
→ NULL + `MISSING_DENOMINATOR`, never guessed. P3.2 R0 reports
class-matching coverage including known multi-class issuers and ADRs.

**Share-basis roll-forward (v0.5 review-3/4, blocking):** the selected
fact's `instant_date` can predate a share-unit-changing event —
PIT eligibility alone does NOT guarantee the same share basis as the
as-of price. The count is rolled forward onto the **price's** basis:

```text
shares_outstanding_on_price_basis =
    shares_outstanding_asof fact value
    × Π share-unit factors over CONFIRMED events E where
      instant_date < E.ex_date ≤ price_asof_date   -- the ACTUAL
                                                   -- selected price
                                                   -- session, not D
```

- **Interval ends at `price_asof_date`, not `analysis_date`** — a split
  in `(price_asof_date, D]` must not roll shares onto a post-event
  basis while multiplying by a pre-event price. Stale/weekend/
  provider-gap cases are tested.
- **Event source:** only the **configured canonical provider's** event
  set (`source = config.active_price_provider`, §3.3) — retained
  multi-provider events must never double-apply one corporate action.
- **Factor semantics:** for `FORWARD_SPLIT`/`REVERSE_SPLIT` the
  `capital_adjustment_factor` IS the share multiplier by definition of
  the split ratio. `STOCK_DISTRIBUTION` (and any other class) requires a
  separately **validated `share_count_factor`** — the price-decoding
  factor is never assumed to be the share-count multiplier. Any
  share-unit event in the window without a CONFIRMED, share-basis-
  validated factor → NULL + `MISSING_DENOMINATOR`; unproven event
  coverage for the ticker → same fail-safe.
- PIT tests around split/reverse-split dates are mandatory, including
  stale-price cases where `price_asof_date < D`.

**Issuer-level market cap (v0.5 review-3, blocking):** `market_cap` is
issuer-level equity value. Single-class issuers: `raw_close ×
shares_outstanding` of that class. Multi-class issuers: a class-level
count × price yields only a *class* cap, while net income / revenue /
debt / cash are issuer-wide — dividing issuer fundamentals by one
class's market value is wrong. Issuer-wide aggregation across
economically relevant classes (each class's price × class shares) is
required — and every component class must be priced on the **same
issuer valuation session** (the primary ticker's `price_asof_date`);
a class lacking a valid price for that session → NULL +
`MISSING_DENOMINATOR` (summing prices from different trading dates is
non-point-in-time). When a provably correct issuer-level cap cannot be
formed → NULL — a class-level figure is never reported as issuer market
cap. **One representation per economic class (v0.5 review-9,
blocking):** each unique economic equity class contributes to the
issuer sum exactly once. An ADR **substitutes** for its underlying
ordinary class — when the ADR listing is used, the ordinary listing's
own price line must not also enter the sum for the same shares (and
vice versa); ambiguous class↔receipt mapping → NULL +
`MISSING_DENOMINATOR`, never summed. ADRs (v0.5 review-8, blocking):
the ratio `r` = **underlying ordinary shares per ADR**,
effective-dated, applicable to `price_asof_date`, AND publicly known
by that session close, persisted with `effective_date` + provenance.
The ADR component of the issuer sum is frozen as
`ADR_price × (underlying_share_count / r)` — equivalently
`(ADR_price / r) × underlying_share_count` — i.e. the count is
divided by `r`, never multiplied and never double-applied; a current
ratio is never applied retrospectively to historical market caps;
unproven/inapplicable → NULL.
R0 reports multi-class/ADR prevalence in the universe.

**Valuation-side invalidation (v0.5 review-6/7, blocking):** the share
roll-forward and issuer-cap depend on the *same* canonical event data
as price reconstruction — event identity/add/remove/supersession,
ex_date, classification/eligibility, the capital factor (split share
multipliers), `share_count_factor`, and the ADR ratio. A change to
**any** of these shared dependencies invalidates the affected
market-cap-family valuations: re-derive the impacted `(ticker,
price_asof_date)` closure under the same stage → validate →
atomic-publish discipline. When the change is also a
price-reconstruction dependency it additionally triggers the §3.6.7
closure — the two closures run independently and never conflate:
valuation invalidation does not alter `reconstruction_status`/
`factor_set_hash`, and a reconstruction `UNAVAILABLE` outcome is what
the price row's own validity contract decides, not the valuation one.

**Timestamp-level availability for price pairing (v0.5 review-3/5,
blocking):** for valuation, the as-of instant is the **actual selected
price's session close** — `price_session_close(price_asof_date)`, which
can be earlier than `analysis_date` (weekend/stale/provider gap). Every
price-paired fundamental — including the shares fact *before*
roll-forward — is eligible only if publicly available before that
instant:

```text
timestamp-level evidence exists  →  accepted_at ≤
                                    price_session_close(price_asof_date)
date-granular only               →  available_date < price_asof_date
                                    (conservative prior-session rule)
```

The general `available_date ≤ D` convention is unchanged for
non-price-paired uses. Timezone/session tests are mandatory in P3.2.

**Currency/unit compatibility (v0.5 review-1, blocking):** every operand
of a valuation metric must share one currency basis. The rule is
deterministic and provenance-backed:

```text
price_currency      = market_prices.price_currency of the selected
                      as-of row (persisted per row, §3.2)
operand currency    = the SEC reporting currency of the actual
                      selected fundamental operands at D
valuation_currency  = price_currency, iff all selected operands share
                      that same reporting currency AND
                      price_currency is declared
```

Compatibility is evaluated from the **actual selected operands**, not a
ticker-level assumption. On mismatch — or when `price_currency` is
undeclared — the metric is NULL + `INCOMPATIBLE_CURRENCY`; there is
**no FX conversion** in P3.1–P3.4 (a PIT dated-rate design would be a
separately reviewed change). Non-USD-reporting tickers are simply
ineligible for market-cap family metrics under a USD price feed.

**Issuer-cap components (v0.5 review-8, blocking):** every class-price
operand of `Σ(class_price × class_shares)` — not only the primary
ticker's row — must carry a declared `price_currency` equal to the
common `valuation_currency`; any undeclared or differing component
currency → NULL + `INCOMPATIBLE_CURRENCY` for the issuer cap. The
issuer-cap derivation persists per-component currency provenance
(each class ticker + its `price_currency`).

Per company per `analysis_date` — all PIT (price_asof × fundamentals_asof):

| Metric | Formula | Price basis | Notes |
|--------|---------|-------------|-------|
| `market_cap` | single-class: `raw_close_asof × shares_outstanding_asof`; multi-class/ADR: `Σ class_price × class_shares` on one valuation session | raw (historical basis) | §3.4/§4.0 — issuer-level equity value; components share `price_asof_date` and `valuation_currency` or NULL; ADR term `= ADR_price × (underlying_shares / r)` |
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
price_asof_source        TEXT   -- provider that supplied the as-of row
price_asof_provider_version TEXT -- provider version at retrieval —
                                  -- recomputation-provenance snapshot
                                  -- (v0.5 review-1: provider switches
                                  --   must not silently change history)
price_currency           TEXT   -- currency of the as-of price
valuation_currency       TEXT   -- resolved common currency or NULL
                                  --   (§4.0 currency contract)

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
    pe_ttm:    { direction: lower_is_cheaper, weight: 1.0, dimension: peer_group }
    ev_ebitda: { direction: lower_is_cheaper, weight: 1.0, dimension: peer_group }
    ev_sales:  { direction: lower_is_cheaper, weight: 1.0, dimension: peer_group }
    p_fcf:     { direction: lower_is_cheaper, weight: 1.0, dimension: peer_group }
    fcf_yield: { direction: higher_is_cheaper, weight: 1.0, dimension: peer_group }
    peg:       { direction: lower_is_cheaper, weight: 1.0, dimension: peer_group }
```

`lower_is_cheaper` → `cheap_percentile = 100 − raw_percentile`;
`higher_is_cheaper` → `cheap_percentile = raw_percentile`. An undeclared
metric direction **or dimension** fails config validation at startup —
same ordered-partition philosophy as the P2.1 reliability bands.

### 5.2 `valuation_score` — coverage/confidence contract (MUST-FIX 4)

Equal-weight-over-available makes a 6-metric score and a 1-metric score
non-comparable. The contract:

```text
valuation_score           = weighted mean of available cheap_percentiles
valuation_metric_coverage = sum(weights of valid metrics)
                          / sum(all configured weights)
valuation_score is NULL   when coverage < valuation.min_coverage (config)
```

Each metric's `cheap_percentile` is computed on its **config-declared
`dimension`** (`peer_group` or `industry` — **required, no default**;
undeclared fails config validation per §5.1). There is **no implicit
cross-dimension fallback**: when the declared dimension's
`observation_n` is insufficient the percentile is NULL +
`INSUFFICIENT_BENCHMARK`, never silently switched to the other
dimension. `valuation_score` is therefore the weighted mean over the
declared-dimension cheap-percentiles — two implementations cannot
produce different scores from the same config.

`valuation_score` is **not** multiplied by coverage — economic valuation
and confidence stay separate (the P1 quality-vs-data-quality precedent).
Coverage travels alongside as `valuation_metric_count` /
`valuation_metric_coverage` (§4.2) so consumers can gate on it.

Every missing metric carries a **formal missing-reason vocabulary**
(satisfies AC11 — every NULL explainable):

```text
MISSING_PRICE              no price row at all
STALE_PRICE                price beyond max_price_lag_days
RECONSTRUCTION_UNAVAILABLE close_basis = RECONSTRUCTED_RAW with
                           reconstruction_status = UNAVAILABLE
                           (close = NULL; §3.6.1) — never collapsed
                           into MISSING_PRICE
MISSING_DENOMINATOR        required fundamental absent (incl. no
                           eligible same-class shares_outstanding)
INCOMPATIBLE_CURRENCY      provider price currency ≠ filing reporting
                           currency at D — no FX conversion exists
                           (§4.0)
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
| P3.1 | Market data ingestion: `PriceProvider` interface + `PriceSemantics` declaration, first provider impl, `market_prices` cache (`close` raw-basis via `close_basis`/`reconstruction_status`; split-adjusted fields optional/audit), **capital-event stream + adapter-side reconstruction per §3.6** (canonical events + immutable lineage/factor-set/policy/qualification stores), `prices` CLI, pipeline stage, outage detection, coverage report | spec approval + **R0 reconstruction gate (§3.6.8)** |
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
- AC6: `market_cap` = issuer-level equity value — single-class issuers
  `raw_close_asof × shares_outstanding_asof` of that class;
  multi-class/ADR issuers `Σ(class_price × class_shares)` on the common
  `price_asof_date` per AC27/§4.0 — both on the same historical basis;
  never weighted-average `diluted_shares`;
  `dei:EntityCommonStockSharesOutstanding` coverage verified at P3.2 R0.
- AC7: FLOW metrics are TTM-constructed from PIT-available periods;
  STOCK metrics use latest PIT instant observation — no generic
  "latest fact" join across accounting types. For price-paired uses
  `shares_outstanding_asof` requires `instant_date ≤ price_asof_date`
  AND filing availability public before
  `price_session_close(price_asof_date)` (accepted_at ≤ session close
  when timestamp-level evidence exists, else conservative
  `available_date < price_asof_date`), with deterministic
  normalized-fact precedence for amended/duplicate facts;
  availability is never inferred from `instant_date`. (Non-price-paired
  PIT uses keep the general `≤ D` convention.)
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
- AC16: Canonical `close` is always raw-basis —
  `close_basis`/`reconstruction_status`/`price_status` obey the §3.6.1
  state matrix; `RECONSTRUCTED_RAW` + `UNAVAILABLE` ⇒ `close = NULL`;
  every other combination is an invariant failure; native-RAW rows
  carry NULL reconstruction fields.
- AC17: Reconstruction factor contract — `reconstruction_factor(D,V) =
  Π factors over D < ex_date ≤ V`; capital-event fetch covers
  `(D_min, V]`, never the price window `end`; `normalization_cutoff`
  persisted and hashed; R0 proves boundary + horizon empirically.
- AC18: `RECONSTRUCTED_RAW`/`VALID` requires matching stored
  `factor_set_hash` + `reconstruction_policy_hash` + a `PASS`
  qualification row for the pair; missing/FAIL qualification can never
  yield `VALID`; any `UNVERIFIED`/`OTHER`/`UNKNOWN` event in a factor
  set ⇒ dependent rows `UNAVAILABLE`.
- AC19: Forensic persistence — `market_corporate_actions` holds active
  events only; `market_corporate_action_history` is immutable with
  `OBSERVED/UPDATED/SUPERSEDED/REMOVED` tombstones; `market_factor_sets`
  + `market_reconstruction_policies` are insert-only hash-keyed stores
  with byte-for-byte payload equality on re-encounter; golden-vector
  tests assert exact canonical bytes + exact SHA-256 for both hash
  payloads.
- AC20: Factor/policy/semantic changes trigger dependency-closure
  revalidation with stage → validate → atomic publish; no `VALID` row
  retains a superseded factor-set or policy hash; `SPINOFF_DISTRIBUTION`
  never produces `VALID` until separately calibrated and approved.
- AC21: `price_row_asof` reads only `config.active_price_provider`;
  multi-source rows coexist for audit but never blend into valuation;
  provider-switch history tested.
- AC22: `shares_outstanding` is matched to the security class the ticker
  prices (multi-class/ADR-aware); ambiguous → NULL +
  `MISSING_DENOMINATOR`; P3.2 R0 reports class-matching coverage.
- AC23: Valuation operands share one currency basis —
  `market_prices.price_currency` persists the provider-declared row
  currency; `valuation_currency` is derived from the actual selected
  fundamental operands' reporting currency at D; mismatch or
  undeclared → NULL + `INCOMPATIBLE_CURRENCY`; no FX conversion in
  P3.1–P3.4.
- AC24: Each metric's `cheap_percentile` uses its config-declared
  `dimension` (required — no default); no implicit cross-dimension
  fallback; `valuation_score` is deterministic given the config.
- AC25: `price_asof_source` + `price_asof_provider_version` +
  `price_currency` + `valuation_currency` persist in valuation
  provenance — provider switches/upgrades cannot silently change
  historical recomputation.
- AC26: `shares_outstanding` rolls the selected fact forward onto the
  **price's** basis through CONFIRMED share-unit events with ex_date in
  `(instant_date, price_asof_date]`, using only the configured canonical
  provider's event set; the share multiplier is definitional only for
  `FORWARD_SPLIT`/`REVERSE_SPLIT` — other classes require a persisted,
  provenance-backed `share_count_factor` (`share_factor_*` fields,
  §3.6.6); unproven events/coverage → NULL + `MISSING_DENOMINATOR`;
  share-factor corrections trigger valuation-side invalidation only;
  stale-price (`price_asof_date < D`) PIT tests mandatory.
- AC27: `market_cap` is issuer-level — multi-class issuers aggregate
  economically relevant classes **on the same valuation session**
  (primary `price_asof_date`); any class lacking a valid price for that
  session → NULL + `MISSING_DENOMINATOR` (never a class cap reported as
  issuer cap); ADRs convert via **effective-dated** ratio — applicable to
  `price_asof_date`, known by that session close, corrections invalidate
  dependent valuations — or NULL; ADR component formula frozen as
  `ADR_price × (underlying_share_count / r)` (divide by `r`, never
  multiply); ADR **substitutes** for its underlying class — one
  representation per unique economic class, never both; every component
  class price shares the declared `valuation_currency` or NULL +
  `INCOMPATIBLE_CURRENCY`.
- AC28: Price-paired fundamentals are eligible only if public before
  `price_session_close(price_asof_date)` — SEC acceptance timestamp when
  available, else conservative `available_date < price_asof_date`
  prior-session rule; timezone/session tests mandatory.

## 12. Implementation-level notes for task-spec derivation

- **P3.1 spec must pin**: provider choice + pinned provider version;
  table DDL (cache semantics + all §3.6.5/§3.6.6 stores); as-of query
  contract (`price_row_asof`); staleness + outage config keys;
  rate-limit/retry policy; coverage report shape; fake-provider test
  seam; **capital-event fetch/persistence contract incl. horizon V**;
  event classification method/version/evidence requirements;
  `event_lineage_id` matching algorithm + what corroborating evidence
  the pinned provider actually offers (R0 finding — window values are
  NOT frozen at architecture level); canonical serializers +
  golden-vector vectors for both hash payloads; production-qualified
  class whitelist + initial `reconstruction-policy-v1` values frozen
  from R0 calibration; the §3.6.8 R0 gate checklist incl. R0.5
  error-visibility adapter contract. `PriceSemantics` verification
  (empirical split-event check) applies only if a split-adjusted field
  is populated — it is not a P3.2 prerequisite.
- **P3.2 spec must pin**: `shares_outstanding` XBRL mapping +
  re-ingestion scope; the §4.0 price-session-anchored PIT contract
  (`instant_date ≤ price_asof_date` AND filing public before
  `price_session_close(price_asof_date)`, deterministic precedence);
  FLOW/STOCK TTM construction vs instant join; exact denominator column
  sources; the §5.2 missing-reason vocabulary; `ranking_results` column
  additions. **P3.2 R0 is a hard observation gate** — it must report:
  universe ticker count; tickers with PIT `shares_outstanding`; coverage
  %; coverage by SEC concept; coverage by filing type; missing-ticker
  sample/reasons; duplicate/amendment resolution counts. Materially poor
  coverage returns to architecture review — **never** silently substitute
  `diluted_shares`. **v0.5:** P3.2 is derived as spec **v7** — the
  approved v6 contract is not silently mutated; v7 explicitly adds:
  `close_basis` + `reconstruction_status` inputs/provenance and
  `RECONSTRUCTION_UNAVAILABLE` to the missing-reason vocabulary;
  reconstruction-lineage verification in the unblock checklist; the
  **security-class basis contract** (fact → ticker's traded class,
  multi-class/ADR aware, ambiguous → NULL + `MISSING_DENOMINATOR`) with
  R0 class-matching coverage reporting; the **currency-compatibility
  contract** (`price_currency` persistence, `valuation_currency`
  derivation from selected operands, `INCOMPATIBLE_CURRENCY` failure
  semantics); the **share-basis roll-forward** through CONFIRMED
  share-unit events in `(instant_date, price_asof_date]` on the
  canonical provider's event set, with `share_count_factor` validation
  beyond splits; **issuer-level market cap**
  semantics for multi-class/ADR issuers (aggregate or fail NULL); and
  **timestamp-level availability** for price-paired fundamentals
  (acceptance timestamp or prior-session rule, session tests); the
  **effective-dated ADR-ratio contract** (applicable to
  `price_asof_date`, publicly known by that session close, corrections
  invalidate dependent valuations); the **valuation-side invalidation
  contract** (any shared corporate-action dependency change triggers
  the affected market-cap-family closure, statuses/hashes never
  conflated with reconstruction); and the **frozen `market_cap`
  formula** — single-class product vs issuer-level `Σ(class_price ×
  class_shares)` on one valuation session (AC6/AC27 consistent).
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
| v0.5 | 2026-09-21 | Approved corporate-action reconstruction amendment integrated (proposal v11, review cycle closed — APPROVE): `close_basis`/`reconstruction_status` state matrix; bounded `(D,V]` factor reconstruction in-adapter; authoritative event classification + frozen class vocabulary; forensic factor representation + closed `factor_set_hash`/`reconstruction-policy-v1` payloads with golden vectors; immutable factor-set/policy stores + qualification history + `VALID` invariant; canonical active events + lifecycle tombstones + lineage-vs-hash identity separation; dependency-closure invalidation; `RECONSTRUCTION_UNAVAILABLE` missing reason; R0 expanded to stratified calibration/boundary/horizon/precision/error-visibility gate; ACs AC16–AC20 added; P3.2 derived as v7; external chatgpt-review cycle (10 rounds) closed — APPROVED: deterministic price-source selection, class/currency/PIT price-session anchoring, share roll-forward + share_count_factor provenance, issuer-level market cap (single vs Σ classes, one representation per economic class, effective-dated ADR ratio, component currencies), separate valuation-side invalidation, AC21–AC28 |
