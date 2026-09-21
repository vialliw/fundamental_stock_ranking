# P3 Architecture Amendment Proposal v10 — External Review

## VERDICT

**APPROVE WITH REQUIRED CLEANUPS** — v10 closes both review-09 MUST-FIX items, the required invalidation-wording cleanup, and the native-RAW NULL-semantics improvement. The corporate-action reconstruction architecture is sound enough to promote into canonical P3 architecture v0.5 after the three precision/governance cleanups below are applied exactly.

This is approval of the **architecture amendment**, not authorization to implement P3.1 or P3.2. P3.1 remains `BLOCKED / NOT IMPLEMENTED` until canonical architecture v0.5 and revised task specs pass their own gates.

## MUST-FIX

None. No remaining defect requires another reconstruction-design round.

## REQUIRED CLEANUPS

### 1. Close the qualification relation and immutable-store invariants

#### What needs precision

v10 correctly separates:

```text
factor_set_hash                 = immutable event-snapshot identity
reconstruction_policy_hash     = immutable validity-policy identity
```

It then introduces `reconstruction_qualification_history`, but currently gives only:

```text
factor_set_hash × reconstruction_policy_hash
    → validation_result, validated_at
```

The relation is called append-only without freezing its key, result vocabulary, foreign keys, or its role in the `VALID` invariant. The immutable `market_factor_sets.retrieved_at` field is also ambiguous when the same hash is encountered during multiple retrievals.

#### Why it matters

Two implementations could disagree about whether a matching policy hash is sufficient for `VALID`, whether a failed/missing qualification record is eligible, and whether a repeat observation overwrites the immutable factor-set row. That would change valuation eligibility and weaken the forensic persistence contract.

#### Exact cleanup contract

Add the following contract to §7.3/§7.5:

```text
market_factor_sets:
    factor_set_hash PRIMARY KEY
    canonical_serialized_snapshot NOT NULL
    provider/provider_version/reconstruction_version/
    normalization_cutoff NOT NULL and consistent with the serialized payload
    created_at NOT NULL = first insertion time

    INSERT-ONLY. Re-encountering the same factor_set_hash is a no-op
    after byte-for-byte payload equality is verified. Retrieval-specific
    timestamps belong in market_price_reconstruction_history; the
    immutable snapshot row is never updated merely because it was seen again.

market_reconstruction_policies:
    reconstruction_policy_hash PRIMARY KEY
    reconstruction_policy_version NOT NULL
    canonical_serialized_policy NOT NULL
    created_at NOT NULL = first insertion time

    INSERT-ONLY. Re-encountering a hash requires byte-for-byte canonical
    payload equality. A stored reconstruction_policy_version on a price or
    history row MUST equal the version resolved by its policy hash.

reconstruction_qualification_history:
    factor_set_hash NOT NULL FK -> market_factor_sets
    reconstruction_policy_hash NOT NULL FK -> market_reconstruction_policies
    validation_result NOT NULL CHECK IN ('PASS', 'FAIL')
    validated_at NOT NULL
    validation_evidence_ref NOT NULL
    PRIMARY KEY (factor_set_hash, reconstruction_policy_hash)

    INSERT-ONLY. Revalidation of the same pair with the same result is a
    no-op; a different result requires a new factor-set hash or policy hash
    because some validity-affecting dependency changed.

RECONSTRUCTED_RAW / VALID additionally requires:
    a matching qualification row with validation_result = 'PASS'.

A missing or FAIL qualification may never produce VALID; the dependent row
is UNAVAILABLE (or is not published) under the existing atomic-publish rule.
```

Also state explicitly that `market_prices.factor_set_hash` and
`market_prices.reconstruction_policy_hash`, whenever non-NULL, are foreign
keys to the two immutable stores.

### 2. Make the frozen policy example fully concrete

#### What needs precision

The `reconstruction-policy-v1` example still uses:

```json
"REVERSE_SPLIT": { "...": "same shape" }
```

and type-union notation such as:

```text
"<canonical decimal>" | null
```

inside a block marked `json`. The surrounding prose is substantively closed, but the displayed object is not itself a valid canonical JSON example and does not explicitly repeat the inner class-object key order.

#### Exact cleanup contract

Replace that block with either:

1. one complete, valid concrete JSON policy object containing both class entries; or
2. a clearly labeled schema/pseudocode block plus a separate valid canonical golden-vector JSON example.

Freeze the inner class-object key order exactly as:

```text
tolerance_abs, tolerance_rel, calibration_version, boundary_rule
```

The P3.1 v5 golden-vector test must assert the exact UTF-8 bytes and exact lowercase SHA-256 digest, not merely round-trip equivalence.

### 3. Preserve governed versioning of downstream task specs

#### What needs precision

The impact section correctly says P3.1 becomes v5, but labels the P3.2 impact as “P3.2 spec (v6)” even though it changes the approved v6 contract by adding:

- `close_basis` and `reconstruction_status` inputs/provenance;
- `RECONSTRUCTION_UNAVAILABLE` to an exact missing-reason vocabulary;
- reconstruction-lineage verification to the unblock checklist.

#### Exact cleanup contract

Freeze the post-approval sequence as:

```text
1. Integrate this amendment into canonical P3_ARCHITECTURE_SPEC.md v0.5.
2. Derive and review P3.1_market_data_ingestion.md v5.
3. Derive and review P3.2_valuation_metrics.md v7; do not silently mutate
   the approved v6 contract under the old version number.
4. Keep P3.1 and P3.2 implementation blocked until their revised specs and
   empirical gates are approved.
```

P3.2 formulas remain unchanged; the v7 bump records the new governed input,
provenance, eligibility, and missing-reason contracts.

## SHOULD-FIX

1. **Preserve the existing R0.5 gate explicitly in P3.1 v5.** Reconstruction resolves the raw-close basis failure; it does not waive provider error/no-data differentiation. yfinance 1.7.0's deprecated `raise_errors` behavior and process-global `hide_exceptions` setting still require a reviewed adapter contract.
2. **State the version scope of reconstruction policy explicitly.** The selected policy must be applicable to the exact provider, provider version, and reconstruction version represented by the factor set. A policy calibrated for one provider/version must never be reused merely because class names and numeric tolerances happen to match.
3. **Synchronize state with actual hashes after promotion.** Replace `commit this-round` in `PROJECT_STATUS.md` with the committed v10 hash (`53870e0`), and later record the canonical architecture-v0.5 commit and revised task-spec states.

## PASS

### Review-09 closure

1. **Policy identity is separated from factor-set identity — CLOSED.** `market_factor_sets` is policy-independent; immutable policy content lives in `market_reconstruction_policies`; price/reconstruction rows reference both identities.
2. **Policy hash payload is closed — CLOSED.** v10 freezes the field set, list/map ordering, canonical decimals, NULL/empty encodings, UTF-8 compact encoding, SHA-256, and a required golden-vector test.
3. **Dependency wording covers policy changes — CLOSED.** §7.5 now applies dependency closure to both factor/reconstruction semantics and reconstruction-validity policy.
4. **Native-RAW semantics — CLOSED.** `RAW/NOT_REQUIRED` rows carry NULL reconstruction-only fields instead of fabricated provenance.

### Architecture and methodology

- Reconstruction is a deterministic decode to an independently observable historical as-traded close, not a relabeling of yfinance `Close`.
- The factor interval is bounded and reproducible: `D < ex_date <= V`; the capital-event horizon cannot stop at the requested price-window end.
- The ex-date convention, class support, tolerances, normalization horizon, and provider behavior remain empirical R0 gates rather than assumptions.
- `RECONSTRUCTED_RAW/UNAVAILABLE` forces canonical `close = NULL`, preventing accidental valuation use.
- Unsupported, unknown, unverified, incomplete, or ambiguous event histories fail safe to `UNAVAILABLE`; no guessed class/factor is permitted.
- Event lineage is distinct from deterministic factor-set identity; uncertain correspondence does not silently merge nearby events.
- Factor and policy corrections trigger complete dependency-closure revalidation with stage-validate-atomic-publish behavior.
- Independent raw-price observations remain the end-to-end acceptance oracle; corporate-action notices alone are insufficient.
- P3.2 economics remain `market_cap = raw_close_asof × PIT shares_outstanding_asof`; no use of diluted weighted-average shares is introduced.
- `methodology_version = "P1.0"` remains frozen and valuation remains orthogonal.

### Repository/provider verification

- The proposal is the latest committed version at `53870e0`; the working tree was clean before this review artifact was written.
- There is still no P3 market-data implementation, `market_prices` table, or reconstruction code in `src/`; the proposal does not falsely claim otherwise.
- yfinance 1.7.0 was rechecked during this review. GE emitted the stated capital-event factors (`1.040`, `0.125`, `1.281`, `1.253`) and the sampled normalized closes reproduced the proposal's arithmetic, including approximately `12.95`, `84.98`, and `70.20`. This confirms the provider observations but does not substitute for the independent tape-evidence R0 gate.
- Current state files correctly keep P3 architecture at approved v0.4 and identify proposal v10 as awaiting the v0.5 gate.

## FINAL GATE

| Contract | Result |
|---|---|
| Review-09 MF1: factor-set/policy identity separation | **PASS** |
| Review-09 MF2: closed policy hash | **PASS** |
| Review-09 invalidation cleanup | **PASS** |
| Native-RAW NULL semantics | **PASS** |
| Raw-close economic basis | **PASS** |
| Historical-value PIT justification | **PASS** |
| Bounded `(D,V]` reconstruction | **PASS** |
| Event classification and fail-safe eligibility | **PASS** |
| Immutable factor/policy lineage | **PASS, subject to cleanup 1 precision** |
| Qualification relation and `VALID` linkage | **REQUIRED CLEANUP** |
| Canonical policy golden-vector example | **REQUIRED CLEANUP** |
| Downstream spec version governance | **REQUIRED CLEANUP** |
| P3.1 R0.5 provider-error gate | **Still required at P3.1 v5** |
| P3.2 formulas / P1.0 methodology isolation | **PASS** |
| **Architecture amendment gate** | **APPROVE WITH REQUIRED CLEANUPS** |
| **P3.1/P3.2 implementation authorization** | **NOT YET — remains blocked** |

## SEND-BACK TO DEVIN / PM

> **P3 Corporate-Action Reconstruction Proposal v10 — APPROVE WITH REQUIRED CLEANUPS. No further reconstruction-proposal review round is required if the three cleanups are applied exactly.**
>
> v10 closes both review-09 MUST-FIX items: factor-set identity is now independent of validation-policy identity, and `reconstruction-policy-v1` has a closed deterministic hash payload. The dependency-closure wording and native-RAW NULL semantics are also closed. All earlier reconstruction findings remain closed.
>
> Before promoting the text to canonical P3 architecture v0.5:
>
> 1. Freeze the exact immutable `reconstruction_qualification_history` relation and make a matching `PASS` record part of the `RECONSTRUCTED_RAW/VALID` invariant; define insert-only/first-created semantics for the two hash-keyed stores and explicit foreign-key/version coherence.
> 2. Replace the policy payload's ellipsis/type-union illustration with a fully concrete valid canonical JSON golden vector and freeze inner class-field ordering.
> 3. Govern the downstream changes as P3.1 v5 **and P3.2 v7**. Do not silently modify approved P3.2 v6 while retaining its version.
>
> Preserve R0 as a hard empirical gate: per-class independent tape equivalence, ex-date boundaries, normalization horizon, factor precision, classification evidence, lineage matching, provider/version semantics, and R0.5 error visibility must pass before canonical reconstruction persistence. `SPINOFF_DISTRIBUTION` remains framework-only until separately calibrated and approved.
>
> After the exact cleanups, integrate the amendment into `P3_ARCHITECTURE_SPEC.md` v0.5, update the state files with actual commits, and submit P3.1 v5 and P3.2 v7 through their normal review cycles. Do not begin implementation yet.
