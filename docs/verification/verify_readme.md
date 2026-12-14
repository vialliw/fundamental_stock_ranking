# README Verification Report

**Date:** 2026-12-10
**Scope:** `README.md` (559 lines). The attached copy (`C:\Intel\tmp\README.md`) is
byte-identical to the repo copy (`git diff --no-index` empty), so findings apply to both.
**Repo state:** branch `master` @ `a9aa1ed`.
**Environment:** project venv `C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\python.exe`
(Python 3.12.9). All executions below used that interpreter.
**Budget rule:** code was run only when it finished in <30s. Two test chunks and one
failure case breached that budget via the shell tool's background continuation; their
true durations are recorded honestly and flagged ⚠.

## Legend

| Mark | Meaning |
|---|---|
| ✅ | Executed successfully (<30s) during this verification |
| 📦 | Verified against live artifacts / database (read-only queries) |
| 🔍 | Verified by code/config inspection only |
| ⏭ | Not run — reason given in §9 |
| ⚠ | Discrepancy, drift, or failure found |

## 1. Executive verdict

- The documented pipeline, scoring methodology, P1.0/P2.0 coexistence, delivery-status
  numbers, storage layout, and daily/scheduled machinery are **present and, where
  runnable within budget, working**.
- **893 unit tests collected; 892 passed, 1 failed** (§7). The single failure is a
  production-data-dependent statarb test whose expectation no longer matches the
  current event corpus (D2).
- **One genuine functional bug found** (D1): `screen` and `stock-profile` crash with
  exit 1 on their *default-date* path after writing their outputs, due to a
  `Timestamp` vs `date` comparison in the output-pruning step.
- **Documentation drift:** the `pipeline` equivalence line is stale (D3); the `statarb`
  CLI command is undocumented (D4); the scheduled daily task's last run terminated
  mid-run (D5 — the README's own monitoring guidance accurately describes this state).
- Writer commands run during verification regenerated gitignored artifacts under
  `data/output/` (screen results, AAPL profiles, valuation-gate report, Dec-09 export
  set). No tracked files were modified other than this report.

## 2. Introduction & how it works (README §Introduction)

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| 1 | Ranks U.S. companies by fundamental quality from SEC XBRL filings | 📦 | `ranking_results` in DuckDB: P2.0 snapshots of 1,125 rows, e.g. 2026-12-09 (latest) |
| 2 | Downloads filings directly from `data.sec.gov` | 🔍 | `config/config.yaml:2` `base_url: "https://data.sec.gov"`; `sec/client.py` |
| 3 | Translate raw filings → multi-year metrics + TTM view | ✅🔍 | `test_metrics`, `test_normalize`, `test_periods` pass (§7); `fundamentals/periods.py` |
| 4 | Score vs all companies, composite with fixed reviewed weights | ✅🔍 | `test_ranking` passes; weights in `config/ranking.yaml` (§5) |
| 5 | Classify via consolidated Finviz + Yahoo feed | 🔍📦 | `fundamentals/classification.py:77-93,446-449,563-579` Flight `do_get` on `company_metadata`; labels in DB |
| 6 | Explain/export: files, screens, per-company profiles, LLM packs | ✅⚠ | `export` ✅, `screen` ✅/⚠, `stock-profile` ⚠ (D1); LLM packs 📦 (§6, §8) |
| 7 | Point-in-time correctness; P1.0/P2.0 coexist without overwriting | 📦🔍 | DB: P1.0 = 2,250 rows (2026-08-29…10-20), P2.0 from 2026-10-27 (24,750 rows); PIT filter `metrics.py:102` (`available_date <= analysis_date`) |

## 3. Delivery status (README §Delivery status)

All numbers below reproduced with read-only DuckDB queries on `data/fundamentals.duckdb`
(3,240,636,416 bytes) against `ranking_results`:

| Claim | Verdict | Reproduced value |
|---|---|---|
| First P2.0 snapshot 2026-10-27, 1,125 ranked | 📦 | `('P2.0', 2026-10-27, 1125)`; `MIN(analysis_date)` for P2.0 = 2026-10-27 |
| Canonical labels on 98.5% of universe | 📦 | sector ≠ Unknown: 1,108 / 1,125 = 98.49% |
| Valuation coverage 52.3% (588/1,125), vs 29.5% P1.0 | 📦 | `COUNT(valuation_score)` on 2026-10-27 = 588 (52.27%) |
| No-peer-group dropped to 1.5% (was 51.6%) | 📦 | Unknown/`NULL` peer_group on 2026-10-27 = 17 (1.51%) |
| Coverage 55.8% on 2026-12-01; 4 of 11 sectors below floor | 📦 | 628/1,125 = 55.82%. Sector coverage 2026-12-01: Basic Materials 19/50 (38%), Communication Services 10/39 (26%), Real Estate 15/56 (27%), Utilities 18/38 (47%) — all other 7 sectors ≥50% |
| Trend/momentum = `INSUFFICIENT_HISTORY` | 📦 | 1,125/1,125 rows on both 2026-10-27 and 2026-12-09 |
| OD4 gate not passed | ✅ | `valuation-gate` executed: `coverage=55.7% NO_GROUP=1.5% sector_fails=4 two_consecutive=False OD4=FAIL` (2026-12-09); report files written (§8) |
| Daily routine order (`daily` steps) | 🔍📦 | `cli.py:735-860` order matches; `data/output/daily_run_daily-20261209T112851.json`: all six steps `ok`, `verdict: PASS`, 1,125 rows |

Phase-2 open items (valuation-in-composite, coverage push, momentum rebuild, P3.5
dormant): 🔍 consistent with `config/ranking.yaml` (no valuation group; methodology
`P2.0`), OD4 FAIL above, momentum still `INSUFFICIENT_HISTORY`, and
`docs/tasks/P3.5_composite_integration.md` exists.

## 4. Features (README §Features)

| Claim | Verdict | Evidence |
|---|---|---|
| Authoritative SEC source | 🔍 | `sec/client.py`, `config.yaml:2-3` |
| Point-in-time discipline | 🔍 | `fundamentals/metrics.py:102` |
| Concept mapping + keyword fallback | ✅🔍 | `normalize.py:97-206` (`_find_fallback_concept`); `test_normalize` passes |
| Multi-year annual metrics (5+ years) | 📦 | `analysis.annual_periods: 10`, ranking raw-metric columns in DB schema |
| TTM when latest 10-K >6 months old | 🔍✅ | `metrics.py:175` stale ≥ 183 days, `:264` comment; `test_periods` passes; provenance report shows 8,162 TTM metric rows |
| Stability factors | 🔍 | `ranking.yaml` stability group; `test_ranking` passes |
| Canonical P2.0 labels; SIC remains for P1.0 | 🔍📦 | `fundamentals/classification.py` version-dispatched resolvers; `test_classification_p36/p37` pass |
| Interpretation (LLM) packs, capped, per-sector strengths/weaknesses | ✅📦 | Re-generated by executed `export`: 13 packs for 2026-12-09 (`_all` + 11 sectors + `_unknown`); `_all` keys = `system_prompt, user_prompt, metadata, companies`, 25 companies (`llm_pack.max_companies: 25`) |
| Long/short daily report in `reports/` | ✅📦 | `scripts/longshort_report.py --no-file` executed (exit 0, 2026-12-09 report, 14 IDEAL pairs); 7 `longshort_report_*.md` files in `reports/` |
| Bulk download foundation | 🔍✅ | `ingestion/bulk.py:25` path `raw/sec/bulk`; `test_bulk` passes. Directory absent locally (created on demand) — see D6 |
| Offline unit tests with AAPL fixtures | ✅ | `tests/fixtures/aapl_submissions.json`, `aapl_companyfacts.json` present; unit runs needed no network. Exception: one statarb test reads the local production panel (D2) |
| Local DuckDB, versioned; raw SEC cache | 📦⚠ | DB present with all claimed tables (§8). ⚠ "cached permanently" oversimplifies R2 mode: `data/raw/companyfacts/` locally holds 0 files (`*_mode: "r2"`) — see D7 |

## 5. Quick start, installation, configuration

| Claim | Verdict | Evidence |
|---|---|---|
| Activate venv at `C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\Activate.ps1` | ✅ | Path exists; its `python.exe` imports `stock_fundamental` from `src/` |
| Bare `python -m stock_fundamental.cli …` works | ⚠ | System Python (`C:\Intel\python\3.12`) fails `ModuleNotFoundError`. README flow is correct **only inside the venv** (or with `PYTHONPATH=src`) |
| `pip install -e ".[dev]"`, `python -m venv venv` | ⏭ | Not run (mutates environment); package is already installed editable in the venv. `pyproject.toml` declares a standard setuptools package, Python ≥3.10 |
| `pipeline` full run | ⏭ | Not run (>30s, network, mutates DB/R2). Equivalence description is stale — D3 |
| `export` then view `data\output\ranking_latest.csv` | ✅ | `export` (no args) exit 0 in seconds; `ranking_latest.csv` MD5 `5C9630EB…` identical to `ranking_2026-12-09.csv` |
| SEC `user_agent` in `config.yaml`; rate limiter + retries + backoff | ✅🔍 | `config.yaml:4-9` (5 rps, 5 retries, 1s backoff, real contact set); `sec/client.py:17-104` `RateLimiter` + `_backoff` |
| All YAML config validated on load | ✅ | `validate-config` → `Config valid: universe=US Fundamental Ranking Sample, tickers=1220, groups=6` |
| Config table (7 files) | ✅ | All seven exist in `config/`. Additional config files exist but aren't listed — D10 |
| Six ranking groups with stated weights/factors | ✅ | `ranking.yaml`: growth .25 (revenue_growth, revenue_cagr, eps_growth, fcf_growth), profitability .30 (gross/operating/net margin, roe, roa, roic), cash_generation .20 (fcf_margin, ocf_to_net_income, fcf_growth), balance_sheet .15 (current_ratio, debt_to_equity, net_debt_to_ebitda, net_debt), shareholder_quality .05 (share_dilution), stability .05 (3 consistency factors). Sum = 1.00 |
| Missing = neutral 50; lower-is-better inverted | 🔍✅ | `scorer.py:286-288` (`score.fillna(50.0)  # neutral`, inverse branch); `ranking.yaml` `missing_factor_policy: "neutral"`, `inverse_factors` list; `test_ranking` passes |

## 6. Commands (README §Commands)

`--help` lists **23** commands. All 22 documented commands are present; the 23rd
(`statarb`) is undocumented — D4. Flag claims verified against `cli.py:1127-1232` parser.

| Command | Present | Executed here | Result |
|---|---|---|---|
| `validate-config` | ✅ | ✅ | Exit 0, "Config valid" (§5) |
| `universe` | ✅ | ✅ | 1,221 lines (header + 1,220 tickers) |
| `ingest [--ticker]` | ✅ | ⏭ | Network + mutating; code 🔍 (`sec/client.py`, `ingestion/`) |
| `ingest-bulk --year/--quarter` | ✅ | ⏭ | Network, >30s; `test_bulk` passes |
| `normalize` | ✅ | ⏭ | Mutates DB; `test_normalize` passes |
| `metrics` | ✅ | ⏭ | Mutates DB; `test_metrics` passes |
| `rank [--date]` | ✅ | ⏭ | Mutates DB, >30s full universe; `test_ranking` passes |
| `export [--date]` | ✅ | ✅ | Exit 0; wrote Dec-09 CSV/Parquet/JSON + 13 LLM packs + `_latest` set |
| `screen [--date/--only]` | ✅ | ✅⚠ | `--date 2026-12-09`: exit 0, 9 screens written (`BEST_IN_CLASS: 76`, `INSUFFICIENT_DATA: 161`, others 0–2). **Default date: exit 1 after writing (D1)** |
| `stock-profile --ticker [--date/--format]` | ✅ | ✅⚠ | `--date 2026-12-09` (text & json): exit 0, files written. **Default date: exit 1 after writing `.txt` (D1)** |
| `historical [--date/--with-momentum]` | ✅ | ⏭ | Its unit chunk took 1,614s combined (§7) — far over budget |
| `prices [--start/--end/--ticker/--revalidate]` | ✅ | ⏭ | ~20-min provider fetch per README; `test_marketdata` passes |
| `classification-reconcile/-import/-audit/-sync`, `reclassify` | ✅ | ⏭ | Network/Flight or DB-writing; p36/p37 tests pass; Flight code 🔍 |
| `validate [--date]` | ✅ | ✅ | Exit 0 — `DATA QUALITY: PASS | 1125 tickers | 5 tests | 0 defects` (all 5 sub-reports PASS) |
| `pipeline` | ✅ | ⏭ | See D3 |
| `daily [--date/--skip-prices/--skip-classification]` | ✅ | ⏭ | ~20-min run; order/degraded-summary verified 🔍+📦 (§3, §8). `--skip-classification` flag exists and does what the backfill example claims |
| `valuation-gate [--date]` | ✅ | ✅ | Exit 0, `OD4=FAIL`, wrote `valuation_gate_20261209.{md,json}` |
| `statarb <step>` | ✅ (extra) | ⏭ | Not in README (D4). Its test files: 1 failure (D2), rest pass (§7) |

### Daily routine & scheduled runs (README §Usage / §Scheduled)

| Claim | Verdict | Evidence |
|---|---|---|
| `daily` step order + summary JSON with as-of dates | 🔍📦 | `cli.py:764-838`; Dec-09 `daily_run_*.json` shows steps, `snapshot_date`, `market_data_asof: 2026-12-08`, `classification_batch: sync-20261209T115737`, `verdict: PASS` |
| Staleness = warning, only missing snapshot hard-fails | 🔍 | `cli.py:748-756,832-860` degraded-step logic; hard fail only when `snapshot_rows == 0` |
| `--skip-prices` skips ~20-min refresh | 🔍 | Parser + `cli.py:765`; duration corroborated by last-run log (20:10, died in/after prices — below) |
| Task `FundamentalRanking-Daily` fires 06:00, `pythonw`, log at `data/output/daily_task.log` | 📦 | Task exists, `Ready`, trigger `2026-11-24T06:00:00+00:00` enabled (system TZ = GMT Standard Time, so 06:00 local in Dec); `daily_task.log` present (260,818 bytes). `pythonw` aspect 🔍 wrapper script only |
| Wrapper runs only after trading days; `--check` dry-run | ✅ | `run_daily_scheduled.py --check --date 2026-11-26` → `2026-11-26: NON-TRADING DAY`, exit 0 |
| On success wrapper publishes long/short report to GitHub | 📦 | 7 dated `reports/longshort_report_*.md`; recent git log shows `[auto]` report commits |
| Monitoring: `LastTaskResult`, `NumberOfMissedRuns`, log, `daily_run_*.json` absence | ✅📦 | `scripts/check_daily_job.py` executed (exit 0) and reports exactly these fields. **Current state is "trouble" by the README's own definition — D5** |
| Weekly `FundamentalRanking-PriceRevalidate` task | 📦 | Task exists, enabled, weekly (Saturday 08:00 +00:00) |
| Backfill recipe (`daily --date … --skip-prices --skip-classification`) | 🔍 | Both flags exist with the claimed semantics (`cli.py:1206-1212,765-771`) |
| `check_daily_job` skill at `.devin/skills/check_daily_job` | 📦 | `SKILL.md` present; procedure mirrors README monitoring text (incl. the same `1073807364` gloss) |

`longshort_report.py` flags `--date/--no-file/--quiet/--publish` all present (`--help`
exit 0); `--no-file` executed cleanly (§4). `--publish` (git commit+push) not executed.

## 7. Testing (README §Testing)

Collection: `pytest tests/unit --collect-only -q` → **893 tests in 1.18s**.
The suite was run in chunks (each aimed at <30s). **Total: 892 passed, 1 failed.**
Root-level `tests/test_p39_engine.py` + `test_p39_registry.py` (collected by
`pytest tests`, not `tests/unit`): **62 passed in 25.61s**.

| Chunk | Files | Result | Time |
|---|---|---|---|
| 1 | test_periods, test_config | 11 passed | 1.53s |
| 2 | test_ranking, test_output_design, test_screens | 147 passed | 24.88s |
| 3 | test_metrics, test_normalize, test_bulk | 12 passed | 8.50s |
| 4 | test_classification_p36, test_classification_p37, test_profile | 56 passed | 9.04s |
| 5 | test_sector, test_peer, test_reliability, test_validation, test_data_quality, test_provenance | 74 passed | 38.90s ⚠ over budget |
| 6 | test_flags, test_explain | 7 passed | 0.12s |
| 7 | test_reasons, test_quadrant, test_quadrant_p1 | 70 passed | 2.12s |
| 8 | test_momentum_p1, test_output_prune, test_parity_probe | 40 passed | 12.07s |
| 9 | test_duckdb, test_cloud_sync | 5 passed | 1.43s |
| 10 | test_price_rows_asof, test_shares_acquisition | 78 passed | 10.67s |
| 11 | test_valuation | 86 passed | 22.10s |
| 12 | test_valuation_relative, test_historical | 51 passed | 1,614.79s ⚠⚠ far over budget |
| 13 | test_statarb_oracle | 14 passed | 0.76s |
| 14 | test_statarb_pit, test_statarb_p41 | **112 passed, 1 failed** | 30.04s ⚠ (D2) |
| 15–17 | test_statarb_p42 / p43 / p44 | 22 / 17 / 22 passed | 0.52s / 4.20s / 1.32s |
| 18 | test_export | 5 passed | 1.18s |
| 19 | test_ingestion | 6 passed | 0.30s |
| 20 | test_marketdata | 57 passed (46 `DeprecationWarning`s, D9) | 11.52s |

A single `python -m pytest tests/unit -v` is therefore **not** a <30s check (chunk 12
alone is ~27 min). `tests/integration/` contains only `__init__.py` (no tests).

## 8. Data flow, storage, scoring, TTM, labels, LLM packs

- **Data-flow file list** (README §Data flow): every named file exists —
  `sec/client.py`, `sec/mappings.py`, `ingestion/pipeline.py`, `ingestion/bulk.py`,
  `fundamentals/normalize.py`, `fundamentals/periods.py`, `fundamentals/metrics.py`,
  `fundamentals/classification.py`, `ranking/scorer.py`, `valuation/`,
  `reporting/export.py`, `reporting/llm_pack.py`, `storage/duckdb.py`, `cli.py`. ✅
- **DuckDB tables** 📦: all claimed tables present (`companies`, `raw_facts`,
  `normalized_facts`, `fundamental_metrics`, `factor_scores`, `ranking_results`,
  `historical_scores`, `classification_observations`, `market_prices`, `market_*`),
  plus additional governance/statarb tables (32 total) — consistent with README's
  summary wording.
- **`data/raw/`** 📦: `submissions/`, `companyfacts/`, `mappings/` exist; local file
  counts are 0 under R2 mode, as the storage section states. `data/normalized/` holds
  0 items, matching "currently unused". Loose evidence files at `data/` root
  (`conflict_census.csv`, `valuation_probe.parquet`, `p31_fullrun.log`) all present. ✅
- **`data/output/` contents** 📦: `ranking_2026-12-09.{csv,parquet,json}` (CSV = 65 cols;
  Parquet = 460 cols × 1,125 rows), `ranking_latest.csv` (byte-identical, MD5-verified),
  `fundamentals_latest.parquet`, `benchmarks_latest.parquet`, `historical_scores.parquet`,
  13 `llm_pack_2026-12-09_*.json`, `daily_run_daily-20261209T112851.json`,
  `classification_audit.csv`, `classification_remediation_report.json` all present.
  `screen_results/`, `valuation_gate_*`, `stock_profile_*` were absent at verification
  start (pruned/never generated for the latest date — pruning mechanism 🔍
  `reporting/housekeeping.py`, tests pass) and were **regenerated by the executed
  commands in §6**. ✅ with D6 note.
- **`reports/`** 📦: 7 `longshort_report_<date>.md` files (latest 2026-12-09) and
  `daily_2026-11-26/` bundle (daily-run JSON + LLM packs) present. ✅
- **Scoring steps 1–8** 🔍✅: `_winsorize` (`scorer.py:35`, bounds `:100-102` from
  config 0.05/0.95), `_percentile` (`:44-78`, 0–100), inversion (`:286`), neutral-50
  fill (`:288`), group → composite weighted means, data-quality/confidence penalty
  (`ranking.yaml` confidence model; `test_ranking`/`test_data_quality` pass).
- **TTM functions** 🔍✅: `classify_period` (`periods.py:77`), `derive_quarter` (`:107`),
  `build_ttm` (`:168`) all exist with the documented semantics; `test_periods` passes;
  183-day staleness rule at `metrics.py:175`.
- **Sector/industry labels** 📦🔍: P2.0 peer_group = industry (reclassify SQL
  `cli.py:884`), SIC path retained for P1.0; scoring is cross-sectional (no sector
  rescaling in `scorer.py`). DB evidence in §3.
- **Interpretation packs** 📦: structure verified in §4 (prompts, metadata, cap 25,
  strengths/weaknesses from top/bottom group scores); templates in
  `config/llm_prompt.txt` present.

### Limitations (§Limitations) — spot checks

| Caveat | Verdict |
|---|---|
| Classification depends on feed; absent → `Unknown`, not guessed | 📦 17 Unknown-sector / 12 Unknown peer_group rows remain in Dec-09 snapshot |
| XBRL mapping best-effort + keyword fallback | 🔍 `normalize.py:97-206` |
| TTM needs quarterly data, else annual fallback | 🔍 `metrics.py:264` branch; `test_periods` passes |
| Gross profit missing for some (e.g. banks) | 📦 Dec-09 `gross_margin` NULLs: Financial 154/160, Utilities 36/38, Real Estate 52/56; overall coverage 445/1,125 (39.6%) per `validate` |
| Bulk-SEC extracts not yet loaded into pipeline | 🔍 `ingestion/bulk.py` download/extract only; no loader into DuckDB found |
| PIT enforced by filed dates ("after market close") | 🔍 `metrics.py:102` |

## 9. Not run (with reasons)

| Item | Reason |
|---|---|
| `ingest`, `ingest-bulk`, `prices`, `classification-reconcile/-sync` | Network (SEC / yfinance / Flight server); `prices` ≈20 min by design |
| `normalize`, `metrics`, `rank`, `pipeline`, `daily`, `historical` (command), `classification-import`, `reclassify` | Mutate DuckDB / R2 and/or exceed 30s on the full universe |
| `pip install -e ".[dev]"`, fresh `venv` creation | Mutates the Python environment |
| `longshort_report.py --publish`, firing scheduled tasks | Performs git commit/push / starts production runs |
| Abbreviations & license prose | No executable content to verify |

## 10. Discrepancies & doc drift

### D1 — ⚠ Functional bug: default-date `screen` / `stock-profile` exit 1 (outputs still written)
- Reproduction (venv python):
  - `python -m stock_fundamental.cli stock-profile --ticker AAPL` → profile printed,
    `stock_profile_AAPL_2026-12-09.txt` written, then
    `TypeError: Cannot compare Timestamp with datetime.date` at
    `reporting/housekeeping.py:59`, exit **1**.
  - `python -m stock_fundamental.cli screen` → all 9 screen CSVs + summary written,
    same crash at `cli.py:393`, exit **1**.
  - With explicit `--date 2026-12-09` both commands exit **0** (text and JSON profile
    formats verified; JSON file written).
- Root cause: `cli.py:336` (screen) and `cli.py:419` (stock-profile) use
  `latest if isinstance(latest, date) else latest.date()`. A `pd.Timestamp` passes
  `isinstance(..., date)`, is kept, and then fails the `<` comparison against the
  `date` returned by `_embedded_date` (`housekeeping.py:41,59`).
- Unaffected: `export` (`export.py:450` passes `_date.fromisoformat(...)`) and `daily`
  (`cli.py:842`, `date.fromisoformat(...)`) — both use pure `date` objects.
- Impact: the README's literal examples `screen --date <date>` and
  `stock-profile --ticker AAPL` — the former is safe, the latter (no `--date`, as in
  README §Commands/§Usage) **fails with exit 1** after producing correct output.
  Scheduled automation does not use these commands, so production is unaffected.
  *(Fix not applied — verification only.)*

### D2 — ✅ RESOLVED (P5-GATE): statarb AM23 CMG case vs production corpus
- **Resolved 2026-12-14** (`b9b46cc`): test renamed to
  `..._aapl_ge_cmg_and_arqt_fail_closed` and updated to assert CMG's
  confirmed factor-50 conversion; ARQT carries the fail-closed leg.
- `tests/unit/test_statarb_p41.py::test_am23_real_data_split_execution_regressions_aapl_ge_and_cmg_fail_closed`
  fails: the test asserts CMG's 50:1 split stays unconverted (corpus fail-closed,
  `conversion_applied == False`), but current production data yields
  `{'ticker': 'CMG', 'factor': 50.0, 'conversion_applied': True, …}`.
- The test reads local production artifacts (`data/output/statarb/price_panel.parquet`,
  pit regime) and skips if absent, so it is data-dependent rather than fully offline.
- Either the test expectation is stale (CMG event since curated into the confirmed
  corpus) or the conversion logic/data regressed — needs maintainer adjudication.
  This contradicts the README Testing section's implied "suite passes offline" only
  for this one production-data test; the other 892 unit tests pass.

### D3 — `pipeline` equivalence line is stale (README:237-238)
README says `pipeline` = `validate-config → ingest → normalize → metrics → rank → export`.
Actual `_cmd_pipeline` (`cli.py:471-619`) additionally: pulls facts/mappings/database
from R2, runs the P3.1 prices stage (unless `--skip-prices`), runs valuation merge,
validates securities/classification/benchmarks/provenance/data-quality after rank
(failing the command if invalid), then exports, housekeeps/compacts the DB, and cleans
stale raw cache. Even the CLI help (`cli.py:1159`) describes
`validate→ingest→normalize→metrics→rank→validate→export`, which also differs from the
README line. **Doc drift; behavior is richer than documented.**

### D4 — `statarb` command undocumented
CLI exposes a 23rd command `statarb` (P4.0 stat-arb/CSER research module,
`cli.py:899ff,1217-1230`) plus `config/statarb.yaml` and 6 test files (1 failure, D2).
README never mentions it. Omission, not a false claim.

### D5 — Scheduled daily task: last run terminated mid-run (README monitoring text accurate)
- `FundamentalRanking-Daily`: `LastTaskResult = 1073807364` (terminated mid-run per
  the README's own gloss), `NumberOfMissedRuns = 0`.
- `check_daily_job.py` output: last run **2026-12-10 13:56:31 → 14:16:41 (20m10s)**,
  "no summary block — run may have died mid-step", steps seen: `prices` only.
  Latest DB snapshot remains 2026-12-09; no `daily_run_*.json` for 2026-12-10.
- The last *completed* run (2026-12-09) is fully PASS (§3). The 13:56 start (vs the
  06:00 trigger) indicates a manual/retried start that day. Per README rules this is
  recoverable via `daily --date 2026-12-10 --skip-prices --skip-classification`
  (flags verified) or by skipping the day entirely.

### D6 — Artifacts absent at verification start, explained by pruning
`data/output/screen_results/` was empty and no `valuation_gate_*` / `stock_profile_*`
files existed for the latest snapshot; `data/raw/sec/bulk/` did not exist. All three
are consistent with documented behavior (prune-on-write retention,
`housekeeping.py`; bulk dir created on demand, `bulk.py:25`) and the underlying
commands/tests pass — but a reader checking the output directory against the README
storage table immediately after a daily run would not find them until the respective
command is run (as done here).

### D7 — "Raw SEC files are cached permanently" vs R2 mode
Features list says the raw cache is permanent; storage section (correctly) says that
with `*_mode: "r2"` local caches are usually empty between runs. Locally
`data/raw/companyfacts/` holds 0 files. Wording inconsistency within the README;
behavior matches the storage section.

### D8 — Universe arithmetic is unexplained (clarification, not a contradiction)
Config universe = 1,220 tickers; DuckDB `companies` = 1,133; ranked = 1,125
(`validate` report: 8 companies not ranked with no metrics — BOBS, CPER, EQR, HMH,
SPCX, TRAX, XOM, XPRO). README only ever claims snapshot sizes (1,125), which verify.

### D9 — Test-suite duration & deprecation warnings
- `python -m pytest tests/unit -v` as a single command takes far longer than any
  30s check (chunk 12 alone: 1,614.79s; chunks 5 and 14 also exceeded 30s).
- `DeprecationWarning: datetime.datetime.utcnow() is deprecated` from
  `marketdata/runner.py:108,231` and `scripts/prices_parity_probe.py:519`
  (46 warnings in `test_marketdata` run). Forward-compatibility note only; no
  README claim affected today.

### D10 — Minor omissions
- README config table lists 7 files; `config/` also contains `screens.yaml` (9 screens —
  verified used by executed `screen`), `statarb.yaml`, `event_evidence.yaml`,
  `fact_adjudications.yaml`, `issuer_classes.yaml`, `yahoo_peer_equivalence.yaml`,
  `sic_descriptions.csv`.
- LLM packs include an `_unknown.json` sector pack beyond the documented
  `_all` + per-sector pattern.
- `valuation_gate` filenames use `YYYYMMDD` (no hyphens): `valuation_gate_20261209.md`.
- `stock-profile` writes only the requested format's file (`.txt` **or** `.json`),
  matching the `{txt,json}` notation.

## 11. Bottom line

The README is substantively accurate: methodology, P2.0 delivery numbers, OD4 status,
scoring/TTM/classification machinery, storage layout, and automation all verify
against code, tests, artifacts, and the live database. **Actionable findings, in
priority order:** (1) fix the D1 default-date prune crash in `screen`/`stock-profile`
(`cli.py:336,419`); (2) adjudicate the D2 statarb CMG test-vs-corpus drift;
(3) update the `pipeline` equivalence line (D3) and document `statarb` (D4);
(4) investigate the terminated 2026-12-10 daily run per the README's own recovery
recipe (D5). No fixes were applied during this verification.
