# P41-T34 Challenger C delta review — AM22 retail cost fixes

**Verdict: NEEDS-WORK** — 1 blocking, 2 major, 2 minor

## Blocking
### B1. Historical-unit conversion certified only for the matched minority — 71/185 events use non-economic filing-date boundaries; some "splits" may not be splits
Canonical direction/boundary correct (factor_after strict ordering, split-effective session uses
post-split units; AAPL/CMG/GE regressions exact in artifact). BUT production audit: only 114
exact ex-date boundaries vs 71 share-ordering fallbacks of 185 events. Fallback uses AM7
share-filing DETECTION date as execution boundary — not the split-effective session; can mis-unit
every execution between true ex-date and detection date (multi-month uncertainty, e.g. ARQT
2023-09-15 to 2023-11-03). Worse: ARQT's 1.5 factor has no provider timing match — external
check: ARQT has NO recorded split; its Oct-2023 share increase was an equity offering/pre-funded
warrant financing. One-time issuance + stable count passes AM7 stability logic because
serial-dilution rejection only detects continued compounding. If issuance falsely treated as
unit split, pre-event prices multiplied by 1.5 with no real price-unit change — corrupting share
counts in the opposite direction. Query weaknesses: _market_split_timing_rows selects only
capital_adjustment_factor NOT NULL rows even when preferring share_count_factor; no
source/status/class filtering.
Required: fail-closed or exclude uncertain windows unless independently confirmed true split
with exact ex-date; repair query/filtering; audit costed trades inside uncertain windows; rerun.

## Major
### M1. OU round-trip cost_bps mixes entry/exit-notional denominators
Each leg's total_bps normalized by that leg's own notional while gross_bps is return on original
entry capital — dimensionally inconsistent (example: correct drag 8.0bps vs computed 7.636bps on
winners, overstated on losers). Violates exact-inventory objective; slightly optimistic.
Required: consistent position-capital dollar basis.

### M2. Experiment-B grid economically infeasible/degenerate
Primary config $250k/$5k allows only 50 concurrent positions at 1x but observed max concurrent
OU positions = 438 — position_count_feasible_at_1x false. 11 of 12 cells infeasible; only
$500k/$1k feasible. Ratios identical across book sizes because repricing never capital-constrains
the tape. Did not false-pass (all cells fail anyway) but grid is not a deployable measurement.
Required: capital-constrain or mark infeasible cells non-deployable rather than informational.

## Minor
m1. combined n_costed_weeks=3 artifact (re-summarizing aggregated summaries).
m2. C sensitivity fixed-composition disclosure under-stated — position composition fixed, does
not evaluate lower-diversification retail redesign.

## Positive verifications
Canonical unit math/boundary correct; OU inventory carry correct; reversal netting correct
(1,646 net orders, $1,317.54 savings in production); binding participation correct (max 0.3476%,
no breach); cap-weight labeling correct; artifact complete. **The C retail/institutional
inversion is REAL fixed-weight nonlinear-commission economics, not a calculation bug** —
mechanism verified: ~200+ positions at 1% cap/2x gross means $1k positions at $100k book hit the
$1 minimum at 10bps/side vs 2bps at $500k. Position count should NOT mechanically scale with
book size for the certified-portfolio question — but sensitivity must not be read as optimized
retail implementation.
