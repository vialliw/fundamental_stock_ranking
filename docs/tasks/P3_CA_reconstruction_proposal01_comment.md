## Verdict: **HOLD — reconstruction is viable in principle, but proposal v1 has 4 architecture-level defects**

I would **not reject corporate-action reconstruction**. Given the documented provider problem, it is a reasonable contingency path and it can preserve the approved P3.2 formula if reconstruction truly recovers the historical as-traded close. The proposal correctly keeps yfinance's emitted normalized `Close` out of `market_prices.close` unless reconstruction passes an evidence gate. 

However, the current proof overstates what the future factor stream means, particularly for spin-offs/distributions, and the proposed persistence semantics conflict with the already-approved canonical-cache architecture.

### MUST-FIX 1 — The “zero PIT leakage because factors are only unit metadata” proof is not valid for spin-offs/distributions

This is the most important issue.

The proposal explicitly shows that Yahoo's factor stream includes not just stock splits/reverse splits but also GE spin-off/distribution pseudo-factors such as 1.281, 1.253 and 1.04. 

But §4 then argues:

> capital factors are **unit metadata (share-count relabeling)** and therefore
> `norm_price × [filed_shares × Π splits] == raw_price × filed_shares`. 

That argument works for a true split:

```text
2:1 split
price basis ÷ 2
share basis × 2
market cap invariant
```

It does **not** work for a spin-off/distribution factor.

A spin-off changes the economic asset represented by the parent share; there is no corresponding mechanical multiplication of the historical parent `shares_outstanding` by `1.281` or `1.253`.

So these statements need separating:

```text
TRUE:
Future corporate-action factors may be usable to mechanically
decode Yahoo's current-basis historical Close back into the
historical tape close.

NOT GENERALLY TRUE:
Every factor is merely a share-unit conversion and therefore
price × filed shares is basis-invariant under that factor.
```

Fortunately, you don't need the second claim.

The architecture should instead say:

> **Reconstruction is approved only as a deterministic decoding of a provider-transformed historical price into an independently verifiable historical observable. Its validity comes from reconstruction equivalence to the as-traded tape price, not from assuming every provider capital factor is share-unit metadata.**

Then PIT reasoning becomes much cleaner:

```text
Historical raw close at D was observable at D.

The later factor stream is being used only to recover that
already-observable historical datum from a vendor's transformed
representation.

Acceptance therefore depends on proof that:
reconstructed_close(D) == independently observed raw_close(D)
within the approved reconstruction tolerance.
```

Do not claim economic basis invariance for spin-off factors.

---

### MUST-FIX 2 — Do not change `market_prices` from canonical upsert cache to append-only persistence

The proposal says reconstructed rows become append-only and:

> once written, rows are never rewritten by later factor corrections. 

That conflicts with the approved P3 market-price architecture, where `market_prices` is an **idempotent canonical cache** and provider corrections can update canonical observations.

It also creates a practical schema problem. If the existing key remains:

```text
(ticker, price_date, source)
```

you cannot append a second corrected version without changing the identity model.

More importantly, if a provider corrects an erroneous factor and that proves yesterday's reconstructed raw close was wrong, preserving the wrong close forever is not desirable simply because it was previously retrieved.

Keep:

```text
market_prices
    = current canonical best reconstruction
    = upsertable
```

If you want data-vintage auditing, introduce a **separate immutable reconstruction/audit table**.

For example:

```text
market_prices
    canonical reconstructed raw close

market_price_reconstruction_history
    ticker
    price_date
    provider
    provider_version
    normalized_close
    reconstruction_factor
    factor_set_hash
    reconstructed_close
    retrieved_at
```

Then:

```text
provider correction
→ audit history preserved
→ canonical row revalidated/upserted
```

This matches the project's earlier distinction between a canonical cache and immutable ingestion history.

---

### MUST-FIX 3 — Persist the actual corporate-action factor set, not only product/count/provenance

The proposal suggests storing per row:

```text
factor product
factor event count
factor-stream provenance
```



That's insufficient for deterministic forensic reconstruction.

These two chains could have the same product/count but very different meaning:

```text
4.0

vs

1.25 × 3.2
```

And with spin-offs/distributions, the event identity matters even more.

I recommend making corporate actions a first-class dataset:

```text
market_corporate_actions

ticker
provider_symbol
ex_date
factor
provider_event_type
canonical_event_class
source
source_version
retrieved_at
event_id / source_event_id if available
```

Then each reconstructed price can persist something like:

```text
close_basis = RECONSTRUCTED_RAW

normalized_close
reconstruction_factor
factor_event_count
factor_set_hash
reconstruction_provider
reconstruction_version
reconstructed_at
```

The hash/version points back to the exact factor-set snapshot used.

That gives you:

```text
raw output
+
original normalized input
+
exact transformation lineage
```

which is the level of reproducibility this project has been trying to maintain.

I would put this inside the provider/reconstruction boundary, not inside generic valuation code.

---

### MUST-FIX 4 — G2/G3 validation must distinguish event classes; a “split calendar” is insufficient

G2 proposes checking the factor stream against an external **split calendar**, while the proposal's own empirical evidence says the stream contains:

* splits;
* reverse splits;
* spin-offs;
* distributions. 

A split calendar cannot establish completeness for spin-off/distribution pseudo-factors.

The validation contract should be stratified:

```text
Event class A:
ordinary split

Event class B:
reverse split

Event class C:
stock distribution / stock dividend if represented

Event class D:
spin-off / special distribution / provider pseudo-factor

Event class E:
other factor type encountered in the provider stream
```

For every event class that the adapter accepts, you need either:

```text
independent corporate-action evidence
```

or:

```text
independent historical raw-close evidence
```

If an event class cannot be independently validated:

```text
ticker/date range = reconstruction unsupported
```

—not “best effort”.

Also revise this proposed G2 condition:

> reconstructed series must exhibit a step at every recorded factor date. 

A real market can move on the ex-date. You should validate **reconstruction against independently observed raw prices**, not require an ideal mathematical step ratio across consecutive closes.

For simple splits, the ratio is a useful sanity check. It should not be the universal acceptance oracle.

---

## Reviewer rulings on the requested decisions

### 1. Reopen architecture for reconstruction?

**YES, conditionally.**

The proposal supplies enough evidence to justify reopening P3 architecture rather than abandoning the free-provider path outright. The reported yfinance behavior means the original direct-raw provider contract cannot simply proceed unchanged. 

But reconstruction should remain a **provider-specific decoding strategy**, not become general valuation methodology.

### 2. Canonical basis choice

Choose:

```text
RECONSTRUCTED AS-TRADED RAW CLOSE
```

not a capital-adjusted-entity basis.

That preserves the already-approved P3.2 contract:

```text
market_cap =
    historical raw close
    × PIT as-filed shares_outstanding
```

and avoids reopening every valuation denominator and historical share basis. 

### 3. Where reconstruction belongs

I agree with the proposal's direction, with one refinement:

```text
provider-specific reconstruction layer
inside the marketdata adapter boundary
```

The rest of the system should receive:

```text
close = reconstructed raw close
close_basis = reconstructed_raw
```

It should **not** know yfinance's normalization quirks.

But preserve the normalized provider input + action lineage for auditability.

So conceptually:

```text
YFinance API
    ↓
YFinance adapter
    ↓
provider normalized close
+ provider factor stream
    ↓
YFinance reconstruction/validation
    ↓
canonical raw close
    ↓
MarketPriceStore
```

Not:

```text
generic storage layer invents yfinance reconstruction
```

### 4. G3 tolerance and G2 sample size

I would **not approve the universal 0.5% tolerance yet**.

The proposal itself shows qualitatively different event types. 

Require an R0 calibration study first, then freeze event-class tolerances.

At minimum the calibration set should intentionally contain:

```text
ordinary forward splits
reverse splits
spin-off/distribution pseudo-factors
multiple-event histories
```

Do not use a random-N sample alone.

A useful task-spec formulation would be:

```text
R0 must build a stratified validation set containing all
supported corporate-action classes observed in the universe.

For each class report:
    event count tested
    absolute reconstruction error
    relative reconstruction error
    max error
    p95 error
    source of independent raw-close evidence

The approved tolerance is frozen only after this evidence is reviewed.
```

This is stronger than arbitrarily choosing `N=20` or `0.5%`.

### 5. Persisted schema delta

Approve a schema change, but **not only**:

```text
close_basis
factor_product
factor_count
factor provenance
```

Use a two-layer design:

```text
market_prices
    canonical current reconstruction

market_corporate_actions
    event-level factor lineage
```

Optionally add an immutable reconstruction audit table if retaining past vendor vintages matters.

---

## SHOULD-FIX — rename the factor terminology

The proposal repeatedly calls these `Stock Splits` factors while demonstrating that the stream contains spin-off/distribution adjustments. 

Inside your own architecture, call them something neutral like:

```text
capital_adjustment_factor
provider_capital_event
```

and preserve the raw provider field name only as provenance.

Otherwise somebody later will assume:

```text
factor == split ratio
```

which the proposal has already disproved.

---

## SHOULD-FIX — define unsupported reconstruction explicitly

Add a state such as:

```text
RECONSTRUCTION_UNVERIFIED
```

or:

```text
price_status = RECONSTRUCTION_UNAVAILABLE
```

when:

* factor stream is incomplete;
* event class unsupported;
* symbol history ambiguous;
* independent verification fails;
* factor provenance unavailable.

Do not collapse these into ordinary `MISSING_PRICE`.

A price exists; the problem is that its raw basis cannot be established safely.

---

## PASS — important parts that should remain

**Provider `Close` is not silently relabelled raw.** The proposal explicitly preserves the R0.3 failure and requires reconstruction evidence before `PriceSemantics(close="raw")` can be declared. 

**P3.2 formulas stay unchanged.** That is the right design goal; reconstruction belongs below valuation rather than infecting valuation formulas. 

**Version-specific semantics are recognized.** Re-verifying the provider's normalization behavior on every pinned provider version is necessary. 

**The alternate-provider path remains open.** Reconstruction is being proposed as a contingency, not asserted to be superior to a true raw feed. 

**`methodology_version = P1.0` can remain unchanged.** This changes source-data reconstruction/provenance, not P1/P2 ranking methodology or P3 valuation formulas. 

---

## Final gate

| Contract                                            | Result                           |
| --------------------------------------------------- | -------------------------------- |
| Architecture may reopen for reconstruction          | **PASS**                         |
| Reconstruction as contingency path                  | **PASS**                         |
| Provider Close used directly as raw                 | **REJECTED / remains forbidden** |
| Canonical basis = reconstructed raw                 | **PASS**                         |
| P3.2 formulas unchanged                             | **PASS**                         |
| Reconstruction inside provider boundary             | **PASS**                         |
| Split reconstruction logic                          | **PASS in principle**            |
| Spin-off factor treated as mere share-unit metadata | **MUST-FIX**                     |
| PIT argument as currently written                   | **MUST-FIX**                     |
| Canonical cache changed to append-only              | **MUST-FIX**                     |
| Exact factor lineage persistence                    | **MUST-FIX**                     |
| Event-class validation                              | **MUST-FIX**                     |
| Universal 0.5% tolerance                            | **NOT YET APPROVED**             |
| P1.0 methodology freeze                             | **PASS**                         |
| **Architecture amendment gate**                     | **HOLD**                         |

### Send back to Devin / PM

> **P3 Corporate-Action Reconstruction Proposal v1 — HOLD, but reconstruction is approved in principle as a viable contingency architecture.**
>
> The preferred canonical result is **reconstructed historical as-traded raw close**, so P3.2 can retain `market_cap = close_asof × PIT shares_outstanding` unchanged. Reconstruction should live inside the provider-specific market-data adapter boundary; generic valuation code must remain unaware of yfinance adjustment behavior.
>
> Four architecture corrections are required before issuing P3 architecture v0.5:
>
> **1. Rewrite the PIT proof.** Do not characterize every Yahoo capital factor as share-unit metadata or claim `price × shares` basis invariance for spin-off/distribution pseudo-factors. That reasoning is valid for splits but not generally for spin-offs. Instead define reconstruction as deterministic decoding of a provider-transformed historical series back to an independently observable historical tape close. Its validity is established by reconstruction equivalence to independent raw-close evidence.
>
> **2. Preserve the canonical-cache architecture.** `market_prices` remains the current canonical, upsertable reconstructed price cache. Do not make it append-only or preserve a known-wrong reconstruction after a provider correction. If data-vintage history is required, use a separate immutable reconstruction/audit table.
>
> **3. Persist exact transformation lineage.** Factor product/count alone are insufficient. Add a first-class corporate-action/factor dataset (or equivalent event-level lineage) and persist reconstruction metadata such as normalized input close, reconstruction factor, event count, factor-set hash/version, provider, provider version and retrieval time.
>
> **4. Make validation event-class aware.** A split calendar cannot validate a stream that also contains reverse splits, spin-offs and distributions. Build a stratified validation set across every supported event class and verify reconstructed values against independent raw-price/corporate-action evidence. Do not require a universal idealized price step across every event date.
>
> Do **not** freeze the proposed universal `≤0.5%` G3 tolerance yet. First run a stratified R0 calibration and report reconstruction-error distributions by event class; then freeze tolerances in the amended architecture/task spec.
>
> Also rename internal factor terminology from “split factor” to a neutral concept such as `capital_adjustment_factor`, and define an explicit `RECONSTRUCTION_UNVERIFIED/UNAVAILABLE` state rather than misclassifying basis failures as `MISSING_PRICE`.
>
> **After these corrections, submit the P3 architecture amendment/v0.5 for final gate review.**
