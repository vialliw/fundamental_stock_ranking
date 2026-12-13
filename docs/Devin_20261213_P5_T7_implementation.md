# P5-T7 Implementation Report — Amendment Semantics + Provenance Depth (R42–R49)

Date: 2026-12-13 · Commit: `c43bf84` · Spec: `docs/tasks/P5_sec_pit_integrity_remediation.md`

## R42/R45 — Fact status model

- **`fact_status`** (insert-only: table_name, cik, identity_key, fact_status,
  evidence, reason, recorded_at). Latest `recorded_at` per identity wins.
- `record_fact_status` enforces **R45**: `withdrawn` without evidence+reason
  raises — omission never means withdrawal; non-withdrawn records need no
  evidence. `unknown` stays the implicit default for unrecorded facts.
- `_load_facts` excludes `withdrawn` identities from winner selection
  (facts preserved in `normalized_facts`, just not selectable).
- `scripts/import_fact_adjudications.py`: resolves each EXCLUDE entry's
  complete fact tuple to the stored R31 identity and records
  `superseded` (selectable, documented — per R42 latest-filed rules);
  entries with `withdrawn: true` → `withdrawn`.

## R43/R44 — Amendment links

`ingestion/amendments.py::build_amendment_links` scans `filings` for `/A`
rows and emits link candidates (same cik + same report_date + same base
form + later filing; fallback: nearest earlier same-form filing at
`confidence='low'`). `high` on a unique candidate, `ambiguous` when
multiple — **all candidates preserved, never destructive**.
`amendment_scope` (R44) = descriptive concept/metric coverage ratio of
the amendment's fact set vs the amended filing's
(partial|full_restatement|unknown; threshold 0.8).
Idempotent — exact-duplicate links skipped. `scripts/build_amendment_links.py`.

## R46 — company_metadata_history

`ticker, field, value, valid_from, recorded_at, confidence, source`.
`scripts/seed_metadata_history.py` seeds `sic` per ticker with
valid_from = earliest fact filed, `confidence='reconstructed'` —
never presented as verified.

## R47 — metric_components

`(run_id, cik, ticker, analysis_date, metric_name, fy, component_metric,
component_accn, component_filed, component_end, component_value)`.
- `build_ttm` now returns the 4 component quarters;
  `calculate()` emits them for every TTM-sourced output metric.
- Derived ratios emit each component's winning-fact provenance from the
  ratio_components map.
- Persisted in `store()` with run-scoped delete (same-run idempotent,
  superseded runs' components preserved).

## R48 — Shares rebuild, coverage-gated

- `reconcile_shares_coverage(db)` — sec vs normalized coverage report.
  Production reality at build time: sec_shares_facts covers **93 of 1029**
  ciks (~9%).
- `normalize_shares_outstanding_db` reconciles first, uses
  `sec_shares_facts` (filing-level acquisition) for covered ciks,
  raw_facts for the documented gap — hybrid, gaps logged not assumed.
- `persist_shares_outstanding` takes `processed_ciks` — delete scope is
  per-cik only (previously a global `DELETE WHERE metric_name=?` wiped
  every cik's shares on each rebuild).

## R49 — raw_artifacts write-once

`raw_artifacts(artifact_id, cik, endpoint, retrieved_at, sec_context,
sha256, storage_key UNIQUE, parser_version)`. `register_artifact`
insert-if-absent on storage_key — a refresh creates a new version, an
attempted rewrite of an existing key no-ops with the original intact.
`scripts/backfill_raw_artifacts.py` scans RawStore `.meta` files.

## Tests — `tests/unit/test_p5_t7_amendments.py` (9, all green)

withdrawn evidence enforcement; latest-record wins; withdrawn exclusion
from `_load_facts`; link candidates (2 preserved, ambiguous, idempotent);
partial-scope heuristic; metric_components persistence (run-scoped);
per-cik shares delete preserves other ciks; reconcile reports gaps;
artifact write-once.

Regression: 104 passed across T2/T3/T5/T6/shares/duckdb suites.
