## Cross-sectional equity ranking, step by step

**1. Universe and timing**
- Use the point-in-time top ~1000 US stocks by liquidity (e.g. >$5M daily dollar volume, price >$5).
- Rebalance weekly. Features are computed at Friday close and the label starts from Monday's open, so there is no same-bar leakage.

**2. Label**
- Forward 5-day (or 20-day) return, with the sector and market component removed (subtract the sector median or regress out beta).
- Convert it to a cross-sectional rank (0-1) each date. This kills outliers and makes the target stationary.

**3. Features (z-scored or ranked per date, per sector)**
- **Momentum:** 12-1 month return, 6-1 month return
- **Reversal:** 1-week and 1-month return (these work in the opposite direction)
- **Volatility:** 20d realized vol, idiosyncratic vol, vol of vol
- **Liquidity and flow:** turnover change, abnormal volume, Amihud illiquidity
- **Quality and value:** gross profitability, earnings yield, accruals (use reporting-lag-adjusted fundamentals)
- **Revisions and surprise:** analyst revision breadth, earnings surprise
- **Market context:** the same features' dispersion that week, for regime interaction

Start with about 20 features. More mostly adds noise.

**4. Model**
- LightGBM with shallow trees (depth 3-5), strong regularization, and ~200-500 trees at a low learning rate.
- Benchmark it against a plain ridge regression on the same features. If LightGBM doesn't clearly beat ridge, the nonlinearity isn't helping.

**5. Validation**
- Purged walk-forward: train on years 1-N, test on N+1, then roll forward.
- Embargo of at least the label horizon (and longer for overlapping labels).
- Keep the final 1-2 years locked and touch them once.

**6. Portfolio construction**
- Long the top decile and short the bottom decile, sector-neutral, with a position cap of ~1% each.
- Add a turnover penalty or only trade when the rank change exceeds a threshold, because turnover is where most of the edge is lost.

**How to verify it's real**

| Check | Pass condition |
|---|---|
| Mean IC (Spearman, per week) | 0.02-0.05, t-stat > 3 |
| IC by year | Positive in most years, none dominating |
| Decile returns | Roughly monotonic, not just the extremes |
| Shuffled labels | IC ≈ 0 |
| Signal lagged +1 week | Decays gradually, doesn't collapse |
| Net Sharpe after costs | Still positive at 2x your cost estimate |
| Feature importance | No single feature carries it; if one does, check it for leakage |

**Common failure points**
- Fundamentals used before they were actually published (use the filing date, not the period end).
- Survivorship bias from a universe built on today's constituents.
- Short borrow cost and availability on small caps are ignored.
- Edge is concentrated in the smallest, least liquid names where you can't trade size.

Want the DuckDB schema and the feature SQL for step 3 next, or the purged walk-forward harness?