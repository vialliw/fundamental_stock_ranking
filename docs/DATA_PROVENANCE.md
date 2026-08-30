# Data Provenance

Status of auditability: **every ranking result is traceable back to its SEC
filing/source observation.** This is the P0.4 work item (implemented).

## Current state (post-P0.4)

### What is captured
- `raw_facts` and `normalized_facts` carry `form`, `filed`, `accn`,
  `fy`, `fp`, `start_date`, `end_date`, `instant_date` per fact.
- `filings` table stores `cik`, `accession_number`, `form`, `filing_date`,
  `report_date`, `acceptance_datetime`, `primary_document`, `is_amendment`.
- `fundamental_metrics` now carries per-metric filing provenance:
  `source_accn`, `source_form`, `source_filing_date`, `period_end`,
  `period_type`, `available_date` (P0.4 / DEC-009).
- `ranking_results` carries a per-ticker primary-source summary:
  `primary_source_accn`, `primary_source_form`,
  `primary_source_filing_date` (P0.4 / DEC-009), plus the pre-existing
  `latest_filing_date` and `latest_fiscal_period`.
- A `validate_provenance` report runs in `validate`/`rank`/`pipeline` and
  fails the run if any non-TTM metric is missing filing provenance.

### Point-in-time (PIT) semantics
- `analysis_date` means "after market close on this date". Only facts with
  `filed <= analysis_date` are used (filed-date based, not event-date based;
  see DEBT-006).
- `fundamental_metrics.available_date` is the filing date of the source fact.
- `fundamental_metrics.period_end` is the reporting period end date
  (`end_date` for flow items, `instant_date` for balance-sheet instant items).

### Amendment policy (DEC-011)
- The latest-filed fact for a given `(cik, metric, fy, fp)` wins. This is the
  existing `_pivot_yearly` sort-by-`filed` + `aggfunc="last"` semantics.
- A 10-K/A filed later supersedes the original 10-K. The metric value and
  provenance both come from the amendment.
- `validate_provenance` reports how many metrics are sourced from amendments
  (via a join of `fundamental_metrics.source_accn` to
  `filings.accession_number` where `is_amendment = true`) so the influence is
  auditable. Amendments are NOT rejected.

### TTM policy (DEC-010)
- TTM (trailing-twelve-month) metrics are composites built from up to four
  fiscal quarters. They do not originate from a single filing, so they get:
  - `source_accn = NULL` (no fabricated accession number)
  - `source_form = "TTM"`
  - `period_type = "ttm"`
  - `source_filing_date` = the latest-filed quarter's `filed` date
  - `period_end` = the last quarter's end date
- Validation treats `source_form = "TTM"` as a known composite gap, NOT as
  missing provenance. The hard gate
  (`missing_source_accn_non_ttm == 0`) excludes TTM rows.
- Derived ratios whose primary input was TTM-overridden (e.g. `roa` when
  `net_income` is TTM) are also marked `source_form = "TTM"`.

### Per-metric query path
A user can query `fundamental_metrics` by `(ticker, analysis_date, metric_name)`
and recover the full provenance of any metric:

```sql
SELECT metric_name, metric_value, source_accn, source_form,
       source_filing_date, period_end, period_type, available_date
FROM fundamental_metrics
WHERE ticker = 'MSFT'
  AND analysis_date = '2026-08-29'
  AND metric_name = 'revenue';
```

- `source_accn` joins to `normalized_facts.accn` (and to
  `filings.accession_number` when the filings table is populated) to recover
  the exact SEC filing.
- `source_form` is the SEC form type (`10-K`, `10-K/A`, `10-Q`) or `TTM`.
- `source_filing_date` is the filing date of the source fact.

### Per-ticker primary source (DEC-009)
`ranking_results.primary_source_*` is a per-ticker summary: the filing that
sourced the most non-null metrics for that ticker. Ties are broken by the
latest `filing_date`. For tickers where all metrics are TTM,
`primary_source_accn` is NULL and `primary_source_form = "TTM"`. This is a
summary, not a per-metric claim; every metric is auditable via the long
`fundamental_metrics` table.

### Validation
`validate_provenance` (in `validation/provenance.py`) reports:
- total metric rows (non-null `metric_value`)
- missing `source_form` / `source_accn` (non-TTM) / `source_filing_date` /
  `period_end` / `period_type` — all must be 0
- TTM row count (reported, not a failure)
- amendment-sourced metric count (reported, not a failure)
- per-ticker `primary_source_*` coverage (must be 100%)

`is_valid` is true iff all hard gates pass. `rank`/`pipeline` fail (non-zero
exit) if `validate_provenance` is invalid.

## What was the P0.4 gap (pre-P0.4, now closed)
- Per-metric filing/period provenance was **not exposed** in ranking outputs.
  `metrics.py` hardcoded `source_accn = None`; the pivot discarded
  `accn`/`form`/`filed`; `build_ttm` dropped `accn`.
- `fundamental_metrics.source_accn` was always NULL.
- No validation report flagged missing filing provenance.
- Amendment handling was not documented at the ranking layer.
- PIT semantics was not documented for end consumers (DEBT-006, now documented
  here; the DEBT-006 ticket for end-consumer-facing documentation remains open).

## Source authority
- All facts originate from `data.sec.gov` `submissions` and `companyfacts`
  JSON, cached immutably under `raw/sec/`.
- Bulk-SEC (DERA) TSVs are downloaded/extracted but **not yet loaded**
  (DEBT-005); not a provenance source for current rankings.
