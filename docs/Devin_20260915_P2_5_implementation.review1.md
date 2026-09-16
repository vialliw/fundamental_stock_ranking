## Verdict: **HOLD — 1 significant contract issue before closing P2**

The P2.5 implementation itself looks strong, and the clean **378/378** full-suite run is especially useful evidence. However, the disclosed behavior for **pre-P2.1 historical exports** conflicts with the P2.5 specification strongly enough that I would resolve it before declaring the final P2 milestone complete.

The implementation is at commit **`660887a`**, against approved P2.5 v3. 

### MUST-FIX — Historical `export --date` compatibility is not actually satisfied

The report discloses:

> `export_all('2026-08-23')` raises `ValueError` and writes nothing because the pre-P2.1 snapshot lacks fields required by P2.4 reason derivation. 

The fail-fast behavior itself is correct under P2.4. I **do not** recommend synthesizing missing ranks, repairing old rows, or weakening `build_reasons()`.

The problem is that P2.5's approved contract also says the dated full-detail exports remain available for historical dates, and `export --date YYYY-MM-DD` remains an unchanged interface. The completion report marks AC9 PASS accordingly. 

So we now have two valid contracts colliding:

```text id="z2x4jm"
P2.4:
corrupt/incomplete persisted reason inputs
→ fail fast
→ never fabricate reasons

P2.5:
export --date <historical date>
→ produce dated export
```

For pre-P2.1 snapshots, both cannot currently be true.

I would **not change production behavior yet**. First make the architecture decision explicit.

My preferred solution is to define a **P2-derived-output compatibility boundary**:

```text id="gb2dq5"
Post-P2.1 compatible snapshot:
    full P2.5 export
    CSV + Parquet + JSON
    screens + reason_codes + reasons

Pre-P2.1 incompatible snapshot:
    historical persisted-data export remains possible
    BUT P2-derived screens/reasons are unavailable
```

However, because the approved spec currently requires the five P2 columns in the curated CSV and fail-fast derivation, this behavior needs a **spec amendment**, not an ad-hoc implementation exception.

Two legitimate choices:

**A — Strict P2 export boundary (simplest).** Explicitly declare that P2.5 `export --date` supports only snapshots satisfying P2.1+ persisted-data contracts. Older snapshots must be reconstructed through P1.1 before export. Then update AC9/R4 to state that compatibility means CLI syntax is unchanged, **not that every legacy persisted snapshot is directly exportable**.

**B — Legacy export mode.** Allow pre-P2.1 snapshots to export their persisted data without P2-derived fields/reasons. This is more complex and creates multiple output schemas, so I **do not recommend it**.

I recommend **Option A**. It preserves fail-fast integrity and avoids contaminating the clean 65-column P2 interface with legacy semantics.

Add an acceptance criterion along these lines:

> Historical exports require a snapshot satisfying the persisted-input contracts of P2.1–P2.4. A legacy snapshot lacking those fields fails fast with an actionable error identifying the incompatible snapshot and directing reconstruction through the historical ranking engine. No missing P2 fields are synthesized or repaired.

Also add a dedicated test for this exact 2026-08-23-style case.

---

## PASS — R0 uncovered an important real-schema fact

The implementation discovered that persisted benchmark medians exist for **industry and peer group only**, not sector. Because metric discovery is per-dimension and no combinations are synthesized, the benchmark output correctly contains only those two dimensions. 

That's exactly why schema-driven discovery was preferable to hardcoding.

Importantly, I would **not create sector benchmark medians merely to make the export look symmetrical**.

## PASS — Export surface separation

The implementation correctly preserves the three surfaces:

```text id="o3c9l6"
CSV
1125 × 65
curated interface

Parquet
1125 × 326
324 persisted + screens + reason_codes

JSON
324 persisted + screens + reason_codes
+ structured reasons[]
```



The real-run output confirms those dimensions exactly. 

This is a strong PASS.

## PASS — Benchmark export

`benchmarks_latest.parquet` has 960 rows, uses persisted industry/peer-group medians, preserves NULL medians, carries population/reliability, and includes Unknown groups with `INVALID`. 

That satisfies the key principle:

> **echo persisted benchmark state; don't recompute benchmarks at export time.**

## PASS — Derived fields preserve upstream semantics

QLYS and SNDK reproduce the expected P2.2/P2.4 screen/reason behavior rather than creating an exporter-specific interpretation. 

That's important evidence that P2.5 is genuinely integration rather than a second implementation of screening/explainability.

## PASS — Test evidence

This time the evidence is clean:

**30/30 P2.5 tests**, **175/175 related tests**, and most importantly **378/378 full unit tests in one uninterrupted run**, including the full-universe parity test. 

So there is no P2.4-style resource caveat remaining.

## PASS — Existing-test modifications are properly disclosed

The changes to `test_export.py` are legitimate adaptations to the new exporter contract: prepared inputs, max-date query handling, complete fail-fast fixture rows, and the new curated column order. No assertion was removed or weakened. 

I accept those changes.

## Gate status

| Area                                | Result                               |
| ----------------------------------- | ------------------------------------ |
| P1.0 methodology freeze             | **PASS**                             |
| 65-column CSV discipline            | **PASS**                             |
| Full-fidelity Parquet               | **PASS**                             |
| Structured JSON reasons             | **PASS**                             |
| Derived-not-persisted architecture  | **PASS**                             |
| Upstream API reuse                  | **PASS**                             |
| Benchmark discovery                 | **PASS**                             |
| NULL semantics                      | **PASS**                             |
| No synthesized sector benchmarks    | **PASS**                             |
| `_latest` staging/publication       | **PASS**                             |
| Byte-identical latest CSV           | **PASS**                             |
| Fundamental metrics invariant       | **PASS**                             |
| 378-test regression                 | **PASS**                             |
| Historical post-P2 compatibility    | **PASS**                             |
| Pre-P2.1 historical export contract | **MUST RESOLVE**                     |
| Commit `660887a`                    | **CODE LOOKS ACCEPTABLE**            |
| **P2 final milestone**              | **HOLD pending contract resolution** |

### Send back to Devin

> **P2.5 implementation commit `660887a` passes the implementation and regression review, but final P2 closure is HOLD for one contract clarification.**
>
> The disclosed pre-P2.1 behavior (`export_all('2026-08-23')` fails because required P2.1/P2.4 persisted inputs are unavailable) is internally correct and MUST NOT be “fixed” by synthesizing ranks, reliability, screens, or reasons. However, the approved P2.5 historical-export/CLI contract does not explicitly define this compatibility boundary.
>
> Amend the P2.5 contract to state that direct P2.5 historical export requires a snapshot satisfying the persisted-input contracts of P2.1–P2.4. Legacy snapshots lacking those inputs fail fast with an actionable compatibility error and must be reconstructed through the historical ranking engine before obtaining the P2 output surface. CLI syntax remains unchanged; compatibility does not imply that legacy pre-P2 snapshots can be decorated with unavailable P2-derived fields.
>
> Add a regression test covering a pre-P2.1 snapshot: verify fail-fast, no silent repair/synthesis, no partial output, and an actionable error identifying the compatibility issue.
>
> **Do not change scoring, ranking, P1.0 methodology, `build_reasons`, ScreeningEngine, or legacy persisted data.** Once this contract amendment and regression test are present, P2.5 should be ready for final approval and **P2 can be closed**.
