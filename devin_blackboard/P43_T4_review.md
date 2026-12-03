# P43-T4 Challenger delta review — P43-T3 fixes

**Verdict: APPROVED** — all HIGH fixes verified; 1 MEDIUM residual + 3 LOW editorial.

Verified: H1 decomposition math (three benchmarks per-name, sign conventions, internal
consistency 6.12−2.98≈3.15 residual spread); H2 staggered ladder (netting, endpoint liquidation,
borrow scenarios, gross arithmetic spot-check ≈16.9% vs reported 16.98%); H3 causal beta
(trailing 120d OLS, honest "partly beta-explained" verdict bands); M1 cost completeness
(formation+liquidation+drift bounds); M4/M5 dispersion/regime/independence language. Verdict
calibrated correctly both directions: non-certification, not measured absence.

MEDIUM (residual): "Best descriptive ladder" line selects max-total-return config (baseline 63d
long_only $500k 16.56%) without inline beta context — invites beta-as-alpha misreading; needs
"(total return; SPY excess ~+3%/yr)" clause.
LOW: D1 excess column overlapping-only; equal_weight benchmark is covered-universe not full
market; 189d semi-annual nearest-compromise disclosed.
