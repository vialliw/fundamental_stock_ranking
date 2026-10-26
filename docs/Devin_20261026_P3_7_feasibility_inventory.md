# P3.7 Historical-Feasibility + Downstream Inventory

**Date:** 2026-10-26
**Spec:** `docs/tasks/P3.7_consolidated_classification_adoption.md` v5
APPROVED; R0 `AUTHORIZED` (`P3.7_r0_authorization.md`)

## Part A — Historical feasibility (R7 / AC5)

Per-anchor eligibility check: for each existing snapshot anchor date,
whether a **production-eligible** consolidated classification
observation existed by that date.

| anchor date | eligible obs existed? | notes |
|---|---|---|
| 2026-08-23 | no | first consolidated observation epoch 2026-10-26 |
| 2026-08-24 | no | |
| 2026-08-29 | no | |
| 2026-10-20 | no | |
| 2026-10-26 | **yes** | batch `recon-20261026T234055` (1,118/1,118 eligible) |

**Consequence (binding):** zero P2.0 history is reconstructable at
prior anchors — the consolidated classification has no
production-eligible observation before 2026-10-26, and the spec
forbids backdating. All momentum/trend-dependent surfaces under
`P2.0` therefore run in the **authorized cold-start regime (spec R5
option b)**: every `historical_scores` query filtered to
`methodology_version='P2.0'` returns empty → momentum fields are
`INSUFFICIENT_HISTORY` (fail-closed, existing contract). Anchors
accrete forward as new `P2.0` snapshots land.

**Affected fields/screens under cold-start:** all `momentum_*`
composite/trend fields (momentum_1m/3m/6m/12m, trend labels),
momentum-gated screens, and any LLM-pack/profile surface deriving
from historical anchors. Resumption is per-field once its anchor
requirement is met — no synthetic backfill is permitted.

## Part B — Downstream inventory (R9 / AC7)

Surfaces consuming classification labels, re-verified for P2.0
behavior:

| surface | P2.0 effect | verification |
|---|---|---|
| `metrics` label resolution | canonical via `p2_labels(ticker, as_of)` | metrics.py:651-679 version dispatch |
| `sector/industry/peer_group` cols | sector=canonical sector; industry=canonical industry; peer_group=canonical industry | ranking_results P2.0 rows |
| `{sector,industry,peer_group}_rank`, `best_in_*` | recomputed on canonical groups | persisted P2.0 snapshot |
| valuation relatives / `valuation_score` | benchmarks on 134 canonical industries | benchmark-impact doc |
| `VALUE_TRAP` screen | membership may change (peer-relative flags) | screen run on P2.0 snapshot |
| stock-profile `VALUATION` block | dimension selection unchanged; populations change | profile output |
| CSV export (65 frozen cols) | sector/industry/peer_group columns carry canonical values | export output |
| LLM packs | label-bearing sections carry canonical values | pack output |
| OD4 `valuation-gate` | version-scoped, restarts under P2.0 | telemetry JSON/md |
| `companies` cache | 1,119 rows updated to canonical (12 non-EQUITY stragglers retain legacy labels — never feed P1.0 resolution since P1.0 resolves SIC, not cache) | companies query |
| `historical_scores` | P2.0 rows additive by (ticker, snapshot_date, methodology_version) | coexistence check |
| `ranking_results` | P2.0 rows additive; version-scoped DELETE | coexistence check |

## Part C — Version coexistence proof

- `ranking_results`: scorer delete is `analysis_date +
  methodology_version` scoped (scorer.py); P2.0 writes cannot remove
  P1.0 rows.
- `historical_scores`: store delete is `snapshot_date +
  methodology_version` scoped (duckdb.py).
- Reads: `add_momentum` filters `historical_scores` by version;
  `valuation-gate` is version-scoped; screen/profile/export read
  the latest snapshot's persisted labels.
