# Architecture

## Repository layout

```
fundamental_stock_ranking/
├── config/                YAML configs (validated by Pydantic)
├── docs/                  project-control + review docs (this folder)
├── src/stock_fundamental/
│   ├── cli.py             argparse CLI
│   ├── config/            loader.py, models.py (Pydantic)
│   ├── sec/               client.py (data.sec.gov), mappings.py (ticker→CIK/SIC)
│   ├── ingestion/         pipeline.py, bulk.py, filings.py, raw_store.py,
│   │                      cloud_sync.py, validation.py
│   ├── fundamentals/      normalize.py, periods.py, metrics.py, sector.py
│   ├── ranking/           scorer.py, peer.py, benchmark.py, momentum.py,
│   │                      quadrant.py, flags.py, explain.py
│   ├── reporting/         export.py, llm_pack.py
│   ├── storage/           duckdb.py
│   └── validation/        securities.py, classification.py, benchmarks.py
├── tests/                 unit/ + integration/ + fixtures/ (sanitized AAPL)
├── pyproject.toml
└── README.md
```

## Data flow

```
config ─▶ sec/client.py ─▶ ingestion/pipeline.py
        │                     ├─ raw_store.py  (immutable SEC JSON cache)
        │                     └─ filings.py    (filings table)
        ▼
   fundamentals/normalize.py   XBRL concept → metric_name
        ▼
   fundamentals/periods.py     annual / YTD / TTM
        ▼
   fundamentals/metrics.py     per-(cik,ticker) point-in-time metrics
        ▼
   ranking/peer.py             industry/peer medians + percentiles + provenance
        ▼
   ranking/scorer.py           winsorize → percentile → groups → composite
        ▼
   ranking/{quadrant,flags,explain}.py
        ▼
   storage/duckdb.py           store_ranking (dynamic ALTER for new columns)
        ▼
   reporting/{export,llm_pack}.py   CSV/parquet/json + per-sector LLM packs
```

## CLI commands

`validate-config`, `universe`, `ingest [--ticker]`, `ingest-bulk`,
`normalize`, `metrics`, `rank [--date]`, `export [--date]`, `pipeline`,
`validate`.

`pipeline` = `validate-config → ingest → normalize → metrics → rank → export`.
`rank`/`pipeline` run validation (`securities`, `classification`,
`benchmarks`) after `store_ranking` and fail the command if any report is
invalid.

## Validation layer (`validation/`)
- `securities.py` — duplicate `(cik,ticker)`, multi-ticker CIK groups.
- `classification.py` — coverage; fake `Unknown` peer groups.
- `benchmarks.py` — benchmark-level distribution, sample-size distribution,
  silent-fallback count (must be 0).

## Key invariants
- Point-in-time: only facts with `filed <= analysis_date` are used.
- One ranking row per ticker (DEC-001).
- `Unknown` classification never produces relative metrics for that level
  (DEC-002, DEC-003).
- Every relative metric has `*_level/_group/_n` (DEC-005); silent fallbacks
  must be 0.

## Environment
- Project venv: `C:\Users\user\.devin\venvs\fundamental_stock_ranking`
  (`Scripts\Activate.ps1`).
- Install: `python -m pip install -e ".[dev]"`.
- Tests: `python -m pytest tests/unit -v` (offline; sanitized AAPL fixtures).
- Config override: `STOCK_FUNDAMENTAL_CONFIG` env var (commit `343fa26`).
