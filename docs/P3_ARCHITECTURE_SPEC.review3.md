## Verdict: **APPROVE WITH 3 REQUIRED SPEC CLEANUPS — P3 methodology gate is effectively passed**

v0.3 resolves all three round-2 MUST-FIX items correctly: historical market cap now uses same-basis raw price × PIT shares, `shares_outstanding_asof` has the dual PIT condition plus deterministic precedence, and valuation benchmark sufficiency is separated from P2.1 group reliability. The ambiguous `price_asof()` contract is also fixed. 

I see **no remaining methodology/architecture blocker**. The three items below are specification consistency fixes; after correcting them, I would proceed directly to **P3.1 task-spec derivation without another architecture round**.

### REQUIRED CLEANUP 1 — P3.1 still requires split normalization even though no valuation uses split-adjusted prices

The architecture now says:

> `split_adj_close` is stored and tested, but is **never a valuation numerator**. Historical market cap uses `raw_close × PIT shares_outstanding`. 

And §4 reinforces that `split_adj_close` and `adj_close` are never valuation inputs. 

But §3.4 item 3 still makes this a gate-level P3.1 requirement:

> P3.1 **must ingest corporate-action data needed to normalize splits**, or defer historical market-cap valuation until basis consistency is proven. 

The second half is now obsolete: historical market-cap basis consistency no longer depends on split normalization.

This creates unnecessary P3.1 scope.

I'd change the contract to:

```text id="svfntj"
P3.1 valuation-critical fields:
    raw_close
    price_date
    source
    retrieved_at

Optional/audit market-data fields:
    split_adj_close
    provider adj_close
    split events

If split_adj_close is populated, its semantics MUST be declared and
empirically verified. Failure to provide split-adjusted history does
not block valuation because P3.1–P3.4 valuation calculations use
raw_close only.
```

Unless you have a separate near-term use for split-adjusted history, **do not make corporate-action normalization a prerequisite for P3.2**.

Also update the P3.1 task description, which currently still explicitly includes “split/corporate-action normalization.” 

---

### REQUIRED CLEANUP 2 — Fix `VALUE_TRAP` to use the new metric-level sufficiency contract

v0.3 correctly added:

```text id="9xj4f8"
{metric}_{dim}_observation_n
min_benchmark_observations
```

and states that the cheap percentile becomes NULL when metric observation count is insufficient. 

That helps because the screen's percentile condition will naturally fail on NULL.

But `VALUE_TRAP` only explicitly gates on:

```text id="5djnhe"
fcf_yield_peer_group_percentile
peer_benchmark_reliability
quality_status
quality_trend
```



Architecturally, I'd make both evidence requirements explicit:

```yaml id="jybq76"
- column: fcf_yield_peer_group_observation_n
  op: ">="
  value_from: "valuation.min_benchmark_observations"

- column: peer_benchmark_reliability
  op: ">="
  value_from: "valuation.min_reliability_for_value_trap"
```

Why bother if insufficient observation count already makes the percentile NULL? Because the screen then documents exactly what constitutes sufficient evidence instead of depending indirectly on P3.3's NULL-generation behavior.

The contract becomes very clear:

```text id="p32a6i"
VALUE_TRAP requires:

cheapness
AND metric sample sufficiency
AND group reliability
AND good quality
AND deteriorating trend
```

That's much easier to audit later.

---

### REQUIRED CLEANUP 3 — Acceptance criteria numbering should be AC1–AC15

The spec currently has **AC10** and **AC10b**, followed by AC11–AC14. 

Given how carefully you've been auditing completion reports against task specs, don't repeat the P2 numbering problem.

Renumber sequentially:

```text id="3t3sv4"
AC1  Provider abstraction
AC2  Price cache
AC3  PIT price
AC4  Staleness
AC5  Valuation formulas
AC6  Market-cap shares
AC7  FLOW/STOCK PIT
AC8  P1.0 parity
AC9  Cheap-percentile direction
AC10 Valuation coverage
AC11 Metric-level benchmark sufficiency
AC12 VALUE_TRAP
AC13 CSV discipline
AC14 Provider outage
AC15 Regression tests
```

Then require P3 task completion reports to reproduce applicable AC wording verbatim, as you did successfully toward the end of P2.

---

## Round-2 blockers — all closed

**Market-cap basis: PASS.** The new formula:

```text id="ndb3x4"
market_cap =
    raw_close_asof
    × shares_outstanding_asof
```

keeps both sides on the historical basis. P/E is sensibly derived from market cap / TTM net income, avoiding per-share split-basis complexity altogether. 

**Shares PIT semantics: PASS.** Both `instant_date <= D` and filing `available_date <= D` are now required, and amendments/duplicates use existing deterministic normalized-fact precedence. 

I particularly agree with the proposed no-fallback stance: don't silently substitute weighted-average diluted shares when point-in-time shares are unavailable.

**Metric benchmark sufficiency: PASS.** P3 now correctly distinguishes the two concepts:

```text id="xv6rde"
P2.1:
group population reliability

P3:
valid observations for this particular valuation metric
```



That preserves P2.1 instead of retroactively changing its semantics.

**Basis-neutral price selection: PASS.** `price_row_asof()` selects only the PIT row; metric definitions decide which price field to consume. 

---

## Strong PASS — valuation-score semantics

This is now well designed:

```text id="7n6zkq"
cheap_percentile:
    0   = expensive
    100 = cheap

valuation_score:
    weighted mean of valid cheap percentiles

valuation coverage:
    available configured weight
    / total configured weight

insufficient coverage:
    valuation_score = NULL
```



Keeping coverage separate rather than multiplying it into valuation score is consistent with the P1 confidence philosophy.

---

## Strong PASS — P1.0 methodology firewall

Keep §6 unchanged.

Valuation remains orthogonal through P3.1–P3.4, while any attempt to put valuation into `composite_score` requires P3.0, isolated historical scores, separate momentum baselines and another methodology gate. 

This is the most important governance decision in P3.

---

## One task-spec point to watch: P3.2 share coverage

The current SEC R0 evidence shows only ~33 tickers with the instant share concepts currently available, while the intended universe is roughly 1,100+. 

The spec appropriately expects re-ingestion and requires coverage measurement at P3.2 R0. 

Do **not** assume “near-universal coverage” until R0 proves it.

I'd make P3.2 a hard observation gate:

```text id="m6vn6s"
R0 must report:

universe ticker count
tickers with PIT shares_outstanding
coverage %
coverage by SEC concept
coverage by filing type
missing ticker sample/reasons
duplicate/amendment resolution counts
```

If coverage turns out materially poor, return to architecture review before inventing a fallback. In particular, **never silently use diluted_shares**.

This is not a reason to hold v0.3.

---

## Final gate

| Contract                             | Result                     |
| ------------------------------------ | -------------------------- |
| Round-1 MUST-FIX                     | **CLOSED**                 |
| Round-2 MUST-FIX                     | **CLOSED**                 |
| Raw price × historical shares        | **PASS**                   |
| Shares PIT availability              | **PASS**                   |
| Duplicate/amendment precedence       | **PASS**                   |
| FLOW/STOCK PIT semantics             | **PASS**                   |
| Metric observation sufficiency       | **PASS**                   |
| P2.1 reliability unchanged           | **PASS**                   |
| Cheap-percentile direction           | **PASS**                   |
| Valuation coverage                   | **PASS**                   |
| Missing-reason vocabulary            | **PASS**                   |
| VALUE_TRAP reliability               | **PASS**                   |
| P1.0 methodology firewall            | **STRONG PASS**            |
| Full-universe parity                 | **STRONG PASS**            |
| 65-column freeze                     | **PASS**                   |
| Split normalization P3.1 scope       | **CLEANUP REQUIRED**       |
| VALUE_TRAP explicit observation gate | **CLEANUP REQUIRED**       |
| AC numbering                         | **CLEANUP REQUIRED**       |
| **P3 methodology architecture**      | **APPROVE after cleanups** |

### Send back to Devin / PM architect

> **P3 Architecture v0.3 passes the methodology review subject to three required specification cleanups. No further architecture-review round is required after these textual/contract corrections.**
>
> 1. Remove the obsolete requirement that split/corporate-action normalization is required to prove historical market-cap basis consistency. P3 valuation now uses `raw_close_asof × PIT shares_outstanding`; therefore split-adjusted data may remain an audit/analysis field. If `split_adj_close` is populated, its semantics must still be declared and verified, but absence of split-adjusted history must not block P3.2 valuation.
> 2. Make the P3 metric-sufficiency requirement explicit in `VALUE_TRAP`: in addition to the FCF-yield percentile and P2.1 peer reliability, require `fcf_yield_peer_group_observation_n >= valuation.min_benchmark_observations`. Do not rely only on the percentile becoming NULL implicitly.
> 3. Renumber the acceptance criteria sequentially **AC1–AC15**; eliminate `AC10b`. Future task completion reports should preserve the applicable approved AC wording verbatim for auditability.
>
> **P3.2 R0 must measure actual `shares_outstanding` coverage before implementation assumptions are accepted. Do not assume near-universal coverage and do not silently fall back to `diluted_shares`; materially poor coverage returns to architecture review.**
>
> Preserve all other v0.3 contracts, especially `methodology_version = "P1.0"` through P3.1–P3.4, full-universe exact P1/P2 parity, FLOW/STOCK PIT semantics, metric-level benchmark sufficiency, and the 65-column CSV freeze.
>
> **After these three spec cleanups, mark the P3 methodology gate APPROVED and proceed directly to P3.1 task-spec derivation.**
