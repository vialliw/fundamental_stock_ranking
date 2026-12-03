# P43-T6 Challenger delta review — concentrated-pair grid (P43-T5)

**Verdict: APPROVED** — all 8 acceptance criteria verified; 2 MEDIUM residuals (editorial) + 6 LOW.

Verified: 10:3 sizing exact (PAIR_LONG_SHARE=10/13, SHORT=3/13, gross 1.0, net +0.538, no cap);
non-overlapping formation grids (min-gap criterion, disjoint offsets, no post-holdout leakage,
terminal-formation label exit correct); retail_delta_cost on every transition both directions +
endpoints; borrow on 3/13 short only (0.01×3/13=0.2308% exact); long-only-N dominance arithmetic
(−0.2308×22.76%=−5.25% short contribution verified vs report); certified=False language correct;
offset grids correctly labelled non-independent; artifact integrity (36 cells, all books/borrows,
n_missing=0).

## MEDIUM residuals
- M1: annualization uses nominal 252/H ppy but realized formation gaps are ~5-11% longer
  (step 14 vs 63d etc.) — headline nets ~5-10% above per-actual-year; signs/rankings unaffected;
  needs one disclosure sentence (concentrated-vs-decile comparison mildly favors pair).
- M2: "Best cell" line selects max of a +0.54-net-long metric without inline "(net-long; not
  alpha)" qualifier — same pattern T4 flagged; mitigated by caveats + certified=False line.

## LOW: L1 terminal formation mixes H-day vs gap-day periods (disclosed); L2 endpoint costs
excluded from net (~0.02%/yr, negligible); L3 missing-next-open dropna latent (n=0); L4 decile
baseline retains cancelled $8k cap default + net-0 exposure (non-fungibility in JSON note only);
L5 complete-case survivorship (inherited); L6 task-file spec filename typo (editorial).
