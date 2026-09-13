I reviewed **P2 Architecture Spec v0.4**. The previous review items have been incorporated correctly: ordinal reliability, P1 status-vocabulary verification, deterministic `Unknown` handling, `*_n` inspection, config-driven thresholds, and the `INSUFFICIENT_DATA` redundancy check are all explicitly carried forward. 

## Verdict: **HOLD — 1 MUST-FIX consistency issue**

This is very close to the methodology gate. I would **not rewrite the architecture**. Fix the one contradiction below, then I would approve v0.4 for P2.1 derivation.

### MUST-FIX — Missing benchmark reliability has contradictory semantics

Section 3.4 now makes a clear, final methodological decision:

> `Unknown` group + `n=NaN` → `INVALID`
> Missing group + `n=NaN` → `INVALID`. 

This is reinforced by AC23:

> `Unknown`/missing-group reliability is deterministically `INVALID`. 

But the stock-profile section says:

> Benchmark reliability when no peer group exists is treated as unavailable under the null/N/A rules. 

Those two rules conflict.

Under §3.4, once P2.1 runs, an unclassified ticker does **not** have “missing benchmark reliability.” It has:

```text
peer_group = Unknown
peer_group_n = NaN
peer_benchmark_reliability = INVALID
```

Therefore its profile should display:

```text
Peer Benchmark Reliability: INVALID
```

and JSON:

```json
"peer_benchmark_reliability": "INVALID"
```

—not `N/A` / `null`.

### Recommended amendment

Change §5.4 from:

> Benchmark reliability when no peer group exists.

to something like:

> **Benchmark reliability:** `Unknown` or missing classifications produce `INVALID`, per §3.4, and therefore are rendered as `"INVALID"` in both text and JSON. `null`/`N/A` is reserved for fields that genuinely have no computed value.

That keeps the semantics clean:

```text
Unknown group        ≠ missing reliability
Unknown group        → INVALID reliability
No historical data   → null momentum
Missing percentile   → null percentile
```

I would also add an acceptance criterion:

> **AC24:** Stock-profile rendering preserves §3.4 reliability semantics: `Unknown`/missing benchmark groups render reliability as `INVALID`, not `null`/`N/A`.

---

## Previous MUST-FIX #1 — ordinal reliability: PASS

This is now properly specified as an `IntEnum`:

```python
INVALID  = 0
LOW      = 1
MODERATE = 2
GOOD     = 3
STRONG   = 4
```

and lexical comparison is explicitly forbidden. 

AC21 also makes it testable. 

**PASS.**

One implementation detail for the P2.2 task spec: because the persisted columns remain `VARCHAR`, the screening engine must convert names such as `"MODERATE"` back to `BenchmarkReliability.MODERATE` before any ordinal comparison. The architecture already implies this; the task spec should make it explicit.

---

## Previous MUST-FIX #2 — actual P1 status vocabulary: PASS

This is now handled exactly as recommended.

P2.2 must inspect the real P1.3 implementation/schema and enumerate:

* `quality_status`
* `risk_status`
* `quality_trend`
* `quadrant`

before creating screens. 

And AC22 prevents the architecture examples such as `EXCELLENT` or `AVERAGE` from accidentally becoming invented P2 enum values. 

**PASS.**

This is important because the screen table can now safely remain **conceptual/default architecture**, while the task spec resolves its predicates against actual production vocabulary.

---

## Previous SHOULD-FIX — `Unknown` rule: PASS

The previous “e.g. INVALID” ambiguity is gone.

v0.4 explicitly defines:

| Input         | Result   |
| ------------- | -------- |
| n=0           | INVALID  |
| n=1           | INVALID  |
| Unknown + NaN | INVALID  |
| missing + NaN | INVALID  |
| 2–4           | LOW      |
| 5–9           | MODERATE |
| 10–19         | GOOD     |
| ≥20           | STRONG   |



**PASS**, subject only to fixing the stock-profile contradiction above.

---

## Previous SHOULD-FIX — `*_n` inspection: PASS

This is now strong enough for autonomous coding.

P2.1 requires Devin to document:

```text
source
calculation
represents
runtime examples
```

for all three existing population fields, while explicitly prohibiting P2.1 from changing their calculation. 

**PASS.**

I would treat that report as a **precondition** to implementation rather than something produced after coding.

---

## Previous SHOULD-FIX — thresholds: PASS

The wording is now precise:

> No thresholds hard-coded in Python; thresholds originate from `config/screens.yaml`. 

That's much better than saying merely “no hard-coded thresholds.”

**PASS.**

---

## Previous concern — `INSUFFICIENT_DATA`: PASS for architecture

The spec now explicitly requires P2.2 to investigate whether:

```text
data_quality_score < 30
OR confidence_multiplier < 0.5
```

is genuinely useful or fully redundant given the P1.4 confidence function. 

That's the right place to resolve it: against actual P1.4 implementation rather than guessing architecturally.

**PASS.**

---

## One SHOULD-FIX — validate reliability-band configuration

The bands are configurable:

```yaml
invalid_max_n: 2
low_max_n: 5
moderate_max_n: 10
good_max_n: 20
```



Because these values define an ordered partition, P2.1 should validate:

```text
0 <= invalid_max_n
invalid_max_n < low_max_n
low_max_n < moderate_max_n
moderate_max_n < good_max_n
```

Otherwise a typo such as:

```yaml
low_max_n: 10
moderate_max_n: 5
```

could silently make the classification nonsensical.

I would make invalid configuration **fail fast at startup/config load**, not guess or reorder it automatically.

This is **SHOULD-FIX**, not a methodology blocker.

---

## One SHOULD-FIX — clarify persisted enum representation

Internally, reliability is now an `IntEnum`, while `ranking_results` stores:

```text
peer_benchmark_reliability VARCHAR
industry_benchmark_reliability VARCHAR
sector_benchmark_reliability VARCHAR
```



That's a good design, but P2.1 should state explicitly:

```text
Internal:
    BenchmarkReliability.MODERATE   # IntEnum(2)

Persistence/export:
    "MODERATE"                      # enum name, VARCHAR

Never persist:
    2
    "2"
    "BenchmarkReliability.MODERATE"
```

That makes DB output stable and human-readable while retaining ordinal semantics in Python.

Again, **SHOULD-FIX/task-spec detail**, not an architecture blocker.

---

## Methodology preservation: PASS

The critical P1/P2 version boundary remains correct. `methodology_version` stays `"P1.0"` because P2 adds screening/presentation metadata rather than modifying the numerical ranking methodology. 

**PASS.**

---

## Recommended gate decision

| Area                                   | Verdict        |
| -------------------------------------- | -------------- |
| P1 methodology preservation            | **PASS**       |
| Reliability bands                      | **PASS**       |
| Ordinal semantics                      | **PASS**       |
| Unknown/missing reliability            | **PASS**       |
| `*_n` verification                     | **PASS**       |
| Screening architecture                 | **PASS**       |
| Actual P1 status vocabulary            | **PASS**       |
| Threshold configuration                | **PASS**       |
| `INSUFFICIENT_DATA` review requirement | **PASS**       |
| Explainability structure               | **PASS**       |
| Profile missing-data semantics         | **MUST-FIX**   |
| Config band validation                 | **SHOULD-FIX** |
| Enum persistence semantics             | **SHOULD-FIX** |

### Final: **HOLD for one small architecture correction.**

Once §5.4 is changed so that an unknown/missing benchmark group renders reliability as **`INVALID` rather than N/A/null**, I would mark **P2 Architecture v0.4 APPROVED** and move directly to reviewing the **P2.1 Benchmark Reliability task spec**.

In other words: the methodology itself is now settled; the remaining blocker is a representation-contract contradiction, not a redesign.
