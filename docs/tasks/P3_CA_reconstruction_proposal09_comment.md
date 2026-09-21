## Verdict: **HOLD — v9 closes review-08, but introduces 2 final policy-versioning data-model contradictions**

The review-08 findings are materially closed: reconstruction validity is now policy-versioned, policy changes trigger revalidation, and corporate-action history has explicit lifecycle tombstones. 

I am **not reopening any earlier reconstruction findings**.

The two remaining issues are both in the new policy-versioning implementation contract.

---

## MUST-FIX 1 — `market_factor_sets` cannot be immutable and keyed only by `factor_set_hash` while also storing policy identity

v9 defines:

```text
market_factor_sets
    factor_set_hash PK
    ...
    reconstruction_policy_version
    reconstruction_policy_hash
```

while also saying the table is immutable and that a factor-set hash represents the exact event snapshot. 

But policy can change while the factor set does **not** change.

Example:

```text
Factor set:
    AAPL split 4:1
    factor_set_hash = H1

Policy P1:
    FORWARD_SPLIT tolerance = T1
    policy_hash = P1

later

Policy P2:
    FORWARD_SPLIT tolerance = T2
    policy_hash = P2
```

The event snapshot is unchanged:

```text
factor_set_hash = H1
```

Yet v9 would need:

```text
market_factor_sets:

H1 → P1
H1 → P2
```

which is impossible with:

```text
PRIMARY KEY (factor_set_hash)
```

unless the immutable row is overwritten—which the architecture explicitly prohibits.

### Recommended fix

Keep the two immutable concepts separate.

```text
market_factor_sets
    factor_set_hash PK
    canonical_serialized_snapshot
    provider
    provider_version
    reconstruction_version
    normalization_cutoff
    retrieved_at
```

Add:

```text
market_reconstruction_policies
    reconstruction_policy_hash PK
    reconstruction_policy_version
    canonical_serialized_policy
    created_at
```

Then:

```text
market_prices
    factor_set_hash
    reconstruction_policy_hash

market_price_reconstruction_history
    factor_set_hash
    reconstruction_policy_hash
```

If you need to record the fact that a specific factor set was admitted under a particular policy, use a mapping/audit relation:

```text
reconstruction_qualification_history
    factor_set_hash
    reconstruction_policy_hash
    validation_result
    validated_at
```

This preserves the correct conceptual distinction:

```text
factor_set_hash
    = what corporate-action data was used

policy_hash
    = under what validation policy it was accepted
```

Do **not** make policy identity an attribute of the immutable factor-set object itself.

---

## MUST-FIX 2 — `reconstruction_policy_hash` still lacks a closed canonical payload schema

§7.6 says the serialized policy covers **“at minimum”**:

* production-qualified classes;
* tolerances;
* calibration versions;
* eligibility rules;
* boundary convention;
* any other VALID/UNAVAILABLE-affecting config. 

That is conceptually right, but it is not sufficient for a forensic hash.

“at minimum” means two implementations could legitimately serialize different policy objects:

```text
Implementation A:
    whitelist
    tolerances
    calibration versions

Implementation B:
    same fields
    + config description
    + provenance metadata
```

They represent the same effective policy but generate different hashes.

Similarly, ordering is undefined for:

```text
class whitelist
tolerance maps
calibration-version maps
eligibility rule collections
```

The factor-set hash already solved this problem with a fully closed schema and precise serialization contract. 

Do the same for policy.

For example:

```text
{
  "schema_version": "reconstruction-policy-v1",
  "qualified_classes": [
    "FORWARD_SPLIT",
    "REVERSE_SPLIT"
  ],
  "classes": {
    "FORWARD_SPLIT": {
      "tolerance": "...",
      "calibration_version": "...",
      "boundary_rule": "ex_date>D"
    },
    "REVERSE_SPLIT": {
      ...
    }
  },
  "eligibility_rule_version": "..."
}
```

Then freeze:

```text
field set
key order
class ordering
numeric representation
NULL representation
empty collections
UTF-8
compact JSON
SHA-256 lowercase hex
```

The exact schema can differ from my example. The requirement is:

> **The policy payload must be explicit and closed, just like `factor-set-v1`.**

Also add a golden-vector unit test:

```text
known policy object
→ exact canonical JSON
→ exact expected SHA-256
```

Only then is this claim reliable:

> “the hash therefore changes iff any validity-affecting policy changes.” 

---

## REQUIRED CLEANUP — §7.5 general invalidation wording still only mentions factor-set dependencies

The general rule currently begins:

> whenever any dependency participating in `factor_set_hash` semantics changes... 

But policy changes explicitly do **not** necessarily affect `factor_set_hash`.

The table correctly adds policy changes later, and §7.6 correctly says policy changes trigger dependency closure, so this is now just contradictory wording.

Change the general invariant to:

```text
Whenever any dependency participating in either:

1. factor-set/reconstruction semantics, or
2. reconstruction-validity policy

changes, determine the complete affected dependency closure,
stage re-derivation/revalidation, validate, and atomically publish.
```

Then the table beneath it can specialize the scope.

---

## SHOULD-FIX — freeze NULL/applicability semantics for policy fields on native RAW rows

`market_prices` now contains:

```text
factor_set_hash
reconstruction_version
reconstruction_policy_version
reconstruction_policy_hash
```

for the reconstruction architecture. 

But a native provider row:

```text
close_basis = RAW
reconstruction_status = NOT_REQUIRED
```

does not use reconstruction policy at all.

I recommend explicitly freezing:

```text
RAW / NOT_REQUIRED:
    factor_set_hash                = NULL
    reconstruction_factor          = NULL
    factor_event_count             = NULL
    reconstruction_policy_version  = NULL
    reconstruction_policy_hash     = NULL
```

or whatever exact NOT_APPLICABLE representation you prefer.

Don't make future implementations invent different meanings.

---

# Review-08 closure assessment

### Validation-policy versioning

**Conceptually CLOSED.**

This is now the correct validity invariant:

```text
VALID requires:
    current factor_set_hash
    AND
    current reconstruction_policy_hash
```



Policy-change scopes are also appropriately differentiated—for example class dequalification versus newly qualifying a class. 

The remaining issue is only how that policy object is persisted/identified.

### Supersession tombstones

**CLOSED.**

The history model can now distinguish observation/update/removal/supersession and preserve the reason/matching outcome. 

That's enough forensic lifecycle information for the architecture.

---

## Strong PASS — reconstruction architecture itself

At this point the substantive reconstruction design is mature:

* historical raw close is treated as a decoded historical observable, not a future-information signal; 
* factor application is explicitly bounded by `(D,V]`; 
* canonical rows cannot expose an unverifiable reconstructed close; 
* lineage identity is separate from deterministic factor identity;
* ambiguity fails safe instead of merging uncertain events;
* factor snapshots are deterministic and immutable;
* policy changes now invalidate stale `VALID` states;
* unsupported/unverified events produce `UNAVAILABLE`;
* P3.2's valuation formula remains unchanged;
* `methodology_version` remains `P1.0`. 

I see **no remaining objection to corporate-action reconstruction itself**.

---

## Final gate

| Contract                                | Result                                  |
| --------------------------------------- | --------------------------------------- |
| All pre-review-08 findings              | **CLOSED**                              |
| Policy-consistency invariant            | **PASS**                                |
| Policy-change dependency closure        | **PASS**                                |
| Lifecycle tombstones                    | **PASS**                                |
| Policy stored inside factor-set object  | **MUST-FIX**                            |
| Closed deterministic policy-hash schema | **MUST-FIX**                            |
| General invalidation wording            | **CLEANUP**                             |
| Native-RAW policy-field semantics       | **SHOULD-FIX**                          |
| Core reconstruction architecture        | **STRONG PASS**                         |
| P3.2 formulas                           | **PASS**                                |
| `methodology_version = P1.0`            | **PASS**                                |
| **Architecture v0.5 gate**              | **HOLD — policy persistence/hash only** |

### Send back to Devin / PM

> **P3 Corporate-Action Reconstruction Proposal v9 — HOLD only on the new reconstruction-policy persistence/hash contract. All review-08 and earlier reconstruction findings are CLOSED and must not be re-opened.**
>
> **1. Separate immutable factor-set identity from validation-policy identity.** `market_factor_sets` is currently keyed only by `factor_set_hash` but also stores `reconstruction_policy_version/hash`. The same immutable event snapshot can be validated under multiple policy versions without changing `factor_set_hash`, so this schema cannot represent policy evolution without overwriting an immutable row. Keep `market_factor_sets` policy-independent; add an immutable `market_reconstruction_policies` store keyed by `reconstruction_policy_hash`, and have `market_prices` / reconstruction history reference both hashes. If qualification history is needed, use a `(factor_set_hash, policy_hash)` audit/mapping relation.
>
> **2. Freeze the complete canonical policy-hash payload.** §7.6's “at minimum” field list is not deterministic enough for a forensic hash. Define a closed `reconstruction-policy-v1` schema with exact fields, ordering, whitelist/map ordering, numeric representation, NULL/empty semantics, UTF-8 compact JSON and SHA-256 rules, analogous to `factor-set-v1`. Add a golden-vector test.
>
> Required cleanup: broaden §7.5's general invalidation wording from changes to `factor_set_hash` dependencies to changes in either factor/reconstruction semantics **or reconstruction-validity policy**.
>
> SHOULD-FIX: define reconstruction metadata as NULL/not-applicable for native `RAW/NOT_REQUIRED` rows so future providers don't invent inconsistent semantics.
>
> **The reconstruction methodology itself is approved in principle. After these policy-storage/hash corrections, resubmit for the architecture-v0.5 final gate; no broader reconstruction redesign is required.**
