## Verdict: **HOLD — v7 closes review-06’s two conceptual blockers, but the new yfinance lineage-matching contract has 2 implementation-critical contradictions**

The major v7 changes are directionally correct. Separating `event_lineage_id` from deterministic factor-snapshot identity fixes the prior hashing problem; `UNVERIFIED` events are now explicitly barred from `VALID` reconstruction; and native raw providers no longer need a fabricated `normalized_close`. 

I am **not reopening the earlier reconstruction, PIT, hash, classification, or persistence decisions**. The remaining problem is specifically §7.2's new yfinance lineage-matching mechanism.

---

# MUST-FIX 1 — The contract contradicts itself on ex-date corrections beyond the matching window

§7.2 first freezes this invariant:

```text
Lineage MUST remain stable across corrections to:
    factor
    ex_date
    classification

INCLUDING corrections larger than the matching window.
```



But the yfinance-specific contract later says:

```text
incoming event outside the matching window
    → no match
    → new lineage

ex-date correction beyond matching window
    → removal + addition
```



Those cannot both be true.

If:

```text
old event_lineage_id = yf:ABC:17
old ex_date          = 2026-06-10

provider corrects ex_date → 2026-07-01
```

and this is outside the pinned matching window, the proposed removal/addition path necessarily gives the corrected representation a **different lineage ID**.

That is not necessarily bad. The reconstruction remains correct because §7.5 already recalculates the union of old/new dependency ranges.

So I recommend weakening the lineage promise rather than building increasingly clever fuzzy identity logic:

```text
event_lineage_id is stable across corrections that the
provider adapter can deterministically establish as the same event.

It is NOT required to survive a correction whose event correspondence
cannot be established safely.

If correspondence is uncertain:
    old event → superseded/removed
    new event → new lineage
    dependency union → revalidated
```

Then remove:

> “INCLUDING corrections larger than the matching window”

from the invariant.

This is much safer than pretending the system can always know that two materially different provider records represent the same economic event.

---

# MUST-FIX 2 — The ±window matching rule can merge two genuinely distinct nearby corporate actions

This is more serious than just lineage bookkeeping.

Current proposed yfinance matching:

```text
incoming event matches existing canonical event
iff ex_date lies within ±N trading sessions of
the existing canonical event's current ex_date.
```



Imagine the first ingestion contains:

```text
Event A: June 10
Event B: June 17
```

with a ±10-trading-session window.

Processing A:

```text
no existing event
→ lineage 1
```

Processing B:

```text
June 17 lies within lineage 1's ±10-session window
→ MATCH
→ lineage 1 overwritten
```

You have just merged **two genuine economic events**.

The existing “ambiguous multi-match” protection does not save this case because when Event B arrives there is only one existing candidate.

This can directly corrupt:

```text
factor set
→ reconstruction factor
→ raw close
→ market cap
```

So date proximity must be a **candidate-generation condition only**, never sufficient proof of identity.

Freeze something like:

```text
Date-window proximity MAY identify candidate prior events.

It MUST NOT by itself establish lineage equivalence.

A match requires deterministic corroborating evidence sufficient
to distinguish:
    correction of an existing event
from
    a genuinely new nearby event.

If correspondence cannot be established uniquely:
    do not merge;
    classification/reconstruction for the affected dependent range
    becomes unavailable pending resolution.
```

For yfinance, P3.1 R0 should determine what corroborating evidence is actually available.

Possible evidence may include current/previous stream-set comparison, authoritative event class, factor semantics, external event evidence, or other provider attributes. But **do not prescribe a heuristic now unless R0 proves it safe**.

I would actually avoid freezing `±10 trading sessions` in the architecture entirely. Let P3.1 R0 determine whether a window is useful as a candidate search bound.

---

# REQUIRED CLEANUP — define supersession/removal explicitly in the canonical event table

v7 now relies on a removal/addition path for some event corrections, but `market_corporate_actions` still reads like a table of current canonical events without an explicit lifecycle contract.

You need to say what happens to the old canonical row.

For example:

```text
market_corporate_actions
    contains only CURRENT accepted canonical events

superseded/removed event:
    deleted from canonical table
    but retained permanently in
    market_corporate_action_history
```

or alternatively persist:

```text
canonical_status = ACTIVE | SUPERSEDED
```

Either is fine.

What should **not** happen is for both stale and replacement events to remain active and enter the factor set simultaneously.

This matters because §7.5's dependency closure already correctly handles event removal/new-event discovery. 

---

# Review-06 closure

### MF1 — lineage identity vs deterministic snapshot identity

**Conceptually CLOSED.**

This separation is correct:

```text
event_lineage_id
    history/correction tracking
    may be ingestion-history dependent

factor_set_hash
    deterministic current snapshot
    independent of ingestion order
```



And removing `event_lineage_id` from the hashed payload was the right fix. The deterministic snapshot payload is now based solely on current event semantics plus multiplicity. 

The remaining defect is only **how yfinance assigns/maintains lineage**, not the lineage-vs-hash separation itself.

### MF2 — `UNVERIFIED` eligibility

**CLOSED.**

The rule is now explicit:

```text
VALID requires:
    CONFIRMED classification
    + production-qualified class
    + completed calibration/tolerance gate
    + complete factor provenance

UNVERIFIED
    → dependent reconstruction UNAVAILABLE
```



This is exactly the fail-safe behavior required.

### Native raw cleanup

**CLOSED.**

`RAW / NOT_REQUIRED` now permits `normalized_close = NULL`, while reconstructed paths retain the appropriate transformed-provider provenance. 

---

# Strong PASS — deterministic hash contract

The factor-set hash is now unusually well specified.

It freezes:

* exact root fields;
* exact event fields;
* exclusion of lineage/history IDs;
* deterministic multiplicity with `dup_ord`;
* sort order;
* decimal canonicalization;
* UTF-8;
* compact JSON;
* NULL/empty semantics;
* SHA-256 encoding. 

That is sufficient to create golden hash vectors in P3.1 tests.

I would require at least one such golden-vector test when deriving the task spec.

---

# Strong PASS — state safety

This contract is now exactly right:

```text
RAW + NOT_REQUIRED
    → close present

RECONSTRUCTED_RAW + VALID
    → verified close present

RECONSTRUCTED_RAW + UNAVAILABLE
    → close NULL
```



That protects P3.2 even if downstream code accidentally ignores `reconstruction_status`.

---

# Strong PASS — dependency closure

The invalidation design remains sound: factors, ex-dates, event additions/removals, class transitions, provider semantics, and reconstruction-version changes all have explicit revalidation scopes, and publication remains staged and transactional. 

Keep this unchanged.

---

## Final gate

| Contract                               | Result                           |
| -------------------------------------- | -------------------------------- |
| All pre-review-06 findings             | **CLOSED**                       |
| Lineage vs snapshot separation         | **PASS**                         |
| Deterministic factor-set hashing       | **STRONG PASS**                  |
| `UNVERIFIED` eligibility               | **PASS**                         |
| Native RAW state matrix                | **PASS**                         |
| Dependency closure                     | **PASS**                         |
| PIT decoding model                     | **PASS**                         |
| P3.2 methodology isolation             | **PASS**                         |
| Ex-date correction lineage invariant   | **MUST-FIX**                     |
| Nearby-event fuzzy matching            | **MUST-FIX**                     |
| Canonical event supersession lifecycle | **CLEANUP REQUIRED**             |
| `methodology_version = P1.0`           | **PASS**                         |
| **Architecture v0.5 gate**             | **HOLD — lineage matching only** |

### Send back to Devin / PM

> **P3 Corporate-Action Reconstruction Proposal v7 — HOLD only on the yfinance lineage-matching contract. All previous architecture findings are CLOSED and should not be re-opened.**
>
> **1. Remove the contradiction that `event_lineage_id` must survive all ex-date corrections, including corrections outside the matching window, while the yfinance contract treats an outside-window correction as removal + addition with a new lineage.** Recommended rule: lineage remains stable only when the adapter can deterministically establish that the new representation is the same event. If correspondence cannot be safely established, use supersession/removal + new lineage and rely on the already-approved old/new dependency-union revalidation contract.
>
> **2. Do not use date-window proximity as sufficient event identity.** Two genuine corporate actions may occur within the same ±N-session window; the current rule could merge the second event into the first and corrupt the factor set. The date window may generate candidate matches only. A lineage match requires deterministic corroborating evidence that uniquely distinguishes “correction of this event” from “new nearby event.” If unique correspondence cannot be established, do not merge; fail safe to `UNAVAILABLE` for the affected range. P3.1 R0 should determine what corroborating evidence yfinance actually provides and whether any matching window is useful.
>
> Required cleanup: define the canonical lifecycle for removed/superseded events. `market_corporate_actions` must contain only current active events (or carry an explicit ACTIVE/SUPERSEDED state); stale replaced events must remain only in immutable history and must never coexist as active factor-set inputs.
>
> The v7 lineage-vs-hash separation, deterministic hash schema, `UNVERIFIED → UNAVAILABLE` rule, state matrix, dependency closure, normalization horizon, PIT justification, and P3.2/P1.0 isolation are approved as written.
>
> **After correcting the lineage matching/supersession contract, resubmit for final architecture-v0.5 approval. No broader redesign is required.**
