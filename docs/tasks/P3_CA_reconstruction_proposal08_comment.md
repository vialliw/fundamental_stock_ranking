## Verdict: **HOLD — v8 closes the review-07 lineage issues. One final validity-versioning contract remains before architecture v0.5 approval**

I confirm both review-07 MUST-FIX items and the supersession cleanup are now properly resolved. Lineage continuity is no longer overclaimed; date proximity is only candidate generation; uncertain correspondence fails safe; and only active canonical events remain in `market_corporate_actions`. 

I am **not reopening any previous findings**.

The reconstruction architecture itself is now coherent. The remaining blocker is subtler: a row's `VALID` status depends on validation/qualification policy that is **not currently part of the version-consistency/invalidation contract**.

---

# MUST-FIX — Version the reconstruction **validation policy**, not just the factor set

A reconstructed row can currently be `VALID` only when every participating event satisfies:

```text
classification_status = CONFIRMED
AND class is production-qualified
AND class passed R0 calibration/tolerance
AND provenance is complete
```



Good.

But `factor_set_hash` contains:

```text
provider_version
reconstruction_version
normalization_cutoff
event class
factor
classification_status
classification_version
```

while it does **not** contain or otherwise version:

```text
production-qualified class whitelist
per-class reconstruction tolerance
class qualification/calibration version
other reconstruction-validity policy
```



That creates this possible state:

```text
Day 1:
FORWARD_SPLIT tolerance = T1
row passes
reconstruction_status = VALID

Day 30:
tolerance changed to stricter T2
or FORWARD_SPLIT removed from qualified whitelist

factor set unchanged
factor_set_hash unchanged
reconstruction_version unchanged

old canonical row remains VALID
```

Yet under the new policy, it may no longer qualify.

Similarly, `SPINOFF_DISTRIBUTION` may later move from:

```text
framework-supported
→ production-qualified
```

without its event factor changing. 

The hash-consistency invariant in §7.5 only protects dependencies participating in factor-set semantics. 

So **factor integrity is versioned, but reconstruction validity policy is not yet fully versioned.**

### Recommended architecture contract

Two clean solutions are possible. I prefer A.

**A — explicit validation-policy version/hash**

```text
reconstruction_policy_version
or
reconstruction_policy_hash
```

covering at minimum:

```text
production-qualified event classes
per-class tolerances
qualification/calibration versions
reconstruction eligibility rules
boundary convention
any other config that determines VALID vs UNAVAILABLE
```

Persist it in:

```text
market_prices
market_price_reconstruction_history
market_factor_sets or equivalent reconstruction provenance
```

Then freeze:

```text
A canonical row may be RECONSTRUCTED_RAW / VALID only when:

stored factor_set_hash
    == current expected factor_set_hash

AND

stored reconstruction_policy_version/hash
    == current applicable policy
```

Any policy change triggers dependency revalidation.

For example:

```text
tolerance change for FORWARD_SPLIT
→ all reconstructed rows depending on FORWARD_SPLIT events

FORWARD_SPLIT removed from qualified whitelist
→ those rows become UNAVAILABLE

SPINOFF_DISTRIBUTION newly production-qualified
→ its dependent rows become eligible for reconstruction/revalidation
```

**B — make `reconstruction_version` the umbrella version.**

If you want fewer fields, explicitly redefine:

```text
reconstruction_version
```

to version both:

```text
decoding algorithm
+
validation/qualification policy
```

and require a bump whenever a whitelist, tolerance, eligibility rule or other validity-affecting policy changes.

Because `reconstruction_version` is already inside `factor_set_hash`, the existing dependency-closure machinery can then do most of the work automatically. 

Either A or B is acceptable. What is not safe is leaving this dependent on someone remembering manually to revalidate.

---

# REQUIRED CLEANUP — Event removal/supersession should leave an explicit immutable tombstone

The new canonical lifecycle is correct:

> `market_corporate_actions` contains only active events; superseded/removed events are deleted from canonical and retained in immutable history. 

But `market_corporate_action_history` is described as storing:

> every event representation **as retrieved**. 

A disappearance/removal isn't itself an event representation returned by the provider.

For complete forensic history, record the lifecycle action explicitly, e.g.:

```text
history_action:
    OBSERVED
    UPDATED
    SUPERSEDED
    REMOVED
```

with:

```text
retrieved_at
event_lineage_id
reason / matching outcome where applicable
```

That lets a later audit distinguish:

```text
provider no longer reported this event
```

from:

```text
we simply stopped fetching it
```

and from:

```text
we replaced it after deterministic correspondence analysis.
```

This does not require changing reconstruction methodology.

---

# Review-07 closure

### MF1 — lineage invariant versus removal/addition

**CLOSED.**

The architecture now claims lineage stability only when same-event correspondence can actually be established. Otherwise it uses supersession/new lineage and relies on dependency closure for correctness. 

That's the right contract.

### MF2 — nearby-event fuzzy matching

**CLOSED.**

Date proximity is explicitly insufficient; corroborating evidence is required, and an ambiguous relationship cannot silently merge events. 

This is substantially safer than the prior ±N rule.

### Canonical supersession lifecycle

**CLOSED conceptually**, with only the immutable tombstone cleanup above.

Active stale/replacement events can no longer coexist in the factor snapshot. 

---

# Strong PASS — lineage no longer affects deterministic reconstruction

The separation is now clean:

```text
event_lineage_id
    operational/audit identity
    may depend on ingestion history

factor_set_hash
    deterministic current snapshot
    independent of ingestion history
```



And the factor-set serialization completely excludes lineage identity while retaining deterministic multiplicity through `dup_ord`. 

That resolves the central problem from v6/v7.

---

# Strong PASS — fail-safe ambiguity handling

This is particularly good:

```text
unique same-event correspondence cannot be established
→ DO NOT MERGE

if old/new lifecycle itself cannot be established safely
→ UNKNOWN
→ dependent reconstruction UNAVAILABLE
```



That matches this project's broader rule: ambiguity must reduce coverage, not silently invent certainty.

---

# Strong PASS — all core reconstruction contracts are now mature

The following are ready for architecture v0.5 once the policy-version issue is resolved:

* decoding to independently observable historical raw price; 
* bounded `(D,V]` reconstruction and post-price-window event coverage; 
* canonical state matrix that prevents unverified close consumption; 
* authoritative decimal factor representation;
* deterministic immutable factor-set serialization; 
* atomic dependency-closure invalidation; 
* `CONFIRMED`/qualified/calibrated-only reconstruction eligibility; 
* class-specific calibration rather than guessed universal tolerance; 
* P3.2 formulas unchanged and `methodology_version = P1.0`. 

---

## Final gate

| Contract                             | Result                                         |
| ------------------------------------ | ---------------------------------------------- |
| All pre-review-07 findings           | **CLOSED**                                     |
| Lineage stability contract           | **PASS**                                       |
| Candidate matching vs event identity | **PASS**                                       |
| Ambiguous-event fail-safe behavior   | **STRONG PASS**                                |
| Canonical active-event lifecycle     | **PASS**                                       |
| Deterministic factor hash            | **STRONG PASS**                                |
| Dependency closure                   | **PASS**                                       |
| Reconstruction eligibility           | **PASS**                                       |
| Validation-policy versioning         | **MUST-FIX**                                   |
| Removal/supersession tombstone       | **REQUIRED CLEANUP**                           |
| P3.2 formula isolation               | **PASS**                                       |
| `methodology_version = P1.0`         | **PASS**                                       |
| **Architecture v0.5 gate**           | **HOLD — one final validity-version contract** |

### Send back to Devin / PM

> **P3 Corporate-Action Reconstruction Proposal v8 — HOLD for one final architecture contract. All review-07 and earlier findings are otherwise CLOSED and must not be re-opened.**
>
> **MUST-FIX — version reconstruction validity policy.** A row's `VALID` state depends not only on its factor set but also on the production-qualified class whitelist, per-class calibration/tolerance, qualification state and eligibility rules. Those policy inputs are currently outside the factor-set/hash-consistency contract, so a tolerance/whitelist change could leave previously persisted rows incorrectly `VALID` even though their factor set is unchanged.
>
> Freeze either:
>
> **A.** a persisted `reconstruction_policy_version/hash` covering all validity-affecting policy, with a policy-consistency invariant and dependency-closure revalidation on change; **or**
>
> **B.** explicitly redefine `reconstruction_version` as the umbrella version for both decoding algorithm and validation/qualification policy, and require it to change whenever class whitelist, class tolerance, calibration qualification, eligibility rules, boundary semantics or another `VALID/UNAVAILABLE`-affecting policy changes.
>
> Policy changes must revalidate the affected dependency closure: removing a class from qualification can turn rows `UNAVAILABLE`; newly qualifying a class can make rows eligible; tolerance changes require re-evaluation.
>
> **Required cleanup:** when a canonical event is superseded or removed, append an explicit immutable lifecycle/tombstone record (`OBSERVED/UPDATED/SUPERSEDED/REMOVED` or equivalent) to `market_corporate_action_history`. Retaining the prior retrieved representation alone does not record that the provider later removed/superseded it.
>
> The v8 lineage matching, active-event lifecycle, deterministic hash schema, PIT reconstruction model, status matrix, event qualification rules, dependency closure, and P3.2/P1.0 isolation are approved as written.
>
> **After the policy-version contract and tombstone cleanup are incorporated, this amendment should be ready for architecture v0.5 approval.**
