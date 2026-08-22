# Stock Fundamental — SEC Fundamental Data Ranking

A Python pipeline that ingests authoritative SEC/XBRL fundamental data for a configurable universe of US equities, computes point-in-time financial metrics, and produces a quality-based ranking.

## Quick start

1. Create and activate the virtual environment:
   ```powershell
   C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\Activate.ps1
   ```

2. Install in editable mode:
   ```powershell
   pip install -e ".[dev]"
   ```

3. Run the full pipeline:
   ```powershell
   python -m stock_fundamental.cli pipeline
   ```

4. View the latest ranking:
   ```powershell
   type C:\Intel\parquet\Fundamental_stock_ranking\output\ranking_latest.csv
   ```

## Commands

- `python -m stock_fundamental.cli validate-config`
- `python -m stock_fundamental.cli universe`
- `python -m stock_fundamental.cli ingest`
- `python -m stock_fundamental.cli ingest --ticker AAPL`
- `python -m stock_fundamental.cli normalize`
- `python -m stock_fundamental.cli metrics`
- `python -m stock_fundamental.cli rank`
- `python -m stock_fundamental.cli rank --date 2024-12-31`
- `python -m stock_fundamental.cli export`

## Architecture

```text
config/                 YAML configuration (universe, ranking, xbrl mapping)
src/stock_fundamental/
  config/               Pydantic models and YAML loader
  sec/                  SEC HTTP client and ticker/CIK resolution
  ingestion/            Raw data caching, pipeline, validation
  fundamentals/         Fact normalization, periods, metrics
  ranking/              Factor scoring, percentile, weighting, explain
  storage/              DuckDB / Parquet persistence
  reporting/            CSV / JSON / Parquet / Markdown output
  cli.py                Command-line interface
tests/                  pytest unit and integration tests
```

## Data directories

Runtime data lives outside the project tree under `C:\Intel\parquet\Fundamental_stock_ranking`:

- `raw/sec/` — immutable raw SEC responses
- `normalized/` — normalized facts
- `derived/` — derived metrics and rankings
- `fundamentals.duckdb` — analytical DuckDB database
- `output/` — CSV / Parquet / JSON / Markdown reports

## SEC Usage

The SEC requires a responsible `User-Agent`. The default placeholder is `StockFundamentalAnalyzer contact@example.com`. Update `config/config.yaml` with a real contact address before heavy or production use.
