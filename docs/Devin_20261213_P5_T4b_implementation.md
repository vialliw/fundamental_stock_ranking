# P5-T4b Implementation Report — Run Lifecycle & Versioning (R22–R27)

Date: 2026-12-13 · Commit: (pending) · Spec: `docs/tasks/P5_sec_pit_integrity_remediation.md`

## Scope

R22–R27: versioned run lifecycle for all published outputs —
`runs`/`run_universe`/`run_reference`/`run_manifest` schema, lifecycle
transitions, `run_id` on all three output tables, default-reader views,
manifest + canonical fact-set digest, run-diff command, legacy backfill.

## Schema (`storage/duckdb.py::_ensure_schema`)

- **`runs`**: `run_id` (uuid text; `legacy-*` synthesized ids for backfill),
  `analysis_date`, `methodology_version`, `status`
  (`running|completed|failed|superseded|legacy_unverified`), `started_at`,
  `completed_at`, `supersedes_run_id`, `error_summary`, `git_commit`,
  `config_hash` (sha256 over config.yaml+ranking.yaml+universe.yaml+
  issuer_classes.yaml+sic_sectors.yaml), `xbrl_mapping_hash`,
  `universe_hash`, `reference_distribution_hash`, `fact_manifest_hash`,
  `source` (pipeline|daily|metrics|rank|historical|legacy_synthesis|test).
- **`run_universe(run_id, ticker)`** (R25), **`run_reference(run_id, factor,
  lower, upper, reference_blob)`** — blob stores deciles + n of the actual
  winsorized reference array used by `score_universe`'s inputs.
- **`run_manifest(run_id, manifest_json, digest, fact_keys_blob,
  computed_at)`** (R26): manifest records run_id, fact count, selected-fact
  digest, and `recoverable_inputs` pointers (facts via
  normalized_facts+`fact_keys_blob`, universe via run_universe, reference via
  run_reference, filings registry, code `git_commit`). `digest` =
  sha256(sorted manifest JSON); `selected_fact_digest` = sha256 over sorted
  identity-key list; `fact_keys_blob` = gzipped sorted identity keys
  (content-addressed storage for the selected fact set).
- `run_id` column ALTERs on `fundamental_metrics`, `ranking_results`,
  `historical_scores` — placed **after** table creation (schema-ordering
  rule hit twice before in this milestone).
- **Default-reader views (R23)**: `fundamental_metrics_default`,
  `ranking_results_default`, `historical_scores_default`. Per
  `analysis_date`, the `completed` run's rows are visible; where no
  completed run covers a date, `legacy_unverified` rows — and NULL-run_id
  rows (unversioned baseline writes) — remain visible. `running`/`failed`/
  `superseded` rows never surface through default views.
  *Interpretation note:* strict reading of R23 ("default readers select
  only status='completed'") would hide all pre-migration history until the
  first new run; the per-date fallback preserves "don't mix
  unvalidated/superseded data" while keeping history readable. Flagged for
  reviewer visibility.

## `storage/runs.py` — RunManager (~210 lines)

- `begin(analysis_date, methodology_version, ...)`: captures
  `supersedes_run_id` = latest completed run for that (date, version).
- `complete(run_id, manifest, fact_keys, universe, reference,
  require={metrics,ranking})`: validates required outputs are non-empty
  for this run_id (else `fail` + raise), persists manifest/universe/
  reference, marks `completed`, and atomically supersedes the prior run —
  **one transaction**; supersede never mutates the old run's rows.
- `fail(run_id, error_summary)`: `running → failed` only.
- `synthesize_legacy(analysis_date, mv)`: deterministic
  `legacy-<date>-<mv>` run, terminal `legacy_unverified`.
- `fact_identity_key` / `fact_keys_digest`: canonical fact identity (value
  excluded from identity, included as `sha:` content suffix) + sorted-list
  sha256 (R26/R31 shared canonicalization).

## Write paths — all run-scoped

| Path | Change |
|---|---|
| `metrics.py::store` | accepts `run_id`; DELETE scope `analysis_date AND run_id IS NOT DISTINCT FROM ?` — superseded runs' rows preserved |
| `scorer.py::store_ranking` | same run-scoped delete; `run_id` written |
| `duckdb.py::store_historical_scores` | same pattern |
| `cli.py::_cmd_pipeline` | `begin → store(metrics)+store_ranking → validation gate → fail OR complete(manifest+fact_keys+universe+reference)` |
| `cli.py::_cmd_daily` | one shared run across metrics+rank steps (`args._run_id`) |
| `cli.py::_cmd_metrics` | own run, `require={metrics}` |
| `cli.py::_cmd_rank` | own run (or daily's shared run), `require={ranking}` |
| `cli.py::_cmd_historical` | run with `require={historical}` (+`ranking` when `--with-momentum`) |

`MetricsEngine.selected_fact_keys()` emits canonical identity keys of the
winning facts (manifest material, AC22 rebuild basis).

## R27 — `run-diff` CLI command

`python -m stock_fundamental.cli run-diff <run_a> <run_b>` prints run
metadata (status/dates/hashes), universe membership delta, per-ticker
score/rank changes (top-30), and metric-value diffs.

## Legacy backfill — `scripts/synthesize_legacy_runs.py`

- `fundamental_metrics`/`ranking_results`: one `legacy-<date>-<mv>` run per
  analysis_date (mv taken from the ranking row, else 'legacy').
- `historical_scores`: one `legacy-hist-<mv>` run per methodology_version.
- Idempotent (NULL-run_id rows only). **Pending**: runs after the
  in-flight raw_facts dedupe releases the DB write lock.

## Tests — `tests/unit/test_p5_t4b_runs.py` (9, all green)

lifecycle transitions, validation-gated complete, atomic supersede with
row preservation, per-date legacy fallback in default views, failed-run
invisibility, deterministic legacy ids + manifest digest, run-scoped
delete in `store()`, universe/reference persistence.

## Incidents during implementation

- `test_sec_shares_facts_dedupe_subset` (pre-existing suite failure
  surfaced by the full-suite run): `fetchone()` on `SELECT COUNT(*)`
  leaves an undrained result; a subsequent `register()` on the same
  connection raises `ResourceInUseException`. Fixed by draining with
  `fetchall()` — 74/74 shares tests pass.
- `gzip.dumps` → `gzip.compress` (API name).

## Verification status

- Unit: 9/9 T4b, all previously-written scoped suites green (46 + 66).
- Full suite: 571 passed / 1 failed before this fix; the failure is the
  shares-fetchone bug now fixed (74/74).
- Prod-DB migration + legacy backfill pending raw-dedupe completion.
