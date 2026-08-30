# Data Model

DuckDB database at
`C:\Intel\parquet\Fundamental_stock_ranking\fundamentals.duckdb`.
Schema is defined in `src/stock_fundamental/storage/duckdb.py`
(`DuckDBManager._ensure_schema`). Many columns are added via idempotent
`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, so the live schema is the union of
the `CREATE TABLE` and the `ALTER` statements.

## Tables

### `companies`
- `ticker` (PK), `cik`, `company_name`, `exchange`, `sic`, `sic_description`,
  `sector`, `industry`, `peer_group`, `active`
- One row per **ticker** (DEC-001). Multiple tickers may share a `cik`
  (multi-share-class; see P0.1 report for the 6 known groups).

### `filings`
- `cik`, `accession_number` (PK with cik), `form`, `filing_date`,
  `report_date`, `acceptance_datetime`, `primary_document`, `is_amendment`
- **Critical for P0.4**: this is the filing provenance source. Currently
  populated during ingestion; not yet joined back into ranking outputs.

### `raw_facts`
- `cik`, `ticker`, `taxonomy`, `concept`, `unit`, `value`, `start_date`,
  `end_date`, `instant_date`, `fy`, `fp`, `form`, `filed`, `frame`, `accn`
- Flattened every XBRL fact.

### `normalized_facts`
- Same shape as `raw_facts` but with `metric_name` (mapped via
  `config/xbrl_mapping.yaml` + `ConceptMatcher` fallback) and `concept`.
- Carries `form`, `filed`, `accn` — the per-fact provenance that P0.4 must
  surface.

### `fundamental_metrics`
- `cik`, `ticker`, `analysis_date`, `available_date`, `period_end`,
  `period_type`, `metric_name`, `metric_value`, `source_accn`
- One row per `cik/ticker/analysis_date/metric_name`. `source_accn` already
  exists — P0.4 must verify it is populated for every metric and expose it in
  ranking outputs.

### `factor_scores`
- `analysis_date`, `ticker`, `factor_name`, `factor_value`, `score`
- (P1 territory; historical factor scores.)

### `ranking_results`
- One row per `ticker` per `analysis_date`.
- Identity: `ticker`, `cik`, `company_name`, `sector`, `industry`,
  `peer_group`.
- Scores: `composite_score`, `data_quality_score`, six `*_score` group
  columns, `fundamental_percentile`, `fundamental_bucket`,
  `confidence_adjusted_score`, `data_completeness_score`.
- Coverage: `missing_factors`, six `*_coverage` columns.
- Ranks: `rank`, `sector_rank`, `industry_rank`, `peer_group_rank`,
  `*_count`, `best_in_industry`, `best_in_peer_group`.
- Provenance (P0.3): per-metric `*_level`, `*_group`, `*_n` siblings for
  relative metrics; `fundamental_percentile_level/group/n`.
- Flags/explain: `why_good`, `why_bad`, `quadrant`, `quadrant_intensity`,
  `investment_status`, `red_flags`, `positive_flags`, `red_flag_count`,
  `positive_flag_count`.
- Momentum/trend (placeholders): `score_change_1q`, `score_change_1y`,
  `quality_trend`, `fundamental_momentum` — **not yet implemented** (DEBT-004).
- Filing provenance (P0.4 target): `latest_filing_date`,
  `latest_fiscal_period` exist; per-metric filing/period provenance is the
  P0.4 gap.

### `ingestion_log`
- `ticker`, `cik`, `stage`, `status`, `duration_seconds`, `retrieved_at`,
  `error`.

## Storage layout (outside the source tree)

`C:\Intel\parquet\Fundamental_stock_ranking\`:
- `raw/sec/submissions/`, `raw/sec/companyfacts/`, `raw/sec/bulk/`
- `normalized/` (parquet)
- `fundamentals.duckdb`
- `output/ranking_YYYY-MM-DD.{csv,parquet,json}`,
  `output/llm_pack_YYYY-MM-DD_*.json`

## Open data-model questions for P0.4
- Is `fundamental_metrics.source_accn` populated for every metric, or only
  some? (must be verified, not assumed)
- Should ranking outputs carry one filing provenance per metric, or a
  per-ticker "primary filing" summary, or both?
- How are amendments (`is_amendment`) reflected in chosen facts?
