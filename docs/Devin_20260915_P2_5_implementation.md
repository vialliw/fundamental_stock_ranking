# P2.5 — Output Design / Export Integration — Implementation Completion Report

| | |
|---|---|
| **Date** | 2026-09-15 |
| **Milestone** | P2.5 (final P2 integration milestone) |
| **Spec** | `docs/tasks/P2.5_output_design.md` v4 — approved at review round 2; amended at implementation review 1 (compatibility boundary) |
| **Spec commit** | `0e9a7bc` (+v4 amendment in `cd49b17`) |
| **Implementation commits** | `660887a` + `cd49b17` (boundary amendment) |
| **Status** | Implementation complete; awaiting external review |

---

## R0 findings (verified against live snapshot 2026-08-29)

1. **Whitelist columns**: all 63 persisted whitelist columns exist in `ranking_results` (324 columns total). `screens`/`reason_codes` are the two derived columns → 65 total.
2. **`fundamental_metrics`**: single `analysis_date` = `2026-08-29`; 18,835 rows; long format (`cik, ticker, analysis_date, available_date, period_end, period_type, metric_name, metric_value, source_accn, source_form, source_filing_date, fy, fp`).
3. **`historical_scores`**: 8,805 rows; all `methodology_version = 'P1.0'`.
4. **Benchmark constancy (NULL-aware)**: `{metric}_{dim}_median` — discovered columns exist for **industry** (12 metrics) and **peer_group** (12 metrics) only; **sector has zero persisted median columns** → benchmarks parquet emits industry + peer_group rows only (per-dimension discovery, no synthesis). Zero constancy violations across all (group, metric) pairs.
5. **`{dim}_rank_n` / `{dim}_benchmark_reliability`**: constant and non-NULL within every non-Unknown group; Unknown groups carry `INVALID` reliability and NULL `rank_n` (102 sector / 450 industry / 581 peer_group rows) — matches the P2.1 contract.
6. **Config resolution**: exporter uses `load_screens_config()` + `load_ranking_config()` — identical path to `_cmd_screen`.
7. **Implemented API signatures** (verified via `inspect.signature`):
   - `ScreeningEngine(screens: ScreensConfig, ranking_cfg: RankingFullConfig)`
   - `ScreeningEngine.apply_all(df) -> dict[str, pd.DataFrame]`
   - `build_reasons(row: pd.Series, ranking_cfg: RankingFullConfig) -> list[Reason]`
   Consumed unchanged — no adapter.

### Whitelist shipped (63 persisted + 2 derived = 65)

`MAIN_CSV_COLUMNS` in `export.py`, exact order per spec R1a; `MAX_MAIN_CSV_COLUMNS = 70`; test asserts `len == 65` from the constant.

---

## Implementation summary

`src/stock_fundamental/reporting/export.py` reworked:

- `MAIN_CSV_COLUMNS` (65) + `MAX_MAIN_CSV_COLUMNS` (70) + `BENCHMARK_DIMENSIONS` (non-uniform dim→reliability mapping: `peer_group` → `peer_benchmark_reliability`).
- `RankingExporter(db, output_dir, screens_config=None, ranking_config=None)` — optional injection for tests; defaults to the same loaders as `_cmd_screen`.
- `_derive(persisted)` → `derived_df` on a **copy** (persisted frame untouched) + per-row `list[Reason]` for JSON. `screens` joined `"; "` in `screens.yaml` declaration order (index-based membership inversion — robust to duplicate tickers); `reason_codes` joined in `build_reasons` emission order.
- **Surface separation**: CSV = `derived[MAIN_CSV_COLUMNS]`; dated parquet = `derived` (schema + 2); dated JSON = `derived` + `reasons: [to_dict()]`.
- `_benchmarks_df(persisted)`: long format; exact `_{dim}_median` suffix stripping per dimension; NULL-aware constancy via `_const()` (all-NULL→NULL where allowed, single-value→echo, mixed/multi→raise; `rank_n` NULL allowed only for Unknown; `reliability` NULL always raises).
- `_fundamentals_df`: runtime invariant — `COUNT(DISTINCT analysis_date) == 1` and equals exported date, else raise.
- **Stage-then-publish `_latest`**: all derivation/validation/serialization/temp writes complete before publication; temp sibling + `Path.replace`; staging failure cleans up temps and leaves the existing `_latest` set untouched.
- `ranking_latest.csv` = `read_bytes()` of the written dated CSV — byte-identical by construction.
- Dated per-format writes keep the pre-existing try/except resilience; derivation/validation/staging errors propagate.
- CLI/pipeline call sites unchanged (`export --date` interface identical).

## Files changed

| File | Change |
|------|--------|
| `src/stock_fundamental/reporting/export.py` | reworked per R1–R4 |
| `tests/unit/test_export.py` | **documented fixture/signature update** — `latest_to_*` signatures changed to take prepared frames/text; fake DBs gained SQL dispatch (`MAX(analysis_date)`) + full-column `_base_row()`; assertions updated to the curated header (`rank,ticker` first, not `cik,ticker`). No behavioral assertions weakened. |
| `tests/unit/test_output_design.py` | NEW — 30 tests covering R5a–R5h |

## Test results

- Dedicated P2.5: **31/31 passed**; existing export tests: **5/5 passed**; related suites (export + output_design + profile + reasons + screens): **176/176 passed**.
- Full unit suite: **379 passed, 0 failed** — pre-amendment run: 378/378 in 3,826 s (single uninterrupted run including the parity gate); post-amendment rerun confirms the boundary test + error-wrap (R5i) green.

## Real-run evidence (runtime DB `C:\Intel\parquet\Fundamental_stock_ranking\fundamentals.duckdb`)

Latest export (`export_all('2026-08-29')`):

- `ranking_2026-08-29.csv` — **1125 × 65**, exact whitelist order.
- `ranking_2026-08-29.parquet` — **1125 × 326** = 324 persisted + `screens` + `reason_codes` (exactly +2).
- `ranking_2026-08-29.json` — includes structured `reasons` arrays (`code`/`text`/`kind`/`value`/`benchmark_n`/`reliability`/`severity`/`metric`/`threshold`).
- `ranking_latest.csv` — byte-identical to the dated CSV.
- `fundamentals_latest.parquet` — 18,835 × 13 (whole `fundamental_metrics` table).
- `benchmarks_latest.parquet` — 960 rows, `industry` + `peer_group` only (sector has no persisted median columns — discovery yields none, none synthesized); e.g. `peer_group=Airlines, metric=debt_to_equity, group_median=0.6279, group_n=6, reliability=MODERATE`; all-NULL group medians echoed as NULL (e.g. `Airlines.gross_margin`); 24 `Unknown`-group rows, all `INVALID`.
- `historical_scores.parquet` — 8,805 × 12.
- Sample rows: **QLYS** → `screens = BEST_IN_CLASS`; `reason_codes = HIGH_PROFITABILITY; LOW_DEBT; BUYBACK; HIGH_ROIC; BEST_PEER_GROUP; BEST_INDUSTRY; TOP_BUCKET; HIGH_QUALITY_IMPROVING`. **SNDK** → `screens = QUALITY_WITH_RISK; INSUFFICIENT_DATA`; reasons include `BEST_INDUSTRY` (n=5, MODERATE) but no `BEST_PEER_GROUP` (Unknown peer) — identical to the P2.3/P2.4 profile derivation.
- LLM packs unchanged (18 sector/all packs).

### Known consequence (disclosed) → resolved by spec amendment (implementation-review-1)

`export_all('2026-08-23')` (a **pre-P2.1 snapshot**) raises and writes nothing: `industry_rank_n` is all-NULL on that date (the column did not exist pre-P2.1) while 279 rows carry `best_in_industry=True` — an impossible leader state under the P2.4 contract.

**Implementation-review-1 resolution (Option A — strict boundary)**: the spec was amended (v4) to make the compatibility boundary explicit — direct P2.5 export requires a snapshot satisfying the P2.1–P2.4 persisted-input contracts; legacy snapshots fail fast with an actionable error (snapshot date + reconstruction guidance) and must be rebuilt through the historical ranking engine before export. Implemented: `export_all` wraps derivation/validation failures with that context. Verified on the real snapshot: `export_all('2026-08-23')` raises `export: snapshot 2026-08-23 does not satisfy the persisted-input contracts required for P2 output fields (…best_in_industry=True with industry='Computer Storage Devices', industry_rank_n=None…)` and writes zero files. No fields synthesized, no data repaired.

## Acceptance criteria (verbatim from spec v3)

- **AC1 — Column discipline**: PASS — `ranking_{date}.csv` / `ranking_latest.csv` contain exactly the R1a whitelist (`MAIN_CSV_COLUMNS`, 65 columns, ordered); count asserted from the constant; hard budget 70.
- **AC2 — P2 columns present**: PASS — `sector_benchmark_reliability`, `industry_benchmark_reliability`, `peer_benchmark_reliability` (persisted names verbatim), `screens`, `reason_codes` (derived flat `"; "`-joined) all present in the main CSV.
- **AC3 — Derived via implemented APIs, not persisted**: PASS — `screens`/`reason_codes` never written to `ranking_results`; derivation consumes the implemented `ScreeningEngine(screens_cfg, ranking_cfg).apply_all` (config order) and `build_reasons(row, ranking_cfg)` (emission order) signatures unchanged — no adapter/alternate API; no recompute of any ranking field.
- **AC4 — Full fidelity retained, surfaces separated**: PASS — `persisted_df` untouched by derivation; `ranking_{date}.parquet` = persisted schema + `screens` + `reason_codes` (exactly +2); `ranking_{date}.json` = those + structured `reasons` arrays; the CSV whitelist select never truncates the full-fidelity surfaces.
- **AC5 — Latest outputs**: PASS — `ranking_latest.csv`, `fundamentals_latest.parquet`, `benchmarks_latest.parquet`, `historical_scores.parquet` written iff exporting `MAX(analysis_date)`; `ranking_latest.csv` is byte-identical to `ranking_{date}.csv` (single serialization, copied); all derivation/validation/serialization/staging completes before publication begins — failures leave the existing `_latest` set untouched.
- **AC6 — Benchmarks content**: PASS — long-format per-group stats echoing persisted values; metrics discovered by exact `_{dim}_median` suffix stripping per dimension (no underscore splitting, no synthesis); constancy NULL semantics enforced — all-NULL valid, single non-NULL valid, mixed or multi-distinct raise; NULL `reliability` always raises; NULL `rank_n` raises for non-`Unknown` groups; `Unknown` groups included with `INVALID`.
- **AC7 — Boundaries**: PASS — no ranking-results mutation, no schema change, `methodology_version = "P1.0"` preserved, no re-rank/backfill.
- **AC8 — Fail-fast inheritance**: PASS — corrupt persisted data (reason/screen/reliability/benchmark/fundamentals-date invariants) raises during export; never silently emits empty, repaired, or multi-date `_latest` fields.
- **AC9 — CLI compatibility**: PASS — `export`/`pipeline` interfaces unchanged; exporter resolves `load_screens_config()`/`load_ranking_config()` identically to `_cmd_screen` (optional constructor injection only for tests).
- **AC10 — Tests**: PASS — R5a–R5i implemented (31 dedicated tests); dedicated tests pass; existing suite passes (documented fixture/signature updates to `test_export.py` — see Files changed).
- **AC11 — §7.1 completeness**: PASS — combined with existing `screen_results/` + `stock_profile_*` outputs, every row of the §7.1 output table is produced (LLM packs = the "stakeholder-facing narrative" surface, unchanged).
- **AC12 — Historical-export compatibility boundary**: PASS — direct P2.5 export requires a snapshot satisfying the persisted-input contracts of P2.1–P2.4. A legacy snapshot lacking those fields fails fast with an actionable error identifying the incompatible snapshot and directing reconstruction through the historical ranking engine. No missing P2 fields are synthesized or repaired. CLI syntax remains unchanged; compatibility does not imply that legacy pre-P2 snapshots can be decorated with unavailable P2-derived fields.

## Existing-test modifications disclosed (R5g)

`tests/unit/test_export.py` — fixture/signature update only:

1. `latest_to_csv`/`latest_to_parquet`/`latest_to_json` now take prepared inputs (`csv_text` / `derived` / `derived+reason_lists`) instead of `(analysis_date)`; tests calling them directly updated.
2. Fake DBs gained `MAX(analysis_date)` SQL dispatch (exporter now queries the max date to decide `_latest` writes); fakes return a far-future date so old tests exercise the non-latest path.
3. `_base_row()` provides all consumed columns (whitelist + `build_reasons` required columns) with neutral values — required because derivation is now fail-fast on absent columns.
4. CSV header assertion updated `cik,ticker` → `rank,ticker` (curated whitelist ordering).
5. No test assertions weakened; no test removed.
