## Verdict: **HOLD — v5 closes all review-04 items, but 4 final deterministic-contract gaps remain**

I confirm the **four review-04 MUST-FIX items, the status-field cleanup, and both SHOULD-FIX items are materially resolved** in v5. The normalization horizon `V`, forensic decimal representation, correction invalidation, semantic event classes, orthogonal statuses, reusable factor-set store, and class-D gating are all now present. 

I would **not reopen any of those issues**.

What remains is implementation determinism around event identity, hash contents, invalidation scope, and the canonical-row state matrix. These are narrower than the prior rounds, but I would freeze them before declaring architecture v0.5 approved.

---

# MUST-FIX 1 — `market_corporate_actions` has no canonical event identity / upsert key

§7.2 defines an upsertable canonical event table, but unlike `market_prices`, it never defines the event's unique identity. 

That matters because you now require corrections to:

* update an existing event;
* retain immutable history;
* identify dependent reconstructed rows;
* distinguish a correction from a newly discovered event.

You cannot do that deterministically without saying what makes two provider events “the same event.”

`source_event_id` is listed, but the spec does not say it is always available or make it the key.

Freeze something like:

```text
Canonical event identity:

if provider supplies a stable source_event_id:
    (ticker, source, source_event_id)

otherwise:
    deterministic provider-specific event_identity
    defined and versioned by the adapter
```

If yfinance does **not** provide a stable ID, don't casually use:

```text
(ticker, ex_date, factor)
```

because changing either `ex_date` or factor would make a correction look like a new event.

I recommend introducing:

```text
event_identity
event_identity_method
event_identity_version
```

with a contract that identity remains stable across a correction to the event's mutable attributes.

Then:

```text
market_corporate_actions
PRIMARY KEY (ticker, source, event_identity)
```

or equivalent.

Without this, §7.5's “event correction” semantics aren't implementable consistently.

---

# MUST-FIX 2 — `factor_set_hash` still lacks an exact hashed field set and NULL encoding

The numeric canonicalization is now good. Binary `DOUBLE` is no longer forensic truth, and factors are canonicalized from authoritative decimal representation. 

But §7.4 currently says:

```text
events sorted by (...)
canonical JSON: fixed key order
provider/version/reconstruction_version/cutoff included
```

without enumerating **exactly which event fields** are inside each hashed event object. 

Two implementers could legitimately choose:

```json
{
  "ex_date": "...",
  "canonical_event_class": "...",
  "factor": "4"
}
```

versus:

```json
{
  "ex_date": "...",
  "canonical_event_class": "...",
  "factor": "4",
  "source_event_id": "...",
  "classification_version": "..."
}
```

and obtain different hashes while both believing they satisfy v5.

Freeze the payload exactly, for example:

```text
factor_set_hash payload:

{
  schema_version,
  ticker,
  provider,
  provider_version,
  reconstruction_version,
  normalization_cutoff,
  events: [
    {
      event_identity,
      ex_date,
      canonical_event_class,
      capital_adjustment_factor_decimal_canonical,
      classification_status,
      classification_version
    }
  ]
}
```

The precise fields are your architecture choice; the important requirement is that the list be **explicit and closed**.

Also freeze:

```text
NULL encoding
empty event set encoding
UTF-8
JSON separators/whitespace
boolean representation if any
```

Then the claim:

> two implementations hashing the same event set MUST produce the same hash

becomes testable rather than aspirational. 

---

# MUST-FIX 3 — Correction invalidation is incomplete for non-factor changes and `ex_date` moves

§7.5 is much better, but its affected interval is still framed around a changed event E:

```text
price_date < E.ex_date
```



Yet the same section says invalidation applies to:

* factor changes;
* `ex_date` changes;
* classification changes;
* provider normalization semantics changes;
* `reconstruction_version` changes.

Those don't all have the same dependency scope.

### Ex-date correction

Suppose:

```text
old ex_date = June 10
new ex_date = June 12
```

The safe affected interval is based on the **union of old and new dependency sets**, not only the new ex-date.

Freeze:

```text
affected_rows =
    rows dependent on OLD canonical event
    UNION
    rows dependent on NEW canonical event
```

### Classification change

If a previously supported event becomes `UNKNOWN`/`OTHER`, every row depending on it must become `UNAVAILABLE`.

If the reverse occurs, those rows become eligible for revalidation/reconstruction.

### Provider semantics / reconstruction-version change

There is no single event `E`.

The affected scope may be:

```text
all reconstructed rows for
(provider, provider_version/reconstruction_version scope)
```

or a narrower explicitly proven scope.

The architecture should define that.

A cleaner general rule is:

```text
Whenever any dependency participating in factor_set_hash semantics changes:

1. determine rows whose expected factor_set_hash could change;
2. stage re-derivation for the complete dependency closure;
3. validate;
4. atomically publish;
5. no VALID row may retain a stale hash.
```

Then define event-specific optimization separately.

---

# MUST-FIX 4 — Freeze the canonical state matrix for `close`, `close_basis`, and `reconstruction_status`

The status separation is now correct:

```text
price_status
close_basis
reconstruction_status
```



But the spec never says what happens to the actual canonical `close` when reconstruction is `UNAVAILABLE`.

That is important because `close` is the valuation-critical field.

You need an invariant table such as:

| close_basis         | reconstruction_status | `close`                                   |
| ------------------- | --------------------- | ----------------------------------------- |
| `RAW`               | `NOT_REQUIRED`        | non-NULL raw close                        |
| `RECONSTRUCTED_RAW` | `VALID`               | non-NULL verified reconstructed raw close |
| `RECONSTRUCTED_RAW` | `UNAVAILABLE`         | **NULL**                                  |
| anything else       | incompatible          | fail invariant                            |

I strongly recommend:

```text
RECONSTRUCTED_RAW + UNAVAILABLE
→ close = NULL
→ normalized_close may remain populated
```

Otherwise a downstream consumer that forgets to check `reconstruction_status` could accidentally consume a known-unverified value as a raw close.

Also freeze impossible combinations, e.g.:

```text
RAW + VALID                  invalid
RAW + UNAVAILABLE            invalid
RECONSTRUCTED_RAW + NOT_REQUIRED invalid
```

This is the same project philosophy you've used elsewhere: make invalid states difficult to represent.

---

# Review-04 closure

### MF1 — normalization horizon `V`

**CLOSED.**

The factor is now explicitly bounded:

```text
D < E.ex_date <= V
```

and event retrieval must extend to `V`, not merely the requested historical price window. The new horizon test is exactly the right regression. 

### MF2 — forensic decimal representation

**CLOSED**, apart from the separate hash-payload issue above.

Provider-exact text, authoritative `DECIMAL`, and computational `DOUBLE` are clearly separated. 

### MF3 — factor correction / republishing

**Substantially CLOSED.**

The hash-consistency invariant, staging, single-transaction canonical publication, and fail-to-`UNAVAILABLE` behavior are correct. 

Only dependency-scope generalization needs freezing.

### MF4 — event-class vocabulary

**CLOSED.**

The semantic names are now much better than A/B/C/D/E, and `OTHER` vs `UNKNOWN` has a legitimate forensic distinction. 

### Status-field cleanup

**CLOSED.**

`RECONSTRUCTION_UNAVAILABLE` is correctly moved into valuation missing reasons instead of overloading `price_status`. 

### Factor snapshot duplication

**CLOSED.**

`market_factor_sets` gives the same immutable forensic guarantee without copying the serialized factor set into every daily reconstruction-history row. 

### Class D qualification

**CLOSED architecturally.**

Framework support is distinct from production qualification, and `SPINOFF_DISTRIBUTION` cannot become production eligible until evidence/calibration/tolerance gates pass. 

---

# Strong PASS — current architecture direction

The provider boundary remains excellent:

```text
provider transformed data
        ↓
provider-specific reconstruction
        ↓
verified canonical raw close
        ↓
generic storage
        ↓
P3.2 valuation
```



P3.2 remains unaffected by yfinance-specific quirks.

The PIT argument also remains correctly framed around recovering a historical observable rather than pretending all future factors are merely share-unit changes. 

And the amendment still leaves P3.2 formulas plus `methodology_version = P1.0` unchanged. 

---

# One SHOULD-FIX — prove `DECIMAL(38,18)` is sufficient during R0

You now say ingestion fails unless provider raw text parses exactly into:

```text
DECIMAL(38,18)
```



That's safe, but P3.1 R0 should report:

```text
maximum integer digits observed
maximum fractional digits observed
number of factors not exactly representable as DECIMAL(38,18)
```

Expected result should be zero failures.

If not, don't round; enlarge/change the canonical representation.

This isn't a reason to hold the architecture by itself because the fail-fast contract already prevents silent precision loss.

---

## Final gate

| Contract                                  | Result                           |
| ----------------------------------------- | -------------------------------- |
| Prior review-04 MF1 `V`                   | **CLOSED**                       |
| Prior MF2 forensic factor representation  | **CLOSED**                       |
| Prior MF3 invalidation architecture       | **CLOSED IN PRINCIPLE**          |
| Prior MF4 semantic event classes          | **CLOSED**                       |
| Orthogonal status fields                  | **CLOSED**                       |
| Immutable reusable factor sets            | **CLOSED**                       |
| Class-D qualification gate                | **CLOSED**                       |
| PIT decode model                          | **STRONG PASS**                  |
| Provider-specific reconstruction boundary | **STRONG PASS**                  |
| Canonical event identity                  | **MUST-FIX**                     |
| Exact hash payload serialization          | **MUST-FIX**                     |
| General dependency invalidation scope     | **MUST-FIX**                     |
| Canonical close/status state matrix       | **MUST-FIX**                     |
| P3.2 formulas unchanged                   | **PASS**                         |
| `methodology_version = P1.0`              | **PASS**                         |
| **Architecture amendment v5**             | **HOLD — final precision round** |

### Send back to Devin / PM

> **P3 Corporate-Action Reconstruction Proposal v5 — HOLD for one final precision round. All review-04 items are confirmed CLOSED and must not be re-opened.**
>
> Four deterministic contracts remain:
>
> **1. Define canonical corporate-action identity.** `market_corporate_actions` is upsertable but has no frozen event identity/key. Define a stable `event_identity` contract that survives corrections to factor/ex-date/classification; use provider `source_event_id` only where it is demonstrably stable. Persist the identity method/version and define the canonical PK.
>
> **2. Freeze the complete `factor_set_hash` payload.** Decimal canonicalization is now correct, but the exact hashed event-field set and NULL/empty serialization remain unspecified. Enumerate the complete canonical JSON schema, ordering, encoding and null/empty rules so two independent implementations necessarily produce the same hash.
>
> **3. Generalize invalidation dependency scope.** For an ex-date correction, recalculate the union of rows dependent on the old and new event. For classification changes, supported↔unsupported transitions must update the complete dependent range. Provider-normalization or `reconstruction_version` changes have no single event E and therefore need an explicitly defined dependency closure, potentially all reconstructed rows in the affected provider/version scope. Preserve the existing stage → validate → atomic-publish contract.
>
> **4. Freeze the canonical state matrix.** Define valid combinations of `close_basis`, `reconstruction_status`, and `close`. Recommended invariant: `RAW/NOT_REQUIRED → close non-null`; `RECONSTRUCTED_RAW/VALID → close non-null`; `RECONSTRUCTED_RAW/UNAVAILABLE → close NULL`, while `normalized_close` may remain available. All other combinations fail validation. This prevents an unverifiable reconstruction from being consumed accidentally as the valuation close.
>
> SHOULD-FIX for P3.1 R0: prove that every observed provider factor is exactly representable by `DECIMAL(38,18)`; report maximum precision and fail rather than round if the assumption is false.
>
> **After these four contracts are added, resubmit for the final architecture-v0.5 gate. No previous reconstruction findings need another review.**
