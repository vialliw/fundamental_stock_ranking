# P5 — SEC Filing Amendments & Point-in-Time Integrity Remediation — Milestone Spec

| Field | Value |
|---|---|
| Spec version | v2 |
| Date | 2026-12-13 |
| Status | FOR REVIEW |
| Depends-on | P3.9 ACCEPTED; GitHub issue vialliw/fundamental_stock_ranking#1 (audit remediation scope, verbatim); P5 spec v1 review-1 verdict NEEDS_REVISION (C1–C5 applied) |
| Architecture source | Audit report (code-level, evidence-cited) + issue #1 remediation spec |
| Reviewed-by | ChatGPT external review (thread: Draft GitHub Reply, `c/6b1d85f0-66a8-83eb-9196-01b2ec641175`) |
| Governance | Single milestone spec covering tasks P5-T1…P5-T7 + verification gate; per-task completion evidence inside one implementation report chain |

## Context & Objective

A code-level audit (verdict **PARTIAL**) established that the system has a sound fact-level PIT selection core (`filed <= analysis_date`, latest-filed-wins per fact) but does **not** provide immutable filing snapshots, reproducible historical rankings, or strict point-in-time ranking across the whole pipeline. GitHub issue #1 defines thirteen remediation sections; this milestone implements all of them.

The milestone is decomposed into seven implementation tasks and a closing verification gate. **Ordering is contractual**: the protection floor (T4a) must land before any task that rewrites production fact/metric tables, or remediation itself destroys the history it is meant to protect. T1 is additive-only and carries its own backup/rollback procedure (review C-review binding control).

**Review-1 binding principles now encoded as requirements:**
- *Deterministic ordering is not chronological correctness* — fallback ordering is labelled, never claimed as chronology.
- *Inferred membership is not verified PIT membership* — reconstructed membership carries a confidence label; unverified-membership outputs are labelled `reconstructed`, never `pit_strict`.
- *Inferred amendment scope is not proof of replacement semantics* — amendment links and scope classes are descriptive evidence; replacement follows a fact-level status model only.

### Task map (issue § → task)

| Task | Issue sections | Priority |
|---|---|---|
| P5-T1 Filings registry repair | §1 | P0 |
| P5-T2 Annual selection correctness (duration + same-day ordering) | §2, §10 | P0 |
| P5-T3 period_end provenance | §3 | P0 |
| P5-T4 Snapshot protection + run versioning + migration safety | §4, §5 | P1 — T4a lands early |
| P5-T5 Idempotent ingestion + dedupe | §8 | P1 |
| P5-T6 PIT universe + score-type separation | §6, §7 | P1 |
| P5-T7 Amendment semantics + metadata/TTM/shares provenance | §9, §11, §12 | P2 |
| P5-GATE End-to-end verification | §13 | closes issue |

### Execution order

`T1 → T4a (protection floor + operational freeze) → T2 → T3 → T5 → T4b (versioning) → T6 → T7 → GATE`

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
| Live SEC endpoints `data.sec.gov/submissions/CIK…json`, `submissions/<files[i].name>` aux payloads | Real payload shapes |
| `data/fundamentals.duckdb` (production, R2-synced) | Migration/repair target — **file backup + restore-verified checksum required before any mutation (C2)** |

## R0 — Verified findings (evidence captured 2026-12-12/13)

1. `parse_recent_filings` reads `submissions.get("recent")` (filings.py:23). Live payload nests at `submissions["filings"]["recent"]`. AAPL live probe: **0 filings parsed vs 1,002 present**; plus `filings.files=[{name: CIK0000320193-submissions-001.json, filingCount: 1287, filingFrom: 1994-01-26, filingTo: 2015-10-07}]` — aux files exist and are consumed for **full available history** (ruling D7).
2. `_latest_filing_date` (pipeline.py:20-30) has the same shape bug and filters `form ∈ {"10-K","10-Q"}` exactly — `10-K/A` never triggers refresh. Returns `None` today → `_should_refresh_companyfacts` always True → refresh happens by accident.
3. `filings` schema: `(cik, accession_number) PK, form, filing_date, report_date, acceptance_datetime TIMESTAMP, primary_document, is_amendment`; `INSERT OR REPLACE` (duckdb.py:1093). Production `filings` n=**93** vs **41,745** distinct fact accessions (~99.9% uncovered).
4. `normalized_facts` n=9,528,815 with **1,877,143 dup groups / 7,559,927 excess rows (~79%)**; `raw_facts` n=83,544,565. Plain `INSERT`, no dedupe key, no caller-level transaction.
5. `_pivot_yearly` (metrics.py:111-121): candidates `form=="10-K" OR fp=="FY"`; sort `[cik,ticker,metric_name,fy,filed]`; `groupby().last()`. ADTN 10-K/A (filed 2025-05-20) emits **two** `fy=2024, fp=FY` revenue facts — full-year $922.72M and Q4-only $242.852M — identical filed; winner decided by insertion order.
6. `period_end` bug: facts-stage `end_date`/`instant_date` correct (metrics.py:99); melt overwrites `long["period_end"]=long["available_date"]` (metrics.py:755); `available_date` = company-level max filed (metrics.py:400,610). Production: `period_end == available_date` 100%; `== source_filing_date` only 14% of annual rows.
7. `prune_old_data` (duckdb.py:1204-1225) deletes facts `fy<min_fy` and metrics/rankings `analysis_date < MAX-7d`; `housekeep` = prune+compact, invoked at cli.py:614-615. **Unexplained**: production retains 24 metric / 27 ranking dates to 2026-08-29 — pruning is not biting; root-cause required in T4 before relying on retention code.
8. `store_ranking` (scorer.py:435) `DELETE WHERE analysis_date=?` then INSERT — silent artifact replacement. Same pattern for metrics and `historical_scores` (duckdb.py:1179-1190).
9. `historical_scores` unique index `idx_historical_scores_unique(ticker,snapshot_date,methodology_version)` — migration required for run coexistence.
10. `companies` n=1,133, `INSERT OR REPLACE`, `active` only — no membership history. Universe = `config/universe.yaml` flat list.
11. `historical` cmd (cli.py:1075-1102): frozen reference from **current** metrics → `reconstruct_historical_scores` → store; reference not persisted; comparability-by-design, not PIT.
12. `build_ttm` (periods.py:168-216): `source_accn=None` (DEC-010); components computed, not persisted.
13. `normalize_shares_outstanding_db` (normalize.py:80-108): `DELETE WHERE metric_name='shares_outstanding'` (all tickers) + reinsert in txn; `sec_shares_facts` is immutable (fact_id first-write-wins, byte-identical rerun verified).
14. `classify(sic, as_of)` effective-dated overlay exists (P3.6); gap is company→SIC assignment versioning.
15. RawStore: one JSON per CIK overwritten on refresh; `companyfacts_mode="r2"` pushes + deletes locally — no versioned artifacts.

## Requirements

### P5-T1 — Filings registry repair (additive-only)

- **R1.** `parse_recent_filings` resolves the recent array from `submissions["filings"]["recent"]` with backward-compatible fallback to `submissions["recent"]`; preserves `accessionNumber, filingDate, reportDate, acceptanceDateTime, form, primaryDocument, fileNumber`; sets `is_amendment = "/A" in form`. `filings` gains `filing_number` (additive column).
- **R2.** Aux payload support: enumerate `submissions["filings"]["files"]`, fetch `submissions/<files[i].name>` from `data.sec.gov`, parse identically, union with `recent`. **Full available history** (ruling D7) — no bounded window.
- **R3.** Refresh triggers use the corrected parse; watched forms matched by **base form** (strip `/A`): `{10-K, 10-Q}` from config key (no Python-buried literal). An amendment-only filing triggers refresh.
- **R4.** Ingestion inserts union of `recent` + aux filings for every company.
- **R5.** Backfill command populates `filings` for the universe (all aux files); produces coverage report vs distinct fact accessions with documented exceptions. Coverage denominator = distinct `accn` in `normalized_facts` ∪ `raw_facts`; expected-unmatched classes enumerated (deleted/superseded filings, parser-skipped rows, non-XBRL accessions). If coverage cannot be completed, the report states incomplete coverage explicitly — no false full-reconciliation claim.
- **R6.** Amendment provenance reporting counts amendments from fact-level `form` containing `/A` directly — never solely via `filings` join.
- **R7 (C-control).** T1 is **strictly additive**: no existing fact/metric row is rewritten. Because `insert_filings` uses `INSERT OR REPLACE`, the backfill first snapshots existing `filings` rows for the affected CIKs and records any changed rows in the migration log before replace.
- **R8 (C-control).** T1 runs its own file backup + checksum before starting, and its rollback procedure restores that backup.

### P5-T2 — Annual selection correctness (§2 + §10, strengthened per C1)

- **R9. Selection classes.** Duration facts and instant facts are separate selection classes; instant facts never compete with duration facts for a metric slot.
- **R10. Annual-duration eligibility.** A duration fact is annual-eligible iff **both**:
  (a) duration `end_date - start_date` within `[annual_min_days, annual_max_days]` (config; defaults 300/380 — covers 53-week years, excludes transitions), **and**
  (b) fiscal-period alignment: the fact's `end_date` equals the issuer's fiscal period end for that `fy` (the modal `end_date` among that cik's same-`fy` duration facts), **or** the fact's `fp` is `"FY"`. Facts failing alignment but passing duration are logged as `transition_or_stub` and excluded.
- **R11. Period-window grouping.** Within each `(cik, ticker, metric_name, fy)` group, eligible facts are clustered by `(end_date, duration_class)`; the winning fact is the latest-filed **inside the correct annual window** (`end_date` = the fy period end, duration class = annual). Quarterly-duration facts remain eligible only for quarterly/TTM paths. Comparative re-disclosures (earlier-period facts restated in later filings) participate normally in their own window group.
- **R12. Ordering + chronology labels.** Winner per window = latest `filed`; same-`filed` ties resolved by `acceptance_datetime` (joined from `filings` on accn); if unavailable, by `accession_number` — and the result is labelled `ordering_fallback=accession` (recorded on the provenance row) rather than claimed as chronological precedence. Documented final stable key for full determinism.
- **R13.** Value and provenance (`source_accn`, `source_form`, `source_filing_date`, `fp`, `ordering_fallback`) carried from the same winning row (DEC-009 invariant preserved).

### P5-T3 — period_end provenance (strengthened per C1)

- **R14.** `fundamental_metrics.period_end` = the winning fact's `end_date` (or `instant_date`), carried through the winning-row mechanism; `available_date` remains the company-level stamp (semantics documented in DATA_PROVENANCE.md).
- **R15.** TTM rows: `period_end` = max component `end_date`; `available_date` = company-level stamp.
- **R16. Repair identity (C1).** Stored-row repair uses the **complete fact identity** — `(cik, accn, metric_name, fy, concept, unit, start_date, end_date/instant_date, value)` — to join back to `normalized_facts` and recover the true `period_end`. Rows whose identity matches ≠1 fact remain **unrepaired and are individually reported**. The R14 `(cik,accn,metric,fy)` join from v1 is explicitly rejected: one accession can carry multiple duration variants for the same metric+fy — precisely this defect.

### P5-T4 — Snapshot protection, run versioning, migration safety (C2)

**T4a — protection floor (lands before T2/T3/T5 production writes):**
- **R17.** `prune_old_data` performs **no age-based deletion** of `fundamental_metrics`/`ranking_results`/`historical_scores` in the normal pipeline path. Fact deletion is likewise removed from the automatic path: retained runs must keep the fact history needed to reproduce them (C-review: R15 must protect facts as well as derived snapshots).
- **R18.** Intentional deletion only via an explicit operator command that: displays affected runs + dependent facts, requires recorded operator confirmation, checks the deletion does not break reproducibility of retained runs, and writes a deletion log. Retention default = **retain everything needed to reproduce retained runs** (ruling D5; no default age window).
- **R19.** Root-cause and document why production currently retains >7 days of `analysis_date`s despite the prune code.
- **R20. Rerun semantics — MULTI-RUN (ruling D1).** A rerun for an existing `(analysis_date, methodology_version)` creates a **new run**; the previous run is marked `superseded` but remains stored and queryable. `--recompute` is an operator acknowledgement flag, not deletion permission. A failed run is recorded but never published as completed.
- **R21. Operational freeze.** During T4/T5 migrations, no concurrent pipeline/ranking/housekeeping may mutate the production DB; enforcement via a documented lock procedure (single-writer file lock already exists — migration holds it exclusively).

**T4b — run lifecycle + versioning:**
- **R22. `runs` table:** `run_id` (uuid), `analysis_date`, `methodology_version`, `status ∈ {running, completed, failed, superseded}`, `started_at`, `completed_at`, `supersedes_run_id`, `error_summary`, `git_commit`, `config_hash`, `xbrl_mapping_hash`, `universe_hash`, `reference_distribution_hash`, `fact_manifest_hash`, `source` (command line).
- **R23. Publication contract.** A run is `completed` only after all required outputs and manifests pass validation; readers must not mistake `running`/`failed` runs for completed snapshots (query helpers filter `status='completed'` by default). Superseding a run does not change its stored outputs.
- **R24.** `run_id` added to `fundamental_metrics`, `ranking_results`, `historical_scores` (migration). **Legacy rows receive a synthesized `run_id` with `status='legacy_unverified'`** — never presented as reproducible runs.
- **R25.** `run_universe(run_id, ticker)` snapshot per run; `run_reference(run_id, factor, lower, upper, reference_blob)` persists the frozen reference.
- **R26.** `run_manifest(run_id, artifact_type, storage_key, sha256)` records the exact SEC artifacts / fact-set digest used.
- **R27.** Run-comparison command: two `run_id`s same `analysis_date` → differing rows/metrics report.

**Migration safety contract (C2, applies to T4/T5/T3 repairs):**
- **R28.** Precondition: file backup + sha256 recorded; **restore of that backup is verified on a scratch file before destructive migration begins**.
- **R29.** Large dedupe/migration uses staging tables; postconditions validated (row-count reconciliation, checksum spot-checks) **before** swap; failure before swap leaves original untouched.
- **R30.** Migration is restartable: an interrupted run resumes without deleting or corrupting preserved data; original rows preserved in the migration evidence artifact until validation passes.

### P5-T5 — Idempotent ingestion + dedupe (C5)

- **R31. Fact identity (ruling D2 — value EXCLUDED):** identity = `(cik, taxonomy_or_metric_concept, unit, accn, start_date, end_date, instant_date, fy, fp, form, filed, frame)`; `normalized_facts` maps `metric_name+concept` onto the concept slot with documented precedence. Content hash stored separately covering `value` + scale/decimals.
- **R32. Conflict handling.** Same identity + same content → 0 rows. Same identity + **different content → conflict record** (`fact_conflicts` table: identity, old/new hash, old/new value, detected_at) + quarantined for investigation — never silently overwritten or discarded; conflicting content must not silently alter historical rankings.
- **R33.** Null handling, decimal/unit normalization, taxonomy/concept precedence defined and documented.
- **R34.** Ingestion writes transactional per company-batch; interrupted+retried converges to identical state; deterministic ORDER BY on identity key at every selection-path load.
- **R35.** Dedupe migration per R28–R30: quantify groups, stage, validate, swap; report before/after counts (expected ~7.56M excess normalized rows).

### P5-T6 — PIT universe + score-type separation (C3)

- **R36. Bitemporal membership.** `company_membership(ticker, valid_from, valid_to NULL, recorded_at, confidence ∈ {verified, reconstructed, unknown}, source)` — `valid_*` = effective time; `recorded_at` = knowledge time. Re-entry produces a new interval row; removals close `valid_to`; overlapping intervals allowed only across distinct confidence-tagged evidence and resolved deterministically.
- **R37. Membership backfill (ruling D3 — reconstruct with confidence), preference order:** (1) historical universe configuration snapshots; (2) git history of `universe.yaml`/`companies`; (3) recorded universe-change logs; (4) earliest fact `filed` — weak proxy only, always `confidence='reconstructed'` or lower. Never described as verified entry.
- **R38.** PIT queries resolve universe as `valid_from <= T < COALESCE(valid_to,∞)` **and** `recorded_at <= T` (knowledge-time bound). Results whose membership evidence is unverified are labelled `reconstructed`, not `pit_strict`.
- **R39. `pit_strict` definition (all five conditions, C3):** (i) facts available ≤ T; (ii) universe membership valid AND known ≤ T; (iii) metadata available ≤ T; (iv) applicable governance mapping + methodology version; (v) reference distribution constructed without future information. The comparability method remains as `score_type='comparability'` — explicitly non-PIT; `methodology_version` staying P2.0 does **not** imply the two score types are equivalent.
- **R40.** Storage: `score_type` column on historical-score outputs; per-run reference persistence (R25); exports/reports label which type is shown.

### P5-T7 — Amendment semantics + provenance depth (C4)

- **R41. Fact status model.** Every fact carries `fact_status ∈ {reported, restated, withdrawn, superseded, unknown}`. Selection semantics: `withdrawn` facts are preserved but **excluded** from winner selection; `restated`/`superseded` participate per latest-filed rules; `unknown` logged.
- **R42. Amendment linkage (ruling D4 — accept with limits).** `filings.amendment_links`: candidate `(amendment_accn → original_accn)` links by same-cik + same `report_date` + same base form + later filing; each link stores `confidence` and `rationale`; multiple candidates preserved when ambiguous; an ambiguous link never causes destructive replacement; links are evidence, not proof of full replacement.
- **R43. Scope classification descriptive-only.** `amendment_scope ∈ {partial, full_restatement, unknown}` stored per amendment (heuristic = fraction of original-accession concepts re-reported; threshold in config) — **descriptive metadata only; never drives deletion or wholesale replacement** (ruling: concept coverage is not proof of restatement scope).
- **R44. Withdrawn-fact semantics.** An amendment that omits a previously reported fact does **not** mark it withdrawn by default (omission may be partial-scope). Withdrawal requires explicit evidence (e.g. a replacement filing context where the concept class is demonstrably restated) — otherwise status stays `unknown` and the fact remains selectable. Documented in DATA_PROVENANCE.md.
- **R45.** `company_metadata_history(ticker, field, value, valid_from, recorded_at)` for `sic` at minimum; historical reruns resolve metadata as-of (effective + knowledge time) or are labelled reconstructions.
- **R46.** `xbrl_mapping_hash`/governance version recorded per run (R22); reruns label the mapping version used.
- **R47.** TTM + derived-ratio provenance: `metric_components(metric_row_id or (run_id,cik,metric_name,fy), component_accn, component_filed, component_end, component_value)` side table; `build_ttm` components persisted.
- **R48.** Shares: `sec_shares_facts` is canonical shares source; `normalize_shares_outstanding_db` rewritten to read from `sec_shares_facts` and scope deletes per-cik.
- **R49. Raw artifacts (ruling D6 — immutable content-addressed versions).** `raw_artifacts(artifact_id, cik, endpoint, retrieved_at, sec_context, sha256, storage_key, parser_version)`; a refresh creates a **new version**, never overwrites; R2 object versioning may add protection but is not the reproducibility mechanism; runs reference the artifact set via `run_manifest` (R26).

### P5-GATE — Verification

- **R50.** Issue-§13 16-scenario regression matrix implemented (verbatim), plus reviewer-added groups:
  - **Migration recovery:** backup/restore validation; interruption during staging; interruption before swap; rerun after success; row-count reconciliation; no data loss.
  - **Run integrity:** failed run not published; concurrent same-date runs do not corrupt; superseding doesn't mutate stored outputs; legacy rows not misrepresented as reproducible.
  - **Fact conflict handling:** identical identity+content → 0 rows; changed content → conflict record; conflicts don't silently alter rankings.
  - **PIT invariance:** future filing / future company / current-SIC change / governance-map change / future reference observations → historical strict-PIT result unchanged.
  - **Amendment semantics:** partial amendment preserves unaffected facts+provenance; full restatement follows tested rules; withdrawn distinct from never-reported; ambiguous link → no destructive replacement.
- **R51.** Evidence pack: registry coverage before/after; dup counts before/after; ADTN + full impact scan incl. ranking inputs; snapshot-retention test; strict-PIT vs comparability side-by-side; reproducibility demo for one historical date; **unresolved exceptions and remaining limitations explicitly listed.**

## Explicit non-changes (scope firewall)

- `methodology_version` unchanged (P2.0 stays live; P2.0 continuity does not imply score-type equivalence — R39).
- No changes to `ranking.yaml` weights/thresholds, factor set, composite formula.
- No change to P3.x market-data/valuation packages beyond R46/R48 touchpoints.
- `sec_shares_facts` immutability contract unchanged.
- No push to R2/remote; no schema changes outside listed tables; `statarb/` research engine out of scope.
- Frozen-reference comparability method **retained** alongside new `pit_strict`.
- **Implementation restriction (binding, review-1):** no production fact-table rewrite, deduplication, metric repair or snapshot deletion may begin under an unapproved spec; T1 proceeds only strictly-additive with its own verified backup/rollback (R7–R8).

## Acceptance criteria (sequential, renumbered for v2)

- **AC1.** Real SEC submissions fixture (nested `filings.recent` + `filings.files` aux) parsed deterministically in tests; a separate integration smoke test confirms AAPL live parse count matches the source payload.
- **AC2.** Registry backfilled for full available history; coverage denominator (distinct fact accessions) reconciled with documented expected-unmatched classes; incomplete coverage reported explicitly rather than hidden.
- **AC3.** Amendment-only filing triggers companyfacts refresh against an existing cache watermark (test).
- **AC4.** Amendment-sourced metrics counted via fact-level `form` even with empty/incomplete registry (test).
- **AC5.** ADTN-style fixture: annual FY2024 revenue = $922.72M after amendment; Q4-duration fact excluded from annual but usable in quarterly/TTM paths; instant-fact cases verified separately.
- **AC6.** Same-filed-date facts resolve deterministically (acceptance_datetime → labelled accession fallback); results invariant under input shuffling and re-ingestion; fallback-labelled results distinguishable from true chronological ordering.
- **AC7.** Production impact scan: affected `(ticker, metric_name, fy)` count + ranking-input impact reported.
- **AC8.** `period_end` = reporting-period end via complete-fact-identity repair; ambiguous matches unrepaired + reported; production validation on full table.
- **AC9.** Full `pipeline` run deletes no historical `ranking_results`/`fundamental_metrics`/`historical_scores` or reproduction-required facts; row-level preservation test; non-deletion root cause documented.
- **AC10.** Every intentional deletion requires explicit operator action with affected-runs display, confirmation record, reproducibility check and deletion log — covering fact deletion too.
- **AC11.** Runs have lifecycle {running, completed, failed, superseded}; publication only after validation; two same-date runs coexist and are comparable; legacy rows carry `legacy_unverified`; run → facts/universe/config/methodology/reference manifest traceable.
- **AC12.** TTM and derived metrics expose complete component accession + filed-date provenance.
- **AC13.** Repeated identical-payload ingestion → 0 rows; identical-identity/different-content → conflict record; interrupted+retried converges; dedupe migration staged, validated, restartable, quantified before/after.
- **AC14.** Shuffled input order → identical metric values AND all provenance fields.
- **AC15.** PIT queries use membership valid+known ≤ T; later additions don't change earlier universes; add/remove/re-entry covered; unverified membership labelled `reconstructed`.
- **AC16.** Strict-PIT invariance proven independently for: future facts, future companies, current-SIC change, governance-map change, future reference observations.
- **AC17.** Fact-status model implemented: partial amendment preserves unaffected facts+provenance; full restatement follows documented tested rules; `withdrawn` distinct from never-reported and excluded from selection; ambiguous amendment link causes no destructive replacement.
- **AC18.** Amendment links carry confidence + rationale; multiple candidates preserved; ambiguous links documented.
- **AC19.** Current SIC/metadata changes do not alter strict-PIT historical results under effective-time AND knowledge-time resolution; governance-map version recorded per run.
- **AC20.** Replacing the raw SEC cache does not remove historical shares facts; shares normalization reads `sec_shares_facts`.
- **AC21.** Full baseline executed chunked A/B/C — `sum(chunks) == collected == all PASS`, executed (not collected) counts reported; new task tests green.
- **AC22.** Evidence pack incl. unresolved exceptions/limitations delivered; issue #1 ready to close.

## Review-1 resolutions (changelog)

| Finding/ruling | Change |
|---|---|
| C1 (BLOCKING) annual/period-end matching | R9–R13 rewritten: separate duration/instant classes, duration+fiscal-alignment eligibility, explicit period-window grouping, labelled accession fallback; R16 replaces ambiguous repair join with complete fact identity |
| C2 (BLOCKING) immutable-run + migration safety | R22–R30: run lifecycle states, validated publication, legacy_unverified, staging/rollback/restartable migration, backup restore-verification, operational freeze (R21) |
| C3 (BLOCKING) strict-PIT universe | R36–R40: bitemporal membership, confidence labels, preference-order backfill, reconstructed-not-PIT labelling, 5-condition pit_strict definition |
| C4 (BLOCKING) amendment scope | R41–R44: fact-status model, link confidence/rationale/multi-candidates, descriptive-only scope, defined withdrawn semantics |
| C5 (HIGH) identity/retention policy | R31–R35: value-excluded identity + content hash + conflict quarantine; R18 retain-by-default delete contract; R29/R30 preservation |
| D1 rerun semantics | R20 MULTI-RUN encoded |
| D2 fact identity | R31 VALUE EXCLUDED + specified key |
| D3 membership backfill | R37 preference order + confidence |
| D4 amendment linkage | R42 limits encoded |
| D5 retention | R17–R18 retain-by-default + operator delete contract |
| D6 raw artifacts | R49 immutable content-addressed versions |
| D7 filings depth | R2/R5 full available history + explicit incomplete-coverage reporting |
| T1 additive control | R7–R8 (registry snapshot + own backup/rollback) |
| R15-protect-facts | R17 covers fact history needed for reproduction |
| AC tightening table | ACs renumbered + clarified per review table (24 ACs) |
| Added test groups A–E | Folded into R50 + ACs |
| Open decisions | All 7 resolved by ruling; Open-decisions section removed |

## Implementation notes / Expected output

- Per-task report chain `docs/Devin_YYYYMMDD_P5_<task>_implementation.md` + final gate report; every AC reproduced verbatim with evidence.
- DB file backup (`data/fundamentals.duckdb.bak-<ts>`) + **restore verification** before the first mutating task; checksum recorded in report.
- Chunked test convention (A/B/C) with executed counts; DuckDB single-writer — no DB queries during `rank` runs.
- Commit per logical unit; no push; state files synced at acceptance; per-task progress in EVENTS.log.
