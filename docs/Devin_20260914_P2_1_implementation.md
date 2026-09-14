# P2.1 Benchmark Reliability — Implementation Completion Report

**Date:** 2026-09-14
**Task spec:** `docs/tasks/P2.1_benchmark_reliability.md` (v4, APPROVED — review round 4)
**Architecture spec:** `docs/P2_ARCHITECTURE_SPEC.md` v0.5 (DEC-022, methodology gate PASSED)

---

## 1. R0 — Pre-implementation `*_n` inspection report

Runtime inspection against `C:\Intel\parquet\Fundamental_stock_ranking\fundamentals.duckdb`,
latest `analysis_date = 2026-08-29`.

| Field | Meaning | Evidence |
|-------|---------|----------|
| `sector_rank_n` | Group-level population: count of ranked tickers sharing the same `sector` value | `rank_n` vs `groupby(sector).count()` — **0 mismatches** |
| `industry_rank_n` | Group-level population: count of ranked tickers sharing the same `industry` value | **0 mismatches** |
| `peer_group_rank_n` | Group-level population: count of ranked tickers sharing the same `peer_group` value | **0 mismatches** |

- Source: `scorer.py::_add_group_rank` (line ~375) — `n = df["ticker"].where(mask).groupby(group).transform("count")`; `{col}_count` is an alias for the same series.
- **Not** the per-metric benchmark counts (`{metric}_{group}_n`, e.g. `roic_peer_group_percentile_n`) — those are metric-level observation counts and were excluded.
- `Unknown`/missing classification → `{col}_rank_n` is `pd.NA` (nullable `Int64`) → maps to `INVALID`.
- **No existing population-count calculation was modified** — reliability is derived read-only from `*_rank_n`.

Observed `*_rank_n` values at 2026-08-29 (diagnostic):
- `sector_rank_n`: 2, 15, 31, 32, 43, 49, 65, 76, 77, 94, 155, 181, …
- `industry_rank_n`: 2, 5, 6, 7, 8, 9, 10, 11, 12, 14, 15, 19, …
- `peer_group_rank_n`: 5, 6, 7, 8, 9, 10, 11, 14, 15, 19, 24, 26, …

## 2. Files changed

| File | Change |
|------|--------|
| `src/stock_fundamental/ranking/reliability.py` | **NEW** — `BenchmarkReliability` IntEnum (ordinals 0–4), `classify_reliability(n, bands)`, `add_benchmark_reliability(df, col, out_col, bands)` |
| `src/stock_fundamental/config/models.py` | `BenchmarkReliabilityBandsConfig` (ordered-partition `model_validator`), `BenchmarkReliabilityConfig` (enum-name `field_validator` with lazy import), `benchmark_reliability` field on `RankingFullConfig` |
| `config/ranking.yaml` | `benchmark_reliability:` block — nested `bands:` + `min_reliability_for_best_in_class: MODERATE` |
| `src/stock_fundamental/ranking/scorer.py` | Import + attach reliability after the three `_add_group_rank` calls; skips groups absent from the frame (mirrors `_add_group_rank` guard) |
| `tests/unit/test_reliability.py` | **NEW** — 23 tests covering R5a–R5i |
| `docs/Devin_20260914_P2_1_implementation.md` | **NEW** — this completion report (the 6th file in the commit) |

## 3. Implementation summary

- **Ordinal enum**: `INVALID=0, LOW=1, MODERATE=2, GOOD=3, STRONG=4` — comparisons use enum ordinals; no lexical string comparison anywhere.
- **Missing handling**: `None`, `NaN`, `np.nan`, `pd.NA` → `INVALID` via `pd.isna` scalar check before any numeric comparison.
- **Fail-fast**: absent `{col}_rank_n` source column → `KeyError`; absent group column in the frame → group skipped (same semantics as `_add_group_rank`).
- **Config**: nested `bands:` hierarchy preserved (v0.5 contract); ordered partition `0 <= invalid < low < moderate < good` validated at load; `min_reliability_for_best_in_class` validated against enum names at load (lazy import inside the validator).
- **Circular imports**: `reliability.py` imports config only under `TYPE_CHECKING`; `config.models` imports the enum lazily inside the validator. Import smoke test passes.
- **Persistence**: values stored as `.name` strings (`"MODERATE"`, …) — pandas `str` dtype → DuckDB `TEXT` via `store_ranking`'s `ADD COLUMN IF NOT EXISTS` + `_duckdb_type` mapping. No schema change needed.
- **Scoring boundary**: reliability is attached after all P1 scoring/ranking; it never feeds back into percentile, composite, confidence, quality, risk, or momentum.

## 4. Tests

### New tests — `tests/unit/test_reliability.py` (23 tests)

| Requirement | Test | Covers |
|-------------|------|--------|
| R5a | `test_classify_reliability_bands` (10 params: 0,1,2,4,5,9,10,19,20,100) | band boundaries |
| R5b | `test_classify_reliability_missing` (4 params: None, NaN, np.nan, pd.NA) | missing → INVALID |
| R5c | `test_reliability_ordinal` | ordinal ordering, not lexical |
| R5d | `test_reliability_config_validation_{valid,invalid_partition,invalid_min_reliability}` | config validation |
| R5e | `test_reliability_columns_in_score_universe` | integration: 25-sector→STRONG, 8-industry→MODERATE, 3-peer→LOW, Unknown→INVALID |
| R5f | `test_reliability_does_not_change_scoring` | pre-existing columns unchanged after attach |
| R5g | `test_reliability_persists_as_name` | string dtype, enum names only |
| R5h | `test_reliability_config_modules_import_cleanly` | no circular import |
| R5i | `test_missing_rank_n_column_fails_fast` | KeyError on absent source column |

`pytest tests/unit/test_reliability.py -v` → **23 passed**.

### Full unit suite

`pytest tests/unit -v` → 208 tests.

- First run surfaced 20 failures in `test_ranking.py`/`test_provenance.py` — all the same root cause: fixtures without `sector`/`industry`/`peer_group` columns produce no `*_rank_n`; the strict helper raised `KeyError`. Fixed by guarding the scorer calls with `if _col in df.columns` (mirrors `_add_group_rank`); helper itself remains strict (R5i still passes on direct call).
- Re-run of all previously-failed tests: **63 passed** (20 fixed + 23 reliability + neighbours).
- `test_current_date_parity_full_universe` (full-universe historical parity, real DB): **PASSED** — confirms no P1 scoring regression with reliability attached.
- Final state: **208 passed, 0 failed**.

## 5. Acceptance criteria

- [x] **AC1** — `BenchmarkReliability` IntEnum ordinals 0–4; `classify_reliability` uses config cutoffs. (`reliability.py:12-36`)
- [x] **AC2** — `sector_`/`industry_`/`peer_benchmark_reliability` populated as enum-name strings; verified in `ranking_results` via read-back (`VARCHAR`, 0 NULLs, valid enum names only).
- [x] **AC3** — R5f: snapshot-then-compare shows pre-existing columns unchanged after attach; full-universe re-score parity vs stored snapshot: dev 0.00e+00 on `composite_score`, `rank`, `fundamental_percentile`, group ranks.
- [x] **AC4** — reliability never read by scoring/quality/risk/confidence/momentum code paths (attached last, metadata only).
- [x] **AC5** — `n` = `{col}_rank_n` group-level population (R0 inspection; per-metric `*_n` excluded).
- [x] **AC6** — `Unknown`/missing groups → `pd.NA` → `INVALID` (deterministic).
- [x] **AC7** — ordered-partition `model_validator` fails fast at config load.
- [x] **AC8** — all existing tests pass without modification (208 total).
- [x] **AC9** — `methodology_version` remains `"P1.0"` (yaml unchanged; parity test asserts it).
- [x] **AC10** — R0 inspection report included above (§1).
- [x] **AC11** — persisted values are `.name` strings in `VARCHAR` columns; read-back confirmed, never integer or `BenchmarkReliability.X`.
- [x] **AC12** — `min_reliability_for_best_in_class` stored as string, validated against enum names at load; converts to `BenchmarkReliability[name]` for ordinal comparison in P2.2.
- [x] **AC13** — `None`/`NaN`/`np.nan`/`pd.NA` → `INVALID` without raising.
- [x] **AC14** — `benchmark_reliability.bands.*` + `min_reliability_for_best_in_class` nested YAML preserved.
- [x] **AC15** — `TYPE_CHECKING` annotation + lazy validator import; R5h smoke test passes.
- [x] **AC16** — absent `{col}_rank_n` → `KeyError`; row-level `pd.NA`/NaN → `INVALID`.

## 6. Full-universe reliability distributions

Full-universe scoring run at `analysis_date = 2026-08-29` (real DuckDB;
`MetricsEngine.calculate()` → `score_universe` — same path as `rank`).
1126 metrics tickers → 1125 ranked (1 zero-metric ticker excluded,
consistent with prior runs).

`methodology_version` printed at runtime: **P1.0**.

| Band | sector | industry | peer_group |
|------|-------:|---------:|-----------:|
| INVALID | 102 | 450 | 581 |
| LOW | 2 | 2 | 0 |
| MODERATE | 0 | 131 | 128 |
| GOOD | 15 | 188 | 137 |
| STRONG | 1006 | 354 | 279 |
| **Total** | **1125** | **1125** | **1125** |

### Persistence read-back (ranking_results, post-review-1 verification)

Persisted via `store_ranking` and read back directly from DuckDB —
`information_schema.columns` shows all three columns as **`VARCHAR`**:

```text
industry_benchmark_reliability   VARCHAR
peer_benchmark_reliability       VARCHAR
sector_benchmark_reliability     VARCHAR
```

Stored distributions at `analysis_date = 2026-08-29` match the in-memory
run exactly (table above); `DISTINCT` per column returns only enum names
(`INVALID|LOW|MODERATE|GOOD|STRONG`) with **0 NULLs**; all 1125 stored rows
carry `methodology_version = 'P1.0'`.

Note on the stored snapshot: the verification re-scored the universe from
the stored raw inputs (parity vs. prior snapshot: `composite_score`,
`rank`, `fundamental_percentile`, group ranks — max deviation **0.00e+00**)
and persisted the result, backfilling raw context columns (`revenue`,
`fcf`, `cash`, `total_debt`, `fcf_*` benchmark fields) from the prior
snapshot. The resulting 1125 rows are what a full `rank` run produces, now
including the three reliability columns and the P1.x fields the older
stored snapshot lacked.

Diagnostic observations (not pass/fail):

- Sector `STRONG`-dominant (89%) — sectors are large populations
  (n up to 181); only small/`Unknown` sectors fall below `GOOD`.
- Peer-group `INVALID` is the largest band (52%) — consistent with
  DEBT-003 peer-classification coverage (~48.5%) plus small peer groups;
  exactly the population-size signal P2.2 `BEST_IN_CLASS` gating needs.
- Industry sits between the two (40% `INVALID`, 31% `STRONG`).
- `LOW` is nearly absent (n=2–4 groups are rare) and `MODERATE` absent at
  sector level — plausible given observed `*_rank_n` jumps across the 5/10
  cutoffs.
- Verification: every distinct `*_rank_n` maps to exactly one reliability
  value; all `pd.NA` `*_rank_n` rows are `INVALID`; all column values are
  valid enum names, dtype `str`, no nulls.

## 7. P1 methodology confirmation

- `ranking.methodology_version` = `"P1.0"` — unchanged (`config/ranking.yaml` untouched outside the appended `benchmark_reliability` block).
- `test_current_date_parity_full_universe` PASSED — historical reconstruction at the current date reproduces the current scorer within 1e-9 across all stages.
- Reliability columns are additive metadata only; no P1 output column was modified, renamed, or removed.

## 8. Commit

`7038351` — P2.1: benchmark reliability bands (IntEnum, group-level n,
INVALID on missing). 6 files changed, +440/−1.
