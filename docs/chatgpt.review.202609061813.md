I reviewed the **P1.2 draft specification** as the methodology gate, using the uploaded document as the authoritative source. The draft is substantially well structured, but I would **not approve it yet**. There are a few methodology decisions that should be closed before implementation.

## Verdict: 🟡 P1.2 NOT YET APPROVED — 3 MUST-FIX items

The overall architecture is sound. I would **not redesign P1.2**, but I would require the following changes before Devin starts coding.

---

# 1. MUST-FIX — Resolve the three methodological open questions explicitly

The biggest issue is that the document leaves three actual scoring-behaviour decisions as "Open Questions."

These cannot be delegated to the coding agent.

### 1A. Missing component → re-normalize weights

The spec currently chooses:

```text
missing component → remove it → re-normalize remaining weights
```

I recommend **APPROVE this choice**.

For example:

```text
1Q = +4
1Y = NaN
slope = +2

momentum
= (0.5 / 0.7) × 4
+ (0.2 / 0.7) × 2
= 3.43
```

This is preferable to treating the missing component as zero because zero would implicitly mean "neutral momentum," whereas NaN means "unknown."

The document already explains this rationale. 

**Decision:** keep re-normalization.

---

### 1B. `quality_trend` when 1Q is unavailable

This needs more careful treatment.

Current rule:

```text
score_change_1q = NaN
        ↓
quality_trend = INSUFFICIENT_HISTORY
```

even if:

```text
1Y change exists
slope exists
fundamental_momentum can be calculated
```

I recommend **keeping this rule for P1**, because `quality_trend` is explicitly defined as the short-term categorical trend based on `score_change_1q`. The document says exactly that. 

But this needs to be stated as a **final methodology decision**, not left as an open question.

More importantly, separate these concepts:

* `fundamental_momentum` = continuous composite signal
* `quality_trend` = 1Q categorical trend
* `quadrant` = quality × continuous momentum classification
* `momentum_confidence` = reliability

Otherwise the implementation agent could incorrectly make `fundamental_momentum = NaN` merely because `quality_trend` is `INSUFFICIENT_HISTORY`.

**Decision:** keep the current rule, but explicitly say:

> `quality_trend=INSUFFICIENT_HISTORY` does not by itself imply `fundamental_momentum=NaN`.

That distinction matters.

---

### 1C. Momentum = 0 → DETERIORATING

I recommend **keep the literal specification**:

```text
momentum > 0  → IMPROVING
momentum <= 0 → DETERIORATING
```

The document already explicitly establishes this. 

However, I would add a test for **tiny floating-point values around zero**, e.g.:

```text
+0.001 → IMPROVING
 0.000 → DETERIORATING
-0.001 → DETERIORATING
```

No need for a FLAT category in P1. It would change the intended 2×2 quadrant design.

**Decision:** zero = DETERIORATING.

---

# 2. MUST-FIX — Historical input must be explicitly filtered to the active methodology/current snapshot

This is the most important implementation clarification I see that isn't sufficiently specified.

P1.2 says it reads:

```sql
SELECT ticker, snapshot_date, composite_score,
       data_quality_score, methodology_version
FROM historical_scores
```

But it doesn't explicitly require filtering `methodology_version`.

That is dangerous.

P1.1 deliberately made the uniqueness key:

```text
(ticker, snapshot_date, methodology_version)
```

Therefore the table is designed to potentially contain multiple methodology versions.

P1.2 should **not blindly consume every version**.

The spec should require something equivalent to:

```sql
WHERE methodology_version = <configured/current methodology version>
```

and then use the eight snapshot dates associated with the requested `analysis_date`.

Otherwise, after a future methodology version is introduced, a query could return:

```text
AAPL
2026-08-29 P1.0
2026-08-29 P1.1
...
```

and the trajectory could become ambiguous or duplicated.

### Required clarification

Add to R1:

> `add_momentum` MUST consume only historical rows matching the active `methodology_version` and the requested `analysis_date` trajectory. Multiple methodology versions must never be mixed in a single momentum calculation.

This is particularly important because P1.1 explicitly stamps `P1.0`, while P1.2 itself is not supposed to alter the historical scoring methodology. 

**This should be a MUST-FIX before implementation.**

---

# 3. MUST-FIX — Define precisely what makes quadrant `INSUFFICIENT_HISTORY`

There is currently a subtle semantic coupling here.

R5 says:

> If `quality_trend == INSUFFICIENT_HISTORY`, quadrant = `INSUFFICIENT_HISTORY`. 

But R6 says quadrant and momentum confidence are independent. 

Those are compatible **only if we explicitly distinguish "insufficient history" from "low confidence."**

I recommend this exact logic:

```text
if fundamental_momentum is NaN:
    INSUFFICIENT_HISTORY

elif insufficient number of observations:
    INSUFFICIENT_HISTORY

else:
    classify quadrant from:
        composite_score
        fundamental_momentum
```

And **never**:

```text
momentum_confidence < X
    → INSUFFICIENT_HISTORY
```

For example:

| Composite | Momentum | Confidence | Quadrant                   |
| --------: | -------: | ---------: | -------------------------- |
|        75 |       +8 |       0.20 | HIGH_QUALITY_IMPROVING     |
|        75 |       +8 |       1.00 | HIGH_QUALITY_IMPROVING     |
|        75 |       -2 |       0.20 | HIGH_QUALITY_DETERIORATING |
|        75 |      NaN |       0.00 | INSUFFICIENT_HISTORY       |

That would make the independence principle completely unambiguous.

The document's example already points in this direction. 

---

# Things I reviewed and would APPROVE

## Momentum formula — 🟢

The formula is correct and internally consistent:

$$
M =
0.5\Delta_{1Q}
+0.3(\Delta_{1Y}/4)
+0.2S
$$

The normalization to points/quarter is particularly important. 

I would retain it exactly.

---

## Slope — 🟢

This is well specified.

Using:

```text
x = (snapshot_date - analysis_date).days / 91.25
```

rather than:

```text
x = 0, 1, 2, 3...
```

is the correct design for your irregular historical anchors.

The specification also correctly handles missing observations and requires ≥2 points. 

The irregular-date test requirement is good. 

---

## Momentum confidence — 🟢

The multiplicative design is appropriate:

```text
observation_factor × history_factor
```

rather than adding the two dimensions.

The reference values are internally consistent:

* 2 observations / 3Y → 0.50
* 4 / 3Y → 1.00
* 4 / 1Y → 0.33
* 2 / 1Y → 0.17



I would approve this unchanged.

---

## Quadrant labels — 🟢

The new five-state taxonomy is clear:

* HIGH_QUALITY_IMPROVING
* HIGH_QUALITY_DETERIORATING
* LOW_QUALITY_IMPROVING
* LOW_QUALITY_DETERIORATING
* INSUFFICIENT_HISTORY

and the quality threshold is configurable. 

Good.

---

## P1.2 scope isolation — 🟢

This is excellent and should remain strict.

The spec explicitly forbids changes to:

* P1.1 historical engine
* scorer
* metrics/PIT
* quality/risk
* confidence-adjusted score
* P1.5 meaningful-leader fields
* price momentum
* backtesting



Also, the proposed file scope is sensible. 

---

# One SHOULD-FIX: `historical --with-momentum`

I agree with making it optional.

This is preferable:

```bash
python -m stock_fundamental historical --date YYYY-MM-DD
```

→ P1.1 only

and:

```bash
python -m stock_fundamental historical --date YYYY-MM-DD --with-momentum
```

→ P1.1 + current ranking/momentum/quadrant

That preserves the existing P1.1 behavior and avoids unexpectedly changing a historical-data reconstruction command.

The current spec's approach is therefore good. 

I would simply close Open Question #4 as:

> **Approved: retain `--with-momentum` as an optional flag.**

---

# One SHOULD-FIX: clarify `snapshot_observation_count` precedence

The current design says:

> use P1.1 `snapshot_observation_count` if available; otherwise calculate it.

That's reasonable. 

But because P1.1 already defines this field, I'd make it stricter:

> When `snapshot_observation_count` is present, P1.2 MUST use it and MUST NOT silently replace it with a recomputed value. A mismatch between the stored value and recomputed count should be treated as a validation error/warning.

This prevents an unnoticed P1.1/P1.2 data-integrity discrepancy.

---

# Test plan: 🟢 very good

The test coverage is strong.

I particularly like that it tests:

* missing 1Q
* missing 1Y
* weight renormalization
* irregular slope dates
* flat slope
* confidence calculation
* empty historical data
* configurable quadrant threshold
* momentum = 0
* low-confidence/high-momentum independence
* full 1,125-ticker integration



One additional test I would add:

### `test_methodology_version_isolation`

Create historical data containing:

```text
AAPL 2026-08-29 P1.0
AAPL 2026-08-29 P2.0
```

and verify that P1.2 consumes only the configured methodology version.

This directly protects the MUST-FIX above.

---

# Final gate

| Area                                    | Decision            |
| --------------------------------------- | ------------------- |
| Architecture                            | 🟢                  |
| Momentum source                         | 🟢                  |
| Formula                                 | 🟢                  |
| Missing-component renormalization       | 🟢 **approve**      |
| Slope methodology                       | 🟢                  |
| Momentum confidence                     | 🟢                  |
| Quadrant taxonomy                       | 🟢                  |
| Confidence/quadrant independence        | 🟢                  |
| P1.2 scope isolation                    | 🟢                  |
| Test strategy                           | 🟢                  |
| CLI design                              | 🟢                  |
| Methodology-version isolation           | 🔴 **must clarify** |
| Quadrant insufficient-history semantics | 🔴 **must clarify** |
| Open methodological questions           | 🔴 **must close**   |

## **Decision: 🟡 HOLD — revise spec, then resubmit**

I would send Devin/PM **only these changes**, rather than asking for another architectural redesign:

1. **Close Open Questions 1–3 explicitly**:

   * renormalize missing weights = YES
   * missing 1Q → `quality_trend=INSUFFICIENT_HISTORY`, but does **not automatically make `fundamental_momentum` NaN**
   * momentum 0 → DETERIORATING

2. **Add methodology-version isolation** to R1 and an associated test.

3. **Define quadrant `INSUFFICIENT_HISTORY` from signal/history availability, not confidence**, so low confidence never overrides a valid calculated momentum signal.

4. Add the `snapshot_observation_count` integrity clarification.

After those textual changes, I would give the **P1.2 methodology gate 🟢 APPROVED FOR IMPLEMENTATION**. The underlying design is otherwise solid and is appropriately separated from P1.1/P1.3/P1.4.
