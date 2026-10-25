# P3.6 R0 Evidence — Classification Remediation + OD4 Telemetry

**Date:** 2026-10-25
**Spec:** `docs/tasks/P3.6_classification_remediation_telemetry.md`
v3 APPROVED (external review closed round 3, `STATUS: APPROVED`)
**Method:** each R0 item verified empirically against the live
fundamentals DB (`data/fundamentals.duckdb`), the flight-served DB
(`127.0.0.1:8815`, `company_metadata`), and the current code.

---

## R0.1 — Flight `company_metadata` shape — PASS

`DESCRIBE`/`SELECT *` via `do_get` JSON ticket:
columns = `ticker, company_name, sector, industry, quote_type`.
Row counts by `quote_type`: EQUITY 1,118 (sector + industry 100%
populated), ETF 105 (no labels), INDEX 3, FUTURE 1.
Distinct values on EQUITY: **12 sectors, 134 industries**.
**No timestamp/provenance column** — confirmed; imported snapshots
must carry our own `observed_at` + `batch_id` (R1 pins this).

## R0.2 — Coverage vs ranking universe — PASS

Join of `ranking_results` tickers @2026-10-20 (1,125) against
`company_metadata`: **1,108 matched EQUITY with sector+industry
(98.5%)**; 17 unmatched — commodity ETFs (CORN, UNG, DBC, SOYB,
CANE, PLTM, WEAT, DBB, SLV, USO) and a few equities (WBS, CRNX,
TWO, NCSM, GIS, AVB, HLX). The audit categorizes each.

## R0.3 — `companies` damage shape — PASS

Live counts: 1,133 rows; **0 NULL/empty SIC**; **583 rows have a SIC
whose `peer_groups` key is unmapped** (peer_group `Unknown`);
451 `industry` Unknown; 102 `sector` Unknown.
Top unmapped SICs: 7389 (27 issuers), 6199 (19), 6282 (12), 6221
(11), 3714 (10), 6211 (10), 7990 (7), 6324 (7), 1000 (6), 3711 (6),
3572/5531/2320/2080/5712 (5 each). NO_GROUP is concentrated →
per-SIC remediation is materially smaller than the issuer count.

## R0.4 — Classification chain + propagation seams — PASS (finding)

`sector.py:81-111` `classify(sic)`: sector via `ranges`/
`sector_overrides`; industry/peer_group via exact-key dicts;
`Unknown` on miss; no fallback — hard-rule compliant.
**Finding:** `metrics.py:633-637` merges the *timeless* `companies`
labels into the metrics frame — current labels, regardless of
`analysis_date`. The v3 spec's effective-dated overlay (`classify`
`as_of` + `effective_from` entries + compute-time resolver) is the
pinned correction; this merge seam is the swap point. No existing
reclassification path — R4 adds it.

## R0.5 — Historical-snapshot PIT — PASS

`ranking_results` persists label copies per snapshot. No UPDATE/
rewrite path exists for historical label columns — verified by grep
(`DELETE`+insert on re-rank at scorer.py:432 is date-scoped, not a
label rewrite). Remediation applies forward-only.

## R0.6 — Flight client contract — PASS

`do_get` accepts JSON `{"sql": ...}` tickets; SELECT/WITH only
(DESCRIBE rejected with the server's own error). Verified live.

## R0.7 — Flight reachability — PASS

All queries above executed live against `127.0.0.1:8815` — service
up. Documented fallback: direct read of the underlying DuckDB file
`C:\Intel\parquet\stock_ingestion.duckdb` (same table, same content)
if the service is down at implementation time.

## R0.8 — Resolver parity (baseline) — PASS, 0 mismatches

Ran the current `SectorClassifier().classify(sic)` across all 1,133
`companies` rows and compared to the persisted labels:
**1,133/1,133 exact match — 0 mismatches**. Since new remediation
entries carry `effective_from`, a resolver at `D < effective_from`
behaves identically to today's classify, and today's classify ≡
persisted labels — the parity contract holds by construction.
The required pre-seam-swap parity check (R0.8 in the spec) is
re-executed in the implementation tests/AC4 against the as-of
resolver.

## Supplementary — provider identity — PASS

`market_prices`: 1,133 distinct tickers = 1,133 distinct
`provider_symbol`s; **0 rows where provider_symbol ≠ ticker** — the
reconciled identity is verified, but R1 still requires the import to
check per-ticker rather than assume (missing/ambiguous →
`IDENTITY_EXCEPTION`).

---

## Summary

| Item | Result |
|---|---|
| R0.1 flight schema | PASS — 1,118 EQUITY, 12 sectors/134 industries, no timestamps |
| R0.2 universe coverage | PASS — 1,108/1,125 (98.5%) |
| R0.3 damage shape | PASS — 583 SIC-unmapped peer_group; 451 industry; 102 sector |
| R0.4 classification seam | PASS — timeless-merge swap point pinned |
| R0.5 historical PIT | PASS — no label-rewrite path exists |
| R0.6/R0.7 flight contract/reachability | PASS — live queries executed |
| R0.8 resolver parity | PASS — 1,133/1,133 exact match, 0 mismatches |
| provider identity | PASS — ticker=provider_symbol verified; import still checks |

**R0 ruling requested:** all seams verified; implementation-ready
under the v3 contract (per-dimension eligibility, ≥90% dominance
over all issuers + min-3 usable observations, existing-vocabulary-
only mappings, exact-key-only entries with `effective_from`, as-of
resolver + parity proof, forward-only reclassification, append-only
observations, measure-only telemetry, read-only challenger).
