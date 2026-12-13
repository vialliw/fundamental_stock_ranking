# P5-T2 Implementation Report — Annual Duration/Same-Day Selection

**Task**: P5-T2 (spec v4, requirements R9–R13) — duration-aware canonical-window
annual selection replacing `groupby().last()` on `(cik,ticker,metric,fy)`.
**Commit**: `193576e` · **Date**: 2026-12-13

## What changed

### `src/stock_fundamental/fundamentals/metrics.py`

- `_pivot_yearly` rewritten. **R9**: instant facts
  (`instant_date` set, `start_date` null) and duration facts are separate
  selection classes; incomplete rows (no end_date) audited as `missing_end`.
- **R10/R11**: annual eligibility requires (a) duration within
  `[annual_min_days, annual_max_days]` (config: 300/380) AND (b) `end_date` ==
  authoritative FY end. Authoritative end is resolved per `(cik, fy)` by
  `_resolve_fy_ends`:
  - Population: deduplicated `fp=FY` in-window duration facts, **restricted to
    `end_date.year ∈ {fy, fy+1}`** — comparative-period facts inside an FY
    filing would otherwise hijack the mode (verified live on ADTN: without the
    year filter, fy=2024 resolved to end 2023-12-31 and selected the FY2023
    value).
  - Resolution: modal end → tie broken by issuer `report_date` (nearest base-
    form annual report_date within ±62 days) → latest end + `fy_end_tie` flag →
    `ambiguous_period` when unresolvable. `report_date` disagreements override
    the mode and are logged.
- **R12**: among eligible same-window facts the winner is `start_date` asc
  (longest window) → `filed` desc → `acceptance_datetime` desc (joined from the
  `filings` registry on cik+accn) → `accession_number` desc. The deciding rule
  is recorded as `ordering_fallback` (`duration_window`/`instant_date`/`filed`/
  `acceptance_datetime`/`accession`) — the accession path is a labelled
  deterministic fallback, not claimed chronology.
- **R13**: instant facts grouped by `(cik,ticker,metric,fy,instant_date)` —
  canonical instant = latest `instant_date`, then the same ordering rules;
  provenance carried from the same winning row.
- Winners are `groupby(...).head(1)` (row integrity) — `first()`/`last()`
  pick per-column non-null values across different rows.
- `_latest_annual_filed` (staleness) now reads the canonical winner frame — a
  same-filed sub-annual amendment fact can no longer refresh the stamp.
- Evidence persisted in `store()` via `_persist_selection_evidence` →
  `fy_end_resolution`, `annual_selection_audit` (delete-before-insert per
  `analysis_date`, idempotent reruns).
- `ordering_fallback` column flows `sources_rows` → `fundamental_metrics`.

### `src/stock_fundamental/storage/duckdb.py`

New tables `fy_end_resolution`, `annual_selection_audit`; ALTER
`fundamental_metrics + ordering_fallback`.

### `src/stock_fundamental/config/models.py`

`AnalysisConfig.annual_min_days = 300`, `annual_max_days = 380`.

## Verification

- `tests/unit/test_p5_t2_annual_selection.py` — 8 tests: ADTN regression,
  acceptance-datetime tie-break, accession fallback labelling, same-end
  duration competition, modal-tie→report_date, ambiguous_period, instant
  class, evidence persistence. **All pass; full test_metrics suite passes**
  (golden AAPL metrics unchanged — value-identity preserved where selection
  was already correct).
- **Real-data ADTN check** (production copy, 8 tickers): fy=2024 revenue now
  `922,720,000` from `0000950170-25-075366` (10-K/A), ordering `filed` —
  previously the amendment's Q4-only fact could win. Also repaired earlier-year
  selections that were silently wrong (fy2018 636.8M→529.3M, fy2022
  506.5M→1,025.5M).
- **Impact scan** (`scripts/scan_t2_selection_impact.py`): 17,609 `(cik,
  metric, fy)` groups across 838 companies carry the mixed sub-annual+annual
  pattern. Stored-value comparison limited by derived-metric naming (only
  `cash`/`total_debt`/`revenue` stored rows are raw-named); 7 raw-stored rows
  change value. Full impact materializes on the next metrics recompute, which
  is deliberately deferred until T3+T5 land (period_end repair + dedupe
  change the same stored rows).

## Notes / follow-ups

- `report_date` tie-break uses the nearest base-form annual filing's
  report_date within ±62 days of the mode.
- `ambiguous_period` groups produce no annual winner — affected metrics fall
  through to TTM/null exactly as before.
