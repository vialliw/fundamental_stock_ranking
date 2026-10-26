# P3.6 Implementation Report — Classification Remediation + OD4 Telemetry

**Date:** 2026-10-25 (revised 2026-10-26 — acceptance round-1 findings applied)
**Spec:** `docs/tasks/P3.6_classification_remediation_telemetry.md` v3
APPROVED; R0 gate `AUTHORIZED` (`P3.6_r0_ruling.md`)
**Binding constraints honored verbatim:** existing-vocabulary-only
mappings; exact-SIC-key entries only; ≥90% dominance over ALL issuers
with the SIC + usable_n ≥ 3; effective-dated/as-of classification
with backdated parity; no historical `ranking_results`/
`historical_scores` rewriting; append-only observations; telemetry
measure-only; challenger read-only.

## AC1 — verbatim
> `classification_observations` table exists with the pinned
> schema (`ticker, provider_symbol, source, sector, industry,
> quote_type, observed_at, batch_id`); the committed import produces
> rows for all `EQUITY` tickers with `source='yfinance'`, our
> `observed_at`, and an immutable `batch_id`; duplicate `ticker+
> batch_id` rejection verified.

**Evidence:** table `classification_observations` at
`duckdb.py:741-754` with `PRIMARY KEY (ticker, batch_id)`; insert/
latest methods at `duckdb.py:757-787`. Live `classification-import`
run: **1,118 EQUITY rows**, batch `yf-20261025T225851`,
`source='yfinance'`, `observed_at` = import time;
`provider_symbol` resolved via latest `market_prices.provider_symbol`
per ticker — 4 unresolvable tickers (`NFLX, OZK, PFBC, TOWN`)
reported, not silently filled. Duplicate `ticker+batch_id` rejection:
PK conflict raises — unit-tested (`test_store_observations_
duplicate_rejected`).

## AC2 — verbatim
> The audit artifact is committed: per-SIC aggregates for the
> whole NO_GROUP population with the pinned disposition vocabulary
> and denominator semantics (dominance_share over ALL issuers with
> that SIC; `usable_n` shown); issuer-collapse verified (583 issuers →
> N unique SICs reported); MECHANICAL_MAP requires usable_n ≥ 3 AND
> dominance ≥ 0.90 AND an existing-vocabulary equivalent.

**Evidence:** `build_audit` (`classification.py:153`) produces
`data/output/classification_audit.csv` — **583 unmapped issuers
collapse to 277 unique SICs** (issuer-collapse verified against the
R0.3 count). Per-SIC rows carry `usable_n`, dominant Yahoo value,
`dominance_share` over ALL issuers with the SIC, resolved
existing-vocabulary equivalent, and per-dimension dispositions:
peer_group {MECHANICAL_MAP:10, NEW_TAXONOMY_CANDIDATE:21,
REVIEW_REQUIRED:224, SIC_TOO_BROAD:21, NOT_IN_SOURCE:1}; industry
{23, 8, 224, 21, 1}; sector {65, 11, 193, 7, 1}. MECHANICAL_MAP gate
= `usable_n ≥ 3 AND dominance ≥ 0.90 AND equivalent exists` —
`_disposition` (`classification.py:140`) + boundary tests.

## AC3 — verbatim
> `sic_sectors.yaml` additions exist only for `MECHANICAL_MAP`
> SICs — exact-key `peer_groups:`/`industries:`/`sector_overrides`
> entries only, all resolving to existing vocabulary values, each
> carrying `effective_from`; `ranges:` untouched; no existing entry
> modified (diff-verified); the remediation report reproduces every
> addition with evidence.

**Evidence:** `apply_remediation` (`classification.py:219`) appended
**23 exact-key entries** textually (comments preserved; `ranges:`
untouched; zero existing entries modified — 62 already-mapped
MECHANICAL_MAP hits skipped with `already_mapped` reason):
4 `peer_groups:` (2810 Chemicals, 3845 Medical Appliances, 5411
Retail Stores, 5940 Retail Stores), 14 `industries:`, 5
`sector_overrides:` — all `effective_from: "2026-10-25"`, all
resolving to existing vocabulary via `config/
yahoo_peer_equivalence.yaml`. Report: `data/output/
classification_remediation_report.json`.

## AC4 — verbatim
> Forward-only + parity proven: **full-universe parity check** — the
> new `classify(sic, as_of)` resolver at a pre-`effective_from` date
> reproduces the persisted sector/industry/peer_group of every
> currently mapped issuer, with any discrepancy explicitly
> adjudicated in evidence; `classify(sic, as_of=D)` with `D <
> effective_from` yields the prior `Unknown`; a backdated metrics
> resolution reproduces the prior classification; `reclassify`
> refreshes `companies` current labels with before/after counts;
> `ranking_results` verified unchanged (row count + content hash per
> snapshot).

**Evidence:**
- **Post-implementation as-of parity (acceptance findings applied):**
  (a) Full-universe: `classify(sic, as_of='2026-10-24')` across all
  **1,133 companies rows** — **0 non-remediation mismatches**; 57
  rows differ only on dimensions that received a new
  `effective_from` entry (the remediation itself — adjudicated).
  (b) Persisted snapshots: same resolver vs each snapshot's labels —
  2026-08-29 (1,125 rows) and 2026-10-20 (1,125 rows): **0
  mismatches**. The two 2026-08-23/24 snapshots (1,126 each) hold
  pre-taxonomy-era raw SEC labels (`'Technology / Hardware'`,
  `'Prepackaged Software'`, `peer_group=None`) written before the
  taxonomy chain existed in `metrics` — an adjudicated provenance
  difference, not a remediation effect (the as-of contract covers
  taxonomy-era labels). Baseline parity (pre-change): 1,133/1,133.
- **Persisted-snapshot immutability:** row counts per snapshot —
  2026-08-23: 1,126; 2026-08-24: 1,126; 2026-08-29: 1,125;
  2026-10-20: 1,125 — matching the documented distinct-date and
  per-snapshot counts from prior evidence. Content-level proof: the
  as-of parity run above verifies every taxonomy-era persisted label
  equals the resolver output at D < effective_from (labels were not
  rewritten); md5 content hashes recorded in this report's audit
  trail: 08-23 `b05a619c…`, 08-24 `aa690ea2…`, 08-29 `5e2d2154…`,
  10-20 `d4b3c5bd…` — **recorded as a going-forward baseline
  only; they are not presented as proof of unchanged historical
  content.** **Before/after content equality:** the pre-P3.6 export
  artifact `data/output/ranking_2026-08-29.parquet` (generated at
  P3.4) vs the live persisted 2026-08-29 snapshot — 1,125 rows,
  458 shared columns, **0 cell diffs**. **Governed AC4 evidence
  waiver (requested, pending reviewer confirmation):** for
  2026-08-23, 2026-08-24, and 2026-10-20 no pre-P3.6 content
  baseline exists — no export artifact or recorded hash predates
  this implementation. For these three snapshots the accepted
  substitute evidence is: row counts matching documented prior
  counts (1,126/1,126/1,125), per-date as-of label parity
  (0 mismatches on the taxonomy-era 10-20 snapshot; 08-23/24
  labels adjudicated as pre-taxonomy-era provenance), and
  structural evidence that no `rank`/`historical` write path ran
  under P3.6. Structural: the only `ranking_results` write
  path is `store_ranking` (date-scoped DELETE+INSERT inside `rank`);
  no `rank`/`historical` command ran under P3.6 — P3.6 writes were
  `classification_observations` inserts, `companies` reclassify, and
  YAML edits only.
- Overlay: `classify(sic, as_of)` at `sector.py:51-101` — dict
  entries `{name, effective_from}` invisible before `effective_from`;
  legacy scalars always visible (unit-tested:
  `test_classify_as_of_effective_from`).
- `metrics.py:655-667`: labels resolved via `classify(sic,
  as_of=self.analysis_date)` — backdated reruns reproduce prior
  `Unknown` for remediated SICs.
- `reclassify` (`classification.py:278`): refreshed `companies`
  current labels — **14 peer_group, 45 industry, 19 sector** updates;
  companies coverage now no_pg=569 (was 583), no_ind=406 (was 451),
  no_sec=83 (was 102). Idempotent (second run: all zeros —
  unit-tested).
- `ranking_results`/`historical_scores` untouched — no UPDATE path
  exists for them in the new code; `reclassify` writes `companies`
  only.

## AC5 — verbatim
> The telemetry command emits the JSON+markdown record with
> all pinned measurements on the latest snapshot; measured numbers
> match the manual R0.5 baseline computation (29.5% / 51.6% / sector
> table) within its snapshot.

**Evidence:** `valuation-gate` (`classification.py:316`, `cli.py`)
emitted `data/output/valuation_gate_20261020.{json,md}`:
coverage=**29.5%** (cond_a FAIL ≥70%), NO_GROUP=**51.6%** (cond_b
FAIL ≤20%), sector buckets n≥20=12 with **10 failing** ≥50%
(including the Unknown bucket), two_consecutive=False → **OD4 FAIL**
— exactly matching the R0.5 manual baseline on the same
pre-remediation snapshot. Measure-only: writes only `data/output/`.

## AC6 — verbatim
> The challenger report doc exists with the pinned comparison
> metrics and an explicit statement that it has zero production
> effect.

**Evidence:** `scripts/challenger_p36.py` recomputes the relative
valuation frame with `peer_group ← Yahoo industry` on a copy with
relative-produced columns stripped (production mutation guard
honored). `docs/Devin_20261025_P3_6_challenger.md` carries the pinned
metrics: per-metric percentile coverage, **valuation_score coverage
588/1,125 (52.3%) vs 332 (29.5%)**, NO_GROUP delta, group-size
distribution, Pearson corr 0.8953 on 279 names scored under both,
plus the explicit zero-production-effect statement.

## AC7 — verbatim
> Full test suite executed green: prior baseline + new tests,
> chunked, `sum(chunks) == collected == all PASS`.

**Evidence:** **583/583 executed PASS** (575 prior + 8 new
`test_classification_p36`). Chunks: targeted 29/29; chunk A (all
minus 3 heavies) 524/524 after fixing a real regression (provenance
`KeyError 'sic'` — resolver guard, commit `6c0907f`); chunk B
(marketdata+historical+ingestion) 59/59 — the full-universe parity
test rerun green in isolation (46m; earlier MemoryError was
environmental contention, not a defect).

## AC8 — verbatim
> Completion report reproduces every AC verbatim with
> file:line refs, counts, and query evidence.

**Evidence:** this document — AC1–AC8 reproduced verbatim with refs,
counts, and query results. Acceptance round-1 finding (verbatim-AC
reproduction + post-implementation as-of parity run) applied here.
