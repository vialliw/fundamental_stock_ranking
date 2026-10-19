# P3 Architecture Spec v0.5 — Canonical Integration Review 01

## VERDICT

**HOLD** — the economic/PIT design remains approved, but the canonical v0.5 integration weakens or omits several deterministic persistence contracts from the approved proposal v11 and retains contradictory v0.4 wording about whether reconstruction is a P3.2 prerequisite. Because this document declares itself the single source of truth from which task specs are derived, those gaps are material.

No redesign of the approved reconstruction architecture is required. Apply the exact integration corrections below and submit canonical architecture v0.6 (or corrected v0.5 if project versioning policy permits an unapproved draft to retain its version) for a short closure review.

## MUST-FIX

### MUST-FIX 1 — Remove the obsolete “corporate-action normalization is not a P3.2 prerequisite” contradiction

#### What is wrong

Section 3.4 correctly says canonical raw close may be native `RAW` or qualified `RECONSTRUCTED_RAW/VALID`, but item 3 still concludes:

```text
Corporate-action normalization is not a P3.2 prerequisite.
```

Section 12 similarly says empirical `PriceSemantics` verification applies only when a split-adjusted field is populated and “is not a P3.2 prerequisite.” Those statements were correct in v0.4 only for **optional split-adjusted audit history**. They are false for the selected yfinance reconstruction path: yfinance has no native raw field, so qualified corporate-action decoding is the only way that source can produce valuation-eligible canonical `close`.

The header also says `Gating decision: passed` while the same header marks v0.5 `DRAFT ... for external review`. The old methodology gate passed, but this canonical amendment-integration gate has not.

#### Why it matters

A P3.1 v5 implementer could interpret the canonical architecture as permitting P3.2 to proceed without completing reconstruction qualification, recreating the original normalized-price × historical-shares basis defect. The draft/passed contradiction also overstates authorization.

#### Exact replacement contract

Replace the obsolete prerequisite wording everywhere with:

```text
Optional split-adjusted audit history is not a P3.2 prerequisite. If
split_adj_close is populated, its semantics must be declared and verified;
its absence does not block valuation.

A provider with a native, empirically qualified raw as-traded close uses:
    close_basis = RAW
    reconstruction_status = NOT_REQUIRED

A provider whose emitted close is capital-event normalized may supply
valuation prices only through the fully qualified §3.6 reconstruction path:
    close_basis = RECONSTRUCTED_RAW
    reconstruction_status = VALID

For that provider, corporate-action reconstruction and every §3.6.8/R0.5
gate are mandatory P3.2 prerequisites. Until they pass, no canonical raw
close is published and P3.2 remains blocked.
```

Clarify the §12 sentence as:

```text
Empirical verification of optional split_adj_close applies only when that
audit field is populated. This is distinct from the mandatory native-raw or
reconstructed-raw qualification needed to register canonical close as raw.
```

Change the header gate to:

```text
Gating decision: P3 methodology gate passed at v0.4; canonical v0.5
reconstruction integration is pending this external review. P3.1/P3.2
implementation remains blocked until canonical approval and revised task
spec gates.
```

### MUST-FIX 2 — Restore the complete deterministic hash serialization contracts

#### What is wrong

Sections 3.6.4–3.6.5 call both hash payloads “closed,” but the canonical architecture omits approved v11 rules needed for independent implementations to produce identical bytes.

For `factor-set-v1`, the draft does not freeze:

- the complete JSON object shape including the `events` member;
- event ordering `(ex_date, canonical_event_class, capital_adjustment_factor, dup_ord)`;
- the exact `dup_ord` algorithm for identical hashed event semantics;
- all canonical decimal/NULL/empty serialization rules.

For `reconstruction-policy-v1`, the draft omits:

- lexicographic ordering of `qualified_classes` and `classes` map keys;
- the invariant that `classes` contains exactly the qualified-class members;
- canonical decimal-or-JSON-null tolerance representation;
- `[]`/`{}` empty encodings;
- the rule that a class without a frozen tolerance cannot be qualified;
- the actual 495-byte canonical JSON vector whose digest is printed.

The printed digest is correct, but the canonical document does not contain the input bytes, so a coding agent receiving only this architecture cannot reproduce or verify the vector.

#### Why it matters

Hash identity controls immutable factor/policy stores, qualification, invalidation, and whether a price may remain `VALID`. Two valid-looking implementations can otherwise generate different hashes for the same semantics or accidentally treat different semantics as the same policy. This is a historical-reproducibility and persistence-integrity blocker.

#### Exact replacement contract

Integrate the approved proposal-v11 §7.4 and §7.6 serialization blocks verbatim in substance. At minimum freeze:

```text
factor-set-v1 envelope key order:
    schema_version, ticker, provider, provider_version,
    reconstruction_version, normalization_cutoff, events

factor-set-v1 event key order:
    ex_date, canonical_event_class, capital_adjustment_factor,
    classification_status, classification_version, dup_ord

events sort order:
    (ex_date, canonical_event_class, capital_adjustment_factor, dup_ord)

dup_ord:
    1-based ordinal among events identical on every preceding hashed event
    field; it encodes multiplicity only and is deterministic.

decimal strings:
    derived from authoritative DECIMAL, never DOUBLE; no exponent; leading
    zeros removed except one integer zero; trailing fractional zeros and a
    bare decimal point removed.

encoding:
    UTF-8 without BOM; compact JSON separators; exact listed key order;
    JSON null; empty events = [].
```

For `reconstruction-policy-v1`, restore:

```text
envelope key order:
    schema_version, provider, provider_version, reconstruction_version,
    qualified_classes, classes, eligibility_rule_version

qualified_classes:
    lexicographically sorted

classes:
    keys lexicographically sorted; contains exactly qualified_classes

inner class key order:
    tolerance_abs, tolerance_rel, calibration_version, boundary_rule

tolerance values:
    canonical decimal strings or JSON null; a class with no frozen
    tolerance cannot appear in qualified_classes

empty encodings:
    qualified_classes = []
    classes = {}
```

Include the approved exact canonical policy vector:

```json
{"schema_version":"reconstruction-policy-v1","provider":"yfinance","provider_version":"1.7.0","reconstruction_version":"yf-recon-v1","qualified_classes":["FORWARD_SPLIT","REVERSE_SPLIT"],"classes":{"FORWARD_SPLIT":{"tolerance_abs":null,"tolerance_rel":"0.005","calibration_version":"r0-cal-TBD","boundary_rule":"ex_date>D"},"REVERSE_SPLIT":{"tolerance_abs":null,"tolerance_rel":"0.005","calibration_version":"r0-cal-TBD","boundary_rule":"ex_date>D"}},"eligibility_rule_version":"eligibility-v1"}
```

and retain its independently verified contract:

```text
495 UTF-8 bytes
SHA-256 = 21a52ce6c6af0f65527ae9a6267d302142038d66a9e02dae2785040be0d2522e
```

P3.1 v5 must hard-code both expected bytes and digest independently of the production serializer.

### MUST-FIX 3 — Restore the exact canonical state-matrix provenance requirements

#### What is wrong

The approved amendment says:

```text
RECONSTRUCTED_RAW / VALID:
    normalized_close is required/non-NULL

RECONSTRUCTED_RAW / UNAVAILABLE:
    normalized_close is required when a provider-transformed price exists
```

The v0.5 table weakens these to:

```text
VALID       → non-NULL when a transformed series exists
UNAVAILABLE → may remain populated
```

#### Why it matters

A `RECONSTRUCTED_RAW/VALID` value cannot exist without a transformed input series under this architecture. Allowing its reconstruction input to disappear breaks forensic reproducibility. Allowing an available transformed input to be silently discarded on `UNAVAILABLE` rows also removes evidence needed to diagnose factor/classification failures.

#### Exact replacement contract

Use this state matrix exactly:

| `close_basis` | `reconstruction_status` | `close` | `normalized_close` |
|---|---|---|---|
| `RAW` | `NOT_REQUIRED` | non-NULL native raw close | NULL |
| `RECONSTRUCTED_RAW` | `VALID` | non-NULL verified reconstructed close | **non-NULL** |
| `RECONSTRUCTED_RAW` | `UNAVAILABLE` | **NULL** | **non-NULL when a provider-transformed price was obtained; NULL only when no transformed price exists** |

Also state:

```text
For RECONSTRUCTED_RAW/VALID, reconstruction_factor, factor_event_count,
normalization_cutoff, factor_set_hash, reconstruction_version,
reconstruction_policy_version, and reconstruction_policy_hash are non-NULL
and internally consistent. Missing reconstruction provenance is an invariant
failure, not a legitimate row-level absence.
```

Carry these requirements into AC16/AC18 and P3.1 v5 DDL/domain tests.

### MUST-FIX 4 — Correct lineage field names and restore the fail-safe correction lifecycle

#### What is wrong

Section 3.6.6 renames the approved fields:

```text
event_lineage_method / event_lineage_version
```

to:

```text
event_identity_method / event_identity_version
```

without governance. It also compresses the approved ambiguous-correspondence lifecycle to “no merge + dependent range UNAVAILABLE,” omitting how the canonical active set changes when the old/new relationship can or cannot be established.

The history summary omits the required `event_lineage_id` and retrieval identity on lifecycle tombstones.

#### Why it matters

P3.1 v5 could derive a schema incompatible with the approved amendment, or leave stale and replacement events simultaneously active. Either failure changes the factor set and therefore reconstructed raw prices and historical market caps.

#### Exact replacement contract

Restore the approved names and lifecycle:

```text
market_corporate_actions:
    PRIMARY KEY (ticker, source, event_lineage_id)
    event_lineage_method
    event_lineage_version

market_corporate_action_history tombstones include:
    history_action in {OBSERVED, UPDATED, SUPERSEDED, REMOVED}
    event_lineage_id
    retrieved_at / retrieval-version identity
    reason
    matching_outcome
```

Freeze correspondence behavior:

```text
Lineage remains stable across a correction only when the adapter can
deterministically establish that the new representation is the same economic
event. Date proximity is candidate generation only.

If unique same-event correspondence cannot be established:
    do not merge identities;
    when lifecycle replacement is safely established, supersede the old
    canonical event and ingest the new representation under a new lineage;
    revalidate the union of old/new dependent ranges.

If it is unsafe even to determine whether the old event still exists:
    do not silently delete or merge;
    mark involved canonical evidence UNKNOWN/UNVERIFIED as applicable;
    publish dependent rows UNAVAILABLE pending resolution.

Superseded/removed and replacement events never coexist as active inputs to
the same canonical factor snapshot.
```

### MUST-FIX 5 — Remove the unproved “complete factor set in the same response” claim

#### What is wrong

Section 3.6 says yfinance emits “the complete factor set in the same response.” But the architecture itself requires the event horizon to extend through `V` even when the requested price window ends earlier. A price-window response ending before a later split cannot be assumed to contain post-window events.

#### Why it matters

An implementation could reuse only the bounded price response, truncate events at `end`, and reconstruct every earlier raw close incorrectly. This is the exact horizon defect the amendment was designed to prevent.

#### Exact replacement contract

Replace the claim with:

```text
yfinance 1.7.0 exposes capital-event factors through its history/action
interfaces. P3.1 v5 must fetch and reconcile an event stream covering the
complete (D_min, V] horizon independently of the requested price-window end.
No claim is made that one bounded price response is complete. R0 must prove
provider/version-specific event-stream completeness and normalization-cutoff
semantics before reconstruction is qualified.
```

## SHOULD-FIX

1. **Complete the conceptual `market_prices` provenance columns.** Add `source_version`, `provider_symbol`, and the governed price-currency field/basis or explicitly delegate them to P3.1 v5/P3.2 v7. They are already required by approved P3.1 v4/P3.2 v6 contracts and are needed for source reproducibility and currency-safe valuation.
2. **State qualification-table FK/nullability explicitly.** In §3.6.5, mark both hash columns as NOT NULL FKs and `validation_result`, `validated_at`, and `validation_evidence_ref` as NOT NULL, matching approved proposal v11.
3. **Define P3.2 v7 reason precedence.** Require v7 to place `RECONSTRUCTION_UNAVAILABLE` deterministically relative to `MISSING_PRICE` and `STALE_PRICE`, especially when a selected transformed row is stale and reconstruction is unavailable. Do not let implementations invent precedence.
4. **Synchronize short-form state after disposition.** `PROJECT_STATUS.md` line 11 still says the PM provider decision is pending while line 42 says reconstruction was chosen and approved. After this review, identify canonical v0.5 as held for integration corrections and keep implementation blocked.
5. **Refresh historical shares evidence wording.** §2 still presents the old “~33 tickers” instant-fact observation as current prerequisite evidence. Preserve it as historical v0.2 evidence, but cross-reference the later measured ~91% PIT coverage and keep P3.2's hard coverage gate authoritative.
6. **Fix minor wording.** Replace “golden-vector vectors” in §12 with “golden vectors.”

## PASS

- The v0.4 valuation methodology remains unchanged: `market_cap = raw_close_asof × PIT shares_outstanding_asof`.
- Total-return-adjusted and split-adjusted prices remain forbidden valuation numerators.
- Reconstruction is correctly located inside the provider adapter; downstream valuation sees only canonical raw-basis close plus provenance/status.
- Historical-value PIT justification is preserved: later factors decode a datum observable at D and do not contribute future price/fundamental information.
- The bounded formula `D < ex_date <= V`, ex-date boundary proof, multi-event cases, and horizon test are retained.
- Authoritative event-class vocabulary and `CONFIRMED`/qualified/calibrated/provenance eligibility are retained.
- `SPINOFF_DISTRIBUTION` remains framework-only pending separately reviewed evidence and tolerance.
- Binary floating point is not forensic truth; authoritative DECIMAL and raw provider text remain distinct.
- Immutable factor-set and policy stores, qualification `PASS`, and dependency-closure atomic publication are conceptually present.
- `RECONSTRUCTION_UNAVAILABLE` is correctly added as a valuation missing reason rather than overloading `price_status` or becoming `MISSING_PRICE`.
- P3.2 is governed as v7; approved v6 is not silently mutated and formulas/currency rules remain unchanged.
- Acceptance criteria remain sequential, now AC1–AC20.
- `methodology_version = "P1.0"`, orthogonal valuation, 65-column freeze through P3.3, and exact P1/P2 parity remain intact.
- Repository inspection confirms there is still no `marketdata` package, `market_prices` implementation, or yfinance project dependency; the architecture review is not certifying nonexistent implementation.
- State files correctly identify canonical v0.5 as a draft pending external review and P3.1/P3.2 as blocked, aside from the short-form stale PM-decision sentence noted above.

## FINAL GATE

| Contract | Result |
|---|---|
| Approved v11 economic/PIT model | **PASS** |
| Raw close × PIT shares basis | **PASS** |
| Bounded `(D,V]` reconstruction | **PASS** |
| Event-class eligibility/fail-safe behavior | **PASS** |
| P1.0 methodology firewall | **PASS** |
| P3.2 v7 governance | **PASS** |
| Sequential AC1–AC20 | **PASS** |
| Reconstruction prerequisite wording | **MUST-FIX** |
| Deterministic factor/policy hash serialization | **MUST-FIX** |
| Canonical state-matrix provenance | **MUST-FIX** |
| Lineage schema and correction lifecycle | **MUST-FIX** |
| Event-stream completeness claim | **MUST-FIX** |
| State/provenance documentation | **SHOULD-FIX** |
| **Canonical P3 architecture v0.5 gate** | **HOLD** |
| **P3.1 v5 / P3.2 v7 derivation** | **BLOCKED pending corrected canonical architecture** |
| **Implementation** | **NOT AUTHORIZED** |

## SEND-BACK TO DEVIN / PM

> **Canonical P3 architecture v0.5 — HOLD on integration precision, not on the approved reconstruction design.**
>
> The economic/PIT architecture remains approved, but the canonical draft cannot yet be the single source of truth because it weakens or omits approved proposal-v11 contracts.
>
> Required corrections:
>
> 1. Distinguish optional split-adjusted audit history from mandatory reconstruction: a capital-normalized provider must pass the complete §3.6/R0.5 path before P3.2; remove the obsolete “corporate-action normalization is not a prerequisite” language and mark the v0.5 gate pending rather than passed.
> 2. Restore the complete deterministic `factor-set-v1` and `reconstruction-policy-v1` byte-serialization contracts, including sorting, `dup_ord`, NULL/empty/decimal rules, and the exact 495-byte policy vector plus verified digest.
> 3. Restore the exact state matrix: `RECONSTRUCTED_RAW/VALID` requires non-NULL normalized input and complete reconstruction provenance; retain transformed input on `UNAVAILABLE` whenever obtained.
> 4. Use `event_lineage_method/version` and restore the full safe correction lifecycle so stale/replacement events never coexist as active factor inputs and uncertain correspondence cannot silently merge/delete events.
> 5. Remove the unverified claim that a bounded yfinance price response contains the complete factor set; require an independently complete `(D_min,V]` event fetch and empirical horizon proof.
>
> Preserve the current formulas, P1.0 firewall, status vocabularies, fail-safe NULL behavior, P3.2-v7 governance, R0.5 gate, and AC1–AC20 numbering. Submit a corrected canonical architecture for a short closure review. Do not derive P3.1 v5/P3.2 v7 or begin implementation until that gate passes.
