# Stock Fundamental — SEC XBRL Fundamental Ranking Pipeline

A Python CLI pipeline that ingests authoritative, point-in-time SEC XBRL data for a configurable universe of US equities, derives multi-year and TTM financial metrics, and produces a cross-sectional quality ranking. Outputs include CSV/Parquet/JSON rankings and capped, per-sector JSON packs ready for LLM interpretation.

## Delivery status

### Phase 1 — delivered (2026-10-27)

Production ranking under **methodology `P2.0`** — canonical consolidated
classification (Finviz + Yahoo, served by the `company_metadata` Flight
table) replaces SIC labels for sector / industry / peer_group:

- First P2.0 snapshot `2026-10-27`: 1,125 ranked rows, canonical labels
  on 98.5% of the universe, full per-dimension provider provenance
  (raw Finviz / raw Yahoo / winner) stored in
  `classification_observations`.
- Valuation score coverage **52.3%** (588/1,125) vs 29.5% under P1.0
  SIC peer groups; NO_GROUP share 1.5% (was 51.6%).
- P1.0 snapshots remain immutable and coexist: same-date cross-version
  rows are preserved by version-scoped write paths on
  `ranking_results`, `historical_scores`, and the valuation
  invalidation consumer.
- Cold-start by design: momentum/trend fields are
  `INSUFFICIENT_HISTORY` until P2.0 history accretes (no backfill of
  today's labels into pre-observation dates — point-in-time rule).
- OD4 telemetry under P2.0: coverage 52.3%, 5/11 qualifying sectors
  below the 50% floor — **not yet activated** (needs two consecutive
  qualifying snapshots).
- Daily cadence: `prices` refresh → `classification-reconcile` → `rank`
  → `export` / `stock-profile` / `valuation-gate`.

### Phase 2 — open items

- **OD4 activation / P3.0 composite**: valuation enters
  `composite_score` (0.90 core + 0.10 valuation) only after two
  consecutive P2.0 snapshots pass ≥70% coverage, ≤20% NO_GROUP, ≥50%
  per qualifying sector. Currently blocked on coverage (52.3%) and 5
  weak sector buckets (Consumer Defensive, Real Estate, Basic
  Materials, Communication Services, Utilities).
- **Coverage push toward 70%**: remaining `UNAVAILABLE` names are thin
  industry groups + missing metric data; requires more fundamental-data
  coverage over ingestion cycles.
- **Momentum baseline rebuild**: resolves automatically as consecutive
  P2.0 snapshots accumulate (~4 quarters for full 1y momentum).
- **P3.5 methodology integration**: spec v3 approved, dormant until the
  OD4 gate passes (see `docs/tasks/`).

## Features

- **Authoritative source** — pulls `submissions` and `companyfacts` JSON directly from `data.sec.gov`.
- **Point-in-time** — every ranking is produced as of a specific `analysis_date`; only facts available on or before that date are used.
- **XBRL concept mapping with fallback** — `config/xbrl_mapping.yaml` maps standard labels to XBRL concepts; a keyword-based `ConceptMatcher` falls back when issuers use non-standard labels.
- **Multi-year annual metrics** — revenue, margins, ROE/ROA/ROIC, cash flow, balance sheet, and dilution across up to 5+ years.
- **TTM / quarterly metrics** — when the latest 10-K is more than 6 months stale, the pipeline derives trailing-twelve-month values from `Q1`, `Q2 YTD`, `Q3 YTD`, and `FY` facts.
- **Multi-year stability factors** — coefficient-of-variation based consistency scores for revenue growth, operating margin, and free cash flow margin.
- **Canonical sector/industry/peer-group labels** — under `P2.0`, classification resolves from the consolidated Finviz+Yahoo `company_metadata` feed (peer_group = industry); SIC labels remain for `P1.0` reruns and audit only.
- **LLM interpretation packs** — capped at `max_companies` (default 25), produces an overall pack plus one pack per sector, each with prompts, metadata, and per-company strengths/weaknesses.
- **Bulk SEC foundation** — `ingest-bulk` downloads and extracts the SEC quarterly Financial Statement Data Sets (DERA).
- **Offline unit tests** — sanitized real AAPL `submissions` and `companyfacts` fixtures plus DuckDB fixtures for fast, network-free tests.
- **DuckDB persistence** — normalized facts, metrics, and rankings are versioned in DuckDB; raw SEC JSON is cached immutably.

## Quick start

1. Activate the project virtual environment:
   ```powershell
   C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\Activate.ps1
   ```

2. Install in editable mode with dev dependencies:
   ```powershell
   python -m pip install -e ".[dev]"
   ```

3. Run the full pipeline for today:
   ```powershell
   python -m stock_fundamental.cli pipeline
   ```

4. View the latest ranking:
   ```powershell
   python -m stock_fundamental.cli export
   ```
   or open the file directly:
   ```powershell
   Get-Content C:\Intel\parquet\Fundamental_stock_ranking\output\ranking_2026-08-22.csv
   ```

## Installation & setup

The project is configured as a Python package with `pyproject.toml`.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

### SEC User-Agent

The SEC requires a responsible `User-Agent` for all API calls. Update `config/config.yaml`:

```yaml
sec:
  user_agent: "StockFundamentalAnalyzer your-email@example.com"
```

A rate limiter is built into the client to respect `requests_per_second`, `max_retries`, and `backoff_seconds`.

## Configuration

All YAML files are validated against Pydantic models on load.

| File | Purpose |
|------|---------|
| `config/config.yaml` | SEC settings, storage paths, analysis parameters, LLM-pack settings |
| `config/universe.yaml` | Ticker universe and universe display name |
| `config/ranking.yaml` | Factor groups, weights, winsorization, missing-factor policy |
| `config/xbrl_mapping.yaml` | Metric name → preferred XBRL concepts + keyword fallbacks |
| `config/sic_sectors.yaml` | 4-digit SIC code → sector and industry labels |
| `config/llm_prompt.txt` | Overall and per-sector prompt templates for LLM packs |

### Ranking configuration

`config/ranking.yaml` defines six groups with weights and factors:

- **Growth** (25%): `revenue_growth`, `revenue_cagr`, `eps_growth`, `fcf_growth`
- **Profitability** (30%): `gross_margin`, `operating_margin`, `net_margin`, `roe`, `roa`, `roic`
- **Cash generation** (20%): `fcf_margin`, `ocf_to_net_income`, `fcf_growth`
- **Balance sheet** (15%): `current_ratio`, `debt_to_equity`, `net_debt_to_ebitda`, `net_debt`
- **Shareholder quality** (5%): `share_dilution`
- **Stability** (5%): `revenue_growth_consistency`, `operating_margin_stability`, `fcf_consistency`

Missing values are scored as **neutral** (50th percentile) by default. Inverse factors (`share_dilution`, `debt_to_equity`, `net_debt_to_ebitda`, `net_debt`) are inverted so lower raw values score higher.

## CLI commands

```powershell
python -m stock_fundamental.cli <command> [options]
```

| Command | Purpose | Example |
|---------|---------|---------|
| `validate-config` | Validate all YAML configs | `python -m stock_fundamental.cli validate-config` |
| `universe` | Print configured universe | `python -m stock_fundamental.cli universe` |
| `ingest` | Ingest SEC data for one or all tickers | `python -m stock_fundamental.cli ingest` |
| `ingest --ticker AAPL` | Ingest a single ticker | `python -m stock_fundamental.cli ingest --ticker AAPL` |
| `ingest-bulk` | Download a SEC quarterly bulk ZIP | `python -m stock_fundamental.cli ingest-bulk --year 2024 --quarter 3` |
| `normalize` | Normalize raw facts and store in DuckDB | `python -m stock_fundamental.cli normalize` |
| `metrics` | Calculate fundamental metrics | `python -m stock_fundamental.cli metrics` |
| `rank` | Run the ranking for today or a historical date | `python -m stock_fundamental.cli rank --date 2025-06-30` |
| `export` | Export the latest or a historical ranking | `python -m stock_fundamental.cli export --date 2025-06-30` |
| `screen` | Apply configured screens to a stored snapshot (P2.2) | `python -m stock_fundamental.cli screen --date 2026-10-27` |
| `stock-profile` | Per-ticker profile from a stored snapshot (P2.3) | `python -m stock_fundamental.cli stock-profile --ticker AAPL` |
| `historical` | Reconstruct historical composite scores (P1.1) | `python -m stock_fundamental.cli historical` |
| `prices` | Fetch market prices + reconstruct canonical closes (P3.1) | `python -m stock_fundamental.cli prices` |
| `classification-reconcile` | Provenanced classification import (P3.7) | `python -m stock_fundamental.cli classification-reconcile` |
| `reclassify` | Refresh `companies` labels to the active taxonomy (P3.6) | `python -m stock_fundamental.cli reclassify` |
| `valuation-gate` | OD4 activation telemetry — measure-only (P3.6) | `python -m stock_fundamental.cli valuation-gate` |
| `pipeline` | Run the full workflow end-to-end | `python -m stock_fundamental.cli pipeline` |

The `pipeline` command is equivalent to:
`validate-config` → `ingest` (all universe tickers) → `normalize` → `metrics` → `rank` → `export`.

## Usage — daily production cadence

The current `P2.0` methodology requires fresh market prices and a
current consolidated-classification snapshot before each ranking run.
The daily sequence is:

```powershell
# 1. refresh market prices (fundamental valuation needs a recent close)
python -m stock_fundamental.cli prices

# 2. reconcile classification provenance (Finviz CSV + fresh yf.info +
#    canonical company_metadata; writes classification_observations)
python -m stock_fundamental.cli classification-reconcile

# 3. refresh the companies label cache (canonical labels under P2.0)
python -m stock_fundamental.cli reclassify

# 4. produce the ranking snapshot (version-scoped write — P1.0 history
#    is never touched)
python -m stock_fundamental.cli rank

# 5. outputs + analysis
python -m stock_fundamental.cli export
python -m stock_fundamental.cli screen --date <date>
python -m stock_fundamental.cli stock-profile --ticker <TICKER>
python -m stock_fundamental.cli valuation-gate   # OD4 telemetry
```

`classification-reconcile` needs the raw Finviz CSV
(`C:\Intel\parquet\finviz_sector_industry_*.csv`) and reaches the
`company_metadata` Flight server at `grpc://localhost:8815` for
canonical values. `rank` fails closed on stale prices — if valuation
metrics are empty, re-run `prices` first.

## Data flow

```text
config/              ← YAML configuration
src/stock_fundamental/
  sec/client.py      → HTTP client for data.sec.gov
  sec/mappings.py    → ticker → CIK, name, SIC, sector, industry
  ingestion/pipeline.py      → orchestrates ingest → normalize → metrics → rank → export
  ingestion/bulk.py          → bulk-SEC quarterly ZIP download/extraction
  fundamentals/normalize.py  → flatten and map XBRL facts to metric names
  fundamentals/periods.py    → period classification and TTM derivation
  fundamentals/metrics.py    → calculate per-ticker, point-in-time metrics
  fundamentals/sector.py     → SIC → sector / industry classifier
  ranking/scorer.py          → percentile, weighting, composite scoring
  reporting/export.py        → CSV/Parquet/JSON ranking exports
  reporting/llm_pack.py      → capped, per-sector LLM packs
  storage/duckdb.py          → DuckDB schema and persistence
  cli.py                     → argparse CLI
tests/               → pytest unit tests + AAPL fixtures
```

### Storage layout

Runtime data is kept outside the source tree under `C:\Intel\parquet\Fundamental_stock_ranking`:

- `raw/sec/submissions/` — CIK `submissions` JSON
- `raw/sec/companyfacts/` — CIK `companyfacts` JSON
- `raw/sec/bulk/` — SEC bulk quarterly ZIPs and extracted TSVs
- `normalized/` — Parquet of normalized facts
- `fundamentals.duckdb` — analytical DuckDB database with tables:
  - `companies` — CIK, ticker, name, SIC, sector, industry
  - `raw_facts` — flattened every XBRL fact
  - `normalized_facts` — mapped to `metric_name` with `fy`, `fp`, `form`, `start_date`, `end_date`, `filed`
  - `fundamental_metrics` — one row per `cik/analysis_date` with all metrics and `available_date`
  - `ranking_results` — one row per ticker per `analysis_date`
- `output/` — `ranking_YYYY-MM-DD.{csv,parquet,json}`, `llm_pack_YYYY-MM-DD_*.json`

## Ranking methodology

1. **Winsorization** — each factor is clipped at the 5th/95th percentiles before scoring.
2. **Cross-sectional percentile** — every factor is converted to a 0–100 score across the universe.
3. **Inverse factors** — factors where lower is better are inverted.
4. **Missing-factor policy** — missing values receive a neutral 50 score.
5. **Group scoring** — each group is the weighted mean of its factor percentiles.
6. **Composite** — weighted sum of groups.
7. **Data quality** — percentage of ranking factors that are non-missing, penalized when fewer than `min_historical_years` of annual data are available.
8. **Ranking** — sort by composite score, ties broken by data quality.

## TTM (trailing twelve months)

`src/stock_fundamental/fundamentals/periods.py` implements:

- `classify_period(...)` — classifies a fact as `annual`, `quarterly`, `ytd_q2`, `ytd_q3`, or `instant`.
- `derive_quarter(...)` — derives a single quarter from YTD and prior-YTD values.
- `build_ttm(...)` — builds a TTM value from the last four valid fiscal quarters.

`MetricsEngine` uses TTM for `revenue`, `operating_income`, `net_income`, `operating_cash_flow`, and `capital_expenditure` when the latest annual 10-K for a ticker was filed more than 6 months before the `analysis_date`. TTM `revenue_growth` is computed against the prior-year TTM.

## Sector and industry labels

SIC codes from `submissions` are mapped to sector/industry via `config/sic_sectors.yaml`. The labels are stored in the `companies` and `ranking_results` tables and used for:

- Ranking CSV/JSON exports
- Per-sector LLM packs

Within-sector ranking is **not** applied; scoring is cross-sectional across the whole universe.

## LLM packs

For every run, the pipeline writes:

- `output/llm_pack_YYYY-MM-DD_all.json` — top `max_companies` overall
- `output/llm_pack_YYYY-MM-DD_<sector>.json` — top `max_companies` within each sector

Each pack contains:

- `system_prompt` and `user_prompt`
- `metadata` (date, sector, universe, ranking weights, max companies)
- `companies` array with rank, scores, latest filing date, and `strengths`/`weaknesses` (top/bottom 3 group scores)

Prompt templates are read from `config/llm_prompt.txt`.

## Testing

Run the offline unit tests:

```powershell
python -m pytest tests/unit -v
```

The suite includes:

- Configuration validation
- Raw-store roundtrip
- SEC filings parsing
- Fact normalization against real AAPL fixtures
- Metric calculation against real AAPL fixtures
- TTM period classification and derivation
- Bulk-SEC download/extraction with a mocked client
- Ranking scoring with missing factors

Sanitized fixtures live in `tests/fixtures/`:

- `aapl_submissions.json`
- `aapl_companyfacts.json`

## Development workflow

1. Edit config, source, or tests.
2. Run `python -m stock_fundamental.cli validate-config`.
3. Run `python -m pytest tests/unit -v`.
4. Run `python -m stock_fundamental.cli pipeline`.
5. Commit locally.

## Limitations and caveats

- **SIC sector labels are coarse** — they are based on the 4-digit SIC code and may not match current GICS or company descriptions.
- **XBRL mapping is best-effort** — many non-tech companies report under different concept names. The `ConceptMatcher` fallback handles common alternatives but is not exhaustive.
- **TTM is derived from fiscal quarters** — it requires `Q1`, `Q2 YTD`, `Q3 YTD`, and `FY` facts. Companies with incomplete or non-standard fiscal calendars may fall back to the latest annual value.
- **Gross profit** is missing for some companies (e.g., banks) because they do not report a separate gross profit line.
- **Bulk-SEC** is a foundation only — the TSVs are downloaded and extracted, but not yet loaded into the pipeline.
- **Point-in-time** is enforced by `filed` dates, not event dates. The `analysis_date` should be interpreted as "after market close on this date".

## License

This project is for research and educational use. Respect SEC access policies and rate limits.
