# P42-T6 Challenger Delta Review — P42-T5 fixes

**Verdict: NEEDS-WORK** — 1 HIGH, 3 MEDIUM, 1 LOW (statistical-inference calibration round)

## HIGH
### H1. Innovation IC is not a necessary/identifying test of timing alpha — static-premium tilt overconfident
Mechanics verified (overlapping tickers, within-week percentile ranks), but: (1) noise-dominated
innovations attenuate toward zero even if timing alpha exists — no power/MDE calibration reported;
(2) slow/nonlinear/horizon-mismatched timing need not appear in weekly linear rank innovations;
(3) even pure level models mechanically produce positive innovation covariance
(Cov = beta(1-a)Var(x) > 0) — the moment has no unique static-vs-timing interpretation without an
explicit measurement model. "Necessary" and "direct evidence" language must go. Required:
power/attenuation paragraph with minimum detectable effect + expected innovation IC under at
least one noisy-static model and one small-timing alternative; verdict recast as non-identifying.

## MEDIUM
### M1. Positive controlled-lagged IC is an errors-in-variables moment, not timing support
Under noisy-static model, Cov(s_{t-1} − λs_t, y) = β(1−λ)Var(c) > 0 mechanically. Remove from
positive_timing_support; label as non-identifying diagnostic consistent with both hypotheses.

### M2. "Label persistence ruled out" overclaims
Measured autocorr 0.0146 has weekly std 0.136 — noise-dominated measurement cannot rule out small
persistent conditional-mean components. Reword as power-aware negative result.

### M3. Spearman/Pearson mismatch in AR(1) null
Spearman autocorr 0.9181 fed directly as Gaussian Pearson AR coefficient; proper inversion gives
~0.925. Doesn't overturn qualitative result but calibration isn't "matched" as claimed. Fix by
inverting relation or numerically matching simulated rank autocorr.

## LOW
### L1. 0/200 MC count needs plus-one resolution statement (p ≲ 0.005), never exact zero

## Verified PASS
Innovation mechanics; controlled-lag arithmetic; AR(1) algebra within narrow model; turnover
half-L1/52x math exact; gross-cost caveats; programmatic top-line null statement; bootstrap
caveat; short-leg implication language.
