# P42-T4 Challenger Delta Review — P42-T3 fixes

**Verdict: NEEDS-WORK** — 2 HIGH, 3 MEDIUM. (Condensed; full detail in T3 evidence.)

## HIGH

### H1. The single most important statistical sentence is still absent
Every variant raw-dollar D10-D1 bootstrap 95% CI contains zero — FUND_ONLY [-9.0,12.8],
FUND_PURE [-6.2,15.5], PRICE_ONLY [-0.3,30.4], MINUS_REVERSAL [-4.3,22.2], REVERSAL_ONLY
[-5.0,20.3] — yet the report only gives a family-wise caveat, never the stronger unadjusted
null statement. Required: prominent top-line sentence in the first caveat section.

### H2. The M7 lag-1 inference is circular under persistent scores
If s_t ≈ s_{t+1} (FUND autocorr 0.918) and y depends on the persistent state, high lag-1 IC is
MECHANICALLY expected even with zero incremental multi-week information. The 98.6% retention
is not independent evidence of a slow alpha signal; the data are equally consistent with a
static characteristic premium (level effect — e.g. high-ROE stocks earning persistently
different average returns — economically distinct from harvestable timing alpha, and realized
weekly outcome ranks can still show near-zero autocorrelation because idiosyncratic noise
dominates small persistent mean differences). Required: reword verdict as descriptive
association only; add at least one identifying probe — score-INNOVATION IC, lagged IC
controlling for current score, or persistence-only null calibration; characteristic/spanning
controls before any "genuine alpha" language.

## MEDIUM

### M1. Lower-tail asymmetry drawn but long/short implication missing
FUND lower-tail within-subset IC 0.0015 (t≈0.29) vs upper-tail 0.0364 (t≈10.7): almost no
ordering discrimination among loser candidates — short-leg selection alpha unsupported.
Must be stated (with caveat that within-tail IC is not direct short-leg P&L).

### M2. Turnover/cost implications of slow scores absent
FUND prediction autocorr 0.918 makes turnover/rebalancing-frequency analysis essential;
report economics remain gross and unpriced.

### M3. Bootstrap caveat overclaims time-series dependence handling
Whole-week resampling preserves within-week cross-sectional dependence but treats weeks as
independent — does not respect temporal autocorrelation/vol clustering. Reword; ideally add
moving-block robustness.

## Verified PASS
H1 residualization math exact (both constructions, hand-checked synthetic); H2 bootstrap
mechanics sound (multinomial week counts, percentile intervals, adjacent differences in-draw);
H3 t-ratio withdrawn; M4 reversal language confined; M5 common complete-case (356,613 = 857.24×416
consistent across all 5 spaces); M6 unit metadata correct; M7 probe implementation careful;
rev_1w persistence 0.0079 plausible.
