I reviewed **P1_ARCHITECTURE_SPECv5** end-to-end, including the sections changed from v4. My verdict:

# 🟢 P1 methodology gate: APPROVED — with 3 implementation clarifications

v5 successfully addresses the major issues from the previous review. In particular, the percentile implementation, PIT field, full transformation-chain parity test, PIT DQ, risk-code deduplication, methodology-version semantics, momentum-history definition, and benchmark exit criterion are now explicitly covered. 

I would **not request another architecture revision**. The remaining issues are implementation-level clarifications that should be handed to Devin before coding, rather than reopening the methodology.

---

## 1. 🔴 Fix parity wording: "eligible ticker" → **all 1125 tickers**

This is the one change I consider important.

The spec says:

> "reproduce ... for every eligible ticker"

but `eligible` is a **P1.4 confidence-ranking concept**. It means eligible for confidence-adjusted ranking, not whether the historical engine can reconstruct the security. 

The parity test itself is supposed to prove that **P1.1 hasn't created a second scoring implementation**, and therefore it should compare **all 1125 current-universe securities**, including those that later become confidence-ineligible.

You already correctly say a few lines later that the test is for the **full 1125-ticker universe**. 

### Change to:

> **When historical reconstruction is run for the current analysis_date, it must reproduce the existing current scorer's factor scores and composite_score for every ticker in the current 1125-security universe within tolerance.**

And:

> This parity test is independent of P1.4 `eligible` status.

This prevents a coding agent from accidentally skipping low-DQ companies and thereby hiding parity bugs.

**Priority: MUST FIX before task specification.**

---

# 2. 🟠 Remove "and momentum" from the risk-status definition

There is a small internal contradiction.

§6.2 says:

> `risk_status`: based on red flags with severity weighting, data quality, **and momentum**. 

But the actual risk algorithm does **not use momentum at all**:

```text
if any CRITICAL flag OR risk_score >= 8:
    CRITICAL
elif risk_score >= 4:
    HIGH_RISK
elif risk_score >= 2:
    CAUTION
elif dq < 30:
    INSUFFICIENT_DATA
else:
    NORMAL
```

That's actually the better design, because elsewhere the spec correctly says:

> "Risk is independent of quality"

and momentum is treated as a separate dimension.

### Change §6.2 to:

> * `quality_status`: based on composite_score and data quality.
> * `risk_status`: based on red flags with severity weighting and data quality.
>
> Momentum is a separate dimension and does not affect `risk_status` in P1.

This makes the architecture internally consistent.

**Priority: SHOULD FIX.**

---

# 3. 🟡 Fix one misleading explanation of Candidate B

The spec says:

> "Each percentage point of data quality costs ~1.27% of the multiplier." 

Mathematically, the ramp is:

$$
0.7/55 = 0.012727
$$

So each DQ point changes the multiplier by about **0.0127 absolute**, i.e. **1.27 percentage points of multiplier**, not "1.27% of the multiplier."

For example:

* DQ 40 → 0.491
* DQ 50 → 0.618
* Difference = 0.127

### Better wording:

> Each 1-point increase in DQ between 25 and 80 increases the multiplier by approximately **0.0127 (1.27 percentage points)**.

Minor, but worth correcting because this is methodology documentation.

**Priority: SHOULD FIX.**

---

# What I specifically checked

### ✅ Percentile problem is now properly resolved

This is substantially better than v4.

You now explicitly require a **single shared**:

`percentile_from_reference(reference_values, x)`

for both current and historical scoring. 

And you correctly restrict the parity guarantee to in-range values instead of claiming that the out-of-range fallback reproduces pandas semantics. The change log confirms this correction. 

**Approved.**

---

### ✅ PIT architecture is now coherent

The canonical field is explicitly `available_date`, with `filed` retained as provenance. Historical filtering is consistently defined as:

`available_date <= snapshot_date`

and you explicitly require the coding agent to use that field. 

The 10-K/A fixture is also exactly the kind of test I wanted:

* original filing: revenue 100
* amendment six months later: revenue 120
* snapshot between them
* expected historical value = 100



**Approved.**

---

### ✅ Current-date parity is now excellent

The six-stage test is strong:

1. raw factors
2. winsorized factors
3. percentile scores
4. inverse factors
5. group scores
6. composite

and it explicitly requires the **full 1125 universe**. 

This is probably the most important architectural safeguard in the whole P1 spec.

Only change **"eligible ticker" to "every ticker"** as described above.

---

### ✅ Historical DQ is correctly PIT

This is now explicit and correctly recognizes that DQ itself affects:

* confidence
* eligibility
* quality status

Therefore DQ cannot be calculated using today's complete history when reconstructing a historical snapshot. 

**Approved.**

---

### ✅ Risk deduplication is correct

The new rule:

> one flag code contributes at most once to `risk_score`

while multiple evidence records can remain in `red_flag_details` is exactly right. 

This avoids implementation-specific inflation of risk.

**Approved.**

---

### ✅ Methodology versioning is now clean

The distinction between:

* P1.0 = methodology release
* P1.1/P1.2/P1.3 = implementation milestones

is clear now. 

**Approved.**

One implementation note: don't populate `"P1.0"` into production outputs until the complete P1 methodology is actually accepted. During development, the coding agent should not independently bump it.

---

### ✅ Momentum architecture is good

I would leave the following untouched:

* 1Q / 2Q / 1Y / 1Y+1Q / 1Y+2Q / 2Y / 3Y anchors
* 0.5 / 0.3 / 0.2 weighting
* actual elapsed time for OLS
* multiplicative momentum confidence
* independent quadrant vs momentum confidence

The spec now explicitly explains that a strong momentum signal can have low confidence, which is exactly the distinction we want. 

**Do not reopen these decisions.**

---

# One thing I would NOT change

I would **not** try to eliminate survivorship bias in P1.

The document is now explicit that Option A intentionally uses today's 1125 securities and accepts survivorship bias while avoiding the additional complexity of reconstructing historical universes. 

That's an appropriate P1 engineering/methodology trade-off.

If later you want genuine historical backtesting, this becomes a P2/P3 research issue.

---

# Final verdict

| Area                          | Verdict                       |
| ----------------------------- | ----------------------------- |
| Historical PIT architecture   | 🟢 Approved                   |
| Frozen reference distribution | 🟢 Approved                   |
| Percentile implementation     | 🟢 Approved                   |
| Current-date parity           | 🟢 Approved after wording fix |
| Historical DQ                 | 🟢 Approved                   |
| Momentum                      | 🟢 Approved                   |
| Momentum confidence           | 🟢 Approved                   |
| Quadrants                     | 🟢 Approved                   |
| Quality/risk separation       | 🟢 Approved                   |
| Risk weighting/deduplication  | 🟢 Approved                   |
| Confidence model              | 🟢 Approved                   |
| Relative ranking              | 🟢 Approved                   |
| Methodology versioning        | 🟢 Approved                   |
| Benchmark handling            | 🟢 Approved                   |
| Sequencing                    | 🟢 Approved                   |
| Survivorship treatment        | 🟢 Approved                   |
| **Overall**                   | **🟢 APPROVE**                |

### Before handing tasks to Devin

I would make only these **three textual corrections**:

1. **Parity:** "every eligible ticker" → **"every ticker in the current 1125-security universe"**.
2. **Risk:** remove **"and momentum"** from the §6.2 definition.
3. **Confidence:** change "1.27% of the multiplier" → **"1.27 percentage points of multiplier per DQ point."**

After those, **I would consider v5 the final methodology specification and start implementation.**

The existing sequencing remains good:

**P1.5 → P1.3 → P1.4 → P1.1 → P1.2**. 

I would now move to **task-level Devin specs**, rather than another architecture-review cycle.
