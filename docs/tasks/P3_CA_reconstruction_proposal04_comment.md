## Verdict: **HOLD — v4 genuinely closes the prior MF1–MF4, but 4 new precision contracts need freezing before architecture v0.5**

I agree with v4's disposition: the prior review findings are materially addressed. The `>` boundary is now explicit and empirically gated, event classification requires evidence, raw-price observations are the acceptance oracle, and immutable factor lineage is mandatory. 

I would **not re-open those old issues**.

The remaining problems are narrower. They arise because the proposal is now detailed enough that the reconstruction's data-vintage and dependency semantics matter.

### MUST-FIX 1 — `Π {E.ex_date > D}` has no upper bound / normalization-vintage contract

This is the most important remaining gap.

The proposal freezes:

```text
reconstruction_factor(D) =
    Π { E.capital_adjustment_factor :
        E.ex_date > D }
```



But "**all events after D**" is not sufficient. After D **up to what point?**

Suppose you request:

```text
fetch_history(
    start = 2018-01-01,
    end   = 2019-12-31
)
```

but Yahoo's returned historical `Close` has subsequently been normalized for a 2020 split.

If the adapter only retrieves corporate events through the requested `end=2019-12-31`, it will miss the 2020 factor and reconstruct the wrong raw price.

The contract needs an explicit provider-normalization vintage/horizon:

```text
normalization_cutoff V =
    cutoff through which the provider's returned normalized_close
    incorporates capital-event adjustments

reconstruction_factor(D, V) =
    Π E.factor
    where D < E.ex_date <= V
```

For yfinance, P3.1 R0 must establish what **V** actually means.

Most importantly:

> The corporate-action fetch horizon MUST NOT automatically equal the requested price-history `--end`.

A bounded historical price request may still require corporate-action events occurring after that price window.

Add an R0 test specifically for this:

```text
Fetch a price window ending BEFORE a known later split.

Prove that reconstructed historical closes still include the
later adjustment factor required to recover tape prices.
```

I would persist something like:

```text
normalization_cutoff
factor_vintage_id
```

or make their equivalent unambiguously derivable from the immutable factor snapshot.

Without this, two correct implementations could calculate different reconstruction factors from the same task specification.

---

### MUST-FIX 2 — Factor hashing promises exact decimal semantics, but the schema stores the authoritative factor as `DOUBLE`

§7.2 says:

```text
capital_adjustment_factor DOUBLE
```

while §7.4 requires:

```text
factors as decimal strings
no float representation drift
two implementations hashing the same event set
MUST produce the same hash
```



Those contracts are inconsistent.

If the provider emitted:

```text
1.281
```

and the authoritative representation is first converted to binary `DOUBLE`, you no longer have a guaranteed provider-exact decimal representation from which to create a cross-implementation canonical hash.

Freeze an exact representation.

For example:

```text
capital_adjustment_factor_raw  TEXT
    -- exact provider representation

capital_adjustment_factor_decimal DECIMAL(...)
    -- canonical numerical representation, if desired

capital_adjustment_factor DOUBLE
    -- optional computational convenience only
```

Likewise, define exactly how the canonical decimal string is normalized before hashing.

For example:

```text
"4"
"4.0"
"4.000"
```

must either intentionally hash differently or, preferably, canonicalize to one prescribed representation.

The architecture must decide.

**Do not make binary floating point the forensic source of truth for `factor_set_hash`.**

---

### MUST-FIX 3 — A factor correction needs an explicit dependent-row invalidation/reconstruction contract

The canonical model is now correct:

```text
market_prices = upsertable canonical truth
market_corporate_actions = upsertable canonical events
history tables = immutable audit
```



But consider this:

```text
factor E originally = 1.281
later corrected      = 1.286
```

That correction doesn't affect only the corporate-action row.

Under your own formula, it invalidates **every reconstructed price with**:

```text
price_date < E.ex_date
```

whose factor set includes E.

The amendment says corrections revalidate and upsert canonical rows, but it doesn't freeze how this dependency is enforced. 

Add the invariant:

```text
For every market_prices row where
close_basis = RECONSTRUCTED_RAW:

stored factor_set_hash
MUST equal
the factor_set_hash produced by the currently accepted
canonical factor set for that ticker/date/provider vintage.
```

If an event, classification, factor, provider semantics, or reconstruction version changes:

```text
determine affected date interval
→ mark dependent reconstruction stale
→ re-run validation/reconstruction
→ publish corrected canonical rows
```

No canonical row may remain `RECONSTRUCTED_RAW` while referring to a superseded factor set.

Ideally publish the recalculated affected ticker/date range only after the complete range validates, so consumers don't temporarily see a mixture of old/new factor bases.

This dependency rule belongs in architecture, not merely implementation notes.

---

### MUST-FIX 4 — Exact event-class vocabulary is still not defined

The document persists:

```text
canonical_event_class = A|B|C|D|E|UNKNOWN
```

and proposes supported classes `A, B, D`, but nowhere in v4 is the exact A/B/C/D/E vocabulary defined as a frozen contract.  

We can infer some meanings from examples, but reviewers and coding agents should **not have to infer enum semantics**.

This matters because:

* boundary calibration is per class;
* tolerances are per class;
* support is per class;
* classification evidence is per class;
* unsupported classes trigger reconstruction unavailability.

I'd strongly prefer semantic persisted names instead of letters:

```text
FORWARD_SPLIT
REVERSE_SPLIT
STOCK_DISTRIBUTION
SPINOFF_DISTRIBUTION
OTHER
UNKNOWN
```

The exact taxonomy is the PM's decision; don't take those names as mandatory. But freeze the mapping explicitly.

Also clarify whether `OTHER` and `UNKNOWN` are genuinely distinct. Currently:

```text
UNKNOWN → treated as class E
```

makes `E` versus `UNKNOWN` unnecessarily ambiguous. 

---

## REQUIRED CLEANUP — don't overload `price_status`

This probably does not need another architecture round by itself, but fix it before v0.5 is issued.

The existing P3 contract uses:

```text
price_status =
    OK | STALE | MISSING
```

The amendment now says:

```text
price_status += RECONSTRUCTION_UNAVAILABLE
```



`+=` is ambiguous. Is `price_status` now multi-valued? Does `STALE + RECONSTRUCTION_UNAVAILABLE` exist? Which condition takes precedence?

Keep orthogonal concepts separate:

```text
price_status:
    OK
    STALE
    MISSING

reconstruction_status:
    NOT_REQUIRED
    VALID
    UNAVAILABLE
```

Then:

```text
close_basis:
    RAW
    RECONSTRUCTED_RAW
```

And extend the P3.2 valuation missing-reason vocabulary with:

```text
RECONSTRUCTION_UNAVAILABLE
```

That preserves the original distinction:

```text
price availability
vs
ability to establish a trustworthy raw basis
```

which is exactly what §9.4 is trying to express.

---

## SHOULD-FIX 1 — Make factor snapshots reusable rather than duplicating them per daily reconstruction row

The current design requires every reconstruction-history row to embed its complete serialized factor-set snapshot. 

Correct—but potentially expensive.

For roughly 1,100 tickers × years of daily observations × repeated runs, that duplicates the same factor snapshot many thousands of times.

An equivalent forensic design would be:

```text
market_factor_sets
    factor_set_hash PK
    canonical_serialized_snapshot
    provider
    provider_version
    reconstruction_version
    retrieved_at

market_price_reconstruction_history
    ...
    factor_set_hash FK
```

As long as `market_factor_sets` is immutable, the hash still resolves permanently to the exact serialized data.

This is an optimization, not a methodology blocker.

---

## SHOULD-FIX 2 — Clarify that class D is not yet approved for production reconstruction

The proposal correctly says class-D tolerance must come from calibration and notes an observed ~0.8% GE discrepancy. 

It also still lists independent class-D tape-evidence sourcing as open. 

So architecture v0.5 should state:

```text
Framework support for class D: APPROVED

Production qualification of class D: NOT YET APPROVED

Qualification requires:
    classification evidence
    +
    stratified independent raw-price evidence
    +
    reviewed/frozen class-D tolerance
```

Don't let `"A, B, D initially"` be interpreted as D already being qualified.

---

# Prior blockers — closure assessment

### Prior MF1: ex-date boundary

**CLOSED.**

`ex_date > D` is now explicit, AAPL demonstrates the ex-date behavior, and every supported class requires ex−1/ex/ex+1 plus multi-event validation.  

### Prior MF2: authoritative classification

**CLOSED.**

Magnitude heuristics are prohibited and classification now has source/method/version/evidence/status provenance. Unknown events fail safely. 

### Prior MF3: raw-price evidence gate

**CLOSED.**

Independent raw-price observations are now explicitly mandatory for approving every reconstruction class; corporate-action evidence is supplementary rather than a substitute. 

This is exactly the right hierarchy.

### Prior MF4: immutable factor lineage

**CLOSED in principle.**

The design now preserves canonical mutable truth plus immutable event/reconstruction history and complete factor-set lineage. 

Only the new numeric-representation issue above needs correction.

---

# Strong PASS — PIT reasoning is now properly framed

The corrected distinction is much better:

```text
historical-value PIT correctness:
    claimed

executability-at-D from provider metadata:
    not claimed
```



That's the right conceptual framework.

The raw close itself was a historical observable. Later adjustment metadata is being used as a decoder for a provider-transformed representation.

The acceptance gate is therefore:

```text
decoded value
≈ independently observed historical raw value
```

—not an argument that every future corporate action was economically knowable at D.

Keep this section.

---

# Strong PASS — architecture layering

This layering is now correct:

```text
YFinance
    ↓
provider-specific transformed price + events
    ↓
provider-specific reconstruction/qualification
    ↓
canonical raw price
    ↓
MarketPriceStore
    ↓
P3.2 valuation
```



P3.2 remains free from yfinance-specific behavior, and a future native-raw provider can simply emit `close_basis=RAW`.

That's exactly the abstraction boundary you want.

---

# Strong PASS — P3.2 and methodology isolation

The amendment leaves:

```text
market_cap =
    raw close × PIT shares_outstanding
```

unchanged and keeps:

```text
methodology_version = P1.0
```



Correct. This is a source reconstruction architecture change, not a P1 ranking methodology change.

---

## Final gate

| Contract                                     | Result                     |
| -------------------------------------------- | -------------------------- |
| Previous MF1 boundary                        | **CLOSED**                 |
| Previous MF2 classification evidence         | **CLOSED**                 |
| Previous MF3 raw-price acceptance gate       | **CLOSED**                 |
| Previous MF4 immutable lineage               | **CLOSED**                 |
| Reconstruction as provider-specific decoding | **PASS**                   |
| PIT observability argument                   | **STRONG PASS**            |
| Canonical reconstructed raw basis            | **PASS**                   |
| Provider-adapter boundary                    | **PASS**                   |
| Canonical + immutable history layering       | **PASS**                   |
| Reconstruction factor upper horizon/vintage  | **MUST-FIX**               |
| Exact decimal factor/hash representation     | **MUST-FIX**               |
| Factor-correction dependency invalidation    | **MUST-FIX**               |
| Exact event-class vocabulary                 | **MUST-FIX**               |
| `price_status` vs reconstruction status      | **REQUIRED CLEANUP**       |
| Class-D production qualification             | **PENDING R0 CALIBRATION** |
| P3.2 formula unchanged                       | **PASS**                   |
| `methodology_version = P1.0`                 | **PASS**                   |
| **Architecture amendment gate**              | **HOLD**                   |

### Send back to Devin / PM

> **P3 Corporate-Action Reconstruction Proposal v4 — HOLD, with the prior review MF1–MF4 confirmed CLOSED. Do not re-litigate those findings.**
>
> The reconstruction architecture is now sound in principle: reconstructed as-traded raw close remains the canonical basis, reconstruction stays inside the provider adapter, independent raw-price observations are the acceptance oracle, canonical rows remain upsertable, immutable lineage is preserved, and P3.2/P1.0 remain unchanged.
>
> Four additional precision contracts must be frozen before issuing architecture v0.5:
>
> **1. Define the normalization/factor horizon explicitly.** `Π(E.ex_date > D)` is incomplete without an upper normalization vintage/cutoff. A bounded historical price fetch may still be normalized by corporate actions occurring after the requested price `end`. Define `reconstruction_factor(D,V)` and require the factor stream to cover the complete provider normalization horizon V. Add an R0 test where the requested price window ends before a known later split.
>
> **2. Make factor representation forensic and deterministic.** `capital_adjustment_factor DOUBLE` conflicts with the requirement for decimal-string, cross-implementation-stable hashing. Persist the provider-exact/canonical decimal representation and define decimal canonicalization. Binary DOUBLE may be a computational convenience but must not be the authoritative input to `factor_set_hash`.
>
> **3. Freeze factor-correction invalidation semantics.** Any accepted change to an event factor, classification, provider semantics or reconstruction version invalidates every dependent reconstructed row whose factor set includes that event. Require factor-set-hash consistency against the current canonical factor set and revalidate/reconstruct the complete affected date range before canonical publication.
>
> **4. Define the event-class vocabulary exactly.** The current persisted `A|B|C|D|E|UNKNOWN` values have no explicit frozen mapping in v4. Define the exact class semantics—or preferably use semantic enum names—and remove ambiguity between `E` and `UNKNOWN`.
>
> Required cleanup: keep `price_status = OK|STALE|MISSING` separate from a new `reconstruction_status = NOT_REQUIRED|VALID|UNAVAILABLE`, and add `RECONSTRUCTION_UNAVAILABLE` to the P3.2 valuation missing-reason contract rather than using ambiguous `price_status += ...`.
>
> Class-D **framework support** may be approved, but class-D **production qualification** remains pending stratified R0 raw-price calibration and a reviewed/frozen class-specific tolerance.
>
> **After these corrections, resubmit the architecture amendment for the final v0.5 gate.**
