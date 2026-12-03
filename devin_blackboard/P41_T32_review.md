# P41-T32 Challenger C review — AM21 retail cost model

**Verdict: NEEDS-WORK** — 2 blocking, 2 major, 2 minor

Reviewed implementation commit 8d6cb88 against spec v13/v13.1/v13.2 AM21.
Orchestrator post-review verification: B1 CONFIRMED on production data — CMG 2024-06-21
(pre 50:1 split) prints Open/Close/RawClose ~$64 in price_panel.parquet while the actual
traded price was ~$3,200/share; execution share counts computed from these prices are wrong
by the exact split factor (50x for pre-split CMG, 4x for pre-split AAPL).

## Blocking findings

### B1. Execution "raw" prices are split-adjusted current-unit prices — historical share counts wrong by exact split factors
AM21 requires actual share counts (notional ÷ price at trade time). Implementation reconstructs
executable prices as Open × RawClose/Close shifted one session (pipeline41.py:833-855), but
both series are split-adjusted to current units (established AM1/AM7; features.py:116-124).
The RawClose/Close ratio captures only dividend adjustment, not split units. No split-unit
conversion is applied to execution prices. Corrupts nonlinear commission (experiments.py:348-350)
and TAF/CAT share fees (:431-433): forward split k → model shares k×actual; reverse split r<1 →
r×actual. Not masked by the $1 minimum in general (reverse-split example: 8:1, actual $12.50
prints as $100 → $5,000 sale really 400sh/$2.00 commission, model charges 50sh/$1.00 — 50%
undercharge). Regression test test_statarb_p41.py:2315-2327 uses constant synthetic ratio,
cannot catch split-unit jumps.
Required fix: construct execution prices in historical traded units via the split-unit factor
as of the EXECUTION date (not decision date), real-data AAPL/GE/CMG regressions, explicit
boundary handling at split-effective sessions.

### B2. Experiment B uses per-name maximum cap as every trade's weight — optimistic lower-bound cost
portfolio.name_cap is a hard maximum (config/statarb.yaml:77-80), not a certified position size.
Because the $1 minimum is nonlinear, cap-weight pricing minimizes commission bps whenever the
minimum binds. At $100/$250k: cap 1.0% → 8bps round trip; half-cap → 16bps; quarter-cap → 32bps.
B gross expectancy ~17.7bps/trade — half-cap error ≈ 45% of the entire edge; quarter-cap exceeds
it. Gate can false-pass. Disclosure ≠ certification; AM21 requires gates re-evaluated under
exact retail costs.

## Major findings

### M1. OU exits don't carry entry share inventory
reprice_ou_trades_retail prices exits with the same fixed dollar weight at the EXIT price
(experiments.py:744-777); actual exit must liquidate entry shares N/p0, not N/p1. ~9% commission
error per 10% price move, directionally biased.

### M2. AM21(d) production re-evaluation artifact not yet produced
experiments_report.json is still institutional-era (institutional cost strings at lines 62/78/94,
no cost_model_comparison payload). Gates/dual verdicts/sensitivities not yet evidenced on
production data. Required: run experiments+report path and archive dual-cost machine artifact.

## Minor findings

### m1. Participation audit reported but not binding
participation_pass computed (experiments.py:599-601) but nothing changes on breach — zero-impact
verdict not fail-closed.

### m2. Same-session reversal order convention undefined
OU sim charges exit+re-entry as two independent minimum-commission orders; score-weighted book
nets to one signed weight change. For long→short flips both legs are sells and could execute as
one net order — order-count-dependent minimum economics need a spec convention.

## Positive verifications
Scalar IBKR formula exact incl. 200-share boundary and 1% cap; anchors within ±$0.03; SEC/TAF
sell-side and CAT both-side signs correct; conservative fail-closed on ambiguous unsigned input;
spread charged both sides; 2x stress correct; next-session alignment correct, no off-by-one
leakage found; fractional shares spec-consistent; dual verdict labeling correct in current code.
