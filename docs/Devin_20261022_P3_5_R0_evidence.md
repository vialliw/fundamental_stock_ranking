# P3.5 R0 Evidence — Composite Integration (`methodology_version "P3.0"`)

**Date:** 2026-10-22
**Spec:** `docs/tasks/P3.5_composite_integration.md` v3 APPROVED
(external review closed round 3, `STATUS: APPROVED`)
**Gate ruling:** `docs/tasks/P3.5_composite_integration_gate_review1.md`
— CONDITIONAL-GO; implementation authorized only while OD4 (B5) passes.
**Method:** each R0 item verified empirically against code at the
pinned commit and the live DB (`data/fundamentals.duckdb`).

---

## R0.1 — Composite-dependency set — PASS (enumerated, verified)

From `src/stock_fundamental/ranking/scorer.py` `score_universe`:

**Consume `composite_score` (may change under P3.0):**

| Field | Site | Mechanism |
|-------|------|-----------|
| `composite_score` | scorer.py:314-318 | `Σ {g}_score·weight` |
| `rank` | scorer.py:319 | `rank(method="min", desc)` on composite |
| `fundamental_percentile` | scorer.py:324 | from `rank` |
| benchmark metadata on `fundamental_percentile` | scorer.py:327 | attached to percentile |
| `fundamental_bucket` | scorer.py:329 | thresholds on percentile |
| `confidence_adjusted_score` | scorer.py:342-349 | `composite × confidence_multiplier` |
| `confidence_adjusted_score_legacy` | scorer.py:338-340 | `composite × (0.5+0.5·dq/100)` |
| `quality_status` | scorer.py:136-138, 353-355 | thresholds on composite |
| `investment_status` | scorer.py:190-201, 360-363 | derived from `quality_status` + `risk_status` — **transitively composite-dependent** (verified, not assumed) |
| `{sector,industry,peer_group}_rank` | scorer.py:374, 382-384 | `composite_score.groupby(group).rank()` |
| `best_in_{col}` | scorer.py:380 | `_rank == 1` |

**Verified NOT composite-consuming (must be identical under P1.0/P3.0):**
the six `{g}_score` group scores and factor percentiles;
`risk_status`, `risk_score`, flag/reason columns (`flags.py:72-93`
consumes `data_quality_score`, `profitability_score`,
`cash_generation_score` — never composite); `data_quality_score`,
`data_completeness_score` (alias, scorer.py:350), `eligible`,
`confidence_multiplier` (dq-only, scorer.py:224-241);
`{col}_count`/`{col}_rank_n`/`{col}_rank_meaningful` (group sizes,
scorer.py:375-379); peer-metric columns; all valuation columns.
Momentum fields consume composite **via persisted history**
(momentum.py:47-49, 210-216) — covered by version isolation (R0.4).

## R0.2 — Valuation merge has no scoring dependency — PASS

`cli.py:101-182` `_valuation_merge` calls `compute_valuation(db,
analysis_date, ...)` (reads DB directly, PIT-anchored) then
`add_valuation(results, vdf)` (ticker join) then
`add_valuation_relatives(merged, ...)`. No input column produced by
`score_universe` is consumed — confirmed by signature inspection:
`compute_valuation` takes `(db, analysis_date, price_source, ...)`,
not the results frame. Running the merge against the metrics/ticker
frame **before** `score_universe` on the P3.0 path is mechanically
sound (spec R3).

## R0.3 — Historical rebuild + PIT valuation seam — PASS (with a
required-seam finding)

`reconstruct_historical_scores` (historical.py:66-86) replays scoring
per anchor date under `ranking_cfg.methodology_version` with frozen
reference distributions. **Finding:** its composite mirror at
historical.py:225-227 computes `Σ {g}_score·weight` directly — it does
**not** call `score_universe` and has no valuation path. Under P3.0
the additive term must therefore be added in *two* places: `scorer.py`
composite *and* the historical mirror, plus a PIT-correct
`valuation_score` source per anchor date (spec R4). This is a
spec-covered required seam, not a defect.

## R0.4 — Version-keyed momentum isolation — PASS

`add_momentum` filters `historical_scores` to
`methodology_version = ranking_cfg.methodology_version`
(momentum.py:147-152); empty filtered set → graceful
`INSUFFICIENT_HISTORY`/`NaN` (momentum.py:139-173, verified). P1.0
anchors are invisible to P3.0 by construction — the sequencing rule
(B6, rebuild P3.0 baseline before first P3.0 rank) is what prevents a
degenerate first snapshot.

## R0.5 — OD4 activation gate, current state — **FAILS (dormant)**

Measured on latest production snapshot `analysis_date=2026-10-20`
(read-only DuckDB, R7 pinned semantics — coverage pre-fill,
denominator = `valuation_evaluated=TRUE` rows):

| B5 condition | Required | Measured | Result |
|---|---|---|---|
| `valuation_score` non-NULL on evaluated rows, 2 consecutive production snapshots | ≥70% ×2 | **29.5%** (332/1,125) on the single latest snapshot | **FAIL** |
| NULL/`Unknown` `peer_group` share of evaluated | ≤20% | **51.6%** (581/1,125) | **FAIL** |
| Per-sector score coverage ≥50% where sector n≥20 (Unknown/NULL bucket included) | all pass | **10 of 12** qualifying buckets fail | **FAIL** |
| Two distinct consecutive production dates | required | only one post-P3.2 snapshot exists | not satisfiable today |

Per-sector detail (evaluated n, scored, coverage): Technology 203/83
41%; Financials 181/64 35%; Consumer Discretionary 155/24 15%;
**Unknown 102/5 5%**; Healthcare 94/37 39%; Industrials 77/21 27%;
Materials 76/4 5%; Real Estate 65/43 66%; Utilities 49/30 61%;
Energy 43/21 49%; Consumer Staples 32/0 0%; Services 31/0 0%.

Distinct `ranking_results.analysis_date` values: 2026-08-23,
2026-08-24, 2026-08-29, 2026-10-20 (only 2026-10-20 postdates the
P3.2/P3.3 valuation surface).

**Consequence: implementation is NOT authorized. P3.5 remains a
dormant contract; methodology stays `P1.0` + orthogonal valuation.
Re-evaluation on each new production snapshot.**

## R0.6 — Version coexistence mechanics — **schema-level PASS;
write-path coexistence NOT YET SAFE** (per reviewer correction)

The schema permits P1.0/P3.0 coexistence, but the date-only DELETE
paths in `ranking_results` (scorer.py:432) and `historical_scores`
(duckdb.py:842-845) would remove same-date rows from the other
methodology version — the R5 version-scoping fixes are required
before any future implementation authorization.

`store_ranking` persists `methodology_version` per row
(scorer.py:321); no unique constraint excludes same-date
multi-version rows — verified no PK/UNIQUE constraint on
`ranking_results` blocks coexistence. P3.0 snapshots are additive;
P1.0 rows never touched.

## R0.7 — Read/write path inventory vs R5 contract — FINDINGS
(required seams, all spec-covered)

Reads of `ranking_results` currently **unversioned** (resolve by date
only) — each must gain `methodology_version = <active>` under the R5
pinned contract:

| Site | Path | Today |
|---|---|---|
| `cli.py:328` | `screen` | `WHERE analysis_date = ?` |
| `cli.py:408` | `stock-profile` | `WHERE analysis_date = ? AND ticker = ?` |
| `export.py:127` + `:137-139` | export frame + `_max_analysis_date` | `WHERE analysis_date = ?`; `MAX(analysis_date)` unfiltered |
| `llm_pack.py:118` | LLM pack | `WHERE analysis_date = ?` |
| `validation/{benchmarks:127, classification:112, data_quality:42,326, provenance:125,279, securities:121,130}` | DQ/validation | date-keyed, unversioned |

Write paths — **two cross-version hazards found** (must be
`(date, methodology_version)`-scoped under coexistence):

| Site | Issue |
|---|---|
| `scorer.py:432` | `DELETE FROM ranking_results WHERE analysis_date = ?` — a same-date P3.0 re-rank would delete P1.0 rows |
| `duckdb.py:842-845` | `DELETE FROM historical_scores WHERE snapshot_date IN (...)` — storing P3.0 anchors would delete P1.0 anchors at the same dates |

`historical_scores` reads: `cli.py:249/553` already filter
`methodology_version = ?` (momentum anchors — conformant).
`export.py:313` `SELECT * FROM historical_scores` exposes all versions
to the historical parquet — archival/cross-version exposure, allowed
by the R5 contract provided it never feeds
screen/profile/export-ranking/LLM surfaces (verified: it feeds the
`historical` parquet only).

---

## Summary

| Item | Result |
|---|---|
| R0.1 dependency set | PASS — enumerated, `investment_status` confirmed transitive |
| R0.2 merge seam | PASS — merge reorder mechanically sound |
| R0.3 historical rebuild | PASS — additive term needed in scorer **and** historical mirror + PIT valuation per anchor |
| R0.4 momentum isolation | PASS — version-keyed, graceful degradation verified |
| R0.5 OD4 gate | **FAIL — dormant** (29.5%/51.6%/10-of-12; single post-P3.2 snapshot) |
| R0.6 coexistence | **schema PASS / write-path NOT YET SAFE** — row-level version attribute OK; date-only DELETEs must be version-scoped (reviewer correction applied) |
| R0.7 read/write inventory | FINDINGS — 5 unversioned read surfaces + 2 date-only DELETEs must become version-scoped (all spec-covered by R5) |

**R0 ruling requested:** the empirical contract is verified and the
required seams are pinned; the OD4 activation gate measurably fails on
live data, so per the gate ruling this spec remains a **dormant
contract — implementation not authorized** until OD4 passes on two
distinct consecutive production snapshots. No code, config switch, or
schema change is requested or proposed under this R0.
