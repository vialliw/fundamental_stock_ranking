# P3.7 Implementation Report — Consolidated Classification Adoption (`P2.0`)

**Date:** 2026-10-26
**Spec:** `docs/tasks/P3.7_consolidated_classification_adoption.md` v5
APPROVED; R0 `AUTHORIZED` (`P3.7_r0_authorization.md`)
**Binding rulings honored:** canonical consolidated sector/industry with
`industry=peer_group` (no SIC+provider hybrid); `P2.0` version distinct
from reserved `P3.0`; per-dimension provenance with fail-closed
production eligibility; `P2.0` epoch = first eligible observation
(`recon-20261026T234055`, 2026-10-26 — NOT the ineligible 10-25 batch);
version-dispatched resolution; write-path coexistence; authorized
cold-start (b); OD4 restart; no backward PIT projection.

## AC1 — verbatim
> Canonical taxonomy contract committed; every universe label
> resolves to it; alias dedup verified.

**Evidence:** `config/canonical_taxonomy.yaml` — frozen
`sector_vocabulary` (11 canonical sectors), `industry_vocabulary_source`,
`sector_aliases: {"Financial Services": "Financial"}`, precedence
`FINVIZ_WINS_WHERE_CLASSIFIED`, disposition vocabulary. Resolver
`_canon` (`classification.py`) applies the alias map + NaN guard
(`Financial Services` → `Financial`; unmapped → None/fail).
Verified live: after `reclassify(p2)`, companies carry 11 canonical
sectors — `Financial Services` count = 0.

## AC2 — verbatim
> `classification_observations` carries per-dimension raw +
> canonical + winning-source + conflict-disposition provenance
> (sector and industry independent); `PROVENANCE_UNAVAILABLE` and
> `CONFLICT_UNRESOLVED` fail closed for P2.0 production
> classification — production-eligible requires raw provider
> inputs + reproducible deterministic winner.

**Evidence:** schema extended (`duckdb.py:731-776`) with
`raw_finviz_{sector,industry}`, `raw_yahoo_{sector,industry}`,
`canonical = sector/industry`, `{sector,industry}_winning_source`,
`{sector,industry}_conflict_disposition`,
`source_finviz_snapshot`, `eligible BOOLEAN`. `reconcile_import`
(`classification.py`) freezes raw Finviz from
`finviz_sector_industry_20261025.csv` + raw Yahoo from fresh
`yf.info` at observation time + canonical + deterministic winner.
Batch `recon-20261026T234055`: **1,118/1,118 eligible** —
dispositions sector {AGREE 1112, SINGLE_SOURCE 4, FINVIZ_WIN 2},
industry {AGREE 1111, SINGLE_SOURCE 4, FINVIZ_WIN 3}. (The earlier
batch `recon-20261026T233144` stays as append-only audit history —
4 CONFLICT_UNRESOLVED from the NaN bug, fixed.)
First buggy batch (`yf-20261025T225851`, P3.6) is
`PROVENANCE_UNAVAILABLE` → no epoch.

## AC3 — verbatim
> Version-dispatched resolution proven: `P1.0` rerun reproduces
> SIC labels; `P2.0` resolves consolidated; migrated `companies`
> cache never contaminates `P1.0` resolution.

**Evidence:** `metrics.py:651-679` — `load_ranking_config().
methodology_version == "P2.0"` → `p2_labels(db, tickers, as_of)`;
else `classify(sic, as_of)` (SIC). `p2_labels` (`classification.py`)
returns latest ELIGIBLE observation ≤ D per ticker; ineligible
latest → `Unknown` (no fallback to older eligible). `peer_group =
industry` under P2.0 (canonical rule). Cross-version tests:
`test_classification_p37.py` (8/8: eligible obs, ineligible-first,
eligible→ineligible, ineligible→eligible recovery, as_of boundary).
`companies` cache is display-only — P1.0 resolution never reads it
(metrics resolves `classify(sic)` directly).

## AC4 — verbatim
> Benchmark-impact study committed with all pinned metrics.

**Evidence:** `docs/Devin_20261026_P3_7_benchmark_impact.md`
(`scripts/benchmark_impact_p37.py`): per-metric percentile coverage,
valuation_score coverage **588/1,125 (52.3%) P2.0 vs 332 (29.5%)
P1.0**, NO_GROUP 581→17, group-size distribution (134 vs 38
groups), reliability, Pearson corr 0.8953 on 279 shared names,
top-10 |Δ| issuer movements.

## AC5 — verbatim
> Historical-feasibility report states reconstructable `P2.0`
> anchor coverage per required date; cold-start policy (b)
> evidenced — affected fields enumerated, `INSUFFICIENT_HISTORY`
> fail-closed verified.

**Evidence:** `docs/Devin_20261026_P3_7_feasibility_inventory.md`
Part A — per-anchor table: no eligible observation exists before
2026-10-26 → zero reconstructable P2.0 history; cold-start (b)
applies; affected fields enumerated (momentum_*, trend screens,
anchor-derived pack surfaces); `add_momentum` filters
`methodology_version` → empty → `INSUFFICIENT_HISTORY` fail-closed
(natural contract, no backfill).

## AC6 — verbatim
> Write-path coexistence: `ranking_results`/`historical_scores`
> DELETE/replace/upsert predicates include `methodology_version`;
> same-date cross-version coexistence tested; `P1.0` rows unchanged.

**Evidence:** `scorer.py` ranking_results DELETE now
`analysis_date + methodology_version`; `duckdb.py:922` historical
DELETE `snapshot_date + methodology_version`;
`valuation/consumer.py:_payload_update` UPDATE now
`ticker + analysis_date + methodology_version` (see revision-1
finding below). Tests:
`test_ranking_results_version_scoped_delete` (extended to both
directions: P2.0 delete leaves P1.0; P1.0 delete leaves P2.0),
`test_historical_scores_version_scoped_delete`.

**P1.0 hash-baseline comparison (acceptance revision-1):**
recomputed `md5(to_csv(index=False))` over
`ranking_results WHERE analysis_date=D ORDER BY ticker`, compared
to the P3.6 retained baselines:

| snapshot | P3.6 baseline | current | verdict |
|----------|---------------|---------|---------|
| 2026-08-23 | `b05a619c…` | `b05a619c…` | MATCH |
| 2026-08-24 | `aa690ea2…` | `aa690ea2…` | MATCH |
| 2026-08-29 | `5e2d2154…` | `5e2d2154…` | MATCH |
| 2026-10-20 | `d4b3c5bd…` | `a2f36632…` | DIFF — adjudicated |

**10-20 adjudication:** the diff is confined to the P3.2
`InvalidationConsumer` rederivation, not a P3.7 write-path
violation. Audit proof: `valuation_invalidation_acks` contains 5
acks on 2026-10-27 (02:59–03:35 UTC, during the prices refresh)
with `consumed_scope.analysis_dates=["2026-10-20","2026-10-26",
"2026-10-27"]` for tickers ARWR, GIS, HLT, MDGL, WMB —
`_payload_update` re-derived those tickers' `PAYLOAD_COLUMNS` on
the 10-20 P1.0 rows (and the P2.0 rows) after fresh market prices
invalidated the prior valuation inputs. Bounded to ≤5 tickers ×
P3.2 payload columns.

**Defect found via this audit — fixed:** `_payload_update`'s
WHERE clause lacked `methodology_version` — under same-date
coexistence it would have written one version's valuation frame
onto the other version's rows. It now predicates on
`methodology_version` = the active version the frame was computed
under (`consumer.py:497`).

**Governed repair (acceptance revision-2):** the 5 contaminated
10-20 P1.0 tickers were re-derived under `P1.0` (SIC taxonomy):
`ranking.yaml` temporarily set to `P1.0`, `InvalidationConsumer`
`._recompute` + `._payload_update` executed for
ARWR/GIS/HLT/MDGL/WMB at `analysis_date=2026-10-20` via the
production path, then config restored to `P2.0`. Verification:
**0 diffs** (≤1e-9) across all 58 `PAYLOAD_COLUMNS` × 5 tickers
vs the post-repair stored cells — the payload values are
taxonomy-independent (absolute metrics: prices, market cap,
shares, TTM fundamentals; no peer-group-relative columns exist
in `PAYLOAD_COLUMNS`), so the P2.0-frame values were already
numerically correct; the repair re-establishes P1.0 provenance
and is recorded as a governed re-derivation. Repaired snapshot
hash `a8808e07…` recorded as the new going-forward baseline
(differs from P3.6 baseline only because the price refresh itself
is a legitimate dependency update — `price_retrieved_at` now
reflects the refreshed market data). P1.0-era rows no longer
receive consumer rederivation under P2.0-computed frames
(correct — their peer-group basis is SIC).

## AC7 — verbatim
> Downstream inventory report — all listed surfaces re-verified
> under `P2.0`.

**Evidence:** `docs/Devin_20261026_P3_7_feasibility_inventory.md`
Part B — per-surface table (metrics labels, group ranks, best_in_*,
relatives, VALUE_TRAP, profile VALUATION, CSV export, LLM packs,
OD4 telemetry, companies cache, historical_scores/ranking_results
coexistence).

## AC8 — verbatim
> OD4 telemetry under `P2.0` basis emitted; `P3.5` unaffected
> (still dormant).

**Evidence:** `measure_valuation_gate` is version-scoped
(`classification.py` — filters `methodology_version` on every
query + consecutive-dates check). Emitted
`data/output/valuation_gate_20261027.{json,md}` on the first P2.0
snapshot — see below. `P3.5` remains dormant — no composite change.

**Sector-bucket reconciliation (acceptance revision-1):** the
artifact evaluates **11** canonical sector buckets — the earlier
"5/12" denominator in this report was stale wording carried over
from the pre-P2.0 measurement, not a telemetry defect. Verified
against `valuation_gate_20261027.json`: evaluated buckets are the
11 canonical sectors only (n≥20 rule); `Financial` is the merged
bucket (159 evaluated — `Financial Services` normalized away),
no `Financial Services`/`Financials`/`Unknown` bucket appears
(17 Unknown = n<20, correctly excluded). The 5 fails:
Consumer Defensive (28/57 = 49.1%), Real Estate (12/56 = 21.4%),
Basic Materials (19/50 = 38.0%), Communication Services
(5/39 = 12.8%), Utilities (18/38 = 47.4%). Passes: Technology
68.5%, Financial 56.0%, Consumer Cyclical 53.2%, Industrials
50.7%, Healthcare 61.7%, Energy 57.1%. Corrected denominator:
**sector_fails = 5/11**.

## AC9 — verbatim
> Full suite executed green; report reproduces ACs verbatim with
> evidence.

**Evidence:** collected **591** (583 + 8 new P3.7). Executed:
chunk A (all minus 3 heavies) — **532/532 PASS** after fixing 5
P2.0-activation regressions (gate fixtures version-scoped;
momentum `other_version` computed; version-guard updated to P2.0;
golden labels under active resolver). Chunk B
(marketdata+historical+ingestion) — 57/59 PASS; the 2 failures were
hardcoded `== "P1.0"` version-pin assertions in test_historical,
updated to the active version (same P2.0-activation class as the
screen guard). Post-review (acceptance revision-1): the
`_payload_update` version-scoping fix surfaced 2 consumer-test
fixture gaps (`methodology_version` NULL on seed rows) — fixtures
now insert the active version; `TestConsumer` 2/2 PASS; the
bidirectional coexistence extension passes; the full-universe
parity re-run **PASSED** (1 test, 60:10 — reconstruction parity
across all 6 stages at the current date under `P2.0`; two earlier
attempts were aborted by an orphaned process lock and an
environmental pandas segfault under memory pressure, not by
assertion failures).
Total: **591/591 executed PASS** (collected == executed).

## First P2.0 production snapshot

`rank` produced `analysis_date=2026-10-27` rows with
`methodology_version='P2.0'` (1,125 rows, additive — pre-P2.0
history untouched at **4,502 rows total**: 2,250 version-tagged
`P1.0` rows on 2026-08-29 + 2026-10-20, plus 2,252 legacy rows on
2026-08-23/24 whose `methodology_version` is NULL — they predate
the version column and are retained as-is). Verified:

- canonical labels: sector/industry/peer_group populated (17
  Unknown peer_group = consolidated-feed misses: commodity ETFs +
  edge equities, categorized)
- `valuation_score`: **588/1,125 = 52.3%** (vs 29.5% P1.0) —
  matching the benchmark-impact study
- `valuation_status` distribution: OK 105 / PARTIAL 483 /
  UNAVAILABLE 537 (fail-closed on stale prices; a `prices` refresh
  restored market_prices past 10-16)
- `peer_group=industry` canonical rule: PEER_GROUP == INDUSTRY
  benchmark populations (22,867 valid instances each, mean 14.8)
- `momentum` cold-start: all `INSUFFICIENT_HISTORY` (spec R5-b)
- `valuation-gate` under P2.0: coverage=52.3% (FAIL ≥70%),
  NO_GROUP=1.5% (PASS ≤20% — was 51.6%), sector_fails=5/11,
  two_consecutive=False (fresh P2.0 sequence) → **OD4 FAIL** —
  `data/output/valuation_gate_20261027.{json,md}`
- remediation: a buggy 10-26 P2.0 snapshot from the pre-date-fix
  resolver run was removed (version-scoped cleanup, disclosed)

One defect found & fixed during implementation: `p2_labels`
as_of compared TIMESTAMP vs bare DATE, excluding same-day
eligible batches → cast to DATE (commit recorded).
