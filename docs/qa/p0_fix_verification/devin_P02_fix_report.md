P0.2 is complete.

What was implemented:
- Replaced the raw-SIC `sic_sectors.yaml` with an investment-oriented taxonomy (`Agriculture`, `Materials`, `Energy`, `Industrials`, `Consumer Discretionary`, `Consumer Staples`, `Healthcare`, `Technology`, `Financials`, `Real Estate`, `Utilities`, `Communication Services`, `Services`, `Public Administration`).
- Added `sector_overrides`, `industries`, and `peer_groups` maps for the most common SICs; unknown SICs stay explicitly `Unknown`.
- `SectorClassifier.classify()` now returns `(investment_sector, investment_industry, peer_group)` without falling back to raw SIC descriptions.
- Added `sic_description` metadata to `Company`, the `companies` table, and the ingestion pipeline.
- `MetricsEngine` now carries `sic`, `sic_description`, `sector`, `industry`, `peer_group` and no longer stores SIC metadata as metrics.
- `score_universe` / peer metrics no longer treat `"Unknown"` `peer_group` as a real group; `peer_group_rank` and `peer_group_count` are `NaN` for `Unknown`.
- Added `ClassificationCoverageReport` and `validate_classification`; wired into `validate`, `rank`, and `pipeline`.

Verification:
- `pytest tests/unit -v` — 67 passed
- Full local `rank` — 1126 rows, securities validation PASS, classification validation PASS, `fake Unknown peer groups in ranking: 0`
- `export` produced `output/ranking_2026-08-29.csv|parquet|json` plus per-sector LLM packs

Sample coverage from the full run:
- `investment_sector` mapped: 91.0%
- `investment_industry` mapped: 60.2%
- `peer_group` mapped: 48.5%
- `fake Unknown peer groups`: 0

Commit: `cdd2c62` on `master` — "P0.2: investment sector classification taxonomy and validation".