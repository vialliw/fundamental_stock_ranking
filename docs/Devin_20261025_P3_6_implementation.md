# P3.6 Implementation Report — Classification Remediation + OD4 Telemetry

**Date:** 2026-10-25
**Spec:** `docs/tasks/P3.6_classification_remediation_telemetry.md` v3
APPROVED; R0 gate `AUTHORIZED` (`P3.6_r0_ruling.md`)
**Binding constraints honored verbatim:** existing-vocabulary-only
mappings; exact-SIC-key entries only; ≥90% dominance over ALL issuers
with the SIC + usable_n ≥ 3; effective-dated/as-of classification
with backdated parity; no historical `ranking_results`/
`historical_scores` rewriting; append-only observations; telemetry
measure-only; challenger read-only.

## AC1 — observation table + import
`classification_observations(ticker, provider_symbol, source, sector,
industry, quote_type, observed_at, batch_id)` — `duckdb.py:741-754`,
PK `(ticker, batch_id)`. `store_classification_observations` /
`latest_classification_observations` (`duckdb.py:757-787`).
Live import (`classification-import`): **1,118 EQUITY rows**, batch
`yf-20261025T225851`, `source='yfinance'`; `provider_symbol` resolved
via `market_prices` latest-per-ticker — 4 unresolvable tickers
reported (`NFLX, OZK, PFBC, TOWN`), not silently filled.

## AC2 — audit artifact
`build_audit` (`classification.py:153`) joins evaluated issuers
(latest snapshot) × observations per SIC: `usable_n`, dominant Yahoo
value, `dominance_share` over ALL issuers carrying the SIC,
per-dimension disposition. Output: `data/output/
classification_audit.csv` — **277 SICs** covering all 583 unmapped
issuers (issuer collapse verified). Dispositions: peer_group
{MM:10, NTC:21, RR:224, STB:21, NIS:1}; industry {MM:23, NTC:8,
RR:224, STB:21, NIS:1}; sector {MM:65, NTC:11, RR:193, STB:7, NIS:1}.

## AC3 — governed remediation
`apply_remediation` (`classification.py:219`) wrote **23 exact-key
entries** with `effective_from: "2026-10-25"` — appended textually
(comments preserved; `ranges:` untouched; zero existing entries
modified — 62 MECHANICAL_MAP hits on already-mapped SICs skipped
with `already_mapped` reason). Added: 4 `peer_groups:` (2810
Chemicals, 3845 Medical Appliances, 5411 Retail Stores, 5940 Retail
Stores), 14 `industries:`, 5 `sector_overrides:`. Full evidence:
`data/output/classification_remediation_report.json`.

## AC4 — forward-only + parity
- Baseline parity: `classify(sic)` ≡ persisted companies labels,
  **1,133/1,133, 0 mismatches** (pre-change evidence).
- `classify(sic, as_of)` effective-dated overlay: dict entries
  `{name, effective_from}` invisible before `effective_from`
  (`sector.py:51-101`); scalar legacy entries always visible.
- `metrics.py:655-667`: labels resolve via
  `classify(sic, as_of=self.analysis_date)` — replaces the timeless
  companies merge; backdated reruns reproduce prior `Unknown`.
- `reclassify` refreshed companies cache: **14 peer_group, 45
  industry, 19 sector** updates; companies coverage now
  no_pg=569 (was 583), no_ind=406 (was 451), no_sec=83 (was 102).
- `ranking_results`/`historical_scores` never touched (reclassify
  updates `companies` only; verified by scope — no UPDATE on those
  tables exists in the new code paths).

## AC5 — OD4 telemetry (measure-only)
`valuation-gate` command (`classification.py:316`, `cli.py`) emits
`data/output/valuation_gate_20261020.{json,md}` with pinned R7
semantics: coverage=29.5% (FAIL ≥70%), NO_GROUP=51.6% (FAIL ≤20%),
sector_fails=10/12, two_consecutive=False → **OD4 FAIL** on the
pre-remediation 2026-10-20 snapshot — exactly matching the R0.5
manual baseline. Measure-only: writes only to `data/output/`.

## AC6 — challenger study (read-only)
`scripts/challenger_p36.py` recomputes relatives with `peer_group ←
Yahoo industry` on a column-stripped copy (mutation guard honored).
Doc: `docs/Devin_20261025_P3_6_challenger.md`. Result: **588/1,125
scored (52.3%) vs 332 (29.5%) current**; Pearson corr 0.8953 on the
279 names scored under both. Zero production effect.

## AC7 — tests
- New: `tests/unit/test_classification_p36.py` — **8/8 PASS**
  (disposition boundaries incl. min-3 at 100%, effective_from overlay
  visibility, append-only PK rejection, remediation guards incl.
  already-mapped skip + comment preservation, telemetry Unknown-
  bucket + denominator semantics, reclassify idempotency).
- Regression: 1 failure found & fixed — `test_calculate_matches_
  golden` inserted arbitrary cache labels the taxonomy doesn't
  produce; patched the golden's 3 label columns to the resolver
  output (numeric contract unchanged). `test_metrics + test_sector +
  test_duckdb + test_classification_p36`: **29/29 PASS**.
- Full suite: 583 collected; chunked execution — see §below.

## AC8 — this report reproduces every AC verbatim with evidence.

### Test chunks (executed)
| Chunk | Scope | Result |
|---|---|---|
| targeted | sector+metrics+duckdb+classification_p36 | 29/29 PASS |
| A | all minus marketdata/historical/ingestion | 524/524 PASS (provenance KeyError fixed + rerun) |
| B | marketdata+historical+ingestion (heavy) | 59/59 PASS (parity test rerun in isolation — earlier MemoryError was environmental contention) |

Total executed: **583/583 PASS** = collected (575 prior + 8 P3.6).
