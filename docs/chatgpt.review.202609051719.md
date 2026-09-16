I reviewed the full **P1.1 Historical Engine task specification**. It is substantially better than the earlier progress summary, and most of the important safeguards are present. 

## Verdict: 🟡 NOT YET APPROVED — 1 MUST-FIX contradiction + several SHOULD-FIX clarifications

I would **not send this to the coding agent yet**. The architecture is basically sound, but there is one important internal contradiction that should be fixed before implementation.

---

# 🔴 MUST FIX #1 — R4 / AC5 contradiction

This is the biggest issue.

R4 says:

> `percentile_from_reference(...)` **BOTH** the current scorer and historical engine call. 

And AC5 repeats:

> a single reusable function is **used by both current and historical paths**. 

But immediately afterward, R4 recommends option **(a)**:

> Keep vectorized `rank(pct=True)` for the current scorer and use `percentile_from_reference` only for historical. 

Those are mutually incompatible requirements.

### Why this matters

You previously approved the P1 architecture with the requirement that the transformation chain be parity-tested, but **we don't need to force the production current scorer to abandon its existing vectorized implementation**.

In fact, the spec itself correctly recognizes that preserving the current path reduces regression risk. 

### My recommendation

Change R4/AC5 to:

> `percentile_from_reference()` is the single reusable implementation for historical frozen-reference percentile mapping. The existing current scorer may retain its vectorized `rank(pct=True)` implementation. A full-universe parity test verifies that the historical implementation reproduces the current scorer.

Then change AC5 accordingly.

**Do NOT require the current scorer to call `percentile_from_reference()` in P1.1.**

That is the safer implementation.

---

# 🟠 SHOULD FIX #2 — `snapshot_observation_count` is undefined

The output schema includes:

```text
snapshot_observation_count
```

and R8 says it should be produced. 

But the task doesn't clearly define **what it counts**.

Is it:

* number of historical snapshots calculated?
* number of non-NaN composite scores?
* number of available fiscal observations?
* number of snapshots with sufficient history?

This becomes important because P1.2 will consume the historical trajectory.

### Recommendation

Define it explicitly as something like:

> `snapshot_observation_count` = number of non-null `composite_score` observations available for that ticker across the generated snapshot dates.

If that's the intended meaning.

Don't leave this for the coding agent to infer.

---

# 🟠 SHOULD FIX #3 — `--date` semantics need clarification

The CLI says:

```text
python -m stock_fundamental historical [--date YYYY-MM-DD]
```

but then says it runs for the **current analysis_date**. 

What does:

```text
--date 2025-08-29
```

mean?

I think it should mean:

> Treat the supplied date as `analysis_date`, generate current + historical anchors relative to that date, and freeze the reference distribution from that date.

If that's the intention, explicitly state it.

Otherwise the coding agent could interpret `--date` as "only generate one snapshot."

---

# 🟠 SHOULD FIX #4 — DuckDB insertion is too loosely specified

This:

```sql
INSERT INTO historical_scores SELECT * FROM historical_df
```

is fragile. 

If DataFrame column ordering changes, the insert could silently put values into the wrong columns.

I'd specify explicit columns:

```sql
INSERT INTO historical_scores (
    ticker,
    snapshot_date,
    methodology_version,
    composite_score,
    growth_score,
    profitability_score,
    cash_generation_score,
    balance_sheet_score,
    shareholder_quality_score,
    stability_score,
    data_quality_score,
    snapshot_observation_count
)
SELECT ...
```

Also, the table currently has no explicit primary/unique constraint. The delete-before-insert strategy is acceptable for P1.1, but I'd at least require a uniqueness invariant:

```text
(ticker, snapshot_date, methodology_version)
```

No duplicate rows.

---

# 🟠 SHOULD FIX #5 — R2 says "sorted array", implementation doesn't sort

The documentation says:

> current universe's empirical distribution ... **sorted array**. 

But the implementation does:

```python
winsorized.values
```

without sorting. 

Interestingly, the supplied percentile implementation uses `<`, `==`, `min`, and `max`, so **sorting is not actually necessary for the current algorithm**.

Therefore this isn't a correctness bug.

But the spec should be internally consistent.

Either:

```python
reference = np.sort(winsorized.values)
```

or change the documentation from "sorted array" to "winsorized reference values."

I'd prefer sorting because it makes the semantic contract explicit and future implementations can use `searchsorted`.

---

# 🟢 R3 PIT design is good

This part is strong.

The spec explicitly requires:

```text
available_date <= snapshot_date
```

and prevents a second, independently implemented PIT filter. 

Reusing `MetricsEngine` for each snapshot is also a sensible correctness-first approach.

The amendment test is exactly the test we wanted:

```text
2024-03-01  10-K    100
2024-09-01  10-K/A  120
snapshot    2024-06-01
                    ↓
                  100
```



**Approved.**

One subtle point: the test currently demonstrates that `filed` is functioning as `available_date`, because the current implementation sets:

```python
available_date = filed
```

That's fine for the current dataset. Just don't let future code assume that `filed` and `available_date` are conceptually interchangeable.

---

# 🟢 R5 full-universe parity is excellent

This is probably the strongest part of the spec.

It explicitly requires:

* full **1125** universe
* not a sample
* current-date reconstruction
* six-stage comparison
* ≤1e-9 tolerance
* independent of `eligible` 

That's exactly what I wanted.

I particularly like this:

> **The test is independent of `eligible` — all tickers are compared.** 

That prevents P1.4's confidence gate from contaminating P1.1 methodology validation.

---

# 🟢 R2 frozen reference is correct

The specification correctly freezes:

1. winsorization bounds
2. percentile reference distribution
3. factor direction
4. group weighting
5. missing-factor handling 

This is exactly the design we agreed on.

---

# 🟢 Scope control is good

The non-goals are excellent:

* no momentum
* no slope
* no quadrants
* no historical-universe reconstruction
* no DQ changes
* no P1.3/P1.4 redesign 

That should prevent scope creep.

---

# 🟢 Methodology version is correct

The spec correctly treats:

```text
P1.1 = task
P1.0 = methodology release
```

and sets historical results to `P1.0`. 

This matches the architecture decision we previously approved.

---

# One concern about performance — acceptable for now

The spec acknowledges that it will potentially process the ~9M-row facts dataset **eight times**. 

I'm okay with this for P1.1 because:

> **correctness first, optimization later**

is explicitly stated.

But I would add one requirement:

**The completion report must record actual runtime and peak-memory observations.**

Don't optimize yet; just measure it.

That gives us evidence for deciding whether P1.1.1 or a later optimization task is needed.

---

# Final decision

### 🟢 Methodology/design: essentially approved

The major architectural pieces are correct:

**PIT → frozen reference → historical transformation → full parity → historical_scores → P1.2**

### 🔴 Before implementation, fix:

**R4 / AC5 contradiction.**

My preferred resolution is:

> Keep the current scorer's vectorized `rank(pct=True)` path unchanged. Use `percentile_from_reference()` for the historical frozen-reference path, and prove equivalence through the full 1125-ticker parity test.

### 🟠 Also clarify:

1. Definition of `snapshot_observation_count`
2. Exact semantics of CLI `--date`
3. Explicit DuckDB INSERT columns + duplicate invariant
4. "sorted reference array" wording/implementation

After those changes, **I would give P1.1 a 🟢 implementation gate**.

The rest of the spec is strong enough that I would **not ask for another architecture revision**.
