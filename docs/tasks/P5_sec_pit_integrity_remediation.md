# P5 — SEC Filing Amendments & Point-in-Time Integrity Remediation — Milestone Spec

| Field | Value |
|---|---|
| Spec version | v4 |
| Date | 2026-12-13 |
| Status | APPROVED WITH REQUIRED CLEANUPS — review-3 cleanups C1–C3 applied in v4 |
| Depends-on | P3.9 ACCEPTED; GitHub issue #1; v1 review-1 (C1–C5 + D1–D7 applied); v2 review-2 (C1–C5 + cleanups applied); v3 review-3 (APPROVE WITH REQUIRED CLEANUPS — C1–C3 applied) |
| Architecture source | Audit report (code-level, evidence-cited) + issue #1 remediation spec |
| Reviewed-by | ChatGPT external review (thread 1: Draft GitHub Reply, `c/6b1d85f0-66a8-83eb-9196-01b2ec641175` — context limit reached; thread 2: `c/6b1f1467-4d88-83eb-931d-e0c4bc94bd0d`) |
| Governance | Single milestone spec covering tasks P5-T1…P5-T7 + verification gate; per-task completion evidence inside one implementation report chain |

## Context & Objective

A code-level audit (verdict **PARTIAL**) established that the system has a sound fact-level PIT selection core (`filed <= analysis_date`, latest-filed-wins per fact) but does **not** provide immutable filing snapshots, reproducible historical rankings, or strict point-in-time ranking across the whole pipeline. GitHub issue #1 defines thirteen remediation sections; this milestone implements all of them.

**Binding principles carried through all reviews:**
- Deterministic ordering is not chronological correctness — fallback ordering is labelled, never claimed as chronology.
- Inferred membership is not verified PIT membership — reconstructed evidence carries confidence labels; unverified outputs are `reconstructed`, never `pit_strict`.
- Inferred amendment scope is not proof of replacement semantics — links/scope classes are descriptive; replacement follows the fact-status model only.
- Deterministically reconstructible ≠ reproducible — a run's recorded inputs must suffice to rebuild it, proven by test.

### Task map

| Task | Issue sections | Priority |
|---|---|---|
| P5-T1 Filings registry repair (strictly additive) | §1 | P0 |
| P5-T2 Annual selection correctness (duration + same-day ordering) | §2, §10 | P0 |
| P5-T3 period_end provenance | §3 | P0 |
| P5-T4 Snapshot protection + run versioning + migration safety | §4, §5 | P1 — T4a lands early |
| P5-T5 Idempotent ingestion + dedupe | §8 | P1 |
| P5-T6 PIT universe + score-type separation | §6, §7 | P1 |
| P5-T7 Amendment semantics + metadata/TTM/shares provenance | §9, §11, §12 | P2 |
| P5-GATE End-to-end verification | §13 | closes issue |

### Execution order and dependency table

`T1 → T4a → T2 → T3 → T5 → T4b → T6 → T7 → GATE`

| Task | Prerequisite established by |
|---|---|
| T1 registry repair | — (additive-only; own backup/rollback, R7–R8) |
| T4a protection floor | — (no schema dependency; gates all later production writes) |
| T2 annual selection | T4a (rewrites metric winners on rerun); T1 (acceptance_datetime available for ties) |
| T3 period_end repair | T4a; T2 (correct winning rows to repair against); dedupe-aware matching (R16) removes any T5 dependency |
| T5 dedupe | T4a + migration contract (R28–R30) |
| T4b run versioning | T4a; schema migration machinery from R28–R30 |
| T6 PIT universe/scores | T4b (run references carry score_type/reference); T2 (correct as-of metrics) |
| T7 provenance depth | T4b (manifests), T5 (stable fact identity), T1 (amendment links need registry) |
| GATE | all |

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
| `src/stock_fundamental/fundamentals/classification.py` `classify(sic, as_of)` + `sic_sectors.yaml` | Effective-dated label machinery |
| `src/stock_fundamental/valuation/normalize.py` `normalize_shares_outstanding_db` | Shares rebuild path |
| `config/universe.yaml` (`effective_tickers`) | Universe definition (flat, undated) |
| Live SEC endpoints `data.sec.gov/submissions/CIK…json`, `submissions/<files[i].name>` | Real payload shapes |
| `data/fundamentals.duckdb` (production) | Migration/repair target — **backup + restore-verified checksum before any mutation** |

## R0 — Verified findings

1. `parse_recent_filings` reads `submissions.get("recent")`; live payload = `submissions["filings"]["recent"]` + `filings.files` aux. AAPL: 0 parsed vs 1,002 recent + 1,287 aux (1994–2015).
2. `_latest_filing_date` same bug + exact `{10-K,10-Q}` filter → always `None` → refresh happens by accident.
3. `filings`: `(cik, accession_number)` PK, `INSERT OR REPLACE`; n=93 vs 41,745 fact accessions (~99.9% uncovered).
4. `normalized_facts` 9,528,815 rows / **1,877,143 dup groups / 7,559,927 excess**; `raw_facts` 83,544,565; plain INSERT.
5. `_pivot_yearly` (metrics.py:111-121): `(form=="10-K")|(fp=="FY")`, sort by `filed`, `groupby().last()` — ADTN 10-K/A emits fy2024-FY facts for full-year $922.72M **and** Q4 $242.852M at identical filed → insertion-order winner.
6. `period_end` bug: metrics.py:755 `long["period_end"]=long["available_date"]` (company-level max, :400/:610). Production: 100% `period_end==available_date`; only 14% `==source_filing_date`.
7. `prune_old_data` (duckdb.py:1204-1225) deletes facts `fy<min_fy` + outputs older than `MAX-7d`; invoked at cli.py:614-615 — **yet production retains 24/27 dates to 2026-08-29; root-cause required (R19)**.
8. `store_ranking` (scorer.py:435) DELETE+INSERT per analysis_date — silent replacement; same for metrics/historical_scores.
9. `historical_scores` unique index `(ticker,snapshot_date,methodology_version)` — migration needed for coexistence.
10. `companies` n=1,133, `INSERT OR REPLACE`, `active` only — no membership history; universe = `config/universe.yaml`.
11. `historical` cmd freezes reference from **current** metrics → comparability-by-design, not PIT; reference not persisted.
12. `build_ttm` emits `source_accn=None` (DEC-010); components computed, not persisted.
13. `normalize_shares_outstanding_db` deletes **all tickers'** shares rows + rebuilds from current cache (txn); `sec_shares_facts` immutable (first-write-wins, byte-identical verified).
14. `classify(sic, as_of)` effective-dated overlay exists (P3.6); gap = company→SIC assignment history.
15. RawStore overwrites one JSON per CIK; `companyfacts_mode="r2"` — no versioned artifacts.

## Requirements

### P5-T1 — Filings registry repair (strictly additive — revised per review-2 C1)

- **R1.** `parse_recent_filings` resolves `submissions["filings"]["recent"]` with fallback to `submissions["recent"]`; preserves `accessionNumber, filingDate, reportDate, acceptanceDateTime, form, primaryDocument, fileNumber`; `is_amendment = "/A" in form`. `filings` gains `filing_number` (additive column).
- **R2.** Aux payload support: enumerate `submissions["filings"]["files"]`, fetch `submissions/<files[i].name>` from `data.sec.gov`, parse identically, union with `recent` — **full available history** (ruling D7).
- **R3.** Refresh triggers use corrected parse; watched forms matched by **base form** (strip `/A`) against configurable set `{10-K, 10-Q}`. Amendment-only filings trigger refresh.
- **R4.** Ingestion inserts union of `recent` + aux filings for every company.
- **R5.** Backfill populates `filings` for the universe (all aux files); coverage report vs distinct fact accessions (denominator = distinct `accn` in `normalized_facts` ∪ `raw_facts`) with enumerated expected-unmatched classes; incomplete coverage reported explicitly.
- **R6.** Amendment provenance reporting counts fact-level `form LIKE '%/A'` directly, never solely via `filings` join.
- **R7. Insert-if-absent only (review-2 C1).** T1 writes only rows whose `(cik, accession_number)` is absent. An existing accession with **conflicting** content → existing row preserved, discrepancy written to `filings_conflicts` (identity, old/new values, detected_at). **No existing registry row is overwritten during T1.** Any update reconciliation is a separate explicitly approved migration after T4a. (Replaces v2's log-then-replace — recording old values does not make replacement additive.)
- **R8.** T1 runs its own file backup + checksum and rollback procedure (retained).

### P5-T2 — Annual selection correctness (revised per review-2 C3)

- **R9. Selection classes.** Duration and instant facts are separate classes; instants never compete for duration-metric slots and vice versa.
- **R10. Annual-duration eligibility (both conditions required — no fp bypass).** A duration fact is annual-eligible iff:
  (a) `annual_min_days <= end_date - start_date <= annual_max_days` (config; defaults 300/380 — covers 53-week years), **and**
  (b) `end_date` equals the issuer's **authoritative FY end** for that `fy` (R11). Facts failing (b) are `transition_or_stub`-logged and excluded; `fp=="FY"` alone is **not** sufficient.
- **R11. Authoritative period resolution (review-2 C3; tightened per review-3 C1).** Per `(cik, fy)`: the authoritative FY end = the **modal `end_date`** computed over the issuer's `fp="FY"` facts that satisfy the R10(a) duration window, **with the following population and tie rules**:
  - **Eligible population:** all deduplicated (R31 identity) duration facts for the CIK with `fp="FY"` and R10(a) duration — pooled across concepts/metrics and accessions, because the FY end is an issuer-period property, not a per-metric one. Dimensional/segment facts (non-default dimensional context) are **excluded** from the population; duplicate contexts collapse to one vote per distinct fact identity.
  - **Tie handling:** if two `end_date`s tie for the mode, prefer the date that matches the base-form annual filing's `filings.report_date`; if the tie is unresolved (no report_date match), prefer the **latest** `end_date` deterministically and record `fy_end_tie=true` on the resolution evidence.
  - **Modal-vs-report_date conflict:** when the modal `end_date` disagrees with `filings.report_date` for the base-form annual filing, the **filing's `report_date` wins** (the issuer-declared period end outranks fact-derived mode); the disagreement is logged with both values + evidence. If `report_date` is unavailable and no unambiguous mode exists → the fy group is classified `ambiguous_period`, excluded from canonical output, and reported.
  - **Evidence preservation:** the resolution record `(cik, fy, population_count, modal_end, report_date, rule_applied, fact_identity_sample)` is persisted per `(cik,fy)` so the authoritative end is auditable and reproducible.
  - The **canonical annual window** = `(fy_start = prior_year_end+1d or modal start, fy_end = authoritative end)`. If multiple eligible `(start,end)` windows survive for one `(cik,ticker,metric,fy)`: only the window whose `end_date` = authoritative FY end is canonical; other windows remain available for comparative/diagnostic use but never compete for the canonical FY metric. Two eligible same-end different-start facts: **longer duration preferred**; then ordering rule R12. If the authoritative end cannot be established → `ambiguous_period` as above.
- **R12. Ordering + chronology labels.** Winner within the canonical window = latest `filed`; same-`filed` → `acceptance_datetime` (from `filings`); absent → `accession_number` with `ordering_fallback='accession'` recorded on the provenance row — labelled ordering fallback, not claimed chronology.
- **R13.** Instant class: grouped by `(cik,ticker,metric_name,fy,instant_date)`; same winner rules. Value + provenance (`source_accn`, `source_form`, `source_filing_date`, `fp`, `ordering_fallback`) from the same winning row (DEC-009 invariant).

### P5-T3 — period_end provenance

- **R14.** `fundamental_metrics.period_end` = winning fact's `end_date`/`instant_date` via the winning-row mechanism; `available_date` stays company-level (semantics documented). **Derived ratios**: `period_end` = the common reporting period end of their material inputs — concretely `max(component end_date)` across the inputs that share the metric's period; mixed-period inputs set `period_end` to the latest component end and are flagged.
- **R15.** TTM rows: `period_end` = max component `end_date`; `available_date` = company-level stamp.
- **R16. Repair identity (dedupe-aware, review-2 C2).** Repair joins stored metrics back to facts on the **complete fact identity** `(cik, accn, metric_name, fy, concept, unit, start_date, end_date/instant_date, value)` evaluated over `SELECT DISTINCT` — exact duplicates collapse to one match, so repair is correct **before** T5 dedupe. Rows matching ≠1 distinct identity stay unrepaired and are individually reported.

### P5-T4 — Snapshot protection, run versioning, migration safety

**T4a — protection floor:**
- **R17.** No age-based deletion of `fundamental_metrics`/`ranking_results`/`historical_scores` in the normal pipeline path; fact deletion likewise removed from the automatic path — retained runs keep the fact history needed to reproduce them.
- **R18.** Intentional deletion only via explicit operator command: displays affected runs + dependent facts, recorded confirmation, reproducibility check, deletion log — covering fact deletion. **Until run manifests/dependency records exist, deletion of any fact needed by legacy outputs is prohibited** (review-2 cleanup).
- **R19.** Root-cause and document why production retains >7 days of `analysis_date`s despite the prune code.
- **R20. Rerun semantics — MULTI-RUN (D1).** A rerun for existing `(analysis_date, methodology_version)` creates a new run; prior run marked `superseded` but stored and queryable; `--recompute` is an operator acknowledgement, not deletion permission; failed run recorded, never published.
- **R21. Operational freeze.** No concurrent pipeline/ranking/housekeeping mutations during migration windows (exclusive single-writer lock).

**T4b — run lifecycle + versioning:**
- **R22. `runs` table** (lifecycle set corrected per review-2 C4): `status ∈ {running, completed, failed, superseded, legacy_unverified}`; `run_id` uuid, `analysis_date`, `methodology_version`, `started_at`, `completed_at`, `supersedes_run_id`, `error_summary`, `git_commit`, `config_hash`, `xbrl_mapping_hash`, `universe_hash`, `reference_distribution_hash`, `fact_manifest_hash`, `source`.
- **R23. Lifecycle transitions.** `running → completed` only after all required outputs + manifests pass validation; `running → failed` on error (`error_summary`); `completed → superseded` only when the replacement run itself passed publication validation, in one atomic operation; `legacy_unverified` is terminal. Default readers select only `status='completed'`; superseded/legacy retrievable explicitly; superseding never mutates the old run's stored outputs or manifests.
- **R24.** `run_id` added to `fundamental_metrics`, `ranking_results`, `historical_scores`; legacy rows → synthesized run with `status='legacy_unverified'` — never presented as reproducible.
- **R25.** `run_universe(run_id, ticker)`; `run_reference(run_id, factor, lower, upper, reference_blob)`.
- **R26. `run_manifest` + canonical digest (review-2 C5; tightened per review-3 C2).** Manifest contents: run_id, fact-set digest, fact count, selected fact **identity-key list** (or its content-addressed storage key when too large for a row), code/parser version, config/mapping hashes. Digest = sha256 over the canonically serialized, sorted list of per-fact `identity_key + content_hash`. **Every material input must be identified by an immutable or recoverable version** — a hash alone is insufficient: for each input class the manifest records where the input is recoverable (raw_artifacts key for source payloads; immutable table/coordinate for facts, universe, reference distribution, governance map version, scoring config version, code `git_commit`). An input that cannot be recovered from its manifest entry makes the run `non_reproducible`-labelled, not `pit_strict`-reproducible. The reconstruction test rebuilds the digest by re-executing the run's recorded input query and compares (AC22).
- **R27.** Run-comparison command: two `run_id`s same `analysis_date` → diff report.

**Migration safety contract (applies to T3/T4/T5 mutations):**
- **R28.** Precondition: backup + sha256; **restore verified on a scratch file before destructive migration**.
- **R29.** Staging tables for large operations; postconditions (row-count reconciliation, spot-checks) validated **before** swap; pre-swap failure leaves originals untouched.
- **R30.** Restartable: interrupted migration resumes without deleting/corrupting preserved data; original rows preserved in the evidence artifact until validation passes.

### P5-T5 — Idempotent ingestion + dedupe

- **R31. Identity (D2 — value excluded):** `(cik, taxonomy_or_concept, unit, accn, start_date, end_date, instant_date, fy, fp, form, filed, frame)`; normalized maps `metric_name+concept` onto the concept slot with documented precedence; content hash covers `value` + scale/decimals.
- **R32. Conflicts.** Same identity+content → 0 rows; same identity + different content → `fact_conflicts` record + quarantine — never silent overwrite/discard, never silently altering historical rankings.
- **R33.** Null handling, decimal/unit normalization, taxonomy/concept precedence documented.
- **R34.** Transactional per-company-batch writes; interrupted+retried converges; deterministic ORDER BY at every load.
- **R35.** Dedupe migration per R28–R30; before/after counts reported.

### P5-T6 — PIT universe + score-type separation

- **R36. Bitemporal membership.** `company_membership(ticker, valid_from, valid_to NULL, recorded_at, confidence ∈ {verified, reconstructed, unknown}, source)`. Re-entry → new interval; removal closes `valid_to`. Overlapping intervals for the same ticker resolve deterministically by confidence precedence `verified > reconstructed > unknown`, then latest `valid_from`.
- **R37. Backfill (D3):** preference order — (1) historical universe config snapshots, (2) git history, (3) recorded change logs, (4) earliest fact `filed` as weak proxy only (confidence ≤ `reconstructed`). Never presented as verified entry.
- **R38.** PIT resolution: `valid_from <= T < COALESCE(valid_to,∞)` AND `recorded_at <= T`; unverified-membership outputs labelled `reconstructed`.
- **R39. `pit_strict` five conditions:** facts ≤ T; membership valid+known ≤ T; metadata ≤ T; applicable governance mapping + methodology version + scoring configuration each **effective AND knowable ≤ T** (R40a); reference distribution without future information.
- **R40. pit_strict reference construction (review-2 C5 — now defined):** **as-of cross-sectional** — the reference distribution is computed at each historical date T over the T-eligible universe using only facts available ≤ T (the same construction `score_universe` uses on its as-of input). No rolling window, no imported current distribution. Governance mappings must be effective- AND knowledge-valid ≤ T, else the output is labelled `reconstructed`.
- **R40a. Methodology/config time-validity (review-3 C3).** A `pit_strict` run at T requires the methodology version and scoring configuration to have been **effective** (applicable to that period) **and knowable** (created/recorded ≤ T — no retroactive definitions) at T. The applicable version must be recoverable from the run manifest (config/mapping hashes resolving to immutable artifacts or recorded versions). For the milestone's stored historical reruns, `methodology_version` is treated as a single fixed version covering the period — this is declared an **explicit limitation** recorded in the evidence pack, not implied PIT correctness; any future methodology/config change must record `effective_from`/`recorded_at` so the pit_strict test can enforce these bounds (AC16).
- **R41.** `score_type ∈ {pit_strict, comparability}` on historical-score outputs; per-run reference persistence; exports label the type. `methodology_version` continuity does not imply score-type equivalence.

### P5-T7 — Amendment semantics + provenance depth

- **R42. Fact status model:** `fact_status ∈ {reported, restated, withdrawn, superseded, unknown}`; `withdrawn` preserved but excluded from winner selection; `restated`/`superseded` per latest-filed rules; `unknown` logged.
- **R43. Amendment links (D4):** candidate links same-cik + same `report_date` + same base form + later filing; each stores `confidence` + `rationale`; multiple candidates preserved; ambiguous link → no destructive replacement; evidence, not proof.
- **R44. Scope classification descriptive-only:** `amendment_scope ∈ {partial, full_restatement, unknown}` (concept-coverage heuristic, threshold in config) — never drives deletion/replacement.
- **R45. Withdrawn semantics:** omission alone ≠ withdrawal. `withdrawn` requires recorded explicit evidence + reason (e.g., adjudication entry or a demonstrably complete restatement context); otherwise the omitted fact stays `unknown`-flagged and remains selectable. Evidence and reason persisted on the status record.
- **R46.** `company_metadata_history(ticker, field, value, valid_from, recorded_at)` for `sic` minimum; historical reruns resolve effective+knowledge time or are labelled reconstructions. Governance mapping effective+knowledge-valid ≤ T for `pit_strict` (R40).
- **R47.** `metric_components` side table `(run_id, cik, metric_name, fy, component_accn, component_filed, component_end, component_value)`; TTM and derived-ratio inputs persisted.
- **R48.** Shares: reconcile `sec_shares_facts` coverage vs existing normalized shares **before** switching canonical source (gaps documented, not assumed complete); `normalize_shares_outstanding_db` reads `sec_shares_facts`, deletes scoped per-cik.
- **R49. Raw artifacts (D6 — write-once enforced).** `raw_artifacts(artifact_id, cik, endpoint, retrieved_at, sec_context, sha256, storage_key, parser_version)`; refresh creates a new version; **uniqueness enforced so an existing content-addressed artifact cannot be overwritten** (test: attempted rewrite of existing storage key fails/no-ops with the original intact); R2 versioning is additive protection only; runs reference artifacts via `run_manifest`.

### P5-GATE — Verification

- **R50.** Issue-§13 16-scenario matrix + reviewer groups: migration recovery (backup/restore, interrupted staging/swap, rerun-after-success, row reconciliation, no loss); run integrity (failed≠published, concurrent same-date no corruption, supersede preserves outputs, legacy not misrepresented); fact conflicts (identical→0, changed→conflict record, no silent ranking alteration); PIT invariance (future filing/company/SIC/map/reference → strict-PIT unchanged); amendment semantics (partial preserves, restatement tested rules, withdrawn distinct, ambiguous link non-destructive); **reproducibility test rebuilding a completed run from its recorded manifest inputs** (R26).
- **R51.** Evidence pack incl. unresolved exceptions + remaining limitations.

## Explicit non-changes (scope firewall)

- `methodology_version` unchanged (P2.0 live; continuity ≠ score-type equivalence).
- No `ranking.yaml` weights/thresholds/factor-set/composite changes.
- No P3.x package changes beyond R46/R48 touchpoints.
- `sec_shares_facts` immutability unchanged.
- No R2 push; schema changes limited to listed tables; `statarb/` out of scope.
- Comparability scoring retained alongside `pit_strict`.
- **Implementation restriction (binding):** no production fact-table rewrite/dedupe/repair/deletion under an unapproved spec; T1 strictly additive (R7) with own backup/rollback (R8).

## Acceptance criteria (sequential — 25 ACs)

- **AC1.** Real SEC submissions fixture (`filings.recent` + `filings.files` aux) parsed deterministically; separate integration smoke test confirms AAPL live parse count.
- **AC2.** Registry backfilled full history; coverage vs distinct fact accessions reconciled with documented expected-unmatched classes; incomplete coverage reported explicitly.
- **AC3.** Amendment-only filing triggers companyfacts refresh against an existing cache watermark.
- **AC4.** Fact-level `/A` amendment counting correct with empty/incomplete registry.
- **AC5.** ADTN-style fixture: annual FY2024 revenue = $922.72M post-amendment; Q4 fact excluded from annual, usable in quarterly/TTM; instant-fact cases verified separately; ambiguous-period groups classified and reported, never silently chosen.
- **AC6.** Same-filed-date determinism (acceptance_datetime → labelled accession fallback); shuffle/re-ingest invariance; fallback-labelled results distinguishable from chronological ordering.
- **AC7.** Impact scan: affected `(ticker,metric,fy)` count + ranking-input impact.
- **AC8.** `period_end` = reporting-period end (annual, TTM, derived-ratio common-period rules); repair via complete fact identity; ambiguous → unrepaired + reported; full-table validation.
- **AC9.** `pipeline` run deletes no retained outputs or reproduction-required facts; row-level preservation test; non-deletion root cause documented.
- **AC10.** Intentional deletion requires operator flow (display, confirmation, reproducibility check, log) incl. facts; pre-manifest prohibition on legacy-needed fact deletion tested.
- **AC11.** Run lifecycle incl. `legacy_unverified`; publication-after-validation; same-date runs coexist/comparable; atomic supersede preserves prior outputs; run→manifest traceability.
- **AC12.** TTM + derived metrics expose complete component accession/filed provenance.
- **AC13.** Identical-payload re-ingestion → 0 rows; changed-content → conflict record; interrupted+retried converges; dedupe migration staged/validated/restartable with before/after counts.
- **AC14.** Shuffled input → identical values AND provenance.
- **AC15.** PIT universe uses valid+known membership ≤ T; later additions don't alter earlier universes; add/remove/re-entry + confidence-precedence covered; unverified labelled `reconstructed`.
- **AC16.** Strict-PIT invariance independently proven for future facts, companies, SIC change, governance-map change, future reference observations, **and a future configuration/methodology change** (a config/methodology version created after T must not alter the pit_strict result at T — R40a); pit_strict reference built per R40.
- **AC17.** Partial amendment preserves unaffected facts+provenance; full restatement follows independently testable selection/status rules; `withdrawn` distinct from never-reported, excluded from selection, evidence+reason recorded; ambiguous link → no destructive replacement.
- **AC18.** Amendment links carry confidence+rationale; multiple candidates preserved.
- **AC19.** Current SIC/metadata changes don't alter strict-PIT results under effective- AND knowledge-time resolution; governance-map version per run.
- **AC20.** Raw-cache replacement doesn't remove historical shares facts; shares normalization reads `sec_shares_facts`; coverage reconciliation documented before switch.
- **AC21.** Content-addressed raw artifacts are write-once; overwrite attempt preserves original (test).
- **AC22. Reproducibility test (review-3 C2).** An independent rebuild using only the recorded run-manifest inputs must reproduce the completed run, comparing at minimum: selected fact identities + content hashes; universe membership + score type; reference distribution + applicable config/mapping versions; per-ticker factor values, composite scores, and final ranks; and the relevant provenance fields (`source_accn`, `source_filing_date`, `period_end`, `ordering_fallback`). **Exact equality required on deterministic fields** (identities, hashes, membership, ranks, provenance strings); per-ticker factor values/scores compared with an explicit documented float tolerance (default rel-tol 1e-9). **Any mismatch fails the test** — no warning-only outcome. Manifest entries must resolve to recoverable inputs (R26); an unrecoverable input fails the test.
- **AC23.** Full baseline executed chunked — `sum(chunks)==collected==all PASS`; executed counts reported; new task tests green.
- **AC24.** Evidence pack incl. unresolved exceptions/limitations delivered.
- **AC25.** Issue #1 Definition-of-done items 1–7 demonstrated → issue ready to close.

## Review-2 resolutions (changelog)

| Finding | Change |
|---|---|
| C1 T1 not additive | R7 → insert-if-absent + `filings_conflicts` audit table; updates deferred to post-T4a approved migration |
| C2 repair-vs-dedupe ordering | R16 → match on `SELECT DISTINCT` complete identity (exact dupes collapse; true ambiguity still detected); dependency table notes no T5 prerequisite |
| C3 annual-window ambiguity | R10 (fp alone insufficient; alignment required) + R11 (authoritative FY-end via modal end_date + report_date cross-check; canonical window; multi-window/same-end-different-start rules; `ambiguous_period` classification) |
| C4 lifecycle inconsistency | R22 adds `legacy_unverified` to enum; R23 defines transitions + atomic supersede |
| C5 pit_strict undefined | R40 defines as-of cross-sectional reference; governance effective+knowledge validity; R26 manifest contents + digest procedure + rebuild test (AC22) |
| Cleanup: AC count | Recounted → 25 ACs, changelog matches |
| Cleanup: R36 overlap precedence | confidence `verified > reconstructed > unknown`, then latest valid_from |
| Cleanup: derived period_end | R14 common-reporting-period rule + flagging |
| Cleanup: withdrawn evidence | R45 explicit evidence+reason required; recorded |
| Cleanup: R49 write-once | Uniqueness enforced + overwrite-preservation test (AC21) |
| Cleanup: AC17 selection rules | Restated/withdrawn/reported selection semantics made independently testable |
| Cleanup: R48 shares | Coverage reconciliation required before canonical-source switch |
| Cleanup: R18 legacy facts | Pre-manifest deletion prohibition |
| Dependency table | Added (task → prerequisite mapping) |

## Review-3 resolutions (changelog)

Verdict: **APPROVE WITH REQUIRED CLEANUPS** (artifact: `docs/tasks/P5_sec_pit_integrity_remediation_review3.md`).

| Finding | Change |
|---|---|
| C1 R11 FY-end population/ties | R11 expanded: eligible population defined (fp="FY" R10(a)-duration facts, deduped identity, dimensional contexts excluded); deterministic tie rules (report_date match → latest end_date, `fy_end_tie` flag); report_date **wins** over modal end on conflict; `ambiguous_period` if no reliable end; per-(cik,fy) resolution evidence persisted |
| C2 AC22 rebuild-comparison | R26: manifest must identify immutable/recoverable versions of every material input (hash alone insufficient; unrecoverable input → `non_reproducible` label). AC22: independent rebuild compares fact identities+hashes, universe+score type, reference+config/mapping versions, per-ticker factors/scores/ranks, provenance fields; exact equality on deterministic fields, documented float tolerance (1e-9) on values; mismatch fails the test |
| C3 methodology/config PIT | R39 fifth condition tightened (methodology + scoring config effective AND knowable ≤ T); new R40a defines effective/knowledge-time requirements + manifest recoverability; fixed-methodology declared explicit limitation; AC16 extended with future config/methodology-change invariance test |

## Implementation notes / Expected output

- Per-task report chain `docs/Devin_YYYYMMDD_P5_<task>_implementation.md` + final gate report; every AC verbatim with evidence.
- DB backup + restore verification before first mutating task; checksum recorded.
- Chunked tests (A/B/C) executed counts; no DB queries during `rank`.
- Commit per logical unit; no push; state files synced at acceptance; EVENTS.log per task.
