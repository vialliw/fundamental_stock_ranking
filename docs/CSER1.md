The most trainable edges are the ones with many independent samples, a clean label, and noise that doesn't swamp the signal. Ranked roughly by how well they train:

1. **Volatility forecasting.** Realized vol is far more predictable than returns (clustering, mean reversion). Train on HAR-style features plus implied vol, term structure, and VRP. The payoff is options structuring or sizing rather than direction.
2. **Cross-sectional equity ranking.** Predict next-week or next-month sector-neutral return rank across 500+ names. Features are momentum, short-term reversal, quality, revisions, and volume or flow. Each edge is small, but thousands of names × years gives enough samples to train on.
3. **Residual mean reversion (stat-arb).** Model the sector- and beta-neutral residual and predict its snap-back. It has a high count of independent bets and a clear label.
4. **Event drift.** Earnings surprise drift, index rebalances, and guidance revisions have clean timestamps and labels, though limited samples per year.
5. **Intraday microstructure.** Order-flow imbalance and queue features give millions of samples, but costs and execution decide whether it's profitable, so it's the hardest to realize.

**Avoid:** single-asset direction from price alone, deep nets on raw price series, and chart-pattern classifiers. They have few independent samples and a near-zero signal-to-noise ratio, so they overfit easily.

**Recommended starting point:** #2 plus #3 together, since they share a feature pipeline.
- **Model:** LightGBM, with the target set to the cross-sectional rank of forward residual return.
- **Validation:** purged K-fold with an embargo at least as long as the label horizon. Plain K-fold leaks.
- **Verify before trusting:** IC by year (should be positive in most years, not driven by one), decile spread that is monotonic, and net Sharpe after costs and turnover. Then run a shuffled-label test, which should give IC ≈ 0.

Realistic expectations: a good daily-horizon cross-sectional IC is 0.02-0.05, and anything much above that usually indicates leakage.

Want me to sketch the feature set and the purged-CV harness in DuckDB/Python?