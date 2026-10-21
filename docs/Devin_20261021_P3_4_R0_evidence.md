# P3.4 R0 gate evidence — pre-implementation verification

**Spec:** `docs/tasks/P3.4_value_trap_valuation_surfaces.md` **v3
APPROVED** (external review closed at round 3, `STATUS: APPROVED`
2026-10-21; commits `6a326b7` v1, `a8c48e7`/`88c4fc3`/`cb548f6` v2–v3,
`0816d45` approval header).
**Dependency:** P3.3 implementation **ACCEPTED** (external verdict
`STATUS: APPROVED` 2026-10-21; commits `48fa010` + `b7888ba`);
valuation-enabled full-universe `rank` persisted at
`analysis_date = 2026-10-20` (1,125 `valuation_evaluated=TRUE` rows,
3,377 legacy rows `valuation_evaluated IS NULL`).

Every check below was executed against the repo, DDL, config, or live
`data/fundamentals.duckdb` on 2026-10-21.

## R0.1 — condition model + verified vocabulary

`ScreenCondition` (`config/models.py:610–670`): ops `{==, !=, >=, >,
<=, <, IN, NOT IN}`; `IN`/`NOT IN` require non-empty list `value`;
ordering ops require numeric `value` unless `value_from` set.
`STATUS_VOCABULARY` (models.py:574–598): `quality_status` ⊇
{EXCEPTIONAL, EXCELLENT, GOOD, AVERAGE, WEAK, POOR,
INSUFFICIENT_DATA}; `quality_trend` ⊇ {IMPROVING, STABLE,
DETERIORATING, INSUFFICIENT_HISTORY}. The ruled VALUE_TRAP values
`{EXCEPTIONAL, EXCELLENT, GOOD}` / `DETERIORATING` are all valid
members. **PASS**

## R0.2 — `value_from` resolver root (engine gap confirmed)

`ScreeningEngine._resolve` (`ranking/screens.py:53–64`) walks dotted
attributes on `RankingFullConfig` only. `valuation` is **not** an
attribute of `RankingFullConfig` — `ValuationConfig` hangs off
`AppConfig` (`config/loader.py:33`, `app.valuation`, may be `None`).
A `value_from: "valuation.*"` path raises `ValueError` at engine
construction today — the R1 engine extension is required and bounded.
**PASS**

## R0.3 — reliability-column `value_from` restriction

`ScreenCondition._validate_reliability` (models.py:675–680) rejects
`value_from` paths not starting with `benchmark_reliability.` at
config load. Must admit `valuation.` roots (spec R1); resolved-threshold
member-name validation and dimension-consistency are new checks the
spec adds at engine construction (review-1 MF1/MF2). **PASS**

## R0.4 — ordinal-comparison coverage

Ordering ops route through `_reliability_comparison`
(screens.py:129–155, `IntEnum` ordinals via
`BenchmarkReliability[value]`, never lexical) only for columns ending
`RELIABILITY_COLUMN_SUFFIX = "_benchmark_reliability"`
(models.py:600). `peer_benchmark_reliability` qualifies; the metric-level
`{m}_{d}_reliability` columns do not — documented non-change; review-1
Q3 ruled population reliability only. **PASS**

## R0.5 — thresholds exist (single sources)

`ValuationConfig.min_benchmark_observations: int = 5` (validator ≥1)
and `min_reliability_for_value_trap: str = "MODERATE"` (validator:
`BenchmarkReliability` member name) — `config/models.py:319–320,
343–359`; shipped `config/config.yaml:90–91` carries `5` /
`"MODERATE"`. Resolved value is a member-name **string** —
`BenchmarkReliability[value]` accepts it directly. **PASS**

## R0.6 — persisted columns verified live

`ranking_results` = 458 columns (live
`information_schema.columns`, 2026-10-21). All spec-referenced
columns present: `fcf_yield_peer_group_{median,percentile,
observation_n,reliability,level,group}`, `peer_benchmark_reliability`,
`quality_status`, `quality_trend`, the eight absolute metrics
(`market_cap`, `enterprise_value`, `pe_ttm`, `ev_ebitda`, `ev_sales`,
`p_fcf`, `fcf_yield`, `peg`), and the score block (`valuation_score`,
`valuation_metric_coverage`, `valuation_metric_count`,
`valuation_status`, `valuation_relative_reasons`,
`valuation_missing_reasons`, `valuation_evaluated`) — DDL
`storage/duckdb.py:574–605`. **PASS**

## R0.7 — engine call sites

`ScreeningEngine` constructed at `cli.py:335` (`_cmd_screen`),
`cli.py:414` (`_cmd_stock_profile`), `export.py:153`
(`RankingExporter._derive`). All three contexts reach `app.valuation`
(the two CLI commands already hold `app`; `export_all` calls
`load_app_config()` at export.py:367). **PASS**

## R0.8 — derived `screens` / `screen_results` auto-flow

`RankingExporter._derive` (export.py:142–173) joins matched screen
names into the derived `screens` column in `screens.yaml` declaration
order; `_cmd_screen` writes `screen_<NAME>_<date>.csv` including the
screen's condition columns automatically (cli.py:357–371). Adding the
`VALUE_TRAP` block to `screens.yaml` flows through both surfaces with
no bespoke plumbing. **PASS**

## R0.9 — fail-closed masking

Every condition mask is `series.notna() & comparison`
(screens.py:107,127). Skipped/legacy rows carry NULL P3.3 payloads
(`relative.py::_empty_relative`). Live check: 3,377 legacy rows
(`valuation_evaluated IS NULL`) have `fcf_yield_peer_group_percentile`
non-NULL count = 0 on all three prior snapshots (2026-08-23/24/29) —
they can never satisfy the screen. **PASS**

## R0.10 — profile contract + discriminator (MF4 verified live)

`build_profile` (`reporting/profile.py`) reads one persisted row
verbatim; `_reliability` (profile.py:92–106) raises on
NULL/unparseable reliability; `screen_matches_for`
(profile.py:211–215) runs `apply_all`. **The `{m}_{d}_level`
discriminator is verified live** on the 2026-10-20 snapshot:
`pe_ttm_peer_group_level` = PEER_GROUP 544 + NONE 581 (all 1,125 rows
non-NULL) while `pe_ttm_industry_level` = NULL on all 1,125 rows
(declared dimension `peer_group`); same for `fcf_yield`. Legacy
snapshot 2026-08-29: **both** families NULL on all rows → the
"both NULL → `N/A`" branch; the "both non-NULL → `ValueError`"
invariant never fires on valid data. **PASS**

## R0.11 — CSV surface (NO-ADD ruling)

`MAIN_CSV_COLUMNS` (export.py:25–91) = 65 columns;
`MAX_MAIN_CSV_COLUMNS = 70` (export.py:93). Review-1 MF5 ruled the
freeze stands — no edit; discharge = ruling + measured coverage
recorded in the report. Parquet/JSON carry full fidelity.
**PASS**

## R0.12 — benchmarks parquet auto-flow

`_benchmarks_df` discovers metrics by `_{dim}_median` suffix
(export.py:189–195) — `{m}_peer_group_median` columns appear in
`benchmarks_latest.parquet` automatically; no code change. **PASS**

## R0.13 — measured live coverage + VALUE_TRAP dry-run

Snapshot 2026-10-20, 1,125 rows (all `valuation_evaluated=TRUE`):

| Measure | Value |
|---------|-------|
| `valuation_score` non-NULL | 332 (29.5%) |
| `valuation_status` | OK 40 / PARTIAL 292 / UNAVAILABLE 793 |
| `fcf_yield_peer_group_percentile` non-NULL | 326 |
| `fcf_yield_peer_group_observation_n` non-NULL | 544 |
| rows with `fcf_yield pct ≥ 75` | 97 (EXCELLENT 1, GOOD 17, no EXCEPTIONAL) |

**Dry-run of the shipped VALUE_TRAP predicate** (pct ≥ 75 AND obs_n ≥
5 AND peer rel ≥ MODERATE ordinal AND quality ∈ {EXCEPTIONAL,
EXCELLENT, GOOD} AND trend = DETERIORATING): **0 matches** —
deliberately narrow intersection; DEBT-010 precedent class
(calibration observation, not a defect; review-1 ruled the zero-match
is not grounds to loosen). **PASS (with disclosure)**

## R0.14 — test baseline

`pytest tests/` → 534 passed (chunked A/B/C per the documented
convention — monolithic run hits a resource limit). P3.4 adds ≥15
cases per spec R5; the baseline must be re-executed, not merely
collected. **PASS**

## R0 gate request

All 14 checks pass; R0.13 carries the disclosed zero-match dry-run
(mechanically correct at shipped thresholds — the screen is armed for
future snapshots, not tuned to fire on this one) and R0.10 records the
empirically verified dimension discriminator the MF4 profile contract
depends on. Requesting the R0 gate verdict: **implementation
authorization for P3.4 v3**.
