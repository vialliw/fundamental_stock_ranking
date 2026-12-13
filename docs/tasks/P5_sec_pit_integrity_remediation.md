# P5 — SEC Filing Amendments & Point-in-Time Integrity Remediation — Milestone Spec

| Field | Value |
|---|---|
| Spec version | v1 |
| Date | 2026-12-13 |
| Status | FOR REVIEW |
| Depends-on | P3.9 ACCEPTED; GitHub issue vialliw/fundamental_stock_ranking#1 (audit remediation scope, verbatim) |
| Architecture source | Audit report (code-level, evidence-cited) + issue #1 remediation spec |
| Reviewed-by | ChatGPT external review (expert-cathy thread) |
| Governance | Single milestone spec covering tasks P5-T1…P5-T7 + verification gate; per-task completion evidence inside one implementation report chain |

## Context & Objective

A code-level audit (verdict **PARTIAL**) established that the system has a sound fact-level PIT selection core (`filed <= analysis_date`, latest-filed-wins per fact) but does **not** provide immutable filing snapshots, reproducible historical rankings, or strict point-in-time ranking across the whole pipeline. GitHub issue #1 defines thirteen remediation sections; this milestone implements all of them.

The milestone is decomposed into seven implementation tasks and a closing verification gate. **Ordering is contractual**: snapshot protection (T4a) must land before any task that rewrites production fact/metric tables, or remediation itself destroys the history it is meant to protect.

### Task map (issue § → task)

| Task | Issue sections | Priority |
|---|---|---|
| P5-T1 Filings registry repair | §1 | P0 |
| P5-T2 Annual selection correctness (duration + same-day ordering) | §2, §10 | P0 |
| P5-T3 period_end provenance | §3 | P0 |
| P5-T4 Snapshot protection + run versioning | §4, §5 | P1 — lands early (see ordering) |
| P5-T5 Idempotent ingestion + dedupe | §8 | P1 |
| P5-T6 PIT universe + score-type separation | §6, §7 | P1 |
| P5-T7 Amendment semantics + metadata/TTM/shares provenance | §9, §11, §12 | P2 |
| P5-GATE End-to-end verification | §13 | closes issue |

### Execution order

`T1 → T4a (protection floor) → T2 → T3 → T5 → T4b (versioning) → T6 → T7 → GATE`

T1 is additive-only (new `filings` rows, no fact mutation) and is safe before T4a. T4a = the minimal non-negotiable protection floor: stop destructive housekeeping of outputs and stop silent DELETE-replace of artifacts for historical dates; T4b adds the full versioning machinery.

## Inputs (authoritative)

| Source | Role |
|---|---|
| `src/stock_fundamental/ingestion/filings.py` `parse_recent_filings` | Broken parser to repair |
| `src/stock_fundamental/ingestion/pipeline.py` `_latest_filing_date`, `_should_refresh_companyfacts`, `_ingest_ticker` | Refresh-trigger logic |
| `src/stock_fundamental/ingestion/raw_store.py` `RawStore` | Per-CIK raw cache (r2 mode) |
| `src/stock_fundamental/storage/duckdb.py` schema + insert/prune/store methods | All persistence contracts |
| `src/stock_fundamental/fundamentals/metrics.py` `_load_facts`, `_pivot_yearly`, `calculate`, metrics-store melt | PIT selection + provenance |
| `src/stock_fundamental/fundamentals/periods.py` `build_ttm` | TTM composition |
| `src/stock_fundamental/ranking/scorer.py` `score_universe`, `store_ranking`, `compute_frozen_reference` | Ranking + reference |
| `src/stock_fundamental/ranking/historical.py` `reconstruct_historical_scores` | Frozen-reference scoring |
| `src/stock_fundamental/fundamentals/classification.py` `classify(sic, as_of)` + `sic_sectors.yaml` | Effective-dated label machinery (already exists) |
| `src/stock_fundamental/valuation/normalize.py` `normalize_shares_outstanding_db` | Shares rebuild path |
| `config/universe.yaml` (`load_universe_config().effective_tickers`) | Universe definition (flat, undated) |
| Live SEC endpoints `data.sec.gov/submissions/CIK…json`, `…/files` aux payloads | Real payload shapes |
| `data/fundamentals.duckdb` (production, R2-synced) | Migration/repair target — **file backup taken before any mutation** |

## R0 — Verified findings (evidence captured 2026-12-12/13)

1. `parse_recent_filings` reads `submissions.get("recent")` (filings.py:23). Live payload nests at `submissions["filings"]["recent"]`. AAPL live probe: **0 filings parsed vs 1,002 present**; plus `filings.files=[{name: CIK0000320193-submissions-001.json, filingCount: 1287, filingFrom: 1994-01-26, filingTo: 2015-10-07}]` — aux files exist and must be consumed for full backfill.
2. `_latest_filing_date` (pipeline.py:20-30) has the same shape bug and filters `form ∈ {"10-K","10-Q"}` exactly — `10-K/A` never triggers refresh. Returns `None` today → `_should_refresh_companyfacts` always True → refresh happens by accident, not design.
3. `filings` schema (duckdb.py): `(cik, accession_number) PK, form, filing_date, report_date, acceptance_datetime TIMESTAMP, primary_document, is_amendment`; `INSERT OR REPLACE` (duckdb.py:1093). Production `filings` n=**93** (all P3.8 provenance) vs **41,745** distinct accessions in `normalized_facts` (~99.9% uncovered).
4. `normalized_facts` n=9,528,815 with **1,877,143 duplicate groups / 7,559,927 excess rows (~79%)**; ADTN alone 2,514 groups. `raw_facts` n=83,544,565. Both plain `INSERT`, no dedupe key, no caller-level transaction (duckdb.py:1116-1144).
5. `_pivot_yearly` (metrics.py:111-121): candidates `form=="10-K" OR fp=="FY"`; sort `[cik,ticker,metric_name,fy,filed]`; `groupby(...).last()`. ADTN 10-K/A (filed 2025-05-20) emits **two** `fy=2024, fp=FY` revenue facts — full-year $922.72M and Q4-only $242.852M — identical filed; winner decided by insertion order. No duration discrimination.
6. `period_end` bug: facts-stage `period_end = end_date.fillna(instant_date)` (metrics.py:99) is correct, but the melt overwrites `long["period_end"] = long["available_date"]` (metrics.py:755) where `available_date = cik_facts["available_date"].max()` — the **company-level** latest filed stamp (metrics.py:400,610). Production: `period_end == available_date` in 100% of 450,248 rows; `== source_filing_date` in only 36,506/259,468 annual rows (14%).
7. `prune_old_data` (duckdb.py:1204-1225) deletes facts `fy < min_fy` and metrics/rankings `analysis_date < MAX(analysis_date) − 7 days`; `housekeep` = prune + compact, invoked at cli.py:614-615 (`pipeline` cmd). **Unexplained**: production DB retains 24 metric / 27 ranking analysis_dates back to 2026-08-29 — pruning is not actually biting (DB may be a synced artifact; must be root-caused in T4 before relying on retention code).
8. `store_ranking` (scorer.py:435) does `DELETE FROM ranking_results WHERE analysis_date=?` then INSERT — historical artifacts silently replaced on rerun. Same pattern for `fundamental_metrics` and `historical_scores` (version-scoped DELETE + INSERT, duckdb.py:1179-1190).
9. `historical_scores` unique index `idx_historical_scores_unique(ticker, snapshot_date, methodology_version)` — blocks run coexistence; schema migration required for versioning.
10. `companies` n=1,133, `INSERT OR REPLACE`, `active BOOLEAN` only — no `valid_from`/membership history. Universe = `config/universe.yaml` flat list via `effective_tickers`.
11. `historical` cmd (cli.py:1075-1102): `compute_frozen_reference` over **current** metrics → `reconstruct_historical_scores` → `store_historical_scores`. Reference distribution not persisted; past scores incorporate future cross-sectional information by design (comparability, not PIT).
12. `build_ttm` (periods.py:168-216) emits `source_accn=None` (DEC-010); component-quarter accessions are computed but not persisted.
13. `normalize_shares_outstanding_db` (normalize.py:80-108) `DELETE FROM normalized_facts WHERE metric_name='shares_outstanding'` — **all tickers, no cik filter** — then reinserts from current cache, in a transaction. `sec_shares_facts` is the immutable exception (content-hash `fact_id`, first-write-wins, verified byte-identical rerun).
14. `classify(sic, as_of)` effective-dated label overlay already exists (P3.6, classification.py) — the gap is versioning of the **company→SIC assignment** (`companies.sic` is a single current value), not the mapping.
15. RawStore writes one JSON per CIK (`{endpoint}/{key}.json` + `.meta`), overwritten on refresh; `companyfacts_mode="r2"` pushes to R2 and deletes locally — no versioned raw artifacts.
16. SEC submissions aux files are sibling payloads at `submissions/{files[i].name}` under `data.sec.gov` (same host/path convention as the main document).

## Requirements

### P5-T1 — Filings registry repair

- **R1.** `parse_recent_filings` resolves the recent-filings array from `submissions["filings"]["recent"]` with a backward-compatible fallback to `submissions["recent"]`; preserves `accessionNumber, filingDate, reportDate, acceptanceDateTime, form, primaryDocument`; sets `is_amendment = "/A" in form`. Add `filingNumber` to the parsed row and to the `filings` table (additive column).
- **R2.** New function to enumerate and fetch `submissions["filings"]["files"]` aux payloads (same `data.sec.gov/submissions/` path convention), parse identically, and union with `recent`.
- **R3.** `_latest_filing_date`/`_should_refresh_companyfacts` use the corrected parse and treat forms by base-form membership: any form whose base (before `/A`) is in the watched set {10-K, 10-Q} triggers refresh. Watched set configurable (no Python-buried literals — add config key).
- **R4.** Ingestion inserts the union of `recent` + aux-file filings for every company.
- **R5.** Backfill command/script populates `filings` for the existing universe from cached/fetched submissions + aux files; produces a coverage report (distinct fact accessions vs registry rows, documented exceptions e.g. accessions from deleted filings).
- **R6.** Amendment provenance reporting derives amendment counts from fact-level `form` containing `/A` directly (not solely from a `filings` join) so a partially populated registry cannot report zero amendments.

### P5-T2 — Annual selection correctness (§2 + §10)

- **R7.** Annual candidates restricted to annual-duration facts: duration facts require `end_date - start_date >= <config: annual_min_duration_days, default 300>`; instant facts (no start_date) pass.
- **R8.** Latest-filed-wins selection is applied **within each `(cik, ticker, metric_name, fy, period-window)` group** — the winning annual fact is the latest-filed among eligible annual-duration facts; Q4-duration facts remain eligible only for quarterly/TTM paths.
- **R9.** Deterministic ordering for equal `filed`: order by `acceptance_datetime` where available (join to `filings` on accn), then accn, then a documented stable key — never raw insertion order. Fallback rule documented when the filings join misses.
- **R10.** Value and provenance (`source_accn`, `source_form`, `source_filing_date`, `fp`) carried from the same winning row (existing DEC-009/R1 invariant preserved).
- **R11.** Production impact scan: enumerate `(ticker, metric_name, fy)` where the winning value changes under the new rule vs current logic; report count + impact on ranking inputs (ADTN FY2024 revenue must appear and resolve to $922,720,000).

### P5-T3 — period_end provenance

- **R12.** `fundamental_metrics.period_end` = the winning fact's `end_date` (or `instant_date` for instants), carried through the same winning-row mechanism; `available_date` remains the company-level latest-filed stamp and is renamed/documented as such (column name may be kept for compatibility; semantics documented in DATA_PROVENANCE.md).
- **R13.** TTM rows: `period_end` = latest component quarter end (max `end_date` of component facts); `available_date` = company-level stamp.
- **R14.** Repair stored rows via join-back to `normalized_facts` on `(cik, accn, metric_name, fy)` where the join is unambiguous; log-and-skip rows where ambiguous; report repaired/skipped counts.

### P5-T4 — Snapshot protection + run versioning

**T4a — protection floor (lands before T2/T3/T5 production writes):**
- **R15.** `prune_old_data` no longer deletes `fundamental_metrics`/`ranking_results`/`historical_scores` by age in the normal pipeline path. Age-based deletion becomes an explicit, separately-invoked operator command with its own confirmation/logging. Fact pruning by `min_fy` may remain only if it cannot delete facts needed to reproduce retained analysis dates — otherwise it moves behind the same opt-in. **First root-cause** why production currently retains >7 days of dates and document the answer in the report.
- **R16.** `store_ranking`, metrics store, `store_historical_scores`: a rerun for an existing `(analysis_date, methodology_version)` must not silently replace rows — either refuse (`fail-fast` with an explicit `--overwrite`/`--recompute` flag) or write under a new run identity. Chosen semantics is an **open decision** below.

**T4b — versioning:**
- **R17.** New `runs` table: `run_id` (uuid), `analysis_date`, `methodology_version`, `started_at`, `config_hash`, `xbrl_mapping_hash`, `universe_hash`, `reference_distribution_hash` (nullable until T6), `git_commit`, `source` (command line).
- **R18.** `run_id` added to `fundamental_metrics`, `ranking_results`, `historical_scores` (schema migration; existing rows get a synthesized legacy `run_id`). `historical_scores` unique index extended/dropped accordingly so same-date runs coexist.
- **R19.** Universe snapshot per run: persisted table `run_universe(run_id, ticker)` capturing membership actually used.
- **R20.** Reference distribution persistence: the frozen reference used for comparability scoring stored per run (e.g. `run_reference(run_id, factor, lower, upper, reference_blob)`).
- **R21.** `fact_runs`/manifest: per-run record of input fact content hash (e.g. sha256 over the fact-set digest) enabling two runs to be compared.
- **R22.** Explicit run-comparison command: given two `run_id`s for the same `analysis_date`, report differing rows/metrics.

### P5-T5 — Idempotent ingestion + dedupe

- **R23.** Stable fact identity key: `(cik, metric_name/concept+taxonomy where available, unit, start_date, end_date, instant_date, fy, fp, form, filed, accn, value, frame)` — final composition is an **open decision**; same key applied to `raw_facts` and `normalized_facts` (raw has `taxonomy`; normalized has `metric_name`+`concept`).
- **R24.** Ingestion writes become first-write-wins on the identity key (anti-join or unique index); repeat ingestion of an unchanged payload inserts 0 rows.
- **R25.** Fact writes wrapped in transactions per company-batch; interrupted+retried ingestion converges to identical final state.
- **R26.** Deterministic fact ordering for all selection paths (explicit ORDER BY on the identity/tie-break key at load).
- **R27.** Dedupe migration: quantify and remove existing exact-duplicate rows keeping first occurrence; report before/after counts per table. *(Expected: ~7.56M excess normalized rows, ~10K ADTN.)*

### P5-T6 — PIT universe + score-type separation

- **R28.** `companies` membership history: new `company_membership` table `(ticker, valid_from, valid_to NULL, source)`; every universe/company mutation appends; `INSERT OR REPLACE` on `companies` no longer erases membership history.
- **R29.** All PIT/historical query paths resolve the universe as `valid_from <= T < COALESCE(valid_to, ∞)`.
- **R30.** Score-type separation: two documented outputs — `score_type='pit_strict'` (as-of universe + as-of facts + as-of-consistent reference semantics) and `score_type='comparability'` (current frozen-reference method, explicitly labelled non-PIT). Storage: column + per-run reference persistence (R20); reports/exports label which type is shown.
- **R31.** Backfill membership history: initial `valid_from` = best available evidence (earliest fact/filed or ingestion provenance); flagged-and-documented where exact entry date is unknowable.

### P5-T7 — Amendment semantics + provenance depth

- **R32.** Amendment linkage: `filings` gains `amends_accession` where derivable (SEC submissions expose amendment relationships only implicitly — derive via same `reportDate` + base-form + later filing; mark heuristic confidence; document limits).
- **R33.** Amendment scope classification stored per amendment: `partial` vs `full_restatement` (heuristic: fraction of original-accession concepts re-reported in the amendment accession; threshold in config) + `unknown`.
- **R34.** Company→SIC/metadata versioning: `company_metadata_history(ticker, field, value, valid_from)` for fields feeding historical rankings (at minimum `sic`); historical reruns resolve metadata as-of or are labelled reconstructions.
- **R35.** Governance-map versioning: `xbrl_mapping_hash`/`fact_adjudications` version recorded per run (R17 consumer); reruns label which mapping version they used.
- **R36.** TTM provenance: persist component-quarter accession list per TTM metric (new provenance column or side table `metric_components`); `build_ttm` already computes components — persist them.
- **R37.** Derived ratios: provenance = all material input accessions (same `metric_components` mechanism).
- **R38.** Shares: `sec_shares_facts`-style immutable store is the canonical shares source going forward; `normalize_shares_outstanding_db` rebuilt to write from `sec_shares_facts` (not the transient raw cache) and scoped per-cik on delete.

### P5-GATE — Verification

- **R39.** The issue's 16-scenario regression matrix implemented as tests (verbatim scenarios 1–16).
- **R40.** Evidence pack: registry coverage before/after; dup counts before/after; ADTN + full impact scan; snapshot-retention test evidence; strict-PIT vs comparability side-by-side; reproducibility demo for one historical date; documented remaining limitations.

## Explicit non-changes (scope firewall)

- `methodology_version` unchanged (P2.0 remains live; no new methodology version inside this milestone).
- No changes to `ranking.yaml` weights/thresholds, factor set, or composite formula.
- No change to the P3.x market-data/valuation packages beyond the shares-source and governance-hash recording points (R35, R38).
- `sec_shares_facts` immutability contract unchanged.
- No push to R2/remote, no schema changes outside the listed tables, no changes to PIT `statarb/` research engine (it already has stronger vintage semantics; out of scope).
- The frozen-reference comparability method is **retained** (T6 adds strict-PIT alongside; it does not replace comparability).

## Acceptance criteria (sequential)

- **AC1.** `parse_recent_filings` parses a real SEC submissions fixture (including `filings.recent` and `filings.files` aux) correctly; AAPL live parse count matches source payload.
- **AC2.** `filings` registry backfilled for the universe; coverage vs distinct fact accessions reconciled with documented exceptions; originals and amendments present as separate accession-keyed rows.
- **AC3.** An amendment-only filing (e.g. 10-K/A, no newer 10-K/10-Q) triggers companyfacts refresh; verified by test.
- **AC4.** Amendment-sourced metrics are counted correctly in provenance reporting even when registry coverage is incomplete (fact-level `form` basis).
- **AC5.** ADTN-style regression fixture (unchanged FY fact + Q4-duration fact in one amendment): annual FY2024 revenue stays $922.72M post-amendment; the Q4 fact remains usable for quarterly/TTM paths only.
- **AC6.** Same-filed-date facts resolve deterministically (acceptance_datetime → accn → stable key); result invariant under input row shuffling and re-ingestion.
- **AC7.** Production impact scan run; affected (ticker, metric, fy) count and ranking-input impact reported.
- **AC8.** `fundamental_metrics.period_end` = reporting-period end; `source_filing_date` = SEC filed date; tests verify non-conflation; production validation report on full table post-repair.
- **AC9.** Full `pipeline` run does not delete historical `ranking_results`/`fundamental_metrics`/`historical_scores`; test creates snapshots → housekeeping → snapshots unchanged. Root cause of the historical non-deletion documented.
- **AC10.** Every intentional deletion requires explicit operator action/retention flag; behavior documented and tested.
- **AC11.** Two runs for the same `analysis_date` coexist; each traceable to facts (content hash), universe, config, methodology, reference distribution; run-comparison command works.
- **AC12.** TTM and derived metrics expose complete component-filing provenance (accessions + filed dates).
- **AC13.** Double ingestion produces zero duplicate rows; interrupted+retried ingestion converges; dedupe migration quantified before/after.
- **AC14.** Shuffled input order produces identical metric values and provenance.
- **AC15.** Historical rankings use only companies eligible in the universe at that date; adding a company today does not change an earlier PIT universe; tests cover add/remove/re-entry.
- **AC16.** Strict-PIT scores provably unchanged when future observations are added (test); comparability scores reproducible from their stored reference distribution.
- **AC17.** Partial amendment preserves unaffected facts and provenance; full-restatement follows documented rules; withdrawn-fact representation defined and tested.
- **AC18.** Amendment linkage (`amends_accession`) populated where derivable with documented heuristic + confidence; scope classification populated.
- **AC19.** Changes to current SIC/metadata do not silently alter strict-PIT historical results; governance-map version recorded per run.
- **AC20.** Replacing the raw SEC cache does not remove historical shares facts; shares normalization sources from `sec_shares_facts`.
- **AC21.** Full test baseline executed (not just collected): chunked A/B/C convention, `sum(chunks) == collected == all PASS`; new task tests all green.
- **AC22.** Evidence pack per §13 delivered; remaining limitations documented; issue #1 ready to close.

## Open decisions for reviewer

1. **R16 semantics** — refuse-on-rerun + explicit `--recompute` flag, vs multi-run coexistence keyed by `run_id`? Recommendation: fail-fast + `--recompute` writes a *new* run row and marks the prior run `superseded` (kept, not deleted).
2. **R23 fact identity key** — include `value` in the key? (Including it stores corrections as new rows; excluding it requires first-write-wins to decide correctness.)
3. **R28 membership backfill `valid_from`** — earliest fact `filed` as proxy vs earliest filings-registry date vs config-change timestamps; all are approximations.
4. **R32 amendment linkage** — heuristic-only is proposed; SEC has no explicit `amends` field in submissions. Acceptable?
5. **R15 retention floor** — keep *all* history by default (storage cost: `raw_facts` already 83.5M rows) or a configurable retention window applied only via explicit command?
6. **Raw artifact versioning** — R2 object versioning vs per-run hash-keyed writes for companyfacts/submissions JSON (issue §4.4/§5 auditability).
7. **`filings.files` backfill depth** — full history (AAPL back to 1994) vs bounded window; bounded window leaves registry-vs-fact accession gaps for old facts.

## Implementation notes / Expected output

- Single implementation report chain `docs/Devin_YYYYMMDD_P5_<task>_implementation.md` per task + a final gate report; every AC reproduced verbatim with concrete evidence.
- DB file backup (`data/fundamentals.duckdb.bak-<ts>`) before the first mutating task; checksum recorded.
- Chunked test convention (A/B/C) with executed counts; DB is single-writer — no DB queries during `rank` runs.
- Commit per logical unit; no push; state files synced at milestone acceptance only (per-task progress recorded in EVENTS.log).
