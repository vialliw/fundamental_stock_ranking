# Stock Fundamental — Company Quality Ranking Pipeline

## Introduction

**What this project does:** it ranks U.S. listed companies by the quality
of their financial fundamentals — how fast they grow, how profitable they
are, how much cash they generate, how healthy their balance sheet is, and
whether they treat shareholders well.

**Where the data comes from:** the official filings that companies submit
to the U.S. Securities and Exchange Commission (SEC). The SEC publishes
every company's financial statements in a structured, machine-readable
format called eXtensible Business Reporting Language (XBRL). This project
downloads those filings directly from `data.sec.gov` — not from paid data
vendors — so every number is authoritative and traceable to a filed
document.

**How it works, in plain terms:**

1. **Collect** — download each company's filing history from the SEC.
2. **Translate** — convert the raw filing data into clean financial
   metrics (revenue, profit margins, free cash flow, debt ratios, and so
   on), covering multiple years plus a trailing-twelve-month view.
3. **Score** — compare every company against all the others on each
   metric, then combine the metric scores into one composite quality
   score using fixed, reviewed weights.
4. **Classify** — assign each company a sector, industry, and peer group
   using a consolidated Finviz + Yahoo Finance classification feed, so
   companies are also compared against their real peers.
5. **Explain and export** — write the ranking to files (spreadsheet and
   data formats), run saved stock screens, produce per-company profiles,
   and build compact summary packs that a large language model (LLM)
   can interpret.

**The rule that makes it trustworthy:** *point-in-time correctness*.
Every ranking is produced "as of" a specific date and uses only
information that was publicly filed on or before that date. Rankings
from the past are never silently rewritten, and two generations of the
methodology (`P1.0` and `P2.0`, described below) coexist in the database
without overwriting each other.

## Delivery status

### Phase 1 — delivered (2026-10-27)

The pipeline now runs under **methodology version `P2.0`**: sector,
industry, and peer-group labels come from the consolidated
Finviz + Yahoo Finance feed (the `company_metadata` table on a local
Apache Arrow Flight data server) instead of the older Standard Industrial
Classification (SIC) code mappings:

- First `P2.0` snapshot `2026-10-27`: 1,125 companies ranked, canonical
  labels on 98.5% of the universe, and every label carries its full
  provenance trail (which provider supplied it and who won on
  disagreements).
- Valuation score coverage rose to **52.3%** (588 of 1,125 companies)
  versus 29.5% under `P1.0` peer groups; companies without a peer group
  dropped to 1.5% (was 51.6%).
- `P1.0` snapshots remain untouched and coexist in the same tables — new
  `P2.0` rows are added alongside them, never replacing them.
- Trend/momentum fields intentionally report `INSUFFICIENT_HISTORY` for
  now: by design we do not backfill today's labels into dates before the
  new feed existed, so history rebuilds as new snapshots accumulate.
- The valuation activation gate (called "OD4" in project docs — a set of
  objective pass/fail conditions) is **not yet passed**: coverage is
  55.8% as of the 2026-12-01 snapshot (needs 70%) and 4 of 11 sectors
  are below their coverage floor.
- Daily routine: one orchestrated command — `daily`
  (prices → classification-sync → reclassify → metrics → rank → export),
  then `screen` / `stock-profile` / `valuation-gate` for analysis.

### Phase 2 — open items

- **Valuation inside the composite score** (planned weight: 10%): only
  after two consecutive `P2.0` snapshots meet the activation gate —
  at least 70% of companies scored, at most 20% without a peer group,
  and at least 50% coverage inside every large sector. Currently held
  back by overall coverage (55.8% on 2026-12-01) and four thin sectors:
  Communication Services (26%), Real Estate (27%), Basic Materials
  (38%), and Utilities (47%).
- **Coverage push toward 70%**: the remaining unscored companies are
  mostly thin industry groups and names missing metric data — this
  improves as more fundamental data accumulates.
- **Momentum baseline rebuild**: resolves automatically once enough
  consecutive `P2.0` snapshots exist (about four quarters of data).
- **P3.5 methodology integration**: design approved, dormant until the
  activation gate passes (see `docs/tasks/`).

## Features

- **Authoritative source** — filings come straight from the SEC website;
  no third-party data vendor in between.
- **Point-in-time discipline** — a ranking for a date uses only facts
  filed on or before that date.
- **Concept mapping with fallback** — companies don't all use the same
  XBRL field names; the mapping table plus a keyword matcher translates
  each company's own labels into standard metrics.
- **Multi-year annual metrics** — revenue, margins, returns (return on
  equity, return on assets, return on invested capital), cash flow,
  balance sheet, and share dilution across 5+ years.
- **Trailing-twelve-month (TTM) metrics** — when a company's latest
  annual report is more than six months old, recent quarterly figures
  are combined into a TTM value so the data stays current.
- **Stability factors** — consistency scores built from how steady
  revenue growth, operating margin, and free-cash-flow margin have been
  over the years.
- **Canonical sector/industry/peer-group labels** — under `P2.0`,
  labels come from the consolidated Finviz + Yahoo feed (peer group
  equals industry); the old SIC labels remain for `P1.0` reruns and
  audits only.
- **Interpretation packs** — a capped list of top companies overall and
  per sector, each with prompts, metadata, and per-company strengths and
  weaknesses, ready for a large language model to summarize.
- **Long/short candidates** — a daily report (`scripts/longshort_report.py`)
  that pairs the strongest long candidate with the weakest short
  candidate inside each industry, using tiered quality/valuation
  thresholds; published to `reports/` and pushed to GitHub by the
  scheduled job.
- **Bulk download foundation** — can fetch the SEC's quarterly bulk
  financial-statement datasets.
- **Offline unit tests** — sanitized real Apple Inc. (ticker `AAPL`)
  fixtures allow fast tests without network access.
- **Local database** — all facts, metrics, and rankings are stored
  versioned in a DuckDB file (a fast embedded analytics database); raw
  SEC files are cached permanently.

## Quick start

1. Activate the project's Python environment:
   ```powershell
   C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\Activate.ps1
   ```

2. Install the project in editable mode with developer dependencies:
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
   Get-Content data\output\ranking_latest.csv
   ```

## Installation & setup

The project is a standard Python package (`pyproject.toml`):

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

### SEC identification

The SEC asks automated tools to identify themselves with a contact
`User-Agent` on every request. Set it in `config/config.yaml`:

```yaml
sec:
  user_agent: "StockFundamentalAnalyzer your-email@example.com"
```

A built-in rate limiter respects the configured requests-per-second,
retry, and backoff settings.

## Configuration

All configuration lives in YAML files (YAML = a human-readable
settings format) and is validated on load.

| File | Purpose |
|------|---------|
| `config/config.yaml` | SEC settings, storage paths, analysis parameters, pack settings |
| `config/universe.yaml` | Which tickers make up the universe |
| `config/ranking.yaml` | Score groups, weights, outlier-clipping, missing-data policy, active methodology version |
| `config/xbrl_mapping.yaml` | Standard metric name → which XBRL fields to read, plus keyword fallbacks |
| `config/sic_sectors.yaml` | SIC code → sector and industry labels (legacy `P1.0` taxonomy) |
| `config/canonical_taxonomy.yaml` | Allowed sector/industry vocabulary + aliases (`P2.0`) |
| `config/llm_prompt.txt` | Prompt templates for the interpretation packs |

### Ranking configuration

`config/ranking.yaml` defines six scoring groups with weights and factors:

- **Growth** (25%): revenue growth, revenue compound annual growth rate, earnings-per-share growth, free-cash-flow growth
- **Profitability** (30%): gross margin, operating margin, net margin, return on equity, return on assets, return on invested capital
- **Cash generation** (20%): free-cash-flow margin, operating cash flow relative to net income, free-cash-flow growth
- **Balance sheet** (15%): current ratio, debt to equity, net debt to EBITDA (earnings before interest, taxes, depreciation, and amortization), net debt
- **Shareholder quality** (5%): share dilution (how much new stock is issued)
- **Stability** (5%): consistency of revenue growth, operating margin, and free cash flow

Missing values score **neutral** (50th percentile) by default. Factors
where lower is better (dilution, debt ratios) are inverted so smaller
raw values still score higher.

## Commands

```powershell
python -m stock_fundamental.cli <command> [options]
```

| Command | What it does | Example |
|---------|---------|---------|
| `validate-config` | Check all YAML config files | `python -m stock_fundamental.cli validate-config` |
| `universe` | Print the configured ticker universe | `python -m stock_fundamental.cli universe` |
| `ingest` | Download SEC data for the universe | `python -m stock_fundamental.cli ingest` |
| `ingest --ticker AAPL` | Download SEC data for one ticker | `python -m stock_fundamental.cli ingest --ticker AAPL` |
| `ingest-bulk` | Download a SEC quarterly bulk data archive | `python -m stock_fundamental.cli ingest-bulk --year 2024 --quarter 3` |
| `normalize` | Convert raw filings into standard metrics | `python -m stock_fundamental.cli normalize` |
| `metrics` | Calculate per-company financial metrics | `python -m stock_fundamental.cli metrics` |
| `rank` | Produce a ranking for a date | `python -m stock_fundamental.cli rank --date 2025-06-30` |
| `export` | Write a ranking to CSV/Parquet/JSON files | `python -m stock_fundamental.cli export --date 2025-06-30` |
| `screen` | Run saved stock screens on a snapshot | `python -m stock_fundamental.cli screen --date 2026-10-27` |
| `stock-profile` | Full per-ticker profile from a snapshot | `python -m stock_fundamental.cli stock-profile --ticker AAPL` |
| `historical` | Rebuild past composite scores | `python -m stock_fundamental.cli historical` |
| `prices` | Fetch market prices and reconstruct official closes | `python -m stock_fundamental.cli prices` |
| `classification-reconcile` | Import classification with full provenance | `python -m stock_fundamental.cli classification-reconcile` |
| `reclassify` | Refresh the company label cache | `python -m stock_fundamental.cli reclassify` |
| `valuation-gate` | Measure activation-gate conditions (read-only) | `python -m stock_fundamental.cli valuation-gate` |
| `classification-sync` | Pull canonical labels from the classification feed | `python -m stock_fundamental.cli classification-sync` |
| `classification-import` | Import classification observations with provenance | `python -m stock_fundamental.cli classification-import` |
| `classification-audit` | Audit classification coverage and provenance | `python -m stock_fundamental.cli classification-audit` |
| `validate` | Validate securities identity and ranking output | `python -m stock_fundamental.cli validate` |
| `pipeline` | Run the whole workflow end-to-end | `python -m stock_fundamental.cli pipeline` |
| `daily` | Orchestrated production run (see below) | `python -m stock_fundamental.cli daily` |

`pipeline` is equivalent to:
`validate-config` → `ingest` → `normalize` → `metrics` → `rank` → `export`.

## Usage — daily production routine

One command runs the whole daily cycle:

```powershell
python -m stock_fundamental.cli daily
```

`daily` executes, in order: `prices` (refresh market closes) →
`classification-sync` (pull canonical sector/industry labels from the
consolidated `company_metadata` feed) → `reclassify` (refresh the
company label cache) → `metrics` (persist the metrics store) → `rank`
(write today's `P2.0` snapshot) → `export` (CSV/Parquet/JSON files). It
finishes with a run summary that states each step's result plus the
actual **data-as-of dates** (latest price date, classification batch,
snapshot date), and writes a machine-readable copy to
`output/daily_run_<run_id>.json`.

**Staleness is a warning, not an error.** If the newest data is a day
or two old, the run completes and the summary reports the effective
as-of date — fundamental analysis isn't a live-trading signal, so an
outdated-but-valid ranking is more useful than a dead one. Only real
failures (no snapshot produced, corrupt data, schema problems) stop the
run.

Useful options:

- `daily --skip-prices` — skip the ~20-minute price refresh when prices
  are already current.
- `daily --date 2026-10-27` — produce the snapshot for a specific date.

Then analyze the output:

```powershell
python -m stock_fundamental.cli export                       # latest files
python -m stock_fundamental.cli screen --date <date>          # saved screens
python -m stock_fundamental.cli stock-profile --ticker AAPL   # one company
python -m stock_fundamental.cli valuation-gate                # activation-gate report
python scripts\longshort_report.py                            # long/short candidates
```

The long/short report is a standalone script (not a CLI subcommand):

```powershell
python scripts\longshort_report.py                  # latest ranking parquet → stdout + file
python scripts\longshort_report.py --date 2026-12-01
python scripts\longshort_report.py --no-file        # stdout only
python scripts\longshort_report.py --publish        # + commit reports/ and push to GitHub
```

Individual commands remain available for manual control (see the
commands table). The heavyweight `classification-reconcile` — the deep
per-provider provenance reconciliation — is now a manual/audit tool,
not part of the daily run.

## Scheduled daily runs (Task Scheduler)

The `FundamentalRanking-Daily` task fires **every day at 06:00 local
time** via `scripts/run_daily_scheduled.py`. The wrapper runs `daily`
only when **yesterday** was a trading session on the configured exchange
calendar (`valuation.exchange_calendar`, `XNYS`) — i.e. the morning
after each session, once the provider's daily bar is settled, so
`market data as-of` equals the last trading date. Sunday/Monday
mornings and post-holiday mornings exit quietly without running;
early-close days still run the next morning. It uses `pythonw.exe`, so
no console window appears; output goes to `data/output/daily_task.log`.
When `daily` exits 0 the wrapper also runs
`scripts/longshort_report.py --quiet --publish`, which writes
`reports/longshort_report_<date>.md` and pushes it to GitHub.

```powershell
# dry-run the session-date check (evaluates yesterday by default)
python scripts\run_daily_scheduled.py --check --date 2026-11-26

# fire the task manually
Start-ScheduledTask -TaskName 'FundamentalRanking-Daily'
```

### Monitoring missed runs

- `Get-ScheduledTaskInfo -TaskName 'FundamentalRanking-Daily'` —
  `LastTaskResult` other than `0` means trouble (`1073807364` =
  terminated mid-run); `NumberOfMissedRuns` counts trigger-time misses.
- `data/output/daily_task.log` — full transcript with exit codes.
- `data/output/daily_run_*.json` exists only on fully completed runs;
  its absence for a trading day means the run did not finish.
- the `check_daily_job` agent skill (`.devin/skills/check_daily_job`)
  reports the last run's status in one step.

### Recovering missed days

Only the *snapshot* is lost on a missed day — prices delta-fetch with a
~14-calendar-day lookback behind `last_stored` on the next run (a gap
longer than that is re-covered by the weekly
`FundamentalRanking-PriceRevalidate` task), and classification resolves
labels as-of each date, so point-in-time correctness holds. To backfill a
missed **trading** day (oldest first):

```powershell
python -m stock_fundamental.cli daily --date 2026-10-29 --skip-prices --skip-classification
```

`--skip-prices` avoids repeating the 20-minute fetch (the window is
already current); `--skip-classification` avoids redundant sync
batches. Skipping backfill entirely is also fine — the pipeline
continues normally and only that date's snapshot is absent.

## Data flow

```text
config/              ← YAML configuration files
src/stock_fundamental/
  sec/client.py      → HTTP client for data.sec.gov (HTTP = web protocol)
  sec/mappings.py    → ticker → CIK, name, SIC, sector, industry
  ingestion/pipeline.py      → orchestrates ingest → normalize → metrics → rank → export
  ingestion/bulk.py          → SEC quarterly bulk archive download/extraction
  fundamentals/normalize.py  → flatten filings and map them to metric names
  fundamentals/periods.py    → fiscal-period classification + TTM derivation
  fundamentals/metrics.py    → per-company, point-in-time metrics
  fundamentals/classification.py → consolidated (P2.0) + SIC (P1.0) resolvers
  ranking/scorer.py          → percentile ranks, weights, composite score
  valuation/                 → price/cash/debt valuation + cheap-vs-peers scores
  reporting/export.py        → CSV / Parquet / JSON ranking exports
  reporting/llm_pack.py      → capped, per-sector interpretation packs
  storage/duckdb.py          → DuckDB schema and persistence
  cli.py                     → command-line interface
tests/               → unit tests + Apple (AAPL) fixtures
```

### Storage layout

All runtime data lives under `data/` inside the repo (paths configured
in `config/config.yaml` under `storage:`). Everything under `data/` is
gitignored, and — with `storage.cloud.enabled: true` — the database,
raw SEC cache, and outputs sync to a Cloudflare R2 bucket
(`sync_database` / `sync_output`) around ingest and pipeline runs:

- `data/fundamentals.duckdb` — the analytics database, with tables:
  - `companies` — identity and current labels per company
  - `raw_facts` — every reported fact, flattened
  - `normalized_facts` — facts mapped to standard metric names with
    fiscal period and filing dates
  - `fundamental_metrics` — one row per company per analysis date
    (holds the latest snapshot only)
  - `factor_scores` — raw factor value + percentile score per factor
    per snapshot
  - `ranking_results` — one row per ticker per ranking snapshot,
    tagged by methodology version (`P1.0` and `P2.0` coexist)
  - `historical_scores` — reconstructed past composite scores
  - `classification_observations` — append-only classification
    observations with raw-provider provenance
  - `market_prices` and the `market_*` tables — canonical price
    history plus corporate-action reconstruction provenance
- `data/raw/` — local cache synced to R2 around ingest:
  - `submissions/`, `companyfacts/`, `mappings/` — SEC JSON caches
    (`*_mode: "r2"`, so usually empty locally between runs)
  - `sec/bulk/` — SEC quarterly bulk archives from `ingest-bulk`
- `data/normalized/` — configured Parquet directory; currently unused
  (normalized facts persist to the `normalized_facts` table, not files)
- `data/output/` — every export and report (see table below). With
  `storage.prune_dated_outputs: true` (current setting), each command
  deletes dated artifacts strictly older than the date it just wrote —
  `output/` retains only the latest set. Past snapshots remain in
  DuckDB and are regenerable via `export --date`.
- Loose one-off evidence artifacts at the `data/` root (not produced by
  the daily pipeline): `conflict_census.csv` (P3.2 conflict census),
  `valuation_probe.parquet` (P3.2 R0-gate probe extract),
  `p31_fullrun.log` (P3.1 full-universe prices run log)

`data/output/` contents:

| File | Written by | Contents |
|------|-----------|----------|
| `ranking_YYYY-MM-DD.{csv,parquet,json}` | `export` / `daily` | snapshot ranking — 65-column curated CSV; full-width Parquet/JSON |
| `ranking_latest.csv` | `export` (latest date only) | byte-identical copy of the newest ranking CSV |
| `fundamentals_latest.parquet` | `export` (latest only) | full `fundamental_metrics` table |
| `benchmarks_latest.parquet` | `export` (latest only) | per-group metric medians + benchmark reliability (long format) |
| `historical_scores.parquet` | `export` (latest only) | full `historical_scores` table |
| `llm_pack_<date>_all.json`, `llm_pack_<date>_<sector>.json` | `export` | LLM interpretation packs — top companies overall + per sector |
| `screen_results/screen_<NAME>_<date>.csv`, `screen_summary_<date>.csv` | `screen` | screen membership + per-screen counts |
| `stock_profile_<TICKER>_<date>.{txt,json}` | `stock-profile` | per-company deep-dive profile |
| `valuation_gate_<date>.{md,json}` | `valuation-gate` | OD4 activation-gate report |
| `daily_run_<run_id>.json` | `daily` | machine-readable run summary + data-as-of dates |
| `classification_audit.csv`, `classification_remediation_report.json` | `classification-audit` / `classification-reconcile` | manual classification audit artifacts |

Separately, **`reports/` at the repo root** (git-tracked, pushed by the
scheduled job) holds the published deliverables:
`longshort_report_<date>.md` — the industry-paired long/short candidate
report — and `daily_<date>/` bundles with that day's run artifacts.

## How the ranking score is built

1. **Outlier clipping (winsorization)** — extreme values are trimmed at
   the 5th/95th percentiles so one outlier can't dominate.
2. **Percentile scoring** — every metric is converted into a 0–100
   score by comparing it against all other companies.
3. **Inversion** — metrics where lower is better are flipped.
4. **Missing-data policy** — missing metrics get a neutral 50.
5. **Group scores** — each group's score is the weighted mean of its
   metric percentiles.
6. **Composite score** — the weighted sum of the six groups.
7. **Data quality** — the share of metrics actually available; too
   little history penalizes the score.
8. **Ranking** — companies are sorted by composite score; ties break
   on data quality.

## Trailing twelve months (TTM)

`src/stock_fundamental/fundamentals/periods.py` implements:

- `classify_period(...)` — labels a reported figure as annual,
  quarterly, year-to-date, or a point-in-time balance.
- `derive_quarter(...)` — recovers a single quarter from year-to-date
  and prior year-to-date figures.
- `build_ttm(...)` — combines the last four valid fiscal quarters into
  a trailing-twelve-month value.

The metrics engine uses TTM for revenue, operating income, net income,
operating cash flow, and capital expenditure when a company's latest
annual report (Form 10-K) is more than six months old relative to the
analysis date.

## Sector and industry labels

Under `P2.0`, each company's sector, industry, and peer group come from
the consolidated Finviz + Yahoo feed (peer group equals industry). The
labels are stored in `companies` and `ranking_results` and are used for
exports, per-sector packs, peer-relative valuation, and screens. The
older SIC-based labels remain available for `P1.0` reruns and audits.

Scoring itself is cross-sectional across the whole universe; sectors
are not used to rescale the composite score.

## Interpretation packs

Each run writes:

- `output/llm_pack_YYYY-MM-DD_all.json` — top companies overall
- `output/llm_pack_YYYY-MM-DD_<sector>.json` — top companies per sector

Each pack contains a system prompt, a user prompt, run metadata (date,
sector, universe, weights, cap), and a company list with rank, scores,
latest filing date, and the top/bottom three group scores as strengths
and weaknesses. Templates live in `config/llm_prompt.txt`.

## Testing

Run the offline unit tests:

```powershell
python -m pytest tests/unit -v
```

The suite covers configuration validation, the raw-store roundtrip,
filing parsing, normalization and metric calculation against real Apple
fixtures, TTM derivation, bulk-archive handling, ranking with missing
factors, and the classification/version-coexistence contracts.

Sanitized fixtures live in `tests/fixtures/`:
`aapl_submissions.json`, `aapl_companyfacts.json`.

## Development workflow

1. Edit config, source, or tests.
2. `python -m stock_fundamental.cli validate-config`
3. `python -m pytest tests/unit -v`
4. `python -m stock_fundamental.cli pipeline`
5. Commit.

## Limitations and caveats

- **Classification depends on the feed** — companies absent from the
  consolidated Finviz + Yahoo feed keep `Unknown` labels rather than
  being guessed.
- **XBRL mapping is best-effort** — companies report under different
  field names; the keyword fallback covers common cases but not all.
- **TTM needs quarterly data** — companies with incomplete or unusual
  fiscal calendars fall back to the latest annual value.
- **Gross profit** is missing for some companies (e.g., banks) because
  they don't report a separate gross-profit line.
- **Bulk-SEC** downloads are a foundation; the extracted tables are not
  yet loaded into the pipeline.
- **Point-in-time** is enforced by *filed* dates, not event dates — an
  analysis date means "after market close on that date".

## Abbreviations

| Term | Full name |
|------|-----------|
| SEC | U.S. Securities and Exchange Commission |
| XBRL | eXtensible Business Reporting Language — the structured format companies file in |
| CIK | Central Index Key — the SEC's unique company identifier |
| SIC | Standard Industrial Classification — a legacy industry code system |
| TTM | trailing twelve months — the most recent four quarters combined |
| YTD | year-to-date — cumulative figures since the fiscal year began |
| FY | fiscal year |
| ROE / ROA / ROIC | return on equity / return on assets / return on invested capital |
| EPS | earnings per share |
| EBITDA | earnings before interest, taxes, depreciation, and amortization |
| FCF | free cash flow |
| P/E, EV/EBITDA, P/FCF | price-to-earnings, enterprise-value-to-EBITDA, price-to-free-cash-flow valuation ratios |
| CSV / TSV | comma-separated / tab-separated values files |
| JSON | JavaScript Object Notation — a structured text data format |
| YAML | a human-readable configuration-file format |
| Parquet | a compact columnar data-file format |
| DuckDB | an embedded analytical database engine |
| LLM | large language model |
| API | application programming interface |
| HTTP | hypertext transfer protocol — the web's request/response protocol |
| Arrow Flight | a fast binary data-transfer protocol (Apache Arrow) used by the classification feed server |
| ETF | exchange-traded fund |
| GICS | Global Industry Classification Standard — a modern industry taxonomy (for comparison) |
| P1.0 / P2.0 | methodology versions 1.0 (SIC-based labels) and 2.0 (consolidated feed labels) |
| OD4 | "objective decision gate 4" — the project's named activation checklist for turning valuation on inside the composite score |
| AAPL | ticker symbol for Apple Inc. (used in test fixtures) |

## License

This project is for research and educational use. Respect SEC access
policies and rate limits.
