# P3 Architecture Amendment Proposal v4 — Corporate-Action Reconstruction of Raw Close

**Version:** proposal v4 — FOR REVIEW (review-03 disposition; content carries v3's resolutions, verified item-by-item)
**Date:** 2026-09-20
**Status:** PROPOSAL — requires architecture-level approval before any spec or code change
**Prior:** v1 (`8bfaed7`, HOLD); v2 (`afb796c`, HOLD — 4 MUST-FIX + 3 smaller points); v3 (`9ea9e7e`, resubmission with all review-02 items resolved)
**Context:** P3.1 R0.3 FAILED 2026-09-17 — yfinance 1.7.0 `Close` is capital-normalized, not raw (`docs/Devin_20260917_P3_1_R0_blocker.md`, approved at review-7). P3.1 `BLOCKED / NOT IMPLEMENTED`; P3.2 transitively blocked.

---

## 1. Review-03 disposition — comment is byte-identical to review-02

`P3_CA_reconstruction_proposal03_comment.md` is **byte-identical**
(SHA256 `b18e75b1…`) to `P3_CA_reconstruction_proposal02_comment.md`.
It opens with "I've reviewed proposal v2" and references v2 section
numbers (§7 classification, §8.3 evidence hierarchy). It therefore
appears to be a resubmission of the review-02 verdict against the v2
text — not a new review of v3.

Every finding it contains was resolved in v3. This v4 re-verifies each
item against the current text and adds the traceability matrix below so
closure can be confirmed mechanically rather than re-litigated:

| Review-03 item (verbatim claim) | Where it is resolved in this document | Verification |
|---|---|---|
| MF1 — "after D" not precise; `>` vs `>=` must be calibrated; boundary cases + multi-event tickers required | §6 defines `reconstruction_factor(D) = Π E where E.ex_date > D` as a frozen formula; §3.2 proves `>` empirically for class A (AAPL ex-date row excludes its own 4.0 event — 129.04×1, not ×4=516.16 which never traded); §9.2 mandates per-class boundary proof at `ex−1`/`ex`/`ex+1` sessions and multi-event tickers | §3.2, §6, §9.2 |
| MF2 — no mechanism for how an event becomes A/B/C/D; forbid magnitude heuristics; unclassified → UNKNOWN → `RECONSTRUCTION_UNAVAILABLE`; class D needs independent classification evidence | §8 requires `classification_source`, `classification_method`, `classification_version`, `classification_evidence_ref`, `classification_status` per event; magnitude heuristics explicitly forbidden; no authoritative classification ⇒ `UNKNOWN`/E ⇒ `RECONSTRUCTION_UNAVAILABLE`; class D admissible only with independently evidenced classification | §7.2 (columns), §8 (rules) |
| MF3 — v2 §8.3 allowed corporate-action evidence *or* raw-close evidence, weakening §4's hard gate | §9.3 corrected: independent **raw-price observations** are the acceptance evidence for every supported class — including A/B; corporate-action evidence verifies event identity/class/factor semantics only, supplementary never substitute; the v2 "split calendar suffices for A/B" allowance is removed | §4.2 (hard gate), §9.3 |
| MF4 — `factor_set_hash` without immutable hashed data isn't forensic; corrections overwrite events; immutable audit should be required | §7.3 makes immutable lineage **required**: canonical upsertable `market_corporate_actions` + append-only `market_corporate_action_history` (option B) **and** every reconstruction audit row embeds the complete serialized factor-set snapshot its `factor_set_hash` covers (option C) — B+C combined; a corrected factor produces a new history row and a new hash, never an overwrite | §7.3, §7.4 |
| Smaller — scope of `RECONSTRUCTION_UNAVAILABLE` | §9.4: applies to the **dependent date range** (`price_date < E` under the `>` convention), not the entire ticker | §9.4 |
| Smaller — `factor_set_hash` canonical serialization | §7.4 freezes it: sort order `(ex_date, canonical_event_class, source_event_id)`, field set, ISO-8601 dates, decimal-string factors, `reconstruction_version` inside the hashed payload | §7.4 |
| Smaller — historical-value PIT vs provider-vintage reproducibility | §4.3 states the distinction explicitly: correctness of the reconstructed value (claimed, gated by §4.2) vs executability-at-D from then-available provider data (not claimed, not required) | §4.3 |

The reviewer's closing ruling ("Reopen YES; reconstruction APPROVED IN
PRINCIPLE; HOLD until MF1–MF4 incorporated") is the state this document
now stands on — all four are incorporated and verifiable above. No new
substantive content was added in v4 beyond this disposition section; the
contract text is unchanged from v3.

If the reviewer intended this comment *against v3* (i.e., believes the
fixes are insufficient despite §3.2/§6/§7/§8/§9), the specific gap
should be named — the matrix above shows each item has a concrete,
verifiable resolution site.

## 1a. What changed in v3 (review-02 resolutions — carried forward)

| Review item | Resolution |
|---|---|
| **MF1** — factor-date boundary not mathematically defined | §6: `ex_date > D` convention stated as a **frozen formula with an empirical boundary contract**; `>` proven for class A by direct evidence; per-class boundary proof required at R0 |
| **MF2** — `canonical_event_class` lacked authoritative classification | §8: classification requires `classification_source/method/version/evidence_ref/status` — magnitude heuristics forbidden; unclassified → `UNKNOWN`/E → `RECONSTRUCTION_UNAVAILABLE`; class D support requires independently evidenced classification |
| **MF3** — §8.3 weakened the §4 hard gate | §9.3 corrected: independent **raw-price observations** are the acceptance evidence for every supported class; corporate-action evidence verifies event identity/semantics only — supplementary, never a substitute |
| **MF4** — hash without immutable hashed data isn't forensic | §7: immutable factor-set preservation is **required** — canonical `market_corporate_actions` (upsertable) + immutable `market_corporate_action_history`, and each reconstruction audit row embeds the **complete serialized factor-set snapshot** its `factor_set_hash` covers |
| Smaller — unavailability scope undefined | §9.4: `RECONSTRUCTION_UNAVAILABLE` applies to the **dependent date range** (`price_date < E` under the `>` convention), not the whole ticker |
| Smaller — `factor_set_hash` serialization unspecified | §7: canonical serialization contract frozen (sort order, field set, ISO dates, decimal-string factors, `reconstruction_version` in hashed payload) |
| Smaller — PIT vs vintage reproducibility conflated | §4.3 states the distinction explicitly: historical-value PIT correctness is claimed; executability-at-D is not claimed and is not required |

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

### 3.2 Boundary convention — empirical proof for class A (MF1)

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

### 3.3 Class-D reconstruction error is real — calibration evidence

```text
GE pre-spin:  recon(2023-01-03) = 52.944 × 1.281 × 1.253 = 84.97
              documented tape close ≈ 85.66 → |rel error| ≈ 0.8%
```

Pseudo-factors are rounded in the provider stream — exactly why class-D
tolerances must be frozen from measured error distributions, not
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
emits: close = reconstructed raw, close_basis = RECONSTRUCTED_RAW
    ↓
MarketPriceStore → market_prices (canonical, upsertable)
```

Downstream code (valuation engine, P3.2) sees only `close` +
`close_basis` + provenance — it must not know provider normalization
quirks. A future provider with a native raw field sets
`close_basis = RAW` and skips reconstruction.

## 6. The reconstruction contract (MF1)

```text
close(D) = normalized_close(D) × reconstruction_factor(D)

reconstruction_factor(D) = Π { E.capital_adjustment_factor :
                               E.ex_date > D }

proven for class A (§3.2); per-class boundary proof required at R0 —
the convention is evidence-derived, not assumed. A provider version
that violates it fails qualification.
```

**R0 boundary cases required for every supported class:**

```text
D = ex_date − one trading session   (factor must apply)
D = ex_date                          (factor must NOT apply)
D = ex_date + one trading session   (factor must NOT apply)
+ multi-event tickers (factor products across stacked events)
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
normalized_close         DOUBLE -- provider series as emitted
reconstruction_factor    DOUBLE -- Π factors applied to this row
factor_event_count       INT
factor_set_hash          TEXT   -- canonical-serialization hash (§7.4)
reconstruction_version   TEXT
```

### 7.2 Canonical event layer — `market_corporate_actions` (upsertable)

```text
ticker, provider_symbol, ex_date,
capital_adjustment_factor    DOUBLE
provider_event_type          TEXT   -- provider field/value as emitted
canonical_event_class        TEXT   -- A|B|C|D|E|UNKNOWN (§8)
classification_source        TEXT   -- MF2 (§8)
classification_method        TEXT
classification_version       TEXT
classification_evidence_ref  TEXT
classification_status        TEXT   -- CONFIRMED | UNVERIFIED
source, source_version, retrieved_at, source_event_id
```

### 7.3 Immutable lineage — **required** (MF4)

```text
market_corporate_action_history   -- append-only; every event
                                   representation as retrieved,
                                   keyed with retrieval/version
                                   identity
market_price_reconstruction_history -- append-only; one row per
    reconstruction computation: ticker, price_date, provider,
    provider_version, normalized_close, reconstruction_factor,
    factor_event_count, factor_set_hash, reconstructed_close,
    retrieved_at, AND factor_set_snapshot — the complete canonical
    serialized factor set the hash covers
```

A `factor_set_hash` therefore always resolves to the exact event data
it hashed — corrections produce new history rows, never overwrite.

### 7.4 `factor_set_hash` canonical serialization

```text
events sorted by (ex_date, canonical_event_class, source_event_id);
canonical JSON: fixed key order, ISO-8601 dates, factors as decimal
strings (no float representation drift), provider + provider_version +
reconstruction_version included in the hashed payload.
Deterministic across implementations — two implementations hashing the
same event set MUST produce the same hash.
```

## 8. Authoritative event classification (MF2)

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

```text
No authoritative classification
    → canonical_event_class = UNKNOWN (treated as class E)
    → dependent rows: RECONSTRUCTION_UNAVAILABLE
```

The supported-class whitelist lives in config (proposal: A, B, D
initially — **D only where classification is independently evidenced**;
C only if observed; E never). A provider type field (e.g. a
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
cases (§6) and multi-event tickers — not random-N alone.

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

### 9.4 `RECONSTRUCTION_UNAVAILABLE` — scoped (smaller point 1)

```text
price_status += RECONSTRUCTION_UNAVAILABLE

Triggers: factor stream incomplete; unsupported/UNKNOWN event class;
ambiguous symbol history; failed independent verification; factor
provenance unavailable.

Scope: an event at ex_date E affects only rows whose reconstruction
factor includes E — under the > convention, price_date < E for that
event's window of influence. The state applies to the DEPENDENT DATE
RANGE of the affected events, not the ticker's whole history.

Semantics: a price exists but its raw basis cannot be established
safely — never collapsed into MISSING_PRICE.
```

### 9.5 Version pinning (unchanged)

`Close` basis and the provider capital-event stream are re-verified per
pinned provider version, incl. dividends-excluded proof.

## 10. Impact surface if approved

- **Architecture → v0.5:** provider-side reconstruction contract;
  corrected PIT justification (observability; executability-at-D
  explicitly not claimed); boundary convention + per-class proof;
  event classes + authoritative classification; canonical-cache
  preservation + required immutable lineage; calibration-gated
  tolerances.
- **P3.1 spec → v5:** `fetch_history` returns normalized close +
  capital-event stream; adapter-side reconstruction + classification;
  R0 = stratified calibration + boundary validation; `_ensure_schema`
  gains `market_corporate_actions`, `market_corporate_action_history`,
  `market_price_reconstruction_history`, and the §7.1 columns.
- **P3.2 spec (v6):** formula text unchanged; unblock checklist adds
  `close_basis` + lineage verification; currency contract untouched.
- **P3.3/P3.4:** untouched. **`methodology_version`:** `P1.0`.

## 11. Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| Missing/incorrect capital event | High | per-class raw-price equivalence gate; scoped `RECONSTRUCTION_UNAVAILABLE` |
| Rounded pseudo-factors (class D) | High | calibration measures actual error; tolerances frozen per class afterward |
| Unverifiable classification | Medium | MF2 mechanism; UNKNOWN → unavailable, never guessed |
| Provider retro-corrections | Medium | upsertable canonical + required immutable lineage preserves both truth and audit |
| Symbol/ticker changes | Medium | ambiguous history → `RECONSTRUCTION_UNAVAILABLE` |
| Delisted tickers | Known | unchanged `MISSING_PRICE` |

## 12. Reviewer rulings — applied

| # | Ruling | Status in v3 |
|---|--------|--------------|
| Reopen architecture | YES, conditionally | §2 |
| Canonical basis = reconstructed as-traded raw | Approved | §4.4 |
| Reconstruction inside provider adapter | Approved | §5 diagram (unchanged) |
| R0 stratified calibration | Approved | §9.2 + boundary cases |
| Two-layer persistence | Approved + **immutable lineage now required** | §7.3 |
| Universal 0.5% tolerance | Rejected | per-class tolerances after calibration |
| Ex-date boundary contract | Required | §6 — `>` proven for class A, per-class proof at R0 |
| Authoritative classification | Required | §8 |
| Raw-price evidence is the acceptance gate | Required | §9.3 |
| Immutable factor-set preservation | Required | §7.3 (B + C combined) |

**Remaining open items for the reviewer:**
- Class-D calibration sources for independent tape evidence
  (proposal: Nasdaq historical pages + contemporaneous press + filed
  distribution records on the calibration set).
- Whether `provider_event_type` on yfinance carries usable class
  semantics for the pinned version (likely it does not — then class D
  requires external classification evidence per event).

## 13. What this proposal is NOT

- Not permission to persist provider `Close` as `close` — the R0.3
  evidence stands; reconstruction evidence is required first.
- Not a spec change by itself — approval yields architecture v0.5,
  then P3.1 v5 through the normal cycle.
- Not a claim of superiority over a native raw provider — the
  contingency path; its factor stream doubles as the independent
  cross-check for any provider later chosen.
