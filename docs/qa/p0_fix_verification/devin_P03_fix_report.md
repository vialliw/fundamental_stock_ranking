P0.3 is complete.

Summary:
- Added `src/stock_fundamental/ranking/benchmark.py` with `attach_benchmark_metadata` helper and level constants.
- `add_peer_metrics` now attaches `_level`, `_group`, `_n` siblings to every `*_industry_median`, `*_industry_percentile`, `*_peer_group_median`, and `*_peer_group_percentile` column. Unknown groups produce `level=NONE`, `group=Unknown`, and `n=NaN`.
- `score_universe` attaches the same provenance to `sector_rank`, `industry_rank`, `peer_group_rank` (plus `*_rank_n` aliases) and to the global `fundamental_percentile`.
- `store_ranking` `_duckdb_type` now maps `Int64` and `Float64` nullable pandas dtypes to `BIGINT`/`DOUBLE` so sample sizes are not silently stored as text.
- Added `src/stock_fundamental/validation/benchmarks.py` with `BenchmarkValidationReport` and `validate_benchmarks`; wired into `validate`, `rank`, and `pipeline`.
- Updated `test_peer.py`, `test_ranking.py`, and `test_validation.py` with Unknown/small/normal benchmark cases.

Verification:
- `pytest tests/unit -v` — 70 passed
- Full 1,126-row `rank` — securities/classification/benchmark reports all PASS
- `export` produced CSV/parquet/JSON + per-sector LLM packs
- Benchmark distribution from full run:
  - 25,737 relative metric instances
  - PEER_GROUP: 11,031 | INDUSTRY: 13,580 | GLOBAL: 1,126
  - sample sizes: peer mean 22.2 / median 15; industry mean 24.0 / median 17
  - **silent fallback count: 0**

Commit: `a69df87` on `master` — "P0.3: benchmark integrity and provenance for relative metrics".