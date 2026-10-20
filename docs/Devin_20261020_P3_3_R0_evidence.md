# P3.3 R0 gate evidence — pre-implementation verification

**Spec:** `docs/tasks/P3.3_relative_valuation.md` **v2 APPROVED**
(external review closed at round 2, `STATUS: APPROVED` 2026-10-20;
commit `41faaf0` + header/status commit).
**Dependency:** P3.2 implementation **ACCEPTED** (external verdict
2026-10-20); valuation-enabled full-universe `rank` persisted at
`analysis_date = 2026-10-20` (1,125 `valuation_evaluated=TRUE` rows).

Every check below was executed against the repo, DDL, or live
`data/fundamentals.duckdb` on 2026-10-20.

## R0.1 — persisted metric columns (binding names)

`ranking_results` DDL (`storage/duckdb.py` ~L472–572) carries exactly
the six ratio columns the frozen config key set names — `pe_ttm`,
`ev_ebitda`, `ev_sales`, `p_fcf`, `fcf_yield`, `peg` (all `DOUBLE`) —
plus `market_cap`, `enterprise_value` (magnitudes; ruled NO relatives,
review-1 Q1). Live snapshot 2026-10-20 non-NULL counts over 1,125
evaluated rows: pe_ttm 796 / ev_ebitda 476 / ev_sales 751 /
p_fcf 639 / fcf_yield 747 / peg 500. **PASS**

## R0.2 — merge seam position

`_valuation_merge` (`cli.py:101–162`) runs **after** `score_universe`
and immediately before `store_ranking` at all three `_cmd_rank` call
sites (cli.py ~L235, ~L534, ~L745). `add_peer_metrics` runs inside
`score_universe` (`scorer.py:366`) — valuation columns are not in the
frame there. Relatives must compute post-`add_valuation` inside
`_valuation_merge` (reviewer-confirmed seam). **PASS**

## R0.3 — reusable machinery (unchanged primitives)

- `ranking/peer.py::add_peer_metrics`: groupby-transform median,
  `rank(pct=True)*100` percentile (average ties), per-metric group
  sample size, NULL/`"Unknown"` mask.
- `ranking/benchmark.py::attach_benchmark_metadata`: emits
  `{col}_level` (`PEER_GROUP|INDUSTRY|...|NONE`), `{col}_group`,
  `{col}_n`.
- `ranking/reliability.py::classify_reliability(n, bands)` +
  `BenchmarkReliability` IntEnum; bands defaults
  `invalid<2, low<5, moderate<10, good<20` via
  `ranking_cfg.benchmark_reliability.bands`
  (`config/models.py:428–452`).

All consumed read-only; no ranking-package modification. **PASS**

## R0.4 — reason vocabulary seam

`valuation/reasons.py`: `VALID_REASONS` frozenset + precedence +
`INSUFFICIENT_BENCHMARK` reserved in the module docstring ("reserved
for P3.3 — never emitted here"). P3.3 introduces a dedicated
`VALID_RELATIVE_REASONS = {INSUFFICIENT_BENCHMARK, NO_GROUP}` + own
validator (review-1 MF4); `valuation_missing_reasons` domain
unchanged. **PASS**

## R0.5 — deferred score fields absent (greenfield)

`valuation_score`, `valuation_metric_count`,
`valuation_metric_coverage`, `valuation_status` do not exist in code
or DDL — explicitly deferred to P3.3 by P3.2 v7 §Context. **PASS**

## R0.6 — config surface

`ValuationConfig` (`config/models.py:276`) fields today: `enabled`,
`price_source`, `issuer_classes_path`, `fact_adjudications_path`,
`exchange_calendar`. New keys required: `metrics` (frozen six-key
map), `min_coverage` (0.5), `min_benchmark_observations` (5),
`min_reliability_for_value_trap` ("MODERATE"). `config.yaml`
`valuation:` block mirrors the current keys. **PASS**

## R0.7 — skip-mode + non-mutation seams

`skipped_valuation_frame` (`engine.py:1188`) emits FALSE marker +
NULL payload without queries; `add_valuation`'s `{ticker}`-only merge
guard verifies every pre-existing column value-identical. P3.3
columns extend both contracts. **PASS**

## R0.8 — group columns present in results frame

`industry` / `peer_group` consumed by `add_peer_metrics` +
`_add_group_rank` inside `score_universe`; persist on
`ranking_results`. Live 2026-10-20 snapshot: 36 distinct peer_groups
(544/1,125 rows grouped), 44 distinct industries. **PASS**

## R0.9 — real-universe sufficiency measurement (disclosure)

Live snapshot `analysis_date = 2026-10-20`, evaluated rows only:

| Dimension | Groups | Median members w/ pe_ttm | Groups ≥5 pe_ttm | Rows w/o group |
|-----------|--------|--------------------------|------------------|----------------|
| peer_group | 35 | 7.0 (min 2, max 45) | 30 / 35 | **581 / 1,125 (52%)** |
| industry | 43 | 7.0 (min 0, max 54) | 33 / 43 | — |

`ev_ebitda` (thinnest metric): only **17 / 35** peer groups have ≥5
valid observations.

Implications (design-correct, not defects):

- **~52% of evaluated rows have NULL/`Unknown` peer_group** → those
  rows get `NO_GROUP` on the `peer_group` dimension with NULL
  percentile and no score contribution. This is the architectural
  contract (no cross-dimension fallback, reviewed and approved); the
  measured incidence is disclosed so the full-universe AC10 evidence
  is read correctly — a large `NO_GROUP` population is expected, not
  a defect signal.
- `INSUFFICIENT_BENCHMARK` will fire for a real share of
  metric×group cells (ev_ebitda worst). This is the MUST-FIX-3
  contract working as designed — cheap-vs-thin-sample is reported
  NULL, not silently accepted.
- `min_benchmark_observations = 5` (architecture example value)
  partitions the real groups as shown; 30/35 peer groups clear it
  for pe_ttm but only 17/35 for ev_ebitda.

**PASS (with disclosure)**

## R0.10 — baseline test inventory

498 collected tests pass (379 pre-P3 + 38 P3.1 + 81 P3.2 valuation),
chunked runs (monolithic run hits a resource limit — documented in
the P3.2 report). P3.3 adds ≥17 test cases per spec R6. **PASS**

## R0 gate request

All 10 checks pass; R0.9 carries a material disclosure (52% of
evaluated rows lack peer_group → expected `NO_GROUP` incidence;
ev_ebitda insufficiency in ~half of peer groups). Requesting the R0
gate verdict: **implementation authorization for P3.3 v2**.
