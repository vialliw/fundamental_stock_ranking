# P3.4 implementation report — VALUE_TRAP screen + profile VALUATION block

**Spec:** `docs/tasks/P3.4_value_trap_valuation_surfaces.md` **v3
APPROVED** (external review closed at round 3; R0 gate PASSED →
implementation authorized 2026-10-21, binding constraints: preserve
v3 thresholds + zero-match calibration, no fallback/recalibration,
no CSV additions, no persisted-field or methodology changes, profile
dimension selection solely from persisted `{m}_{d}_level` state).
**Dependency:** P3.3 implementation ACCEPTED; this report stands on
the 2026-10-20 valuation-enabled universe snapshot.
**Implementation commit:** `ec09da8`.

## 1. Acceptance criteria — verbatim checklist

| AC | Verbatim requirement | Status | Evidence |
|----|----------------------|--------|----------|
| AC1 | `ScreeningEngine` resolves `value_from: "valuation.<attr>"` onto the injected `ValuationConfig` (first-segment dispatch); `valuation_cfg=None` or an unknown attribute → `ValueError` at engine construction; `benchmark_reliability.*` paths resolve on `RankingFullConfig` exactly as before. Resolved `value_from` thresholds on `*_benchmark_reliability` ordering conditions are validated as `BenchmarkReliability` member names at construction — a non-member resolution fails before any screen runs. Condition columns `{m}_{d}_{suffix}` require `valuation_cfg.metrics[m].dimension == d` at construction — a mismatch or absent `valuation_cfg` fails fast, never a silently zero-match screen. | ✅ | `ranking/screens.py` — `_resolve` dispatches on first segment (`valuation` → `valuation_cfg`, anything else → `ranking_cfg` unchanged); `_check_condition_contract` runs MF1 (resolved reliability threshold must be a member name/member) + MF2 (`{m}_{d}_*` column family vs configured dimension, `valuation_cfg=None` → `ValueError`) at construction before any screen runs. Tests `TestValueTrapEngine`: `test_valuation_root_resolves`, `test_valuation_root_requires_cfg`, `test_unknown_valuation_path_fails`, `test_resolved_non_member_reliability_rejected` (validator-bypassed config), `test_fcf_yield_dimension_mismatch_fails`, `test_relative_family_column_requires_valuation_cfg`, `test_resolved_int_on_reliability_col_fails_construction` (`min_benchmark_observations`→`5` rejected on reliability column) |
| AC2 | `_validate_reliability` admits only `{benchmark_reliability., valuation.}` `value_from` roots on `*_benchmark_reliability` columns at config load; all other roots are rejected at load time. | ✅ | `config/models.py` `_validate_reliability` — root allowlist `{benchmark_reliability, valuation}` on first path segment, everything else → load-time `ValueError`. `value_from` on non-reliability columns untouched (spec R5.2 "existing behavior preserved"). Test `test_other_root_rejected_on_reliability_col`, `test_non_reliability_col_value_from_preserved` |
| AC3 | `VALUE_TRAP` exists in `screens.yaml` with exactly the R2 condition set — cheap percentile ≥ literal threshold, explicit `observation_n >= valuation.min_benchmark_observations`, ordinal `peer_benchmark_reliability >= valuation.min_reliability_for_value_trap`, quality ∈ {EXCEPTIONAL, EXCELLENT, GOOD}, trend == DETERIORATING — config-driven, zero Python thresholds (architecture AC12). | ✅ | `config/screens.yaml` `VALUE_TRAP` block — the five conditions verbatim; both numeric bounds come from `value_from`/`value` config (75 literal, obs + reliability single-sourced to `ValuationConfig`). Test `test_shipped_value_trap_exact_conditions` asserts the exact tuple sequence |
| AC4 | Reliability comparison is ordinal `BenchmarkReliability` throughout (IntEnum), never lexical string comparison; ordering thresholds — literal or `value_from`-resolved — are member names validated before any screen runs. | ✅ | `screens.py::_reliability_comparison` unchanged — ordinal `IntEnum` map; threshold converted via `BenchmarkReliability[value]` at mask time; construction-time member-name validation added for resolved paths. Test `test_ordinal_not_lexical` (LOW fails a GOOD threshold though `'LOW' > 'GOOD'` lexically), plus the pre-existing `TestBestInClass` ordinal tests still green |
| AC5 | Rows with NULL on any condition column — including `valuation_evaluated ∈ {FALSE, NULL}` payload-NULL rows and pre-P3.3 legacy snapshots — can never match `VALUE_TRAP` (fail-closed `notna()` masking, test-proven). | ✅ | `screens.py::_condition_mask` `valid & comp.fillna(False)` unchanged — NULL percentile/obs/reliability/quality/trend all fail closed. `test_each_condition_fails_closed` parametrizes 11 failure modes incl. NULLs on every condition column; `test_skipped_row_renders_nulls` (profile) covers NULL-payload rows |
| AC6 | `VALUE_TRAP` membership flows unchanged through the derived `screens` CSV column, `screen_results/screen_VALUE_TRAP_<date>.csv`, and the profile SCREENS block — no bespoke plumbing. | ✅ | `screen` CLI on 2026-10-20 wrote `data/output/screen_results/screen_VALUE_TRAP_2026-10-20.csv` (0 tickers) + summary; `export._derive` feeds the same engine → `screens` column join; `test_value_trap_in_derived_membership` proves a qualifying row lists `VALUE_TRAP`; no new reason vocabulary added |
| AC7 | The profile renders a `VALUATION` block in text and JSON on the persisted-row-only contract: absolute metrics, cheap percentile + strict-checked reliability per frozen relative metric on the family its persisted `{m}_{d}_level` marks as populated (both NULL → `N/A`; both non-NULL → `ValueError`), score/coverage/count/status, both reason channels; NULL → `N/A`/JSON null; unparseable persisted values raise; absent column raises `KeyError`; dimension selection never consults current config; an evaluated `valuation_status == "UNAVAILABLE"` row renders its persisted values (all-`N/A` is reserved for `valuation_evaluated ∈ {FALSE, NULL}` rows). | ✅ | `reporting/profile.py` — `_valuation_metric` derives the dimension from the populated `{m}_{d}_level` family only (both → `ValueError`, none → all-`None` fields); `_reliability` strict contract reused per family; `to_json` parses both reason channels via `parse_reasons`/`parse_relative_reasons`. Tests `TestValuationBlock` (11 cases incl. both-families fail-fast, industry-populated under peer_group config, KeyError on absent column, unparseable reliability/reason payload). Live renders below (§3) |
| AC8 | The §8/Q4 CSV decision is discharged per the review-1 NO-ADD ruling: `MAIN_CSV_COLUMNS` stays frozen at 65 columns; the ruling and the R0.14 measured-coverage evidence are recorded in the completion report; no per-metric valuation columns in the CSV; Parquet/JSON full-fidelity unchanged. | ✅ | `export.py::MAIN_CSV_COLUMNS` untouched — 65 columns verified on a real `export` run (§3); `test_p34_no_valuation_columns_added` guards the freeze; live Parquet carries all 460 persisted columns incl. every valuation field. Coverage measurement (R0.14): `valuation_score` non-NULL on **332/1,125 = 29.5%** of the 2026-10-20 evaluated universe → NO-ADD |
| AC9 | All new tests pass **and** the prior 534-test baseline is executed (chunked A/B/C) and passes — executed counts reported, not collected counts. | ✅ | **575 tests executed PASS in seven chunks** (§4) — node-level inventory reconciled: prior 534 baseline + 41 new P3.4 cases = 575 collected = 575 executed. Initial chunked pass under-reported 552 because `test_reliability.py` (23 tests) was dropped from chunk scheduling; it was executed separately (chunk G) and passes. One DuckDB file-lock contention from parallel chunk scheduling re-ran green in isolation |
| AC10 | `methodology_version` `"P1.0"` unchanged; no `rank` recomputation — the full prior screen set produces identical membership on the 2026-10-20 snapshot before/after the change (verified by the R6 regression-by-observation run). | ✅ | `methodology_version` untouched (`config/ranking.yaml`, git-clean); no `rank` run — pure surface additions on the persisted snapshot. Regression-by-observation: `apply_all` under screens-without-VALUE_TRAP vs shipped config → all 8 prior screens **bit-identical membership** (§3) |
| AC11 | Real-run evidence on the 2026-10-20 snapshot: `VALUE_TRAP` screen count reported (expected 0 at shipped thresholds — any non-zero result is investigated, not claimed), `stock-profile` VALUATION block on a PARTIAL ticker and an evaluated UNAVAILABLE ticker (persisted values rendered — all-`N/A` reserved for skipped/legacy rows), export CSV column count matching the R4 ruling, benchmarks parquet `{m}_peer_group` median rows present. | ⏳ | §3 — `VALUE_TRAP` = **0** on 1,125 evaluated rows (calibration preserved); `stock-profile` CLI renders ABG (PARTIAL) and AAL (UNAVAILABLE with persisted p_fcf/fcf_yield values); a real `export` produced a 65-column CSV; `_benchmarks_df` on the 2026-10-20 frame yields 216 `{m}_peer_group` median rows (208 non-NULL). **Open (external-review round):** the literal `export --date 2026-10-20` is doubly gated — (i) no same-date `fundamental_metrics` snapshot existed (pre-existing: rank computed metrics in-memory and never stored them), and (ii) `_fundamentals_df` requires `fundamental_metrics` to hold **exactly one** `analysis_date`. A 2026-10-20 metrics snapshot was produced through the approved `MetricsEngine` API (PIT filter `available_date ≤ 2026-10-20`, 18,776 rows persisted) — but fully satisfying both guards requires deleting the stale 2026-08-29 snapshot (18,835 pre-existing rows), a destructive data action outside this milestone's authorized scope. Pending governed ruling: authorized prune-and-export vs AC11 waiver on the equivalent evidence above |

## 2. What changed

- `config/screens.yaml` — `VALUE_TRAP` (5 conditions, all
  config-driven; no Python thresholds).
- `config/models.py` — `ScreenCondition._validate_reliability` admits
  `valuation.*` as a `value_from` root (allowlist, load-time).
- `ranking/screens.py` — `ScreeningEngine(screens, ranking_cfg,
  valuation_cfg=None)`; `_resolve` first-segment dispatch;
  `_check_condition_contract` (MF1 resolved-threshold member check,
  MF2 `{m}_{d}_*` dimension-consistency check, both at construction);
  ordinal comparison + fail-closed masks unchanged.
- `reporting/profile.py` — `StockProfile` valuation fields;
  `_valuation_metric` (persisted-`{m}_{d}_level`-driven dimension);
  `VALUATION` text block; `valuation` JSON object with parsed reason
  channels.
- `reporting/export.py` — `RankingExporter(valuation_config=...)`
  kwarg; `_derive`/`export_all` pass `self.valuation_config or
  app.valuation`; `MAIN_CSV_COLUMNS` frozen at 65.
- `cli.py` — `_cmd_screen`, `_cmd_stock_profile` pass `app.valuation`.
- Tests — `test_screens.py` (+29: `TestValueTrapEngine`,
  `TestValueTrapConfigModel`, fixture valuation columns, expected
  screen set), `test_profile.py` (+11 `TestValuationBlock`, fixture
  valuation columns, engine fixture passes valuation config),
  `test_output_design.py` (+1 CSV freeze guard).

## 3. Real-universe evidence (analysis_date 2026-10-20, 1,125 evaluated rows)

**Screen counts (production `apply_all` path):**

| Screen | Count |
|--------|-------|
| TOP_QUALITY | 0 |
| BEST_IN_CLASS | 35 |
| QUALITY_IMPROVING | 0 |
| EMERGING_WINNERS | 0 |
| QUALITY_WITH_RISK | 3 |
| QUALITY_DETERIORATING | 0 |
| FUNDAMENTALLY_BROKEN | 0 |
| INSUFFICIENT_DATA | 160 |
| **VALUE_TRAP** | **0** |

Zero-match is the expected calibration at the approved thresholds —
R0.14 dry-run already predicted 0; the live run confirms the shipped
screen produces exactly that. No threshold was relaxed; per the
binding ruling the empty result stands as the honest calibration
observation.

**Parity (AC10):** prior-8-screens config vs shipped config on the
same persisted frame → identical membership lists on every screen
(bit-for-bit `PASS`).

**Profile renders (production `stock-profile` CLI):**

- **ABG (PARTIAL):** Score 72.7, Coverage 0.5, Metrics 3;
  `pe_ttm 6.0 cheap_pct 88.9 MODERATE (Auto Dealers)`, ev_ebitda 6.1
  @62.5, ev_sales 0.3 @66.7; missing reasons
  `{"fcf_yield":"MISSING_DENOMINATOR","p_fcf":"MISSING_DENOMINATOR",
  "peg":"NON_POSITIVE_DENOMINATOR"}`; relative `{}`.
- **AAL (UNAVAILABLE):** Score N/A, Coverage 0.0, Metrics 2 —
  persisted values still rendered (`p_fcf 27.6`, `fcf_yield 0.0`,
  reliability LOW (Airlines)); missing reasons on 5 metrics;
  relative `INSUFFICIENT_BENCHMARK` on `fcf_yield`/`p_fcf`
  peer-group families. All-`N/A` is **not** shown — the AC7
  distinction holds.

**CSV ruling (AC8):** `export --date 2026-08-29` (only
metrics-snapshot-aligned date — see AC11 note) produced
`ranking_2026-08-29.csv` with **exactly 65 columns**; Parquet full
fidelity at 460 persisted columns incl. all valuation fields;
`valuation_score`/`fcf_yield_peer_group_percentile` present in
Parquet. Ruling: measured `valuation_score` coverage 29.5% (<50%)
→ **NO-ADD**, CSV frozen.

**Benchmarks (AC11):** `_benchmarks_df` on the 2026-10-20 persisted
frame → 216 `peer_group` × valuation-metric median rows (36 groups ×
{pe_ttm, ev_ebitda, ev_sales, p_fcf, fcf_yield, peg}), 208 non-NULL
medians; e.g. fcf_yield Airlines 0.0816 (n=6, MODERATE), Application
Software 0.0430 (n=69, STRONG), Auto Dealers 0.0417 (n=11, GOOD).

**Derived membership channel:** `screen` CLI wrote
`screen_VALUE_TRAP_2026-10-20.csv` (empty, header only) +
`screen_summary_2026-10-20.csv`; membership joins the `screens` CSV
column through the unchanged derived path.

## 4. Test execution — executed counts (AC9)

| Chunk | Files | Executed | Result |
|-------|-------|----------|--------|
| A | test_screens + test_profile | 127 | PASS |
| B | test_output_design + test_export | 37 | PASS |
| C | test_config + test_valuation + test_valuation_relative + test_ranking + test_reasons | 202 | PASS |
| D | test_bulk + test_data_quality + test_duckdb + test_explain | 20 | PASS |
| E | test_flags + test_historical + test_ingestion + test_marketdata | 65 | PASS (85.5 min — full-universe heavies) |
| F | test_cloud_sync + test_metrics + test_momentum_p1 + test_normalize + test_peer + test_periods + test_provenance + test_quadrant + test_quadrant_p1 + test_sector + test_validation | 101 | PASS (1 DuckDB file-lock contention vs chunk E re-ran green in isolation) |
| G | test_reliability | 23 | PASS (file was dropped from initial chunk scheduling — caught by the 534+41=575 reconciliation and executed) |
| **Total** | | **575** | **all green** |

New P3.4 tests (+41): `TestValueTrapEngine` (13 incl. 11-param
fail-closed + 3-param quality-gate matrices), `TestValueTrapConfigModel`
(6), `TestValuationBlock` (11), CSV freeze guard (1), plus expected
screen-set and fixture updates. Two honest incidents, both resolved:
parallel chunk scheduling contended the real DuckDB file between
chunk E's full-universe tests and `test_full_universe_momentum` —
an environmental lock, not a regression; re-run in isolation passed
in 32s. `test_reliability.py` was omitted from the initial chunk list;
a node-level collection diff (575 collected vs 552 executed) surfaced
it, and it passed standalone in 3.8s.

## 5. Deviations / honest notes

- **`export --date 2026-10-20` — two guards, one destructive gate:**
  (i) `fundamental_metrics` held no 2026-10-20 snapshot (pre-existing:
  `rank` computes metrics in-memory and never persists them; the only
  stored snapshot was 2026-08-29). (ii) `_fundamentals_df` additionally
  requires the metrics table to hold **exactly one** `analysis_date`.
  A 2026-10-20 snapshot was produced through the approved
  `MetricsEngine(db, analysis_date=2026-10-20)` + `store(…)` path —
  same PIT-correct engine `rank` uses — 18,776 rows. But satisfying
  (ii) then requires `DELETE`ing the stale 2026-08-29 snapshot
  (18,835 rows the project persisted before this milestone) — a
  destructive action on pre-existing data outside P3.4's authorized
  scope, so it was escalated to the review gate rather than executed.
  Current DB state pending the ruling: both snapshots present (the
  designed invariant is one prune away in either direction — revert
  the new insert or prune the stale one per the verdict).
- **Zero-match VALUE_TRAP stands:** per the R0 binding constraint the
  empty result is reported as-is. No fallback dimension, no
  `valuation_score` substitution, no threshold relaxation was applied
  or is proposed.
- `methodology_version` remains `"P1.0"`; `rank` was not recomputed;
  no persisted columns were added or altered.
