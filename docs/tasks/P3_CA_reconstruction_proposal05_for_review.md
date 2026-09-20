# P3 Architecture Amendment Proposal v5 — Corporate-Action Reconstruction of Raw Close

**Version:** proposal v5 — FOR REVIEW (addresses review-04 comment: 4 MUST-FIX + 1 REQUIRED CLEANUP + 2 SHOULD-FIX)
**Date:** 2026-09-20
**Status:** PROPOSAL — requires architecture-level approval before any spec or code change
**Prior:** v1 (`8bfaed7`, HOLD); v2 (`afb796c`, HOLD); v3 (`9ea9e7e`, review-02 items resolved); v4 (`a478fb9`, review-03 disposition — review-03 was byte-identical to review-02; review-04 **confirmed prior MF1–MF4 CLOSED, do not re-litigate**)
**Context:** P3.1 R0.3 FAILED 2026-09-17 — yfinance 1.7.0 `Close` is capital-normalized, not raw (`docs/Devin_20260917_P3_1_R0_blocker.md`, approved at review-7). P3.1 `BLOCKED / NOT IMPLEMENTED`; P3.2 transitively blocked.

---

## 1. What changed in v5 (review-04 resolutions)

| Review item | Resolution |
|---|---|
| **MF1** — `Π {E.ex_date > D}` has no upper bound / normalization-vintage contract | §6: formula now `reconstruction_factor(D, V) = Π E.factor where D < E.ex_date ≤ V` with **`normalization_cutoff V`** defined as the provider's normalization horizon (for yfinance: latest emitted session at retrieval — normalization is to current basis); the capital-event fetch horizon MUST cover `(D_min, V]` and **MUST NOT be bounded by the requested price window's `end`**; `normalization_cutoff` persisted per row and inside the hashed factor-set payload; new R0 horizon test (price window ending before a known later split) |
| **MF2** — `DOUBLE` factor column conflicts with decimal-string forensic hashing | §7.2: three-way representation — `capital_adjustment_factor_raw TEXT` (provider-exact string), `capital_adjustment_factor_decimal DECIMAL(38,18)` (**authoritative**, sole hash input), `capital_adjustment_factor DOUBLE` (computational convenience only, never hashed); §7.4 freezes decimal canonicalization (`"4"`/`"4.0"`/`"4.000"` → `"4"`, no exponent, trailing-zero trim) |
| **MF3** — no factor-correction invalidation/reconstruction contract | §7.5 (new): hash-consistency invariant — no `RECONSTRUCTED_RAW`+`VALID` canonical row may reference a superseded factor set; on any accepted event/classification/version change → compute affected interval (`price_date < E.ex_date`) → re-reconstruct the complete range in staging → **atomic publish** (stage-then-publish; never a temporary mixture of old/new bases); rows failing revalidation flip to `reconstruction_status = UNAVAILABLE` in the same transaction |
| **MF4** — `A|B|C|D|E|UNKNOWN` enum never defined; E vs UNKNOWN ambiguous | §8: frozen semantic vocabulary `FORWARD_SPLIT | REVERSE_SPLIT | STOCK_DISTRIBUTION | SPINOFF_DISTRIBUTION | OTHER | UNKNOWN` with explicit semantics, per-class qualification status, and the OTHER-vs-UNKNOWN distinction (OTHER = authoritatively identified but unsupported; UNKNOWN = classification could not be authoritatively established) |
| **REQUIRED CLEANUP** — `price_status += RECONSTRUCTION_UNAVAILABLE` ambiguous | §9.4: orthogonal fields frozen — `price_status ∈ {OK, STALE, MISSING}` unchanged; `close_basis ∈ {RAW, RECONSTRUCTED_RAW}`; new `reconstruction_status ∈ {NOT_REQUIRED, VALID, UNAVAILABLE}`; `RECONSTRUCTION_UNAVAILABLE` added to the **P3.2 missing-reason vocabulary**, not `price_status` |
| **SF1** — per-row embedded factor snapshots are expensive | §7.3: adopted `market_factor_sets` — immutable hash-keyed snapshot store (`factor_set_hash` PK → canonical serialized snapshot + provider/version/cutoff); `market_price_reconstruction_history` references it by FK — same forensic guarantee, no duplication |
| **SF2** — don't imply class D is production-qualified | §8: class D (`SPINOFF_DISTRIBUTION`) = **framework support APPROVED, production qualification NOT YET** — requires evidenced classification + stratified raw-price calibration + reviewed frozen tolerance; initial production-eligible set is `FORWARD_SPLIT`/`REVERSE_SPLIT` pending R0 calibration |

Prior review-02/03 items (boundary proof, classification evidence,
raw-price acceptance gate, immutable lineage) remain **CLOSED** per
review-04's closure assessment — not re-opened here.

## 2. Context — why this proposal exists

Unchanged: no free provider cleanly satisfies 1,133 tickers × daily
cadence × ≥3.5y history × provably raw close (landscape in the blocker
report — Alpaca Basic best free candidate pending an API key; Massive
Starter $29/mo cheapest fully-qualified paid path). Reconstruction is a
**provider-specific decoding strategy**, not general methodology.

## 3. Empirical evidence (yfinance 1.7.0, verified 2026-09-17/20)

### 3.1 `Close` is normalized by the complete capital-event stream

```text
AAPL: 2020-08-31 → 4.0     ordinary split
NVDA: 2024-06-10 → 10.0    ordinary split
TSLA: 2022-08-25 → 3.0     ordinary split
GE:   2021-08-02 → 0.125   reverse split (1:8)
      2023-01-04 → 1.281   spin-off pseudo-factor (GEHC)
      2024-04-02 → 1.253   spin-off pseudo-factor (GEV)
      2019-02-26 → 1.04    distribution pseudo-factor (Wabtec)
```

`Close` is continuous through every event. Dividends do **not** enter
`Close` (TSLA `Close` ≡ `Adj Close`; AAPL diverges by dividend factor
only) — the normalization basis is exactly the provider's capital-event
(`Stock Splits`) factor stream. Version-specific; re-verified per
pinned version (§9.5).

### 3.2 Boundary convention — empirical proof for `FORWARD_SPLIT` (MF1)

```text
AAPL ex-date 2020-08-31, factor 4.0:
  D = 2020-08-28 (ex−1):  recon = 124.8075 × 4.0 = 499.23  == tape 499.23  ✓
  D = 2020-08-31 (ex):    recon = 129.04   × 1.0 = 129.04  == tape 129.04  ✓
                          (including its own event → 516.16, never traded ✗)
  D = 2020-09-01 (ex+1):  recon = 134.18   × 1.0 = 134.18  == tape 134.18  ✓
```

The ex-date row is already post-event → the convention is **strictly
greater-than**: `ex_date > D`. Proven for ordinary splits; §9.2
requires the same boundary proof per supported class and on
multi-event tickers.

### 3.3 `SPINOFF_DISTRIBUTION` reconstruction error is real — calibration evidence

```text
GE pre-spin:  recon(2023-01-03) = 52.944 × 1.281 × 1.253 = 84.97
              documented tape close ≈ 85.66 → |rel error| ≈ 0.8%
```

Pseudo-factors are rounded in the provider stream — exactly why
`SPINOFF_DISTRIBUTION` tolerances must be frozen from measured error distributions, not
guessed. GE 2023-01-04's reconstruction (56.0255 × 1.253 = 70.21) is
retained as a calibration-set case pending independent tape evidence.

## 4. Corrected definition and PIT justification (review-01 MF1 + review-02 smaller point 3)

### 4.1 What reconstruction is

> A deterministic **decoding** of a provider-transformed historical
> series back to the historical **as-traded tape close** — an
> independently observable datum.

It is **not** justified by claiming every capital factor is share-unit
metadata or that `price × shares` is basis-invariant under spin-off
factors — that reasoning holds only for true splits.

### 4.2 PIT correctness — observability, not invariance

```text
The raw close at date D was observable at D.

The later factor stream is used only to recover that already-
observable historical datum from the vendor's transformed
representation — a deterministic decode of representation, not the
incorporation of future economic information into the D-time metric.

Acceptance criterion (hard gate, not assumption):
    reconstructed_close(D) == independently observed raw_close(D)
    within the event-class tolerance frozen from R0 calibration (§9).
```

### 4.3 Historical-value PIT vs provider-vintage reproducibility

Two distinct properties, stated explicitly:

- **Claimed — historical-value PIT correctness:** the reconstructed
  value equals what was observable at D; the metric at D carries no
  post-D economic signal. This is what valuation correctness requires.
- **Not claimed — executability-at-D:** the reconstruction algorithm
  uses a factor stream fetched later than D; it could not have run at
  D from then-available provider data. This is a **reproducibility**
  property, not leakage — the decode target is the historical
  observable, and the factor stream's content is mechanical
  corporate-action data, not price/fundamental information.

### 4.4 As-traded basis consequence (ruling 2)

For a date before a spin-off, the reconstructed close includes the
value later distributed — matching filed `shares_outstanding` at D and
yielding the as-reported market cap of the pre-spin entity: the
approved P3.2 contract `market_cap = raw_close_asof ×
shares_outstanding_asof`, unchanged.

## 5. Where reconstruction lives (reviewer ruling 3)

```text
YFinance API
    ↓
YFinance adapter (fetch_history: normalized close + capital-event stream)
    ↓
yfinance-specific reconstruction + event-class validation
    ↓
emits: close = reconstructed raw, close_basis = RECONSTRUCTED_RAW,
       reconstruction_status = VALID | UNAVAILABLE
    ↓
MarketPriceStore → market_prices (canonical, upsertable)
```

Downstream code (valuation engine, P3.2) sees only `close` +
`close_basis` + provenance — it must not know provider normalization
quirks. A future provider with a native raw field sets
`close_basis = RAW` and skips reconstruction.

## 6. The reconstruction contract (review-02 MF1 + review-04 MF1)

```text
close(D) = normalized_close(D) × reconstruction_factor(D, V)

reconstruction_factor(D, V) =
    Π { E.capital_adjustment_factor : D < E.ex_date <= V }
```

Two bounds, both frozen:

**Lower bound `ex_date > D`** — proven for class `FORWARD_SPLIT`
(§3.2); per-class boundary proof required at R0 — the convention is
evidence-derived, not assumed. A provider version that violates it
fails qualification.

**Upper bound `normalization_cutoff V`** (review-04 MF1) — the horizon
through which the provider's emitted `normalized_close` incorporates
capital-event adjustments:

```text
For yfinance: normalization is to the provider's CURRENT basis —
V = the last session for which the provider has emitted data at
retrieval time. R0 must establish V empirically per provider/version;
it is recorded on every reconstruction row and inside the hashed
factor-set payload (§7.1, §7.4).

The capital-event fetch horizon MUST cover (D_min, V] — it MUST NOT
be bounded by the requested price window's `end`. A bounded
historical fetch (e.g. end=2019-12-31) can still be normalized by
corporate actions occurring after that end (e.g. a 2020 split);
truncating the event stream at `end` would silently reconstruct
wrong raw prices.
```

`V` is what makes two correct implementations agree: same
`(ticker, D, V, provider, provider_version, reconstruction_version)`
MUST yield the same `reconstruction_factor`.

**R0 boundary cases required for every supported class:**

```text
D = ex_date − one trading session   (factor must apply)
D = ex_date                          (factor must NOT apply)
D = ex_date + one trading session   (factor must NOT apply)
+ multi-event tickers (factor products across stacked events)
+ horizon case: price window ends BEFORE a known later event
  (e.g. AAPL fetch ending 2020-08-28 while the 2020-08-31 split
  exists in the event stream) — reconstructed closes MUST include
  the later factor (124.8075 × 4.0 ≈ tape 499.23), proving the
  event stream was fetched to V, not to the price `end`
```

Each boundary case is verified against independently observed tape
prices — the equivalence gate of §4.2, not step-ratio arithmetic.

## 7. Persistence model (review-01 MF2/MF3 + review-02 MF4)

### 7.1 Canonical layer — `market_prices` (upsertable, unchanged identity)

Identity `(ticker, price_date, source)` unchanged; provider
corrections revalidate and upsert canonical rows — a known-wrong
reconstruction is never preserved merely because previously retrieved.

Per-row reconstruction columns:

```text
close_basis              TEXT   -- RAW | RECONSTRUCTED_RAW
reconstruction_status    TEXT   -- NOT_REQUIRED | VALID | UNAVAILABLE (§9.4)
normalized_close         DOUBLE -- provider series as emitted
reconstruction_factor    DOUBLE -- Π factors applied to this row
factor_event_count       INT
normalization_cutoff     DATE   -- V used for this row (§6)
factor_set_hash          TEXT   -- canonical-serialization hash (§7.4);
                                  FK → market_factor_sets (§7.3)
reconstruction_version   TEXT
```

### 7.2 Canonical event layer — `market_corporate_actions` (upsertable)

```text
ticker, provider_symbol, ex_date,
capital_adjustment_factor_raw     TEXT           -- provider-exact
                                                 -- representation,
                                                 -- e.g. "4.0", "1.281"
capital_adjustment_factor_decimal DECIMAL(38,18) -- AUTHORITATIVE numeric;
                                                 -- sole hash input (§7.4)
capital_adjustment_factor         DOUBLE         -- computational
                                                 -- convenience ONLY;
                                                 -- never hashed, never
                                                 -- the forensic source
provider_event_type          TEXT   -- provider field/value as emitted
canonical_event_class        TEXT   -- frozen vocabulary (§8)
classification_source        TEXT   -- MF2 (§8)
classification_method        TEXT
classification_version       TEXT
classification_evidence_ref  TEXT
classification_status        TEXT   -- CONFIRMED | UNVERIFIED
source, source_version, retrieved_at, source_event_id
```

Binary floating point is never the forensic source of truth: `_raw`
preserves the provider's exact emitted text; `_decimal` is the
authoritative parsed value that feeds canonical serialization and
reconstruction arithmetic; ingestion fails if `_raw` does not parse to
`_decimal` exactly.

### 7.3 Immutable lineage — **required** (MF4 + review-04 SF1)

```text
market_corporate_action_history   -- append-only; every event
                                   representation as retrieved,
                                   keyed with retrieval/version
                                   identity
market_factor_sets                -- IMMUTABLE, hash-keyed snapshot
    factor_set_hash          PK   -- store (review-04 SF1):
    canonical_serialized_snapshot TEXT   one row per distinct factor
    provider                        set — not duplicated per
    provider_version                daily reconstruction row
    reconstruction_version
    normalization_cutoff
    retrieved_at
market_price_reconstruction_history -- append-only; one row per
    reconstruction computation: ticker, price_date, provider,
    provider_version, normalized_close, reconstruction_factor,
    factor_event_count, normalization_cutoff, factor_set_hash
    (FK → market_factor_sets), reconstructed_close, retrieved_at
```

A `factor_set_hash` therefore always resolves to the exact event data
it hashed — via `market_factor_sets`, whose rows are insert-only
(different event set ⇒ different hash ⇒ new row). Corrections produce
new history rows and new snapshot rows, never overwrites. The
`factor_vintage_id` of review-04 MF1 is `factor_set_hash` itself: the
snapshot payload includes `normalization_cutoff` (§7.4), so vintage is
unambiguously derivable.

### 7.4 `factor_set_hash` canonical serialization

```text
events sorted by (ex_date, canonical_event_class, source_event_id);
canonical JSON: fixed key order, ISO-8601 dates, provider +
provider_version + reconstruction_version + normalization_cutoff
included in the hashed payload.

factor representation: canonical DECIMAL STRING derived from
capital_adjustment_factor_decimal — never the DOUBLE column.
Canonicalization (frozen):
    - leading zeros stripped, one '0' kept as integer part
    - trailing fractional zeros stripped; bare '.' dropped
    - no scientific/exponent notation; '-' only when negative
    => "4" / "4.0" / "4.000" all canonicalize to "4";
       "0.125" → "0.125"; "1.281" → "1.281"

Deterministic across implementations — two implementations hashing the
same event set MUST produce the same hash.
```

### 7.5 Factor-correction invalidation contract (review-04 MF3)

A correction to an event does not affect only the event row — under
the §6 formula it invalidates every reconstructed price whose factor
set includes that event.

**Hash-consistency invariant (checked, not assumed):**

```text
For every market_prices row where
    close_basis = RECONSTRUCTED_RAW
    AND reconstruction_status = VALID:

stored factor_set_hash
    MUST equal
the factor_set_hash produced by the currently accepted canonical
factor set for (ticker, price_date, provider, normalization_cutoff,
reconstruction_version).
```

**On any accepted change** — event factor, ex_date, classification,
provider normalization semantics, or `reconstruction_version`:

```text
1. affected interval = { price_date : E ∈ factor_set(price_date, V) }
   — under the > convention, price_date < E.ex_date for a changed
   event E (bounded by V)
2. re-reconstruct the COMPLETE affected (ticker, interval) range in
   staging, re-running the §9 evidence checks
3. publish atomically: the corrected canonical rows land in ONE
   transaction — consumers never observe a mixture of old/new factor
   bases
4. rows in the affected range that fail revalidation are published as
   reconstruction_status = UNAVAILABLE in that same transaction —
   never left VALID while referencing a superseded factor_set_hash
```

No canonical row may remain `RECONSTRUCTED_RAW`/`VALID` while
referring to a superseded factor set. The immutable history tables
(§7.3) retain both vintages; canonical tables converge to the corrected
truth. This rule is architectural, not an implementation note.

## 8. Authoritative event classification (MF2) + frozen vocabulary (review-04 MF4/SF2)

`canonical_event_class` is never derived from factor magnitude
("integer = split", "1.x = distribution" — forbidden heuristics). Every
event requires:

```text
classification_source         — the authority used (e.g. SEC filing,
                                exchange notice, provider type field)
classification_method         — deterministic procedure name
classification_version        — procedure version
classification_evidence_ref   — pointer to the evidence artifact
classification_status         — CONFIRMED | UNVERIFIED
```

**Frozen event-class vocabulary** (semantic names; letter aliases only
for traceability to earlier drafts):

| `canonical_event_class` | Semantics | Qualification status |
|---|---|---|
| `FORWARD_SPLIT` (was A) | ordinary forward split; factor = new-shares-per-old-share, > 1 | production-eligible **after R0 calibration** |
| `REVERSE_SPLIT` (was B) | reverse split; factor < 1 | production-eligible **after R0 calibration** |
| `STOCK_DISTRIBUTION` (was C) | stock dividend / share-distribution event altering share count | framework only — qualified only if observed and separately calibrated |
| `SPINOFF_DISTRIBUTION` (was D) | spin-off / capital-distribution pseudo-factor (GE 1.281/1.253/1.04) | **framework support APPROVED; production qualification NOT YET** — requires evidenced classification + stratified raw-price calibration + reviewed frozen class tolerance |
| `OTHER` (was E) | event **authoritatively identified** but of a type with no approved decoding semantics | never supported → dependent rows `UNAVAILABLE` |
| `UNKNOWN` | classification **could not be authoritatively established** | never supported → dependent rows `UNAVAILABLE` |

`OTHER` and `UNKNOWN` are deliberately distinct forensic states:
`OTHER` = "we know what this event is and do not support decoding it";
`UNKNOWN` = "we cannot establish what this event is." Both fail safe
identically for consumers but carry different remediation signals.

```text
No authoritative classification
    → canonical_event_class = UNKNOWN
    → dependent rows: reconstruction_status = UNAVAILABLE
```

The supported-class whitelist lives in config — initial
production-eligible set: `FORWARD_SPLIT`, `REVERSE_SPLIT`.
`SPINOFF_DISTRIBUTION` enters the production-eligible set only when its
classification evidence, stratified calibration, and frozen tolerance
are all in place (§9.2). A provider type field (e.g. a
`provider_event_type` distinguishing split vs distribution) counts as a
classification source only if its semantics are documented for the
pinned version — otherwise it is UNVERIFIED.

## 9. Validation contract (MF3/MF4)

### 9.1 No universal step oracle (unchanged)

Acceptance is reconstruction equivalence to independently observed raw
prices, stratified by event class — never an idealized step ratio.
Split-ratio sanity remains a diagnostic only.

### 9.2 Stratified R0 calibration (unchanged core + boundary cases)

```text
R0 builds a stratified validation set covering EVERY event class
present in the universe's factor streams — including ex-date boundary
cases, the horizon case (price `end` before a known later event), and
multi-event tickers (all §6) — not random-N alone.

Per class report: event count tested; absolute/relative/max/p95
reconstruction error; independent raw-close evidence source.

Tolerances frozen per event class ONLY after review of this evidence.
```

### 9.3 Evidence hierarchy — corrected (MF3)

```text
To approve a reconstruction class:
    independent RAW-PRICE observations on the stratified calibration
    set are REQUIRED — they prove the decoding end-to-end.

Corporate-action evidence (split calendars, 8-Ks, exchange notices):
    verifies event IDENTITY, CLASS, and FACTOR SEMANTICS —
    supplementary to, never a substitute for, raw-price equivalence.
```

A split calendar establishes "AAPL had a 4:1 split"; it does not
establish that `1.281`-style decoding reproduces the tape close. Class
approval therefore always includes independent tape observations on
that class.

### 9.4 Reconstruction unavailability — orthogonal status fields (review-04 REQUIRED CLEANUP)

`price_status +=` is removed — the P3.1 `price_status` vocabulary is
**unchanged**. Three orthogonal fields carry the state:

```text
price_status           OK | STALE | MISSING
    -- unchanged P3.1 availability contract

close_basis            RAW | RECONSTRUCTED_RAW
    -- how the close was obtained

reconstruction_status  NOT_REQUIRED | VALID | UNAVAILABLE
    -- NOT_REQUIRED: close_basis = RAW (no decoding needed)
    -- VALID:        reconstructed and verified
    -- UNAVAILABLE:  a price exists but its raw basis cannot be
                     established safely — never collapsed into
                     price_status = MISSING
```

`UNAVAILABLE` triggers: factor stream incomplete for `(D_min, V]`;
`OTHER`/`UNKNOWN` event class in the dependent range; ambiguous symbol
history; failed independent verification; factor provenance
unavailable; superseded factor set pending revalidation (§7.5).

Scope (unchanged from v3): an event at ex_date E affects only rows
whose reconstruction factor includes E — under the `>` convention,
`price_date < E.ex_date`. The state applies to the **dependent date
range** of the affected events, not the ticker's whole history.

P3.2 impact: `RECONSTRUCTION_UNAVAILABLE` is added to the P3.2
valuation **missing-reason vocabulary** (the per-metric reason enum) —
a row whose price exists but whose raw basis is unverifiable yields
NULL metrics with `RECONSTRUCTION_UNAVAILABLE`, not `MISSING_PRICE`
and not a `price_status` overload.

### 9.5 Version pinning (unchanged)

`Close` basis and the provider capital-event stream are re-verified per
pinned provider version, incl. dividends-excluded proof.

## 10. Impact surface if approved

- **Architecture → v0.5:** provider-side reconstruction contract;
  corrected PIT justification (observability; executability-at-D
  explicitly not claimed); bounded reconstruction factor `(D, V]` with
  persisted `normalization_cutoff`; frozen semantic event-class
  vocabulary + authoritative classification; forensic factor
  representation (raw/decimal/double) + canonical hash serialization;
  correction-invalidation contract with atomic re-publication;
  canonical-cache preservation + required immutable lineage;
  calibration-gated tolerances; orthogonal
  `price_status`/`close_basis`/`reconstruction_status`.
- **P3.1 spec → v5:** `fetch_history` returns normalized close +
  capital-event stream **fetched to the normalization horizon V, not
  the price window's `end`**; adapter-side reconstruction +
  classification; R0 = stratified calibration + boundary validation +
  horizon test; `_ensure_schema` gains `market_corporate_actions`,
  `market_corporate_action_history`, `market_factor_sets`,
  `market_price_reconstruction_history`, and the §7.1 columns.
- **P3.2 spec (v6):** formula text unchanged; unblock checklist adds
  `close_basis` + `reconstruction_status` + lineage verification;
  missing-reason vocabulary gains `RECONSTRUCTION_UNAVAILABLE`;
  currency contract untouched.
- **P3.3/P3.4:** untouched. **`methodology_version`:** `P1.0`.

## 11. Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| Missing/incorrect capital event | High | per-class raw-price equivalence gate; scoped `RECONSTRUCTION_UNAVAILABLE` |
| Rounded pseudo-factors (`SPINOFF_DISTRIBUTION`) | High | calibration measures actual error; tolerances frozen per class afterward |
| Unverifiable classification | Medium | MF2 mechanism; UNKNOWN → unavailable, never guessed |
| Provider retro-corrections | Medium | §7.5 invalidation contract: hash-consistency invariant + staged atomic re-publication of the complete affected range; immutable lineage preserves both vintages |
| Event-stream horizon truncation | High | §6: event fetch covers `(D_min, V]`, never the price `end`; R0 horizon test proves post-`end` factors are included |
| Symbol/ticker changes | Medium | ambiguous history → `RECONSTRUCTION_UNAVAILABLE` |
| Delisted tickers | Known | unchanged `MISSING_PRICE` |

## 12. Reviewer rulings — applied

| # | Ruling | Status in v5 |
|---|--------|--------------|
| Reopen architecture | YES, conditionally | §2 |
| Canonical basis = reconstructed as-traded raw | Approved | §4.4 |
| Reconstruction inside provider adapter | Approved | §5 diagram |
| R0 stratified calibration | Approved | §9.2 + boundary + horizon cases |
| Two-layer persistence | Approved + **immutable lineage required** | §7.3 |
| Universal 0.5% tolerance | Rejected | per-class tolerances after calibration |
| Ex-date boundary contract | Required — CLOSED at review-04 | §6 — `>` proven for `FORWARD_SPLIT`, per-class proof at R0 |
| Authoritative classification | Required — CLOSED at review-04 | §8 |
| Raw-price evidence is the acceptance gate | Required — CLOSED at review-04 | §9.3 |
| Immutable factor-set preservation | Required — CLOSED at review-04 | §7.3 (canonical history + `market_factor_sets`) |
| Normalization horizon `V` | Required at review-04 | §6 — `reconstruction_factor(D,V)`, event horizon ≠ price `end`, R0 horizon test |
| Forensic factor representation | Required at review-04 | §7.2 raw/decimal/double; §7.4 decimal canonicalization |
| Correction-invalidation contract | Required at review-04 | §7.5 hash-consistency invariant + atomic range re-publication |
| Frozen event-class vocabulary | Required at review-04 | §8 semantic enum + OTHER/UNKNOWN distinction |
| Orthogonal status fields | Required cleanup | §9.4 — `price_status`/`close_basis`/`reconstruction_status`; P3.2 missing-reason extension |
| Class-D production qualification | Pending R0 calibration | §8 — framework approved, production gated |

**Remaining open items for the reviewer:**
- Class-D (`SPINOFF_DISTRIBUTION`) calibration sources for independent
  tape evidence (proposal: Nasdaq historical pages + contemporaneous
  press + filed distribution records on the calibration set).
- Whether `provider_event_type` on yfinance carries usable class
  semantics for the pinned version (likely it does not — then
  `SPINOFF_DISTRIBUTION` requires external classification evidence per
  event).
- R0 must empirically establish `normalization_cutoff V` semantics for
  the pinned provider version (§6).

## 13. What this proposal is NOT

- Not permission to persist provider `Close` as `close` — the R0.3
  evidence stands; reconstruction evidence is required first.
- Not a spec change by itself — approval yields architecture v0.5,
  then P3.1 v5 through the normal cycle.
- Not a claim of superiority over a native raw provider — the
  contingency path; its factor stream doubles as the independent
  cross-check for any provider later chosen.
