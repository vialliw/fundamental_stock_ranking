# P42-T2 Challenger Review — P4.2 Alpha Decomposition

**Verdict: NEEDS-WORK** — 3 HIGH, 4 MEDIUM, 1 LOW

The refit harness, strict validation masking, cache schema, and raw-dollar units are broadly
sound (fold logs identical across variants, prediction-only caches, no post-2024 contamination,
no unit flips). But central reconciliation conclusions are unreliable.

## HIGH findings

### H1. The "industry+beta" dollar residual is not a valid joint residualization — double-counts market beta
decomp42.py:311 subtracts industry median first, then :330-331 subtracts FULL beta_i × mkt.
Correct remaining exposure after industry-median subtraction is proportional to EXCESS beta
(beta_i − beta_G); subtracting full beta reintroduces market noise with negative sign (visible
symptom: every decile in that space is strongly negative, −23 to −34 bps/wk — subtracting
positive market drift twice). labels.py never validates this construction. The 6.97bps/wk
spread and dependent conclusions are unreliable.
Required fix: compare (A) beta-first-then-industry-median and (B) industry-first-then-excess-beta
constructions on a common complete-case sample; recompute all spreads.

### H2. "Flat middle/tails" binary assessment is noise-indistinguishable
Under random ordering the expected adjacent-inversion count is ~4.5 of 9; observed 5 — the noise
expectation, not structural evidence. Middle-range ratios are similar across spaces
(raw 0.58, industry-dollar 0.69, rank 0.61) yet classed differently purely by inversion counts.
Withdraw or replace with uncertainty-aware intervals (weekly bootstrap) and pre-specified shape
metric.

### H3. The 19x "rank inflation" t-ratio is not a statistically valid quantification
Ratio of t-statistics of different estimands; unstable with small denominator (raw NW t ≈ 1.52);
no uncertainty interval. Qualitative IC/economics gap is real, but 19x must not be quoted as a
measurement.

## MEDIUM findings

### M4. Reversal residualization supports only a narrow linear-marginal statement
Linear OLS residualization cannot remove nonlinear LightGBM reversal usage/interactions. Small
MINUS_REVERSAL IC decline doesn't isolate total contribution (correlated substitutes in retrained
trees). REVERSAL_ONLY IC 0.0594 shows substantial standalone reversal information. Correct
interpretation: small marginal/redundant contribution conditional on full feature set — NOT
"reversal unimportant". Report language must be confined accordingly.

### M5. Reconciliation spaces not on common complete-case sample
industry+beta loses short-history names (864.68 vs 857.24 mean count). Recompute on intersection.

### M6. JSON units mislabel unitless ranks as bps
rank means stored as ~4963 "bps" in machine artifact; markdown rescales correctly. Store explicit
unit metadata.

### M7. FUND_ONLY paradox unresolved — persistence/mechanical-rank channels unprobed
Required probes: week-to-week rank persistence of FUND_ONLY vs PRICE_ONLY predictions and of
underlying features; rank persistence of label_rank and dollar residuals; lagged-1-week IC decay
comparison; whether FUND IC is broad-but-tiny middle ordering vs tail alpha.

## LOW
### M8. No dollar spread survives family-wise significance
PRICE_ONLY raw spread NW t 2.03 < Bonferroni threshold across 5 variants × multiple spaces.
Multiple-comparisons caveat must be explicit.

## Positive verifications
Refit protocol fidelity pass (monkeypatch cannot affect folds/fitting/cache bytes); fold logs
identical; cache strictness pass; validation-window integrity pass; raw-dollar units pass;
beta timing mechanics pass in isolation.
