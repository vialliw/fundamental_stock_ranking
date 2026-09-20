## Verdict: **HOLD — v6 closes all review-05 findings, but 2 final architecture contradictions remain**

I confirm the **four review-05 MUST-FIX items and the DECIMAL R0 check are genuinely resolved**. Event identity now exists, the hash payload is closed, invalidation uses dependency closure, and the canonical close/status matrix prevents an unverified reconstruction from leaking into valuation. 

I am **not reopening any previous findings**.

The remaining two issues are new and arise from the v6 identity/classification design itself.

---

# MUST-FIX 1 — Stable lineage identity and deterministic `factor_set_hash` are currently contradictory

§7.2 requires:

```text
event_identity MUST remain stable across corrections
to factor, ex_date and classification.
```

For yfinance, it proposes:

```text
yf:<provider_symbol>:<first_observed_ex_date>:<ord>
```

and later observations are matched to an existing event only when their `ex_date` falls within a declared matching window. A no-match becomes a new identity. 

At the same time, §7.4 puts that `event_identity` directly inside `factor_set_hash` and requires two independent implementations given the same event set to generate the same digest. 

Those requirements don't coexist safely.

### Problem A — correction beyond the matching window

Suppose:

```text
first observation:
    ex_date = 2026-06-10
    event_identity = yf:XYZ:2026-06-10:1

provider correction:
    ex_date = 2026-06-15
```

If 5 days is outside the adapter's matching window:

```text
no match
→ new event_identity
```

But the architecture simultaneously says identity must survive an `ex_date` correction.

### Problem B — clean rebuild reproducibility

Consider two clean databases ingesting the same final event set.

`first_observed_ex_date` and `ord` are ingestion-history concepts. If discovery order differs, the same economic event can obtain a different identifier.

Then:

```text
same canonical economic factor set
+
different event_identity
=
different factor_set_hash
```

contradicting the cross-implementation hash contract.

### Recommended fix: separate **lineage identity** from **snapshot/hash identity**

These serve different purposes and should not be the same field.

For example:

```text
event_lineage_id
    stable internal identity used to connect observations/corrections
    over time

event_snapshot_identity
    deterministic representation of the CURRENT canonical event
    used for factor-set serialization/hashing
```

Then:

```text
market_corporate_actions PK:
    (ticker, source, event_lineage_id)
```

`event_lineage_id` may be a persisted surrogate where the provider supplies no stable source ID.

But `factor_set_hash` must **not depend on an ingestion-order-dependent surrogate**.

A simpler alternative is to remove lineage identity from the factor-set payload entirely and hash the complete deterministic current event semantics:

```text
ex_date
canonical_event_class
canonical factor
classification_status
classification_version
```

plus a deterministic duplicate discriminator if identical same-date events genuinely need disambiguation.

The exact solution is up to the architect, but freeze this invariant:

> **Lineage identity tracks an event through corrections. Factor-set identity represents the deterministic current canonical factor snapshot. The latter must be reproducible from the snapshot itself and must not depend on first-observation order.**

Also freeze the yfinance matching-window value/algorithm at task-spec time; currently “declared matching window” has no actual contract.

---

# MUST-FIX 2 — `UNVERIFIED` classification is persisted but its reconstruction eligibility is undefined

The architecture now carefully persists:

```text
classification_status =
    CONFIRMED | UNVERIFIED
```



And §9.4 declares reconstruction unavailable for:

* `OTHER`;
* `UNKNOWN`;
* ambiguous history;
* failed verification;
* missing provenance;
* stale factor sets.

But it does **not explicitly state that an event with**:

```text
canonical_event_class = FORWARD_SPLIT
classification_status = UNVERIFIED
```

is forbidden from contributing to a `VALID` reconstruction. 

That's a dangerous gap because §8 explicitly contemplates provider classification information whose semantics may be undocumented and therefore `UNVERIFIED`. 

Freeze the eligibility rule.

I recommend:

```text
An event may participate in a VALID reconstructed factor set only when:

classification_status == CONFIRMED
AND
canonical_event_class is in the production-qualified whitelist
AND
that class has passed its R0 calibration/tolerance gate
AND
factor provenance is complete.
```

Therefore:

```text
UNVERIFIED event in factor set
→ dependent rows reconstruction_status = UNAVAILABLE
```

regardless of whether someone tentatively labelled it `FORWARD_SPLIT`, `REVERSE_SPLIT`, etc.

I'd go one step further and freeze useful invariants:

```text
UNKNOWN
    → classification_status = UNVERIFIED

OTHER
    → classification_status = CONFIRMED
      (we know what it is, but decoding is unsupported)

production-qualified semantic class
    → may be VALID only when classification_status = CONFIRMED
```

This makes the forensic model internally coherent.

---

# REQUIRED CLEANUP — `normalized_close` should not be mandatory for native-RAW providers

The canonical matrix currently says:

```text
RAW / NOT_REQUIRED:
    close             non-NULL
    normalized_close  non-NULL
```



But a future provider with a genuine native raw close does not necessarily have a concept of `normalized_close`.

Requiring one would force the adapter either to:

```text
normalized_close = close
```

which misrepresents its semantics, or manufacture a field only to satisfy the schema.

Use:

| `close_basis`     | reconstruction | `close`  | `normalized_close`                            |
| ----------------- | -------------- | -------- | --------------------------------------------- |
| RAW               | NOT_REQUIRED   | required | **optional / NULL allowed**                   |
| RECONSTRUCTED_RAW | VALID          | required | required                                      |
| RECONSTRUCTED_RAW | UNAVAILABLE    | NULL     | required if provider transformed price exists |

This does not affect the yfinance path but keeps the abstraction honest for future raw providers.

---

# Review-05 closure assessment

### MF1 — canonical event identity

**PARTIALLY CLOSED.**

An event identity/key now exists and naive `(ticker, ex_date, factor)` identity is correctly forbidden. 

The remaining issue is the newly exposed conflict between history-stable lineage identity and deterministic hashing.

### MF2 — closed hash schema

**CLOSED.**

The payload, field order, UTF-8 encoding, compact JSON representation, null/empty handling, decimal representation and digest format are now explicit. 

That's strong enough for golden-vector tests.

### MF3 — dependency closure

**CLOSED.**

The general closure rule plus old/new ex-date union and supported↔unsupported classification transitions are correctly specified. 

### MF4 — canonical state matrix

**CLOSED**, subject only to the native-RAW `normalized_close` cleanup.

Most importantly:

```text
RECONSTRUCTED_RAW + UNAVAILABLE
→ close = NULL
```

is now frozen. 

That's exactly the safety property needed for P3.2.

### DECIMAL(38,18) sufficiency

**CLOSED architecturally.**

R0 now measures actual observed precision and refuses rounding if the representation is insufficient. 

---

# Strong PASS — reconstruction architecture

The core design is now mature:

```text
provider transformed close/events
        ↓
provider-specific reconstruction
        ↓
classification + calibration gates
        ↓
verified as-traded close
        ↓
canonical market_prices
        ↓
unchanged P3.2 valuation
```



The bounded reconstruction:

```text
D < E.ex_date <= V
```

with event retrieval extending beyond the requested price window is also now well defined and regression-testable. 

The PIT justification remains correct: this is decoding back to an independently observable historical tape price rather than adding future economic information to the historical valuation. 

And P3.2 plus `methodology_version = P1.0` remain isolated from this provider-specific reconstruction change. 

---

## Final gate

| Contract                                        | Result                       |
| ----------------------------------------------- | ---------------------------- |
| All pre-review-05 issues                        | **CLOSED**                   |
| Normalization cutoff `V`                        | **PASS**                     |
| Horizon regression contract                     | **PASS**                     |
| Forensic decimal representation                 | **PASS**                     |
| Closed hash serialization                       | **STRONG PASS**              |
| Dependency-closure invalidation                 | **PASS**                     |
| Canonical state matrix                          | **PASS**                     |
| Event-class vocabulary                          | **PASS**                     |
| Class-D production gate                         | **PASS**                     |
| Stable canonical event lineage                  | **PASS IN PRINCIPLE**        |
| Lineage identity vs deterministic hash identity | **MUST-FIX**                 |
| `UNVERIFIED` event eligibility                  | **MUST-FIX**                 |
| Native-RAW `normalized_close` semantics         | **CLEANUP REQUIRED**         |
| P3.2 formulas unchanged                         | **PASS**                     |
| P1.0 methodology freeze                         | **PASS**                     |
| **Architecture v0.5 gate**                      | **HOLD — 2 final contracts** |

### Send back to Devin / PM

> **P3 Corporate-Action Reconstruction Proposal v6 — HOLD for two final architecture contracts. All prior review findings are otherwise CLOSED and must not be re-opened.**
>
> **1. Separate event lineage identity from deterministic factor-snapshot identity.** The current yfinance fallback (`first_observed_ex_date + ord` plus a matching window) can provide persisted lineage, but it is ingestion-history dependent and therefore cannot safely be the identifier inside a factor hash that promises cross-implementation determinism. It also conflicts with the requirement that identity survive arbitrary ex-date corrections when a correction falls outside the matching window. Freeze separate concepts: a stable `event_lineage_id` for correction/upsert history, and a deterministic current-event representation for `factor_set_hash` (or remove lineage identity from the hash and hash complete deterministic event semantics). Also pin the yfinance matching algorithm/window in the P3.1 task spec.
>
> **2. Freeze classification eligibility.** A reconstructed factor set may be `VALID` only when every participating event has `classification_status = CONFIRMED`, belongs to a production-qualified event class, has passed that class's calibration/tolerance gate, and has complete provenance. Any `UNVERIFIED` participating event must make its dependent rows `reconstruction_status = UNAVAILABLE`, even if it carries a tentative supported-class label. Recommended invariants: `UNKNOWN → UNVERIFIED`; `OTHER → CONFIRMED but unsupported`.
>
> Required cleanup: for a native raw provider, `RAW + NOT_REQUIRED` should require non-NULL `close` but allow `normalized_close = NULL`; normalized close is reconstruction provenance, not a universal provider field.
>
> **After those two contracts and the small matrix cleanup are incorporated, the reconstruction amendment should be ready for architecture v0.5 approval without another broad redesign.**
