# P5-T1 Implementation Report — Filings Registry Repair

**Task**: P5-T1 (spec v4, R1–R8) — submissions parser repair, aux-file
pagination, amendment refresh triggers, additive backfill, coverage report.
**Commit**: `57db274` · **Date**: 2026-12-13

## What changed

- `ingestion/filings.py` rewritten: reads `submissions["filings"]["recent"]`
  with legacy `["recent"]` fallback; `parse_filings_payload` /
  `iter_submissions_files` handle `filings.files` auxiliary payloads; carries
  `fileNumber`; `is_amendment` derived from `/A` suffix.
- `sec/client.py`: `get_submissions_aux(cik, name)` fetches
  `data.sec.gov/submissions/<name>` aux payloads.
- `pipeline.py`: `_latest_filing_date` matches base form (strips `/A`) so
  amendments trigger refresh; ingestion unions recent + aux filings when
  `filings.files` are listed.
- `storage/duckdb.py`: `filings` gains `filing_number`; new
  `filings_conflicts` audit table; `insert_filings` is insert-if-absent —
  conflicts are logged, never overwritten.
- `validation/provenance.py`: amendment counts computed fact-level
  (`source_form LIKE '%/A'`), never solely via the filings join.
- `scripts/backfill_filings_registry.py`: per-CIK submissions + aux fetch,
  insert-if-absent, coverage report vs distinct fact accessions.

## Verification

- Fixtures captured live from SEC: `tests/fixtures/sec_submissions_aapl_real.json`
  + `sec_submissions_aapl_aux_001.json`. 44 unit tests pass.
- Smoke test: AAPL inserted 2,289 rows (1,002 recent + 1,287 aux — exact match
  to the live payload).
- **Production backfill** (1,133 companies, ~17 min):
  - rows inserted: **2,712,293**; field conflicts: **0**
  - coverage vs distinct fact accessions: **41,792 / 41,794 matched (100.0%)**
  - unmatched: 2, class `unmatched_fetch_gap` (in-universe accession absent
    even from full submissions+aux — flagged for manual reconciliation;
    no `cik_not_in_universe` cases).
