# P5 content-level reconciliation — backup vs production (AC9)

Generated: 2026-12-14 · backup: `data/backups/fundamentals_20261213_preP5.duckdb`
(restored to scratch `p5_scratch_restore.duckdb`, sha256 72d7ed5a… verified)

Method: `SELECT <all pre-migration columns> FROM prod.T EXCEPT SELECT <same>
FROM bak.T` (and reverse) — multiset row-level diff on every column that
existed pre-migration (new columns run_id/score_type/period_end_flag/
ordering_fallback excluded by construction).

| table | columns compared | prod-not-backup | backup-not-prod | verdict |
|---|---|---|---|---|
| ranking_results | 458 | 0 | 0 | bit-identical row multiset |
| historical_scores | 12 | 0 | 0 | bit-identical row multiset |
| fundamental_metrics | 13 | 52,623 | 52,623 | diffs confined to sanctioned `period_end` repair |

The 52,623 differing tuples equal exactly the sanctioned T3 repair count —
each differing row is identical on every column except `period_end`, which
was repaired from the `available_date` stamp to the winning fact's true
reporting-period end (R14/R16). Sampled diffs confirm real period ends
(e.g. FIZZ 2026-05-02, OII 2025-12-31) replacing observation dates.

Conclusion: same snapshot records and values survived migration; the only
content delta is the spec-mandated repair.
