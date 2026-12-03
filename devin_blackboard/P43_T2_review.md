# P43-T2 Challenger review — long-horizon economics

**Verdict: NEEDS-WORK** — 3 HIGH, 5 MEDIUM

## HIGH
### H1. Measured object ≠ retail-investable object; long/short decomposition absent
The cost model constructs symmetric long-D10/short-D1 (longhorizon43.py:455-492) but the caveat
calls the spread "what a buy-and-holder would earn" — conceptually false. Quantitatively material
at baseline 252d: raw means D1=15.53%, D10=18.92%; industry-residual D1=+2.98%, D10=+6.12% —
the short leg costs ~2.98% because bottom-decile BEATS its industry median. The +3.15% residual
spread is ~+6.12% long-side excess minus a NEGATIVE short contribution. Consistent with P4.2's
empty-short-leg finding. Required: long-only total return, long-only excess vs EW-universe/SPY/
industry-median, short-leg contribution incl borrow feasibility, long-short as ONE implementation.

### H2. "Annual rebalancing net positive" not a simulated investable strategy
Cost object frequency-based but horizon-independent, paired Cartesianly; gross is OVERLAPPING
spread not primary grid. Single-calendar vs staggered-ladder implementations undefined. Grid
dispersion enormous: mean +3.33%, min −5.98%, max +19.54%, 81.1% positive, median within-grid
t 0.64. Mean across 53 offsets ≠ one investor's outcome. Required: both implementations
explicitly, net-by-offset dispersion in markdown.

### H3. Beta/vol exposure unmeasured
Raw vs industry-residual near-equality does NOT rule out beta — within-industry beta tilt remains.
2020 formation year +14.55% vs ex-2020 mean ~+1.5%/yr — material regime concentration. Required:
decile-level trailing/forward beta+vol, market-only residual spread, long/short beta imbalance.

## MEDIUM
M1. Cost drag directionally biased downward: initial formation excluded (docstring mismatch),
final liquidation absent, weight drift unaccounted, borrow/margin excluded despite large short leg.
M2. Accrual ratios descriptive only — no uncertainty, overlapping inputs, annualized-5d not
harvestable by buy-and-holder. Need cumulative spread curves with block/bootstrap uncertainty.
M3. Static-premium interpretation unreconciled with sign flips — correct conclusion: data do not
demonstrate a stable positive long-horizon fundamental premium.
M4. Regime dependence disclosed but no ex-2020/rolling sensitivity.
M5. "independent n/grid" should be "non-overlapping n/grid".

## Verified PASS
Label timing correct (searchsorted side=right, shared kernel max diff 0.0); offset grids
enumerated not cherry-picked; spread charged both exits and entries; low-power caveats present.
