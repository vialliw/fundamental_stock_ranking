# Technical Specification — SEC Fundamental Data Ingestion & Stock Ranking System

## 1. Purpose

Build a Python-based **fundamental-data ingestion, normalization, scoring, and stock-ranking system** for equities defined by a configurable ticker universe.

The system will:

1. Read the stock universe from configuration rather than hard-coding tickers.
2. Resolve each ticker to its SEC CIK.
3. Ingest authoritative fundamental data from the U.S. SEC/EDGAR.
4. Prefer SEC's structured XBRL APIs and bulk datasets over scraping rendered financial statements or PDFs.
5. Store raw and normalized financial data locally.
6. Construct point-in-time-safe fundamental metrics.
7. Calculate a configurable fundamental quality score.
8. Rank the configured stocks.
9. Produce machine-readable and human-readable ranking output.
10. Be designed so additional data providers, factors, ranking models, and technical/market data can be added later.

The implementation will be performed autonomously by **Devin Desktop using the SWE-1.7 LLM agent**.

The implementation must prioritize correctness, reproducibility, data lineage, and prevention of look-ahead bias over premature optimization.

---

# 2. Important SEC Data Acquisition Decision

The system must **not treat SEC filings as PDF documents that need to be parsed as the primary ingestion method**.

SEC provides structured data through `data.sec.gov`, including:

* company submission history;
* company facts;
* company concepts;
* XBRL financial-statement data;
* bulk datasets.

SEC explicitly states that the Company Facts API provides all available company concepts for a company and that the APIs expose extracted XBRL data. ([SEC][1])

Therefore the ingestion priority shall be:

```text
SEC XBRL API / SEC bulk data
        ↓
raw immutable storage
        ↓
normalized financial facts
        ↓
period-aware financial statements
        ↓
fundamental metrics
        ↓
ranking
```

SEC filing HTML/iXBRL documents may be retained as supporting/source documents where necessary, but PDF/HTML screen scraping must not be the normal route for standard financial statement data.

The SEC also provides flattened Financial Statement Data Sets containing SUB, NUM, TAG and PRE datasets, which can be useful for large-scale historical ingestion. ([SEC][2])

---

# 3. Scope

## 3.1 In scope

### Data ingestion

* Ticker configuration
* Ticker → CIK resolution
* SEC company submissions
* SEC Company Facts
* SEC filing metadata
* XBRL facts
* Annual financial data
* Quarterly financial data
* Instantaneous balance-sheet data
* Filing/publication dates
* Fiscal periods
* Units
* XBRL taxonomy/tag information
* Raw data caching
* Incremental updates
* Retry/error handling
* Data validation
* Data lineage

### Fundamental analysis

At minimum:

* Revenue
* Revenue growth
* Gross profit
* Gross margin
* Operating income
* Operating margin
* Net income
* Net margin
* EPS
* EPS growth
* Free cash flow
* FCF margin
* ROE
* ROA
* ROIC where calculable
* Debt
* Cash
* Net debt
* Debt/equity
* Debt/EBITDA where calculable
* Current ratio
* Share count/dilution
* Operating cash flow
* Capital expenditure
* Earnings quality
* Multi-year growth
* Profitability
* Balance-sheet strength

### Ranking

* Factor calculation
* Factor normalization
* Factor direction
* Missing-data handling
* Weighted composite score
* Ranking
* Percentile
* Factor contribution
* Score explanation

### Output

* CSV
* Parquet
* DuckDB
* JSON
* human-readable report

---

# 4. Explicit Non-Goals for Version 1

Do not implement the following unless required to support the core system:

* automated trading;
* broker integration;
* portfolio execution;
* options trading;
* machine-learning stock prediction;
* technical indicators;
* news sentiment;
* NLP analysis of earnings calls;
* automatic investment decisions;
* PDF OCR as a primary data source;
* web-browser automation of SEC pages.

The architecture should allow these to be added later.

---

# 5. Recommended Technology Stack

Use Python 3.12+ unless the existing project specifies another compatible version.

Recommended:

```text
Python
├── requests/httpx       SEC HTTP access
├── pydantic              configuration/data validation
├── pandas                analysis
├── pyarrow               Parquet
├── duckdb                analytical storage/query engine
├── tenacity              retry handling
├── pytest                testing
├── PyYAML                YAML configuration
└── logging               structured application logging
```

Optional:

```text
polars                   future performance optimization
orjson                   faster JSON processing
pandera                  dataframe validation
```

Do not introduce unnecessary dependencies.

---

# 6. Project Architecture

Recommended structure:

```text
stock_fundamental/
│
├── config/
│   ├── config.yaml
│   ├── universe.yaml
│   └── ranking.yaml
│
├── src/
│   └── stock_fundamental/
│       ├── __init__.py
│       │
│       ├── config/
│       │   ├── loader.py
│       │   └── models.py
│       │
│       ├── sec/
│       │   ├── client.py
│       │   ├── submissions.py
│       │   ├── companyfacts.py
│       │   ├── filings.py
│       │   └── mappings.py
│       │
│       ├── ingestion/
│       │   ├── pipeline.py
│       │   ├── cache.py
│       │   ├── raw_store.py
│       │   └── validation.py
│       │
│       ├── fundamentals/
│       │   ├── normalize.py
│       │   ├── periods.py
│       │   ├── statements.py
│       │   ├── metrics.py
│       │   └── quality.py
│       │
│       ├── ranking/
│       │   ├── factors.py
│       │   ├── normalize.py
│       │   ├── scorer.py
│       │   └── ranker.py
│       │
│       ├── storage/
│       │   ├── duckdb.py
│       │   └── parquet.py
│       │
│       ├── reporting/
│       │   ├── csv.py
│       │   ├── json.py
│       │   └── report.py
│       │
│       └── cli.py
│
├── data/
│   ├── raw/
│   │   └── sec/
│   ├── normalized/
│   ├── derived/
│   └── output/
│
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/
│
├── pyproject.toml
├── README.md
└── .gitignore
```

Devin may modify this structure if there is a compelling engineering reason, but functional separation between ingestion, normalization, metrics, ranking, storage and reporting must remain.

---

# 7. Configuration

The ticker universe must **never be hard-coded in application source code**.

Example:

```yaml
# config/universe.yaml

universe:
  name: "US Fundamental Ranking"

  tickers:
    - AAPL
    - MSFT
    - NVDA
    - AMZN
    - GOOGL
    - META

  exclude:
    - ""

  asset_type:
    - equity
```

The actual production ticker list is supplied by the user and may contain hundreds of securities.

The program must support:

```yaml
universe:
  source: config
  tickers:
    - AAPL
    - MSFT
```

Future support may include:

```yaml
universe:
  source: csv
  path: data/universe.csv
```

but configuration-file support is mandatory for V1.

---

# 8. Global Configuration

Example:

```yaml
# config/config.yaml

sec:
  base_url: "https://data.sec.gov"
  archives_url: "https://www.sec.gov/Archives"
  user_agent: "StockFundamentalAnalyzer contact@example.com"

  timeout_seconds: 30

  rate_limit:
    requests_per_second: 5
    max_retries: 5
    backoff_seconds: 1

storage:
  database: "data/fundamentals.duckdb"
  raw_directory: "data/raw/sec"
  parquet_directory: "data/normalized"

analysis:
  currency: "USD"

  annual_periods: 5
  quarterly_periods: 12

ranking:
  winsorize_percentiles:
    lower: 0.05
    upper: 0.95

  missing_factor_policy: "neutral"

  normalization: "cross_sectional_percentile"
```

The SEC requires responsible automated access. SEC states that applications exceeding 10 requests/second may be temporarily limited, so the implementation must include throttling, retries and caching rather than aggressively issuing concurrent requests. ([SEC][3])

The `User-Agent` must identify the application and provide a contact address.

---

# 9. Ticker → CIK Resolution

The SEC uses CIK as the primary company identifier.

The system must maintain:

```text
ticker
cik
company_name
exchange
sic
```

Resolution process:

```text
ticker
  ↓
SEC ticker/CIK mapping
  ↓
normalized CIK
  ↓
SEC submissions endpoint
```

CIK must be stored as a zero-padded 10-digit identifier when constructing SEC API URLs.

Do not assume ticker = company identity.

A company can:

* change ticker;
* change name;
* have multiple securities;
* have historical ticker changes.

CIK is therefore the stable SEC entity identifier.

SEC documentation confirms that CIKs uniquely identify EDGAR filers. ([SEC][4])

---

# 10. SEC API Client

Implement a dedicated `SECClient`.

Example interface:

```python
class SECClient:

    def get_submissions(self, cik: str) -> dict:
        ...

    def get_companyfacts(self, cik: str) -> dict:
        ...

    def get_companyconcept(
        self,
        cik: str,
        taxonomy: str,
        concept: str,
    ) -> dict:
        ...

    def get_filing(self, accession_number: str) -> bytes:
        ...
```

Responsibilities:

* HTTP requests
* headers
* User-Agent
* timeout
* retry
* throttling
* HTTP error handling
* response validation
* caching
* logging

The client must not contain business/ranking logic.

---

# 11. Raw Data Storage

Every SEC response used by the system must be cacheable.

Recommended structure:

```text
data/raw/sec/
    submissions/
        0000320193.json

    companyfacts/
        0000320193.json

    filings/
        0000320193/
            accession/
```

Raw responses should be immutable.

If a response changes, retain the newly downloaded version rather than silently overwriting historical data.

Each raw ingestion record should contain:

```text
source
url
retrieved_at
http_status
content_hash
cik
ticker
```

This provides reproducibility and auditability.

---

# 12. Incremental Ingestion

The ingestion system must support:

```bash
python -m stock_fundamental.cli ingest
```

and:

```bash
python -m stock_fundamental.cli ingest --ticker AAPL
```

and:

```bash
python -m stock_fundamental.cli ingest --force
```

Normal behavior:

1. Read configured universe.
2. Resolve CIK.
3. Check local cache.
4. Download only missing/stale data.
5. Validate response.
6. Store raw response.
7. Normalize data.
8. Update database.
9. Record ingestion status.

Example ingestion status:

```text
AAPL    SUCCESS    2.4s
MSFT    SUCCESS    2.1s
NVDA    SUCCESS    2.7s
XYZ     FAILED     CIK not found
```

A failure for one company must not terminate the entire universe ingestion.

---

# 13. Filing Metadata

Store filing metadata independently from financial facts.

Suggested table:

```text
filings
-------
cik
accession_number
filing_date
report_date
acceptance_datetime
form
file_number
primary_document
company_name
fiscal_year
fiscal_period
is_amendment
```

Important forms:

```text
10-K
10-Q
8-K
20-F
40-F
```

The SEC API currently provides extracted XBRL data for forms including 10-K, 10-Q, 8-K, 20-F, 40-F and related variants. ([SEC][1])

For the core fundamental ranking system:

```text
10-K → annual fundamentals
10-Q → quarterly fundamentals
```

8-K should primarily be used for filing/event metadata unless specific data is required.

---

# 14. XBRL Fact Model

Do not immediately convert SEC facts into a simplistic one-row-per-year table.

First create a normalized fact table.

Recommended schema:

```text
facts
-----
cik
ticker
taxonomy
concept
unit
value
start_date
end_date
instant_date
fy
fp
form
filed
frame
accn
```

A fact must retain its original SEC context.

Example:

```text
AAPL
us-gaap
Revenues
USD
...
FY2025
10-K
2025-10-31
```

This allows the system to reconstruct financial periods later.

---

# 15. Point-in-Time / Look-Ahead-Bias Protection

This is a critical requirement.

The system must distinguish:

```text
period_end
```

from:

```text
filing_date
```

Example:

```text
Fiscal year:
2025-09-27

Filed:
2025-10-31
```

The fundamental value must not become available to a historical ranking dated before the filing date.

Every derived metric must therefore retain:

```text
period_end
filed_date
available_date
```

For V1:

```text
available_date = SEC filing date
```

unless a more precise timestamp is available and intentionally supported.

Historical ranking must use:

```text
filed_date <= analysis_date
```

rather than simply selecting the most recent fiscal year.

This requirement is mandatory because otherwise historical backtests will suffer from look-ahead bias.

---

# 16. Financial Statement Normalization

Create normalized concepts independent of company-specific XBRL tag names.

Example:

```text
normalized_metric
    ↓
candidate XBRL concepts
```

Example mapping:

```yaml
revenue:
  - us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax
  - us-gaap:Revenues
  - us-gaap:SalesRevenueNet
```

The mapping layer must support multiple candidate concepts.

Do not assume every company uses the same XBRL tag.

Company-specific extension tags may exist. The system should log these rather than silently treating them as equivalent.

---

# 17. Core Financial Metrics

## 17.1 Revenue

```text
Revenue
Revenue growth YoY
Revenue CAGR
```

Annual growth:

```text
Revenue Growth =
Revenue[t] / Revenue[t-1] - 1
```

CAGR:

```text
CAGR =
(Revenue[t] / Revenue[t-n]) ** (1/n) - 1
```

---

# 18. Profitability

Calculate:

```text
Gross Margin
Operating Margin
Net Margin
ROA
ROE
ROIC
```

Definitions should be documented and configurable.

Example:

```text
Gross Margin = Gross Profit / Revenue

Operating Margin = Operating Income / Revenue

Net Margin = Net Income / Revenue

ROA = Net Income / Average Total Assets

ROE = Net Income / Average Shareholders' Equity
```

For ROIC, implement an explicit documented formula rather than presenting several incompatible formulas under the same metric name.

Example V1:

```text
NOPAT = Operating Income × (1 - effective tax rate)

Invested Capital =
Average(Total Debt + Shareholders' Equity - Cash)

ROIC = NOPAT / Invested Capital
```

If required inputs are unavailable, return `NULL`, not zero.

---

# 19. Cash Flow

Calculate:

```text
Operating Cash Flow
Capital Expenditure
Free Cash Flow
FCF Margin
FCF Growth
```

Basic definition:

```text
FCF = Operating Cash Flow - Capital Expenditure
```

Be careful with SEC sign conventions.

If CapEx is represented as a negative cash-flow number:

```text
FCF = CFO + CapEx
```

The normalized model must explicitly define the sign convention.

---

# 20. Balance Sheet Strength

Calculate:

```text
Cash
Total Debt
Net Debt
Debt / Equity
Current Ratio
Net Debt / EBITDA
```

Where:

```text
Net Debt = Total Debt - Cash
```

Negative net debt should be retained.

Do not clamp negative values to zero.

---

# 21. Earnings Quality

Create metrics designed to distinguish accounting earnings from cash generation.

Potential factors:

```text
FCF / Net Income
Operating Cash Flow / Net Income
Accrual ratio
```

Example:

```text
Cash Earnings Ratio =
Operating Cash Flow / Net Income
```

Guard against division by zero and meaningless values.

---

# 22. Shareholder Dilution

Calculate:

```text
Diluted Shares
Basic Shares
YoY diluted-share growth
```

Dilution:

```text
Dilution =
DilutedShares[t] / DilutedShares[t-1] - 1
```

Lower dilution should receive a higher ranking score.

If diluted shares decline, that should be recognized as positive shareholder behavior, subject to future buyback-specific analysis.

---

# 23. Growth / Quality / Value Framework

The ranking engine should not equate:

```text
revenue growth = business quality
```

Instead, separate the analysis into factor groups.

Recommended V1:

### A. Growth

```text
Revenue Growth
Revenue CAGR
EPS Growth
FCF Growth
```

### B. Profitability

```text
Gross Margin
Operating Margin
Net Margin
ROE
ROA
ROIC
```

### C. Cash Generation

```text
FCF Margin
OCF / Net Income
FCF Growth
```

### D. Balance Sheet

```text
Net Debt / EBITDA
Debt / Equity
Current Ratio
Net Debt
```

### E. Shareholder Quality

```text
Share dilution
```

### F. Stability

```text
Revenue growth consistency
Operating margin stability
FCF consistency
```

This structure should make it possible to distinguish a rapidly growing but cash-burning company from a slower-growing but highly profitable compounder.

---

# 24. Factor Scoring

Each factor should be converted into a comparable score.

Default:

```text
cross-sectional percentile
```

Example:

```text
ROIC percentile = 92
```

means the company is better than approximately 92% of companies in the ranking universe for that factor.

For factors where lower is better:

```text
Debt/Equity
Net Debt/EBITDA
Dilution
```

reverse the percentile.

Example:

```text
score = 100 - percentile
```

---

# 25. Winsorization

Extreme observations should not dominate the ranking.

Default:

```yaml
winsorize_percentiles:
  lower: 0.05
  upper: 0.95
```

Factors should be winsorized before normalization.

The implementation must make this configurable.

---

# 26. Composite Ranking

Example initial weighting:

```yaml
ranking:
  factors:

    growth:
      weight: 0.25

    profitability:
      weight: 0.30

    cash_generation:
      weight: 0.20

    balance_sheet:
      weight: 0.15

    shareholder_quality:
      weight: 0.05

    stability:
      weight: 0.05
```

The exact weights must live in configuration.

The source code must not contain hard-coded investment weights.

Composite score:

```text
Composite Score =
Σ(Factor Group Score × Group Weight)
```

The final score should normally be normalized to:

```text
0–100
```

---

# 27. Missing Data Policy

Missing data must **not automatically become zero**.

Configuration:

```yaml
missing_factor_policy: "neutral"
```

Supported policies should be designed as:

```text
neutral
exclude_factor
penalize
strict
```

Default:

```text
neutral
```

Example:

A company with no meaningful ROIC calculation should not automatically receive:

```text
ROIC = 0
```

because zero is a real economic value whereas missing is a data-quality state.

---

# 28. Data Quality Score

Every company should receive a separate data-quality score.

Example:

```text
data_quality_score
```

Factors:

```text
SEC data available
Revenue available
Profit available
Cash flow available
Balance sheet available
Historical depth
Number of missing ranking factors
```

This must remain separate from the investment score.

Example:

```text
AAPL
Investment Score: 91.4
Data Quality: 99

XYZ
Investment Score: 88.7
Data Quality: 52
```

A user should immediately know that the second ranking is less reliable.

---

# 29. Fundamental Ranking Output

Minimum columns:

```text
rank
ticker
company_name
cik
analysis_date

composite_score
data_quality_score

growth_score
profitability_score
cash_generation_score
balance_sheet_score
shareholder_quality_score
stability_score

revenue_growth
revenue_cagr
eps_growth

gross_margin
operating_margin
net_margin
roe
roa
roic

operating_cash_flow
free_cash_flow
fcf_margin

cash
total_debt
net_debt
debt_equity
net_debt_ebitda

share_dilution

latest_filing_date
latest_fiscal_period
```

---

# 30. Ranking Explainability

For every ranked company the system should be able to answer:

> Why did this company rank here?

Example:

```text
AAPL
Rank: 4
Score: 87.3

Strengths:
+ ROIC percentile: 96
+ FCF margin percentile: 91
+ Revenue CAGR percentile: 82

Weaknesses:
- Revenue growth percentile: 48
- Share dilution percentile: 41

Data quality: 99
```

Implement:

```python
explain_ranking(ticker)
```

which returns the factor-level contribution.

---

# 31. Database Schema

Use DuckDB as the primary analytical database.

Minimum tables:

```text
companies
filings
raw_facts
normalized_facts
financial_periods
fundamental_metrics
factor_scores
ranking_results
ingestion_log
```

### companies

```text
ticker
cik
company_name
exchange
sic
active
```

### filings

```text
cik
accession_number
form
filing_date
report_date
acceptance_datetime
primary_document
is_amendment
```

### raw_facts

```text
cik
taxonomy
concept
unit
value
start_date
end_date
instant_date
fy
fp
form
filed
frame
accn
```

### fundamental_metrics

```text
cik
ticker
available_date
period_end
period_type
metric_name
metric_value
source_accn
```

### ranking_results

```text
analysis_date
ticker
rank
composite_score
data_quality_score
factor_scores...
```

---

# 32. Reproducibility

A ranking must be reproducible.

Store:

```text
analysis_date
configuration hash
ranking configuration
data version / retrieval date
```

Example:

```text
ranking_run_id
analysis_date
config_hash
created_at
```

Running:

```bash
python -m stock_fundamental.cli rank --date 2026-08-21
```

should use only data available on or before that date.

---

# 33. CLI

Implement:

```bash
# Validate configuration
python -m stock_fundamental.cli validate-config

# Resolve ticker universe
python -m stock_fundamental.cli universe

# Ingest all configured companies
python -m stock_fundamental.cli ingest

# Ingest one ticker
python -m stock_fundamental.cli ingest --ticker AAPL

# Force refresh
python -m stock_fundamental.cli ingest --force

# Normalize data
python -m stock_fundamental.cli normalize

# Calculate metrics
python -m stock_fundamental.cli metrics

# Calculate ranking
python -m stock_fundamental.cli rank

# Historical ranking
python -m stock_fundamental.cli rank --date 2025-12-31

# Export
python -m stock_fundamental.cli export
```

Potential convenience command:

```bash
python -m stock_fundamental.cli pipeline
```

which executes:

```text
validate
→ ingest
→ normalize
→ metrics
→ rank
→ export
```

---

# 34. Logging

Use structured logging.

Example:

```text
INFO  Starting ingestion
INFO  Universe size=600
INFO  AAPL CIK=0000320193
INFO  Downloading companyfacts
INFO  Cache hit: submissions
INFO  Normalized facts=4,231
INFO  Metrics calculated=38
INFO  Ranking completed
```

Errors:

```text
ERROR ticker=XYZ stage=CIK_RESOLUTION error="CIK not found"
```

A failed ticker must not hide the failure.

---

# 35. Error Handling

Handle at minimum:

```text
HTTP 403
HTTP 404
HTTP 429
HTTP 500
HTTP 502
HTTP 503
timeout
connection reset
invalid JSON
missing XBRL concept
duplicate facts
unexpected units
missing filing
```

Retry transient errors using exponential backoff.

Do not retry permanent errors indefinitely.

---

# 36. Data Validation

Validation must include:

### Basic

```text
Revenue >= 0 where economically appropriate
Shares > 0
Assets >= 0
```

but avoid simplistic validation that rejects legitimate negative values.

### Accounting checks

Where applicable:

```text
Assets ≈ Liabilities + Equity
```

with configurable tolerance.

Cash-flow sanity checks:

```text
FCF = CFO - CapEx
```

after sign normalization.

### Period checks

Ensure:

```text
quarter end > quarter start
annual duration approximately one year
filed_date >= report/period end where expected
```

Exceptions must be logged rather than silently discarded.

---

# 37. XBRL Mapping Design

Create a centralized mapping file:

```text
config/xbrl_mapping.yaml
```

Example:

```yaml
metrics:

  revenue:
    concepts:
      - us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax
      - us-gaap:Revenues
      - us-gaap:SalesRevenueNet

  net_income:
    concepts:
      - us-gaap:NetIncomeLoss

  operating_income:
    concepts:
      - us-gaap:OperatingIncomeLoss

  total_assets:
    concepts:
      - us-gaap:Assets

  equity:
    concepts:
      - us-gaap:StockholdersEquity
```

Mapping must be configuration-driven wherever practical.

---

# 38. Concept Selection Algorithm

When multiple candidate facts exist:

1. Prefer the configured canonical concept.
2. Prefer standard taxonomy over company extension where equivalent.
3. Prefer the appropriate unit.
4. Prefer the appropriate duration/instant context.
5. Prefer the filing form appropriate to the requested period.
6. Prefer the latest filing available as of the analysis date.
7. Preserve the original accession number.
8. Never silently combine incompatible contexts.

The algorithm must be deterministic.

---

# 39. Annual vs Quarterly Data

The system must distinguish:

```text
instant facts
duration facts
annual facts
quarterly facts
year-to-date facts
```

Do not blindly treat a 6-month or 9-month YTD fact as a quarter.

For quarterly analysis:

```text
Q1 = Q1 YTD

Q2 = Q2 YTD - Q1 YTD

Q3 = Q3 YTD - Q2 YTD

Q4 = FY - Q3 YTD
```

where appropriate.

This logic must respect fiscal calendars and should not assume all companies use calendar quarters.

---

# 40. TTM Metrics

Implement TTM metrics where sufficient quarterly data exists.

Example:

```text
TTM Revenue
TTM Operating Income
TTM Net Income
TTM CFO
TTM FCF
```

TTM:

```text
sum(latest four valid quarters)
```

For flow metrics.

For balance-sheet metrics:

```text
latest available point-in-time value
```

Do not sum balance-sheet values.

---

# 41. Restatements and Amendments

The system must preserve filing history.

Do not overwrite old filings.

If an amended filing exists:

```text
10-Q
10-Q/A
```

the system must identify the amendment.

For current analysis, the latest valid filing available by the analysis date should generally supersede the earlier filing.

For historical backtesting, the system must use the filing information that was actually available at the historical date.

---

# 42. Current Ranking vs Historical Ranking

Two modes:

## Current

```bash
rank
```

Uses the latest available information.

## Historical

```bash
rank --date YYYY-MM-DD
```

Uses only information whose:

```text
filed_date <= YYYY-MM-DD
```

This distinction is mandatory.

---

# 43. Output Files

Generate:

```text
data/output/ranking_latest.csv
data/output/ranking_latest.parquet
data/output/ranking_latest.json
```

Historical:

```text
data/output/ranking_2025-12-31.csv
```

Optional human report:

```text
data/output/fundamental_report_2026-08-22.md
```

---

# 44. Example Ranking Table

Output should resemble:

```text
Rank  Ticker  Score  Quality  Growth  Profitability  Cash  Balance
1     NVDA    94.2   99       98      97             96    90
2     MSFT    92.8   99       88      96             94    95
3     AAPL    90.7   99       79      98             97    91
...
```

The actual values are calculated dynamically.

Do not embed example numbers into tests unless they are derived from fixtures.

---

# 45. Testing Requirements

Devin must create automated tests before declaring the implementation complete.

## Unit tests

Test:

```text
CIK normalization
SEC URL construction
HTTP retry logic
rate limiter
XBRL fact selection
annual-period detection
quarterly calculation
TTM calculation
revenue growth
CAGR
margin calculations
ROE
ROA
ROIC
FCF
net debt
dilution
percentile normalization
winsorization
inverse factors
missing data
weighted scoring
ranking
```

---

# 46. Fixture-Based SEC Tests

Do not make the entire test suite dependent on live SEC availability.

Create sanitized/mock SEC JSON fixtures.

Tests must be able to run offline:

```bash
pytest
```

without requiring SEC network access.

At least one realistic Company Facts fixture should be included.

---

# 47. Integration Tests

Provide optional integration tests:

```bash
pytest -m integration
```

These may contact SEC.

They must:

* use a small number of companies;
* respect SEC rate limits;
* have clear timeouts;
* not run by default.

---

# 48. Acceptance Test

The system is considered V1 complete when:

```text
1. User changes universe.yaml.
2. Program reads the new universe without code changes.
3. Program resolves all valid tickers.
4. Program downloads SEC data.
5. Program caches raw responses.
6. Program normalizes XBRL facts.
7. Program generates annual/quarterly metrics.
8. Program calculates factor scores.
9. Program calculates composite ranking.
10. Program exports ranking_latest.csv.
11. Program provides data-quality information.
12. Program explains individual rankings.
13. pytest passes.
14. Historical ranking does not use future filings.
15. Re-running ingestion does not unnecessarily download unchanged data.
```

---

# 49. Performance Requirements

The intended universe may contain approximately hundreds of stocks.

The architecture should support:

```text
100
300
600+
```

tickers without redesign.

Optimization priorities:

1. Cache SEC responses.
2. Avoid duplicate HTTP requests.
3. Batch local processing.
4. Use DuckDB/Parquet for analytical workloads.
5. Avoid repeated Pandas transformations.
6. Avoid downloading filing documents unnecessarily.
7. Use SEC bulk datasets for future large-scale historical backfills.

SEC itself describes bulk ZIP archives as the most efficient approach for large-scale API data retrieval. ([SEC][1])

Do not prematurely introduce multiprocessing that can cause SEC rate-limit problems.

---

# 50. Data Provider Abstraction

Although V1 uses SEC, create an abstraction:

```python
class FundamentalDataProvider(Protocol):

    def get_company(self, ticker: str):
        ...

    def get_filings(self, ticker: str):
        ...

    def get_fundamentals(self, ticker: str):
        ...
```

SEC implementation:

```python
class SECDataProvider(FundamentalDataProvider):
    ...
```

This allows future providers such as:

```text
Financial Modeling Prep
Alpha Vantage
Polygon
company-specific investor relations
```

without redesigning the ranking engine.

---

# 51. Separation of Concerns

The following must remain independent:

```text
SEC API
   ↓
Ingestion
   ↓
Raw Storage
   ↓
Normalization
   ↓
Fundamental Metrics
   ↓
Factor Scores
   ↓
Ranking
   ↓
Reporting
```

The ranking engine must never make HTTP requests.

The SEC client must never calculate investment scores.

The configuration must control:

* universe;
* factor mappings;
* factor direction;
* weights;
* thresholds;
* missing-data policy.

---

# 52. Future Extension: Market Data

The architecture should leave room for market data ingestion.

Possible future tables:

```text
prices
daily_prices
weekly_prices
market_cap
enterprise_value
```

This would eventually allow fundamental valuation factors such as:

```text
P/E
Forward P/E
P/S
P/FCF
EV/EBITDA
EV/Sales
FCF Yield
Earnings Yield
```

However, **V1 should not make these mandatory unless a reliable market-price/market-cap data provider is configured.**

This is especially important because fundamental quality and valuation are separate dimensions.

---

# 53. Future Extension: Fundamental + Technical Ranking

The current project should be structured so that later we can combine:

```text
Fundamental Score
+
Valuation Score
+
Momentum Score
+
Trend Score
+
Risk Score
```

into:

```text
Total Stock Score
```

But V1 must keep the fundamental score independently inspectable.

---

# 54. Developer Agent Instructions

Devin Desktop / SWE-1.7 must follow these rules:

### Rule 1 — Do not guess financial definitions

If a metric has multiple accepted definitions, document the chosen definition in code/configuration.

### Rule 2 — Do not silently discard data

Unexpected XBRL concepts, units or periods must be logged.

### Rule 3 — Preserve source lineage

Every derived financial metric should be traceable to:

```text
ticker
CIK
concept
accession number
filing date
period
```

### Rule 4 — Do not introduce look-ahead bias

The `filed` date must be retained throughout the pipeline.

### Rule 5 — Configuration over hard coding

Ticker universe, ranking weights, mappings and major policy decisions belong in configuration.

### Rule 6 — Test before optimization

Implement correctness first.

### Rule 7 — Avoid unnecessary dependencies

Use the simplest reliable implementation.

### Rule 8 — Do not scrape SEC HTML when structured XBRL data is available.

### Rule 9 — Never replace missing financial data with zero without an explicit reason.

### Rule 10 — Never silently treat an unavailable metric as a poor company.

---

# 55. Suggested Implementation Order

Devin should implement in this order:

## Phase 1 — Project foundation

```text
[ ] Repository structure
[ ] pyproject.toml
[ ] configuration models
[ ] CLI
[ ] logging
[ ] pytest infrastructure
```

## Phase 2 — SEC client

```text
[ ] User-Agent
[ ] HTTP client
[ ] throttling
[ ] retry
[ ] caching
[ ] submissions API
[ ] Company Facts API
```

## Phase 3 — Company identity

```text
[ ] ticker → CIK
[ ] company metadata
[ ] filing metadata
```

## Phase 4 — Raw ingestion

```text
[ ] raw JSON storage
[ ] ingestion log
[ ] incremental update
[ ] error recovery
```

## Phase 5 — Normalization

```text
[ ] XBRL fact model
[ ] concept mapping
[ ] annual facts
[ ] quarterly facts
[ ] instant facts
[ ] filing-date handling
```

## Phase 6 — Financial metrics

```text
[ ] revenue
[ ] growth
[ ] profitability
[ ] cash flow
[ ] FCF
[ ] balance sheet
[ ] leverage
[ ] dilution
[ ] TTM
```

## Phase 7 — Ranking

```text
[ ] factor calculation
[ ] winsorization
[ ] percentile scoring
[ ] weighting
[ ] missing-data handling
[ ] composite score
[ ] ranking
```

## Phase 8 — Reporting

```text
[ ] CSV
[ ] Parquet
[ ] JSON
[ ] ranking explanation
[ ] data quality
```

## Phase 9 — Historical correctness

```text
[ ] historical ranking date
[ ] point-in-time filtering
[ ] amended filings
[ ] reproducibility
```

## Phase 10 — Performance

```text
[ ] profiling
[ ] DuckDB optimization
[ ] batch processing
[ ] bulk SEC ingestion where appropriate
```

---

# 56. Definition of Done

The project is **not complete merely because it can download SEC JSON**.

It is complete only when the complete pipeline works:

```text
Configured ticker universe
        ↓
Ticker → CIK
        ↓
SEC ingestion
        ↓
Raw immutable data
        ↓
Normalized XBRL facts
        ↓
Point-in-time financial periods
        ↓
Fundamental metrics
        ↓
Factor scores
        ↓
Weighted composite score
        ↓
Ranked stocks
        ↓
Explainable output
```

A user should be able to modify:

```text
config/universe.yaml
```

and:

```text
config/ranking.yaml
```

without modifying Python source code, then run:

```bash
python -m stock_fundamental.cli pipeline
```

to obtain a fresh fundamental ranking.

---

# 57. Key Design Principle

The system should answer two separate questions:

### Question 1 — Is this a good business?

Measured by:

```text
growth
profitability
cash generation
capital efficiency
balance-sheet strength
earnings quality
shareholder dilution
stability
```

### Question 2 — Is the stock attractively valued?

This should be a later layer using market-price and valuation data.

The V1 fundamental ranking should **not confuse high growth with high quality**, and should not confuse high quality with cheap valuation.

The intended architecture is therefore:

```text
                  ┌─────────────────────┐
                  │   SEC / XBRL Data   │
                  └──────────┬──────────┘
                             ↓
                  ┌─────────────────────┐
                  │ Fundamental Metrics│
                  └──────────┬──────────┘
                             ↓
              ┌──────────────┴──────────────┐
              ↓                             ↓
       Growth / Quality                 Risk / Balance
              │                             │
              └──────────────┬──────────────┘
                             ↓
                    Fundamental Score
                             │
                             ↓
                    Fundamental Rank
                             │
                 ┌───────────┴───────────┐
                 │ Future V2/V3 layers   │
                 │                       │
                 │ Valuation             │
                 │ Momentum              │
                 │ Technical trend       │
                 │ Market regime         │
                 └───────────────────────┘
```

This separation is important because the eventual objective is not simply to find companies with rapidly increasing revenue, but to systematically identify **high-quality businesses with attractive combinations of growth, profitability, cash generation, financial strength and, eventually, valuation**.

---

# 58. Primary External Reference

SEC's official EDGAR API documentation should be treated as the authoritative reference for SEC API behavior. [SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-programming-interfaces?utm_source=chatgpt.com)

The implementation should also consult the SEC's official Financial Statement Data Set documentation when implementing bulk/historical ingestion. [SEC Financial Statement Data Sets](https://www.sec.gov/file/financial-statement-data-sets?utm_source=chatgpt.com)

[1]: https://www.sec.gov/search-filings/edgar-application-programming-interfaces?utm_source=chatgpt.com "SEC.gov | EDGAR Application Programming Interfaces (APIs)"
[2]: https://www.sec.gov/data/financial-statements/aqfs.pdf?utm_source=chatgpt.com "Financial Statement Data Sets"
[3]: https://www.sec.gov/about/privacy-information?utm_source=chatgpt.com "SEC.gov | Privacy Information"
[4]: https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data?utm_source=chatgpt.com "SEC.gov | Accessing EDGAR Data"
