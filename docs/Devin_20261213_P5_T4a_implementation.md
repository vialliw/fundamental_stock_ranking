# P5-T4a Implementation Report — Snapshot-Protection Floor

**Task**: P5-T4a (spec v4, R17–R21 floor) — stop implicit deletion of
snapshot/history data before any table-rewriting remediation lands.
**Commit**: `739ce00` · **Date**: 2026-12-13

## What changed

- `prune_old_data` rewritten: no age-based deletion of `normalized_facts`,
  `fundamental_metrics`, `ranking_results`, `historical_scores` in the normal
  path. Intentional deletion exists only as an explicit operator path
  requiring confirmation and writing `deletion_log` rows (sequence + table).
  `ingestion_log` 30-day trim retained (operational noise, not snapshot data).
- `housekeep()` takes no arguments and only compacts; `cli.py` pipeline step 6
  calls `db.housekeep()`.

## R19 anomaly resolution

Production retains 24 metric dates / 27 ranking dates / full ingestion_log
despite the old pruning code — because `housekeep`/`prune_old_data` is only
invoked by the `pipeline` CLI command. The daily orchestrator
(`daily` via `run_daily_scheduled.py`) never calls it, so pruning never ran.
The remediation is still correct (explicit-only deletion), and the mystery is
explained for the evidence pack.

## Verification

- `test_duckdb.py`: `test_prune_old_data` replaced with retention-behavior
  tests including `test_housekeep_preserves_historical_snapshots`
  (housekeep/compact must not drop snapshot rows; reopen after `compact()`
  closes the connection). 5 tests pass.
