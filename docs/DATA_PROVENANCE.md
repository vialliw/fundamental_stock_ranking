# Data Provenance

Status of auditability: **every ranking result must be traceable back to its
SEC filing/source observation.** This is the P0.4 work item.

## Current state (pre-P0.4)

### What is already captured
- `raw_facts` and `normalized_facts` carry `form`, `filed`, `accn`,
  `fy`, `fp`, `start_date`, `end_date`, `instant_date` per fact.
- `filings` table stores `cik`, `accession_number`, `form`, `filing_date`,
  `report_date`, `acceptance_datetime`, `primary_document`, `is_amendment`.
- `fundamental_metrics` has `available_date`, `period_end`, `period_type`,
  `source_accn`.
- `ranking_results` has `latest_filing_date` and `latest_fiscal_period`.

### What is missing (the P0.4 gap)
- Per-metric filing/period provenance is **not exposed** in ranking outputs.
  A user cannot today select a stock and determine, for each fundamental
  metric, which reporting period and filing generated it.
- `fundamental_metrics.source_accn` population has not been independently
  verified for completeness.
- No validation report that flags missing filing provenance.
- Amendment handling (`is_amendment`) is not documented at the ranking layer.
- Point-in-time semantics ("filed-date based, analysis_date = after market
  close") is not yet documented for end consumers (DEBT-006).

## P0.4 target (to be finalized in the P0.4 task spec)
- For every metric in `fundamental_metrics`, expose `source_accn`, `form`,
  `filing_date`, `period_end`, `period_type`, `fy`, `fp` (joined from
  `filings`/`normalized_facts`).
- Add a validation report `validate_provenance` that counts metrics missing
  filing/period provenance and fails the run if non-zero above a threshold
  (threshold to be defined in the spec).
- Document point-in-time semantics in this file.
- Define amendment handling.

## Source authority
- All facts originate from `data.sec.gov` `submissions` and `companyfacts`
  JSON, cached immutably under `raw/sec/`.
- Bulk-SEC (DERA) TSVs are downloaded/extracted but **not yet loaded**
  (DEBT-005); not a provenance source for current rankings.
