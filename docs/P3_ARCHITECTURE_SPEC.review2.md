## Verdict: **HOLD — v0.2 resolves the previous review, but 3 methodology contracts still need correction**

All **5 previous MUST-FIX** and **3 SHOULD-FIX** items have been addressed substantively. The P3 architecture is much stronger now, especially the separation of weighted-average diluted shares from point-in-time shares outstanding, the cheapness direction contract, valuation coverage, and the P1.0 firewall. 

I would **not yet release P3.1/P3.2 implementation**, though. Three new issues emerge from the now-more-precise specification.

### MUST-FIX 1 — The split-adjusted-price × historical shares contract is still internally inconsistent

The spec now correctly distinguishes raw, split-only-adjusted and total-return-adjusted prices. That's a major improvement. 

But this formula is still problematic:

```text
market_cap =
    split_adj_close_asof
    × shares_outstanding_asof
```



If `split_adj_close` expresses historical prices on today's/current split basis while `shares_outstanding_asof` is the historical filing's pre-split share count, the two are on **different share bases**.

Example:

```text
Historical state before 2:1 split

raw price                = $100
historical shares        = 10m
true market cap          = $1.0bn

current-basis
split-adjusted price     = $50

$50 × historical 10m
                         = $500m  ← wrong
```

You need one of two internally consistent contracts:

```text
A. raw_close_asof
   × historical shares_outstanding_asof
```

or:

```text
B. split_adj_close_asof
   × correspondingly split-adjusted historical shares
```

For market capitalization, **A is considerably simpler and safer**.

The statement that "`raw_close` ... is never a valuation input (it breaks silently across splits)" should therefore be reconsidered.  A split does not break `raw_close × contemporaneous historical shares`; adjusting only one side is what breaks market cap.

I'd freeze:

```text
market_cap =
    raw_close_asof
    × PIT shares_outstanding on the historical basis
```

For P/E, either use a consistently adjusted price/EPS pair or derive:

```text
P/E = market_cap / net_income_ttm
```

which can avoid some per-share basis complexity.

Corporate-action/split-adjusted data can still be stored and tested, but it should not automatically become the market-cap numerator.

---

### MUST-FIX 2 — `shares_outstanding` PIT semantics need an SEC availability-date contract

The correction from `diluted_shares` to point-in-time shares outstanding is absolutely right. The R0 finding is important: the existing diluted-share metric is overwhelmingly duration-based weighted-average data and cannot be used for market capitalization. 

But the proposed mapping says:

> `EntityCommonStockSharesOutstanding` / `CommonStockSharesOutstanding`, instant-dated. 

P3 needs to freeze **when that share count becomes knowable**.

The architecture should require:

```text
shares_outstanding_asof(D):

fact instant_date <= D
AND filing available_date <= D
```

and importantly use the share fact associated with a filing that was publicly available by D.

Don't infer availability from the share-count instant date itself.

I would add another rule:

> If multiple eligible share facts exist, selection must follow a deterministic SEC fact-precedence rule already used by normalized facts, rather than arbitrary MAX(value/date).

This matters particularly for amendments and duplicate XBRL contexts.

AC6/AC7 should explicitly cover the availability side of shares, not merely instant basis. 

---

### MUST-FIX 3 — Benchmark reliability is currently conflating group population with per-metric valuation availability

This one is subtle but important.

The spec says valuation relatives reuse P2.1 reliability bands because:

> cheap-vs-5-peers is weaker than cheap-vs-50. 

P2.1 deliberately defined reliability from **group population**, which was correct for its contract.

But valuation metrics have heavy domain missingness:

```text
peer group = 50 companies

P/E valid for 17
EV/EBITDA valid for 24
P/FCF valid for 12
FCF yield valid for 12
```

Calling P/FCF percentile **STRONG because peer_group_rank_n=50** would misrepresent the actual benchmark sample supporting that metric.

So don't change P2.1 reliability semantics—that would violate the frozen architecture. Instead P3 should introduce a valuation-specific **metric observation count**:

```text
pe_ttm_peer_group_observation_n
ev_ebitda_peer_group_observation_n
fcf_yield_peer_group_observation_n
...
```

Then distinguish:

```text
group population reliability
vs.
valuation metric benchmark sufficiency
```

You don't necessarily need another five-level enum. A minimum metric observation count could suffice initially.

For example:

```yaml
valuation:
  min_benchmark_observations: 5
```

A cheap percentile is NULL / `INSUFFICIENT_BENCHMARK` if fewer than that many valid observations exist.

This also makes the existing missing reason:

```text
INSUFFICIENT_BENCHMARK
```

well-defined. Right now §5.2 says this means “group too small → INVALID reliability,” but a large group with only two valid P/E observations has the same underlying problem. 

**Do not modify P2.1 `BenchmarkReliability`. Add a P3 metric-level sufficiency layer.**

---

## Previous five blockers — all PASS

The three-way price semantics contract is now explicit and total-return-adjusted prices are correctly prohibited as valuation prices. 

FLOW vs STOCK accounting semantics are now correctly separated, with TTM construction for duration measures and PIT latest observations for instant measures. 

Cheap-percentile directionality is frozen at **0 = expensive / 100 = cheap**, and directions are config-declared rather than inferred. 

Valuation coverage is properly separated from valuation score, and low coverage produces a NULL score instead of quietly treating one valid multiple like six valid multiples. 

`VALUE_TRAP` now has the required reliability gate, using ordinal reliability rather than lexical comparison. 

Those five round-1 issues are **closed**.

## Strong PASS — methodology firewall

Keep this unchanged:

```text
P3.1–P3.4
    methodology_version = P1.0

valuation
    = orthogonal axis

existing ranking outputs
    = bit-identical

P3.5
    = separate methodology gate
      if valuation enters composite_score
```



AC8's requirement for **full-universe exact parity**, rather than merely “all tests passed,” is exactly the right regression gate. 

## PASS — CSV decision

Keeping the 65-column CSV frozen through P3.1–P3.3 is preferable. Measure real valuation coverage first, then decide whether spending up to five remaining columns is worthwhile in P3.4. 

## PASS — market-data cache and outage handling

The previous append-only contradiction is gone. `market_prices` is now correctly described as an idempotent canonical cache with explicit upsert semantics. 

The outage policy is also now deterministic enough for task derivation: systemic failures and a configurable batch failure-rate threshold are distinguished from isolated ticker failures. 

### One SHOULD-FIX — clarify `price_asof()` notation

§3.3 still says:

```text
price_asof(ticker,D) = close/adj_close
```



Now that the architecture distinguishes three price bases, this is ambiguous.

Change it to return the selected row/date, not a vaguely chosen price:

```text
price_row_asof(ticker, D) =
    row where price_date = MAX(price_date <= D)
```

Then each metric explicitly selects `raw_close`, `split_adj_close`, etc. according to its frozen basis.

That prevents §3.3 from accidentally overriding §3.4/§4.

## Gate

| Contract                                       | Result          |
| ---------------------------------------------- | --------------- |
| Previous 5 MUST-FIX                            | **PASS**        |
| Previous 3 SHOULD-FIX                          | **PASS**        |
| Provider abstraction                           | **PASS**        |
| PIT price-date rule                            | **PASS**        |
| Three price semantics                          | **PASS**        |
| FLOW/STOCK accounting split                    | **PASS**        |
| Weighted-average diluted-shares correction     | **PASS**        |
| Market-cap price/share same-basis formula      | **MUST-FIX**    |
| Shares-outstanding PIT availability/precedence | **MUST-FIX**    |
| Cheapness direction                            | **PASS**        |
| Valuation coverage                             | **PASS**        |
| Metric-level benchmark sufficiency             | **MUST-FIX**    |
| VALUE_TRAP reliability                         | **PASS**        |
| P1.0 methodology freeze                        | **STRONG PASS** |
| Full-universe parity gate                      | **STRONG PASS** |
| 65-column freeze                               | **PASS**        |
| P3 task sequencing                             | **PASS**        |
| **P3 methodology gate**                        | **HOLD**        |

### Send back to Devin / PM architect

> **P3 Architecture v0.2 — HOLD. All round-1 issues are resolved, but three contracts require correction before implementation begins.**
>
> 1. Reconcile the historical price/share basis. `split_adj_close × historical unadjusted shares_outstanding` can be wrong across stock splits because only one side has been rebased. Recommended contract: market cap uses `raw_close_asof × PIT historical shares_outstanding` on the same historical basis, or explicitly adjust both price and shares to a common split basis. Revisit P/E accordingly; total-return-adjusted prices remain forbidden.
> 2. Freeze `shares_outstanding_asof(D)` PIT semantics explicitly: the share fact must satisfy both its instant-date condition and `available_date <= D`, with deterministic normalized-fact precedence for duplicate/amended eligible SEC facts. Never treat the instant date itself as the information-availability date.
> 3. Do not use P2.1 group-population reliability as a substitute for valuation metric sample size. Preserve P2.1 unchanged, but add P3 metric-level benchmark observation counts/sufficiency. A valuation percentile must be unavailable/`INSUFFICIENT_BENCHMARK` when too few valid observations support that specific metric, even when the overall peer group is large. Make the minimum observation threshold configurable.
>
> SHOULD-FIX: change §3.3 `price_asof = close/adj_close` into a basis-neutral `price_row_asof()` contract; each valuation metric then selects its explicitly approved price field.
>
> Preserve the orthogonal valuation architecture, `methodology_version = "P1.0"`, full-universe exact parity gate, 65-column CSV freeze through P3.3, and strict P3.1→P3.2→P3.3→P3.4 sequencing.
>
> **Do not start P3 implementation yet. Submit v0.3 for the methodology gate.**
