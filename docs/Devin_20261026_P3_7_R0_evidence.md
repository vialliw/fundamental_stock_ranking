# P3.7 R0 Evidence — Consolidated Classification Adoption (`P2.0`)

**Date:** 2026-10-26
**Spec:** `docs/tasks/P3.7_consolidated_classification_adoption.md` v5 APPROVED
**Purpose:** empirical verification of every seam before implementation.

## R0.1 Consolidated feed facts (verified)

`company_metadata` via flight `grpc://localhost:8815`:

- Schema: `ticker, company_name, sector, industry, quote_type` — 5
  columns, **no raw per-source fields** (raw Finviz/Yahoo values not
  exposed by the feed).
- `quote_type='EQUITY'`: **1,118 rows, 100% sector+industry** coverage.
- Canonical sector vocabulary: 12 values — **contains BOTH `Financial`
  AND `Financial Services`** (Finviz vs Yahoo alias split; R1 alias
  map required). Industries: 134 values.
- Upstream consolidation contract (verified in
  `stock-ingestion` repo): yfinance base + Finviz overrides via the
  `metadata_load` `overrides` channel with **merge semantics —
  overrides win** (SEC-T3; `finviz_classification_update` skill;
  165 overrides applied).
- Raw Finviz source recoverable:
  `C:\Intel\parquet\finviz_sector_industry_20261025.csv`
  (`ticker,company,sector,industry,country`; 1,118 rows).
- **Canonical ≡ Finviz CSV on all 1,114 finviz-classified tickers
  (0 sector + 0 industry diffs)** — Finviz wins everywhere it
  classifies; the remaining 4 EQUITY rows carry Yahoo values
  (Finviz-unclassified).

## R0.2 Universe coverage under consolidated basis

- Latest evaluated snapshot (2026-10-20): 1,125 tickers.
- Consolidated-metadata coverage: **1,108/1,125 = 98.5%**.
- 17 misses: commodity ETFs (`DBC, SLV, USO, UNG, CORN, WEAT, SOYB,
  CANE, DBB, PLTM`) + equities/edge (`TWO, NCSM, GIS, WBS, CRNX,
  AVB, HLX`) — categorized, not silently dropped.

## R0.3 Production-eligibility status

- The 2026-10-25 `classification_observations` batch (P3.6) carries
  only canonical Yahoo values — **PROVENANCE_UNAVAILABLE** under v5
  R2b → **not production-eligible**; it does NOT establish the P2.0
  epoch (consistent with spec semantics).
- Production eligibility requires: raw_finviz_* (CSV-recoverable)
  + raw_yahoo_* (re-fetchable for overridden fields at import) +
  canonical + per-dimension winner + deterministic precedence —
  pending the reviewer's eligibility-consult ruling.

## R0.4 Code seams (verified)

- `metrics.py:630-667`: labels resolved via `classify(sic,
  as_of=analysis_date)` — the merge imports `sic` + names only;
  labels derive from the SIC resolver (P1.0 path). P2.0 requires
  version-dispatched resolution at this seam.
- `companies`: timeless cache — updated by P3.6 `reclassify`; a P2.0
  migration must not let it feed consolidated labels into P1.0
  resolution (version dispatch pins this).
- Write-path hazards (P3.5 R0, still open): `scorer.py:432` deletes
  `ranking_results` by `analysis_date` only; `duckdb.py:843` deletes
  `historical_scores` by `snapshot_date` only — v5 R8 requires
  `methodology_version` in every DELETE/upsert predicate.
- `historical_scores` keyed by (ticker, snapshot_date,
  methodology_version) — additive P2.0 rows coexist by key.
- `methodology_version` flows: `add_momentum` filters
  `historical_scores` by version; `rank` writes rows with the
  active version.

## R0.5 Historical feasibility (expected zero)

- First stored observation batch: 2026-10-25 (P3.6) — ineligible.
- Even if an eligible batch lands on 2026-10-26+, **no
  consolidated observation exists before that date** → zero
  reconstructable P2.0 history at existing anchors (2026-08-23,
  08-24, 08-29, 10-20). All momentum/trend surfaces under P2.0
  = authorized cold-start (spec R5 option b), anchors accrete
  forward only.

## R0.6 Benchmark-impact preview (challenger, 2026-10-25)

Yahoo-industry-as-benchmark vs SIC peer_group (latest snapshot):
- `valuation_score`: **588/1,125 (52.3%) vs 332 (29.5%)**
- corr on 279 shared scored names: **0.895**
- NO_GROUP: 581 → ~17 (consolidated basis)
- 134 industries vs 38 peer_groups → more small groups (n<5
  reliability pressure — measured in the R4 study).

## Open item for the reviewer

Eligibility-consult sent: does the documented upstream contract
(yfinance base + governed Finviz-wins override channel + recoverable
quarterly raw Finviz CSVs + re-fetchable raw Yahoo) satisfy R2b
path-(b)? Binding ruling pending.

## R0.7 Eligibility ruling (2026-10-26) — R2b path (b) PASSES

Reviewer ruling: the documented upstream contract (yfinance base +
governed Finviz-wins override channel + recoverable quarterly raw
Finviz CSV + re-fetchable raw Yahoo) satisfies R2b path-(b),
provided each production-eligible observation freezes:

- ticker, provider_symbol, observed_at, immutable batch_id,
  source/reconciliation identifiers (incl. Finviz CSV date/file);
- per dimension: raw_finviz_*, raw_yahoo_*, canonical_*,
  winning_source, conflict_disposition, plus the deterministic
  reconciliation result proving canonical follows the frozen
  precedence/alias rules.
- Binding: never infer FINVIZ_WIN from canonical≠finviz alone —
  normalized canonical must reconcile to the normalized Finviz
  value for finviz-classified fields, else CONFLICT_UNRESOLVED
  (not eligible).
- Binding: a fresh yf.info re-fetch cannot backdate eligibility to
  2026-10-25 — it freezes as the Yahoo input of a NEW reconciliation
  observation at fetch time; the P2.0 epoch = first reconciled
  eligible observation.

**Consequence:** the import performs a fresh reconciliation —
raw_finviz from the latest CSV, raw_yahoo from a fresh yf.info
fetch per ticker, canonical from company_metadata, per-dimension
winner computed — producing the first production-eligible
observation batch (epoch = its fetch date).
