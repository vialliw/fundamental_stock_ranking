## Bottom line

Your own numbers point to one cause. **IC > 0 with a flat decile spread and turnover of ~2.9/week means the signal is a weak, fast-decaying reversal effect, and you're trading it with the wrong tool.** Top/bottom decile selection concentrates turnover in the noisiest part of the ranking. Fix the portfolio layer and a few correctness issues first; then decide whether to continue.

## Correctness issues to check first (these can move results)

1. **Market cap across splits.** You use *raw* close × latest PIT diluted shares. After a split, the raw price drops but the share count stays stale until the next filing, so mcap is off by the split factor for up to ~3 months. That contaminates earnings yield and book/price (clipped at ±5, but still wrong) and the universe's $-volume logic. Fix by split-adjusting the share count using the adj/unadj close ratio since the filing date.
   *Verify:* assert that mcap is continuous (±~15%) across known split dates.
2. **Diluted shares are a weighted-average flow, not a point-in-time count.** Prefer `dei:EntityCommonStockSharesOutstanding` (cover page), and handle multi-class issuers (GOOGL, BRK) so you don't double-count or undercount.
3. **Context features are degenerate.** The 16 industry-dispersion features are constant within industry-date. If they're z-scored within industry, they become 0. If not, then for ridge they are pure industry×date intercepts, which are noise against a demeaned label. Drop them for ridge. For LightGBM, test whether they add anything via ablation.
4. **Label/portfolio mismatch.** Your label ranks (return − industry median) *globally*, so high-vol industries dominate the tails, but you build the book sector-neutral. Rank within industry/sector, or vol-scale the label (divide by trailing idio vol). Make the beta-adjusted label primary, and enforce beta neutrality in the portfolio, since a sector-neutral book can still carry market beta.
5. **Ridge alpha = 1** on ~600K rows of z-scored features is effectively OLS. Tune it with inner time-series CV (try 1e2–1e5).
6. **H20 t-stat.** Weekly overlapping 20d labels are autocorrelated. Use Newey-West (lag ≥ 3–4) or a block bootstrap, because t = 1.60 is already overstated.
7. **Survivorship direction.** It biases *reversal* signals upward (losers that went bankrupt or were delisted are missing). The true IC is probably lower than 0.011.

## Your questions

**1. Biggest EV improvement: portfolio construction, then horizon structure, then labels; features and universe come last.**
- First, decompose **gross vs net**: report gross Sharpe, break-even cost (bps/side), and the cost drag. At 2.9 turnover × 10 bps ≈ 29 bps/week ≈ 15%/yr, so a signal with IC 0.011 can't pay for that.
- Replace top/bottom decile with **score-proportional weights over the full cross-section** (vol-scaled, sector- and beta-neutral, capped). A weak linear signal lives in the bulk, not the tails, which is why your decile spread is ~0 while IC is positive. Also print mean forward return by decile *within sector and vol-adjusted* to see where the IC comes from.
- **Split fast and slow signals.** Ridge at H5 mixes reversal (decays in days) with fundamentals (decay over months). Train a slow model (momentum, quality, value; labels at 20-60d; monthly rebalance, turnover ~0.1-0.2) separately from a fast reversal overlay.
- Universe: test IC and *net* alpha by dollar-volume tercile. IC usually rises as liquidity falls, but costs rise faster. The 10 bps flat cost is too high for large caps and too low for $5M-ADV names, so use a cost model that scales with ADV.

**2. Cadence.** Daily signals with horizon-matched overlapping cohorts are better: ~5× more training rows (correlated, but still useful for LightGBM), smoother turnover, and no dependence on Monday-open auction noise. Before switching, plot the **IC decay curve** (1, 2, 3, 5, 10, 20d) and split returns into overnight vs intraday. If most of the 5d IC is bid-ask bounce or overnight gap, it won't survive execution.

**3. Turnover control (in order of impact).**
- **Hysteresis bands:** enter at top 10%, exit only when the name falls below ~top 30-40%. Your 0.05 rank-change gate acts on signal change, not on position state, and breaks neutrality.
- **EMA-smooth the score** with a half-life near the signal's half-life.
- **Partial adjustment** toward the target (Gârleanu-Pedersen: trade a fraction toward an "aim" portfolio that blends expected future alphas).
- **Optimizer with an L1 cost term:** max α'w − λw'Σw − c·|Δw| with sector/beta/cap constraints (cvxpy). This is the standard production answer.
- Check how turnover is defined: if it's Σ|Δw| on gross 2.0, then 2.9 means ~72% of the book flips weekly.

**4. Residual reversal.** Yes, expect `resid_z`/`resid_cum5` to dominate at 1w, but post-2010 in liquid US names that effect is small. Test it:
- **Ablation:** drop residual features, then fundamentals, and compare IC. Also regress the L/S returns on FF5 + MOM + short-term-reversal to see if you've just rebuilt the STR factor.
- **Better residuals:** PCA/eigenportfolio residuals (Avellaneda-Lee, ~10-15 factors) or style-factor residualization, with the industry-EW factor as one input. Equal-weight industry with a few names is a noisy factor.
- **OU framing:** fit AR(1) on the *cumulative* residual (~60d), derive κ and half-life, compute the s-score, and trade only names with short half-life and |s| large. This gives fewer, higher-conviction trades.
- **Condition on news/volume.** Reversal after high abnormal volume or earnings tends to turn into continuation. Flag earnings weeks using filing dates and test `resid_z × abnormal_vol`.

**5. PIT fundamentals engine.**
- **Brute-force oracle test (highest value):** for ~200 random (ticker, date) pairs, recompute each feature by "per (concept, period) take the max-filed fact with filed ≤ D" and assert equality with your regime map. This catches most subtle bugs.
- **A→B→A restatements:** "earliest filing date among facts carrying the winning value" backdates a value that reverts to an earlier one. Rare, but the oracle will catch it.
- **Acceptance time:** use SEC acceptance timestamps. Filings accepted after 4pm on D aren't known at Friday close.
- **Lag vs 8-K:** earnings releases (8-K) precede the 10-Q/10-K, sometimes by weeks. Using 10-Q dates isn't leakage but it delays the info, so you under-measure the fundamental signal and misalign event drift.
- **Fiscal-period identification:** use period start/end dates, not the XBRL `fy`/`fp` tags (unreliable). Handle 52/53-week years (364/371d), transition periods, and fiscal-year-end changes.
- **YTD differencing vintages:** Q2 = H1 − Q1 mixes filing vintages if Q1 was restated. Add a flag and compare against direct ~90d facts where both exist.
- **Tags and sectors:** concept aliasing (Revenues vs RevenueFromContractWithCustomer…, ASC 606 in 2018) likely explains your 40% gross-profit coverage; derive GP = revenue − cost of revenue where missing. Exclude dimensional (segment) facts, and drop financials from GP/FCF features.

**6. Keep going?** The weekly, public-data, US mid/large-cap cross-sectional ML class is *largely* capped. IC ~0.01-0.02 gross is about what's available there, and real implementations win through low costs and breadth, not feature cleverness. But your result doesn't yet show the class is dead, because the portfolio layer is a known weak point. I'd **time-box three pre-registered experiments** and stop if they fail:

| Experiment | Gate to continue |
|---|---|
| A. Slow composite (momentum/quality/value), H20-60, monthly, score-weighted | IC ≥ 0.02, net Sharpe > 0 at 2× costs |
| B. OU/PCA residual reversal, trade only |s| extremes, hysteresis, optimizer | Per-trade expectancy ≥ 3× round-trip cost |
| C. Liquidity-tercile + ADV-scaled cost study | Positive net alpha in some tercile |

If none clears, write the negative result and redirect effort to a different class (vol forecasting or event drift), keeping the PIT infrastructure, which is the reusable asset.

What is the exact turnover definition in your simulator (Σ|Δw| against gross 2.0, or per side)? That decides whether the cost drag is 15%/yr or 7%/yr, and how much of the gap the portfolio fixes can close.