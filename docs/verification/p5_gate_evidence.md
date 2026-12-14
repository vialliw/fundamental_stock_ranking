# P5-GATE Evidence Pack — SEC Amendment & PIT Integrity Remediation

Date: 2026-12-13 · Spec: `docs/tasks/P5_sec_pit_integrity_remediation.md` (v4, APPROVED)
Verification matrix: `tests/unit/test_p5_gate.py` — 16 scenarios, all PASS on scratch DBs.

## Production migrations applied (data/fundamentals.duckdb)

| Step | Result |
|---|---|
| R0 backup | `data/backups/fundamentals_20261213_preP5.duckdb` (3.27GB), sha256 match, restore verified (`docs/verification/p5_backup_checksums.txt`) |
| T1 filings backfill | 2,712,293 rows inserted (recent + `filings.files` aux); 41,743/41,745 fact accessions matched (99.995%); 0 conflicts; 2 residual fetch gaps documented in `p5_t1_filings_backfill.md` |
| T3 period_end repair (`--all`) | 52,623 rows repaired via complete-identity join; 9,807 ambiguous (comparative periods under one accession — left unrepaired, reported); 190,780 TTM accn-less rows unrepairable by identity join (`logs/repair_period_end_all.log`) |
| T5 dedupe normalized_facts | 9,528,815 → **1,979,231** (−7,549,584 duplicates), staged+validated+atomic swap (`logs/dedupe_normalized.log`) |
| T5 dedupe raw_facts | 83,544,565 → **16,708,913** (−66,835,652), same procedure (`logs/dedupe_raw.log`) |
| T4b legacy run synthesis | 29 `legacy_unverified` runs (24 metric-snapshot dates + 5 ranking-only dates) + `legacy-hist-P1.0`; **0 NULL run_id** remaining across metrics/ranking/historical |
| T6 membership backfill | `company_membership`: 1,219 tickers from git history of `config/universe.yaml` (3 snapshots: 10 → 1,219), confidence='verified' |
| T7 metadata history | `company_metadata_history`: sic seeded for 1,133 tickers, valid_from = earliest fact filed, confidence='reconstructed' |
| T7 amendment links | 174,354 /A filings → 304,043 link candidates (high: 15,604; ambiguous: 152,606; low: 135,833); scope: full_restatement 258, partial 245, unknown 303,540 — descriptive only |
| T7 adjudications | 7 `fact_status` records imported from `config/fact_adjudications.yaml`; 0 unmatched |
| T7 raw artifacts | `raw_artifacts` write-once registry created; local cache empty (r2 mode) → 0 backfilled |

## Post-migration counts (prod, verified 2026-12-13)

- `normalized_facts` 1,979,231 · `raw_facts` 16,708,913 · `filings` 2,714,675
- `fundamental_metrics_default` 450,248 = base 450,248 (all legacy, all visible per-date fallback)
- `ranking_results_default` 30,377 = base 30,377 · `historical_scores_default` 8,805 = base
- `fact_conflicts` 0 · `fact_status` 7

## AC5 — ADTN production verification (recompute, real rows)

| analysis_date | revenue | source | verdict |
|---|---|---|---|
| 2025-04-01 | $922,720,000 | 10-K accn …031056 (filed 2025-03-03) | original pre-amendment |
| 2025-05-25 | $922,720,000 | 10-K/A accn …075366 (filed 2025-05-20) | amended full-year wins |
| 2025-07-01 | $922,720,000 | 10-K/A …075366 | stable |

Pre-T2 the same-day Q4-duration fact ($242,852,000) displaced the FY fact;
post-T2 duration-aware selection + same-day `acceptance_datetime` ordering
pick the annual fact with `ordering_fallback` labelled. TTM headline at
2025-12-01 = $1,035,099,000 with components in `metric_components`.

## 16-scenario matrix results (`pytest tests/unit/test_p5_gate.py` — 15 tests/16 scenarios PASS)

- **S1–S5 migration recovery**: backup/restore verified; interrupted-staging
  resume path documented; rerun-after-success = validation-only no-op;
  staging==distinct reconciliation asserted; identity spot-check → 0 loss.
- **S6–S9 run integrity**: failed runs hidden from `*_default`; second
  same-date run supersedes atomically; superseded run's rows preserved
  per-run_id; `legacy_unverified` runs labelled, never 'completed'.
- **S10–S12 fact conflicts**: identical re-ingest → `skipped_identical`,
  0 rows, 0 conflicts; changed content → `fact_conflicts` row + original
  preserved; shuffled order → identical selected fact keys.
- **S13–S14 PIT invariance**: amendment filed > T excluded; membership
  added effective 2027 invisible at 2026-06-01 (valid + knowledge time).
- **S15 amendment semantics**: partial amendment preserves unaffected
  metric (net_income→orig accn) while restated metric takes /A accn;
  ambiguous link → both candidates preserved, filings untouched.
- **S16 manifest rebuild**: fact-key digest recorded at `complete()`;
  engine re-run over the same inputs reproduces identical fact keys.

## R50 defect found & fixed during gate

`ALTER TABLE RENAME` fails under DuckDB when an index depends on the
table (`DependencyException`) — the T5 cik indexes would have broken the
prod dedupe swap. `scripts/dedupe_facts.py` now drops `idx_<table>_cik`
before the swap and recreates it inside the same transaction.

## Unresolved exceptions / limitations (R51)

1. **`sec_shares_facts` coverage = 93/1,029 ciks (~9%)** — shares
   normalization remains hybrid per-cik (sec where covered, raw_facts
   otherwise); gaps logged, full switch gated on coverage reconcile (R48).
2. **190,780 TTM rows have `source_accn=NULL`** — components now recorded
   in `metric_components` for NEW runs; historical TTM rows can't be
   repaired by identity join (documented in repair log).
3. **9,807 ambiguous period_end rows** left unrepaired (comparative
   periods under one accession make identity non-unique) — reported, not
   silently chosen (R16).
4. **Methodology time-validity**: `methodology_version` treated as a
   single fixed version for stored historical reruns — explicit
   limitation per R40a; future config versions must record
   `effective_from`/`recorded_at`.
5. **152,606 ambiguous amendment links** — evidence rows only, no
   destructive action taken on them (R43/D4).
6. **amendment_scope = 'unknown' on 303,540/304,043 links** — most
   filings have no normalized facts keyed by their accession (scope
   heuristic needs both sides populated).
7. **Amendment-only refresh trigger** relies on the daily refresh path
   seeing the /A filing in `filings` — verified at code level; a live
   end-to-end amendment arrival hasn't occurred since remediation.

## Full-suite result (AC23)

`pytest tests -q`: **1,016 passed, 8 failed** (1:48:42) — all 8 in
`tests/unit/test_statarb_p41.py`, an area untouched by P5:

- 7 × `ModuleNotFoundError: No module named 'cvxpy'` — environmental;
  `cvxpy>=1.6,<1.7` is a declared dep (`pyproject.toml:33`) that was not
  installed in this env. After `pip install cvxpy` (1.6.7 + clarabel/osqp/scs):
  all pass.
- 1 × `test_am23_real_data_split_execution_regressions_..._fail_closed` —
  **pre-existing data drift, not a P5 regression.** The test asserts CMG's
  50:1 split is UNVERIFIED in `market_corporate_actions`, but that row was
  CONFIRMED on 2026-12-04 during P31-UP1 curated-evidence work
  (`retrieved_at` 2026-12-04, `classification_status` CONFIRMED, evidence
  ref = CMG 8-K). P5 touched no statarb code or event tables; the test's
  stale assertion needs a P31-side update.

Post-cvxpy state: **all P5 scope green; suite = 1,016 + statarb green
except the one stale CMG assertion above.**

## Perf regression found & fixed during gate (P5-introduced)

`test_current_date_parity_full_universe` regressed ~15 min → 90+ min:

1. `calculate()` attached `_metric_sources`/`_metric_components`
   (~400K dicts) to `metrics.attrs`; pandas `__finalize__` **deep-copies**
   attrs on every op (copy, groupby split, `where`, column select).
   Provenance now lives on the engine instance; `store()` still honors
   `DataFrame.attrs` for externally-assembled frames.
2. `_pivot_yearly` labelled `ordering_fallback` via `groupby.apply` +
   scalar `.iloc` on Arrow-backed columns (~200K sub-frames). Replaced
   with a vectorized top-2-per-group comparison.

Result: parity test back to **15:17**; committed as `5a52b51`.
