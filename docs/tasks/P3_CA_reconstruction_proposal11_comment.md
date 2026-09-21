# P3 Architecture Amendment Proposal v11 — Closure Review

## VERDICT

**APPROVE** — v11 applies all three review-10 required cleanups and all three SHOULD-FIX items correctly. The corporate-action reconstruction amendment review cycle is closed, and this text may now be integrated into canonical `P3_ARCHITECTURE_SPEC.md` v0.5.

This approval is architecture-only. It does **not** authorize P3.1 or P3.2 implementation. The required next sequence remains canonical architecture v0.5 → reviewed P3.1 v5 → reviewed P3.2 v7 → empirical gates and implementation.

## MUST-FIX

None.

## SHOULD-FIX

1. **Carry the verified golden-vector digest into P3.1 v5.** The canonical policy JSON at §7.6 parses and round-trips byte-for-byte. Its current illustrative vector is 495 UTF-8 bytes with lowercase SHA-256:

   ```text
   21a52ce6c6af0f65527ae9a6267d302142038d66a9e02dae2785040be0d2522e
   ```

   The P3.1 v5 test should hard-code the canonical bytes and this independently computed digest; it must not calculate its expected digest with the same production serializer under test.

2. **Update the final §13 shorthand.** It currently says approval yields architecture v0.5 “then P3.1 v5 through the normal cycle.” For consistency with the now-frozen sequence, use:

   ```text
   Not a spec change by itself — approval yields canonical architecture
   v0.5, then P3.1 v5 and P3.2 v7 through their normal review cycles.
   ```

3. **Refresh the duplicate Current Project State block when v0.5 lands.** `CHATGPT_REVIEW_CONTEXT.md` §29 is current, but §37 still says “P3.2 in review” and describes the reconstruction path as a pending PM decision. When canonical architecture v0.5 is committed, synchronize both state sections and `PROJECT_STATUS.md` to the actual v0.5/P3.1-v5/P3.2-v7 gate state.

These are non-blocking documentation/test-hardening items. They do not require proposal v12 or another amendment review.

## PASS

### Review-10 cleanup closure

1. **Qualification relation and immutable stores — PASS.**
   - `market_factor_sets` and `market_reconstruction_policies` are insert-only.
   - `created_at` is frozen as first insertion time.
   - Re-encountered hashes require byte-for-byte canonical payload equality.
   - Retrieval-specific timestamps remain in reconstruction history.
   - `reconstruction_qualification_history` has exact FKs, composite PK, closed `PASS|FAIL` vocabulary, timestamp, and evidence reference.
   - A canonical `RECONSTRUCTED_RAW/VALID` row requires a matching `PASS` qualification; missing/failed qualification cannot become `VALID`.
   - `market_prices` hash columns reference the immutable stores whenever populated.

2. **Concrete canonical policy payload — PASS.**
   - The envelope field set/order is frozen.
   - Provider, provider version, and reconstruction version are included as applicability scope.
   - Qualified classes and class-map keys are sorted.
   - Inner class field order is frozen.
   - The example is valid compact JSON with no ellipsis or type-union syntax.
   - Exact UTF-8 bytes and lowercase SHA-256 are required in P3.1's golden-vector test.

3. **Downstream version governance — PASS.**
   - Canonical architecture advances to v0.5.
   - P3.1 advances to v5.
   - P3.2 advances to v7; approved v6 is not silently mutated.
   - Implementation remains blocked until the revised specs and empirical gates pass.

### Review-10 SHOULD-FIX closure

1. **R0.5 preserved — PASS.** Reconstruction addresses raw-close basis only; it does not waive yfinance error/no-data differentiation or the deprecated `raise_errors`/global `hide_exceptions` adapter problem.
2. **Policy scope frozen — PASS.** A policy can validate only factor sets matching its provider, provider version, and reconstruction version.
3. **State/hash synchronization — PASS for the active state blocks.** v10 is identified as `53870e0`; v11 is committed at `45fd7bc`; the active proposal state correctly says canonical v0.5 integration is next and implementation remains blocked.

### Architecture integrity

- The canonical valuation basis remains reconstructed/verified as-traded raw close × PIT historical shares outstanding.
- Reconstruction is justified as decoding an already-observable historical value, not as basis invariance for spin-offs and not as future economic information.
- The factor interval remains bounded as `D < ex_date <= V`, including post-price-window event coverage.
- Independent raw tape observations remain the end-to-end oracle; corporate-action records alone cannot qualify a class.
- Event-class support, ex-date boundaries, tolerances, factor precision, normalization horizon, and lineage evidence remain R0 findings, not assumptions.
- `SPINOFF_DISTRIBUTION` remains framework-only pending separate classification evidence, stratified calibration, and reviewed tolerance.
- Unknown, unsupported, unverified, incomplete, and ambiguous states reduce coverage through `UNAVAILABLE`; they are never guessed or silently repaired.
- `RECONSTRUCTED_RAW/UNAVAILABLE` forces `close = NULL`, preventing unverified normalized data from reaching valuation.
- Event lineage is separate from deterministic factor-set identity; proximity alone never merges events.
- Factor or policy changes trigger complete dependency-closure revalidation and atomic publication.
- Native `RAW/NOT_REQUIRED` rows carry NULL reconstruction-only provenance.
- P3.2 formulas and currency contracts remain unchanged except for the governed v7 input/provenance/missing-reason extension.
- `methodology_version = "P1.0"`, the orthogonal valuation axis, and exact P1/P2 parity requirements remain intact.

### Repository and state verification

- v11 is the latest committed proposal at `45fd7bc`.
- The working tree was clean before this review artifact was created.
- No P3 market-data package, canonical `market_prices` table, or reconstruction implementation exists in `src/`; v11 correctly claims no implementation authorization.
- Canonical `P3_ARCHITECTURE_SPEC.md` remains approved v0.4 at this gate, so v11 correctly identifies v0.5 integration as the next step rather than pretending it has already occurred.

## FINAL GATE

| Contract | Result |
|---|---|
| Review-10 cleanup 1: qualification/immutable stores | **PASS** |
| Review-10 cleanup 2: canonical policy vector | **PASS** |
| Review-10 cleanup 3: downstream version governance | **PASS** |
| R0.5 preservation | **PASS** |
| Provider/version policy scope | **PASS** |
| Active state/hash synchronization | **PASS** |
| Raw-close economic basis | **PASS** |
| Historical-value PIT correctness | **PASS** |
| Bounded `(D,V]` reconstruction | **PASS** |
| Unsupported/ambiguous fail-safe behavior | **PASS** |
| Immutable forensic lineage | **PASS** |
| Policy/factor correction invalidation | **PASS** |
| P3.2 formula isolation | **PASS** |
| `methodology_version = P1.0` | **PASS** |
| **Architecture amendment proposal cycle** | **APPROVED / CLOSED** |
| **Canonical architecture v0.5 integration** | **NEXT GATED STEP** |
| **P3.1/P3.2 implementation** | **BLOCKED — NOT AUTHORIZED** |

## SEND-BACK TO DEVIN / PM

> **P3 Corporate-Action Reconstruction Proposal v11 — APPROVE. The architecture-amendment proposal review cycle is CLOSED.**
>
> All review-10 required cleanups are applied correctly: immutable factor/policy stores and the qualification relation are fully frozen; `VALID` requires a matching `PASS`; the policy payload is concrete and deterministic; and downstream governance is explicitly canonical architecture v0.5 → P3.1 v5 → P3.2 v7. The R0.5 provider-error gate, provider/version policy scope, P1.0 methodology freeze, P3.2 formula, and fail-safe reconstruction semantics are preserved.
>
> Next: integrate v11 exactly into canonical `P3_ARCHITECTURE_SPEC.md` v0.5 and synchronize state. Then derive and submit P3.1 v5 and P3.2 v7 through their normal review cycles. Keep implementation blocked until those specs and all empirical R0 gates pass.
>
> Non-blocking follow-ups: hard-code the independently verified policy-vector digest `21a52ce6c6af0f65527ae9a6267d302142038d66a9e02dae2785040be0d2522e` in P3.1 v5's golden test; mention P3.2 v7 in §13's shorthand; and refresh the duplicate §37 state block when canonical v0.5 lands. No proposal v12 is required.
