Here is a guide for reading and interpreting the ranking output.

## Where the results live

```text
C:\Intel\parquet\Fundamental_stock_ranking\output\
```

The main file is `ranking_2026-08-22.csv` (and `.parquet`, `.json`). If you also exported the historical run for `2024-12-31`, you will have `ranking_2024-12-31.csv` in the same folder.

Open the CSV in Excel, Python, or any text editor.

## What each column means

| Column | Meaning |
|--------|---------|
| `analysis_date` | The “as of” date used for the ranking. |
| `rank` | 1 = highest composite score. |
| `ticker` / `company_name` / `cik` | The company. |
| `composite_score` | Overall 0–100 quality score. Higher = better on the configured factors. |
| `data_quality_score` | 0–100. Percentage of required factors that were available. Low = the ranking is built on sparse data. |
| `growth_score` | 0–100. Revenue, EPS, and FCF growth percentiles. |
| `profitability_score` | 0–100. Margins, ROA, ROE, ROIC. |
| `cash_generation_score` | 0–100. FCF margin, OCF / net income, FCF growth. |
| `balance_sheet_score` | 0–100. Current ratio, leverage, net debt. Lower is better for debt metrics and is handled by inverse percentile. |
| `shareholder_quality_score` | 0–100. Lower share dilution scores higher. |
| `stability_score` | 0–100. Consistency of growth, margins, FCF. |
| `latest_filing_date` | Most recent SEC filing date used for that company. |
| `latest_fiscal_period` | Fiscal period label, when available. |

## How the 0–100 scores are built

1. For each factor, every company in the universe is ranked against the others.
2. Extreme values are winsorized (clamped at the 5th and 95th percentile) so one outlier does not dominate.
3. Each factor is converted to a percentile, 0 = worst, 100 = best.
4. For factors where **lower is better** — `debt/equity`, `net debt/EBITDA`, `share dilution` — the percentile is reversed so 100 = best.
5. Missing values are **not treated as zero**; they are assigned the neutral score of 50.
6. Each group score is the average of its factor scores.
7. The composite is a weighted sum of the group scores using the weights in `config/ranking.yaml`.

## How to read the results

### Look at composite score and rank first

A composite score of 60+ is generally strong; 40–60 is middle; below 40 is weak for this universe. Use it as a relative measure, not an absolute buy/sell rating.

### Check `data_quality_score` before trusting the rank

- 90–100: almost all required factors available. Rank is reliable.
- 70–89: a few missing factors; still useful.
- Below 60: be cautious. The missing factors were given a neutral 50, which can flatter or punish the company depending on what was missing.

### Compare the group scores for the story

A company can have a high score for very different reasons. For example:

- **MSFT-style**: high `profitability_score` and `cash_generation_score`, with moderate growth. A profitable, cash-rich compounder.
- **NVDA-style (in this run)**: high `balance_sheet_score` and `profitability_score` but lower `cash_generation_score` and `data_quality_score`. A strong business but possibly with more volatile cash flow or thinner data.
- **JPM-style (in this run)**: low `growth_score` and high `shareholder_quality_score`. A mature capital-return story, but the financial/energy mappings are incomplete here so the score is less reliable.

### Check `latest_filing_date`

A rank that looks strange is often explained by stale data. If one company’s `latest_filing_date` is months older than the others, it may not have the most recent annual results and will drop in the ranking.

### Use the historical file to check for look-ahead bias

Compare `ranking_2026-08-22.csv` with `ranking_2024-12-31.csv`:

- The 2024 file should use older filing dates.
- A company that was strong in 2024 and still strong in 2026 is more interesting than one that only looks good with the latest restated annual report.
- If a 2024 rank is missing for a company, that company had no filed 10-K before 2024-12-31 (good — no look-ahead bias).

## Red flags to watch for

1. **Composite score ≥ 50 but `data_quality_score` < 60** — the result is driven by missing data, not real quality.
2. **One group score is an extreme outlier** — e.g. `balance_sheet_score` = 90 while everything else is 30. That often means a single factor has distorted the group.
3. **Negative or impossible raw metrics** — if you dig into `fundamental_metrics` (DuckDB), revenue, margins, and share counts should be positive. Negative `net_debt` is fine and expected for cash-rich companies.
4. **Stale filings** — `latest_filing_date` far behind peers.

## Current V1 caveats

- Uses annual 10-K data only. Quarterly / TTM are not yet computed.
- `ROIC` uses a fixed 21% tax-rate proxy; `Net Debt / EBITDA` uses operating income as an EBITDA proxy.
- Some non-tech tickers (JPM, XOM, WMT) are missing mapped concepts for `gross_profit` and `operating_income` because they use different XBRL tags. The system treats these as missing, not as zero, so those companies get neutral scores for those factors.
- The placeholder User-Agent was updated to `vialliw@yahoo.com`, so re-runs will use your contact info.

## Quick example

From the 2026-08-22 run:

```text
AAPL, rank 5, composite 55.1
- profitability 70.8 (strong)
- balance_sheet 9.8 (weak: cash position is high, but leverage/dilution hurt in this cross-section)
- data_quality 80.0 (reliable)
- latest_filing 2026-07-31 (recent)
```

Interpretation: Apple is a highly profitable business but ranks middle because its balance-sheet factor (relative to this group of large tech/energy/financials) is penalized. Do not take this as a buy/sell call — it is a relative ranking of the configured 10 stocks.

## If the numbers seem wrong

1. Check `config/ranking.yaml` — the weights can be changed and the pipeline re-run.
2. Check `config/xbrl_mapping.yaml` — add alternate us-gaap concept names for missing metrics.
3. Check `C:\...\fundamentals.duckdb` directly with DuckDB/SQL to inspect the underlying `fundamental_metrics` and `normalized_facts` tables.
4. Re-run `python -m stock_fundamental.cli pipeline` after any config change.