# P44-T2 Challenger delta review — P44-T1 factor-attribution probes

**Verdict: NEEDS-WORK** — one blocking finding (label misdescription) + 6 advisories.
All headline numbers reproduce; methodology sound, leak-free, honestly bounded.

## F1 (blocking, moderate) — label_rank misdescribed
Report/verdict strings say "industry/beta-residualized rank label"; actual construction is
industry-median residualization ONLY (within-(date,group) pct rank of fwd_ret − group median;
labels.py:115-117). The beta-residualized variant is a different column (label_rank_mkt,
labels.py:130-138). Sites: factorattr44.py:333, :779; md:13,22; json:125. P1 conclusions
directionally unaffected (gap is less surprising under true construction), but the verification
report must state label construction correctly.

## Advisories (non-blocking)
- A1: P3 EW-universe proxy self-referential (top-20 ≈2.4% of universe), undisclosed (conservative direction).
- A2: complete-case attrition 94.7% disclosed only numerically; md lacks fraction.
- A3: P1 label-vs-dollar gap partly by construction (model trained on label_rank) — worth an explicit estimand sentence.
- A4: missing characteristics silently dropped rather than warned.
- A5: fired verdict branch (label-detectable/dollar-null) untested; coverage fields untested.
- A6 (nit): "successive-residualized" implemented as single+joint, not cumulative.

## Verified clean
P1 no residualization circularity (scores never residualized on label basis; dollar estimand
settles conviction-weighting); P2 within-week OLS→Spearman sound, all trailing/ffilled, no
full-sample params, 94.6% reproduces (0.0699877/0.0739534); P3 95 monthly obs, open-to-open
post-Friday entries, NW lag-3 HAC correct; P4 loadings correct, "linear rank level" bound kept;
static-premium distinction preserved; holdout mask clean (416 weeks, last Friday 2024-12-20).
