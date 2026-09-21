# P3 Architecture Amendment Proposal v11 — Corporate-Action Reconstruction of Raw Close

**Version:** proposal v11 — APPROVED AMENDMENT TEXT (review-10 verdict: APPROVE WITH REQUIRED CLEANUPS — all 3 cleanups + 3 SHOULD-FIX applied exactly; no further proposal-review round required)
**Date:** 2026-09-21
**Status:** APPROVED ARCHITECTURE AMENDMENT — pending integration into canonical `P3_ARCHITECTURE_SPEC.md` v0.5; this approval does NOT authorize P3.1/P3.2 implementation (they require their own revised specs — P3.1 v5, P3.2 v7 — and gates)
**Prior:** v1 (`8bfaed7`, HOLD); v2 (`afb796c`, HOLD); v3 (`9ea9e7e`); v4 (`a478fb9`); v5 (`de4090a`); v6 (`bb28def`); v7 (`968c183`); v8 (`c58292c`); v9 (`3e81dff`); v10 (`53870e0`, APPROVE WITH REQUIRED CLEANUPS); review-10 **confirmed all review-09 items CLOSED**
**Context:** P3.1 R0.3 FAILED 2026-09-17 — yfinance 1.7.0 `Close` is capital-normalized, not raw (`docs/Devin_20260917_P3_1_R0_blocker.md`, approved at review-7). P3.1 `BLOCKED / NOT IMPLEMENTED`; P3.2 transitively blocked.

---

## 1. What changed in v11 (review-10 required cleanups + should-fix applied)

Review-10 verdict: **APPROVE WITH REQUIRED CLEANUPS** — no MUST-FIX;
all three cleanups applied exactly per the reviewer's contract.

| Review item | Resolution |
|---|---|
| **CLEANUP 1** — close the qualification relation + immutable-store invariants | §7.3: `market_factor_sets`/`market_reconstruction_policies` frozen as INSERT-ONLY with `created_at` = first insertion (byte-for-byte payload equality on re-encounter; retrieval timestamps live in history, never update the snapshot row); `reconstruction_qualification_history` fully frozen — PK `(factor_set_hash, reconstruction_policy_hash)`, `validation_result CHECK IN ('PASS','FAIL')`, `validation_evidence_ref NOT NULL`, INSERT-ONLY; §7.6 invariant extended: `VALID` requires a matching qualification row with `PASS`; `market_prices` hash columns are FKs to both immutable stores |
| **CLEANUP 2** — policy example must be fully concrete canonical JSON | §7.6: ellipsis/type-union illustration replaced by a complete valid canonical JSON object (both class entries, compact one-line canonical bytes); inner class-object key order frozen: `tolerance_abs, tolerance_rel, calibration_version, boundary_rule`; golden-vector test asserts exact UTF-8 bytes + exact digest |
| **CLEANUP 3** — governed versioning of downstream specs | §10: frozen post-approval sequence — canonical architecture v0.5 → P3.1 v5 → **P3.2 v7** (v6 contract is not silently mutated); implementation blocked until revised specs + gates pass |
| **SF1** — preserve the R0.5 provider-error gate | §9.5 + §10: reconstruction resolves the raw-close basis failure only; provider error/no-data differentiation (deprecated `raise_errors`, global `hide_exceptions`) still requires the reviewed adapter contract at P3.1 v5 |
| **SF2** — policy version scope | §7.6: policy payload carries `provider`/`provider_version`/`reconstruction_version` scope fields; a policy may validate only factor sets matching its scope — never reused across provider/version merely because tolerances match |
| **SF3** — state files with actual hashes | `PROJECT_STATUS.md`/`CHATGPT_REVIEW_CONTEXT.md` record v10 = `53870e0` and v11 approval state |

## 1a. What changed in v10 (review-09 resolutions — carried forward)

| Review item | Resolution |
|---|---|
| **MF1** — `market_factor_sets` (PK `factor_set_hash`, immutable) cannot also store policy identity — a policy change with unchanged factor set would force overwriting an immutable row | §7.3: `market_factor_sets` is **policy-independent** again — policy columns removed; new immutable `market_reconstruction_policies` (`reconstruction_policy_hash` PK → version + canonical serialized policy); `market_prices`/`market_price_reconstruction_history` reference **both** hashes; `reconstruction_qualification_history` (factor_set_hash × policy_hash → validation_result, validated_at) records which factor set was admitted under which policy |
| **MF2** — `reconstruction_policy_hash` payload only "at minimum" — not deterministic | §7.6: closed `reconstruction-policy-v1` schema frozen — exact field set, envelope key order, lexicographically sorted `qualified_classes` + `classes` map keys, canonical decimal strings, `null`/`[]`/`{}` encodings, UTF-8 compact JSON, SHA-256 lowercase hex; golden-vector test required in P3.1 |
| **REQUIRED CLEANUP** — §7.5 general rule still says only "factor_set_hash semantics" | §7.5: general rule broadened — "any dependency participating in **factor-set/reconstruction semantics OR reconstruction-validity policy**" triggers dependency-closure revalidation |
| **SF** — reconstruction fields undefined for native RAW rows | §7.1: frozen NULL semantics — `RAW`/`NOT_REQUIRED` ⇒ `normalized_close`, `reconstruction_factor`, `factor_event_count`, `normalization_cutoff`, `factor_set_hash`, `reconstruction_version`, `reconstruction_policy_version`, `reconstruction_policy_hash` all **NULL** (not applicable — never fabricated) |

Prior review-08 items (policy-consistency invariant, policy-change
closure scopes, lifecycle tombstones) and all earlier items remain
**CLOSED** per review-09 — not re-opened here.

## 1b. What changed in v9 (review-08 resolutions — carried forward)

| Review item | Resolution |
|---|---|
| **MF** — `VALID` status depends on validation policy (qualified whitelist, per-class tolerances, eligibility rules) that isn't versioned — a policy change could leave stale rows `VALID` | §7.6 (new, option A): **`reconstruction_policy_version` + `reconstruction_policy_hash`** covering the production-qualified class whitelist, per-class tolerances, class qualification/calibration versions, eligibility rules, and boundary convention — persisted on `market_prices` rows, `market_price_reconstruction_history`, and `market_factor_sets` — **policy storage moved to `market_reconstruction_policies` at review-09 MF1**; §7.5 invariant extended: `VALID` requires stored `factor_set_hash` AND stored policy hash to match current; policy changes trigger dependency-closure revalidation with frozen scopes (tolerance change → rows dependent on that class; class dequalified → `UNAVAILABLE`; class newly qualified → rows eligible) |
| **REQUIRED CLEANUP** — supersession leaves no explicit immutable tombstone | §7.3: `market_corporate_action_history` gains `history_action ∈ {OBSERVED, UPDATED, SUPERSEDED, REMOVED}` + `event_lineage_id` + `reason`/`matching_outcome` — an audit can now distinguish "provider stopped reporting" from "we stopped fetching" from "replaced after correspondence analysis" |

Prior review-07 items (lineage stability contract, candidate-only
matching, active-event lifecycle) and all earlier items remain
**CLOSED** per review-08 — not re-opened here.

## 1c. What changed in v8 (review-07 resolutions — carried forward)

| Review item | Resolution |
|---|---|
| **MF1** — lineage invariant contradicts the beyond-window removal/addition path | §7.2: lineage invariant **weakened** — `event_lineage_id` is stable across corrections only where the adapter can **deterministically establish** the new representation is the same economic event; otherwise supersession + new lineage + §7.5 dependency-union revalidation; "INCLUDING corrections larger than the matching window" removed |
| **MF2** — date-window proximity can merge two genuine nearby corporate actions | §7.2: window demoted to **candidate generation only** — never sufficient proof of identity; a match requires deterministic corroborating evidence distinguishing "correction of this event" from "new nearby event"; no unique correspondence ⇒ no merge, dependent range → `UNAVAILABLE`; the `±10` proposal **removed** — P3.1 R0 determines what corroborating evidence yfinance provides and whether any window is useful |
| **REQUIRED CLEANUP** — supersession/removal lifecycle undefined | §7.2: `market_corporate_actions` contains **only current active canonical events**; superseded/removed events are deleted from canonical and retained permanently in `market_corporate_action_history` — stale and replacement events never coexist as active factor-set inputs |

Prior review-06 items (lineage-vs-hash separation, `UNVERIFIED`
eligibility, native-RAW `normalized_close` matrix) and all earlier
items remain **CLOSED** per review-07 — not re-opened here.

## 1d. What changed in v7 (review-06 resolutions — carried forward)

| Review item | Resolution |
|---|---|
| **MF1** — stable lineage identity contradicts deterministic `factor_set_hash` (ingestion-order-dependent `first_observed_ex_date`/`ord` inside a cross-implementation hash) | §7.2/§7.4: **lineage identity and snapshot/hash identity are now separate concepts** — `event_lineage_id` is a persisted surrogate (PK component, tracks an event through corrections, may be ingestion-history dependent); `factor_set_hash` no longer contains any lineage identifier — it hashes only **deterministic current event semantics** (`ex_date`, `canonical_event_class`, canonical decimal factor, `classification_status`, `classification_version`, `dup_ord` for true duplicates), so the hash is reproducible from the snapshot alone; yfinance matching-window algorithm pinned for P3.1 spec freeze |
| **MF2** — `UNVERIFIED` classification's reconstruction eligibility undefined | §8: frozen eligibility rule — an event may participate in a `VALID` factor set only when `classification_status = CONFIRMED` **and** class ∈ production-qualified whitelist **and** that class passed its R0 calibration/tolerance gate **and** factor provenance complete; any `UNVERIFIED` participating event ⇒ dependent rows `UNAVAILABLE` regardless of tentative class label; invariants frozen: `UNKNOWN` ⇒ `UNVERIFIED`; `OTHER` ⇒ `CONFIRMED` (known but unsupported) |
| **REQUIRED CLEANUP** — `normalized_close` wrongly mandatory for native-RAW providers | §7.1 state matrix corrected: `RAW`/`NOT_REQUIRED` → `normalized_close` **optional (NULL allowed)**; `RECONSTRUCTED_RAW`/`VALID` → required; `RECONSTRUCTED_RAW`/`UNAVAILABLE` → required only if a provider-transformed price exists |

Prior review-05 items (canonical event identity, closed hash schema,
dependency-closure invalidation, canonical state matrix, DECIMAL
sufficiency at R0) and all earlier items remain **CLOSED** per
review-06 — not re-opened here.

## 1e. What changed in v6 (review-05 resolutions — carried forward)

| Review item | Resolution |
|---|---|
| **MF1** — `market_corporate_actions` has no canonical event identity / upsert key | §7.2: canonical event identity contract *(refined in v7 — lineage vs snapshot identity separated; see §1)* |
| **MF2** — `factor_set_hash` lacks exact hashed field set + NULL encoding | §7.4: complete payload schema enumerated and closed *(refined in v7 — lineage id removed from the hashed event fields; see §1)* |
| **MF3** — invalidation scope incomplete for non-factor changes | §7.5 generalized to a **dependency-closure rule**: any change to a dependency participating in `factor_set_hash` semantics → recompute expected hash for the complete closure → stage → validate → atomic publish. Per-change scopes frozen: ex_date move → **union** of old+new dependent sets; classification transitions both directions; provider-semantics/`reconstruction_version` change → all reconstructed rows in the affected `(provider, reconstruction_version)` scope unless a narrower scope is explicitly proven |
| **MF4** — no canonical `close`/`close_basis`/`reconstruction_status` state matrix | §7.1: state matrix frozen — `RAW`/`NOT_REQUIRED` → `close` non-NULL; `RECONSTRUCTED_RAW`/`VALID` → `close` non-NULL; `RECONSTRUCTED_RAW`/`UNAVAILABLE` → **`close = NULL`** (`normalized_close` may remain); all other combinations are invariant failures — an unverified reconstruction can never be consumed as a valuation close |
| **SF** — prove `DECIMAL(38,18)` sufficiency at R0 | §9.2: R0 reports max integer/fractional digits observed and count of factors not exactly representable — expected zero; on failure, enlarge the canonical representation, never round |

Prior review-04 items (normalization horizon `V`, forensic decimal
representation, correction invalidation, semantic event classes,
orthogonal status fields, `market_factor_sets`, class-D gating) and all
earlier items remain **CLOSED** per review-05 — not re-opened here.

## 1f. What changed in v5 (review-04 resolutions — carried forward)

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
review-04's and review-05's closure assessments — not re-opened here.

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
reconstruction_policy_version  TEXT  -- validity-policy identity (§7.6)
reconstruction_policy_hash     TEXT  -- hash of the serialized policy
                                      set (§7.6)
```

**Canonical state matrix — frozen (review-05 MF4):**

| `close_basis` | `reconstruction_status` | `close` | `normalized_close` |
|---|---|---|---|
| `RAW` | `NOT_REQUIRED` | non-NULL provider raw close | **optional — NULL allowed** (a native-raw provider may have no transformed series; it is reconstruction provenance, not a universal field) |
| `RECONSTRUCTED_RAW` | `VALID` | non-NULL verified reconstructed close | non-NULL |
| `RECONSTRUCTED_RAW` | `UNAVAILABLE` | **NULL** | required if a provider-transformed price exists |

Every other combination is an **invariant failure** — including
`RAW`+`VALID`, `RAW`+`UNAVAILABLE`, `RECONSTRUCTED_RAW`+`NOT_REQUIRED`,
and any NULL `close_basis`/`reconstruction_status` on a persisted row.

Rationale: `RECONSTRUCTED_RAW` + `UNAVAILABLE` ⇒ `close = NULL` — a
downstream consumer that forgets to check `reconstruction_status` can
never accidentally consume a known-unverified value as a raw close.
`normalized_close` may stay populated for forensics; it is never the
valuation close.

**Not-applicable semantics — frozen (review-09 SF):** on a
`RAW`/`NOT_REQUIRED` row every reconstruction-specific field is NULL —
`normalized_close`, `reconstruction_factor`, `factor_event_count`,
`normalization_cutoff`, `factor_set_hash`, `reconstruction_version`,
`reconstruction_policy_version`, `reconstruction_policy_hash`. A
native-raw provider has no decoding provenance; these fields are never
fabricated to satisfy the schema.

### 7.2 Canonical event layer — `market_corporate_actions` (upsertable)

**Canonical event identity — two separate concepts (review-06 MF1):**

```text
event_lineage_id        — persisted surrogate key tracking ONE event
                          through corrections over time; may be
                          ingestion-history dependent; NEVER appears
                          in factor_set_hash

factor_set_hash payload — deterministic CURRENT canonical event
                          semantics only (§7.4); reproducible from the
                          snapshot alone, independent of ingestion
                          order
```

Frozen invariant: *lineage identity tracks an event through
corrections; factor-set identity represents the deterministic current
canonical factor snapshot. The latter must be reproducible from the
snapshot itself and must not depend on first-observation order.*

```text
PRIMARY KEY (ticker, source, event_lineage_id)

event_lineage_id =
    source_event_id
        where the provider supplies a demonstrably stable event id
        (stability verified at R0 for the pinned version)
    else an adapter-assigned surrogate, defined and versioned by the
        provider adapter:
        event_lineage_method    TEXT  -- e.g. "yfinance-events-v1"
        event_lineage_version   TEXT

Lineage invariant (corrected per review-07 MF1): event_lineage_id is
stable across corrections ONLY where the adapter can deterministically
establish that the new provider representation is the same economic
event. Where correspondence cannot be established safely:
    old canonical event  → superseded (lifecycle below)
    new representation   → new event_lineage_id
    §7.5 dependency union → the full affected range is revalidated

The architecture does NOT claim lineage survives every conceivable
provider rewrite — that would require knowing two materially different
provider records are the same economic event, which cannot always be
established. Correctness never depends on lineage: the dependency
closure revalidates either way.

(ticker, ex_date, factor) as identity is FORBIDDEN — a correction to
ex_date or factor would impersonate a new event and orphan the
correction lineage.
```

**Canonical lifecycle (review-07 cleanup):** `market_corporate_actions`
contains **only current active canonical events**. A superseded or
removed event is deleted from the canonical table and retained
permanently in `market_corporate_action_history`. Stale and
replacement events never coexist as active factor-set inputs — the
§7.4 snapshot only ever sees the active set.

For yfinance specifically (no stable event ids in the factor stream —
lineage assignment is adapter-owned):

```text
event_lineage_id = "yf:<provider_symbol>:<seq>"
    -- surrogate assigned at first observation; NEVER derived from
       mutable attributes, NEVER inside factor_set_hash

Matching rule (part of event_lineage_method — exact algorithm frozen
in the P3.1 task spec from R0 evidence; NO window value is frozen
here):

  Date-window proximity MAY generate candidate prior events for
  matching. It MUST NOT by itself establish lineage equivalence —
  two genuine corporate actions can occur within any window, and
  merging them corrupts the factor set (factor → reconstruction →
  raw close → market cap).

  A lineage match requires deterministic corroborating evidence that
  uniquely distinguishes "correction of this event" from "a new
  nearby event" — e.g. stream-set diff semantics (event absent at its
  old position and present at the new one), authoritative event
  class, factor semantics, or external event evidence. What
  corroborating evidence yfinance actually provides — and whether any
  candidate window is useful — is determined at P3.1 R0.

  If unique correspondence cannot be established: DO NOT MERGE —
  supersede the old event and ingest the new one; where even that is
  unsafe (cannot tell whether the old event still exists), mark the
  involved canonical events UNKNOWN-classified and dependent rows go
  reconstruction_status = UNAVAILABLE pending resolution.
```

```text
ticker, provider_symbol, ex_date,
event_lineage_id             TEXT   -- PK component; surrogate above
event_lineage_method         TEXT
event_lineage_version        TEXT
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
                                   identity, PLUS explicit lifecycle
                                   tombstones (review-08 cleanup):
    history_action    OBSERVED | UPDATED | SUPERSEDED | REMOVED
    event_lineage_id
    retrieved_at
    reason / matching_outcome     -- distinguishes "provider stopped
                                     reporting" from "we stopped
                                     fetching" from "replaced after
                                     correspondence analysis"
market_factor_sets                -- IMMUTABLE, hash-keyed snapshot
    factor_set_hash          PK   -- store (review-04 SF1). POLICY-
    canonical_serialized_snapshot    INDEPENDENT (review-09 MF1):
    provider         NOT NULL         the same event snapshot can be
    provider_version NOT NULL         admitted under many policies.
    reconstruction_version NOT NULL   provider/provider_version/
    normalization_cutoff   NOT NULL   reconstruction_version/
    created_at       NOT NULL         normalization_cutoff MUST be
                                      consistent with the serialized
                                      payload. created_at = FIRST
                                      insertion time.

    INSERT-ONLY. Re-encountering the same factor_set_hash is a no-op
    after byte-for-byte payload equality is verified. Retrieval-
    specific timestamps belong in market_price_reconstruction_history;
    the snapshot row is never updated merely because it was seen again.

market_reconstruction_policies    -- IMMUTABLE, hash-keyed policy
    reconstruction_policy_hash PK     store (review-09 MF1).
    reconstruction_policy_version NOT NULL
    canonical_serialized_policy  NOT NULL
    created_at                   NOT NULL = first insertion time

    INSERT-ONLY. Re-encountering a hash requires byte-for-byte
    canonical payload equality. A stored reconstruction_policy_version
    on a price or history row MUST equal the version resolved by its
    policy hash.

reconstruction_qualification_history -- IMMUTABLE admission audit
    factor_set_hash           NOT NULL, FK -> market_factor_sets
    reconstruction_policy_hash NOT NULL,
                              FK -> market_reconstruction_policies
    validation_result  NOT NULL CHECK IN ('PASS','FAIL')
    validated_at       NOT NULL
    validation_evidence_ref NOT NULL
    PRIMARY KEY (factor_set_hash, reconstruction_policy_hash)

    INSERT-ONLY. Revalidation of the same pair with the same result is
    a no-op; a different result requires a new factor-set hash or
    policy hash because some validity-affecting dependency changed.

market_price_reconstruction_history -- append-only; one row per
    reconstruction computation: ticker, price_date, provider,
    provider_version, normalized_close, reconstruction_factor,
    factor_event_count, normalization_cutoff, factor_set_hash
    (FK → market_factor_sets), reconstruction_version,
    reconstruction_policy_version, reconstruction_policy_hash
    (FK → market_reconstruction_policies), reconstructed_close,
    retrieved_at

`market_prices.factor_set_hash` and
`market_prices.reconstruction_policy_hash`, whenever non-NULL, are
foreign keys to the two immutable stores above.
```

A `factor_set_hash` therefore always resolves to the exact event data
it hashed — via `market_factor_sets`, whose rows are insert-only
(different event set ⇒ different hash ⇒ new row). Corrections produce
new history rows and new snapshot rows, never overwrites. The
`factor_vintage_id` of review-04 MF1 is `factor_set_hash` itself: the
snapshot payload includes `normalization_cutoff` (§7.4), so vintage is
unambiguously derivable.

### 7.4 `factor_set_hash` canonical serialization

**Complete payload schema — explicit and closed (review-05 MF2):**

```text
{
  "schema_version":         "factor-set-v1",
  "ticker":                 "<canonical ticker>",
  "provider":               "<provider id>",
  "provider_version":       "<pinned version>",
  "reconstruction_version": "<algorithm version>",
  "normalization_cutoff":   "YYYY-MM-DD",
  "events": [
    {
      "ex_date":                      "YYYY-MM-DD",
      "canonical_event_class":        "<§8 vocabulary>",
      "capital_adjustment_factor":    "<canonical decimal string>",
      "classification_status":        "CONFIRMED | UNVERIFIED",
      "classification_version":       "<version>",
      "dup_ord":                      <int>
    },
    ...
  ]
}
```

The per-event field list above is **the complete set** — no other
event field participates in the hash. Critically, **`event_lineage_id`
and every other ingestion-history-dependent field are excluded**: the
hash is reproducible from the deterministic current snapshot alone —
two clean databases ingesting the same final event set in different
orders produce the same digest (review-06 MF1).

`dup_ord` = 1-based ordinal among events sharing identical values on
all preceding hashed fields, assigned in sorted order. Events identical
on every hashed field are indistinguishable, so `dup_ord` only encodes
multiplicity deterministically — it cannot break reproducibility.

`events` is sorted by `(ex_date, canonical_event_class,
capital_adjustment_factor, dup_ord)`.

**Serialization rules — frozen:**

```text
encoding      UTF-8, no BOM
JSON form     compact object — separators "," and ":", no whitespace,
              keys in exactly the order listed above
dates         ISO-8601 "YYYY-MM-DD"
factors       canonical DECIMAL STRING derived from
              capital_adjustment_factor_decimal — never the DOUBLE
              column. Canonicalization:
                  - leading zeros stripped, one '0' kept as integer
                    part
                  - trailing fractional zeros stripped; bare '.'
                    dropped
                  - no scientific/exponent notation; '-' only when
                    negative
                  => "4"/"4.0"/"4.000" → "4"; "0.125" → "0.125";
                     "1.281" → "1.281"
NULL          JSON null (no field is omitted instead of null)
empty set     "events": []
booleans      none — no boolean fields exist in the payload
digest        SHA-256 of the UTF-8 bytes, lowercase hex
```

Deterministic across implementations — two implementations hashing the
same event set MUST produce the same digest, and this is now testable
against the closed schema rather than aspirational.

### 7.5 Dependency-closure invalidation contract (review-04 MF3, generalized per review-05 MF3)

A change to anything participating in `factor_set_hash` semantics does
not affect only the changed row — it invalidates every reconstructed
price whose expected factor set changes.

**Hash-consistency invariant (checked, not assumed):**

```text
For every market_prices row where
    close_basis = RECONSTRUCTED_RAW
    AND reconstruction_status = VALID:

stored factor_set_hash
    MUST equal
the factor_set_hash produced by the currently accepted canonical
factor set for (ticker, price_date, provider, normalization_cutoff,
reconstruction_version)

AND

stored reconstruction_policy_hash
    MUST equal
the currently applicable reconstruction_policy_hash (§7.6)

AND (review-10 cleanup 1)

a matching reconstruction_qualification_history row for
    (factor_set_hash, reconstruction_policy_hash)
    with validation_result = 'PASS' MUST exist.

A missing or FAIL qualification may never produce VALID; the
dependent row is UNAVAILABLE (or is not published) under the
atomic-publish rule.
```

**General rule — dependency closure (review-05 MF3):**

```text
Whenever any dependency participating in either:

    a. factor-set/reconstruction semantics, or
    b. reconstruction-validity policy (§7.6)

changes:

1. determine ALL rows whose expected factor_set_hash could change
   (the dependency closure — not just rows dependent on one event);
2. stage re-derivation for the complete closure, re-running the §9
   evidence checks;
3. validate;
4. atomically publish — the corrected canonical rows land in ONE
   transaction, so consumers never observe a mixture of old/new
   factor bases;
5. no VALID row may retain a stale hash — rows in the closure that
   fail revalidation publish as reconstruction_status = UNAVAILABLE
   in the same transaction.
```

**Per-change dependency scopes — frozen:**

| Change | Dependency closure |
|---|---|
| Event factor corrected (E: f_old → f_new) | rows with `price_date < E.ex_date` for that ticker (E participates under the `>` convention) |
| Event `ex_date` corrected (E_old → E_new) | **union** of rows dependent on the OLD event (`price_date < E_old.ex_date`) and rows dependent on the NEW event (`price_date < E_new.ex_date`) |
| New event discovered at ex_date E | rows with `price_date < E.ex_date` for that ticker |
| Event removed | rows whose factor sets included it — `price_date < E.ex_date` |
| Classification supported → `OTHER`/`UNKNOWN` | the event's full dependent range → `reconstruction_status = UNAVAILABLE` |
| Classification `OTHER`/`UNKNOWN` → supported | the event's full dependent range becomes eligible for revalidation/reconstruction |
| Provider normalization semantics or `reconstruction_version` change | no single event E — closure = **all reconstructed rows in the affected `(provider, reconstruction_version)` scope**, unless a narrower scope is explicitly proven at the change review |
| **Reconstruction-policy change (§7.6)** | no event at all — closure = all reconstructed rows whose validity the changed policy could affect (per-class scopes frozen in §7.6) |

The immutable history tables (§7.3) retain both vintages; canonical
tables converge to the corrected truth. This rule is architectural,
not an implementation note.

### 7.6 Reconstruction validity-policy versioning (review-08 MF — option A adopted)

A row's `VALID` status depends not only on its factor set but on the
validation/qualification policy applied at reconstruction time. That
policy is itself versioned — not left to manual revalidation:

```text
reconstruction_policy_version   TEXT  -- human/config identity
reconstruction_policy_hash      TEXT  -- SHA-256 of the canonically
                                       serialized policy set
```

**Closed canonical payload — `reconstruction-policy-v1` (review-09
MF2; review-10 cleanup 2):** like `factor-set-v1`, the hashed payload
is an exact, closed field set — no "at minimum" extensions, no
descriptive metadata.

Envelope field set and key order — frozen:

```text
schema_version, provider, provider_version, reconstruction_version,
qualified_classes, classes, eligibility_rule_version
```

`provider`/`provider_version`/`reconstruction_version` are the policy's
**applicability scope** (review-10 SF2): a policy may validate only
factor sets whose stored scope fields match — a policy calibrated for
one provider/version is never reused merely because class names and
tolerances happen to match.

Inner class-object key order — frozen:

```text
tolerance_abs, tolerance_rel, calibration_version, boundary_rule
```

Serialization rules — frozen, identical conventions to §7.4:

```text
- "classes" contains exactly the qualified_classes members
  (no entry for never-supported classes); object keys sorted
  lexicographically
- "qualified_classes" sorted lexicographically
- tolerance_* serialized as canonical decimal strings (§7.4 rules)
  or JSON null when a bound does not apply; a class with NO frozen
  tolerance cannot appear in qualified_classes at all — its events
  make dependent rows UNAVAILABLE regardless
- null = JSON null; empty whitelist = []; empty classes = {}
- UTF-8, no BOM; compact JSON separators; SHA-256 lowercase hex
```

Complete canonical JSON example (illustrative values — real
tolerances/calibration versions are frozen from R0 evidence). The
single line below IS the exact canonical byte sequence (compact
separators); pretty-printed renderings are non-canonical:

```json
{"schema_version":"reconstruction-policy-v1","provider":"yfinance","provider_version":"1.7.0","reconstruction_version":"yf-recon-v1","qualified_classes":["FORWARD_SPLIT","REVERSE_SPLIT"],"classes":{"FORWARD_SPLIT":{"tolerance_abs":null,"tolerance_rel":"0.005","calibration_version":"r0-cal-TBD","boundary_rule":"ex_date>D"},"REVERSE_SPLIT":{"tolerance_abs":null,"tolerance_rel":"0.005","calibration_version":"r0-cal-TBD","boundary_rule":"ex_date>D"}},"eligibility_rule_version":"eligibility-v1"}
```

**Verified golden vector** (independently computed at review-11):
the canonical line above is exactly **495 UTF-8 bytes** with lowercase
SHA-256:

```text
21a52ce6c6af0f65527ae9a6267d302142038d66a9e02dae2785040be0d2522e
```

Adding any new validity-affecting config field requires bumping
`schema_version` — never silently extending `-v1`. The hash therefore
changes iff any validity-affecting policy changes. P3.1 must include a
**golden-vector unit test**: known policy object → exact canonical
UTF-8 bytes → exact expected lowercase SHA-256 digest — not merely
round-trip equivalence (same discipline as the factor-set hash). The
test hard-codes the canonical bytes and the digest above; it must not
compute its expected digest with the production serializer under test.

**Policy-consistency invariant:** a canonical row may be
`RECONSTRUCTED_RAW`/`VALID` only when both its `factor_set_hash` and
its `reconstruction_policy_hash` match the currently expected values
**and** a `PASS` qualification row exists for that pair (§7.3/§7.5).
Policy changes are dependency-closure invalidations (§7.5) with these
frozen scopes:

| Policy change | Dependency closure |
|---|---|
| Per-class tolerance changed for class C | all reconstructed rows whose factor set includes a class-C event |
| Class removed from the qualified whitelist | dependent rows → `reconstruction_status = UNAVAILABLE` |
| Class newly added to the qualified whitelist | dependent rows become eligible for reconstruction/revalidation |
| Eligibility rule / boundary convention / calibration-version change | all reconstructed rows in the affected policy scope — default: every `RECONSTRUCTED_RAW` row, unless a narrower scope is explicitly proven at the change review |

Staging → validation → atomic publish applies unchanged; no `VALID`
row may retain a superseded policy hash.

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

**Reconstruction eligibility — frozen (review-06 MF2):**

```text
An event may participate in a VALID reconstructed factor set only when:

    classification_status = CONFIRMED
    AND canonical_event_class ∈ production-qualified whitelist
    AND that class has passed its R0 calibration/tolerance gate
    AND factor provenance is complete

An UNVERIFIED event in a factor set
    → dependent rows: reconstruction_status = UNAVAILABLE
    regardless of any tentative supported-class label.
```

Status/class coherence invariants:

```text
UNKNOWN                        ⇒ classification_status = UNVERIFIED
OTHER                          ⇒ classification_status = CONFIRMED
                                 (we know what it is; decoding is
                                  unsupported)
production-qualified class     ⇒ VALID only when CONFIRMED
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

Factor-representation report (review-05 SF): maximum integer digits
observed, maximum fractional digits observed, and count of provider
factors not exactly representable as DECIMAL(38,18) — expected zero.
On any failure the canonical representation is enlarged/changed;
rounding is never an option.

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
`OTHER`/`UNKNOWN` event class in the dependent range; any `UNVERIFIED`
participating event (§8 eligibility); ambiguous symbol history; failed
independent verification; factor provenance unavailable; superseded
factor set or superseded validity policy pending revalidation (§7.5/§7.6).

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
pinned provider version, incl. dividends-excluded proof. **R0.5
provider error/no-data differentiation is preserved unchanged**
(review-10 SF1) — reconstruction resolves the raw-close basis failure;
it does not waive the reviewed adapter contract for yfinance 1.7.0's
deprecated `raise_errors`/process-global `hide_exceptions` semantics.

## 10. Impact surface if approved

- **Architecture → v0.5:** provider-side reconstruction contract;
  corrected PIT justification (observability; executability-at-D
  explicitly not claimed); bounded reconstruction factor `(D, V]` with
  persisted `normalization_cutoff`; frozen semantic event-class
  vocabulary + authoritative classification; canonical event identity
  (`event_lineage_id`/method/version, separated from deterministic
  snapshot identity); forensic factor representation
  (raw/decimal/double) + closed hash-payload serialization;
  dependency-closure invalidation with atomic re-publication;
  canonical `close`/`close_basis`/`reconstruction_status` state matrix;
  validity-policy versioning (`reconstruction_policy_version`/`_hash`)
  with policy-consistency invariant — policy identity held in a
  separate immutable `market_reconstruction_policies` store under a
  closed `reconstruction-policy-v1` hash payload; lifecycle tombstones
  on event history; frozen NULL semantics for reconstruction fields on
  native-RAW rows;
  canonical-cache preservation + required immutable lineage;
  calibration-gated tolerances; orthogonal
  `price_status`/`close_basis`/`reconstruction_status`.
- **P3.1 spec → v5:** `fetch_history` returns normalized close +
  capital-event stream **fetched to the normalization horizon V, not
  the price window's `end`**; adapter-side reconstruction +
  classification; R0 = stratified calibration + boundary validation +
  horizon test; golden-vector tests for both hash payloads (exact
  UTF-8 bytes + exact digest); **R0.5 provider error/no-data
  differentiation preserved** — reconstruction resolves only the
  raw-close basis failure; the deprecated-`raise_errors`/global-
  `hide_exceptions` adapter contract is still a P3.1 v5 gate;
  `_ensure_schema` gains `market_corporate_actions`,
  `market_corporate_action_history`, `market_factor_sets`,
  `market_reconstruction_policies`, `reconstruction_qualification_history`,
  `market_price_reconstruction_history`, and the §7.1 columns.
- **P3.2 spec → v7:** formula text unchanged; unblock checklist adds
  `close_basis` + `reconstruction_status` + lineage verification;
  missing-reason vocabulary gains `RECONSTRUCTION_UNAVAILABLE`;
  currency contract untouched. The approved v6 contract is **not**
  silently mutated — the v7 bump records the new governed input,
  provenance, eligibility, and missing-reason contracts.
- **P3.3/P3.4:** untouched. **`methodology_version`:** `P1.0`.

**Frozen post-approval sequence (review-10 cleanup 3):**

```text
1. Integrate this amendment into canonical P3_ARCHITECTURE_SPEC.md v0.5.
2. Derive and review P3.1_market_data_ingestion.md v5.
3. Derive and review P3.2_valuation_metrics.md v7 — do not silently
   modify the approved v6 contract under the old version number.
4. Keep P3.1 and P3.2 implementation blocked until their revised
   specs and empirical gates are approved.
```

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

| # | Ruling | Status in v11 |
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
| Canonical event identity | Required at review-05, refined at review-06 | §7.2 — `event_lineage_id` surrogate + method/version; PK `(ticker, source, event_lineage_id)`; lineage excluded from `factor_set_hash`; `(ticker, ex_date, factor)` forbidden |
| Closed hash-payload schema | Required at review-05 | §7.4 — exact field set, ordering, UTF-8/compact-JSON, null/empty encodings, SHA-256 |
| Dependency-closure invalidation | Required at review-05 | §7.5 — general closure rule + frozen per-change scopes (ex_date union, classification both directions, provider/version scope) |
| Canonical state matrix | Required at review-05 | §7.1 — `RECONSTRUCTED_RAW`+`UNAVAILABLE` ⇒ `close = NULL`; all other combos invariant failures |
| DECIMAL(38,18) sufficiency | SHOULD-FIX at review-05 | §9.2 — R0 digit/precision report; enlarge never round |
| Lineage vs snapshot/hash identity | Required at review-06 | §7.2/§7.4 — `event_lineage_id` surrogate for corrections; hash contains only deterministic current event semantics + `dup_ord` |
| `UNVERIFIED` eligibility | Required at review-06 | §8 — CONFIRMED + qualified class + calibrated class + complete provenance required for VALID; UNVERIFIED ⇒ UNAVAILABLE |
| Native-RAW `normalized_close` | Required cleanup at review-06 | §7.1 — `RAW`/`NOT_REQUIRED` → `normalized_close` optional |
| Ex-date correction lineage invariant | Required at review-07 | §7.2 — lineage stable only when correspondence deterministically established; else supersession + new lineage + §7.5 union revalidation |
| Nearby-event fuzzy matching | Required at review-07 | §7.2 — window = candidate generation only; corroborating evidence required; no unique correspondence ⇒ no merge + `UNAVAILABLE`; no window value frozen (P3.1 R0 decides) |
| Canonical event supersession lifecycle | Required cleanup at review-07 | §7.2 — canonical table = active events only; superseded events live only in `market_corporate_action_history` |
| Validation-policy versioning | Required at review-08 (option A) | §7.6 — `reconstruction_policy_version`/`_hash` persisted on prices/history + immutable `market_reconstruction_policies`; §7.5 invariant extended to policy-hash consistency; frozen per-change scopes |
| Supersession tombstones | Required cleanup at review-08 | §7.3 — `history_action ∈ {OBSERVED, UPDATED, SUPERSEDED, REMOVED}` + reason/matching_outcome |
| Policy identity vs immutable factor-set identity | Required at review-09 | §7.3 — `market_factor_sets` policy-independent (PK `factor_set_hash`); `market_reconstruction_policies` keyed by `reconstruction_policy_hash`; `reconstruction_qualification_history` maps the pair |
| Closed policy-hash payload | Required at review-09 | §7.6 — `reconstruction-policy-v1`: closed field set, sorted ordering, canonical decimals, UTF-8 compact JSON, SHA-256; golden-vector test in P3.1 |
| §7.5 general wording | Required cleanup at review-09 | §7.5 — dependency closure covers factor-set semantics **or** validity policy |
| Native-RAW policy-field semantics | SHOULD-FIX at review-09 | §7.1 — all reconstruction fields NULL on `RAW`/`NOT_REQUIRED` rows |
| Qualification relation + immutable stores | Required cleanup at review-10 | §7.3 — insert-only semantics, `created_at` = first insertion, PK/FK/evidence fields frozen; §7.5/§7.6 — `VALID` requires a matching `PASS` qualification row |
| Concrete canonical policy JSON | Required cleanup at review-10 | §7.6 — complete valid canonical JSON example; inner key order frozen; golden test asserts exact bytes + digest |
| Downstream spec version governance | Required cleanup at review-10 | §10 — P3.1 v5 + **P3.2 v7**; approved v6 never silently mutated |
| R0.5 error-visibility gate | SHOULD-FIX at review-10 | §9.5/§10 — preserved unchanged at P3.1 v5 |
| Policy applicability scope | SHOULD-FIX at review-10 | §7.6 — provider/provider_version/reconstruction_version scope fields in the payload; cross-scope reuse forbidden |
| State-file hash sync | SHOULD-FIX at review-10 | `PROJECT_STATUS.md` records `53870e0`; v11 approval state synced |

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
- P3.1 R0 determines what corroborating lineage-match evidence yfinance
  actually provides (stream-set diff, provider attributes, external
  evidence) and whether any candidate-matching window is useful (§7.2).

## 13. What this proposal is NOT

- Not permission to persist provider `Close` as `close` — the R0.3
  evidence stands; reconstruction evidence is required first.
- Not a spec change by itself — approval yields canonical architecture
  v0.5, then P3.1 v5 and P3.2 v7 through their normal review cycles.
- Not a claim of superiority over a native raw provider — the
  contingency path; its factor stream doubles as the independent
  cross-check for any provider later chosen.
