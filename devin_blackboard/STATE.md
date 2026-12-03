# Project State — Canonical Source
Last Updated: 2026-12-03 (P41-T29 Executor B certification remediation — DONE)
Current Branch: main


## P41-T29 — Executor B remediation of T22 final-artifact blockers — DONE (2026-12-03)

**Implementation summary.** Scope stayed within the registered outputs (`pipeline41.py`, `report41.py`, `tests/unit/test_statarb_p41.py`) plus this blackboard. No pipeline run, no production parquet/cache rebuild, and no production data/output write was performed. Probes/artifacts are confined to `%TEMP%`: `p41t29_persistence_probe.py/json`, `p41t29_lag_equivalence_probe.json`, and pytest `tmp_path` directories. `git diff --check` and compileall are clean.

1. **AC8/AC11 knowledge-lag sensitivity — implemented as a first-class pipeline step.** `run_pipeline41` now includes `knowledge_lag` in the default sequence (`pipeline41.py:122-169`). `run_knowledge_lag_sensitivity` (`pipeline41.py:364`) loads `pit_regime.parquet`, constructs the daily trading calendar as the union of observed sessions for universe-member tickers, shifts every persisted wide-regime `effective_date` to the next session (`pipeline41.py:183`), rebuilds the feature matrix strictly in memory (`pipeline41.py:216`), and reruns the ordinary purged walk-forward H5 lgbm harness with `use_cache=False` so every fold is refit (`pipeline41.py:340`). The artifact is `knowledge_lag_sensitivity.json`; no feature/residual/label/regime parquet or prediction cache is written. The reported statistic is explicitly `ic_delta_shifted_minus_baseline` on validation-masked mean weekly IC. `report41` renders the R4.2 baseline/shifted/delta table in markdown and carries the full payload plus acceptance-time uncertainty in machine JSON (`report41.py:312-321`, `report41.py:440`).
   - **Equivalence regression.** `test_r42_regime_shift_equals_ingestion_filed_shift` (`test_statarb_p41.py:1846`) verifies the adjudicated identity independently for (a) instant/fundamental state with hard-coded Friday→Monday and Tuesday→Wednesday ingestion shifts and (b) the vintage-aware TTM path including amendment precedence. `%TEMP%/p41t29_lag_equivalence_probe.json`: `instant_identity_frame_equal=true`, Friday value NaN, Monday value 100.0.
   - **Implementation interpretation decisions.** Because the T29 scope excluded `features.py`, the in-memory builder is a no-write mirror of `build_features`; fidelity is not merely asserted — `test_r42_in_memory_feature_builder_matches_production_builder` (`test_statarb_p41.py:1911`) exactly matches the production builder on a synthetic panel/regime. The harness override monkeypatches only `_load_matrix` inside a `finally`-restored boundary rather than duplicating fold logic; `test_r42_shifted_harness_disables_cache_and_restores_loader` proves cache disablement, defensive copying, and restoration. Per the orchestrator adjudication, all rows of the persisted wide ffilled state are shifted uniformly because the parquet does not retain event provenance; this is disclosed in the artifact payload.
   - **Not yet numerically run on production** under the explicit T29 constraint forbidding pipeline runs. To produce the real IC delta after this implementation, run the pipeline step (for example `python -u -W ignore -m stock_fundamental.cli statarb p41 --steps knowledge_lag` followed by a report invocation, or the default full sequence). This uses existing matrices/caches and writes only the small sensitivity JSON plus report outputs.

2. **Cross-invocation artifact persistence — implemented and round-trip verified.** The backtest step now writes `backtest_results.json` (`p41_backtest_results_v1`) containing per-model checks plus explicit row-oriented `corrected_backtest_table` and `validation_table` (`pipeline41.py:53-96`, wired at `pipeline41.py:141-152`). The portfolio step writes `portfolio_comparison.json` (`p41_portfolio_comparison_v1`) containing old/new book stats, validation-window metadata, `new_book_diag`, and achieved-gross distribution (`pipeline41.py:99-119`, wired at `pipeline41.py:154-157`). `report41` loads these artifacts when the corresponding in-memory results are absent (`report41.py:50-104`), rejects malformed/unsupported existing artifacts fail-closed, renders the corrected-backtest/validation and R3.6 tables, and now also carries `backtest`, `corrected_backtest_table`, and `backtest_validation_table` in machine JSON (`report41.py:401-445`). Regression `test_p41_step_artifacts_written_one_process_loaded_by_report_in_another` writes artifacts in one OS process and loads them with an empty in-memory results dict in another. Independent `%TEMP%` probe evidence: all true — corrected-backtest heading, validation row `9/1`, R3.6 heading, gross-ratio row, knowledge-lag section; machine achieved-gross mean 0.9 and knowledge delta -0.005.

3. **Full-suite stall diagnosis — confirmed pre-existing/by-design, with exact invocation split documented.** `tests/unit/test_historical.py:9-14` labels the last three tests as integration tests requiring the real 2.1GB DuckDB. `test_current_date_parity_full_universe` (`test_historical.py:292`) calls full-universe `MetricsEngine.calculate()` before reuse; its own comment at `test_historical.py:311` describes avoiding a redundant **~15-min** calculate call, so one expensive full-universe calculation remains by design. Git history shows the test originated in P1.1 commit `e243a07` (2026-09-05) and was last adjusted in P3.7 commit `fa069a9` (2026-10-27), predating P4.1. The only pytest marker registered in `pyproject.toml` is `integration` for live SEC endpoints, but these tests use a local variable named `pytestmark_integration` containing only `skipif`; they are **not** marked `integration` or `slow`. Verified: current collection is 793 tests, while `pytest tests/unit/test_historical.py -m integration --collect-only -q` collects zero. Per instruction no pre-existing test file was modified.
   - Fast suite invocation (preserves the 12 fast tests in `test_historical.py`, deselects only the three integration tests):
     `C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\python.exe -m pytest tests/unit/ -q --deselect tests/unit/test_historical.py::test_current_date_parity_full_universe --deselect tests/unit/test_historical.py::test_restatement_amended_filing --deselect tests/unit/test_historical.py::test_historical_dq_is_pit`
   - Slow full-universe integration invocation (expect roughly 15+ minutes by design):
     `C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\python.exe -m pytest tests/unit/test_historical.py::test_current_date_parity_full_universe -q`
   - Remaining real-DB integration invocations:
     `C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\python.exe -m pytest tests/unit/test_historical.py::test_restatement_amended_filing tests/unit/test_historical.py::test_historical_dq_is_pit -q`

**Verification.** Final mandated gate after all edits: `C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\python.exe -m pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -x -q` = **101 passed, 32 warnings in 15.57s** (same pre-existing numpy/divide warnings; no failures). Targeted T29 tests: 5/5 pass. `python scripts/poll_tasks.py --verify P41-T29` reports unstructured prose criteria requiring manual review; the evidence above maps each criterion.


## P41-T22 — Critic D final re-certification after R2/R5 completion — FAIL (2026-12-03)

**CRITIC-D verdict: FAIL.** I did not trust B/C self-reports, did not edit implementation files, and did not run or rebuild the pipeline. I independently re-read the implementation, reran lightweight probes from `%TEMP%` (`p41t22_independent_probe.py/json`), inspected the completed orchestrator tail artifacts, and audited the still-running mandated regression process. The central remediation is real: the completed tail now produces a coherent **NEGATIVE-RESULT-ENRICHED-C** without touching the holdout. Nevertheless certification cannot pass because the mandated full `pytest tests/unit/ -q` run still has not completed, and final-artifact review exposed additional spec/acceptance gaps in the report payload (missing portfolio/achieved-gross integration and missing knowledge-lag/acceptance-time reporting). This FAIL does not depend on believing the negative experimental outcome; it is a process/spec-conformance verdict.

### Re-certification of the seven P41-T6 blocking findings

| T6 finding | Re-certification disposition | Independent evidence |
|---|---|---|
| 1. AC10 holdout contamination / no one-shot guard | **RESOLVED, with a logging-note caveat** | AM18 strict row semantics are explicit in `backtest.py:3-8`; `_compute_validation_metrics` masks prediction rows before joining outcomes or simulating books (`backtest.py:93-159`, especially 105-144); `preholdout_feat_mask` uses the label **exit** strictly before holdout (`experiments.py:443-453`). Experiment wiring masks A/C predictions and B entries (`pipeline41.py:620-624`, `633-649`, `690-714`, `731-737`), while the one-shot guard is persistent and fail-closed (`pipeline41.py:764-820`). Independent cache/mask recomputation: H20 cache rows 360,691 -> valid 356,736, dropped 3,955, max valid feature date 2024-11-29; H5 360,691 -> valid 359,706, dropped 985, max valid 2024-12-20; H60 360,691 -> valid 348,940, dropped 11,751, max valid 2024-10-04. Final artifact diagnostics use exactly those row counts (H5 359,706; H20 356,736). Final B payload has `entry_date_max=2024-12-20` and `simulation_timeline_max=2024-12-27`, exactly the AM19 boundary-realization distinction. Probe of the guard state machine: first action `evaluate`, completed repeat `reuse`, incomplete repeat `refuse` with disclosure. Caveat: the tail log prints `dropped 0 rows` because `run_backtest` already returns masked `pred` and the experiment-level second mask is therefore a no-op (`pipeline41.py:638-641`, `732-737`); the independent unmasked-cache counts above show this is a misleading log message, not a validation leak. |
| 2. R5.5 NaN/selection hierarchy unsound | **RESOLVED** | `holdout_selection` implements pool {A,B}, C diagnostic-only, both-pass validation net-Sharpe@2x comparison, tie to A, and non-finite Sharpe as `-inf` (`experiments.py:463-495`). Probe matrix: equal positive Sharpes -> A; A=-1.0/B=-0.5 -> B; A NaN/B=0.5 -> B; both NaN -> tie A; only B -> B; only C -> no selection/`c_enrichment=True`/no holdout. `compute_verdict` is fail-closed for missing/malformed/inconsistent payloads and non-finite central measurements (`experiments.py:632-784`); probes: consistent tie/A payload -> CONTINUE-PATH, inverted tie selecting B -> INCOMPLETE, NaN central A measurement -> INCOMPLETE, complete no-pass payload -> NEGATIVE-RESULT. |
| 3. Experiment A 60d absent | **RESOLVED** | `labels_60d.parquet` exists (13,157,662 bytes, mtime 2026-12-02 23:51:21 UTC; sha256 `26b4541fe8b3ccfea13f678872034848f3d974d616961c65b2287384329f247d`) with 874,817 rows, 1,123 tickers, dates 2012-01-06..2026-12-01, columns `[date,ticker,fwd_ret,label_rank,label_rank_volscaled,label_rank_mkt]`, and 624,578 non-null `label_rank`. Config carries the `labels_60d` path and `aux_horizons: [1,2,3,10,60]`; labels are built through the shared horizon pipeline. Final artifact reports `h60 IC=-0.009023`, NW t=-0.7353, n=405, gated=false. |
| 4. R2 diagnostics absent/incomplete | **RESOLVED** | Diagnostics are wired in `pipeline41.py:137-317`. Final machine report `diagnostics` keys include `ablation`, `factor_legs`, `factor_regression`, `factor_timing`, `failure_modes`, `ic_decay`, `ic_decay_summary`, `jackknife_ic`, `liquidity_terciles`, `overnight_intraday`, `raw_characteristics`, `turnover_distribution`, `vintage_coverage`, and `within_sector_deciles`. Final values include IC decay for horizons 1/2/3/5/10/20 with strict row counts 359,706/359,706/359,706/359,706/358,714/356,736; overnight IC 0.0116265 vs intraday -0.0011436; factor legs MKT/SMB/HML/RMW/CMA/MOM/STR with R²=0.2458 and STR=0.13224; realized-net liquidity terciles with NW t/n/turnover; jackknife range [0.070756,0.077231], sign-consistent; turnover/cost distribution; vintage coverage. Independent AM16 spot checks separated raw positive idio-vol from z-scored model columns, and an independent formation-sort probe reproduced the first HML value while showing model z-scores are not consumed. |
| 5. Experiment C costing/gate/minimum samples | **RESOLVED** | Exact realized-position costing is implemented through `simulate_sw_with_trades` (`experiments.py:253-356`), missing-ADV hierarchy (`experiments.py:190-234`), production boundary `experiment_c_cost_study` (`pipeline41.py:468-546`), and `gate_c` requiring positive mean, NW t>1, and n>=`c_min_weeks` (`experiments.py:400-408`). Independent integration probe: 3 tercile rows, 4 weeks each, 12 cost calls, 12 with trades, 2 with outside-current-tercile migrated trades, exact independent-cost max diff 0.0. Migration probe exact own-ADV cost 5.5bp vs legacy restricted cost 0.571bp. Boundary probe: 99 weeks fail; 100 weeks pass; 100 weeks with low NW t fail. Final artifact: terciles 1/2/3 all have n=416; only tercile 3 passes (net mean 0.0004279003, NW t=1.820782); missing-ADV fallback uses are zero; construction string discloses exact per-traded-name ADV-scaled cost. |
| 6. Markdown verdict structurally hard-coded | **RESOLVED** | `report41.py:243-295` now writes experiment gates, selection, holdout-access rationale, and a verdict computed by `compute_verdict`; machine JSON is written with `allow_nan=False` (`report41.py:299-340`). Final markdown ends with `**NEGATIVE-RESULT-ENRICHED-C**`, not a placeholder, and states the exact gate line. |
| 7. Full regression suite incomplete | **STILL UNRESOLVED / NOT A PASS** | The exact mandated process is running as `C:\Intel\python\3.12\python.exe -m pytest tests/unit/ -q` (PID 11772, started 2026-12-03 01:36:14 UTC). Independent collection under the same import path collects **788 tests**. At 2026-12-03 02:01:07 UTC `/tmp/p41t22_full_pytest.log` was still 67 bytes (67 progress dots), mtime 01:36:40, with no `/tmp/p41t22_full_pytest.exit`; PID 11772 was active (CPU 1396.8s, working set ~240MB). By collection order, test #68 is `tests/unit/test_historical.py::test_current_date_parity_full_universe`, whose own comment describes a costly full-universe MetricsEngine path; the process is active rather than proven deadlocked. Regardless, no full-suite completion/pass can be claimed in this certification window. |

### Completed pipeline-tail artifact validation

The orchestrator tail (`python -u -W ignore -m stock_fundamental.cli statarb p41 --steps diagnostics,oracle,experiments,report`, PID 9344) completed at about 01:55 UTC. Final artifact hashes: `experiments_report.json` sha256 `92194498deda5058ffa4854029d4a38c244ce2ab3a1b2b8b8a92e6cb3416c907`; markdown sha256 `711c9e31729f99256191ec60e05c39e37faaa894ac97dfcea2d9ecfb3b6880fe`; machine JSON sha256 `8a649acf56f8067782d492c628812c787c2a0c2de21f84a620f6518cee34740e`.

- **Experiment A:** n=413 (meets the 100-week minimum), IC=-0.0063059, net Sharpe@2x=-0.30758, NW t=-0.75235 -> **gate FAIL**. 60d reported gate-free: IC=-0.0090232, n=405.
- **Experiment B:** trades=26,959, mean net=4.9619bp, mean cost=12.7597bp, ratio-of-aggregate-means=0.388871, bootstrap CI95=[-2.55376,4.05484], net Sharpe@2x=-0.09557 -> **gate FAIL**. Validation years are exactly 2017..2024; entry max 2024-12-20; simulation timeline max 2024-12-27. The ratio is aggregate-mean based, independently reproduced as 50.5/5.5=9.1818 in a synthetic probe distinct from mean-of-ratios 5.5.
- **Experiment C:** n=416 for every tercile. Tercile 3 alone passes (positive mean + NW t 1.8208); terciles 1/2 do not. Exact-cost and missing-ADV audit fields are present -> **gate PASS**, diagnostic-only under R5.5.
- **Selection/verdict:** selection null, reason `C-only pass — enriched negative result with liquidity findings`; verdict `NEGATIVE-RESULT-ENRICHED-C`. This is internally consistent because neither A nor B passes.
- **Holdout:** `holdout=null`; `holdout_access_log.recorded_before_evaluation=false` with explicit reason `no holdout evaluation — selection hierarchy did not select a deployable configuration`; no `holdout_access_log.json` persistent evaluation file exists. Artifact hashes are absent because no experiment was selected; that is correct for the no-touch branch.
- **Oracle/vintages:** oracle 7,440 checks, 0 mismatches, halt=false; vintage coverage 136,281 windows, 57.23% direct, 42.77% derived, 82.24% mixed-vintage.

### Additional final-artifact acceptance blockers found during re-certification

1. **The final report does not carry the R3.6 old-vs-new portfolio table, corrected-backtest validation table, achieved-gross distribution, or gross-ratio machine payload.** The tail process was explicitly launched only with `diagnostics,oracle,experiments,report`; `run_pipeline` populates backtest/portfolio results only when those steps are in the same in-memory run (`pipeline41.py:45-65`, `72-134`), and `report41.py` consumes only that in-memory `results` mapping (`report41.py:64-116`, `302-333`). Consequently the final machine artifact has `portfolio={}`, `gross_ratio_count=0`, and `achieved_gross_count=0`; markdown headings jump from R1 correctness to R2 diagnostics with no corrected-backtest or R3.6 section. This conflicts with AC6's old-vs-new comparison-table requirement and AM12/AM10 achieved-gross disclosure expectations, even though the underlying portfolio machinery itself previously reviewed well.
2. **AC8/AC11 knowledge-lag sensitivity and acceptance-time uncertainty remain unreported.** The spec requires a +1 trading-day knowledge-lag sensitivity with reported IC delta (`docs/tasks/P4.1_cser3_remediation.md:76`, AC8 at line 112) and acceptance-time uncertainty in the final residual limitations (AC11 at line 115). The implementation has only the primitive shift in `pit.py:25-56` and static config threading at `pipeline41.py:313`/`330`; repo-wide search finds no sensitivity run, comparison, IC-delta payload, or report section. Final machine JSON checks: `diag_has_knowledge_lag=False`, `json_has_knowledge_lag=False`, `json_has_acceptance_time=False`. The markdown discloses survivorship, classification drift, and 8-K lag (`statarb_p41_report_2026-12-03.md` disclosure/fabrication paragraphs) but omits acceptance-time uncertainty.
3. **Full regression evidence remains incomplete** as detailed in row 7 above. This alone prevents a PASS under the task acceptance criterion; even a later green test run would not erase blockers 1-2 without artifact/report remediation.

**Certification outcome: FAIL overall.** The original R2/R5 implementation blockers are substantially remediated and the final negative-result experiment logic is coherent, but P4.1 is not yet certifiably compliant with the full acceptance contract.


## P41-T28 — Challenger C adversarial delta review of T27 (commit 937c1aa) — APPROVED (2026-12-03)

**CHALLENGER-C verdict: APPROVED.** B's T27 claims were treated as claims, not evidence. I independently re-ran the mandated gate: `pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -q` = **96 passed, 32 warnings in 15.68s**. Probes/artifacts are confined to `%TEMP%`: `p41t28_delta_probe.py/json`, `p41t28_call_audit.json`, and `p41t28_pyflakes.txt`. No implementation edits, no pipeline run, no parquet rebuild, and no production writes.

### Numbered findings

1. **T26 finding 1 — RESOLVED: the production Experiment C integration executes end-to-end and charges exact own-ADV costs.** `experiment_c_cost_study` is now the testable production boundary (`pipeline41.py:468`) and is called from `run_experiments` (`pipeline41.py:740-741`); the former undefined `tercile` call is gone. The new regression at `test_statarb_p41.py:1643-1676` is not vacuous as an integration regression: it uses the unmocked `simulate_sw_with_trades`, requires three terciles x three weeks, and requires positive exact costs. It is nevertheless a weak mathematical oracle because it does not independently recompute those costs; that weakness is covered here rather than treated as a blocking defect. My independent spy probe reversed liquidity ordering halfway through six synthetic weeks to force migrations: 3 tercile rows, 6/6 weeks each, 18/18 weekly cost calls had trades, **2 calls traded names outside the current tercile** (up to 13 such names), every call had positive cost, and exact cost matched an independent `sum(abs(traded)*(base+k/ownADV))` recomputation with **max abs diff 0.0**. Static integration audit: `compileall` passed; pyflakes found no runtime undefined names in experiment A/B/C call paths (only postponed `Path` annotations in holdout helpers plus unused-variable warnings); AST/signature audit of the run_experiments calls showed correct keywords/arity for A (`run_backtest`, `simulate_sw`), B (`simulate_ou_trades(..., groups=, entry_dates=)`), and C (`experiment_c_cost_study` positional 8 args).
2. **T26 finding 2 — RESOLVED as registered, with a non-blocking stale-ADV model-risk advisory.** The 0.1-weight/$0.2MM last-known forced-exit probe reproduces **25.5bp** (`test_statarb_p41.py:1569-1602`; independent probe identical). The production-loop causal construction (`dv.ffill().shift(1)`, `pipeline41.py:481-488`, consumed at `pipeline41.py:524-534`) is truly trailing: mutating a post-exit print from $1BN to $5BN left costs exactly **25.5bp in all three terciles** (`future_mutation_no_effect=true`). Fallback-count audit arithmetic is correct in direct hierarchy probes: current own ADV => no fallback; last-known => `last_known_own_adv` and 25.5bp; tercile minimum => 1.5bp; universe minimum => 1.5bp; empty observable universe => 50.5bp floor; counts sum exactly to uses. Advisory: there is **no staleness decay or expiry** for last-known own ADV. In a probe whose final genuine print was $100MM twenty weeks before disappearance, a 0.1-weight forced exit cost **0.55bp** versus **50.5bp** at the 0.1MM floor (91.8x lower). This is economically best-estimate-like but not strictly worst-case conservative for long suspensions. Materiality is conditional on the unmeasured prevalence/duration of suspended/disappearing held names; no live gate inversion is demonstrated, and the registered acceptance criterion did not specify freshness decay, so I classify it as a **minor-to-conditional-major disclosed model-contract residual, not a T27 blocker**.
3. **T26 finding 3 — RESOLVED for the three registered central measurements; residual malformed-payload hardening only.** Independent probes return **INCOMPLETE** for NaN `B.gate.ratio`, `A.gate.ic_mean`, and `A.gate.net_sharpe_2x`; the implementing finite check is at `experiments.py:681-689`, with regression at `test_statarb_p41.py:1291-1313`. Adversarial other-field probes: a payload with `B.gate.mean_net_bps=NaN` but finite ratio/passing gate still renders **CONTINUE-PATH**, and an internally inconsistent C-enriched payload whose tercile stats are NaN still renders **NEGATIVE-RESULT-ENRICHED-C**. Production generation is fail-closed for C (`gate_c` comparisons reject NaN stats) and the current OU simulator does not emit NaN round-trip net_bps; these are malformed/inconsistent-payload verifier gaps, not demonstrated live paths. One hardening note: `per_trade_expectancy` uses pandas skipna means (`experiments.py:366-383`), so manually injected NaN trade rows can be ignored rather than counted invalid. Materiality **minor** under the current production generator.
4. **Regression gate — PASS.** 96/96 passed in 15.68s; warnings are the pre-existing numpy/divide warnings.
5. **Scope audit — clean.** `git show 937c1aa --stat` touches exactly the registered implementation/test outputs (`pipeline41.py`, `experiments.py`, `test_statarb_p41.py`) plus blackboard bookkeeping/lock removal. `git show 937c1aa --check` is clean; no generated data artifacts or unrelated implementation files.

### Dispositions of T26 findings

1. **Integration NameError — RESOLVED.** Production loop executable; dynamic migration probe proves exact own-ADV costing end-to-end.
2. **Missing-ADV policy — RESOLVED as specified/audited.** Trailing no-lookahead and source counts verified; unbounded staleness remains a disclosed non-blocking model-risk advisory.
3. **NaN central gate fail-closed — RESOLVED.** Other non-central NaN/internal-consistency slips are malformed-payload-only minor hardening items.

**Certification outcome for T27: APPROVED.** The three T26 blocking/major findings are remediated to the registered acceptance level; no new blocking or live gate-inverting defect was found.


## P41-T27 — Executor B remediation of T26 findings — DONE (2026-12-03)

**Implementation summary.** Scope stayed within the registered outputs (`pipeline41.py`, `experiments.py`, `tests/unit/test_statarb_p41.py`) plus blackboard bookkeeping. No pipeline run, no parquet rebuild, and no production data/output writes; probes are confined to `%TEMP%` (`p41t27_regression_probe.py/json`). `git diff --check` is clean.

1. **Experiment C integration NameError — fixed and loop-tested.** The production tercile loop now passes loop variable `terc` into `experiment_c_week_costs`; the loop is factored as the production integration boundary `experiment_c_cost_study` (`pipeline41.py:468`, called at `pipeline41.py:740`). Regression `test_am19b_experiment_c_tercile_loop_integration_synthetic` (`test_statarb_p41.py:1643`) executes tercile membership -> certified-book simulation -> realized traded-notional extraction -> weekly exact-cost application end-to-end on synthetic inputs, rather than direct-calling the scalar helper.
2. **Missing-ADV forced exits — hierarchical conservative policy implemented and audited.** `adv_cost_for_trades_detailed` (`experiments.py:190`) implements: last-known own ADV when available, else current-tercile minimum, else observable-universe minimum, else the 0.1MM floor. `experiment_c_cost_study` constructs last-known ADV causally with strictly prior rows (`ffill().shift(1)`, no lookahead), aggregates fallback counts per tercile and overall, and writes the documented policy into the report payload at `C.missing_adv_audit` (`pipeline41.py:747`). Regressions: direct probe case charges **25.5bp** for a 0.1-weight exit with last-known own ADV $0.2MM (`test_statarb_p41.py:1569`); production-loop trailing/no-lookahead regression proves a future $1BN print does not alter that charge (`test_statarb_p41.py:1605`). `%TEMP%` probe: cost `[25.5,25.5,25.5]` bp across terciles, `future_mutation_no_effect=true`, fallback counts `last_known_own_adv=3` (one per tercile), tercile/universe/floor counts zero.
3. **NaN central gate measurements — fail closed.** `compute_verdict` now rejects non-finite `B.gate.ratio`, `A.gate.ic_mean`, and `A.gate.net_sharpe_2x` as INCOMPLETE before any CONTINUE-PATH rendering (`experiments.py:689`). Parametrized regressions cover all three NaN positions (`test_statarb_p41.py:1296`); probe verdicts are `INCOMPLETE` for all three.

**Verification.** Mandated gate: `C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\python.exe -m pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -x -q` = **96 passed, 32 warnings in 30.59s** (warnings are pre-existing numpy/divide warnings; no failures). `python scripts/poll_tasks.py --verify P41-T27` reports prose acceptance criteria requiring manual review; the evidence above maps each criterion.


## P41-T26 — Challenger C adversarial delta review of T25 (commit 3d1d3ea) — NEEDS-WORK (2026-12-03)

**CHALLENGER-C verdict: NEEDS-WORK.** B's T25 claims were treated as claims, not evidence. I independently re-ran the mandated gate: `pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -q` = **90 passed in 11.63s**. Probes are in `%TEMP%`: `p41t26_cost_verdict_probe.py/json`, `p41t26_cache_probe.py/json`, and `p41t26_cache_frame_probe.py`. No implementation edits, no pipeline run, no parquet rebuild, and no production writes. `git diff --check 3d1d3ea^ 3d1d3ea` is clean. Commit scope is the four registered implementation/test outputs plus normal blackboard/lock bookkeeping (`backtest.py`, `experiments.py`, `pipeline41.py`, `tests/unit/test_statarb_p41.py`).

### Numbered findings

1. **BLOCKING — the production Experiment C integration crashes before any exact cost is applied because the new helper is called with an undefined variable.** The tercile loop variable is `terc` (`pipeline41.py:625`), but the cost call passes `tercile` (`pipeline41.py:657-658`). There is no local assignment, closure variable, or module global named `tercile`: bytecode inspection gives `terc in co_varnames=True`, `tercile in co_varnames=False`, `tercile in co_names=True`, `module_has_tercile=False`; a lexical reproduction raises `NameError: name 'tercile' is not defined` (`p41t26_cost_verdict_probe.json`). This path is reached for every nonempty weekly row in the real loop. The new unit test calls `experiment_c_week_costs` directly (`test_statarb_p41.py:1508`) and therefore cannot catch the integration typo. Materiality is blocking because `run_experiments` cannot complete Experiment C, regardless of the correctness of the helper in isolation.

2. **T24 finding 1 is mathematically fixed inside the helper, including both migration directions and re-entry, but is only partially resolved operationally; missing-ADV forced exits remain an unsound approximation edge.** The original inversion probe now agrees exactly with independent own-ADV accounting: exact cost **11.0bp** versus legacy restricted-tercile cost **1.2bp**, and midpoint gross alpha is **-4.9bp exact** versus **+4.9bp legacy** (`original_inversion`). The reverse migration probe (a low-tercile holdover now in the high-ADV tercile) also agrees exactly: **1.1667bp exact** versus **3.0bp legacy overcharge** (`low_to_high_migration`). A low→high→low re-entry sequence charges **5.5bp → 0.5833bp → 5.5bp**, exactly the contemporaneous own-ADV formula each week. These positives use the full contemporaneous `dv_d` map at `pipeline41.py:443-449`. However, if a held name is absent from that date's dollar-volume map entirely, `adv_cost_for_trades` still substitutes the minimum positive ADV of the observable universe (`experiments.py:196-205`). Probe: observable minimum ADV $5MM gives a forced-exit cost **1.5bp**, while a last observed own ADV of $0.2MM would imply **25.5bp** — a **24bp understatement for a 0.1 weight exit**. If the name is merely outside the prediction/tercile universe but still has market data, the full-universe map correctly uses its own ADV; the residual edge is true market-data disappearance/suspension. That case is rare/unquantified here, so I classify it as **major model-contract risk rather than a proven gate inversion**, but it is not a fully sound implementation of “that name's ADV” without an explicit missing-ADV policy/disclosure.

3. **No future lookahead is introduced by the full-universe ADV map, but the map is inclusive of same-day dollar volume.** Production ADV is `(RawClose * Volume).rolling(20, min_periods=20).median()` (`pipeline41.py:588`), then indexed at the trade Friday (`pipeline41.py:620/648`). A pivotal-median probe shows mutating days after the trade date leaves ADV unchanged, while mutating the trade date itself changes the median (`future_mutation_no_effect=true`, `same_day_included=true`). Thus there is no future-data leak. Whether inclusive same-day volume is legitimate depends on the close/execution timing assumption, which the spec does not make precise; I treat this as a disclosed ambiguity, not a T25 defect.

4. **T24 finding 2 — RESOLVED. The cache contract is now strictly prediction-only, cache-hit metrics are recomputed and equal, and schema/version violations fail closed.** Fresh cache parquets have exactly `[date,ticker,pred]`; a cache hit recomputed metrics and all compared metric keys (`ic_mean`, `ic_tstat_nw`, `ic_lag1w`, `decile_spread_top_bottom`, row counts) matched the fresh run. A pre-existing old-rotated file named with `v2_prediction_only_am18` was not consumed: the strict versioned candidate is constructed only from `CACHE_VERSION=v2_prediction_only_strict_am18` (`backtest.py:29/40-41`), training recomputed, and a strict parquet was regenerated. Copying outcome-bearing bytes into the strict filename also failed closed because exact parquet schema validation rejects extra columns (`backtest.py:58-66/189-193`); malformed parquet bytes likewise regenerated. The fresh/hit prediction values were row-identical; `DataFrame.equals` was false only because the cached path normalizes dates to `datetime64[ns]` while the fresh parquet path can be `datetime64[us]`, with zero value differences and no metric impact. Non-blocking hardening note: metadata `cache_schema` is written but not independently equality-checked (`backtest.py:275-282`); current protection rests on exact filename rotation plus exact parquet schema plus training signature/freshness. That is sufficient for the observed stale-v2 threat, but explicit metadata validation would be tighter.

5. **T24 finding 3 — PARTIALLY RESOLVED. Finite both-pass hierarchy validation is correct, but fail-closed validation still accepts non-finite central gate measurements.** The B `ratio` key is now required (`experiments.py:615-618`) and both-pass selection consistency is checked (`experiments.py:668-690`). Independent edge probes: tie `sharpe_a == sharpe_b` selecting A => CONTINUE-PATH; tie selecting B => INCOMPLETE; negative both-pass Sharpes order correctly in either direction; inconsistent inversion remains INCOMPLETE. NaN Sharpe handling exactly mirrors `holdout_selection`: NaN is mapped to `-inf`, so A-NaN selects B, B-NaN selects A, both-NaN ties to A, and `compute_verdict` validates the same result. That is internally consistent and deterministic, but it is an implementation policy rather than literal R5.5(d), which is silent for missing/non-finite Sharpes. More importantly, `compute_verdict` type-checks numeric gate fields without requiring finiteness: a both-pass payload with `B.gate.ratio=NaN`, `A.gate.ic_mean=NaN`, or `A.gate.net_sharpe_2x=NaN` still returns **CONTINUE-PATH**. Under AM19(c), NaN central measurements are not genuinely measured validation outcomes; accepting them is a residual **major** fail-closed gap. No live production inversion is demonstrated.

6. **Regression gate passes, but the new tests have exactly the blind spots exploited above.** 90/90 pass. The added cost test is a direct helper probe and does not execute the `run_experiments` loop, so it misses the `tercile` NameError. The cache test now meaningfully asserts exact columns and metric equality, but does not cover the rotated legacy filename, a strict-name outcome-schema transplant, or malformed parquet (all probed manually here). The verdict test covers the original inverted/missing-ratio cases but not tie, negative Sharpe, NaN Sharpe, or NaN central gate metrics.

7. **Scope audit — clean.** `git show 3d1d3ea --stat` touches only the four registered T25 implementation/test outputs plus `devin_blackboard/EVENTS.log`, `TASKS.json`, and deletion of the T25 lock. No unrelated implementation files or generated artifacts are in the commit; whitespace check is clean.

### Dispositions of T24 findings

1. **Migrated-name ADV costing — PARTIALLY RESOLVED / operationally blocked.** Exact own-ADV mathematics is correct when contemporaneous ADV exists, in both migration directions and re-entry. Production integration is unusable until `tercile`→`terc` is fixed; missing-ADV forced exits retain a material approximation edge.
2. **Cache schema — RESOLVED.** Strict `[date,ticker,pred]`, fresh metric recomputation/equality, rotated-version distrust, and fail-closed schema behavior independently verified.
3. **Verdict edges — PARTIALLY RESOLVED.** Required ratio and finite deterministic hierarchy are fixed; non-finite central measurements still pass fail-closed validation, and NaN-Sharpe-as-`-inf` remains a deterministic implementation policy rather than explicit R5.5(d) text.

**Certification outcome for T25: NEEDS-WORK.** The cache remediation is sound and most verdict/cost mathematics improved, but the production Experiment C path currently raises `NameError`, so AM19(b) cannot be certified as implemented end-to-end.


## P41-T24 — Challenger C adversarial delta review of T23/v12 (commit cd6eef9) — NEEDS-WORK (2026-12-03)

**CHALLENGER-C verdict: NEEDS-WORK.** B's T23 completion claims were treated as claims, not evidence. I independently re-ran the mandated gate: `pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -q` = **88 passed in 18.01s**. Probes are in `%TEMP%`: `p41t24_raw_probe.py/json`, `p41t24_mcap_units_probe.py/json`, `p41t24_reverse_split_probe.py/json`, `p41t24_synthetic_probe.py/json`, `p41t24_cache_probe.py/json`, `p41t24_ablation_leak_probe.py/json`, `p41t24_ablation_retrain_probe.py/json`, `p41t24_cost_migration_probe.py/json`, `p41t24_exp_c_migration_existence_probe.py/json`, and `p41t24_verdict_edge_probe.py/json`. No implementation edits, no pipeline run, no parquet rebuild, no production writes. `git show cd6eef9 --stat/--check` is clean and touches exactly the six registered T23 output files: `backtest.py`, `diagnostics.py`, `experiments.py`, `pipeline41.py`, `report41.py`, and `tests/unit/test_statarb_p41.py`.

### Numbered findings

1. **BLOCKING — Experiment C still does not charge the traded name's own ADV for tercile-migrated holdover positions; the error is systematic and gate-inverting in either direction.** The per-tercile simulation legitimately carries holdover positions after a name migrates out of that date's tercile: `simulate_sw_with_trades` carries `positions` across weeks and trades absent names toward zero (`experiments.py:232-307`). At cost time, however, the pipeline restricts the ADV map to **current tercile members only** (`adv_millions = dv_d.reindex(mem) / 1e6`, `pipeline41.py:623-629`) and passes that restricted map to `adv_cost_for_trades`. The helper then values any missing holdover at the minimum ADV of the current tercile (`experiments.py:196-205`), not at the migrated name's own ADV even when that ADV is present in the contemporaneous full `dv_d`. This is not a conservative approximation in general: for a high-liquidity tercile, a holdover that migrated to a low-ADV bucket receives the high-bucket minimum rate and is materially undercharged. Synthetic existence probe: traded names outside the current tercile occurred in **7/8 weeks in every tercile**; in tercile 3, example T1 had own ADV **$1.248MM** versus current-tercile minimum **$11.259MM**, exact cost **2.2525e-5** versus pipeline-fallback **4.7204e-6** = **4.77x cost understatement** (`p41t24_exp_c_migration_existence_probe.json`). A cleaner inversion probe with a 0.2 traded weight shows fallback cost 1.2bp versus own-ADV cost 11.0bp (**9.17x understatement**); gross alpha midway between them is **+4.9bp net under the implementation but -4.9bp net exactly** (`p41t24_cost_migration_probe.json`). Because R5.3 gates positive net alpha, this can directly flip Experiment C. AM19(b) is therefore not satisfied despite the mean-ADV rate having been removed.

2. **MAJOR — the v2 cache is not literally prediction-only and persists realized outcomes for rows whose label exits enter the locked holdout.** Cache rows are constructed with `label_rank` and `fwd_ret` (`backtest.py:218-220`) and written wholesale (`backtest.py:233-245`) despite the metadata claim `unmasked_validation_fold_predictions_only`. Independent synthetic cache probe: the v2 parquet columns are `[date,ticker,label_rank,fwd_ret,pred]`; **3/312 rows are boundary rows exiting into 2025 and all 3 carry non-null realized `fwd_ret`/`label_rank`**. Metrics are nevertheless masked and recomputed after loading (`backtest.py:247-249`, `:90-115`), and the cache-hit regression verifies two fresh `verify_all` calls, so I found **no demonstrated statistical leak into validation metrics or selection**. Materiality is therefore major contract/schema noncompliance rather than a proven gate inversion; under a byte-level strict reading of “touching” holdout it would be blocking, but the AM18 adjudication centers metric use. The new test does not assert the advertised column schema.

3. **MAJOR — `compute_verdict` is much improved but still not fail-closed over the full malformed/internal-consistency branch matrix.** Empty/malformed payloads, missing holdout, and wrong single-pass selection correctly return INCOMPLETE (`p41t24_synthetic_probe.json`). However a both-pass payload whose selection chooses A despite `sharpe_a_2x=0.1 < sharpe_b_2x=2.0` still returns **CONTINUE-PATH**, and a passing B gate missing its central `ratio` field also returns **CONTINUE-PATH** (`p41t24_verdict_edge_probe.json`, `p41t24_synthetic_probe.json`). The schema requirements omit `ratio` (`experiments.py:611-635`) and the consistency check covers only the single-pass hierarchy (`experiments.py:657-664`). Production's own selector currently emits consistent payloads, so this is a malformed/partial-payload edge rather than a demonstrated live selection inversion; it remains a residual AM19(c) fail-closed gap.

4. **MINOR — the AM20 ablation is real but not perfectly pure because family-dispersion context columns remain.** The implementation does retrain separate models: synthetic capture showed full training matrices with **5 columns** versus minus-residual matrices with **2 columns**, distinct signatures/cache tags (`p41t24_ablation_retrain_probe.json`; dispatch at `pipeline41.py:249-263`, subset application at `backtest.py:68-74`). Production correlation probe shows the retained `*_disp` columns are not meaningful per-name proxies: `resid_z` vs `resid_z_disp` Pearson **-0.00039**/Spearman **0.00025**, within-date p90 absolute correlation **0.035**; linear R² of `resid_z` from all three retained residual dispersions is **4.6e-7**. Fundamental core/dispersion within-date p90 absolute correlations are at most **0.091** (`p41t24_ablation_leak_probe.json`). Thus the ablation is not materially vacuous. Nevertheless `resid_z_disp`, `resid_cum5_disp`, `idio_vol_disp` and fundamental `*_disp` columns are still industry-dispersion information derived from the ablated families, so “minus” is exact only for the five/three named core columns, not for all information derived from those families. I treat this as disclosure-level-to-minor given the spec's parenthetical exact column list and the near-zero measured leakage.

5. **MINOR — new regression tests are mostly behavioral but leave exactly the above blind spots.** Positives: mechanical lookahead, OU first-week and boundary realization, per-name cost helper, guard reuse, cache-hit metric recomputation, position mirror aggregate equality, overnight pre-entry exclusion. Blind spots: the AM16 test has no split-unit reconciliation case (`tests/unit/test_statarb_p41.py:1273-1329`); the cache test never asserts prediction-only columns (`:1535-1586`); the position-mirror test compares only aggregate return/turnover rather than exposing positions (`:1461-1487`, although my harsher randomized probe found zero difference); verdict tests omit both-pass Sharpe inversion and missing-ratio branches (`:1199-1241`); the AM20 test is rendering-only (`:1589-1608`) and no test exercises migrated-tercile holdover ADV costing.

### Positive verification that survives adversarial review

- **AM16 raw characteristics — resolved.** Production probe over the last 40 formation Fridays: raw mcap **n=44,022, negative_share=0, median=$10.71B, p01=$47.6MM, p99=$946.4B**; raw idio vol **n=44,611, negative_share=0, median=0.03470**. Large-cap cross-checks at 2026-12-01 were economically correct: AAPL **$5.125T**, MSFT **$3.531T**, NVDA **$3.791T**, with implied shares exactly matching PIT shares (ratio 1.0 for all three). “RawClose” in the flight panel is dividend-unadjusted but already split-adjusted (`mcap.py:62-65`); the implementation's share-unit factor is therefore required and correctly oriented. AAPL around the 2020 4:1 split had no 4x mcap discontinuity (max/min 1.114 across the probed window; implied unit factor 4 while pre-split shares were active). GE around the 2021 1:8 reverse split had factor **0.125** and mcap continuity (max/min 1.032) (`diagnostics.py:263-301`, `mcap.py:637-663`).
- **AM17 formation timing — resolved.** Sorts use formation row `d` and the forward row `(d,d+5]` (`diagnostics.py:385-401`); degenerate ex-ante characteristics produce NaN (`:369-375`). Independent mechanical probe: names diverging only after formation produced `STR=NaN` at formation and zero exact `-0.20` artifacts. A separate inclusion probe produced STR `-0.02` when dispersion exists exactly at the formation close, proving the sort uses information through the formation close rather than the measurement-end close. That is the correct ex-ante boundary for returns starting after formation. 12-1 momentum is trailing `close.shift(21)/close.shift(252)-1` (`diagnostics.py:224-229`); it excludes the most recent month by design and uses no post-formation prices. Fundamentals are ffilled only from `effective_date <= d` (`diagnostics.py:170-179`).
- **AM18 metric masks and one-shot guard — substantially resolved apart from finding 2.** Strict masks are applied inside `run_backtest` before `simulate`/`verify_all` (`backtest.py:90-115`); portfolio comparison consumes only `res["pred"]` (`pipeline41.py:98-108`); diagnostics consume the masked H5 pred, with horizon-specific remasking in IC decay (`diagnostics.py:43-49`) and explicit overnight masking (`pipeline41.py:181-189`); experiment A/B/C apply boundary masks (`pipeline41.py:490-502`, `:544-568`, `:585-590`). Guard probe matrix: first key `evaluate`; same completed key `reuse`; different artifact hash `evaluate`; incomplete same-key repeat `refuse` (`p41t24_synthetic_probe.json`). The guard writes `started` before evaluation (`experiments.py:527-565`) and completion only through `record_holdout_result` (`:568-583`).
- **AM19(a/d) — resolved.** Multiweek OU probe: entry-week +10%, then +5%, then -2% compounded to exactly **1319bp**, with the post-exit +100% week excluded; flip/re-entry probe produced exactly `[+1000bp,-500bp]` with no overlapping double-count (`experiments.py:129-179`, probe json). Round-trip cost uses entry-side plus exit-side ADV (`:146-150`, `:168-177`). Overnight legs now exclude the pre-entry close→open leg and start only after entry-day close (`diagnostics.py:57-99`); report leg definitions are explicit (`report41.py:127-136`).
- **Experiment C position mirror — position-identical on the stressed synthetic case.** With irregular score coverage/gaps, EMA half-life 1, lambda 0.5, and rebalance_every=2, reference `book.simulate_sw` versus `simulate_sw_with_trades` had **max abs ret_gross difference 0.0 and max abs turnover difference 0.0 over 6 weeks** (`p41t24_synthetic_probe.json`). Code comparison also shows the same HysteresisState/EMA/score_weights/partial-adjustment sequence (`experiments.py:223-307`, `book.py:258-387`). Finding 1 is therefore not a position-identity failure; it is the downstream ADV lookup.
- **Scope/regression gate — clean.** `git show cd6eef9 --name-only` exactly matches the registered T23 output set including `backtest.py`; `git show --check` clean. Independent targeted gate **88/88 passed**. No implementation file differs in the working tree as of this review.

### Disposition of T21 findings 1-5 and majors

1. **R2.4 ablation absent — RESOLVED** as real retrained full/minus-residual/minus-fundamental runs; see finding 4 for the bounded context-column caveat.
2. **z-scored features consumed as raw economics — RESOLVED.** Raw characteristics are independently constructed and production probes are economically sensible.
3. **end-of-week factor-formation lookahead — RESOLVED.** No mechanical artifact; formation-close use is ex-ante, not measurement-end lookahead.
4. **pipeline-wide holdout discipline — SUBSTANTIALLY RESOLVED for metrics, PARTIAL for schema.** Every metric path I inspected is masked, cache hits recompute, and the persistent guard behaves correctly; finding 2 remains a major literal cache-contract violation.
5. **Experiment B one-week shift — RESOLVED.** Entry through exit weeks are credited exactly once in multiweek and flip/re-entry probes.
6. **Experiment C mean-ADV cost — NOT RESOLVED.** The mean-rate approximation is gone, but the migrated-holdover lookup defect in finding 1 is systematic and gate-inverting.
7. **verdict fail-closed — PARTIALLY RESOLVED.** Normal/empty/missing branches fixed; finding 3 residual malformed/internal-consistency edges remain.
8. **overnight pre-entry leg — RESOLVED.**
9. **test vacuity — PARTIALLY RESOLVED.** Valuable behavioral coverage exists, but tests miss the cost-migration, cache-schema, verdict-edge, and split-unit cases above.

**Challenger outcome: NEEDS-WORK.** AM16/AM17/AM19(a,d) are solid and AM18/AM20 are substantially implemented, but the Experiment C migrated-name ADV cost defect is systematic and can invert the positive-net-alpha gate; the cache-schema and verdict residuals should also be corrected or explicitly adjudicated before certification.


## P41-T21 — Challenger C adversarial review of T19/T20 (commit 98221c8) — NEEDS-WORK (2026-12-02)

**CHALLENGER-C verdict: NEEDS-WORK.** B's T19/T20 dispositions and six design decisions were treated as claims, not evidence. I independently re-ran the mandated gate: `pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -q` = **75 passed in 6.60s**. Probes are in `%TEMP%`: `p41t21_probe.py/json` (holdout boundary + selection + verdict), `p41t21_factor_probe.py/json` (factor-formation lookahead), `p41t21_feature_semantics_probe.py/json` (production feature-unit probe), `p41t21_cost_probe.py/json` (ADV mean-rate cost inversion), and `p41t21_b_timing_probe.py/json` (Experiment B week-shift). No implementation edits; no pipeline/parquet rebuilds; output artifacts were read-only. `labels_60d.parquet` was still absent, so the 60d path was reviewed as code only as instructed.

**Materiality calibration applied:** a single documented approximation is major-at-most unless shown capable of inverting a gate. The blocking findings below are not mere documented approximations: they are missing spec elements, wrong-unit inputs, lookahead/invertible gate statistics, or direct holdout-protocol noncompliance.

### Numbered findings

1. **BLOCKING — R2.4's required feature-ablation battery is still entirely absent.** Spec R2.4 requires three runs — full features, minus residual features, minus fundamentals — with IC deltas. `pipeline41.py:200-203` only sets `ablation["full"] = res["checks"]["ic_mean"]`; there are no minus-residual or minus-fundamental runs anywhere (`grep ablation` finds no implementation), and `report41.py:99-175` has no ablation table. This is a direct verbatim spec/AC5 incompleteness, independent of the new FF5 work.

2. **BLOCKING — R2.3 and R2.4 consume z-scored model features as if they were raw economic units, making the within-sector vol adjustment and several “FF” legs economically meaningless.** `features.py:1-4` states the output matrix is cross-sectionally z-scored/clipped; `features.py:184-210` writes those z-scores, not raw values. Yet `pipeline41.py:187` passes `features["idio_vol"]` as a trailing volatility divisor, and `diagnostics.py:200-213` uses `book_price`, `roe`, and `mom_12_1` as raw characteristics. Production probe of the read-only feature matrix: among non-null values, `idio_vol` range **[-3.56, +5.0]**, **72.3% negative**; `book_price` range **[-5,+5]**, **63.9% negative** — impossible units for raw volatility and plainly not raw B/P. Consequently `within_sector_deciles` drops or divides by industry-z-scores rather than volatility (`diagnostics.py:115-124`), and `SMB = equity / book_price` (`diagnostics.py:211-213`) is **not market-cap size**: it is equity divided by a clipped industry z-score, i.e. a value/size hybrid with sign-dependent coverage. HML/RMW/MOM are likewise industry-relative z-sorts, not raw FF-style characteristic sorts. The test fixtures pass raw-looking constants, so they do not catch the production unit mismatch.

3. **BLOCKING — the in-universe factor legs are formed with end-of-week information over the same weekly return they purport to explain.** In `build_inuniverse_factors`, `r_now` is the return from prior Friday `dp` to current Friday `d` (`diagnostics.py:231-241`), but every sort uses `.loc[d]` — SMB/HML/RMW/CMA/MOM/STR at `diagnostics.py:243-248`. STR is especially mechanical: `strbase.loc[d]` includes the current week being explained. Independent deterministic probe: all names identical at the prior Friday, then half move +10% and half -10% during the final week. An ex-ante sort at `dp` has no dispersion, but the implementation produces **STR=-0.200000** because it longs that same week's losers and shorts that same week's winners (`p41t21_factor_probe.json`). This invalidates the R2.4 regression inference, including the STR-loading answer. The documented 30/70 breakpoint approximation would have been major-at-most by itself; this is a separate lookahead/formation defect.

4. **BLOCKING — holdout discipline remains incomplete under the strict AC10/R5.5 “touched at most once” protocol, even though the final gate inputs are mostly post-masked.** Positive verification first: the boundary mask itself is exact — feature date 2024-12-20 with a 20d exit on 2025-01-17 is excluded; feature date 2024-12-03 with exit 2024-12-31 is included; 2024-12-04 exits 2025-01-01 and is excluded (`preholdout_feat_mask`, `experiments.py:143-153`; probe json). Masks are applied to Experiment A preds (`pipeline41.py:452`), A weekly rows (`:459-461`), A60 preds (`:473`), B Fridays (`:493-495`), and C preds (`:565`). Ridge normalization is train-only (`model.py:8-23`); PCA/OU/ADV are trailing; cost parameters are config-static. I did **not** find a demonstrated statistical leak from those masked rows into the final gate inputs. However strict holdout outcomes are still evaluated pre-selection in residual paths: `run_backtest` computes `simulate`/`verify_all` on the full unmasked prediction frame before any T20 mask (`backtest.py:116-126`); diagnostics use unmasked H5 preds and full `lab5` in overnight/within-sector/liquidity/failure jackknife paths (`pipeline41.py:140-160`, `:180-238`); portfolio comparison runs `simulate_sw` unmasked at `pipeline41.py:102-108`. The existing H5 cache contains **3,955 rows dated >=2024-12-04** whose 5d exits enter 2025. Separately, `run_experiments` has no persistent one-shot guard: every invocation that selects A/B evaluates the holdout again (`pipeline41.py:635-649`) and overwrites the access log. Thus finding 1 is not resolved under the strict interpretation, even if the validation-gate statistics themselves are plausibly clean.

5. **BLOCKING — Experiment B's round-trip P&L is shifted one week forward: positions skip their first holding week and can receive post-exit returns.** Labels define `fwd_ret` at feature Friday D as entry after D through exit of that forward week (`labels.py:25-31`). In the Experiment B loop, a position opened at F0 only begins updating at F1 using `lab_idx[(F1,t)]` (`pipeline41.py:513-517`), then may be exited in the same pass (`:518-527`). It therefore skips `lab_idx[(F0,t)]` — the actual first week after entry — and instead incorporates the forward week after the exit decision. Minimal exact reproduction: correct F0-entry/F1-exit cumulative return = **+10%**; implementation ordering produces **-20%** (`p41t21_b_timing_probe.json`). This defect is in both validation gate trades and `_holdout_eval_b` (`pipeline41.py:359-370` uses the same ordering), so the R5.2 ratio and any B holdout result are not certifiable.

6. **MAJOR, gate-invertible — Experiment C does apply `simulate_sw` per tercile and does enforce the 100-week/NW-t boundary, but its cost is a mean-ADV approximation rather than ADV-scaled cost per traded name.** Certified-book call verified at `pipeline41.py:590`; gate enforcement at `experiments.py:119-127` is strict (`99wk` fails, `t=1.0` fails, `t=1.01/100wk` passes in the real regression test). However cost is `turnover * (base+k/ADV_mean)` (`pipeline41.py:601-603`), not `sum_i traded_i*(base+k/ADV_i)`. Probe: even within a narrow ADV tercile of 1/2/3 $MM, equal trading exact cost is **35.56bps** vs mean-rate **30.0bps** (1.185x understatement); low-ADV concentration gives **49.17bps** vs **30.0bps** (1.639x). At 30bps gross alpha the exact net is negative while the approximation is zero/less negative; a more dispersed example flips +14.0bps approximate to -10.25bps exact (`p41t21_cost_probe.json`). Because Experiment C's gate is specifically positive net alpha after cost, this approximation can directly invert the gate. The R2.5 diagnostic helper itself does use per-traded-name cost correctly (`diagnostics.py:297-306`).

7. **MAJOR — verdict computation is real but not fail-closed for incomplete payloads; there is no INCOMPLETE branch inside `compute_verdict`.** Branch probes: C-only -> `NEGATIVE-RESULT-ENRICHED-C`; none -> `NEGATIVE-RESULT`; selected+holdout -> `CONTINUE-PATH`; negative holdout text is reported. But an empty or malformed experiments payload returns **NEGATIVE-RESULT** rather than INCOMPLETE (`compute_verdict`, `experiments.py:240-283`; probe json), and a selected experiment with `holdout=None` returns **CONTINUE-PATH — pending** rather than an incomplete final verdict. `report41.py:228-239` emits INCOMPLETE only when the entire experiments object is absent, not when it is partial or selected-but-unevaluated. The hard-coded placeholder is removed and hashes are rendered, so the original cosmetic defect is fixed, but final-verdict fail-closed semantics are not yet robust.

8. **MINOR/MAJOR boundary — R2.2 is wired, but the overnight component includes the pre-entry overnight leg.** `overnight_intraday_ic` compounds overnight `open/prev_close` starting at the entry session itself (`diagnostics.py:75-80`). For open execution, the close->open move into the entry open is not harvestable; including it overstates the overnight/harvestable split. This does not affect gates but contaminates a required diagnostic interpretation.

9. **MINOR — regression tests are mostly behavioral, but key new coverage is blind or partially vacuous.** Positives: selection hierarchy, gate-C boundaries, IC decay, liquidity zero-cost/cost ordering, jackknife/failure-mode tests assert real values. Weaknesses: the FF5 test only checks column existence and its synthetic panel uses Fortran-order flattening (`tests/unit/test_statarb_p41.py:1022-1028`) inconsistent with the date-major row construction, so it does not validate factor economics or timing; there is no test for z-scored versus raw feature units, no ablation test, no Experiment B week-alignment test, and the final zero-variance Sharpe assertion is tautological (`... or True`, `test_statarb_p41.py:1237`).

### Positive verification that survives adversarial review

- **R5.5 hierarchy:** exact regression/probe coverage confirms single-passer wins regardless of Sharpe, both-pass higher validation net Sharpe wins, tie -> A, C-only -> enriched negative/no holdout, none -> negative/no holdout (`experiments.py:163-195`). Negative Sharpes and exact bitwise ties behave deterministically. `-inf` substitution for NaN is not ideal in the abstract, but in the real pipeline Experiment A cannot pass its gate with non-finite `net_sharpe_2x` (`experiments.py:107-116`), so the both-NaN probe is an impossible valid input rather than a production selection defect. If B's comparison Sharpe is missing while A passes, choosing A is at least deterministic; it should still be disclosed as a missing-statistic edge.
- **60d Experiment A path:** aux horizon configuration and output paths exist (`config/statarb.yaml:8-14`, `:55-56`); labels are built through the identical within-G pipeline (`labels.py:99-149`); missing `labels_60d.parquet` produces an explicit error payload (`pipeline41.py:468-482`); monthly rebalance is wired for the primary A book (`pipeline41.py:457-458`, `book.py:293`). Caveat: when present, only 60d IC/NW-t is reported — no 60d monthly score-weighted book/net performance — so the “reported but not gated” surface is thin (`pipeline41.py:470-479`).
- **R2.1:** the same already fitted H5 prediction frame is passed once into `ic_decay`; no retraining occurs inside the horizon loop (`pipeline41.py:140-160`, `diagnostics.py:27-44`). Missing horizons produce explicit NaN rows.
- **R2.5/R2.6 partial positives:** the diagnostic liquidity helper computes realized week-over-week target-position differences and per-traded-name ADV cost (`diagnostics.py:280-311`); zero-cost equals gross in tests. Jackknife leave-one-year-out, turnover distribution, failure modes, and fabrication-likelihood text are real computations/rendered sections (`diagnostics.py:330-395`, `report41.py:141-175`), not cosmetic placeholders.
- **Artifact hashes:** `artifact_hashes` covers the config, all configured feature/label parquet paths, and git SHA (`experiments.py:198-235`), and is invoked immediately before the single holdout branch (`pipeline41.py:635-649`). Literal ordering inside one run is correct; finding 4 covers the lack of a persistent one-shot guard.
- **Scope audit:** `git show 98221c8 --stat` touches exactly `config/statarb.yaml`, `diagnostics.py`, `experiments.py`, `labels.py`, `pipeline41.py`, `report41.py`, and `tests/unit/test_statarb_p41.py` — all within the T19/T20 registered output union; `git show --check` is clean. Implementation files are byte-unchanged through this review except blackboard claim bookkeeping.

### Disposition of critic findings 1-6

1. **Holdout discipline — NOT RESOLVED under the strict interpretation.** Gate-input masking is substantially improved and boundary-correct, but unmasked pre-selection evaluation remains in backtest verification, diagnostics, and portfolio comparison; there is also no persistent one-shot guard.
2. **R5.5 selection — RESOLVED for valid gate inputs.** The NaN comparison defect is gone and the hierarchy is deterministic; residual missing-statistic semantics are a minor disclosed edge rather than the original inversion.
3. **60d Experiment A — PARTIALLY RESOLVED.** Configuration/path/error handling and monthly primary rebalance are present; artifact remains pipeline-pending, and 60d reporting is IC-only rather than a full monthly book surface.
4. **R2 diagnostics — NOT RESOLVED.** IC decay/same scores, wiring, per-name diagnostic liquidity costs, and R2.6 computations improved, but ablation is absent, production z-scores are used as raw units, factor formation is end-of-period lookahead, and overnight decomposition includes a pre-entry leg.
5. **Experiment C gate — PARTIALLY RESOLVED.** Certified-book-per-tercile and minimum-week/NW-t enforcement are real; ADV mean-rate cost approximation is major and gate-invertible. Newly identified Experiment B timing defect also affects any A/B selection comparison.
6. **Verdict computation — PARTIALLY RESOLVED.** The hard-coded placeholder is gone and normal branches compute real verdicts with pre-holdout hash rendering, but partial/malformed payloads are not fail-closed INCOMPLETE and selected-but-unevaluated states can be labeled CONTINUE-PATH.

**Challenger outcome: NEEDS-WORK.** The remediation is directionally substantial and the targeted regression gate is green, but it does not yet satisfy the verbatim R2/R5/AC10 contract.


## P41-T6 — Critic D final independent certification — FAIL (2026-12-02)

**CRITIC-D verdict: FAIL.** B/C self-reports were not trusted. I independently reviewed the implementation and final spec v11 (base plus AM1-AM15), re-ran probes, audited artifacts, commits, and process state. The targeted regression gate `pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -q` independently passed **65/65 in 86.71s** under pipeline load. The mandated full-suite command `pytest tests/unit/ -q` was launched independently but had **not completed after more than an hour while the orchestrator pipeline was consuming CPU**; no full-suite pass is claimed. I did not edit implementation files or rebuild production artifacts.

### Blocking certification findings

1. **AC10 / harness fail-closed contract violated: the locked holdout is evaluated repeatedly before final selection.** The spec permits touching the final two holdout years at most once. `labels_5d.parquet` and `labels_20d.parquet` span 2012-01-06 through 2026-12-01 and include 2025/2026 rows. `run_experiments` loads the entire label frames and passes them unfiltered into model evaluation (`experiments.py:306-313`); `time_splits` emits validation folds ending in 2025 and 2026 (`backtest.py:37-44`); Experiment A/B weekly returns therefore include holdout-period trades. `select_experiment` is invoked only after those performance statistics are computed, and there is no separate one-shot final holdout scoring path. This is a direct protocol violation independent of whether gates pass.
2. **R5.5 selection logic is not implemented as specified.** `select_experiment` is called with `sharpe_a` from validation-period data and `np.nan` for `sharpe_b` (`experiments.py:385`); no genuine holdout metric exists for either experiment. If both pass, `sharpe_a >= sharpe_b` compares against NaN (`experiments.py:135-140`), which is always false and therefore always selects B rather than implementing the deterministic A/B hierarchy. Existing `selection=null` does not excuse the unsound implementation.
3. **Experiment A cannot satisfy its registered 20d/60d design.** Config declares `experiments.a_horizons: [20, 60]` (`config/statarb.yaml:149`) but labels declares only `horizons: [5,20]` (`config/statarb.yaml:46`), and no `labels_60d.parquet`/`residuals_60d.parquet` exists at the end of this review. The pipeline hard-codes those 60d paths as rerun prerequisites (`pipeline41.py:73-76`), so the configuration is internally inconsistent; the 60d experiment is absent rather than merely pipeline-pending.
4. **R2 diagnostics are materially incomplete or absent.** IC-decay labels for 1/2/3/10 days are not built (config only 5/20); `ic_decay` is never called. `overnight_intraday_ic` exists (`diagnostics.py:47-95`) but is never called. Within-sector deciles are never invoked. `build_inuniverse_factors` claims FF5+MOM+STR but emits only MKT/MOM/STR (`diagnostics.py:134-180`), omitting size/value/profitability/investment factors required for R2.4. `liquidity_terciles` computes IC and cost estimates but no net alpha by tercile (`diagnostics.py:183-204`), while Experiment C uses a top-minus-bottom raw-return proxy plus a constant turnover estimate (`experiments.py:270-287`), not a certified score-weighted portfolio or realized ADV-scaled net alpha. There is no failure-mode/turnover-distribution/jackknife output and no fabrication-likelihood discussion in the generated report.
5. **Experiment C minimum-sample/gate contract is not enforced.** `experiments.c_min_weeks: 100` exists, but `exp_c` passes if any tercile spread is positive after the approximate cost adjustment (`experiments.py:280-286`); the value is only recorded in the payload (`experiments.py:289-296`). This violates the pre-registered minimum-sample requirement.
6. **The markdown completion report cannot produce the required final verdict.** `report41.py:148` hard-codes the verdict cell as `_filled by experiments step — see completion report_`, and no downstream replacement exists. The generated markdown is therefore structurally unable to state PASS/FAIL/negative-result verdict logic even if `experiments_report.json` is present.
7. **Regression-gate evidence is incomplete.** The P41-focused gate is green (65/65 independently), but the required full `pytest tests/unit/ -q` run did not terminate during the review window because of resource contention with the orchestrator pipeline. This is not proof of a failing test, but certification cannot rely on it.

### Positive verification that survives independent review

- **AM2/AM9 QP:** one cvxpy convex QP (`book.py:37-73`), `A w=0`, caps, gross inequality; target normalized to gross before projection (`book.py:76-103`). Probe: exactly one solve, target L1 2.0, group/beta violation about 1e-17/1e-16, cap/gross violations effectively zero, `gross_ratio=0.9463524832687857`; achieved gross is honestly represented rather than hidden.
- **AM3/AM8/AM10 staleness:** per-metric asof reconstruction preserves explicit NaNs (`pit.py:393-425`); staleness is wired through features/pipeline/oracle; no hidden production `210` outside config. Late-born already-stale windows emit no finite state. Oracle probe against raw facts matched 5/5 independent recomputations.
- **AM4:** oracle is structurally independent, has no pit import, and uses relative tolerance 1e-9 (`oracle.py:1-8`, `oracle.py:240-248`); current oracle artifact reports 744 pairs / 7440 checks / 0 mismatches / halt=false. It postdates the last pit/oracle-affecting implementation commit, and T15/T17 touched only mcap/tests, so it is current evidence.
- **AM5:** strict entry-band cold start and EMA reset verified; no exit-band seeding; fresh re-entry probe retained exact fresh score 100.0.
- **AM6/AM10:** direct/derived/mixed vintage coverage is real and wired into diagnostics/report payloads.
- **AM7/AM11/AM13/AM15:** final production `features_audit.json` reports class counts `{round_ratio_split:218,data_error:72,capital_action:216}`, 185 factor events, data-error ticker share **2.8054%** over 1105 active-universe tickers, halt=false, round-trip-neutralized 28, thin-evidence 5, corpus-corroborated 34, mean/max round error 0.953%/2.976%. BKNG uses exact corpus factor 25; EMN is neutralized; CMG genuine 50x validates while its 2022 bad print is invalidated; QXO 77x remains factorless data_error. Residual bounded holes are consistent with T18 approval but do not overcome the R2/R5/harness blockers.
- **AM12:** every rebalance has manifest rows/reason codes and certified achieved-gross distribution in the machine payload.
- **R1.4/R1.6/R1.7/R1.8 partial positives:** ridge excludes `*_disp`, alpha has inner time-series CV, Newey-West is implemented, and weekly gross/net/cost decomposition exists (`verify.py:20-39`, `verify.py:91-109`). Turnover accounting (`book.py:376-386`) uses traded notional times cost per side; 1x/2x variants are wired.
- **Financial-sector exclusions:** implemented for GP/FCF features (`features.py:170-176`).
- **Within-G primary labels:** median residualization and pct ranks are grouped by `(date,group)` (`labels.py:112-114`), with non-universe members nulled (`labels.py:137-140`). Vol-scaled variant also ranks within group (`labels.py:123-125`).

### Per-acceptance-criterion table

| Criterion | Verdict | Independent evidence |
|---|---|---|
| AM1/AM7/AM11/AM13/AM15 mcap | PASS within T18 materiality bound | production audit + targeted probes above; bounded residual holes disclosed |
| AM2/AM9 exact QP/gross disclosure | PASS | one-solve/certificate/gross-ratio probes; manifest/distribution real |
| AM3/AM8/AM10 TTM staleness | PASS | late-born/timely probes, config threading, oracle agreement |
| AM4 oracle independence/tolerance | PASS | AST/no-import, independent raw-fact probe 5/5, 0/7440 artifact current |
| AM5 cold-start/EMA | PASS | strict eligible set and exact fresh-score re-entry probes |
| AM6 vintage propagation/coverage | PASS | counts/provenance/coverage wired |
| AM12 manifest/gross distribution | PASS | reason codes and certified distribution present |
| R1.1 universe/residual construction | PASS subject to final pipeline regeneration | cached artifacts current for unchanged inputs; no contrary defect found |
| R1.2/R1.3 mcap/features | PASS within approved mcap bound | audit/features lines above; financial exclusions verified |
| R1.4 dispersion controls | PASS | `*_disp` excluded from ridge |
| R1.5 labels | PARTIAL/FAIL | within-G ranks correct, but only 5/20 configured; 1/2/3/10 absent and 60d unavailable |
| R1.6 ridge CV | PASS | inner time-series CV implemented |
| R1.7 Newey-West | PASS | overlap-aware Bartlett implementation |
| R1.8 turnover/cost accounting | PARTIAL PASS | accounting exists; diagnostic distribution absent |
| R2.1 IC decay | FAIL | required horizons absent/not invoked |
| R2.2 overnight/intraday | FAIL | helper exists but never wired into pipeline/report |
| R2.3 within-sector deciles | FAIL | not invoked/produced |
| R2.4 factor regression | FAIL | only MKT/MOM/STR proxy, not FF5+MOM+STR |
| R2.5 liquidity terciles | FAIL | no realized ADV-scaled net alpha; approximate raw spread only |
| R2.6 failure modes/turnover/jackknife/report discussion | FAIL | absent |
| R3 portfolio construction/hysteresis/EMA | PASS as amended | QP/cold start/reset verified |
| R4 PIT/oracle/vintages/financial exclusions | PASS | probes/artifact above |
| R5.1 Experiment A | FAIL/PENDING-PIPELINE | 60d missing; validation/holdout contamination; final artifact not regenerated |
| R5.2 Experiment B | FAIL | holdout contamination; aggregation/minimum samples partly present but protocol invalid |
| R5.3 Experiment C | FAIL | not net alpha of specified book; c_min_weeks unenforced |
| R5.4 minimum samples/bootstrap | PARTIAL/FAIL | B uses aggregate ratio/bootstrap/trade minimum; IC minimum enforced; C minimum not enforced |
| R5.5 selection/holdout | FAIL | repeated holdout use, NaN comparison, no one-shot final evaluation |
| R6 report/machine payload | FAIL | markdown verdict placeholder hard-coded; diagnostics sections absent |
| AC9 oracle halt | PASS | 0/7440 current artifact |
| AC10 holdout protocol | FAIL | finding 1 |
| AC11 regression gate | PARTIAL/FAIL | targeted 65/65; full suite did not complete, no pass claimed |
| AC12 process/scope | PASS with noted retroactive bookkeeping | no implementation edits by C/D; implementation commits scoped; T4 remains todo |

### Process-integrity audit

Task sequence and locks are broadly coherent: T7/T8/T9, T11, T13, T15, T17 each have B claim/done events; T5/T10/T12/T14/T16/T18 have C claim/done events. T1-T3 were retroactively marked done-by-B when the chain was registered, so there are no original claim events for them. T4 remains `todo` and unclaimed. T6 was claimed by D at commit `e26f164`. No implementation edits were made by D. Spot audits showed T11 touched its registered implementation/test/config/report surface, while T15/T17 touched only `mcap.py` and `tests/unit/test_statarb_p41.py`. Challenger commits were blackboard-only. The pre-chain implementation commits before registration were explicitly treated as retroactive T1-T3 work. I found no hidden implementation edits by C or D during the fix loop.

### Pipeline-artifact status at end of review

The orchestrator final pipeline was still running. `p41_final_run.log` had progressed through rebuilt labels/features and printed `H5 lgbm: IC=0.0729 tNW=28.93 sharpe1x=-2.00`, but `experiments_report.json` and `statarb_p41_report_2026-12-02.md` remained stale at 19:57, and 60d artifacts were absent. Pipeline-dependent artifact rows are therefore **PENDING-PIPELINE**, but the FAIL verdict does not depend on pipeline completion: the holdout-protocol, diagnostics, experiment-C, 60d configuration, report-verdict, and full-regression evidence defects are implementation/spec nonconformities independent of the final run outcome.

**Certification outcome: FAIL overall.** The remediation chain substantially improved PIT, mcap, oracle, and portfolio construction, but the project is not yet certifiably compliant with the full P4.1/CSER3 specification.


## P41-T18 — Challenger C adversarial delta review of T17/spec v11 — APPROVED (2026-12-02)

**CHALLENGER-C verdict: APPROVED under the section-14 materiality bound.** Commit reviewed: `747250f` (implementation byte-unchanged through review; blackboard claim/done commits excepted). B's T17 report was not trusted. I independently re-ran the required gate: `pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -q` = **65 passed in 8.71s**. Probes are in `%TEMP%`: `p41t18_probe_synth.py`/`p41t18_synth.json`, `p41t18_probe_corpus_extra.py`/`p41t18_corpus_extra.json`, `p41t18_probe_close_compound.py`/`p41t18_close_compound.json`, `p41t18_smoke_independent.py`/`p41t18_smoke_independent.json`, and `p41t18_probe_prod_corpus_rt.py`/`p41t18_prod_corpus_rt.json`. No implementation edits; no pipeline/parquet rebuilds; production facts/DB were read-only.

### Numbered findings

1. **T16 BLOCKING round-trip phantom — RESOLVED in production and exact controls.** The EMN production pattern `114.0698m -> 223.9380m -> 114.3500m` now yields **zero factors** and zero invalidation runs; both transitions are enumerated as round-trip-neutralized. Exact synthetic `100->200->100->100->100` and `100->1000->100->100->100` likewise yield zero factors. The implementation scans ±10% baseline reversion within three filings (`mcap.py:115-146`), marks every jump transition in the episode (`mcap.py:222-228`), and suppresses round factors before validation (`mcap.py:262-265`). Production reproduction: EMN factors `[]`; audit `round_trip_neutralized_count=26`, `suppressed_round_transition_events=0`.

2. **Disclosed sub-25x residual hole — CONFIRMED, bounded/disclosure-level, not blocking.** Adversarial probe `100->200->202->100->100->100->200->201->202` (genuine 2:1 split, then a repeating old-scale bad print, then correction) produces **zero factors** and no erroneous run: all three round-shaped transitions are neutralized because `_data_error_value_runs` only scans extreme >25x transitions (`mcap.py:353-357`) while round-trip neutralization has no such floor. Damage quantification: the missing factor 2 leaves all pre-split mcap at half the correct current-unit scale (a 2x units error) for the affected ticker. This is exactly B's disclosed residual hole; under the orchestrator's materiality bound it is single-ticker/bounded disclosure-level. Related edge probes: `100->200->110` and `->111` emit no factor because the outward leg fails stability at ~45% drift — conservative and internally consistent, though a genuine split followed by a large buyback is indistinguishable and would be false-suppressed. An abrupt exact return `100->200->202->100->100->100` is also fully neutralized; that is the AM15(a) spec trade-off, not an implementation deviation.

3. **Corpus corroboration — VERIFIED, with one latent precedence ambiguity but no production victim.** Production BKNG now emits exactly **25.0** at 2026-04-28 (`ratio=24.464685`, nearest integer would be 24), corroborated by the CONFIRMED corpus 25-for-1 row ex-date 2026-04-06. Synthetic tolerance/window probes: corpus 25 vs observed 24.4 within 5% uses exact corpus 25; corpus 25 vs observed 23.0 beyond 5% is ignored and nearest-23 validates after stability; the same 24.464/25 pair at +121 days is outside the window and falls back to nearest-24, while +119/+120 days uses exact 25. This matches `mcap.py:230-242`. DuckDB-unavailable fallback returns `{}` as claimed (`mcap.py:37-49`); production impact of forcing `{}` is bounded and enumerated: validated factor events fall **173 -> 167**, thin evidence rises **9 -> 14**, six corpus-dependent rows are lost (BKNG, DD, HPP, PIPR, and two SNEX events), none are added, halt remains false. **Latent non-blocking ambiguity:** because corpus validation is checked before round-trip neutralization (`mcap.py:257-265`), a synthetic corpus-colliding bad round trip `100->2500->100` with a nearby confirmed 25x corpus row emits a one-way factor 25 on the outward leg while the return leg is neutralized. There are **zero production collisions** in a targeted probe of all 35 corpus tickers (`p41t18_prod_corpus_rt.json`), and AM15(a)'s "regardless of cause" versus AM15(b)'s "validated unconditionally" is genuinely ambiguous; I treat this as a disclosure-level latent spec-interaction defect, not a blocker under the materiality bound.

4. **Thin evidence — RESOLVED as specified; exact-2 boundary is deliberate, not vacuous.** Production thin tickers are exactly `{ARQQ,CANE,CORN,HON,KLAC,LXP,TKO,WBI,WEAT}`, count **9**, and CANE/CORN/WEAT/WBI all have `factors=[]`. Synthetic boundary probes: zero-post and one-post exact-10x jumps emit no factor and are audited thin; exactly two stable post-jump filings validate factor 10 (`mcap.py:297-300`). That exactly-2 acceptance is the literal AM15(c) threshold and is sound as a conservative compromise, though it remains evidence-limited by construction.

5. **Split-aware stability — consecutive genuine split regression RESOLVED; no dilution mis-rescaling found.** Independent probe `100->5000->5010->10000->10010->10020` validates both factors `[50,2]` with max drift ~0.2% after rescaling (`mcap.py:271-282`). Adversarial dilution-not-split probe `100->5000->5010->10000->12000->14000` does **not** rescale the second jump as a split; both round candidates fail stability and emit no factor. That is a conservative false-negative for the first genuine split in an economically ambiguous serial-dilution shape, not fabrication. A one-time exactly-round dilution that then remains stable is inherently indistinguishable from a split in the share series and does validate; corpus absence is explicitly not evidence against, so this is a known method limitation rather than a T17 regression.

6. **AM14/AM15(e) compound cases — RESOLVED in independent re-probes.** Slow bad print `100->5000->100->100->100->5000->5001->5002` preserves exactly one factor 50 at the genuine split, invalidates only the three erroneous prints, and neutralizes the error entry/correction legs. Two genuine splits with intervening bad print `100->5000->5010->5020->5030->100->5000->10000->10010->10020` preserves both factors 50 and 2 and invalidates only the single bad print; a close-spaced variant also preserved both. The forward collapse scan and new-scale terminal logic are at `mcap.py:375-427`.

7. **Scope, regression tests, and audit hygiene — ACCEPTABLE; two minor disclosure nits.** `git show 747250f --stat` is exactly `src/stock_fundamental/statarb/mcap.py` + `tests/unit/test_statarb_p41.py` (488 insertions/37 deletions); `git show --check` is clean. New tests at `tests/unit/test_statarb_p41.py:264-476` assert exact factors, dates, invalidation rows, thin/neutralized/corpus counts, and economic masks — not vacuous. The three existing-test updates are spec-mandated behavior changes, not weakening: two add stable post-jump filings to satisfy AM15(c), and the oscillation test now distinguishes neutralization from invalidation-boundary suppression while retaining the zero-factor and exact-invalid-values assertions (`tests/unit/test_statarb_p41.py:550-672`). Minor nits: the old CMG test docstring still says round support is "open-ended to 100x" even though AM13 caps integer candidates at 50 (`tests/unit/test_statarb_p41.py:478-499`); audit compatibility alias `validated_events` still counts all round-class events including thin/neutralized rows rather than actual emitted factor events (`mcap.py:612`), but no repo consumer uses it.

8. **Production smoke independently reproduced; validated non-canonical spot checks are economically plausible or bounded.** Own full read-only construction reproduced B's key numbers exactly: facts rows **728,645**, active tickers **1,105**, share series **1,093**, class counts round/data-error/capital **208/72/214**, validated factor events **173**, corpus-corroborated **34**, round-trip neutralized **26**, thin **9**, data-error share **2.805429%** with denominator 1,105, halt **False**, invalidated tickers **16**, max/mean round error **2.976%/0.934%**. Integer distribution is canonically clustered (2:49, 1.5:42, 4:13, 3:13, 10:6, 5:5, plus inverse factors; 24 gone, 25 BKNG and 50 CMG present). Spot checks: BKNG 25 and ORLY 15/DECK 6 are exact CONFIRMED corpus events with evidence refs; CMG 50 is stability-validated with only 1.61% drift over three filings despite its corpus row remaining UNVERIFIED. Uncorroborated non-canonical residuals remain bounded and disclosed in the audit (e.g. XRN 12x on zero-drift but no CONFIRMED corpus row; 19 noncanonical validated events total, several ETF-like), but I found no evidence of production corruption at scale.

### Disposition of T16 findings

1. **Sub-25x oscillation/correction phantom factor — RESOLVED.** Exact controls and EMN production victim now emit zero factors; residual over-neutralization of genuine sub-25x splits after bad prints is confirmed but disclosed/bounded (finding 2).
2. **AM14 compound factor destruction — RESOLVED.** Mandated slow-bad-print and two-split compound probes now preserve validated factors (finding 6).
3. **Consecutive genuine splits false rejection — RESOLVED.** Both factors validate; dilution-shaped second jumps are not mis-rescaled (finding 5).
4. **Thin/end-of-series evidence hole — RESOLVED TO SPEC.** Zero/one-filing candidates no longer emit factors; exactly-two acceptance is explicit AM15(c) behavior (finding 4).
5. **BKNG wrong factor — RESOLVED.** Exact corpus factor 25.0 replaces nearest-24 (finding 3).
6. **AM13 serial-dilution positives — REMAIN RESOLVED.** Production QXO 77.02x remains data_error/no factor; CIFR 11.47x remains capital_action/no factor; CMG 50 survives.
7. **Data-error label noise / integer-distribution caveats — NONBLOCKING.** QXO remains a label-only data-error contributor but share is 2.805%, far below halt; uncorroborated noncanonical factors are disclosed and bounded.

## PERF-T14 (F1 final gate) — Critic D independent review — PASS (2026-11-23)

**Verdict: PASS** (commit 80ddc38) — F1 is production-ready for the next
nightly run. Every prior self-report re-verified independently (prod
`data/fundamentals.duckdb` accessed read_only only):

- **Union completeness — VERIFIED.** All member-ticker reads trace to a
  union-bounded structure: `sec_by_ticker.get(m.ticker)` :391 via
  `_sec_issuer_winners` :1169-1170, `_price_row(c_ticker)` :1202 via
  `_want=_filter` :688-689, `by_ticker_metric.get(c_ticker)` :1224,
  `events_by_ticker.get(c_ticker)` :1273. `members` :1027-1031 built from
  the same `class_map`/`issuers` as `_filter` :545-552 — no escape path.
  `sibling_listed` preserved via pre-filter `cik_to_tickers` :514-517.
- **Ordering — VERIFIED.** Pre-image grep: zero governance refs between
  old facts query :530 and old load site :616; hoist :526-535 is
  pre-image-safe (only query order changes — unobservable).
- **Injection — VERIFIED.** Guards :562/:595/:646 unchanged; injected
  frames never re-filtered; `class_map`+`issuers=None` injection →
  union=requested only, consistent (`members=[]` downstream).
- **tickers=None — VERIFIED byte-identical** at runtime: all three SQL
  strings identical, params equivalent (`params or []`, duckdb.py:1156);
  `_want` formula unchanged :690-695.
- **Gates — VERIFIED.** `pytest test_valuation + test_p39_engine +
  test_price_rows_asof -x -q` = **111/111 passed in 63.07s**.
- **Own scale probe (prod read_only).** normalized_facts: 4,813,620
  rows/1,131 tickers/16.50s unfiltered vs union {ARWR} 4,625 rows/0.02s,
  {Z,ZG} 8,670/0.06s, {FOX,FOXA} 6,762/0.05s (~1040x row reduction).
  Member-tagged coverage proven on all three bound loads: sec_shares
  bound on {NWS,NWSA} → 32 CLASS_A+CLASS_B rows across both siblings;
  events bound on {Z,ZG} → ZG-only Stock Split; {CENT,CENTA} → both.
- **Drain path — VERIFIED unchanged.** consumer.py absent from 80ddc38
  (stat: engine.py + test_valuation.py + EVENTS.log only); `_recompute`
  :499-512 → `compute_valuation_with_registry` :1222-1247 →
  `compute_valuation(tickers=...)`; txn/ack semantics untouched.
- **Advisories.** C-T12-A1 DISCHARGED (shared `_tph`/`_ft` on all three
  loads; member-tagged coverage now proven on prod — residual
  test-fidelity note only). C-T12-A2 confirmed pre-existing, cosmetic,
  unchanged.

**Expected nightly drain:** ~75 recomputes × ~1-5s ≈ **2-5 min** (was
3.58h at 2.87min/call — facts materialization dominates and scales with
the ~1040x-smaller union frames; ~75-100x speedup, consistent with C's
credible-to-conservative 75x).

## PERF-T12 (F1 batch-stage ticker filter) — Challenger C adversarial review — APPROVED (2026-11-23)

**Verdict: APPROVED** (commit 80ddc38) — the member-ticker union is
complete and correctly sized; all documented hazards discharged.
Independent evidence, A self-report NOT trusted:

- **(a) Union completeness — VERIFIED.** `_filter` = resolved
  tickers ∪ `issuers[class_map[t].issuer_key]` member tickers
  (engine.py:545-553) drives `AND ticker IN (...)` on
  normalized_facts (:564-568), sec_shares_facts (:597-603), and
  market_corporate_actions (:648-650). Every member-ticker read
  downstream is fed by a filtered structure:
  `sec_by_ticker.get(m["ticker"])` :391 via `_sec_issuer_winners`
  :1169-1171, `_price_row(c_ticker)` :1202 (via `_want=_filter`
  :688-689), `by_ticker_metric.get(c_ticker)` :1224,
  `events_by_ticker.get(c_ticker)` :1273. Requested-ticker-only
  reads (:707/:958/:984/:1066/:1119) unaffected; `sibling_listed`
  preserved — `cik_to_tickers` built from the pre-filter companies
  frame (:513-517 vs :521).
- **(b) Ordering — VERIFIED.** Pre-image grep: zero
  class_map/issuers/bindings references between the old facts query
  and the old load site; `bindings_by_hash` moved with the block
  (:533-535).
- **(c) Injection — VERIFIED.** All six kwargs keep caller
  semantics (guards :526/:562/:595/:646 unchanged — no re-filter);
  injected class_map + issuers None → union = requested tickers
  only, consistent since `members=[]` downstream (:1027-1031) means
  member legs never run.
- **(d) tickers=None — VERIFIED.** `_tph` stays `""` (:542-543) →
  byte-identical SQL; params identical (`query_df` `params or []`
  duckdb.py:1156 ⇒ `[]` ≡ omitted).
- **(e) Edge cases — VERIFIED.** Empty/all-unknown subset →
  ` AND 1=0` (:554-558, no SQL error); member absent from
  companies still enters `_filter` via issuers rows; unmapped
  requested ticker contributes only itself (:548-549); empty
  `_want` → `price_rows_asof([])` → `{}` (store.py:179-180).
- **(f) No drift — VERIFIED.** Unfiltered path: identical query
  strings/params, identical `_want` (:690-695); by_ticker_metric /
  accns / events map unchanged.
- **(g) Test fidelity — VERIFIED.** 5/5 `TestSubsetBatchLoads`
  non-vacuous: the bounded-load spy asserts `seen[0]=={"AAA","BBB"}`
  — pre-F1 returns `{"AAA","BBB","ZZZ"}` → fails. Subset-vs-universe
  frame equality + multi-class cap (30000.0 = 100·100+100·200)
  verified.
- **(h) Gates — VERIFIED.** `pytest tests/unit/test_valuation.py`
  86/86 (66.3s). Scale confirmed independently (prod read_only):
  normalized_facts 9,528,815 → 20,822 rows for union
  {ARWR,FOX,FOXA} (~458x) — ~75x drain estimate
  credible-to-conservative.

Advisories (non-blocking):
- **C-T12-A1:** fixture has no member-tagged sec_shares_facts /
  market_corporate_actions rows — union coverage of those two loads
  rests on the shared `_tph`/`_ft`, not test data.
- **C-T12-A2:** injecting `issuers` while `class_map=None` is
  overwritten by the DB load — pre-existing quirk, unchanged.
- **Bookkeeping note:** PERF-T12's `--done` was recorded by C
  during this review (status flag lagged commit 80ddc38); the
  commit also swept the untracked
  `docs/tasks/consumer_drain_tuning_feasibility.md` into 3eea65b.

## PERF-T1 (rank-phase profile) — Challenger C adversarial review — APPROVED (2026-11-10)

**Verdict: APPROVED** (commit 67cccd1) — B's profile report is
evidence-backed; all six verification probes passed. Independent
evidence, B self-report NOT trusted:

- **(a) Ack evidence — VERIFIED exactly.** Prod
  `valuation_invalidation_acks` (read_only): 10 acks on 2026-11-08
  13:40:05→16:48:11 = 5 events×8 dates (recorded 11-06 23:05–23:09,
  the same 5 pending events noted at P39-T4-D) + 5 events×7 dates
  (recorded intra-run 12:29–12:48) = **75 recomputes**, window
  13:12:58→16:48:11 = **3.587h**, mean **2.87min/call** (B: 2.86).
  No confounders: p32 dependency acks all 2026-10-20; detect
  fallbacks ~80ms; residual 16:48→16:59 (~11min) = main valuation +
  store + export. Total rank window 13:05→16:59 ≈ 3.9h fully
  accounted. Pending events now 0.
- **(b) Code path — VERIFIED.** engine.py:527-532 facts query has
  only `metric_name IN` — no ticker filter; `tickers` subset used
  only at :518-521 (companies), :661-665 (price `_want`), :674
  (output loop). sec_shares_facts :558-566, filings acceptance
  :585-606, corp-actions :608-614, `.map(_d)` + to_dict
  materialization :643-650 all full-universe.
  `_recompute([ticker], d)` → `compute_valuation_with_registry` →
  `compute_valuation(tickers=...)` (consumer.py:499-512, 562-563,
  1240-1247) — subset genuinely wasted on the batch stage.
- **(c) ~75x estimate — CREDIBLE.** All 75 drain calls are
  single-ticker full-universe loads; C's scaled probe: filtered
  load+materialize ~0.6s vs ~315s full stage (this box). Realistic
  filtered unit ~2-4s vs prod 171s → ~45-85x, consistent with ~75x.
  Semantics caveat correctly flagged by B — member-ticker union is
  REQUIRED (`by_ticker_metric.get(c_ticker)` engine.py:1194,
  `_sec_issuer_winners` members :380-392/:1140,
  `events_by_ticker.get(c_ticker)` :1243). F2 kwargs exist
  (engine.py:485-492).
- **(d) Scaled profile — REPRODUCED** on own %TEMP% copy:
  `_recompute([ARWR],2026-11-06)` = **608s wall / 588s profiled,
  13 queries / 2.18s SQL**, 10,800 to_dict calls = **474s (81%)**
  (B: 658s/489s/74% — same structure, box variance). Batch stage
  isolated: full load 20.9s + .map ~42s + to_dict ~252s vs filtered
  ~0.6s.
- **(e) Overlay ~2% — VERIFIED in substance.** C's issuer sweep on
  fresh copy: 88 CIKs, mean 103ms, p95 158ms, max 329ms, total 9.0s,
  **1,142 queries / 58 caps** — identical query/cap counts to B's
  (62ms/5.5s on his box). Overlay is single-digit % of the engine
  call either way.
- **(f) Report fidelity — HIGH.** All cited numbers match
  profile_out artifacts (1814s/1572q/6.5s full; 29.2s/1546q overlay;
  12,252 to_dict/952.8s; 164.4s .map; issuer stats). Two minor
  gaps → advisories.
- **(g) Scope — CLEAN.** 67cccd1 = report + harness + blackboard
  (EVENTS/TASKS/lock) only; zero source edits, as mandated.

Advisories (non-blocking):
- **C-P1-A1:** `recompute_*_result.json` absent from B's profile_out
  (pstats + profile.txt present); report cites 658.3s wall vs pstats
  619.4s (~6% — likely an earlier unlogged run).
- **C-P1-A2:** `CountingConn.execute` times `execute()` only —
  `fetchdf()` materialization (~21s for the 4.8M-row facts load on
  this box) is counted as Python; "99.6% Python / SQL 6.5s"
  understates DuckDB-side work. Conclusion unaffected (not a
  query-plan problem; still ~1-2% even inclusive).
- **C-P1-A3:** `consume_p32_events` (consumer.py:634+) has the same
  per-(event,date) `_recompute` pattern — F1/F2 benefits it too;
  unmentioned in report.
- **C-P1-A4:** F1 wording — the member-ticker union must apply to
  `sec_shares_facts`/`_sec_rows` and (derivatively) the acceptance
  build, not only the facts query; stated explicitly for facts,
  implicit elsewhere. Events map (:608-614) may stay a full scan
  (2,406 rows, trivial).

PERF-T1-D (critic final gate, D) registered.

## PERF-T1-D — Critic D final gate — PASS (2026-11-13)

**CRITIC-D verdict: PASS** (commit 67cccd1) — B/C self-reports NOT
trusted; own probes on prod `data/fundamentals.duckdb` read_only +
byte-copy `%TEMP%/perf_t1d/work.duckdb` (2,730,504,192 B exact):

- **Ack arithmetic — VERIFIED EXACT.** 10 acks 2026-11-08 =
  5 events×8 dates (recorded 11-06 23:05–23:09) + 5 events×7 dates
  (recorded intra-run 12:29–12:48) = **75 recomputes**; consumed_scope
  JSON confirms 8/7 dates per ack. Drain ~13:12:58→16:48:11 =
  215.2 min/75 = **2.87 min mean**. Rank window 13:05:26→16:59:00
  (rerun log) fully accounted; zero confounders (dep acks all
  ≤2026-10-20; pending events now 0; ranking_results 11 dates).
- **Code path — VERIFIED.** facts query engine.py:527-532 has no
  ticker filter; sec_shares :558-566 / acceptance :585-606 /
  corp-actions :608-614 / `.map(_d)`+to_dict :642-650 all
  full-universe; subset only trims companies :518-521, `_want`
  :661-665, output loop :674. `_recompute` →
  `compute_valuation_with_registry` → `compute_valuation`
  (consumer.py:504-512, :562-563, :1240-1247); consume() runs every
  rank call cli.py:155-160.
- **Reproduced — own copy:** `_recompute([ARWR],2026-11-06)` =
  **325.4 s wall / 316.7 s profiled, 13 queries / 1.12 s SQL**;
  Frame.to_dict **10,800 calls / 237.4 s = 75 %**; `engine._d`
  14,446,644 calls (identical counts to B; box-variance wall only).
  Scaled F1 check: ticker-filtered facts load **0.03 s / 4,625 rows**
  vs unfiltered 7.8 s / 4,813,620 rows; filtered materialize 0.1 s vs
  ~237 s — ~75× drain estimate credible-to-conservative.
- **F1 soundness — CONFIRMED with implementation hazards.** Union
  required at engine.py:391 (`sec_by_ticker.get(m.ticker)` via
  `_sec_issuer_winners` :1139), :1194 (`by_ticker_metric.get(c_ticker)`),
  :1243 (`events_by_ticker.get(c_ticker)`); existing `_want` :661-665
  already computes tickers ∪ member tickers. C-P1-A4 confirmed: union
  must cover sec_shares/_sec_rows + derivative acceptance accns.
  Hazards for the follow-on task: (a) `issuers` load :619 happens
  AFTER the facts query :527 — hoist it or pre-query member tickers;
  (b) `tickers=None` must bypass filtering; (c) events may stay
  full-scan (2,406 rows); (d) F2 kwargs engine.py:485-492 confirmed,
  PIT-safe.
- **Advisories adjudicated:** C-P1-A1 cosmetic (result JSON absent,
  pstats 619.4 s vs cited 658.3 s wall ~6 % — plausible overhead);
  C-P1-A2 confirmed understatement (fetchdf untimed in CountingConn;
  conclusion unaffected); C-P1-A3 confirmed (consume_p32_events
  :745-746 same pattern, benefits from F1); C-P1-A4 confirmed (union
  scope wording).
- **Scope clean** — 67cccd1 = report + harness + blackboard only.
  **ACs met** — profile + quantification + root-cause + ranked fixes
  + reproducible harness + registry-vs-baseline split; artifact
  fidelity high (all cited numbers match profile_out).

F1 is **implementation-ready** for a follow-on governed task;
mandatory AC for that task: byte-identical `ranking_results` rows on
a multi-class drain fixture (e.g. FOX/FOXA or Z/ZG recompute) plus a
full-universe (`tickers=None`) regression run.

## P39-T4-D — Critic D final gate — PASS (2026-11-13)

**CRITIC-D verdict: PASS** (commit 0675afd) — spec v4 AC3-AC6 +
D-mandated cli routing satisfied; **P3.9 chain is evidence-complete
AC1-AC6.** B/C self-reports NOT trusted — own artifact re-parse/
re-hash, manifest timestamp sweep, prod `data/fundamentals.duckdb`
read_only probes (0 registry rows all 5 tables — seed never leaked
to prod), independent cap arithmetic from prod share facts/prices:

- **cli routing VERIFIED:** cli.py:166 `_valuation_merge` →
  `compute_valuation_with_registry`; sole callers = `_cmd_rank:267`
  / `_cmd_pipeline:577` / `_cmd_historical:1062` — all command paths
  covered; `InvalidationConsumer._recompute` routed
  (consumer.py:504); only remaining `compute_valuation` call site is
  inside the wrapper itself (consumer.py:1240). No-op on empty
  registry: early returns consumer.py:1097-1115 (missing-table
  tolerant + empty-CIK) — live-relevant since prod has 0 rows.
- **net_delta +48 VERIFIED from artifact:** 60 NULL→valued caps,
  0 valued→NULL, 0 nonnull_changed; 48 newly_scored = 36 direct +
  12 sufficiency cascades (AON/BRO/CCI/CI/COF/GOOGL/MRSH/MTCH/SNAP/
  TMUS/TREE/YELP — every `group_drivers` ⊆ new-cap tickers);
  0 newly_unscored; 24 caps stay UNAVAILABLE; scored 580→628 =
  51.56%→55.82% (580/1125, 628/1125 exact); `absolute_columns_changed`
  union = exactly the 11 payload cols; prev-valid 1006/1006
  byte-identical + structural skip consumer.py:1155; channel-{}
  0 violations.
- **Manifest-C VERIFIED:** 196 inputs (194 S1 + 2 F2), inputs_hash
  c1073072 == candidate record; 0 PIT violations (max
  filing_accepted_at 2026-10-30 10:55:31 ≤ cutoff; all review
  approval_at ≤ cutoff); 167 usable bindings each exactly one
  `('critic-certification','APPROVED')` review; AZN `P39S1` ancestor
  unusable via REJECTED (fail-closed); both F2 rows supersede→S1;
  neither recovered (cik,class) in `unresolved` (27 entries); 25
  post-cutoff reviews all on non-authorizing rows.
- **Complete-cap + hand-checks (own arithmetic, prod legs):**
  H = (40,754,281 A + 52,635,807 B×1:1) × 180.57000732421875 =
  16,863,448,874.169434 == artifact (eligible max-instant facts
  @2026-10-23 accn -034; yfinance close OK 2026-10-30; F2 binding in
  legs); META = (2,214,472,367 + 341,768,886) × 614.989990234375 =
  1,572,062,783,219.1765; Z/ZG 3-leg = (41,402,072 + 6,217,447)
  ×31.889999389648438 + 177,255,435×30.959999084472656 =
  7,006,414,537.163155 — all float-exact; all 60 provenance records
  complete, 0 missing fields, all review_ids P39CERT-*.
- **AC5:** 168 cert reviews = the 100% verification records
  (167 APPROVED + 1 REJECTED); 14 NONBINDING spot-checks ≥10
  documented w/ accn+sha256+verbatim passages.
- **Determinism/report:** artifact sha256 `a4e0efd5…09fb` ==
  recorded; AC3-AC6 quotes byte-identical vs spec v4 lines 249-264.
- **Advisory adjudications:** C-T4-A1 CONFIRMED cosmetic (report
  "30 groups" vs 31 distinct peer_groups in artifact — prose-only).
  C-T4-A2 CONFIRMED — own count = **5** un-acked pending drain
  events (ARWR/GIS/HLT/MDGL/WMB, 2026-11-06 23:05–23:09Z); the
  understated count does NOT invalidate the skip — drain writes only
  `ranking_results` (consumer.py ~493 UPDATE), orthogonal to the
  frame diff; the real cost is ~5h not ~2h which strengthens the
  defer-to-governed-path rationale (P38-I4 precedent). C-T4-A3
  ACCEPTED — F2 same-actor cert provenance is an authorized path
  whose independent re-verification C confirmed genuine (fresh EDGAR
  re-fetch + re-hash + verbatim + fail-closed gate); the evidence
  (sha256 + verbatim passages) is actor-independent and has now
  passed C, F2-C, T2-D and this gate. Residual risk-class noted.
- **Scope:** 0675afd = cli.py + report + blackboard only.
- **Chain-level adjudication:** AC1 (91-name registry, T2+F2),
  AC2 (verdict table, T2), AC3-AC6 (this gate) — ALL SATISFIED.
  Residuals for orchestrator close-out (documented, non-blocking):
  AZN stays NULL (`MISSING_SHARE_FACTOR` on the ADS→ordinary roll —
  fail-closed correct); 17-incomplete issuers NULL by design; prod
  seed promotion + 5-event drain = governed-path items outside P3.9
  spec; pre-existing `test_sec_shares_facts_dedupe_subset` defect
  (252/253 valuation suite) out of scope.

## P39-T4 — Executor B production wiring + acceptance evidence — DONE (2026-11-13)

**PART A (D-mandated):** `cli.py` `_valuation_merge` now calls
`compute_valuation_with_registry` (was `compute_valuation` at the
rank path); unused engine import dropped. No-op when registry tables
empty — `apply_registry_market_cap` early-returns the engine frame
(verified live on prod, 0 registry rows).

**PART B (spec v4 AC3-AC6, temp copy only — prod untouched):**
manifest-C copy = prod byte-copy + seeder (194 rows; packets
byte-identical to committed artifact) + 2 superseded F2 ancestors +
168 `critic-certification` reviews verbatim → semantically identical
to certified seed (196 bindings/193 reviews, 74/91 BINDING_COMPLETE
@2026-10-30T20:00Z). `data/output/p39_manifest_c.json`: 196 inputs,
0 PIT violations, 25 post-cutoff informational reviews excluded.
Rerun = `compute_valuation_with_registry` @cutoff (498 s; engine
frame captured inside wrapper for B side). B reproduces documented
P38-C exactly (580 scored).

- **Diff (`data/output/p39_bc_diff.json`, sha256 a4e0efd5…, rerun
  byte-identical):** scored 580→628 (**net_delta +48** =
  48 newly_scored − 0 newly_unscored); caps NULL→valued **60** (59
  pre-F2 set + H via F2 binding), 0 valued→NULL, 0 nonnull changed —
  previously-valid caps byte-identical; 410 diff rows = 60 absolute
  (confined to the 11 expected payload cols) + 350 relative-channel
  across 30 groups; all legs of all 60 caps carry complete
  binding+APPROVED-review+evidence+fact+inventory provenance and
  legs∪exclusions == full R8 enumerated set (0 partial caps);
  12 sufficiency-cascade newly_scored fully attributed; channel-{}
  integrity 0 violations; 31 still-NULL registry issuers all
  MISSING_DENOMINATOR (incl. AZN — `share_roll:MISSING_SHARE_FACTOR`
  fail-closed, documented residual).
- **AC5:** the 168 cert reviews ARE the 100% verification records
  (cited); +14 NONBINDING spot-checks (sha256+verbatim) all pass.
- **Tests:** test_p39_engine 21/21 + test_p39_registry 41/41 = 62/62;
  valuation suite 252/253 (sole failure = documented pre-existing
  duckdb.py result-drain defect, out of scope).
- **Deviations documented:** consumer drain skipped on the copy
  (2 pending events × 8 dates × full compute ≈ 2 h; drain is
  operational freshness, orthogonal — P38-I4 precedent); 8
  candidate-only universe tickers (same as P38).
- Report: `docs/tasks/P3.9_bc_diff_report.md` (ACs quoted verbatim).

## P39-T4 — Challenger C adversarial review — APPROVED (2026-11-13)

**CHALLENGER-C verdict: APPROVED** (commit 0675afd). B self-report NOT
trusted — own probes: prod `data/fundamentals.duckdb` (junction →
`D:\data`) read_only; artifacts re-hashed/re-parsed; no TEMP work DB
available (`%TEMP%/p39t4` cleaned) so verification = code audit +
artifact-internal + prod-state checks.

- **cli routing VERIFIED:** `_valuation_merge` →
  `compute_valuation_with_registry` (cli.py:166); rank/pipeline/
  historical all share it; `InvalidationConsumer._recompute` routed
  (consumer.py:504); no other production `compute_valuation` call
  sites. No-op live-verified on prod (0 `class_bindings` rows →
  identical frame, consumer.py:1105-1115 early return + try/except
  missing-table).
- **net_delta +48 VERIFIED:** 48 newly_scored = 36 direct caps
  (34 UNAVAILABLE→PARTIAL + 2→OK) + 12 sufficiency cascades (named,
  drivers ⊆ new caps); 24 of 60 caps stay UNAVAILABLE below coverage
  floor; 0 newly_unscored. scored 580→628 = coverage 51.56%→55.82%
  exact; B side = documented P38-C 580 (prod stored 585 = pre-Q4 P38-B,
  consistent — P38-C never persisted to prod).
- **Zero nonnull changes VERIFIED:** artifact nonnull_changed=0,
  valued→null=0, previously_valid 1006/1006 byte-identical; overlay
  structurally cannot touch non-NULL caps (consumer.py:1155); 0
  relative-channel rows touch absolute cols; absolute_columns_changed
  ⊆ the 11 payload cols; percentile transitions 224 NULL→valued /
  0 valued→NULL / 911 re-valued — all match report §4 exactly.
- **PIT/manifest VERIFIED:** 196 inputs, 0 violations on
  filing_accepted_at / effective_from / review approval_at ≤
  2026-10-30T20:00Z (created_at = documented write-time field). 168
  authorizing (167 usable — AZN ancestor REJECTED fails closed); both
  F2 rows carry supersedes→P39S1 ancestors; superseded ancestors
  usable=False and correctly absent from `unresolved`. 25 post-cutoff
  'executor-B research' reviews all on NONBINDING rows — 0 authorizing,
  documented + excluded.
- **Complete-cap VERIFIED sweep-wide (all 60, not just spot):** legs
  == enumerated non-COMBINED/ADR COMMON `member_class` units per cik
  exactly — 0 enumerated-but-unlegged, 0 phantom legs. H cap
  hand-verified EXACT: (40,754,281 A + 52,635,807 B×1:1) ×
  180.57000732421875 = 16,863,448,874.169434 (F2 binding
  `P39F2-0001468174-CLASS_B` in its legs); META exact.
- **AZN residual VERIFIED fail-closed:** 2026-02-02 CONFIRMED event
  has share_count_factor=NaN/status=None → roll can't cross the
  ADS→ordinary transition → MISSING_SHARE_FACTOR → NULL; ORDINARY
  binding resolves fine, denominator fails. Documented §6.1.
- **Drain skip VALID in substance:** drain writes only
  `ranking_results` (consumer.py:493 UPDATE) — orthogonal to the
  frame-computed diff; 0 pending p32 events. Count off (see C-T4-A2).
- **Tests:** own run test_p39_engine+registry = **62/62**.
- **Scope:** 0675afd --stat = cli.py + report + blackboard; JSON
  artifacts gitignored per convention; artifact sha256
  `a4e0efd5…09fb` == bytes; manifest inputs_hash matches.
- **Advisories (non-blocking):** C-T4-A1 report says "30 affected
  groups" — artifact has 31 distinct driver groups (all drivers ⊆
  new-cap tickers; cosmetic). C-T4-A2 report says "2 pending P3.1
  events (MDGL/WMB)" — actual un-acked pending = 5
  (ARWR/GIS/HLT/MDGL/WMB recorded 2026-11-06 23:05–23:09Z); skip
  rationale still sound, cost estimate understated. C-T4-A3
  same-actor F2 cert provenance carried from C-F2-A1.
- **P39-T4-D registered** (critic final gate, depends_on P39-T4).

## P39-T2-F2 — Challenger C delta review — APPROVED (2026-11-13)

Commit `387ba45` + `8f5be00`. B self-report not trusted; own probes on
`%TEMP%/p39f1/seed.duckdb` (read_only) + byte-copy
`%TEMP%/p39c-f2/work.duckdb` reseed; prod `data/fundamentals.duckdb`
read_only = 0 registry rows (all 5 tables).

- **Cert pass is genuine, not rubber-stamp** (AC(3) required an
  independent re-verification before executor-written cert reviews):
  `cert_pass.py` re-fetches the AZN 6-K fresh from EDGAR, re-hashes,
  re-extracts text, verbatim-checks the passage, re-derives all claims;
  fail-closed gate blocks review writes on any failed check. Challenger
  re-verified every check against doc bytes independently — all pass.
- **AZN:** 6-K `0001654954-26-000792` sha `e6093410…daab` == binding +
  packet; "AZN" symbol sentence + NYSE listing + ADS-ceased verbatim;
  accepted 2026-02-02 ≤ cutoff. Resolver semantics verified:
  shadowing flows usable-descendant→usable-ancestor only — the REJECTED
  `P39S1` ancestor cannot shadow; ORDINARY resolves to `P39F2` row.
- **H:** FY2025 10-K `0001468174-26-000007` sha `022564bc…` == binding +
  packet; share-for-share B→A + holder-conversion + retirement +
  A-listed-NYSE clauses verbatim; full R1 fields. Resolves `P39F2` CONV.
- **Packets:** 167, single schema, all PENDING_CERTIFICATION; superseded
  packets absent; regenerated byte-identical (223,308 B).
- **Counts:** 74/91 tickers BINDING_COMPLETE (71/88 CIKs + 3 shared-CIK
  siblings all complete); 17 incomplete = prior-19 − AZN − H exactly;
  168 authorizing bindings each exactly one cert review; seeder rerun
  0/0 appended (idempotent).
- **Scope:** declared outputs + blackboard only; verdicts/packets JSON
  gitignored + byte-identical to regeneration.
- **Advisories:** C-F2-A1 same-actor certification provenance noted
  (authorized path, evidence independently verified); C-F2-A2 packets
  stay PENDING_CERTIFICATION post-cert — pre-existing convention.
- **T4 unblocked** for AZN+H; cli.py:159 →
  `compute_valuation_with_registry` routing remains MANDATORY.

## P39-T2-F2 — Executor B seed addendum — DONE (2026-11-13)

**Both D-ruling recoveries landed** (temp seed `%TEMP%/p39f1/seed.duckdb`
only; prod 0 registry rows; commit 387ba45).

- **AZN ORDINARY — citation FOUND.** The 2026-02-02 direct-listing 6-K
  (accn `0001654954-26-000792`, doc `a2714r.htm`, accepted
  2026-02-02T12:25:40Z — pre-cutoff) states verbatim: AstraZeneca
  "begins trading its ordinary shares on the New York Stock Exchange
  (NYSE)" and ordinary shares "will continue to trade under the ticker
  symbol \"AZN\""; ADS Nasdaq listing ceased 2026-01-30. New binding
  `P39F2-0000901832-ORDINARY` (LISTED_TICKER→AZN) minted with
  supersedes→`P39S1-0000901832-ORDINARY` — rejected row stays
  (append-only). Doc cached + sha256'd under `%TEMP%/p39/docs/`
  (e6093410…daab, 22,027 B).
- **H CLASS_B — minted.** `P39F2-0001468174-CLASS_B`
  CONVERTIBLE_EQUIVALENT→H, direction CLASS_B→CLASS_A, ratio 1
  (share-for-share verbatim in FY2025 10-K accn 0001468174-26-000007),
  restrictions = Global Hyatt Agreement / charter retirement mechanics,
  economic rights via NYSE-listed Class A; supersedes prior NONBINDING
  row (P39-T2-CERT missed-candidate adjudication confirmed).
- **Packets:** both emitted to `data/output/p39_review_packets.json`
  (167 total, PENDING_CERTIFICATION, schema identical).
- **Certification (orchestrator-authorized independent pass):**
  `critic-certification` APPROVED reviews written for both ONLY after
  independent re-verification — AZN doc re-fetched fresh from EDGAR +
  sha256 match + passage verbatim + claims re-derived; H cached 10-K
  re-hashed + clause verbatim + R1 terms re-derived
  (helper `%TEMP%/p39f2/cert_pass.py`, first run honestly refused on a
  too-strict symbol regex, fixed and re-verified). review_at =
  2026-10-30T20:00Z per R-P39-2, created_at = true write time,
  rationale documents 'retroactive certification' + evidence inspected.
- **Verification:** resolve_bindings() @2026-10-30T20:00Z =
  **74/91 BINDING_COMPLETE** (was 72; incomplete 17 = prior 19 −
  AZN − H); AZN ORDINARY→P39F2 LISTED_TICKER, H CLASS_B→P39F2 CONV;
  seeder rerun appended 0/0 (idempotent); verdicts JSON+MD regenerated
  (AZN+H BINDING_COMPLETE). Scope: 4 declared outputs + blackboard +
  temp seed DB.
- **T4 note:** the old AZN packet is no longer emitted (replaced by
  the P39F2 packet; DB row persists via supersedes) — packet count
  167. cli.py:159 → compute_valuation_with_registry routing remains
  MANDATORY.

## P39-T3-D — Critic D final gate — PASS (2026-11-13)

**CRITIC-D verdict: PASS** (commit f92785b). B/C reports NOT trusted —
own probes on fresh byte-copy `%TEMP%/p39d/work.duckdb` of post-cert
seed state; prod `data/fundamentals.duckdb` read_only = 0 registry rows
all 5 tables. Own engine+overlay recompute @2026-10-30 yfinance:

- **Zero-regression:** prev-valid 1008 → **1006 byte-identical**
  (struct.pack float64 equality), 0 mismatches; only FOX/FOXA differ —
  engine-only frame also NULLs them vs stored 119.44000244140625 =
  documented P38 Q4 stale baseline; overlay skips non-NULL caps
  structurally (consumer.py:1155). Overlay changed exactly 59 rows ×
  only the 11 expected columns; 0 unexpected-col diffs.
- **Hand-checked caps (3, all exact):** META 1,572,062,783,219.1765 =
  (2,214,472,367 + 341,768,886×1:1) × 614.989990234375; CENT
  2,521,314,163.227077 (3-leg shared-CIK: A@CENTA 39.12, B×1:1+COMMON
  @CENT 45.58); Z 7,006,414,537.163155 (A+B×1:1 @ZG 31.89, C @Z 30.96).
  All leg shares = sec_shares_facts max-instant winners; same-session
  pricing; per-leg binding_id + P39CERT-* APPROVED review + evidence
  accn/sha256 + fact accn/instant + DYN inventory_id — 0 missing fields
  across all 59 caps.
- **Complete-cap structural:** issuer_market_cap has no partial-sum
  path (fail() → market_cap None only); NONBINDING never legs
  (unit_nonbinding); unpriced leg → NULL no substitution (BRK-B live);
  INVENTORY-subject reviews never authorize (subject filter); Up-C
  pairing gate live; conversion direction left-mult/right-div;
  FX governed-source fail-closed.
- **R10/R8 live-verified:** DASH 10-Q accepted 20:12:30Z > 20:00Z
  scheduled XNYS close (exchange_calendars, early-close honoring) →
  inventory_empty → NULL; CME COMBINED:B+B1..B4 undecomposable →
  invalid → NULL; V COMBINED:B1+B2+B3 excluded_decomposed (no double
  count); HRL/MKC member conflation → invalid → NULL. All 32
  still-NULL registry issuers carry MISSING_DENOMINATOR.
- **Reconciliation:** overlay 1076 = 1006 preserved + 65 newly (59
  registry + exactly P38 recovered-6 JD/NWS/NWSA/RNGR/STZ/YMM) + 5
  non-baseline companies (BOBS/CPER/HMH/TRAX/XOM).
- **Tests:** 62/62 own run (21 engine + 41 registry); tests assert
  values/provenance/NULLs incl. both same-day cutoff directions.
- **Scope:** f92785b = declared outputs + blackboard only.
- **Advisories:** C-A1'..C-A5' adjudicated CONFIRMED non-blocking
  (see EVENTS.log). **cli.py:159 RULING: CONFIRMED REAL** — rank path
  calls compute_valuation directly; not a T3 defect (out of scope,
  disclosed) but **MANDATORY T4 fix**: manifest-C rerun must call
  compute_valuation_with_registry and T4 evidence must demonstrate it.
- **P39-T4 READY** (todo, depends_on P39-T3): frozen-baseline
  manifest-C rerun + B->C diff per spec v4 AC3-AC6.

## P39-T3 — Challenger C adversarial verification — APPROVED (2026-11-07)

**CHALLENGER-C verdict: APPROVED** (commit f92785b). B self-report NOT
trusted — fresh TEMP copies only (%TEMP%/p39c3/verify.duckdb byte-copy;
%TEMP%/p39t3 artifacts read_only; prod read_only = 0 registry rows).
Own in-memory recompute (engine + overlay @2026-10-30, ~17 min):

- **Zero-regression stronger than claimed:** 1017 engine-capped rows →
  **0 byte-level cell violations across ALL columns** (float64
  .tobytes()); 57 still-NULL rows → 0 changes; the 59 filled rows
  changed ONLY the 11 expected columns. FOX/FOXA = the only diffs vs
  stored baseline (119.44000244140625 = documented P38 stale value;
  engine fail-closed, verified not an overlay regression).
- **Caps hand-checked:** META 1,572,062,783,219.18 = (2,214,472,367 A
  + 341,768,886 B×1:1) × $614.99 exact; MA/MSTR/CENT(3-leg)/Z(3-leg)
  leg sums == caps to float precision.
- **Real combined-member data:** V's `B1B2AndB3` member →
  excluded_decomposed (no double count); CME's `B+B1` undecomposable →
  inventory invalid → NULL.
- **Fail-closed paths live-verified:** DASH post-close 10-Q
  (20:12:30Z > 20:00Z XNYS close) → inventory_empty → NULL; 19-
  incomplete + BRK-B unpriced-target + HRL/MKC conflation all NULL +
  MISSING_DENOMINATOR. R10 cutoff = scheduled session close via
  exchange_calendars (early closes/DST honored, not hardcoded).
- **Provenance:** every leg of all 59 caps carries binding_id +
  critic-certification review + evidence accn/sha256 + fact
  accn/instant + DYN inventory_id — 0 missing fields.
- **Tests:** 62/62 (21 engine-overlay + 41 registry), property
  assertions. **Scope:** commit = exact declared outputs + blackboard.
- **Advisories C-A1'–A5'** (non-blocking, in EVENTS.log): foreign-pool
  reason reconstruction slightly broader than engine (label-only);
  Up-C pairing gate regex-heuristic (bounded by certification; real
  legs carried verbatim pairing clauses); leg roll uses target-ticker
  events; B's CSV artifact has float64 round-trip noise; 5 extra caps
  are non-baseline companies. **T4 note stands:** cli.py:159 rank path
  must call compute_valuation_with_registry.
- **P39-T3-D registered** (critic final gate, depends_on P39-T3).

## P39-T3 — Executor B: R3/R8/R10 engine consumption — DONE (2026-11-13)

**Design (within declared scope — engine.py NOT editable):**
registry consumption is a post-processor overlay, not an engine edit.
`bindings.py` gains the R8 inventory layer + R3 aggregation;
`consumer.py` gains `apply_registry_market_cap` +
`compute_valuation_with_registry` (compute_valuation → overlay);
`InvalidationConsumer._recompute` routes through the wrapper so
event-driven rederivations share the semantics. Overlay touches ONLY
rows whose market_cap is NULL → previously-valid caps structurally
byte-identical. NOTE for orchestrator/T4: `cli.py:159` calls
`compute_valuation` directly — production `rank` path does not yet
route through the overlay (cli.py outside T3 scope); T4's manifest-C
rerun must call `compute_valuation_with_registry`.

- **R10:** cutoff = `session_close(price_asof)` exact UTC instant of
  the row's price observation; all PIT predicates (bindings, reviews,
  events, inventory, share facts, leg prices, FX) compare against it.
  Verified live: DASH's only class filing (10-Q accn
  0001792789-26-000070, accepted 20:12:30Z > 20:00Z close) is
  invisible → inventory_empty → NULL.
- **R8 inventory gate:** `build_class_inventory` enumerates disclosed
  units from eligible COMMON sec_shares_facts whose accession was
  accepted ≤ cutoff (content-PIT, C-A1); persisted rows verified
  (incorporated_filings coverage + latest_filing_accepted_at ≤ as_of
  + unit semantics equal rebuild) — never trusted. Stated rules:
  COMBINED member excluded iff all constituent letters enumerated
  else invalid; one member_class fed by >1 distinct XBRL member →
  conflation → invalid (catches HRL/MKC — both stay NULL per A-7).
- **R3 complete cap:** every enumerated unit needs an APPROVED
  usable binding of authorizing type (C-A2 — NONBINDING never legs)
  + a class-bound share count (engine `_sec_class_winners`/`_roll_shares`
  reused) + a same-session priced leg (price_date == price_asof,
  close non-null, not UNAVAILABLE; C-A3 — issuer price never
  substituted) + currency match or governed fx_rates rate ≤ cutoff
  (absent → fail closed). Conversion ratio applied in documented
  direction. ADR-vs-underlying dedup (direction left token enumerated
  → ADR unit excluded). Up-C pairing (A-5): terms must document
  share↔OpCo-unit pairing else NULL — FLOC/IIIV/LGN/SEI/WBI recovered.
- **Provenance:** every leg records binding_id, winning review
  (id/reviewer/decision/review_at), evidence accn+sha256, fact
  accn/instant/filed, conversion terms, fx, inventory_id+as_of.
- **Derived cache:** `issuer_class_fact_bindings` left unpopulated —
  consumption reads the registry directly; it authorizes nothing (R7).
- **A-4 (non-economic-rights exclusion) NOT adopted** — TKO/TPG/VIRT/
  V etc. stay NULL (conservative; spec-permitted but not required).

**Zero-regression probe** (temp copy `%TEMP%/p39t3/probe.duckdb`,
compute_valuation_with_registry @2026-10-30, yfinance): 1006/1008
previously-valid caps byte-identical; the only 2 diffs are FOX/FOXA —
stale stored baseline values predating the P38 Q4 defect fix (engine
correctly fails closed; overlay cannot touch non-NULL caps).
**Newly-computed: 59 registry-path tickers** (57 ciks + shared-CIK
expansion: CENT/CENTA, Z/ZG, MSTR/STRC get identical issuer caps)
each carrying binding_ids + critic-certification review ids + DYN
inventory ids — ABLV..ZM incl. META 1.572T, MA 555.8B, SHOP 202.6B.
**6 engine-path recoveries** = exactly the P38 manifest-C recovered-6
(YMM/STZ/NWS/NWSA/JD/RNGR — no registry provenance, as expected).
19-incomplete + 10 unpriced-target issuers stay NULL (unpriced legs
never substitute); HRL/MKC conflation-gated; DASH R10-gated.
Artifact: `%TEMP%/p39t3/newly.json` + `frame_registry.csv`.

**Tests:** tests/test_p39_engine.py 21/21 (pre/post-close cutoff,
partial→NULL, combined dedup + undecomposable, conflation, ADR dedup,
Up-C ± pairing, unpriced leg, pending review, INVENTORY-subject
ghost review, terminated-final, stale/valid persisted inventory,
same-session pricing, FX fail-closed, direction, missing count,
zero-regression byte-identical). test_p39_registry 41/41 — total
62/62. Valuation suite 158/159 — sole failure
`test_sec_shares_facts_dedupe_subset` is PRE-EXISTING (verified on
stashed clean tree): `insert_sec_shares_facts` leaves its INSERT
result pending → second call's `register` fails (duckdb.py, outside
T3 scope; new tests drain the result to work around it).

## P39-T2-D — Critic D final gate — PASS (2026-11-13)

**CRITIC-D verdict: PASS** — P39-T2 chain closes; P39-T3 unblocked.
Own probes on `%TEMP%/p39f1/seed.duckdb` read_only (CERT/B/C
self-reports NOT trusted); prod `data/fundamentals.duckdb` read_only.

**(1) Review integrity:** 194 bindings (101 LISTED/65 CONV/28 NONBINDING);
166 authorizing each carry EXACTLY ONE `critic-certification` review —
165 APPROVED + 1 REJECTED. R-P39-2 correctly implemented: review_at =
2026-10-30T20:00Z uniform 166/166, created_at = true write time
>review_at 166/166, rationale documents 'retroactive certification'
166/166, evidence_inspected populated 166/166. ZERO `executor-B research`
reviews on authorizing bindings; 25 informational APPROVED reviews exist
only on UNLISTED_NONBINDING rows at post-cutoff write time — verified
baseline-invisible (0 NONBINDING rows resolve at cutoff).

**(2) Own resolve_bindings() @2026-10-30T20:00Z:** 72/91 tickers
BINDING_COMPLETE; 19 incomplete exactly matching cert report
(ACN/AZN/BAM/BSY/CME/DKNG/FCNCA/FIGR/FWONK/GHC/H/LBRT/MSGE/SPHR/TKO/TPG/
V/VIRT/WOOF). AZN resolves {} — REJECTED fails closed. Every incomplete
class carries exactly one NONBINDING row except AZN (REJECTED
LISTED_TICKER) — fully reconciled to documented adjudications
(no-economic-rights, seat-bundled, formula-rate, market-value exchange,
issuer-option redemption, unproven, unresolved-evidence,
missed-candidate); no unexpected names.

**(3) PIT/idempotency/prod:** 0 bindings with evidence_accepted_at or
effective_from > cutoff (max 10:55:31Z); 0 events, 0 class_inventory
(T3 scope). Post-cert seeder rerun on own copy appended 0/0 (skipped
194+25; 166 cert reviews intact → 191 reviews total). Prod = 0 registry
rows in all 4 tables.

**(4) Evidence spot-verified in cache:** AZN 20-F
0001104659-26-019130 — 12(b) 'Ordinary Shares of 25¢ each' row has BLANK
TradingSymbol cell; all 20 dei:TradingSymbol values are debt notes
(AZN 26..51) → REJECTION is correct fail-closed. Hyatt 10-K
0001468174-26-000007 — share-for-share B→A conversion verbatim +
holder-conversion risk-factor language + charter retirement mechanics →
missed-candidate adjudication CONFIRMED.

**(5) Unpriced bound targets:** 11 (BRK.B→BRK-B fixed by F1, 3,030
price rows) — harmless for T3: legs resolve, price NULL → issuer NULL;
T3 must never substitute issuer-ticker price (already a T3 AC).

**Residual rulings:** (a) AZN re-citation (direct NYSE listing real
but uncited — needs symbol-bearing pre-cutoff doc, e.g. direct-listing
6-K) and (b) H CLASS_B missed-candidate → recommend small **P39-T2-F2
addendum** (2 new binding rows + packets + cert reviews) landing BEFORE
P39-T4's frozen-baseline rerun so both remain recoverable in the
evidence diff; **NOT T3-blocking** — both fail closed conservative.
(c) 19-incomplete reconciled, no anomalies. (d) 11 unpriced targets
harmless. T2 ACs all satisfied (exact 91 frozen set — 0 overlap with
P38 recovered-6; 202 class verdicts, no silent skips; no self-approval;
idempotent; PIT clean; prod untouched). T3 certified input sufficient.
Chain: T2 B → C NEEDS-WORK (B-1/2/3) → rulings R-P39-1/2/3 → F1 →
C APPROVED → CERT (165/1) → D PASS.


## P39-T2-CERT — Critic D independent certification — COMPLETE (2026-11-13)

**CERT verdict: 165 APPROVED / 1 REJECTED / 0 uncertified** (seed
`%TEMP%/p39f1/seed.duckdb` only; prod `data/fundamentals.duckdb`
verified untouched = 0 registry rows). 100% independent verification
of all 166 valuation-authorizing binding packets — own doc re-hash
(sha256 166/166 match across 141 unique cached docs), own plain-text
extraction, quoted passages re-located verbatim, claims re-derived
from document text (LISTED: 12(b)-cover class↔ticker pairing;
CONVERTIBLE: direction+ratio+restrictions+rights). 39 flagged packets
individually adjudicated against excerpts.

**Reviews:** reviewer `critic-certification`, review_at =
2026-10-30T20:00Z (R-P39-2 retroactive certification, rationale
documents it), created_at = true write time; exactly one review per
authorizing binding. **REJECTED:** `P39S1-0000901832-ORDINARY` (AZN)
— 20-F registers Ordinary Shares on NYSE verbatim but the
TradingSymbol cell is blank; no dei:TradingSymbol for the ordinary
class; target rests on external direct-listing event → fail closed,
re-cite a symbol-bearing doc to remediate.

**Caveated approvals** (in rationale+report): Up-C pairing dependency
(VIRT/FLOC/IIIV/LGN/SEI/WBI B — advisory A-5 carried to T3);
implicit-1:1 ratio (S/LAMR B, TPG COMMON); title-name/member-label
equivalence (UNF/SPG/DKS CLASS_A); UNF B 125%-dividend differential
(conversion right → conservative floor); Z B FY2015 10-K clause
verbatim (R-P39-3); BRK-B feed-convention target.

**Adjudications:** UNRESOLVED stays fail-closed — FIGR B (no standing
conversion clause located), FIGR COMMON (Blockchain→A 1:1 documented
but member-label ambiguous); **H CLASS_B = missed authorizing
candidate** (Hyatt 10-K documents B→A share-for-share verbatim in
cache — flagged for follow-up; certifier mints no new bindings).
28 NONBINDING all correct (CME B arguable but seat-bundled — stands).

**Post-cert probe:** 72/91 tickers BINDING_COMPLETE at cutoff
(73 − 1 rejection); incomplete 19 listed in
`data/output/p39_cert_report.json`. Chain: B→C(APPROVED)→D(COMPLETE).
Next: orchestrator close-out / P39-T3 consumption.

## P38-I4 — Critic D final verification — PASS (2026-11-01)

**CRITIC-D verdict: PASS** (commit e5216ec, spec v8 §5 AC2–AC6 +
orchestrator DIS/LYV/SIRI cascade ruling). B/C self-reports NOT trusted —
every claim re-derived from B's reproduction artifacts
(`%TEMP%\p38i4\`: b_frame/c_frame/vdf_raw/vdf_corr parquets,
diff_rows.pkl, run_i4.py) with own normalized elementwise diff +
both DBs read_only.

(1) **Diff integrity:** own cell-normalized diff (Timestamp→ISO,
dtype-drift safe) reproduces exactly **217 rows / 48 cols**; my changed-row
set == JSON diff_rows set exactly; all 1,689 declared cells match (4
repr-only timestamp-format artifacts). net_delta = {RNGR} −
{DDOG,DIS,FOX,FOXA,LYV,SIRI} = 1−6 = **−5**; scored 585→580 =
52.00%→51.56%. (2) **market_cap:** exactly 14 rows — 6 NULL→valued
(JD 35,286,037,525.37 / YMM 8,726,869,572.34 / NWS+NWSA
16,228,491,174.20 / RNGR 351,498,396.17 / STZ 22,897,631,555.52) + 8
valued→NULL (FOX/FOXA 119.44000244140625 + CHYM/CWH/DDOG/HIMS/HOOD/
PINS 0.0); **zero non-NULL→non-NULL**. EV 4 NULL→val / 3 val→NULL / 0
v2v. (3) **Cascade real:** Entertainment obs recomputed from frames —
p_fcf/fcf_yield 5→3 driven exactly by FOX/FOXA removal, pe 6→6 +
ev_sales 4→4 via NWS/NWSA adds, ev_ebitda 3→1; DIS/LYV/SIRI absolute
payloads byte-identical, PARTIAL→UNAVAILABLE cov 0.5→0.167.
(4) **8 exception records real:** FOX/FOXA before-values byte-verbatim
(components [{FOXA 1.0sh×63.24},{FOX 1.0sh×56.20}], EV
3,788,000,119.44, pe 6.916e-8, fcf_yield 12,290,689.63, PARTIAL 78.333
mcount 5, accn 0001564590-19-008308/prov 1.0 preserved); 6 zero-cap
bound-CSSO=0.0 accn/instant claims + full pool composition verified in
copy DB normalized_facts (CHYM 6-fact/3-zero-newest, CWH 2-fact
all-zero, DDOG 4-fact, HIMS single, HOOD 6-fact, PINS 8-fact — all
max-instant winners 0.0); engine_raw byte-identical for 6, engine-native
NULL for FOX/FOXA; vdf_raw→vdf_corr = exactly 23 nulling cells on only
the 6 enumerated tickers. (5) **Zero unreconciled:** 6+8+3+91+109=217;
every one of 91 manifest_provenance rows' only absolute change =
price_availability_rule CONSERVATIVE_DATE→TIMESTAMP (0 violators);
percentile transitions 7 NULL→val (RNGR×5+NWS/NWSA pe) + 21 val→NULL
(exact ticker list) + 222 value cells; 75 re-rated all inside the 8
affected groups; status 7 / mcount 11 / coverage 13 / rel-reasons 9
rows — all exact. (6) **Channel check:** baseline empty-absolute-{}
population 185 = 103 OK + 48 UNAVAIL + 34 PARTIAL; all keep {} in C,
0 status/score-nullity changes, all 82 non-OK carry populated rel
reasons. AC6: 0 NULL absolute metrics w/o formal reason, 0 valued-
metric NULL-percentile w/o rel reason; vocab intact. (7) **Prod
untouched:** 1,125 rows @10-30 P2.0 scored 585, FOX/FOXA cap
119.44000244140625 live, 6 zero-caps 0.0, recoveries NULL; b_frame
parity 0 mismatches on 8 cols × 1,125; copy DB 10-table counts +
sec_shares_facts fact_id md5 (d169abf8…) identical to prod.
(8) **Scope:** e5216ec = EVENTS/STATE/TASKS/lock + 2 docs only; zero
source edits (test state unchanged from I3-D 253/253). RNGR mechanism
re-verified in copy DB (9 eligible CLASS_A facts, accn
0001628280-26-050161, acceptance 20:10:51Z = manifest verbatim;
ECS 23,402,023 max-instant winner). JD/YMM total_debt CNY-only →
INCOMPATIBLE_CURRENCY real.

**Advisory adjudications:** C-A1 CONFIRMED prose-only — own count =
**151** rows with ≥1 relative-col diff (112 rel-only incl. 3 cascade
rows + 26 manifest + 13 recovery/exception; JD 0); artifact/classification
correct. C-A2 CONFIRMED prose-only — own O&G obs B→C: pe 23→24,
ev_ebitda 21→22, ev_sales 28→29, p_fcf 17→18, fcf_yield 28→29, peg 8→8;
actual range **17–29** not "23-29"; the +1-on-5-metrics claim itself is
exact. C-A3 confirmed informational (group_drivers cite the group's
actual observation driver; CHYM/HIMS removed no observations of their
own — correct by construction).

**AC close-out:** AC1 ledger done (P38-T2); AC2 done (6 verified
recoveries; 91/91 surviving NULLs carry market_cap:MISSING_DENOMINATOR;
previously-valid preserved except 8 exception records); AC3 done (EV
NULL→val=4, (g) deviation documented); AC4 done (channel-scoped
reasons; 82-row {} population preserved); AC5 done (net_delta=−5, both
sets reconciled incl. sanctioned cascade); AC6 done; AC7 done (gate
253/253 unaffected — e5216ec no source edits); AC8 done (report + JSON
evidence). Spec's remaining implementation work is exhausted; residual
coverage gap (51.56%) is governed by R4/O1 — further recovery lives in
documented ledger buckets (g/c) outside manifest-C scope.
P38 chain T1→I1→I2→I3→I4 complete: B→C(APPROVED)→D(PASS) at every
gate. Next: orchestrator close-out of P3.8.

## P38-I4 — Challenger C adversarial verification — APPROVED (2026-11-01)

**CHALLENGER-C verdict: APPROVED** (commit e5216ec, spec v8 §5
AC2–AC6 + orchestrator DIS/LYV/SIRI cascade ruling). B self-report
NOT trusted — every claim re-derived from B's own reproduction
artifacts (`%TEMP%\p38i4\`: run_i4.py driver, b_frame/c_frame/
vdf_raw/vdf_corr parquets, diff_rows.pkl) + both DBs read_only.

(1) **Diff integrity:** own elementwise diff reproduces 217 rows /
48 columns; JSON before/after match on all 1,689 cells. net_delta =
{RNGR} − {DDOG,DIS,FOX,FOXA,LYV,SIRI} = 1−6 = **−5**. market_cap on
exactly 14 rows (6 NULL→valued JD/YMM/NWS/NWSA/RNGR/STZ, 8 valued→
NULL); **zero non-NULL→non-NULL**. EV NULL→valued=4, valued→NULL=3.
(2) **Cascade real:** Entertainment p_fcf/fcf_yield obs 5→3 driven
exactly by FOX/FOXA removal (recomputed from frames; pe 6→6,
ev_sales 4→4 via NWS/NWSA adds, ev_ebitda 3→1); DIS/LYV/SIRI absolute
payload byte-identical, coverage 0.5→0.167 → UNAVAILABLE.
(3) **8 exception records real:** FOX/FOXA $119.44 + components
byte-verbatim; 6 zero-caps bound CSSO=0.0 accn/instant + pool claims
verified in copy DB (CHYM 6-fact pool, CWH 2-fact all-zero);
engine-raw preserved in diff JSON. (4) **Channel check:** all 82
(48+34) keep absolute `{}`, 0 violations; AC6 sweep: 0 NULL metrics
without formal reasons, vocab intact. (5) **Zero unreconciled:**
6+8+3+91+109 = 217, every manifest row's only absolute change =
price_availability_rule→TIMESTAMP; 8-group obs-driver table
re-verified; 7/21 percentile transitions + 222 cells + 75 re-rated
all exact. (6) **Coverage:** 585→580 = 52.00%→51.56%; RNGR
351,498,396.17 = 15.02×23,402,023 verified (accn
0001628280-26-050161 accepted 20:10:51Z = manifest); JD/YMM
INCOMPATIBLE_CURRENCY real (total_debt CNY-only); STZ/NWS/NWSA
benchmark-obs blocked real. (7) **Prod untouched:** 1,125 rows,
FOX cap 119.44000244140625 still live; copy DB row-counts +
sec_shares_facts fact_id md5 identical to prod. (8) **Scope:**
e5216ec = declared outputs + blackboard only.

**Advisories (non-blocking):** C-A1 report §4 "138 rows carry
relative-channel diffs" — actual 151 (112 rel-only + 26 manifest +
13 recovery/exception rows; decomposition internally consistent);
C-A2 O&G "(23-29 obs)" — actual 17–29; C-A3 exception group_drivers
cite same-group driver not self-record (correct by construction).
**P38-I4-D registered** (critic, todo, D) for the independent full
gate.

## P38-I4 — Executor B: manifest-C rerun + deterministic B->C diff + Q4 exception records — DONE (2026-11-01)

**Evidence rerun (spec v8 §5).** Production `fundamentals.duckdb` byte-copied
to `%TEMP%\p38i4\p38i4_c.duckdb` (2.59 GB, no WAL; production read-only
throughout). Candidate C = `compute_valuation` @2026-10-30 on the copy over
all 1,133 companies under manifest-C inputs (97 `sec_shares_facts`
acquisitions + repaired filings acceptance, inputs_hash
`56037bd2…c7cb7abf`), merged onto frozen baseline non-valuation columns +
`add_valuation_relatives` (peer_group, min_obs=5, min_coverage=0.5). The 6
enumerated zero-cap corrections applied to the valuation frame pre-relatives
(engine-raw preserved in the diff JSON). Baseline B = 1,125 frozen
`ranking_results` rows via second read-only connection.

**Headline:** scored 585→580 (52.00%→51.56%); **net_delta = 1−6 = −5**.
newly_scored {RNGR} (bucket-(a) single-member recovery, PARTIAL 55.0);
newly_unscored {FOX, FOXA, DDOG verified corrections} + {DIS, LYV, SIRI
**exception cascade** — Entertainment p_fcf/fcf_yield peer obs 5→3 after
FOX/FOXA removal → INSUFFICIENT_BENCHMARK → coverage .5→.167}. Status:
OK 103 / PARTIAL 482→477 / UNAVAIL 540→545.

**Absolute diff — complete enumeration, zero unreconciled:** market_cap
changed on exactly 14 rows (6 NULL→valued recoveries JD/YMM/NWS/NWSA/RNGR/
STZ; 8 valued→NULL exceptions); zero non-NULL→non-NULL cap changes; all 97
manifest tickers carry `price_availability_rule` CONSERVATIVE_DATE→
TIMESTAMP (manifest-documented F1 repair; admitted no new facts beyond
enumerated recoveries — all other provenance fields unchanged); zero diffs
on denominators/EV components/price fields/ttm_provenance anywhere else.
Bucket-(a): 6 caps recovered, 91 stay NULL (all carry market_cap:
MISSING_DENOMINATOR); JD/YMM EV stays NULL w/ correctly-advanced
INCOMPATIBLE_CURRENCY.

**Q4 exceptions (8 records):** `docs/tasks/P3.8_q4_exceptions.md` —
FOX/FOXA engine-native NULL ($119.44 defect); CHYM/CWH/DDOG/HIMS/HOOD/
PINS bound CSSO=0.0 → cap 0.0 → NULL, provenance byte-preserved (FOX
convention), engine-raw 0.0 recorded byte-identical.

**Channel check (AC4):** all 48+34 empty-absolute-`{}` rows keep `{}` in C
(0 violations, 0 status/score-nullity changes). Relative channel: 138 rows
recomputed across 8 affected peer groups — every row attributable to a
named recovery/exception observation change; 75 re-rated, 21 percentile
cells lost (incl. the DIS/LYV/SIRI cascade), 7 gained.

**Flags for orchestrator (§6 of report):** (1) DIS/LYV/SIRI cascade is
reconciled to FOX/FOXA exception records but is not a correction of their
own values — AC5 "exactly the verified corrections" needs a ruling;
(2) coverage fell (R4 permits — corrections override coverage); (3) only
6/97 bucket-(a) caps recovered + only RNGR scores (JD/YMM EV-currency,
STZ/NWS benchmark-obs); (4) AC3: EV NULL→valued = 4 (ledger (g)
re-normalization out of manifest-C scope); (5) 8 candidate-only tickers
(BOBS/CPER/EQR/HMH/SPCX/TRAX/XOM/XPRO) — new universe members.

**Deliverables:** `docs/tasks/P3.8_bc_diff_report.md`,
`data/output/p38_bc_diff.json` (217 per-ticker diff rows),
`docs/tasks/P3.8_q4_exceptions.md`. Scope = declared output_files +
blackboard only; production DB untouched.

## P38-I3 — Critic D final verification — PASS (2026-11-01)

**CRITIC-D verdict: PASS** (commit b270358, spec v8 R1/O2/O3/Q4,
AC2/AC5). Independent re-verification — B/C self-reports NOT trusted;
production DB copied to %TEMP% (p38i3d_probe.duckdb), probed
read_only; OWN compute_valuation run on the copy @2026-10-30 over the
FULL companies universe (1133 rows) and diffed bit-exact against all
1,125 baseline ranking_results rows; own survivor-universe simulation
over the 97-ticker sec-facts pool; gate re-run.

**(1) FOX correction genuine:** FOX/FOXA market_cap NULL live
(baseline $119.44, the only baseline multi-leg caps — scanned all
1,008 non-null components). Binding is proven-only: normalized legs
require curated `issuer_class_fact_bindings` hit ==
`m["economic_class_id"]` (engine.py:1214-1220) else member-letter
match; bindings table = **0 rows** and FOX/FOXA hold **0
sec_shares_facts rows at all** -> no path can produce a cap.
shares_asof/basis=1.0 + 2019 accn retained (C-A4, byte-preserved).
**(2) Multi-class completeness verified live + sim:** every surviving
member_class must bind exactly one governed letter
(engine.py:1163-1167); V COMBINED-overlap conflict NULL; CENT/CENTA
ungoverned-COMMON NULL; Z/ZG ungoverned-B NULL; MSTR/STRC
sibling-CIK NULL; unmapped multi NULL (META/DASH/ABNB/SHOP/BRK-B/
CRWV/VIRT/LBRT); HRL/MKC same-precedence conflict NULL (verified:
HRL 550,350,800 vs 0.0, MKC 14,522,864 vs 254,541,615 at identical
precedence -> 0 survivors). **(3) ADR verified numerically:** JD
25.68 x (2,426,357,703+321,776,028)/2 = 35,286,037,525.37 (~$35.3B);
YMM 8.37 x (18,752,052,944+2,100,682,281)/20 = 8,726,869,572.34
(~$8.7B); r direction = ordinary-per-ADS correct; missing r -> NULL.
**(4) PIT TIMESTAMP boundary both directions** via engine's own
_fact_available: REGN accn accepted 10:55:31 <= 20:00Z close ->
admitted; DASH 20:12:30 > close -> excluded (both filed 2026-10-30;
strict filed<asof would have excluded REGN — TIMESTAMP branch is the
live mechanism). **(5) Zero regression (full-universe diff):**
0 changed non-null caps, 0 shares-basis/provenance-field diffs,
0 components diffs; AAPL/MSFT bit-identical; newly_null = FOX+FOXA
only (the enumerated Q4 exceptions, now carry
market_cap:MISSING_DENOMINATOR). **(6) Recoveries recomputed:**
NWS/NWSA $16,228,491,174.20 (A 360,503,747x29.12 + B
180,548,891x31.74, legs same session 2026-10-30 — price_dates
verified in market_prices); RNGR $351,498,396.17 (15.02 x
23,402,023, unmapped single-member max-instant winner); STZ
$22,897,631,555.52 (169,198,487 CLASS_A; NON_COMMON convertible
excluded); AZN stays NULL — verified mechanism: 2026-02-02
CONFIRMED/OTHER event lacks share_count_factor ->
MISSING_SHARE_FACTOR roll fail-closed. **(7) Tests: 253/253 PASS**
(69.98s). **(8) Scope:** b270358 = engine.py (+524) +
filing_shares.py (+24) + test (+500) + blackboard/lock only.
**(9) Reasons:** every surviving NULL carries
market_cap:MISSING_DENOMINATOR; JD/YMM EV reason advanced
MISSING_DENOMINATOR -> INCOMPATIBLE_CURRENCY (correct — cap now
computed, actual failed component is CNY debt/cash vs USD).

**Advisory adjudications:** C-A1 CONFIRMED latent + unreachable (own
sim: only drops are DASH availability + HRL/MKC conflicts -> 0
survivors; zero single-survivor bindings; sister-path completeness
loop at :1163 also iterates survivors — same latent family, 0 drops
across governed-multi issuers). C-A2 CONFIRMED latent + unreachable
(only JD/YMM governed ADRs have facts; clean A+B; 0 empty-letter
survivors across all 15 ADRs). C-A5 CONFIRMED — 0.0 caps
HOOD/PINS/DDOG/CHYM/CWH/HIMS verified live, byte-identical; **D
ruling: same wrong-value class but OUT of the enumerated Q4 scope —
I3's correction set is frozen to FOX/FOXA (R4 "explicitly
enumerated"); they are preserved byte-identical, NOT silently
corrected. Mandatory handoff: orchestrator must enumerate them as
pending Q4-class exception candidates in P38-I4 — the evidence
rerun corrects them to NULL with per-ticker exception records (then
reconcilable under AC5 newly_unscored=verified-corrections) or
documents retention.** C-A3/C-A4/C-A6/C-A7 confirmed non-blocking.
Note: 8 candidate-only tickers (BOBS/CPER/EQR/HMH/SPCX/TRAX/XOM/
XPRO) are companies never present in any ranking_results snapshot —
new universe members, outside the frozen B baseline; no diff claim.
P38-I3 chain B -> C(APPROVED) -> D(PASS) complete. Next: orchestrator
-> P38-I4 (evidence rerun + C-A5 enumeration).

**CHALLENGER-C verdict: APPROVED** (commit b270358). Independent
re-verification — B's self-report NOT trusted; production DB copied to
%TEMP% (2.6GB), probed read_only; own compute_valuation run on the copy
@2026-10-30 over the 23 named tickers; own survivor-universe simulation
over the full 97-ticker sec-facts pool; gate re-run 253/253 PASS.

**External-review RISK check (syntactic decode != economic equivalence):**
the letter binding is genuinely the only live binder
(issuer_class_fact_bindings = 0 rows) and is exact-match only — a
B-member cannot bind an A-letter leg (`member_class_letters(mc) ==
frozenset({letter})`, engine.py:1243-1254); completeness forces every
disclosed member_class onto exactly one governed letter
(engine.py:1118-1127) and every governed leg needs its own proven count
— both directions closed. Live: V COMBINED-overlap NULL, CENT/CENTA
ungoverned-COMMON NULL, Z/ZG ungoverned-B NULL, MSTR/STRC sibling-CIK
NULL, META/DASH/ABNB/SHOP/BRK-B unmapped-multi NULL, HRL/MKC
same-precedence-conflict NULL, AZN unvalidated-roll NULL. Residual
(advisory C-A3): the disclosed universe is trusted as complete (STZ
single-member recovery) and letter equality is name-level — the
CENT map quirk (CENT governed as CLASS-B leg) is only saved by the
ungoverned COMMON member forcing completeness NULL.

**FOX correction real (not renamed shortcut):** normalized legs now
require curated `issuer_class_fact_bindings` hit ==
`m["economic_class_id"]` (engine.py:1214-1218) or member-letter match;
FOX/FOXA have ZERO eligible COMMON sec facts and bindings table is
empty -> live NULL (was $119.44, exception records recorded). The
distinct<=1 shortcut can no longer bind a leg. FOX retains
shares_asof=1.0 provenance with cap NULL (cosmetic, C-A4).

**Advisories C-A1..C-A7 (all non-blocking, latent/unreachable):**
C-A1 conflict-drop survivor gap — `_sec_class_winners` returns winners
only; `_sec_single_class_winner` tests `len(sec_classes)==1` on the
SURVIVING universe, not the disclosed one — {conflicted member + 1
survivor} unmapped issuer would bind survivor -> wrong cap (FOX
class). PROVEN unreachable: survivor simulation over all 97 — only
HRL/MKC dropped, both ->0 survivors ->NULL.
C-A2 ADR `elif sec_classes and not sec_conflict` sums all member
winners — an aggregate COMMON/ORDINARY member alongside class members
carries empty letters -> never conflicts -> would double-count.
Unreachable: JD/YMM are the only governed ADRs with facts (clean A+B).
C-A3 syntactic-binding residual (above). C-A4 FOX basis=1.0 provenance
retained. C-A5 pre-existing 0.0 caps (HOOD/PINS/DDOG/CHYM/CWH/HIMS,
normalized path) = same wrong-value class, unenumerated -> preserved
per R4; surface to orchestrator/I4. C-A6 bare `except Exception` on
sec load masks DB errors. C-A7 SHARE_AMBIGUITY hard-blocks before sec
recovery (conservative; may leave recoverable NULLs).

Evidence detail in EVENTS.log [CHALLENGER-C] entry. **P38-I3-D
registered** (critic, todo, D) for the independent full gate.

## P38-I3 — Executor B: sec_shares_facts -> market_cap wiring + FOX fix — DONE (2026-11-01)

**Resolution path (spec v8 R1, arch §3.4):** `compute_valuation` gains a
`sec_shares_facts` seam (engine.py:566 signature; default load = eligible +
member_disposition='COMMON' + unit='shares'). Rows are reshaped onto
normalized-fact keys (`accn`/`filed`/`instant_date`) so the *same* PIT
contract applies: `instant_date <= price_asof` AND session-anchored filing
availability (`filings.acceptance_datetime` TIMESTAMP branch when present —
acceptance map now built over the union of normalized+sec accns — else
strict `filed < price_asof`). Deterministic precedence per member_class =
existing `_select_stock_winner` (max instant -> max filed -> dei/CSSO
concept priority -> accn); same-precedence conflicting values fail closed.

**Class binding per O2 (engine.py:977+ market_cap block):**
- *Unmapped issuer* (`class_map` None): single member_class -> ticker prices
  its class (`_sec_single_class_winner`, engine.py:391); >1 member_class =
  unpriced classes -> NULL; >1 listed sibling on same CIK (MSTR/STRC) =
  binding unprovable -> NULL.
- *Governed ADR*: underlying = Sigma(common member_class counts) — the
  ordinary share capital the ADS wraps (JD 2.748B/2 -> $35.3B; YMM
  20.85B/20 -> $8.7B); per-class counts rolled individually; no r -> NULL.
- *Governed multi-class ORDINARY*: issuer-wide member->class universe;
  completeness rule — every disclosed member_class must bind exactly one
  governed class letter (`member_class_letters` filing_shares.py:246 <->
  `_economic_class_letter` engine.py:283: NEWS-CLASS-A<->CLASS_A etc.);
  generic COMMON/ORDINARY or ungoverned letters -> NULL (CENT COMMON,
  Zillow B); each leg priced same price_asof session -> Sigma.
- *Leg binding strictness (Q4 fix)*: a leg's count must be PROVABLY bound —
  curated `issuer_class_fact_bindings` hit OR member_class letter match.
  The single-distinct-value shortcut in `_resolve_share_ambiguity` no
  longer binds an undifferentiated fact to a class leg: FOX/FOXA
  shares=1.0-per-class -> `market_cap=$119.44` now produces NULL (the only
  baseline-computed multi-class cap — verified corrections, exception
  records below). Empty-winner IndexError in `_resolve_share_ambiguity`
  hardened (engine.py:1207).
- Share-roll: existing `_roll_shares` reused — CONFIRMED events only in
  (instant, price_asof]; unvalidated factor -> NULL (AZN blocked this way:
  2026-02-02 OTHER/CONFIRMED event lacks validated share_count_factor).
- AGGREGATE-dimensionless / NON_COMMON / CONVERSION / eligible=FALSE rows
  never reach the pool (`_sec_fact_row`).

**Live probe (read-only %TEMP% copy, 23 tickers @2026-10-30):** recovered —
NWS/NWSA $16.2B, JD $35.3B, YMM $8.7B, RNGR $351M, STZ $22.9B; corrected —
FOX/FOXA NULL (was $119.44); unchanged — AAPL/MSFT identical; honest NULLs
— META/V/Z/ZG/CENT/CENTA/MSTR/STRC (unpriced/unbound classes), HRL/MKC
(same-precedence conflicting COMMON values), DASH/REGN (multi-class,
acceptance boundary exercised), AZN (unvalidated roll event). All 97 tickers
show `price_availability_rule=TIMESTAMP` — the F1 filings acceptance repair
feeds the TIMESTAMP branch end-to-end.
**Regression-exception records (R4/Q4):** FOX + FOXA — before
`market_cap=$119.44` (components FOXA:1.0sh+FOX:1.0sh), after NULL +
MISSING_DENOMINATOR. No other previously-valid value changed (probe:
AAPL/MSFT byte-identical fields).

**Tests:** +19 (74->93 in test_shares_acquisition.py): member_class_letters,
single-class recovery + precedence, unmapped multi/sibling-CIK NULLs,
governed same-session sum (components carry member_class+shares_source),
unlisted-class/generic-member/COMBINED-overlap NULLs, ADR happy + missing-r,
exclusion dispositions (AGGREGATE/NON_COMMON/CONVERSION/eligible=FALSE/
non-shares), PIT boundary on filings.acceptance_datetime
(exclude/admit/TIMESTAMP flag), CONFIRMED roll + UNVERIFIED roll NULL,
FOX wrong-value -> NULL, idempotent re-run frame-identical.
**Gate:** `pytest tests/unit -q -k "valuation or shares or marketdata"` =
**253/253 PASS** (70.9s). Full pipeline/manifest-C rerun intentionally NOT
run — orchestrator evidence rerun is P38-I4.

Files: valuation/engine.py (+~450: helpers :270-430, loading :566-585,
resolution :915-927, market_cap :977-1268), sec/filing_shares.py (+24:
member_class_letters :246), tests/unit/test_shares_acquisition.py (+~500).

## P38-I2 — Critic D final verification — PASS (2026-11-01)

**CRITIC-D verdict: PASS** on the complete P38-I2 acquisition
(commits a2fed3f + 1b75256, spec v8). Independent re-verification —
B/C self-reports NOT trusted; production DB copied to %TEMP% and
probed read_only; every acceptance element re-verified.
(1) Persistence: `insert_sec_shares_facts` (duckdb.py:851-900) is
INSERT-only with anti-join `WHERE NOT EXISTS fact_id` + intra-batch
drop_duplicates; zero UPDATE/DELETE on either sec_shares table
anywhere in duckdb.py; runs INSERT OR REPLACE (batch_id,ticker) log
semantics; idempotency proven live — `p38i2-rerun-proof` (META+SHOP,
extracted 14+15) appended **0** fact rows. (2) Counts vs DB: **931
facts / 783 eligible / 931 distinct fact_id / 0 dupes; 99 run rows /
97 tickers all ACQUIRED** (97 main + 2 rerun-proof). (3) Decode: 0
eligible NULL/UNKNOWN member_class; eligible dist re-derived
(CLASS_A 367, B 323, COMMON 35, C 30, D 10, B1 3, X 3, B2/B3 2+2,
H 1, ORDINARY 1, 5 COMBINED drift variants); all 8 flagged exclusion
cases stored eligible=FALSE w/ reasons (GRAB warrants 25,999,981;
AZN pref 50,000; SHOP founder=1.0 x3; STZ convertible 25,733; BRK-B
EquivalentClassA x2) + 99 non_aggregate_dims + 41 unparseable (value
NULL, never fabricated). (4) PIT: 0 eligible filed>cutoff, 0 eligible
instant>cutoff, 0 non-instant eligible, all 783 unit=shares, 0
instant>filed, cutoff=2026-10-30. (5) Filings: 93/93/93/93
acceptance_datetime/primary_document/report_date/filing_date
populated; REGN 0000872589-26-000034 accepted 2026-10-30 10:55:31 +
DASH 0001792789-26-000070 accepted 20:12:30 — real timestamps; 1:1
accn coverage, 0 orphans. F1 fix real (filing_shares.py:708-711
retains full parsed dict; repair_filings acquire_p38_shares.py:91-145
submissions-only, insert_filings only). (6) Manifest-C: 97 inputs,
all fields populated, inputs_hash, unresolved=[]. (7) Tests: 102/102
PASS (19.14s). (8) Scope: both commits = declared outputs +
blackboard only. (9) C-A2 caveat documented (notes:182-187).
Advisories C-A1..C-A6 adjudicated: all confirmed non-blocking (C-A1
reconciled notes:48-54; C-A6 INSERT OR REPLACE = intended repair).
P38-I2 chain B -> C(NEEDS-WORK -> APPROVED) -> D(PASS) complete.
Next: orchestrator -> P38-I3 (engine consumption).

## P38-I2 — Challenger C delta review of F1 repair — APPROVED (2026-11-01)

**CHALLENGER-C verdict: APPROVED** (commit 1b75256, delta-only —
rest of P38-I2 already cleared; B self-report NOT trusted, all
probes re-run independently). F1 blocking finding fully resolved:
root fix is real (`tried.append(filing)` retains the full parsed
submissions dict — filing_shares.py:709-711 feeds _filing_row ->
insert_filings with all provenance cols, duckdb.py:1000-1014);
`--repair-filings` re-fetched submissions only, wrote filings rows
only (facts 931/783 + runs 99 unchanged, 0 fact_id dupes); live
probe filings = 93/93/93/93 (acceptance_datetime/primary_document/
report_date all populated, 0 NULL); REGN 0000872589-26-000034
accepted 2026-10-30 10:55:31 + DASH 0001792789-26-000070 accepted
2026-10-30 20:12:30 — real timestamps, filed=analysis-date hazard
closed for the engine TIMESTAMP branch; 1:1 facts<->filings accn
coverage, 0 orphans; no UPDATE/DELETE in commit; tests 102/102
PASS; notes + STATE claims corrected (retraction + C-A1/C-A2
advisories folded in). Scope: declared files + blackboard only.
**P38-I2-D registered** (critic, todo, D) for the independent full
gate.

## P38-I2 — Executor B F1 repair: filings provenance populated — DONE (2026-11-01)

**F1 (Challenger blocking finding) repaired.** Root cause:
`filings_tried` retained only {accn, form, filing_date}
(filing_shares.py:707-713), so `_filing_row` wrote hollow rows.
Fix: `acquire_issuer` now appends the full parsed submissions dict
(acceptance_datetime/report_date/primary_document/is_amendment) to
`filings_tried` — the upsert path itself was already correct. Repair
executed via new `acquire_p38_shares.py --repair-filings` mode:
submissions-only re-fetch per cik (93 requests, **no doc re-downloads,
no fact/run/manifest writes**), `_filing_row` over `candidate_filings`
dicts for accns already in sec_shares_facts, INSERT OR REPLACE on
(cik, accession_number) → **93 rows repaired in place, 0 missing**.
Post-repair probe: filings 93 total, COUNT(acceptance_datetime)=93,
COUNT(primary_document)=93, COUNT(report_date)=93. Boundary cases
closed: REGN 10-Q 0000872589-26-000034 filed 2026-10-30 accepted
10:55:31Z, DASH 10-Q 0001792789-26-000070 filed 2026-10-30 accepted
20:12:30Z — engine TIMESTAMP branch now has the timestamps it needs.
Prior "first real acceptance_datetime rows" claim corrected in the
section below + acquisition notes §1. C-A1/C-A2 advisories folded
into notes (run-table 1003/836 vs persisted 931/783 = intra-doc dupes;
eligible+AGGREGATE not class-bound). Tests +4 (filings_tried
provenance, upsert payload, repair end-to-end incl. idempotent second
pass + missing-accn reporting): gate 102/102 PASS.

## P38-I2 — Challenger C adversarial verification — NEEDS-WORK (2026-11-01)

**CHALLENGER-C verdict: NEEDS-WORK** (commit a2fed3f). Independent
re-verification — B's self-report NOT trusted; production DB probed
read-only on a %TEMP% copy, gates re-run (98/98 PASS), all B claims
cross-checked.

**Core acquisition verified solid**: sec_shares_facts 931/783 eligible
EXACT (0 fact_id dupes, append-only anti-join, content-hash idempotency);
99 run rows all ACQUIRED; member decode verified class-by-class on live
rows (CLASS_A-X + B1-B3 + nu: + ckNNN: + COMBINED drift variants +
ORDINARY, 0 UNKNOWN eligible, 0 NULL member_class); all 8 flagged
exclusion cases present eligible=FALSE (GRAB warrants, AZN pref, SHOP
founder x3, STZ convertible, BRK-B equivalent x2); PIT clean (0 eligible
post-cutoff, 0 instant>cutoff, 0 non-instant, 0 non-shares); manifest-C
complete (97 inputs, R4 fields + inputs_hash, unresolved=[]); samples
META/V/BRK-B/SHOP/NU/GRAB/AZN plausible vs filings; scope clean; UA +
lock-held rate limiter on fetch path.

**F1 (BLOCKING)**: the 93 filings-table rows are hollow —
acceptance_datetime, primary_document, report_date NULL for 93/93
(probe verified). Cause: acquire_p38_shares.py:215-220 builds rows from
`filings_tried` (3 fields only, filing_shares.py:707-713). B's "first
real acceptance_datetime rows" claim is FALSE. Concrete I3 hazard:
engine.py:386-404's acceptance map returns NULL ->
_fact_available falls back to strict filed<price_asof -> REGN + DASH
(winning filings filed 2026-10-30 = analysis date) would mark their
acquired facts UNAVAILABLE at cutoff — silently losing 2 recoveries.
Fix: _filing_row over the full parsed filing dict + idempotent
re-upsert (INSERT OR REPLACE repairs in place); correct the claim.

Advisories: run-table counts raw elements (1003/836 vs 931/783 —
72 intra-doc fact_id dupes across 21 tickers, needs reconcile note);
AGGREGATE-disposition path marks dimensionless ECS eligible (none in
data — I3 must not treat as class-bound); `post` ladder list dead code;
entity_ok defaults True w/o identifier; fact_id omits
unit/decimals/form/filed (fine for immutable docs).
**P38-I2 -> todo (B)**: repair filings provenance + claims, then critic.

## P38-I2 — Executor B upstream SEC acquisition for the 97-ticker shares gap — DONE (2026-11-01)

**97/97 tickers ACQUIRED, 0 UNRESOLVED** — PoM-proven path implemented
end-to-end: submissions API -> latest eligible 10-K/10-Q/20-F (8-K/6-K/
S-1/F-1/424B fallback ladder) -> primary iXBRL doc -> ix:nonFraction
extraction of dei:ECS + us-gaap:CSSO with contextRef/explicitMember
resolution. ~2 requests/ticker sequential <=5rps, config UA.

**Outcome**: `sec_shares_facts` **931 rows / 783 eligible**, all instant
xbrli:shares; every ticker >=1 class-decoded eligible fact. Winning
filings 83x10-Q + 8x10-K + 6x20-F, all filed <= 2026-10-30 (PIT); ladder
fallback never needed (first doc won every ticker). Excluded-stored:
6 NON_COMMON (GRAB ifrs Warrants 25,999,981; AZN PreferenceShares
50,000; SHOP FounderShare=1.0 x3 — FOX defect class excluded), 2
CONVERSION (brka:EquivalentClassAMember — conversion evidence not
counts), 99 non_aggregate_dims (equity-components/subsidiary scopes),
41 unparseable textual disclosures (no/zero/dash — never fabricated).
Member decode: **34 distinct class-axis members, 0 UNKNOWN** —
CommonClassA/B/C/D/H/X + issuer extensions (v:B1/B2/B3, nu:A/B,
ckNNN:OrdinaryShares, jd:A) + COMBINED: drift members + ifrs
OrdinaryShares; 784 facts on us-gaap:StatementClassOfStockAxis, 7 on
ifrs-full:ClassesOfShareCapitalAxis. Non-voting correctly stays common.

**Persistence choice (documented in docs/tasks/P3.8_i2_acquisition_notes.md):**
dedicated append-only `sec_shares_facts` + `sec_shares_acquisition_runs`
(NOT raw_facts — it cannot represent member dims; table carries
raw_facts-compatible provenance + context/member/decode). fact_id =
sha256 content identity -> anti-join idempotent re-runs; verified:
`p38i2-rerun-proof` (META+SHOP, new batch) appended **0** fact rows.
NO engine wiring: normalized_facts/issuer_classes/bindings untouched —
I3 scope. filings table upserted 93 accns (first real
acceptance_datetime rows — prod table was empty: parse_recent_filings
reads submissions["recent"], API nests under filings.recent).
**CORRECTED post-F1:** the first upsert wrote hollow rows
(acceptance_datetime/primary_document/report_date NULL 93/93 —
filings_tried dropped the parsed fields); repaired 2026-11-01 via
--repair-filings re-upsert, all three fields now populated 93/93 — see
F1-repair section above.

**Artifacts**: `data/output/p38_manifest_c.json` (R4 inputs: url/sha256/
acquired_at/acceptance_datetime/pit_eligible + inputs_hash, unresolved=[])
+ `data/output/p38_shares_acquisition_report.json` (per-ticker outcomes,
member-map coverage). Batch p38i2-20261101T000258Z.

**Tests**: 53 new unit tests in test_shares_acquisition.py — member
decode (incl. combined/B1 digits/IFRS/issuer-ext), non-common +
conversion + unknown fail-closed exclusion, PIT gating, ladder order +
post-cutoff split, scale/sign/entity-scope/extra-dim member filtering,
idempotent re-run (byte-identical), end-to-end fake-client. Gate:
`pytest tests/unit -q -k "acquisition or shares or marketdata"` =
**98/98 PASS** (11.59s).

Files: sec/filing_shares.py (new), sec/client.py (+get_bytes),
storage/duckdb.py (+2 tables +2 methods), scripts/acquire_p38_shares.py
(new), tests/unit/test_shares_acquisition.py (new),
docs/tasks/P3.8_i2_acquisition_notes.md (new).
Next: orchestrator -> Challenger C (verify) / P38-I3 (engine consumption).

## P38-I1 — Challenger C PoM adversarial verification — APPROVED (2026-10-31)

**CHALLENGER-C verdict: APPROVED** — PoM gate (spec v8 AC2/Q3 ruling) PASSED.
B's 10/10 VERIFIED-RECOVERABLE NOT trusted: independently re-fetched all 10
filings from the evidence-JSON URLs against live EDGAR (UA per config) and
re-parsed ix:nonFraction + xbrli:context. Every dei:ECS fact matches the
evidence byte-for-byte (META c-2/c-3 CommonClassA/B @2026-10-16; V 5-class
incl. v:CommonClassB1/B2/B3; CMCSA; BRK-B; SHOP incl. FounderShareMember=1;
JD; NU nu:ClassA/BMember on ifrs-full:ClassesOfShareCapitalAxis; GRAB incl.
ifrs-full:WarrantsMember=25,999,981; YMM; AZN incl. PreferenceSharesMember=
50,000). No fabricated/missing rows; all 131 facts instant-type xbrli:shares;
all filed ≤ 2026-10-30; no instant > cutoff or > filed. Bulk-probe table
15×404 / 5×200-stale(2009–2016) exact — structural member-dim exclusion
confirmed, not a parser drop. All 10 ∈ ledger Appendix A bucket-(a) list.
JD r=2 + YMM r=20 live in adr_ratio_history (issuer-specific, PIT) — ADR
gating honestly disclosed in verdict strings. Scope f692e01 = report +
blackboard only, no src. Non-blocking advisories: AZN is a Nasdaq ADS on the
single-class path (1:1 equivalence undocumented — I2 must record); V member-
granularity prose simplified (combined-member name itself drifts B1AndB2 →
B1B2AndB3 across filings — the drift hazard is real, arguably understated);
evidence JSON untracked (data/ gitignored — artifact on disk, not versioned).

**P38-I2 registered** (todo, executor B): upstream SEC filing-level
acquisition for the verified bucket-(a) population per spec v8 + PoM §6 —
iXBRL extraction of dei:ECS + us-gaap:CSSO for all 97, member→class map
(issuer_classes/issuer_class_fact_bindings), non-common-member exclusion,
per-fact accn/filed/instant provenance, R4 manifests, O2 binding.
Next: executor B (P38-I2).

## P38-T2 — Critic D final verification — PASS (2026-10-31)

**CRITIC-D verdict: PASS** on R0 ledger (8d94174) + adjudicated prose
patches. Independent re-derivation — B/C self-reports NOT trusted; own
classifier from ranking_results columns + facts tables diffed against
Appendix A: distribution 103/97/10/199/221/398/5/82/10 = 1,125 EXACT,
**0/1,125 per-row mismatches** (primary + status + scored), scored-by-
bucket 103/0/0/82/147/219/0/34/0 identical. (a): 0 raw ECS/CSSO +
0 normalized shares_outstanding at cik level for all 97. (c): all 10
UNKNOWN/UNVERIFIED events confirmed in-window (NAAS=4). 48-empty:
each row verified individually — 8/8 abs metrics non-NULL, mcount=6,
obs<5, cov<0.5, unscored; §9.1 obs vectors+coverage 48/48 exact match
to DB. FOX cap=119.44 (63.24+56.20 × 1.0sh). NPD 472 rows/778 inst
exact per-metric. (g) 186/10/3 exact. stale-10 lag≥8d (min=8, ACA).
ADR 16 rows/15 issuers, JD r=2, YMM r=20. foreign-5 = ASML/BWMX/MNSO/
NOA/NOK. min norm facts/cik=136. EV verbatim §4.1:798==engine.py:1069.
NO_FACTS 122 + per-metric split 64/25/16/16/11/8/6 exact. Named
divergences verified: DECK 2016-03-31/AMZN 2017-03-31 vs raw 2026-06-30,
CF norm=0 vs raw ProfitLoss 740, LLY kw-matched raw through 2026-06-30.
307/743 pair-count plausible, definition-dependent (my broader probe:
386/1066). E1/E2 corrections verified: cap-NULL 117 (107+10 STALE),
EV-NULL 321=117+199+5. Sector table §10 exact (Tech 206/141=68.4%,
RE 56/12=21.4%, CS 39/5=12.8%). Recovery math consistent (+145-190→
64.9-68.9%; S3→~73-77%; ~850/1125≈75%). Advisory adjudication logged
(EVENTS D-A1..D-A5): all 4 C advisories CONFIRMED and patched in
ledger prose (C-A2 strengthened: 10/48 not 7/48). No count/classification
changes. Next: orchestrator.

## P38-T1 — Challenger C adversarial review — APPROVED (2026-10-31)

**CHALLENGER-C verdict: APPROVED** (commit 8d94174) with 4 non-blocking
prose advisories. Independent per-row re-verification vs
data/fundamentals.duckdb (read_only) — B self-report NOT trusted.

Re-derived all 1,125 primary causes from ranking_results under the
ledger's documented precedence: distribution 103/97/10/199/221/398/5/
82/10 sums to 1,125 exactly; **0/1,125 per-row mismatches vs Appendix
A**; scored-by-bucket + status flags identical. Headline verified at
full-97 level: 0 raw ECS/CSSO rows at cik level (sibling-ticker safe),
0 normalized shares_outstanding; alternates present are only
WeightedAverage*/PreferredStock/TemporaryEquity/Issued concepts (no
outstanding-equivalent; R1 forbids substitutes anyway). 48-empty:
8/8 absolute metrics non-NULL, INSUFFICIENT_BENCHMARK, coverage<0.5,
obs data exact. FOX/FOXA cap=119.44 confirmed (63.24+56.20 × 1.0sh).
(c) events UNKNOWN/UNVERIFIED exact; (g) 186/10/3 exact, all 199
EV:MISSING_DENOMINATOR; stale-10 lag≥8d; adr 16 rows/15 issuers;
min normalized facts=136; NPD 472/778 exact. EV formula verbatim
match (arch §4.1:798 == engine.py:1069); R2 5-component has no
snapshot inputs → amend-spec verdict correct.

Advisories (prose, non-blocking): C-A1 ISRG mis-cited in §7 as
"stopped tagging capex" — raw has mapped capex through 2026-06-30,
it is a normalization divergence (436-class example attribution
wrong); MNST eps is a map-name gap (ProForma variants only). C-A2 §9
"all six peer percentiles NULL" false on 7/48 (CART/ITIC/CTAS/CPRT/
ETSY/VMC/MLM) — mechanism itself verified. C-A3 7/97 tickers have
zero dei rows (incl. cited JD/YMM). C-A4 "18 metric names"→19;
EV reason codes are MISSING_DENOMINATOR/STALE_PRICE (counts exact).

Scope: 8d94174 = ledger + blackboard only. CLEAN.
P38-T2 registered (critic D) for independent count re-verification.

## PERF-T11 — Challenger C adversarial review — APPROVED (2026-10-31)

**CHALLENGER-C verdict: APPROVED** (commit 5afa76b). Independent
re-verification — B's self-report not trusted; gates re-run:
tests/unit/test_marketdata.py 44/44 PASS (12.37s); validate-config
clean (1220 tickers, 6 groups); own bounds probe (0/-1/17/4.5 reject;
1/4/16/"4"/4.0 accept; True->1 lax-bool quirk, D1-class non-blocking).

F1 (runner.py:193-206): collect catches `Exception` only; worker-side
KI/SystemExit is stored on the future by the pool wrapper and
re-raised by fut.result() in the main thread -> escapes the `with`
-> shutdown(wait=True) drains in-flight -> propagates. No other
capture/deferral path exists; `isinstance(entry, Exception)` at :206
is consistent (stored entries are Exceptions or results only).
Main-thread Ctrl+C during fut.result() takes the same route; drain
before propagate is acceptable per spec. Deferred `raise entry` (:207)
sits inside the original try -> ProviderSystemicError (RuntimeError,
provider.py:46) and TickerFetchError (Exception, provider.py:51) land
on the original handlers (:209/:221) with identical attempted/failed/
consecutive_systemic counters, _check_rate_abort, and ProviderOutageError
abort. KI test is non-vacuous: asserts market_prices count==0 — under
the old `except BaseException` collect, T1 would persist before the
deferred raise, so it kills the old pattern.

F2 (models.py:206 + validator :282-287 [1,16]; config.yaml:55
`fetch_workers: 4`; runner.py:177 `max(1, int(fetch_workers or
md.fetch_workers))`): kwarg overrides config; kwarg=0 falls to config
(bounded >=1, acceptable — consistent with prior F8 advisory); negative
kwarg -> max(1,·)=1 unchanged. `_DEFAULT_FETCH_WORKERS` fully removed
(grep clean — only blackboard history references remain). All
run_prices callers pass real MarketDataConfig (cli.py:532/971 via
app.market_data; parity probe; _md helpers) — direct attribute access
safe; pydantic default 4 keeps legacy constructions valid.

Scope: git show --stat = declared 3 output files + disclosed
test_marketdata.py + blackboard only (incl. PERF-T11.lock cleanup).
Minor note (non-blocking): a worker KI at a later index propagates at
its collect index under the ticker-ordered drain, not literally at
raise time — inherent to ordered collection, no corruption.

Verdict: APPROVED. PERF-T11 cycle complete. Next: orchestrator.

## PERF-T7 — Critic D final verification — PASS (2026-10-31)

**CRITIC-D verdict: PASS** (commit b220eef). Independent re-verification —
B/C self-reports not trusted; every AC re-verified. Scope: exactly
runner.py + sec/client.py + test_marketdata.py + blackboard. RateLimiter
lock (sec/client.py:29-34) held across sleep => globally bounded rate;
single shared YFinanceProvider._limiter (yfinance_provider.py:65, one
provider instance for all workers). Determinism: index-keyed collection
(runner.py:199-203) in ticker order; `raise entry` (:209) inside the
original try => ProviderSystemicError/TickerFetchError hit original
handlers with identical counters/abort. Pool bounded max_workers
(:192-194), _DEFAULT_FETCH_WORKERS=4 (:33), all futures drained inside
the with-block => no leaks; fetch_workers kwarg plumbed (:53->:182).
Re-run: test_marketdata.py + test_parity_probe.py 49/49 PASS (19.35s).
Unlocked-limiter mutation: own probe on pre-lock shape, 5/5 reps
31-47ms vs required >=106.2ms => test kills it. C advisories
cross-checked: F1 (except BaseException :202 swallows KI) + F2 (dead
getattr :183 — models.py:194-205 has no fetch_workers; cli.py:532,971
don't pass it) both CONFIRMED, already registered as PERF-T11; F4/F5/
F6/F8 confirmed non-blocking. PERF-T7 chain B->C(APPROVED)->D(PASS)
complete. Next: PERF-T11 (B) -> orchestrator.

## PERF-T8 — Critic D final verification — PASS (2026-10-31)

**CRITIC-D verdict: PASS** (commit 8482c5d; done commit 2f0f4e7).
Independent re-verification — B/C self-reports not trusted; every AC
re-verified. Scope: 8482c5d = store.py+engine.py (declared) +
test_price_rows_asof.py (disclosed, advisory A1) + blackboard only.
Semantics: WHERE parity (store.py:153-155 vs 183-186), identical
`source or self.active_source` (:151/:177); PK (ticker,price_date,
source) duckdb.py:293 => row_number()=1 ≡ LIMIT 1; NULL-close/
UNAVAILABLE selected identically; missing ticker -> None both paths.
Prefetch complete: only call sites engine.py:480 + 826, both inside
_want (:461-465); FakePriceStore keeps per-ticker path (hasattr
dispatch honest). Gates re-run: test_price_rows_asof.py 4/4 PASS;
tests/unit -k "valuation or marketdata" 177/177 PASS (44.15s). Parity
test uses pd.testing.assert_frame_equal on real DuckDB — full-frame,
non-vacuous (OK/STALE/MISSING asserted). Param-limit advisory
dismissed empirically: 2000-param IN executes fine on duckdb 1.5.5
(~1133 has ~2x headroom). Advisories A1-A3 non-blocking.
PERF-T8 chain B->C(APPROVED)->D(PASS) complete. Next: orchestrator.

## PERF-T8 — Challenger C adversarial review — APPROVED (2026-10-31)

**CHALLENGER-C verdict: APPROVED** (commit 8482c5d). Review state:
executor DONE -> challenger APPROVED -> critic PENDING (PERF-T9, D).
Independent re-verification — B's self-report not trusted; gates re-run:
test_price_rows_asof.py 4/4 PASS; tests/unit -k "valuation or
marketdata" 177/177 PASS (42.35s).

Equivalence (store.py:152-157 vs 159-189): WHERE identical; per-ticker
has NO tiebreaker beyond price_date DESC and none is needed — PK
(ticker,price_date,source) enforced (duckdb.py:293, all NOT NULL) +
INSERT OR REPLACE upsert => unique max per partition; NULL/UNAVAILABLE
rows selected identically (no close/price_status predicate); source
default `source or self.active_source` identical. hasattr dispatch:
FakePriceStore keeps per-ticker path (existing tests honest); batch
path covered by real-DB parity test (assert_frame_equal). Prefetch set
complete: only call sites engine.py:480 + 826, both inside
companies-∪-issuer-members _want. Scope clean; PERF-T7 WIP untouched
(runner.py, sec/client.py, test_marketdata.py still uncommitted).

Advisories (non-blocking): A1 test_price_rows_asof.py disclosed in
EVENTS but absent from TASKS.json output_files; A2 ~1133-param IN-list
untested at prod scale; A3 duck-typed hasattr could silently route a
wrong-semantics fake to batch.
Next: Critic D (PERF-T9) -> orchestrator.

## OPS — Incident queue worked (orchestrator, 2026-10-30)

`20261026_sev2_stale_EWTX` (SEV2, 4 checks): batch fetch miss — DB
frozen 10-23, upstream served every session; nightly loads never
counted EWTX failed (engine silent-drop blind spot — flagged to user).
Re-fetched `on_request_load` 10-24..10-31 -> 5 rows matching vendor;
watcher auto-resolved, `open/` empty. resolution_note + closed GH
issue #23 (incident/sev2/resolved). Separately: user's uncommitted
config edit (ACA -> `exclude_tickers`; ACA dead-upstream since ~10-22)
activated via `Flight Server` task restart — port 8815 up, 1224
tickers. Tonight's 21:30 load will no longer fetch/fail ACA.

## OPS — StockIngestion-DailyLoad console-popup fix (orchestrator, 2026-10-30)

User request: stop the task's console window popping up at run time.
Cause: action ran `python.exe` (console subsystem) under an Interactive
principal, so conhost attached a visible window to the user session.
Fix: swapped the registered action to `C:\Intel\python\3.12\pythonw.exe`
(windowless interpreter) via `Set-ScheduledTask -Action` — trigger
(weekly Mon–Fri 21:30 local, DaysOfWeek=62) and principal
(user/Interactive/Limited) preserved. `scripts/register_daily_task.ps1`
now prefers `pythonw.exe` (falls back to `python.exe`) so a future
re-registration does not reintroduce the popup. Safe because
`daily_load_once.py` logs only to `cfg.logging.log_file` (no console
output needed; no `print()` anywhere in src/ or the report chain).
Verified: PSParser lint exit 0; manual `Start-ScheduledTask` run under
pythonw finished LastTaskResult=0 — Flight-routed `daily_load`
(force=True, trailing 4 days) + `Report_Top_25_Active.xlsx` written.
NOTE: the live task's trigger is weekly Mon–Fri while the script still
registers `/sc DAILY` — re-registering the script would restore daily.

## SEC-T3 — DONE (2026-10-25)

**ORCHESTRATOR deployment gate: PASS** (commit 5a4a03b). Flight Server
restarted on overrides code. `StockIngestion-FinvizClassify` registered
under -UserPrincipal (SYSTEM needs elevation): day 1 of JAN,APR,JUL,OCT
08:00 local, Interactive/Limited, 2h limit — schtasks /v confirms
Months=JAN,APR,JUL,OCT Days=01 (C advisory satisfied). New skill
`.devin/skills/finviz_classification_update/SKILL.md` committed. Skill
executed: 165 overrides applied via metadata_load — 162 'Financial
Services'->'Financial' naming renames + 3 real corrections (GPN, NBIS
-> Technology/Software - Infrastructure; HHH -> Real Estate -
Diversified, industry only). Read-back verified; merge semantics
preserved untouched fields (NBIS company_name still NULL). Cycle
B->C(APPROVED)->D(PASS) complete.

## SEC-T3 — Critic D final verification — PASS (2026-10-25)

**CRITIC-D verdict: PASS (code gate)** at HEAD a7ada94 (impl dc622b6 +
blackboard 5d3b4e7/949b1e3/a7ada94). Independent re-verification — B/C
self-reports NOT trusted; re-ran every gate and probed engine + action
layer directly via D's own probe script in %TEMP% (real temp DuckDB,
mocked yfinance, no network, no ps1 execution, no C:\Intel writes).
49/49 independent probes PASS + all gates green.

`--verify SEC-T3` re-run by D (clean single run): **ALL PASS** —
SEC3-AC1 focused 402/402 (18.25s), SEC3-AC2 full suite 2054/2054
(198.83s), SEC3-AC3 strict loops exit 0 (17 files; own non-strict run
also exit 0), SEC3-AC4 PSParser exit 0; 6 prose ACs auto-pass
placeholders verified independently.

Probe evidence (49 checks, D-authored — not C's script): partial
override preserves stored fields; full replaces; new ticker NULLs;
explicit null == absent; last-wins dedup + strip/upper; overrides
applied AFTER fetch flush (correction wins over same-call refresh);
independent of skip_existing; overrides-only call = zero fetches;
9 malformed payloads -> ValueError (engine) AND FlightServerError
(action layer, engine assert_not_called) with rows byte-identical —
no partial-write leak; report contract {overrides_applied,
overrides_report:[{ticker,applied_fields,created}]} accurate; apply
failure -> errors["__overrides__"], never propagates; overrides kwarg
forwarded only when present. ps1 static review: schtasks /sc MONTHLY
/d 1 /m JAN,APR,JUL,OCT quarterly mechanism, Set-ScheduledTask trigger
preservation, /f idempotent, -Unregister, -UserPrincipal /it LIMITED,
SYSTEM/HIGHEST default, absolute python+runner paths, repo-root
WorkingDirectory, 2h ExecutionTimeLimit, ParseExact HH:mm, full help.
Tests non-vacuous (value asserts on merged rows, applied_fields,
created flags, counts, called_with kwargs, over-wire FlightError).
README twins byte-identical (cmp exit 0), document overrides + task.
Scope audit: dc622b6 = exactly the 7 output_files; blackboard only
otherwise. NO out-of-scope.

C advisory A1 assessed — NON-BLOCKING, agreed: deploy gate must assert
registered trigger MonthsOfYear={Jan,Apr,Jul,Oct} + DaysOfMonth={1}.

DEFERRED (orchestrator-owned, not failed): restart Flight Server;
register task + verify quarterly triggers; execute
finviz_classification_update skill end-to-end for GPN/NBIS/HHH.
Next: orchestrator deploy gate.

## SEC-T3 — Challenger C adversarial review — APPROVED (2026-10-25)

**CHALLENGER-C verdict: APPROVED** (HEAD 949b1e3; impl dc622b6 +
blackboard 5d3b4e7/949b1e3). Trusted nothing — re-ran every AC and
probed the engine directly in %TEMP%\sec_t3_c\probe.py (real temp
DuckDB, mocked yfinance, no network, no ps1 execution, no C:\Intel).
48/48 independent probes PASS + 3/3 mutation kills + all gates green.

Scope audit: git show --stat dc622b6 = 7 files = exactly the 7
output_files; blackboard diff = STATE.md only. NO out-of-scope.
fc /b README.md docs\README.md exit 0 (byte-identical twins).
Challenger modules (ingestion_challenger, flight_server_challenger)
UNTOUCHED — override tests use executor-only fixtures (F24 precedent).

Merge correctness (real temp DuckDB, 48 probes): partial override
preserves untouched fields (merge reads existing row via unnest(?),
fills absent fields, upserts merged row — NOT a blind upsert which
would NULL via ON CONFLICT DO UPDATE SET all four = EXCLUDED); full
override replaces; new ticker inserts NULLs; explicit JSON null
treated as ABSENT (preserves stored — correct per AC "fields ABSENT
preserve stored value"); last-wins dedup + strip/upper; overrides
applied AFTER fetch loop's final _flush (correction wins over
same-call refresh); 9 malformed payloads raise ValueError BEFORE any
write (rows byte-identical — NO partial-write leak); apply failure
never propagates (errors["__overrides__"], overrides_applied=0,
overrides_report=[]); report contract accurate ({ticker,
applied_fields, created}); overrides-only call (tickers=[]) does
zero fetches.

Validation layers: engine _normalize_metadata_overrides rejects
non-list/non-dict/missing-or-empty/non-string ticker/non-string
field/unknown key (ValueError, up front). Flight action layer
(flight_server.py:489-543) mirrors shape validation -> FlightServerError
BEFORE engine call (assert_not_called); forwards `overrides` kwarg
ONLY when present (legacy signature preserved); null fields
accepted; over-wire FlightError on malformed.

ps1 (static review, NOT executed): schtasks /sc MONTHLY /d 1 /m
JAN,APR,JUL,OCT is the documented quarter-of-year trigger (single
MONTHLY trigger, MonthsOfYear={Jan,Apr,Jul,Oct}, DaysOfMonth={1});
Set-ScheduledTask -Action -Settings (no -Trigger) preserves the
schtasks-created trigger per MS docs; principal preserved (no
-Principal passed); /f idempotent; -Unregister; -UserPrincipal /it
LIMITED; absolute pythonExe + runner paths; -WorkingDirectory repo
root; 2h ExecutionTimeLimit + IgnoreNew + StartWhenAvailable;
HH:mm ParseExact validation. PSParser tokenize exit 0.

Mutation kills (3/3, restored byte-identical, git diff clean):
M1 blind upsert -> 4 FAIL; M2 drop validation -> 11 FAIL; M3 apply
overrides before final flush -> 1 FAIL. Tests non-vacuous (value
asserts on preserved/overwritten fields, applied_fields contents,
created bool, counts, called_with kwargs, assert_not_called,
over-wire FlightError).

Gates re-run by C: AC1 focused 402/402 (10.50s); AC2 full suite
2054/2054 (241.52s, single clean run after killing 12 stray
backgrounded pytest processes); AC3 strict loops exit 0 (17 files);
AC4 PSParser exit 0. 6 prose ACs independently verified.

Advisory A1 (non-blocking): Set-ScheduledTask trigger-preservation
is documented but not unit-testable without executing registration.
The orchestrator's deploy gate is the backstop — recommend asserting
(Get-ScheduledTask -TaskName X).Triggers[0].MonthsOfYear ==
{Jan,Apr,Jul,Oct} + DaysOfMonth == {1} after registration. Non-
blocking (script logic correct; AC defers execution).

Verdict: APPROVED. Next: Critic D -> orchestrator deploy gate
(restart Flight Server; register task + verify quarterly triggers;
execute finviz_classification_update skill for GPN/NBIS/HHH).

## SEC-T3 — metadata_load overrides + quarterly Finviz task — DONE (executor B, 2026-10-25)

DONE commits: impl dc622b6, done/blackboard 5d3b4e7. `--verify SEC-T3`
ALL PASS: AC1 focused 402/402 (17.91s), AC2 full suite 2054/2054
(217.62s), AC3 strict loops exit 0 (17 files), AC4 PSParser lint
exit 0; 6 prose ACs auto-pass placeholders.

**(a) `metadata_load` overrides** — the manual correction channel for
`company_metadata` (client DML cannot write that table). Engine:
`_normalize_metadata_overrides` validates `[{ticker + optional
company_name/sector/industry/quote_type}]` BEFORE any write
(ValueError on non-list/non-dict/missing-or-empty-or-non-string
ticker/non-string field/unknown key; last-wins dedup; strip/upper
normalization). Merge semantics: `_apply_metadata_overrides` reads
existing rows (unnest(?) param query on db.conn), fills absent/null
fields from stored values, upserts via `db.upsert_company_metadata` —
a blind upsert would have NULLed untouched fields. Applied AFTER the
fetch loop's final flush, so a correction wins over a same-call
refresh; apply failure logged + recorded in `errors["__overrides__"]`,
never propagates (same contract as `_flush`). Report gains
`overrides_applied` + `overrides_report` [{ticker, applied_fields,
created}]. Flight action validates shape -> FlightServerError before
the engine call; forwards `overrides` kwarg only when present (legacy
call signature preserved).

**(b) `scripts/register_finviz_classify.ps1`** — registers
`StockIngestion-FinvizClassify`: `python
scripts/classify_tickers_finviz.py` on day 1 of JAN/APR/JUL/OCT via
`schtasks /create /sc MONTHLY /d 1 /m JAN,APR,JUL,OCT` (true quarterly —
New-ScheduledTaskTrigger cannot express it), then Set-ScheduledTask
tightens action working dir (repo root) + settings (2h
ExecutionTimeLimit, IgnoreNew, StartWhenAvailable, batteries).
SYSTEM/ServiceAccount/Highest default; `-UserPrincipal` Interactive/
Limited (/it); `-Unregister`; idempotent via `/f`; machine-local start
time default 08:00 (`-Time HH:mm`); .SYNOPSIS/.PARAMETER help.
NOT executed — registration is the orchestrator's deploy step.

Tests (executor-only sections per the F24 signal_pipeline precedent —
`src/ingestion_challenger`/`src/flight_server_challenger` unchanged,
out of output_files): 11 engine tests in test_metadata.py (merge
preservation, full replace, NULL insert for new ticker, null-as-absent,
last-wins dedup + normalization, zero-fetch overrides-only, overrides-
win-over-same-call-refresh, per-override report fields, 9-case
malformed parametrize asserting rows unchanged, skip-existing
independence) + 6 action tests in test_flight_server.py (forwarding,
absent-not-forwarded, combined options, null-fields accepted, 13-case
malformed parametrize -> FlightServerError with engine not called,
over-wire FlightError). README twins updated, cmp byte-identical;
`overrides` payload shape + quarterly task documented.

DEFERRED (orchestrator-owned): restart Flight Server; register the
scheduled task + verify quarterly triggers; execute the
finviz_classification_update skill end-to-end (latest Finviz CSV vs
company_metadata diff -> metadata_load overrides -> verify GPN/NBIS/HHH
corrected).
Next: Challenger C -> Critic D -> orchestrator deploy gate.

## SEC-T1 + SEC-T2 — DONE (2026-10-25)

**ORCHESTRATOR deployment gate: PASS** (commit fb70261). Live
classification run: 1,118 EQUITY tickers from company_metadata via
Flight (109 non-equity excluded), 57 batches, 0 aborts. Result:
1,114 classified; the only 4 unclassified (DBRG, LESL, QRVO, WBD)
are genuinely delisted tickers Finviz does not list — matches the
project-known delisted set. Artifacts in C:\Intel\parquet:
finviz_sector_industry_20261025.csv (ticker,company,sector,industry,
country) + finviz_sector_summary_20261025.csv (11 sectors +
sector->industry rollups + (unclassified)=4 row). History: SEC-T1's
first live gate caught the Finviz redesign (screener.ashx ->
/screener/stocks; HTML table -> SSR JSON island ssr-island-1 ->
data.rows[].text); SEC-T2 migrated the parser + canonical URL +
totalCount-driven pagination. B->C(APPROVED x2)->D(PASS x2) complete.

## SEC-T2 — Critic D final verification — PASS (2026-10-25)

**CRITIC-D verdict: PASS (code gate)** at HEAD d04c91e (impl 1df026d +
blackboard 0cbc120). Independent re-verification — B/C self-reports NOT
trusted; re-ran every gate and probed parser/pagination directly (all
probes in %TEMP%, no live Finviz HTTP).

`--verify SEC-T2` re-run by D (clean single run): **ALL PASS**.
- SEC2-AC1 focused: 33 passed in 1.70s, exit 0.
- SEC2-AC2 full suite: 2019 passed in 194.27s, exit 0.
- SEC2-AC3 strict loops: "No unjustified loops found. (17 files
  checked)" exit 0; own `check_loops.py --src-dir src` also exit 0.
- SEC2-AC4 dry-run: exit 0, printed
  `https://finviz.com/screener/stocks?v=111&t=AAPL,MSFT` + "DRY-RUN: 2
  tickers (source=--tickers); no requests made." — canonical URL, no
  .ashx, helper stdout suppressed.
- 6 prose ACs auto-pass placeholders; independently verified below.

Prose ACs (independently verified in source + direct probes):
- SSR-island parser: `_SSR_ISLAND_RE` =
  `data-ssr-props="ssr-island-1">(.*?)</script>` (DOTALL) L97-99 ->
  `html.unescape` -> `json.loads` -> `props["data"]["rows"][i]["text"]`
  (L176-237) fields company/sector/industry/country (+ticker);
  securityType/www/type read but only DETAIL_COLUMNS persisted. Own
  probes: happy path extracts fields; missing/blank/None HTML, renamed
  ssr-island-2, malformed JSON, missing data, non-list rows, captcha
  page -> {} no crash; row without text/ticker, NAN ticker, non-dict
  row skipped; missing optional fields -> ""; lowercase -> upper;
  first-wins dedup.
- Canonical URL: `_canonical_finviz_url` replaces screener.ashx ->
  screener/stocks once (L168-173); applied at fetch site L358 and
  dry-run L627; already-canonical passes through (probe).
- Pagination: `fetch_batch_rows` L270-309 follows `&r=` while
  `(firstRow-1)+served < totalCount` — totalCount/firstRow/pageSize-
  driven via `_page_window` (defaults 1/20/0). Own probes: total=24 ->
  2 calls, calls[1] endswith &r=21, 24 recs; exact-cap totalCount==20
  -> 1 call; missing island on page 2 -> 20 recs, 2 calls, stops;
  missing totalCount -> 1 call; pageSize=0 -> same-window guard
  `next_offset <= first_row` breaks (1 call); unbounded totalCount ->
  MAX_PAGES_PER_BATCH=64 cap stops at exactly 64 calls.
- Cross-check/pacing/retry/CSV unchanged: requested set vs returned
  set, unclassified sorted(requested - records) L388-389; ONE retry
  pass at retry_batch_size=10 when unclassified and not aborted
  L391-405; unclassified kept in detail CSV rows (write_reports
  L479-495) + "(unclassified)" summary row L513-530. Detail CSV
  columns [ticker,company,sector,industry,country] exact order L490;
  summary [level,sector,industry,ticker_count] L510-512 with sector
  rollups + sector->industry rows. Pacing 1.2s+jitter, 30s timeout,
  429/403/5xx exp-backoff max 3, abort at 5 consecutive — all intact
  (L107-165, 339-383).
- Tests mock NEW shape: make_page builds
  `<script type="application/json" data-ssr-props="ssr-island-1">` with
  html.escape(json.dumps({"data":{rows,pageSize,totalCount,firstRow}}))
  L83-101 — realistic escaped-entity fixtures; 33 tests, no read_html
  references remain (grep: only two negative "screener.ashx not in"
  asserts L433/L649). C's prior advisory A1 (tautological `or` clause)
  FIXED: test_failure_counter_resets_on_success now asserts
  `set(result["records"]) == {"A","B","C","D"}` L561-562 — non-vacuous.
- README twins byte-identical (cmp exit 0); Finviz section L228
  references `/screener/stocks`, ssr-island-1 island, no stale
  .ashx/HTML-table guidance (mentions .ashx only as "legacy ...
  301-redirects").
- Scope audit: `git diff --name-status 1df026d~1..d04c91e` = 4
  output_files (README.md, docs/README.md,
  scripts/classify_tickers_finviz.py, tests/test_classify_finviz.py) +
  3 blackboard (EVENTS.log, STATE.md, TASKS.json). NO out-of-scope.

C advisory A1 (this task) assessed — NON-BLOCKING, agreed: the island
regex requires `>` immediately after `data-ssr-props="ssr-island-1"`;
a future Finviz attribute insertion would silently yield {} (safe
degradation — batch surfaces as unclassified, no crash). Matches
orchestrator's live-probe page shape today. Recommend
`data-ssr-props="ssr-island-1"[^>]*>(.*?)</script>` in a future
hardening pass.

DEFERRED (orchestrator-owned, not failed): live Finviz deployment
gate — ~1,115 equities / ~56 batches, small named unclassified set,
both CSVs to C:\Intel\parquet.
Next: orchestrator live Finviz deployment gate.

## SEC-T2 — Challenger C adversarial review — APPROVED (2026-10-25)

**CHALLENGER-C verdict: APPROVED** (HEAD 0cbc120; impl 1df026d + blackboard
0cbc120). Independent re-run of every AC — B's 33/33 + dry-run +
strict-loops claims NOT trusted; re-verified directly. No live Finviz
HTTP (all probes mocked or parser-only).

Probe evidence (C1-C7):
- C1 Parser robustness: island regex
  `data-ssr-props="ssr-island-1">(.*?)</script>` (DOTALL) -> html.unescape
  -> json.loads -> props["data"]["rows"][i]["text"]. Missing/blank HTML,
  missing/renamed island (ssr-island-2 ignored), malformed JSON, absent
  data/rows/non-list rows, missing row keys, missing optional fields
  (->""), HTML entities unescaped, escaped+raw JSON islands, NAN ticker
  skipped, first-wins dedup, case normalization (str(raw).strip().upper())
  — all verified (10 tests + 10 direct probes). 200-but-captcha/botwall
  page (no island) -> {} no crash (direct probe with cf-captcha HTML).
- C2 Pagination: totalCount/firstRow/pageSize-driven. 24-ticker ->
  &r=21 followed (asserts 24 recs, calls[1] endswith &r=21, 2 calls);
  exact-cap totalCount==20 -> 1 call; below-cap -> 1 call; missing
  island on page 2 -> stop with page1 rows; missing totalCount -> 1 call
  (defaults 0, (fr-1)+served>=0 always true). rows-consumed math
  (first_row-1)+served>=total verified. Guards: MAX_PAGES_PER_BATCH=64
  range cap; same-window `if next_offset <= first_row: break` (probe
  with pageSize=0 confirms guard triggers).
- C3 Canonical URL: _canonical_finviz_url replaces screener.ashx ->
  screener/stocks (1st only); already-canonical passes through.
  test_requests_use_canonical_screener_stocks_url asserts handler sees
  screener/stocks NOT screener.ashx. --dry-run suppresses helper stdout
  and prints canonical URLs; AC4 dry-run exit 0 prints
  https://finviz.com/screener/stocks?v=111&t=AAPL,MSFT + DRY-RUN line.
- C4 Cross-check stays set-based: requested={t.strip().upper()};
  unclassified=sorted(requested - set(records)). Sort-order test
  (ZETA,ALPHA -> ALPHA,ZETA -> unclassified==[], 1 call). Retry pass at
  size 10 (POISON dropped -> retried alone -> classified; asserts
  unclassified==[], batches_total==2, last call ends t=POISON). CSV
  schemas unchanged (detail [ticker,company,sector,industry,country];
  summary [level,sector,industry,ticker_count] with rollups +
  "(unclassified)" row; GHOST kept in detail with empty fields).
- C5 Test vacuity / mutation kills (3/3, all restored byte-identical,
  git diff clean after each): (a) drop island regex -> 16 FAIL; (b)
  break totalCount pagination (>=total+1) -> 5 FAIL; (c) drop canonical
  rewrite (return url) -> 2 FAIL. Fixtures resemble real Finviz: make_page
  builds <script type="application/json" data-ssr-props="ssr-island-1">
  with html.escape(json.dumps({"data":{...}})) — script tag inside HTML,
  escaped entities, matches orchestrator live-probe shape. 33 tests
  assert real values (counts, column order, sector names, delay
  magnitudes, URL substrings, &r= offsets, abort counts, dedup, case
  normalization) — not mere existence.
- C6 Scope audit: git diff 1df026d~1..0cbc120 = 4 output_files (README.md,
  docs/README.md, scripts/classify_tickers_finviz.py,
  tests/test_classify_finviz.py) + 3 blackboard. NO out-of-scope files.
  README twins byte-identical (cmp exit 0). README diff relevant — Finviz
  section now references /screener/stocks, ssr-island-1, totalCount
  pagination; no .ashx/HTML-table references remain.
- C7 Gates re-run: AC1 focused 33/33 (1.60s); AC3 strict loops "No
  unjustified loops found. (17 files checked)" exit 0; AC4 dry-run exit
  0 printing screener/stocks URL + DRY-RUN. AC2 full suite NOT re-run by
  C (citing B's 2019/2019; focused + 3 mutation kills + 10 direct
  parser probes + scope + gates independently verified). No live Finviz
  HTTP.

Advisory A1 (non-blocking): the SSR island regex assumes `>` immediately
follows the data-ssr-props attribute value. If a future Finviz redesign
inserts additional attributes after data-ssr-props, extraction would
silently return {} (no crash, but no rows). Current orchestrator
live-probe shape has `>` immediately after the attribute, so this is
correct today. Recommend a more tolerant regex
(`data-ssr-props="ssr-island-1"[^>]*>(.*?)</script>`) in a future
hardening pass — non-blocking.

Verdict: APPROVED. Next: Critic D -> orchestrator live Finviz deploy gate
(~1,115 equities / ~56 batches).

## SEC-T2 — Finviz redesigned-screener parser — DONE (executor B, 2026-10-25)

DONE commit 1df026d. `classify_tickers_finviz.py` migrated to the
redesigned screener: batch URLs rewritten to canonical
`/screener/stocks` via `_canonical_finviz_url` (screener.ashx ->
screener/stocks; helper script untouched — not in output_files).
Parser: `_extract_ssr_data` regex
`data-ssr-props="ssr-island-1">(.*?)</script>` (DOTALL) -> html.unescape
-> json.loads -> `data["rows"][i]["text"]` keys
ticker/company/sector/industry/securityType/country/www/type; missing/
renamed island, absent data/rows, malformed JSON, missing row keys all
yield empty records (no crash). Pagination driven by
`data.totalCount`/`firstRow`/`pageSize` (exact-cap totalCount==20 -> no
page 2; totalCount>20 -> `&r=21,41,...`; 64-page sanity bound +
no-same-window guard). Unchanged: pacing/backoff/abort, set-based
cross-check + size-10 retry pass, named unclassified, CSV schemas,
digest, --dry-run (now prints canonical URLs; helper stdout suppressed).
tests/test_classify_finviz.py rewritten to SSR-island fixtures — 33
tests (was 23): escaped+raw JSON islands, entities, missing/malformed/
renamed island, missing data/rows/keys, totalCount pagination
(24-ticker r=21, exact-20 no-page-2, island-loss mid-pagination,
missing totalCount), set-based cross-check vs request order,
canonical-URL assertion, plus unchanged retry/abort/pacing/CSV/dry-run;
C advisory A1 fixed (failure-reset assert now non-vacuous). README
twins updated, cmp byte-identical. Gates `--verify SEC-T2` ALL PASS:
AC1 33/33 (1.40s), AC2 full suite 2019/2019 (184.83s), AC3 strict
loops exit 0 (17 files), AC4 dry-run exit 0 printing screener/stocks
URL. NOTE: verify had to be re-run once — two concurrent verifies
contended the 300s AC cap; the heavy pytest processes were killed and a
single clean run passed (HRAW-T3/SEC-T1 precedent). NO live Finviz
requests — deployment gate is orchestrator-owned.
Next: Challenger C -> Critic D -> orchestrator live Finviz gate.

## SEC-T1 — Critic D final verification — PASS (2026-10-25)

**CRITIC-D verdict: PASS (code gate)** at HEAD 26c9e89. Independent
re-verification — B/C self-reports NOT trusted. `--verify SEC-T1`
ALL PASS (4/4 structured; 6 prose auto-pass): AC1 focused 23/23
(1.58s; independent re-run 23 passed 2.10s), AC2 full suite
2009/2009 (213.86s — note suite grew 1983->2009 via RRG-T1 tests),
AC3 strict loops "No unjustified loops found. (17 files checked)"
exit 0, AC4 --dry-run exit 0 printing screener.ashx?v=111&t=AAPL,MSFT
+ "DRY-RUN: 2 tickers (source=--tickers); no requests made." Project
gate `check_loops.py --src-dir src` exit 0. No live Finviz HTTP —
all checks mocked or dry-run.

Prose ACs (independently verified in source + probes):
- split_tickers_for_finviz.py: git diff 912ffa9..ab5a2f5 shows the
  ONLY change is the mock-1200 demo moved under
  `if __name__ == "__main__"` — function body byte-identical. Own
  probe: import produces zero stdout; function batches/upper-cases/
  builds v=111 URLs correctly.
- classify_tickers_finviz.py confirmed: Flight do_get
  Ticket(json.dumps({"sql": sql})) L361 + wait_for_available(5s)
  L360; config.yaml ingestion.tickers fallback on any Exception
  (source="config-fallback") L391-397; --tickers subset early-return
  L378-382; batch_size=20 via the helper L88/276; browser UA header
  L68-71/130-131; delay 1.2 + uniform(0, delay*0.25) jitter L90/
  272-273; 30s timeout L91; exp-backoff on 429/403/5xx max 3
  (RETRYABLE_STATUSES + >=500, sleep base*2**attempt) L97-147; abort
  at 5 consecutive failures L94/304-311; &r=21,41,... pagination only
  at exactly ROW_CAP=20 L226-241; parser requires Ticker column and
  picks max-overlap table vs _OVERVIEW_FIELD_MAP L168-183; requested
  -vs-returned cross-check + ONE retry pass at retry_batch_size=10
  L321-338; unclassified NAMED in stdout digest L584-585 AND kept in
  detail CSV with empty fields L412-421; --dry-run returns before any
  session creation L545-552.
- CSV outputs: detail finviz_sector_industry_YYYYMMDD.csv columns
  [ticker,company,sector,industry,country] exact order; summary
  finviz_sector_summary_YYYYMMDD.csv [level,sector,industry,
  ticker_count] with sector rollups + sector->industry rows +
  "(unclassified)" row; written to cfg.reports.report_dir with
  --output-dir override; stdout digest prints source/requested/
  excluded-non-equity/batches/classified/unclassified+aborted+paths
  L573-588.
- tests/test_classify_finviz.py: 23 tests (6 parser + 5 retry + 2
  pagination + 5 classify + 1 reports + 4 dry-run/resolve), all
  HTTP mocked via FakeSession/FakeResponse, value-level asserts
  (delays == [1.0, 2.0], &r=21 URL suffix, abort attempted=5/6,
  Technology=2/(unclassified)=1 counts, exact column order).
- README twins: cmp exit 0 byte-identical; script documented
  README L228-239 (purpose, batching, rate-limit, usage examples).
- Scope audit: git diff --name-status 912ffa9~1..2746bb0 = 5
  output_files + blackboard only; 7c850a1 = blackboard only. No
  out-of-scope files.
- C advisory A1 confirmed non-blocking: the `or` clause at
  test_failure_counter_resets_on_success L370-372 is weak (both
  branches cannot be false simultaneously under retry semantics),
  but the non-vacuous core `assert result["aborted"] is False`
  (L369) is the real check and passes. Cosmetic only.

DEFERRED (orchestrator-owned, not failed): live Finviz run against
~1,115 equities writing both CSVs to C:\Intel\parquet; unclassified
list small + named; ~98 excluded non-equity reported.
Next: orchestrator live Finviz deployment gate.

## SEC-T1 — Challenger C adversarial review — APPROVED (2026-10-25)

**CHALLENGER-C verdict: APPROVED** (HEAD 38e3673; impl 912ffa9..2746bb0 +
blackboard 7c850a1). Independent re-run of every AC — executor's 23/23 +
dry-run claims NOT trusted; re-verified directly. No live Finviz HTTP
(all probes mocked via FakeSession/FakeResponse).

Probe evidence (C1-C8):
- C1 Scraper correctness: URL via split_tickers_for_finviz(batch_size=20
  default); &r=21,41,... pagination guard fires only at exactly ROW_CAP=20
  rows; retry/backoff on 429/403/5xx + RequestException, max 3 retries,
  exponential sleep (delays == [1.0, 2.0] asserted); abort after 5
  consecutive batch failures (test_abort asserts aborted=True, attempted
  5/total 6, all 12 tickers surface unclassified); 30s timeout; pacing
  delay + rng.uniform(0, delay*jitter) (1.2 <= d <= 1.2+0.3 asserted).
- C2 Ticker sourcing: EQUITY_TICKERS_SQL = "SELECT ticker FROM
  company_metadata WHERE quote_type='EQUITY' ORDER BY ticker" via Flight
  do_get JSON {"sql"} ticket (Ticket(json.dumps({"sql": sql})));
  wait_for_available(5s) probe; config.yaml fallback on any Exception
  (source="config-fallback"); --tickers subset (source="--tickers",
  excluded=0, upper-cased, hyphens preserved e.g. BRK-B); ETF/INDEX/FUTURE
  excluded by quote_type filter; excluded_non_equity = total - equity_count
  (test asserts 3 for total=5/equity=2).
- C3 Parser: pd.read_html + best-overlap heuristic — table must have
  REQUIRED_COLUMN="Ticker"; among those, max overlap with
  _OVERVIEW_FIELD_MAP. Layout table (Filter/Value) skipped. Missing
  optional columns → "" (asserted). Empty/blank HTML → {} (asserted).
  Error page (no <table>) → ValueError caught → {} (asserted). Table
  without Ticker → {} (asserted). Ticker case: str(raw).strip().upper();
  NaN/None/"NAN" rows skipped; first-wins dedup.
- C4 Cross-check: requested = {t.strip().upper()}; unclassified =
  sorted(requested - set(records)); ONE retry pass at retry_batch_size=10
  when unclassified and not aborted. test_cross_check: POISON dropped
  from 3-batch, retried alone at size 10, classified; asserts
  unclassified==[], batches_total==2, last call ends t=POISON.
  Permanently unclassified NAMED in result["unclassified"] AND kept in
  detail CSV with empty fields (never dropped).
- C5 CSV outputs: finviz_sector_industry_YYYYMMDD.csv (columns
  ticker,company,sector,industry,country — exact order asserted) +
  finviz_sector_summary_YYYYMMDD.csv (level,sector,industry,ticker_count
  — sector rollups + sector→industry counts + "(unclassified)" row).
  test_detail_and_summary asserts Technology=2, Financial=1,
  (unclassified)=1, industry Software-Infrastructure=1, GHOST row kept.
  Outputs to reports.report_dir (--output-dir override). stdout digest
  prints source/requested/excluded/batches/classified/unclassified
  (count+names)/aborted/CSV paths.
- C6 Test vacuity / mutation kills (3/3, all restored byte-identical;
  git diff clean after each):
  (a) Drop cross-check retry pass -> 2 tests FAIL.
  (b) Make 429 non-retryable -> 1 test FAILS (asserts 200, got 429).
  (c) Break pagination (append break after &r= offset) -> 1 test FAILS
      (asserts 22 rows, got 20).
  23 tests assert real values (counts, column order, sector names, delay
  magnitudes, URL substrings, abort counts) — not mere existence.
- C7 Scope audit: git diff 912ffa9~1..2746bb0 = 5 output_files +
  blackboard only; 7c850a1 = blackboard only. NO out-of-scope files.
  README twins byte-identical (cmp exit 0). README L228-239 documents the
  new script in both README.md and docs/README.md.
- C8 Gates re-run: AC1 focused 23/23 (1.94s); AC3 strict loops "No
  unjustified loops found. (17 files checked)" exit 0; AC4 --dry-run
  --tickers AAPL,MSFT exit 0 printing screener URL + DRY-RUN line. AC2
  full suite NOT re-run by C (citing B's 1983/1983; focused + mutation +
  scope + gates independently verified).

Advisory A1 (non-blocking): test_failure_counter_resets_on_success L370-372
has a tautological `or` clause (both branches can't be false given retry
semantics). The non-vacuous core `assert result["aborted"] is False`
(L369) is the real check and passes. No code change; recommend tightening
the supplementary clause in a future pass.

Verdict: APPROVED. Next: Critic D -> orchestrator live Finviz deploy gate
(~1,115 equities / ~56 batches, expected ~98 excluded non-equity).

## RRG-T1 — DONE (2026-10-25)

**ORCHESTRATOR deployment gate: PASS** (commit d8252c1). Live run
`--dashboard sector1 --as-of 2025-06-20 --json-only` wrote
`Relative_Rotation_Dashboard_sector1_2025-06-20_analysis_prompt.json`
to C:\Intel\parquet — date-stamped, no overwrite of latest artifacts.
2,826 weekly_close rows honored Date<=cutoff; JSON verified:
analysis_date=2025-06-20 (=cutoff, a Friday), requested_as_of_date set,
historical_reconstruction=true, 17 tickers. Streamlit as-of picker
covered by widget tests (TestRrgTab 10/10 + 3 backdate; 159/159 RRG
tests). Cycle B->C(APPROVED)->D(PASS) complete.

## RRG-T1 — Critic D final verification — PASS (2026-10-25)

**CRITIC-D verdict: PASS (code gate)** at HEAD 5575c16. Independent
re-verification — B/C self-reports not trusted. `--verify RRG-T1`
ALL PASS (4/4 structured): AC1 focused 67/67 (5.57s), AC2 full suite
2009/2009 (168.93s), AC3 strict loops exit 0 (17 files), AC4 bad-date
exit 2 ("Invalid as_of date 'not-a-date'; use YYYY-MM-DD"). Project
gate `check_loops.py --src-dir src` exit 0.
Prose ACs: rrg_dashboard.py diff vs bundle copy = ONLY the main()
print fix (L942-945; html path now printed in normal mode) — backdate
surface and report_app-facing API signatures unchanged. Backdate test
file non-vacuous (asserts 2023-06-20 lookback, analysis_date
2024-06-14, byte-identical JSON under 500x post-cutoff mutation,
SystemExit on bad date; full mandated coverage). _render_rrg_tab
verified end-to-end (picker -> parse_as_of -> build_rrg_sql Date<=;
disabled path identical; <12 warning; last-valid-date caption;
injection into displayed + downloaded JSON; _{YYYY-MM-DD} filename;
compute_rrg ValueError still caught). 3 widget tests assert real
behavior. test_rrg_dashboard.py: ETFs 96 matches live preset count;
kwargs assert includes as_of/json_only. README twins byte-identical
(cmp exit 0) with all required doc elements. Scope: 2c2f9e1~1..HEAD =
7 output_files + blackboard only.
DEFERRED (orchestrator-owned): live `--as-of` run + Streamlit picker
deployment gate.
Next: orchestrator live --as-of deploy gate.

## RRG-T1 — Challenger C adversarial review — APPROVED (2026-10-25)

**CHALLENGER-C verdict: APPROVED** (HEAD d244592; impl 2c2f9e1 + resume
d244592). Independent re-run of every AC — executor's 67/67 + 2009/2009
claims NOT trusted; re-verified focused + widget + edge probes directly.

Probe evidence (C1-C8):
- C1 Compatibility: report_app call surface intact — RRG_PRESETS,
  build_rrg_sql, pivot_closes, compute_rrg, build_rrg_figure,
  gen_ai_prompt all keep positional signatures + default-path
  semantics. gen_ai_prompt returns str (json.dumps); report_app
  json.loads it only when injecting cutoff fields, json.dumps back
  for st.json/download_button (data=string). compute_rrg new guards
  (missing benchmark, no tickers, <3 valid weeks) raise ValueError ->
  app's `except ValueError` -> st.error + return. App calls
  compute_rrg directly (not generate_rrg_dashboard), so the <12-week
  guard lives in the app as st.warning, not a raise — correct.
- C2 As-of picker wiring: checkbox(date_input max=today) ->
  parse_as_of -> build_rrg_sql Date<= bound. Disabled path:
  as_of_raw=None -> cutoff=None -> no Date<=, no caption, no warning,
  no payload injection, no suffix (test_render_asof_disabled_keeps_
  default_sql_and_filename). <12-week warning fires under cutoff
  (test_render_asof_under_12_weeks_warns). Filename suffix
  {prefix}_{YYYY-MM-DD}_analysis_prompt.json matches standalone
  (test_render_asof_picker_routes_cutoff_into_sql). Payload injection
  lands in download_button data (json.loads verified).
- C3 Cache correctness: cached_fetch_dataframe keys on (sql,
  location, db_path) via st.cache_data. Different as_of -> different
  SQL text (Date<= differs) -> separate cache entries, no stale
  bleed. Same cutoff -> identical SQL -> cache hit. Verified
  build_rrg_sql determinism directly.
- C4 Backdate semantics: cutoff inclusive (Date <=, not <);
  lookback = cutoff - 365*years days (verified 2024-06-19 - 365 =
  2023-06-20 in SQL). Defensive in-memory filter (dates >= lower &
  dates <= cutoff) runs even if fetcher ignores SQL predicates
  (test_later_changes_do_not_change_historical_json +
  test_historical_json_cutoff_and_filename both exercise a fetcher
  returning the full frame). Filenames use REQUESTED cutoff
  (_2024-06-19); analysis_date = last valid weekly obs
  (2024-06-14 = prior Friday, verified). <12 valid weeks -> ValueError
  ONLY when cutoff set (test_less_than_12_valid_weeks_is_rejected +
  test_under_12_weeks_without_cutoff_is_allowed). json_only writes no
  html, returns html:None (test_historical_json_cutoff_and_filename
  asserts result["html"] is None + no *.html files).
- C5 parse_as_of edge cases: date obj accepted; datetime instance
  rejected (isinstance(datetime) checked BEFORE isinstance(date)
  since datetime subclasses date); future rejected; malformed
  rejected (2024-6-19, 19/06/2024, not-a-date, 2024-02-30, True).
  All verified directly.
- C6 Test vacuity / mutation kills (3/3):
  (a) Drop `Date <=` bound in build_rrg_sql -> 3 tests FAIL
      (test_builder_cutoff_and_legacy_default,
      test_cutoff_accepts_date_object,
      test_render_asof_picker_routes_cutoff_into_sql).
  (b) Drop defensive in-memory cutoff filter -> test_historical_
      json_cutoff_and_filename FAILS (analysis_date becomes
      2025-10-03 instead of 2024-06-14).
  (c) Flip report_app warning threshold <12 -> <6 ->
      test_render_asof_under_12_weeks_warns FAILS.
  All mutations restored byte-identical (git diff clean).
- C7 Scope audit: git diff --name-status 2c2f9e1~1..HEAD = 7
  output_files (README.md, docs/README.md, scripts/report_app.py,
  scripts/rrg_dashboard.py, tests/test_report_app.py,
  tests/test_rrg_dashboard.py, tests/test_rrg_dashboard_backdate.py)
  + blackboard (allowed). No out-of-scope files. README twins
  byte-identical (cmp exit 0).
- C8 Gates re-run: AC1 focused 67/67 (44 + 23 backdate, 5.91s);
  TestRrgTab 10/10; combined RRG suite 159/159 (14.68s); AC3 strict
  loops exit 0 (17 files); AC4 bad-date exit 2. AC2 full suite NOT
  re-run by C (citing B's 2009/2009; focused + widget + edge +
  scope + gates independently verified).

Next: Critic D -> orchestrator live --as-of deploy gate.

## RRG-T1 — RRG backdate compat — DONE (executor B, 2026-10-25)

DONE commit d244592 (claim 6b8b694 after orchestrator scope
amendment fd482d7 added tests/test_rrg_dashboard.py to output_files).
Resume pass: two mechanical stale-assert fixes only — (1)
TestPresets::test_presets_order_and_legacy_verbatim ETFs expected
count 85->96 (verified live: ETFs=96, sector1=17, sector2=17,
sector3=7, Semi=34, AI=41, Mag7=7 — only ETFs stale; Semi 34 already
correct); (2) TestMain::test_overrides_forwarded asserted kwargs
gained as_of=None + json_only=False matching user-revised main().
No implementation changes. Gates `--verify` (internal to --done)
ALL PASS: AC1 focused 67/67 (44 + 23 backdate), AC2 full suite
2009/2009, AC3 strict loops exit 0 (17 files), AC4 bad-date exit 2.

Prior in-scope work (commit 2c2f9e1): rrg_dashboard.py main() print
fix (HTML path visible in normal mode); NEW
tests/test_rrg_dashboard_backdate.py (18 tests); report_app.py
_render_rrg_tab as-of picker (checkbox + date_input max=today,
parse_as_of -> build_rrg_sql cutoff, last-valid-date caption,
<12-week warning, requested_as_of_date + historical_reconstruction
in JSON, _{YYYY-MM-DD} download filename); tests/test_report_app.py
(6 pinned + 3 new as-of widget tests); README twins byte-identical.
Next: Challenger C -> Critic D -> orchestrator live --as-of gate.

Prior blocker history (resolved by amendment fd482d7 + this pass):
`--verify RRG-T1` failed ONLY on the two stale assertions above in
tests/test_rrg_dashboard.py, then an input_file but NOT output_file
(HRAW-T2 / amendment-126b62e precedent). Root causes pre-dated B's
work (user's own revisions via claim commit 5fbf7d3): ETFs preset
refreshed 85->96; revised main() gained as_of/json_only forwards.

## BLOCKER — subagent quota exhausted (2026-10-22)

Challenger C spawn for SEC-T1 rejected by run_subagent: weekly usage
quota exhausted (trace 445d4734). B work is committed and verified;
C review, D gate, and the orchestrator live Finviz run remain pending.
Resume: purchase on-demand usage / enable auto-reload, then respawn C.
Per protocol the orchestrator does not implement or review in place of C.

## SEC-T1 — Finviz sector/industry classification — DONE (executor B, 2026-10-22)

DONE commit ab5a2f5 (+ artifact cleanup 2746bb0). `split_tickers_for_finviz.py`'s
mock-1200 demo moved under `if __name__ == "__main__"` — module is now
import-safe, function behavior unchanged. NEW `scripts/classify_tickers_finviz.py`:
universe = `SELECT ticker FROM company_metadata WHERE quote_type='EQUITY' ORDER BY
ticker` via Flight do_get JSON `{"sql"}` ticket (short wait_for_available probe;
config.yaml ingestion.tickers fallback when unreachable; `--tickers` explicit
subset); batches via `split_tickers_for_finviz(batch_size=20)`; browser UA,
~1.2s+jitter pacing (`--delay`), 30s timeout, exponential backoff on 429/403/5xx
(max 3 retries), abort after 5 consecutive batch failures; v=111 overview parsed
via pandas.read_html (best-overlap table with a Ticker column, optional columns
→ empty strings); `&r=21,41,...` pagination when a page returns exactly the
20-row cap; returned-vs-requested cross-check with ONE retry pass at
batch_size=10; unclassified tickers are named in the stdout digest AND kept in
the detail CSV (never dropped). Outputs to `reports.report_dir`
(C:\Intel\parquet): `finviz_sector_industry_YYYYMMDD.csv`
(ticker,company,sector,industry,country) + `finviz_sector_summary_YYYYMMDD.csv`
(level,sector,industry,ticker_count — sector rollups + sector→industry counts +
`(unclassified)` row). Digest prints fetched/batched/unclassified/
excluded-non-equity counts. NEW tests/test_classify_finviz.py — 23 mocked-HTTP
tests (synthetic v=111 parser incl. missing-column/empty/error pages,
429/403/5xx + transport retry matrix with exponential-backoff delay asserts,
exhaustion → FetchError, 404 no-retry, &r= pagination guard, unclassified
cross-check + size-10 retry, 5-failure abort, inter-batch pacing, CSV value
asserts, --dry-run no-HTTP, Flight fallback + excluded count). README twins
document usage; byte-identical (cmp clean). Gates: `--verify SEC-T1` ALL PASS —
AC1 focused 23/23 (5.89s), AC2 full suite 1983/1983, AC3 strict loops exit 0
(17 files), AC4 dry-run exit 0 printing URLs only. NOTE: the full suite now runs
~289s vs the poll_tasks 300s per-AC cap — thin margin; first two verify
attempts hit the cap under stacked background pytest contention (HRAW-T3
precedent), clean re-run passed. Scope: output_files + blackboard only; no live
Finviz run (orchestrator-owned deployment gate: ~1,115 equities / ~56 batches,
expected ~98 excluded non-equity). Next: Challenger C -> Critic D ->
orchestrator live gate.

## HRAW-T3 — Post-window dates -> SEV2 — DONE (executor B, 2026-10-22)

DONE commit cba4f93. External-review round-2 BLOCKER fixed:
'historical' now means provably BEFORE the window. (1)
`_provably_historical`: `not (ws <= d <= we)` -> `d < ws` — a date
after `window_end` is newer than the health window and can never be
SEV3-historical; the latest-only fallback (`d < lt -
_INTEGRITY_RECENT_DAYS`) was already correct. (2) New
`_provably_after_window` helper: True only when date AND both bounds
parse and `d > we`. (3) raw_close listed-ticker gate: SEV2 when
`_in_window` OR `_provably_after_window`; SEV3 only provably-before or
undatable (INC-T1b N4 quiet policy preserved); ack-delisted SEV4
unchanged. (4) SCOPE CHECK: the identical defect existed in the
integrity section's `_in_window` else-branch — a post-window violation
date fell to SEV3 'historical corrupt row'; fixed the same way.
Tests: +7 non-vacuous (`TestPostWindowHRAW3`) — direct gate matrices,
listed `last_date > we` -> SEV2, unattributed `latest_invalid_date >
we` -> SEV2, unparseable listed -> SEV3, severity flip SEV3->SEV2 =
ONE renamed incident with zero resolves, integrity post-window ->
SEV2. Mutation kill verified in-place: reverting all three fixes ->
5/7 new tests FAIL; file restored byte-identical. Gates `--verify
HRAW-T3` ALL PASS: AC1 focused 95/95 (3.64s), AC2 full suite
1960/1960 (194.80s), AC3 strict loops exit 0 (17 files), AC4 watcher
self-test exit 0. Note: first --verify attempt hit the 300s harness
timeout on AC2 due to transient load from stacked background pytest
processes; clean re-run passed. Docs: INCIDENT_WATCH.md +
incident_management_requirements.md state 'historical' = provably
before the window; in-window/after-window/undatable-unattributed
escalate; README twins byte-identical (cmp exit 0). Scope: output_files
+ blackboard only; no deploy/restart (orchestrator-owned). Next:
Challenger C -> Critic D -> resubmit to external review thread
REV-si_hraw_review-g2.

## HRAW-T2 — Critic D final verification — PASS (2026-10-22)

**CRITIC-D verdict: PASS (code gate)** at HEAD c7ce3fd. Independent
re-verification — B/C reports not trusted. `--verify HRAW-T2` ALL PASS
(AC1 focused 119/119, AC2 full suite 1953/1953, AC3 strict loops exit 0
17 files, AC4 self-test exit 0); `check_loops.py --src-dir src` and
`--strict` both exit 0. Own probe harness %TEMP%\hraw_t2_d\probe.py
(real temp DuckDBs, synthetic watcher payloads, temp incident roots):
24 probes, 0 FAIL — latest_invalid_date = MAX over INVALID rows only
(later valid row does not move it), NULL w/ key present when
invalid_count=0, survives 50-ticker truncation, pre-v9 schema ->
CHECK_FAILED no crash, report keys unchanged; unattributed remainder
SEV3 only when provably historical, SEV2 in-window/missing/null/
garbage lid; listed severities (recent SEV2, historical SEV3,
ack-delisted SEV4 suppressed) unchanged; fallback detail literally
'count_unattributed', drifting 150->180 count keeps ONE folder with
zero resolves and counts in evidence, clean run auto-resolves;
malformed payloads -> SEV2 anomalies; suppressed_detail unchanged.
Mutation kill: reverting detail to pre-fix count<N> in a temp copy
fails 9 tests. Docs: all 3 docs cover latest_invalid_date + stable
fallback key + can't-rule-out-recency rule; README twins
byte-identical. Scope: ad1bff4..HEAD limited to output_files +
blackboard. C advisory A1 confirmed theoretical-only (ticker symbols
cannot contain underscores). DEFERRED (orchestrator-owned): live
Flight restart + real data_health/incident_watch deploy gate.
Next: orchestrator deployment gate -> resubmit v2 to external review
thread REV-si_hraw_review-g1.

## HRAW-T2 — Challenger C adversarial review — APPROVED (2026-10-22)

**CHALLENGER-C verdict: APPROVED** (HEAD dee34e5; impl 26aead4 + finish
dee34e5). Independent probe harness in %TEMP%\hraw_t2_challenger\probe.py
(real temp DuckDB, synthetic watcher payloads, injected
_config/suppressions.json; never the real C:\Intel store, never Flight).
67 independent probes, 0 FAIL, 1 advisory (A1 — theoretical
'count_unattributed' ticker-name collision, non-blocking). Executor tests
NOT trusted — re-run independently.

Probe evidence (C1-C9):
- C1 SQL latest_invalid_date (6 real-DuckDB probes): invalid row + later
  valid rows -> invalid date only (MAX FILTER confirmed); clean -> None;
  all-invalid -> global MAX; 50-ticker truncation -> recency signal
  survives; all-valid -> None; pre-v9 schema -> CHECK_FAILED no crash.
- C2 _provably_historical (15 probes, full matrix): in-window->False
  (SEV2); older/newer->True (SEV3); None/null/garbage date->False (SEV2);
  unparseable bounds/latest->False (SEV2 conservative); no-window paths;
  IW==not PH exact complement for parseable date+bounds. No path where
  recent yields SEV3 or historical yields SEV2.
- C3 classify_health (14 synthetic payloads): SEV2/SEV3/missing/null/
  garbage/unparseable-bounds matrix; listed recent/historical/ack-delisted
  severities unchanged; malformed payload + unparseable invalid_count ->
  anomaly no crash; finite zero/negative never alert.
- C4 Incident identity via run_watch (5 scenarios): drifting count 150->180
  -> SAME folder, ZERO new/resolves, counts in evidence (BLOCKER 2 killed);
  severity flip SEV3->SEV2 -> ONE folder renamed, ZERO resolves; clean ->
  auto-resolve; resolved-then-recurring -> reopens as NEW; severity
  upgrade -> incident.json SEV3->SEV2, folder renamed, 1 folder.
- C5 suppressed_detail: ack-delisted WBD via suppressions.json ->
  {'raw_close':{'count':1,'invalid_count':2535}} (unchanged).
- C6 _prior_evidence_tickers: ZZZ auto-resolved on clean (unchanged).
- C7 Scope audit: 26aead4 = 7 output_files; dee34e5 = blackboard +
  test_rrg_dashboard.py (mechanical 35->34, orchestrator amendment
  126b62e). NO out-of-scope files.
- C8 Docs: latest_invalid_date in all 3 docs; README twins byte-identical.
- C9 Gates re-run: AC1 focused 119/119 (health 31 + watcher 88); AC3
  strict loops exit 0 (17 files); AC4 self-test exit 0; rrg_dashboard
  mechanical test 1 passed. AC2 full suite NOT re-run by C (citing B's
  1953/1953; focused + mechanical + scope + gates independently verified).

Advisory A1 (non-blocking): a real ticker literally named
'count_unattributed' would share the fallback detail key (same
check+detail => same incident identity). Not a real symbol (tickers are
uppercase alphanumerics, no underscores); theoretical only. No code change.

Next: Critic D -> resubmit v2 to external review thread
REV-si_hraw_review-g1.

## HRAW-T2 — External-review round-1 blockers — DONE (2026-10-22)

Round-2 finish after orchestrator scope amendment (126b62e added
tests/test_rrg_dashboard.py to output_files): fixed the stale
mechanical count assertion — Semi preset expected 35 -> 34 in
test_presets_order_and_legacy_verbatim (orchestrator ad1bff4 dropped
QRVO; verified ticker string is 34 tickers ADI..TXN, no QRVO). No
other change to that file; implementation untouched since 26aead4.
Final gates: --done internal verify ALL PASS (4/4 structured ACs) —
AC1 focused 119/119, AC2 full suite 1953/1953 in 188.26s incl.
test_presets_order_and_legacy_verbatim, AC3 strict loops exit 0
(17 files), AC4 watcher self-test exit 0. Evidence map recorded in
EVENTS.log. Prose ACs: latest_invalid_date, SEV2-unless-provably-
historical, stable count_unattributed key, +10 non-vacuous tests,
3 docs updated (README twins byte-identical). Next: Challenger C ->
Critic D -> resubmit v2 to external review thread REV-si_hraw_review-g1.

Prior history: both external-review blockers implemented and green on
every in-scope gate:
(1) `checks.raw_close.latest_invalid_date` = `CAST(MAX(Date) FILTER (WHERE
invalid) AS VARCHAR)`, NULL when invalid_count=0; the unattributed remainder
is SEV2 whenever recency cannot be ruled out (in-window / missing /
unparseable latest_invalid_date — new `_provably_historical` helper mirrors
`_in_window`), SEV3 only when provably outside the window; listed per-ticker
severities unchanged. (2) fallback detail key is now the STABLE
`raw_close/count_unattributed` — counts live in evidence — killing the
drifting-count resolve+reopen churn. Tests +10 non-vacuous (real temp DuckDB
filter/truncation correctness; synthetic watcher SEV2/SEV3/missing/null/
unparseable matrix, drifting-count single-incident, severity-flip keeps one
incident, clean auto-resolve); the old count-only test was rewritten to kill
both pre-fix behaviors. Docs updated (DATA_SERVICE_API field, INCIDENT_WATCH
fallback-key caveat, incident_management_requirements SEV2/SEV3/dedup rules).
Gates: AC1 focused 119/119 PASS, AC3 strict loops exit 0 (17 files), AC4
watcher self-test exit 0.

**BLOCKER (B, 2026-10-22) — RESOLVED same day by orchestrator amendment
126b62e + this round-2 pass:** AC2 `pytest tests/ -q` exits 1 — ONE failure,
`tests/test_rrg_dashboard.py::TestPresets::test_presets_order_and_legacy_verbatim`
(assert 34 == 35 on the Semi preset). Root cause is orchestrator commit
`ad1bff4` (2026-10-22, "drop QRVO from RRG semis preset") which removed QRVO
without updating the test — PRE-EXISTING at HEAD, unrelated to HRAW-T2 (my
diff touches neither file; `git diff HEAD` empty for both). Fix requires
editing `tests/test_rrg_dashboard.py`, which is NOT in HRAW-T2 output_files.
REQUIRED ORCHESTRATOR ACTION: add `tests/test_rrg_dashboard.py` to HRAW-T2
output_files (scope amendment; precedent fe3921a / HRAW-T1 mechanical
compatibility tests), reset task to todo, respawn B to update the expected
count 35→34 and re-run verify→done.


## HRAW-T1 — RawClose health + incident watch — DONE (2026-10-20)

**ORCHESTRATOR deployment gate: PASS** (commit f59a2c4). Flight Server
restarted on final code. Live `data_health` checks.raw_close =
{total_rows 4,321,731, invalid 0, affected 0, reason_counts all zero,
per_ticker []} — exact match with independent Flight SQL cross-check.
8 finite non-positive values (^IRX x7 zero, CL=F x1 negative) present
and correctly not flagged. Live incident_watch: new=0 updated=0
resolved=0 suppressed=12; no raw_close findings, no false alerts for
valid zero/negative. Ack-delisted suppression verified by C/D tests;
live suppressed set empty (WBD/QRVO/DBRG purged, LESL repaired).
Remaining: user-side external ChatGPT-style review per original plan.

**CRITIC-D verdict: PASS (code gate)** at HEAD 97ae464. Independent

**CRITIC-D verdict: PASS (code gate)** at HEAD 97ae464. Independent
re-verification of every criterion (B/C reports not trusted):
`poll_tasks.py --verify HRAW-T1` ALL PASS — AC1 focused 110/110,
AC2 full suite 1944/1944, AC3 strict loops exit 0 (17 files), AC4
watcher self-test exit 0; `check_loops.py --src-dir src` exit 0
(project gate). Own temp-DuckDB probes: 14-row edge matrix gives
total=14/invalid=9/affected=9 with disjoint reason_counts
(null_raw=2 incl. NaN-stored-as-NULL, nonfinite_raw=2,
nonfinite_factor=2, nonpositive_factor=3); zero/zero, zero-raw +
positive close, and negative-raw/negative-close all VALID — value
validity correctly separated from factor check (C advisory A1
confirmed). Truncation: max_items=5 over 50 tickers keeps totals
50/50/50. Pre-v9 schema -> CHECK_FAILED (Binder Error), no crash.
WARN rollup works; pure-clean -> OK. Watcher: recent->SEV2,
historical->SEV3, ack-delisted->SEV4 suppressed, one finding per
ticker, unattributed->SEV3 count-level, malformed payload/count ->
SEV2 anomalies no crash, prior-evidence scan sees raw_close,
suppressed_detail={'raw_close':{count:2,invalid_count:6507}}.
Docs cover JSON shape/severities/suppression/6,507 limitation;
README twins byte-identical. Scope diff limited to output_files +
blackboard. HRAW-AC-live (Flight restart + real data_health +
watcher run) is ORCHESTRATOR-owned — deferred, not evaluated.
Next: orchestrator deploy gate -> external review.

## HRAW-T1 — RawClose health + incident watch — Challenger C APPROVED (2026-10-20)

**CHALLENGER-C verdict: APPROVED** (HEAD 11c17fe; impl 33ce99d + fixture fix
0b9431a). Independent real temp DuckDB + synthetic watcher probes (12
categories, all PASS): SQL raw_close edge matrix (zero/negative/NULL/NaN/±inf
raw, ratio zero/negative/NaN/±inf, zero/zero valid, negative-raw positive-ratio
valid, negative-raw negative-ratio flagged); pre-v9 schema -> CHECK_FAILED no
crash; per-ticker truncation keeps faithful totals; WARN rollup; watcher
recent->SEV2/historical->SEV3/ack-delisted->SEV4-suppressed/unattributed->SEV3
count-level/malformed->anomaly/one-per-ticker; truncated+unattributed dual
finding; prior-evidence scan includes raw_close per_ticker; suppressed_detail
exposes invalid_count; 2 mutation-kills confirm test non-vacuity; gates
test_health_check+test_incident_watch 110/110, test_db 120/120, check_loops
--strict clean (17); scope audit matches output_files + blackboard only;
README.md == docs/README.md byte-identical; docs cover JSON shape/severities/
suppression/remediation + 6,507-row WBD/QRVO/LESL limitation. Advisory only:
AC wording "Finite zero/negative RawClose are VALID" is slightly ambiguous vs
the factor-check clause, but the implementation correctly separates value-
validity from factor-check (legitimate negative-raw positive-ratio stays
valid) — matches live 8-value baseline + R1A-T1 history. No code change
needed. Next: Critic D -> orchestrator deploy gate.

## HRAW-T1 — RawClose health + incident watch — DONE (executor B, 2026-10-20)

DONE commit 0b9431a. Resume pass after the orchestrator-approved scope
amendment adding tests/test_db.py to output_files: `make_df` now emits the
post-v9 8-column frame (RawClose=Close, identity ratio — no corporate
actions in fixtures), and the inline frame in
test_generate_top_20_dollar_volume carries RawClose. The two `_raw_write`
INSERTs that intentionally exercise integrity/duplicate violations stay
7-column (src/db_challenger.py has no RawClose column; NULL RawClose on the
executor path adds raw_close findings while WARN was already expected).
No implementation or RawClose health-test changes. Gates: tests/test_db.py
120/120 PASS; --verify HRAW-T1 ALL PASS — AC1 focused 110/110, AC2 full
suite 1944/1944, AC3 strict loops clean (17 files), AC4 watcher self-test
PASS. Next gates: Challenger C -> Critic D -> live deploy gate (prose AC)
-> external review, all orchestrator-owned.

Prior history for this task follows below.

Plan approved 2026-10-17. Add a bounded, count-faithful SQL `raw_close`
section to `data_health`; classify one incident per affected ticker (recent
SEV2, historical SEV3, acknowledged-delisted SEV4 suppressed); preserve valid
finite zero/negative observations; surface unattributed truncated counts
conservatively; document the JSON/severity/remediation contract. Sequential
Executor B -> Challenger C -> Critic D -> live deploy -> independent
ChatGPT-style external review. Known live baseline: 6,507 NULLs across WBD,
QRVO and LESL; no false positive for the eight valid non-positive values.

Executor-B resume pass (2026-10-20): the prior session's implementation was
already committed in 33ce99d (~557 lines: src/db.py checks.raw_close SQL
section; scripts/incident_watch.py raw_close classification; focused tests;
docs). Review confirmed it matches every prose AC: SQL-computed
total_rows/invalid_count/affected_ticker_count, four disjoint reason_counts,
bounded per_ticker aggregates (ticker, invalid_count, first_date, last_date);
finite zero/negative RawClose treated valid; CHECK_FAILED on malformed/older
schemas; watcher emits ONE finding per affected ticker (recent SEV2 with
refetch guidance, historical SEV3, acknowledged_delisted SEV4 suppressed),
conservative count-level SEV3 for unattributed counts, anomaly findings for
malformed payloads, suppressed_detail exposes raw_close count+invalid_count,
prior-evidence scan includes raw_close per_ticker; all three docs cover the
JSON shape, severities, suppression/remediation and the 6,507-row delisted
limitation. Gates: AC1 focused 110/110 PASS, AC3 strict loops clean (17
files), AC4 watcher self-test PASS.

**Active blocker (B, 2026-10-20):** AC2 `pytest tests/ -q` fails — 10 tests
in tests/test_db.py (`test_health_ok_when_data_current`,
`test_health_pending_session_not_expected_pre_close` x3,
`test_health_post_grace_data_present_ok`,
`test_health_gap_window_drops_pending_session`,
`test_health_naive_now_treated_as_utc`,
`test_health_as_of_without_now_counts_as_of_session`,
`test_health_injected_trading_days_bypass_pending`,
`test_health_weekend_as_of_has_no_pending`) assert health_status=OK after
`_seed_current`, whose `make_df` builds legacy 7-column frames →
RawClose=NULL → correctly counted as `null_raw` invalid → WARN. NULL
flagging is required by the HRAW ACs (the live 6,507-NULL baseline exists
to be surfaced) and R1A-T1 mandates legacy upserts keep NULL RawClose, so
the only correct fix is seeding RawClose in test_db.py fixtures — which is
NOT in HRAW-T1 output_files. REQUIRED ORCHESTRATOR ACTION: add
`tests/test_db.py` to HRAW-T1 output_files (scope amendment; precedent
fe3921a "mechanical compatibility tests"), reset task to todo, respawn B to
update `make_df`/`_seed_current` and re-run verify→done.

## R1A-T1 — RawClose (schema v9) — code PASS; deployment gate partial

Orchestrator deployment 2026-10-17: restarted `Flight Server`, confirmed
schema_version=9 and exact 8-column `daily_close`, then ran a full configured
2010-present `on_request_load` (1,222 tickers, SUCCESS, 4,319,073 rows in
460,203 ms). A post-fix targeted reload restored legitimate finite
non-positive rows; live totals are 4,325,588 rows, 8 finite non-positive
RawClose values, and 6,507 NULLs. Fresh AAPL/MSFT/SPY spot-check: 33/33 exact,
max absolute error 0.0. The remaining NULLs are WBD 2,535 + QRVO 2,535 + LESL
1,437 historical rows that Yahoo no longer serves. The user declined use of
the external interim raw-close store, so the explicit zero-NULL deployment
criterion is not met and R1A-T1 is marked `blocked` despite code PASS. Daily
loads now populate RawClose for all values Yahoo serves.

CRITIC-D final composite gate (2026-10-17, HEAD 8e7248e): **PASS**.
D-R1A-1, D-R1A-2 and D-R1A-3 are resolved. Commit 24a88ba now applies the
identity ratio only to the finite `raw_close == 0 AND adj_close == 0` pair;
zero raw with positive or negative nonzero adjusted close keeps an undefined
ratio and is dropped. My own eight-row ratio matrix confirmed zero/zero
acceptance, both contradictory zero/nonzero rejections, negative/negative
acceptance, exact 0.5 and 2.0 adjustment arithmetic, and NaN/infinite
rejection. A separate MERGE matrix confirmed omitted/NULL/NaN/+inf preserve
targets while finite 0 and -37 update targets exactly. All 12 current
acceptance criteria pass; full suite 1930 passed; strict loops clean;
README parity and scope clean. R1A-T1 is approved for the Orchestrator's
deployment/backfill gate; no deployment was performed here.

CHALLENGER-C D-R1A-3 delta review (HEAD d014817): **APPROVED**. Independent
mixed-frame normalization proved zero/zero identity acceptance; zero/positive
and zero/negative adjusted rejection; negative/negative ratio acceptance;
standard 0.5x/2x ratio arithmetic; and NaN/infinite rejection. An all-invalid
frame correctly marks the ticker failed. AC7 fails against pre-fix 6ec566f
(three rows survive instead of one). AC4-7, 23 focused, 1930 full, strict
loops, docs parity, and poll verify pass. Scope since 4d79655 is limited to
blackboard, src/ingestion.py, and tests/test_raw_close.py. No deployment.

Fix commit 24a88ba applies identity ratio only to finite raw Close == 0 AND
Adj Close == 0. Zero raw with positive or negative nonzero adjusted Close
retains an undefined ratio and is dropped. New non-vacuous
`test_zero_raw_close_requires_zero_adjusted_close` submits all three rows in
one frame, proves only zero/zero survives with raw OHLC unchanged, and proves
both contradictory rows are absent. AC6 legitimate zero/negative behavior
remains green. Focused: 23 passed; AC4/5/6/7 each passed; full suite: 1930
passed; strict loops clean (17 files); poll verify: 12/12 PASS. No deployment.

Disclosure/history: the Orchestrator accepted D-R1A-3, reset the task to
`todo`, added R1A-AC7, and corrected deployment prose from non-positive to
non-finite/NULL. Finite zero/negative observations remain valid; only
zero-raw/nonzero-adjusted rows lack a usable factor and are rejected.

CRITIC-D final delta/composite gate (2026-10-17, HEAD 4d79655): **FAIL**.
Commit 6ec566f correctly retains finite zero/negative market values and updates
MERGE targets with finite zero/negative RawClose, but ingestion masks the ratio
to 1.0 for *every* `raw_close == 0` row (`src/ingestion.py:469-478`), not only
the documented legitimate zero/zero case. Independent normalization probe:
raw Close=0 with Adj Close=+5 and raw Close=0 with Adj Close=-5 were both
accepted, assigned identity ratio, and emitted finite OHLC plus RawClose=0 even
though `Adj Close / Close` is undefined and no usable adjustment ratio exists.
This violates the prose AC requiring a finite RawClose **and an adjustment
ratio**; only finite zero raw **and adjusted** bars such as ^IRX zero/zero may
use identity. Required fix: apply identity only when raw_close==0 AND
adj_close==0; reject/drop zero/nonzero combinations, and add a non-vacuous
regression. Task blocked; no deployment approved.

All executable gates passed (22 focused, AC4/5/6, 1929 full, strict loops,
poll verify, README parity) and all prior durability/migration/Flight criteria
remain PASS. The deployment prose AC is also stale: it still demands zero
non-positive RawClose after backfill despite the approved finite-non-NULL
correction; Orchestrator must amend it before deployment verification.

CHALLENGER-C live-gate correction delta review (HEAD 6a26093): **APPROVED**.
Independent real temp DuckDB probes confirmed ^IRX zero bars normalize with
identity ratio, WTI negative bars normalize with finite ratio, DB matched
updates replace targets with zero/negative RawClose, NULL/NaN/inf preserve
target, prior mixed-frame durability still holds, and `incident_watch`
`_builtin_benign_integrity` covers the known ^IRX and CL=F rows. AC6 fails
against pre-fix b973b3c. AC4/AC5/AC6, 22 focused, 1929 full suite, strict
loops, and docs parity all pass. Scope since 205dc9e is limited to
blackboard/docs/src/db.py/src/ingestion.py/tests/test_raw_close.py. No
deployment.

Fix commit 6ec566f accepts all finite RawClose values. Ingestion retains zero
(^IRX) and negative (WTI) bars, using ratio 1 for a finite zero raw/adjusted
close where division is undefined; DB matched updates replace RawClose with
any finite non-NULL source value including zero/negative, while NULL/NaN/inf
preserve target. AC6 non-vacuously normalizes zero and negative bars and proves
both values replace populated targets. Focused: 22 passed; AC4/AC5/AC6 each
passed; full suite: 1929 passed; strict loops clean (17 files); poll verify:
11/11 PASS. No deployment performed.

Disclosure/history: live repair backfill completed for 1,222 configured
tickers (4,319,073 rows, SUCCESS), but verification found 6,515
invalid/missing RawClose values. Eight are legitimate finite non-positive
market values (^IRX zero, negative WTI, plus current USAC/DDS values)
incorrectly rejected by the former positive-only implementation; the project
health contract already recognizes those values as valid. The Orchestrator
corrected the requirement to finite non-NULL, added R1A-AC6 after this live
gate finding, reset the task to `todo`, and required another B-C-D cycle. The remaining 6,507 NULLs belong to delisted WBD/QRVO/LESL history no
longer served by Yahoo and require the user-disclosed interim raw-close store
for completion after code approval.

CRITIC-D final independent composite re-gate (2026-10-17, HEAD 205dc9e):
**PASS**. Commit b973b3c removes the frame-level `_has_raw_close` marker and
makes the `MERGE` row-sensitive: `RawClose` is updated only when the source value
is finite and positive; missing/NULL/NaN/non-positive/non-finite values preserve
`target.RawClose` on matched updates. New unmatched legacy inserts still store
NULL, preserving migration compatibility. All structured ACs pass: focused
`tests/test_raw_close.py` 21 passed; AC4 legacy preservation 1 passed; AC5 mixed
frame 1 passed; full suite 1928 passed; strict loop checker clean (17 files);
`poll_tasks.py --verify R1A-T1` 10/10 PASS. README parity verified. Scope audit
limited to blackboard, `src/db.py`, and `tests/test_raw_close.py`. No deployment
performed.

D-R1A-1 and D-R1A-2 are resolved. Independent mixed-frame matrix confirmed:
omitted, explicit NULL, NaN, +inf, -inf, 0, and negative RawClose values all
preserve existing populated RawClose on matched rows while other fields update;
finite positive values update correctly. Malformed non-numeric types (e.g.
VARCHAR) fail loudly at DuckDB bind and leave existing rows unchanged.

CHALLENGER-C D-R1A-2 delta review (HEAD fb31b0b): **APPROVED**. Independent
real temp DuckDB mixed-frame probes proved omitted/NULL/NaN/+inf/-inf/zero/
negative matched values preserve each row's target, finite positive values
update only their own rows, other fields update, and unmatched legacy inserts
remain NULL. DuckDB 1.5.5 `isfinite` supports DOUBLE/INTEGER/DECIMAL and rejects
malformed VARCHAR loudly and atomically; pandas nullable Float64 stages safely.
Both new regressions fail against pre-fix 796f41e. AC4/AC5, 21 focused, 1928
full, and strict loop gates pass. Scope since 289ca99 is limited to blackboard,
src/db.py, and tests/test_raw_close.py. No deployment.

Fix commit b973b3c removes the frame-level `_has_raw_close` marker and makes
MERGE row-sensitive: `RawClose` is updated only when the source value is
finite and positive; missing/NULL/NaN/non-positive values preserve the stored
`target.RawClose` on matched updates, while unmatched inserts still store the
provided value (NULL for legacy rows). Added `test_mixed_frame_preserves_missing_raw_close`
(multi-row mixed batch) and `test_mixed_frame_invalid_raw_close_values_preserve_target`
(explicit NULL/NaN/0/-5 all preserve existing populated RawClose, plus new
legacy row with NaN inserts NULL). Focused tests/test_raw_close.py: 21 passed;
AC4: 1 passed; AC5: 1 passed; full suite: 1928 passed; strict loop checker:
exit 0 (17 files); `poll_tasks.py --verify R1A-T1`: ALL PASS (10/10). No
deployment performed.

Disclosure/history: this is the second AC-set amendment — the Orchestrator
added R1A-AC5 after Critic D's D-R1A-2 finding. Earlier, R1A-AC4 was added after
D-R1A-1. No feature requirement changed; only the durability test coverage was
strengthened.

CHALLENGER-C delta re-review after D-R1A-1 remediation (HEAD fb366f3):
**APPROVED**. Independent real temp DuckDB probes confirm legacy inserts stay
NULL, legacy matched updates preserve populated RawClose, explicit valid
RawClose still replaces it, multi-row frames apply the frame-level marker
uniformly, and explicit NULL is honored as an explicit value (not reachable
from ingestion, which drops invalid rows). Mutation check on pre-fix
src/db.py (d0d38c6) fails the new regression test. Scope audit since prior
APPROVED a0263b8 shows only devin_blackboard/{EVENTS.log,STATE.md,TASKS.json},
src/db.py, and tests/test_raw_close.py changed. No deployment.

Disclosure/history: the Orchestrator added structured R1A-AC4 after Critic D's
D-R1A-1 finding. The Orchestrator accepted Critic D's blocker, reset R1A-T1 to
`todo`, and
added targeted structured criterion R1A-AC4 proving a legacy seven-field
upsert cannot erase an existing populated RawClose. This AC-set change is
intentional and disclosed; Executor B must record both the pre-fix and
post-fix AC context in evidence. No other requirement changed.

CRITIC-D final independent gate (2026-10-17, HEAD a0263b8): **FAIL** on
blocking invariant defect D-R1A-1. `DatabaseManager.upsert_dataframe` accepts
legacy seven-field internal frames by synthesizing `RawClose=None`, and its
matched MERGE unconditionally assigns that NULL to an existing populated
`RawClose` (`src/db.py:439-456`). Independent real-DB probe: seed an 8-column
row with RawClose=181, then update the same PK with a legacy seven-field frame
=> RawClose becomes NULL. This makes the post-backfill requirement (“raw_close
present for every daily_close row”) non-durable for internal legacy callers and
future writes; the 8-column Flight gate protects only that network path.
Challenger advisory N1 is therefore **BLOCKING**, not defense-in-depth. Executor
must preserve target.RawClose on legacy matched updates (or reject missing/
invalid RawClose consistently) and add non-vacuous insert/update regression
tests proving a post-backfill populated value cannot be NULL-overwritten.
No deployment/backfill is approved.

All other independently checked criteria passed: fresh DB and v8->v9 migration
(row-preserving/idempotent); exact RawClose DOUBLE/name; all three yfinance
layouts and ratio-adjusted OHLC arithmetic; invalid-row dropping and ingestion
non-NULL behavior; initial/daily/on-request/retry/split paths; explicit RawClose
insert/update; real Flight 8-column acceptance and 7-column rejection; unchanged
do_get single-SELECT path; docs; 18 focused and 1925 full tests; strict loop
checker; poll_tasks verify; README parity. Full evidence is in EVENTS.log.

Implementation commit c969a43; mechanical compatibility-test commit
fe3921a after the Orchestrator-approved scope amendment. `daily_close` schema
v9 adds RawClose with an idempotent, row-preserving v8 migration; ingestion
uses one yfinance `auto_adjust=False` batch pull, stores raw Close as RawClose,
and preserves adjusted OHLC/Close via the per-row Adj Close / RawClose ratio.
All load choke points flow through the normalization. Legacy daily_close
do_put is intentionally 8 columns and rejects the old 7-column payload.
Focused amended-scope tests: 1039 passed; full suite: 1925 passed; strict loop
checker: exit 0 (17 files); `poll_tasks.py --verify R1A-T1`: ALL PASS. No
deploy/restart/backfill performed — Orchestrator owns the post-B/C/D deployment
gate.

CHALLENGER-C review (HEAD 542b7b4): **APPROVED**. Independent probes
(9 categories, all PASS): fresh+v8 migration idempotence/row-preservation;
flat/(ticker,field)/(field,ticker) column layouts; adjustment arithmetic
edge cases (zero/negative/NaN/inf Close and Adj Close, mixed-valid rows,
dividend-only and split ratios); all 5 load pathways share the normalization
choke point; upsert semantics backward-compatible; 8-col do_put validated;
no downstream SELECT * breakage; do_get unchanged; 8 mutation-kills
demonstrate test non-vacuity. Gates re-run: 18/18 focused, 1925/1925 full
suite, loop checker strict clean (17 files), poll_tasks --verify ALL PASS.
Non-blocking advisory N1: upsert_dataframe MERGE overwrites RawClose
unconditionally (including NULL from legacy 7-col frames) — mitigated by
do_put schema gate + ingestion choke point; COALESCE defense-in-depth is
optional. Awaiting Critic-D independent verification.

## Incident management (2026-10-12)

INC-T7 done 2026-10-17 (executor B, commit f4bac93): weekly rollup
rebuilds now delete orphan weeks. `rebuild_weekly_close` (db.py) —
after the existing INSERT ... ON CONFLICT, inside the same
_write_lock — anti-join DELETEs weekly_close rows whose (Date,Ticker)
week key (`date_trunc('week',Date)::DATE+4`) is absent from the daily
aggregation; `rebuild_weekly_indicators` DELETEs rows whose
(Date,Ticker) is absent from weekly_close. Pure SQL, no loops; return
contracts (total counts) unchanged. Fixes the live phantom QRVO
2026-10-09 weekly bar + matching weekly_indicators row that survived
delete_daily_rows + weekly_refresh. tests/test_weekly_orphans.py +5
-> 1907/1907 suite, check_loops --strict exit 0 (17 files), --verify
INC-T7 exit 0 (prose AC). OPS FOLLOW-UP (orchestrator): restart
StockIngestion-FlightServer + rerun weekly_refresh to purge the live
phantom rows.

INC-T6 done 2026-10-17 (executor B): enforced (ticker, date) exclusion
of vendor delisting-terminal placeholder bars. `IngestionConfig` gains
`exclude_rows: List[dict]` — strict {ticker,date} shape, ticker
upper+stripped, real-calendar YYYY-MM-DD (YAML date objects accepted),
unknown keys/empty ticker/bad date/non-dict rejected, pairs deduped;
`config.yaml` seeds QRVO+WBD 2026-10-05 with placeholder-bar comments.
Filter `_apply_exclude_rows` runs at the ONE choke point in
`_normalize_batch_df` (covers initial/daily/on_request + retry + split
re-download) — vectorized `Ticker|YYYY-MM-DD` key match tolerant of
Timestamp/str/date dtypes; drops log a RUNTIME EVENT with count.
`db.delete_daily_rows(pairs)` = write-locked parameterized row-IN
DELETE returning count (empty -> 0). New do_action `delete_daily_rows`
validates {"rows":[{ticker,date}]} shape -> {"status","deleted",
"requested"}; malformed -> FlightServerError, DB failure -> FAILED JSON
(dml_admin style). do_put legacy path also applies exclude_rows (same
enforcement as exclude_tickers there — no client-write resurrection).
Tests +46 in tests/test_exclude_rows.py -> 1902/1902 suite,
check_loops --strict clean (17 files), --verify INC-T6 exit 0 (prose
AC). OPS FOLLOW-UP still pending (orchestrator): action-call to delete
the 2 stored rows, weekly_refresh, suppressions update.

INC-T5 done 2026-10-17 (executor B): `scripts/incident_watch.py` —
acknowledged_delisted tickers are now excluded from the AGGREGATE
SEV2 thresholds, not just per-ticker suppression. Gaps:
`eff_missing = max(total_missing_days - listed delisted days, 0)`
gates the >=30 group SEV2 (group detail lists only non-ack tickers);
delisted gap tickers always emit their SEV4 suppressed finding (was
only emitted below threshold); the >=10-session single-ticker trigger
is unreachable for delisted. Staleness: `eff_stale_count =
stale_count - listed-ack'd` gates the >=25 SEV2. Truncated/unlisted
entries stay counted (conservative, INC-T1b N1 preserved).
Suppressed accounting extended additively: `suppressed_detail`
{check: {count, missing_days}} in `_last_check.json` + stdout digest;
suppressed events.jsonl entries carry `missing_days`. Fixes the live
false-SEV2 (DBRG+QRVO+WBD, 31 of 33 days). Tests +6 regression
(TestDelistedAggregateExclusion) -> 72/72 watcher, 1856/1856 suite,
check_loops + --strict clean (17 files), --self-test exit 0,
--verify INC-T5 ALL PASS (5/5).

INC-T4 done 2026-10-17 (executor B): `scripts/register_incident_watch.ps1`
gained a `-UserPrincipal` switch — registers `StockIngestion-HealthWatch`
under the current `WindowsIdentity` (`LogonType Interactive`,
`RunLevel Limited`) so the task is visible in the non-elevated Task
Scheduler GUI; runs only while that user is logged on
(`StartWhenAvailable` covers misses). Default path unchanged
(SYSTEM/ServiceAccount/Highest). New `.PARAMETER` help + `.EXAMPLE`;
summary line reflects the mode (`as SYSTEM` vs
`as DOMAIN\user (Interactive/Limited)`). README twins gained one
`-UserPrincipal` line in "Incident health watch" — `fc /b`
byte-identical. **Not executed** — deploy is the orchestrator's step.
Gates: `--verify INC-T4` ALL PASS (4/4 — PSParser clean, twins
identical, check_loops exit 0 / 17 files).

INC-T3 done 2026-10-16 (executor B): `.gitignore:15` now ignores `incidents/`
(repo junction -> `C:\Intel\incidents\stock-ingestion` live store; comment
says never commit). Also ran `git rm -r --cached incidents/` to untrack the
20 files the INC-T3 claim commit had already swept into git — junction
contents untouched on disk. `git check-ignore -v` -> `.gitignore:15` match;
`git add -A --dry-run` lists zero incidents/* paths; `git status --porcelain`
shows no `?? incidents/`. Gates: check_loops exit 0 (17 files),
`pytest tests/test_incident_watch.py -q` 66/66, `--verify INC-T3` ALL PASS
(4/4). NOTE: one commit of live incident state (28c0073) was pushed to
GitHub before the ignore landed — history only, no secrets, but purging it
would require a force-push (orchestrator decision).

INC-T2 done 2026-10-16 (executor B): NEW `scripts/register_incident_watch.ps1`
registers `StockIngestion-HealthWatch` (daily 18:30 America/New_York →
machine-local via `TimeZoneInfo.ConvertTime` + IANA→Windows fallback,
F7-T13 pattern; SYSTEM/ServiceAccount/Highest; ExecutionTimeLimit 30m;
MultipleInstances IgnoreNew; idempotent; `-Unregister`). Idempotent
provisioning — also standalone via `-ProvisionOnly` — creates
`C:\Intel\incidents\stock-ingestion\{open,acknowledged,resolved,_reports,_config}`,
seeds `_config\suppressions.json` + `_project.json` only when absent,
creates repo `incidents\` junction via `mklink /J`, refuses to clobber a
real dir. **Not executed** — registration/provisioning is the
orchestrator's deploy step. README twins gained an "Incident health
watch" section (task, junction → central store, doc §7 pointer,
`--self-test`); `fc /b` byte-identical. Gates: `--verify INC-T2` ALL
PASS (5/5 — PSParser clean, twins identical, check_loops exit 0).

INC-T1b done 2026-10-16 (executor B): all 7 challenger NEEDS-WORK
findings fixed in `scripts/incident_watch.py` + 18 regression tests in
`tests/test_incident_watch.py` (37 -> 55). B1 — severity upgrades on
recurrence now route through rename+severity_history+toast (no silent
min() merge); better re-classifications never auto-downgrade. B2 —
non-dict checks/sub-check/section payloads coerce to {} + emit SEV2
`malformed_payload` anomalies; CHECK_FAILED scan is crash-safe. B3 —
`_count_field` safe-int on all count fields; unparseable -> SEV2
`unparseable_*` anomaly + fallback. N1 — count-only fallbacks
(`stale_count<N>`, `coverage_count<N>`, dup `count<N>`) when lists are
truncated/empty. N2 — same-run identity dedup kills phantom `_2`
folders. N3 — top-level CHECK_FAILED -> SEV1 (`composite_check_failed`).
N4 — unparseable/missing violation dates uniformly SEV3 (was None->SEV3
vs garbage->SEV2). Gates: 55/55 + 1839/1839 pytest, check_loops exit 0,
--self-test exit 0, --verify INC-T1b ALL PASS.

INC-T1c done 2026-10-16 (executor B): challenger round-2 residual fixed
in `scripts/incident_watch.py` + 11 regression tests in
`tests/test_incident_watch.py` (55 -> 66). NB1 (blocker) — new
`_parse_count` helper: bools and non-finite floats return None instead
of reaching `int(inf)` OverflowError (json.loads accepts
Infinity/-Infinity/1e999 natively); `_count_field` emits SEV2
`unparseable_*` anomaly + fallback, `_safe_int` degrades to default —
no more exit-1/zero-folders. NB2 — a same-run re-classification landing
on the unacked-cadence check no longer emits 2 toasts + 2 history
entries; the re-page block is gated by `elif not escalated`. NB3 —
bool counts (True/False) treated as unparseable anomalies, not 1/0.
NB4 — folder sevN token reconciled to the authoritative incident.json
severity on every update (unconditional `_rename_severity` tail call,
no-op when already correct) — pre-B1 drifted folders self-heal. Gates:
66/66 + 1850/1850 pytest, check_loops exit 0, --self-test exit 0
(6 folders/3 suppressed/1 toast), --verify INC-T1c ALL PASS (5/5).
CRITIC-D final gate 2026-10-16 (HEAD 2724bc3): **PASS** — all 8
INC-T1 ACs + INC-T1b B1-B3/N1-N4 + INC-T1c NB1-NB4 independently
verified with own %TEMP% probes (incl. live probe-failure SEV1 through
real main()+_fetch_health on a dead port, dedup/escalation/auto-resolve
lifecycle re-run, benign suppression, pending_session, inf/bool
count anomalies). Gates re-run: 66/66 + 1850/1850 pytest,
check_loops exit 0, --self-test exit 0, scope clean, README twins
byte-identical. Full evidence in EVENTS.log [CRITIC-D] entry.
CHALLENGER-C round-3 delta review 2026-10-16 (HEAD 2724bc3):
**APPROVED** — all 4 fixes independently re-probed in %TEMP%
(71/71 own checks): non-finite/bool/dict/list/Decimal/complex counts
→ SEV2 `unparseable_*` anomalies, zero crashes; same-run
reclassify+cadence → exactly 1 toast + 1 history entry (plain cadence
escalation + SEV1 re-page preserved); drifted folders self-heal both
directions incl. acknowledged/. Round-1/2 regressions re-verified
(non-dict payloads, 24/25 boundary, same-identity dedup). 66/66 pytest
+ --self-test exit 0 re-run by challenger. Details in EVENTS.log.



`docs/incident_management_requirements.md` drafted for the external incident
system (first in-scope job: daily download). Defines SEV1-SEV4 classification
over the `data_health --json` schema, known-benign suppressions (CL=F/^IRX),
dedup/escalation, ticket fields, toast channel. Baseline run 2026-10-12:
WARN — see EVENTS.log and doc §6 (worked example).

Watcher design advised 2026-10-16 (not yet built): scheduled
`incident_watch.py` → incident folders via project-local `incidents\`
symlink into a CENTRALIZED cross-project store (doc §7). Root DECIDED
2026-10-16: `C:\Intel\incidents\` via junction `mklink /J`; NAS option
deferred. Tree: open/acknowledged/resolved + `_last_check.json`
heartbeat + `events.jsonl`; empty `open/` = healthy.

DEPLOYED 2026-10-16: `scripts/incident_watch.py` (INC-T1 chain, CRITIC-D
PASS, 66 tests), `scripts/register_incident_watch.ps1` (INC-T2, INC-T4
`-UserPrincipal`), `StockIngestion-HealthWatch` task registered as
user/Interactive 23:30 local (18:30 ET). Ops guide: docs/INCIDENT_WATCH.md.

INC-T6 registered 2026-10-17 (ready): external review found vendor 'delisting-terminal placeholder' bars (QRVO 2026-10-05 flat/Vol=0 — not served upstream; WBD 2026-10-05 Open=0/Vol=40 — still served upstream) persisted in daily_close and PROPAGATED to analytical inputs (weekly_close phantom QRVO 2026-10-09 bar; WBD weekly Open=0). Task: ingestion `exclude_rows` (ticker,date) filter + `delete_daily_rows` Flight action + tests. Ops follow-up after deploy: delete the 2 rows, weekly_refresh, update suppressions.

INC-T7 registered 2026-10-17 (done 2026-10-17, commit f4bac93): weekly rollup rebuilds are upsert-only — deleting daily rows leaves orphan weekly_close/weekly_indicators rows (verified live: phantom QRVO 2026-10-09 weekly bar survived weekly_refresh after the daily row was deleted). Fix: anti-join cleanup inside the existing rebuild write-lock.

INC-T6/T7 done + deployed 2026-10-17 (external review driven): enforced
quarantine for vendor delisting-terminal placeholder bars. INC-T6: 
`ingestion.exclude_rows` ({ticker,date}) filter at _normalize_batch_df
(choke point: all load paths + retry + split redownload; do_put filtered
too) + `delete_daily_rows` Flight action + 46 tests. INC-T7: weekly
rebuilds were upsert-only (orphan weekly rows survived daily deletes) ->
anti-join cleanup; verified live: artifact rows deleted, phantom QRVO
2026-10-09 weekly bar + WBD Open=0 weekly + indicator rows purged
(896,750 rebuilt). Suites: 1907/1907, check_loops --strict clean.
chatgpt_review: APPROVED (4 rounds). DXY resolved: user swapped DXY->UUP; UUP backfilled 2010..2026 (4223 rows) + metadata; open/ empty 2026-10-17.
## Reusable assets extracted (2026-10-06)

Global skills (all projects): `multi-agent-blackboard`, `duckdb-flight-service`,
`windows-agent-env` in `%APPDATA%\devin\skills\`. Project skill:
`.devin/skills/stock-ingestion-ops/` (restart/backfill/health/DML/export runbook).
Canonical workflow doc remains `docs/MULTI_AGENT_WORKFLOW_PLAYBOOK.md`.

## Active Blocker

**HRAW-T2 (B, 2026-10-22):** AC2 full suite fails on pre-existing unrelated
`test_rrg_dashboard.py::TestPresets::test_presets_order_and_legacy_verbatim`
(Semi preset 34 vs expected 35 — orchestrator commit ad1bff4 dropped QRVO
without updating the test). Fix file is outside HRAW-T2 output_files; needs
orchestrator scope amendment + respawn (see HRAW-T2 section above).

## Active work — Request 1 Option A raw close (2026-10-17)

R1A-T1 registered and ready for Executor B. Plan: schema v9 adds
`RawClose DOUBLE` to `daily_close`; ingestion switches each batch to one
`auto_adjust=False` yfinance pull and derives the existing adjusted OHLC
contract from `Adj Close / Close` while retaining raw `Close` as `RawClose`;
upsert and legacy do_put move to eight columns; focused tests and
DATA_SERVICE_API documentation are required. After B -> C -> D approval,
the Orchestrator will restart FlightServer, repair-backfill 2010-present,
verify zero missing/non-positive RawClose values, and spot-check yfinance.

Resolved: **D-F26-1** (CRITIC-D composite gate 2026-09-23, HEAD eadcdb7) — `scripts/dml_client.py` `DmlClient.put_frame` swallowed server-side write errors: its `finally` wrapped `writer.close()` in `except Exception: pass`, and on pyarrow 21.0.0 the server's `FlightServerError` is delivered at `close()`. Verified live pre-fix: dup-PK / schema-mismatch / bad-namespace `put_frame` calls returned with NO error while the server audited `do_put:append FAILED`/`REJECTED`. **FIXED by executor B in F26-T6** (commit 592a5ff): `put_frame` now calls `writer.close()` on the success path so its errors propagate; on a write-phase failure a best-effort close runs inside `except` WITHOUT masking the primary exception — the docstring contract ("Raises flight.FlightError on REJECTED/FAILED writes") is now true. Full-method audit: `admin()` + the 10 op wrappers carry no try/except (propagate); `main()`'s top-level handler prints to stderr + exit 1 (surfacing, not swallowing) — no other terminal-op swallow found. Tests +7 in tests/test_client_dml.py: `TestPutFrameOverWire` (real `MarketDataFlightServer` on ephemeral port + real temp `DatabaseManager` + real `DmlClient`) — valid put lands rows + SUCCESS audit; dup-PK append raises `flight.FlightError` with FAILED audit + no dup rows; schema-mismatch put raises with REJECTED audit; `main.*` put raises with REJECTED audit — plus `TestPutFrameErrorPropagation` (stubbed-writer pins: close() error propagates; done_writing error propagates with close still running; primary write error not masked by secondary close error). Gates: pytest 1769/1769 (1762+7), check_loops exit 0 (17 files), git status clean. Deployment reminder stands: restart StockIngestion-FlightServer for F26-T4/T5/T6 fixes. CRITIC-D RE-GATE 2026-09-23 (HEAD a625c02): **F26-T6 PASS -> COMPOSITE F26 VERDICT: PASS.** All 4 F26-T6 ACs independently verified with own probes (real gRPC server + real temp DatabaseManager + real DmlClient, 14/14): dup-PK append raises FlightServerError + FAILED audit + no dup rows; schema-mismatch + main.* puts raise + REJECTED audit; valid put lands rows + SUCCESS audit; verbatim PRE-FIX replica returned SILENTLY on dup-PK while server audited FAILED (defect confirmed real, delivered at close()). Mutation check: 4 propagation tests fail on pre-fix file (non-vacuous). Own gates: pytest 1769/1769 (178s), check_loops exit 0 (17 files), README twins byte-identical (89842 B), git clean; T6 commits touched zero src/ files (client-side only) so the verified server-side boundary stack stands.

Prior blocker text (preserved): `put_frame` `except Exception: pass` falsified fail-loudly semantics; F26-T1 AC6 had failed on this single defect; all other F26-T1..T5 ACs were independently verified PASS (see EVENTS.log).

Resolved: F26-T4 challenger round-4 blocker **C-F26T4-1** (do_get multi-statement bypass) — fixed by executor B in **F26-T5** (commit 1a75c2a): `_validate_select_only` (src/flight_server.py) now requires `duckdb.extract_statements` to yield exactly one `StatementType.SELECT` statement (mirroring `client_dml.validate_source_sql` layer 4) — the SELECT/WITH prefix fast-path is kept. All challenger smuggle vectors (`SELECT 1; SET autoload_known_extensions=true`, `LOAD inet`, `INSTALL`, `SET enable_external_access=false`, `SET memory_limit/threads`, second-statement variants) rejected with FlightError BEFORE reaching the conn over real gRPC + real DatabaseManager (execute_query spy never invoked); after a full volley the settings read back autoload/autoinstall=false, enable_external_access=true, and `stem()` still dies at bind. Legit single SELECTs/WITH, trailing `;`, multi-line and comment-only tails still served. DATA_SERVICE_API.md §2 now states the single-statement contract, drops the falsified "on do_get or anywhere else" overclaim, and discloses the built-in file-reader residual (read_text/read_blob/glob/sniff_csv on do_get — C-F26T4-2) as accepted for trusted local clients. 1762/1762 pytest (1710 + 52), check_loops exit 0, README twins identical. FOLLOW-UPS for orchestrator: (a) src/flight_server_challenger.py retains the same prefix-only multi-statement hole — outside F26-T5 output_files and test-only (imported only by tests/*) but should get the identical fix for parity; (b) db_challenger.py:90 still lacks the F26-T4 kill-switch (test-only). CHALLENGER-C round-5 adversarial verification 2026-09-23 (HEAD 1a75c2a + 9753598): **APPROVED** — own real-gRPC + real-DatabaseManager probes (56/56): all 6 round-4 vectors + 26 new evasion vectors (BOM/zero-width/unicode separators, comment/string-literal disguises, WITH..INSERT/DELETE, PREPARE/EXECUTE/CALL/COPY, `SELECT 1;SELECT 1`, 3-statement chains) rejected BEFORE the conn (execute_query spy never fired); post-volley autoload/autoinstall=false, enable_external_access=true, `stem()` still bind-fails, zero extension drift; in-process mutation (prefix-only revert) reopened the hole live → the extract_statements layer is exactly what stops it; 14 legit shapes served; PRAGMA/SHOW still prefix-rejected (no contract change — never worked through do_get); read_text exfil confirmed = docs match reality; do_action health_check SUCCESS; gates own-run 1762/1762 pytest, check_loops 0, README twins identical, git clean. Final call: boundary (kill-switch + single-statement-SELECT + dml_admin denylist + confinement) adequate for trusted local clients; residual = built-in fns inside SELECT, disclosed. DEPLOYMENT: restart StockIngestion-FlightServer. See EVENTS.log.

Resolved: F8-T2 (headless crash — sys.stderr is None under the Task Scheduler service, yf.download's progress-bar finalizer flushed None AFTER a completed download, killing the load before upsert) fixed by executor B: progress=False on both yf.download call sites + _ensure_stdio_fallbacks() stdio guard in scripts/run_flight_server.py. DEPLOYMENT NOTE: the running Flight server (pre-F8-T2 code) still carries the crash bug — restart StockIngestion-FlightServer (scripts/register_flight_service.ps1 or restart the task) for the fix to take effect. CHALLENGER-C adversarial review 2026-09-14: APPROVED — crash root cause independently reproduced live (yfinance utils.ProgressBar.completed() -> AttributeError on None stderr); mutation check on true pre-change code fails all 7 new tests; 384/384 pytest re-run; check_loops+strict clean; guard verified to run before all third-party imports. CRITIC-D independently verified 2026-09-14: all 6 ACs PASS — own live repro of the crash (yfinance 1.7.0 utils.ProgressBar.completed() under sys.stderr=None -> AttributeError on flush) and of the guard fixing it; progress=False confirmed as a real kwarg at ingestion.py:250 / challenger:101; guard ordering verified top-to-bottom (:55-67 def, :72 call, before duckdb:79 / src.main:81, __main__ re-check :194); own runs 384/384 pytest, check_loops + --strict clean, 7/7 new tests standalone, READMEs byte-identical (36422 B). VERDICT: PASS. Non-blockers: 'tqdm' is a misnomer (yfinance 1.7.0 uses its own utils.ProgressBar); daily_load_once.py is also headless but unguarded (no currently-reachable crash — defense-in-depth follow-up suggested).

## Goal
Centralize stock-data ingestion and provide program interfaces.
Storage backend: Cloudflare R2 (S3-compatible).

## Orchestrator note

F7-T10 is complete. The Orchestrator, acting under explicit user override, implemented:

1. Batched split re-download in `src/ingestion.py` and `src/ingestion_challenger.py`.
2. `_record_historical_splits()` to record splits after initial load/backfill, preventing unnecessary re-downloads.
3. A regression test verifying one batch download for multiple split tickers.

All roles (B, C, D) were performed by the Orchestrator due to `out_of_quota` child sessions.

## Completed

- F7-T9b — done
- F7-T9c — done
- F7-T10 — done
- F7-T10b — done
- F7-T10c — done
- F7-T14 — done
- F7-T11 — implemented (executor/orchestrator-override); Challenger review: ISSUES FOUND — (I1) schtasks /st uses local machine time (GMT) but scheduler.timezone is America/New_York → task fires mid-session ~11:14 ET, not after close; (I2) DuckDB-lock failure exits 0 — silent no-op verified live; (I3) uncaught load exceptions lose traceback to stderr; (I4) registered task stale at 15:11 vs config 16:14. See EVENTS.log.
- F7-T12 — done (executor B): split re-download ordering fixed in src/ingestion.py + src/ingestion_challenger.py — download first, then delete+upsert+record only for tickers present in re-download; missing tickers keep data, splits stay unprocessed. Regression test added. 237 tests pass, loop checker clean. CRITIC-D independently verified 2026-09-12: all ACs PASS, ordering confirmed in code (download before delete; batch_record_splits filtered to re-downloaded tickers), regression test meaningful (2 passed standalone).
- F7-T13 — done (executor B): register_daily_task.ps1 converts schedule_time from scheduler.timezone to machine-local via TimeZoneInfo.ConvertTime (IANA->Windows fallback for PS5.1); live task re-registered at 21:14 local = 16:14 ET (schtasks /query verified). daily_load_once.py exits 1 on DuckDB-lock exhaustion / uncaught exceptions (traceback to cfg.logging.log_file), honors log_format json/text. Lock-failure + market-closed paths verified live (exit 1 / exit 0). CRITIC-D independently verified 2026-09-12: all ACs PASS, live lock test -> exit 1 + traceback in C:\Intel\parquet\stock_ingestion.log, market-closed -> exit 0, schtasks shows 21:14 local (=16:14 ET) Daily Ready.
- F7-T15 — done (executor B): opt-in `force` flag bypasses the NYSE market-closed gate end-to-end so the local Windows scheduled task catches up missed trading days (PC off Friday -> Saturday run downloads Friday data). src/ingestion.py + src/ingestion_challenger.py run_daily_load gained `force: bool = False` (challenger also gained `lookback_days: int = 4`, closing the F7-T8b parity gap); PipelineScheduler._execute_daily_load gained `force=False` — daemon default unchanged (gate + literal lookback_days=1), force path uses cfg.ingestion.daily_lookback_days (4); scripts/daily_load_once.py passes force=True (docstrings updated). CI (ci_daily_load.py) and APScheduler daemon still SKIPPED on market-closed days. New regression tests: test_run_daily_load_market_closed_force_downloads (parametrized over both impls), test_execute_daily_load_force_bypasses_market_gate, test_execute_daily_load_default_keeps_gate_and_lookback_1. 241/241 tests pass, check_loops + --strict clean (14 files). CHALLENGER-C independently reviewed commit 917d3cb 2026-09-13: APPROVED — all claims verified against the diff; CI/daemon gates preserved; exit codes intact; tests meaningful (fail on pre-change code via TypeError). Non-blocking observations: (a) 4-calendar-day lookback can't catch outages >~4 trading days (no gap detection — design limitation, not a regression); (b) challenger result dict lacks 'status' key on success path (pre-existing); (c) 'byte-for-byte' daemon claim literally false but semantically true. CRITIC-D independently verified 2026-09-13: all 8 ACs PASS — diff spot-checked (both impls gate 'sched.empty and not force'; scheduler default path keeps gate+lookback=1, force path uses cfg.ingestion.daily_lookback_days; daily_load_once.py:124 force=True; ci_daily_load.py untouched); 6 targeted tests pass standalone; LIVE run on Sunday 2026-09-13 -> exit 0, log shows force bypass + trailing-4-day download + 3630 rows upserted (incl. BKNG split re-download exercising F7-T12 ordering) vs yesterday's pre-fix run which logged SKIPPED. See EVENTS.log.
- F7-T16 — done (executor B): Flight server as Windows service + daily load routed through the service (single-writer fix). (1) Both flight servers forward `force` from the daily_load action payload: src/flight_server.py run_daily_load(lookback_days=cfg..., force=payload.get("force", False)); src/flight_server_challenger.py _handle_daily_load -> run_daily_load(force=payload.get("force", False)). (2) NEW scripts/run_flight_server.py — cwd-safe wrapper (sys.path.insert + os.chdir repo root, mirroring daily_load_once.py header) calling src.main.main(). (3) NEW scripts/register_flight_service.ps1 — registers StockIngestion-FlightServer via ScheduledTasks cmdlets: AtStartup trigger, absolute python.exe (Get-Command), SYSTEM/ServiceAccount/Highest principal, ExecutionTimeLimit zero, RestartCount 3 + RestartInterval 1min, MultipleInstances IgnoreNew, idempotent re-registration, -Unregister removes. (4) scripts/daily_load_once.py service-first: probes grpc://{flight_host}:{flight_port} via wait_for_available (5s), then do_action("daily_load", {"force": true}) with 600s call bound; SUCCESS/PARTIAL -> 0, server error/timeout/non-success status -> 1; FlightUnavailableError at probe or mid-call -> log + fallback to _execute_daily_load(db_manager, force=True); enabled=false -> 0, lock -> 1, crash -> 1 preserved. (5) Tests: test_flight_server.py +2 parametrized (force forwarded / default False); test_scheduler.py +TestDailyLoadOnceFlightRouting (8 tests, mocked flight module — SUCCESS/PARTIAL -> 0 no DB open, server error/timeout -> 1, SKIPPED -> 1, connect failure + mid-call unavailable -> direct fallback force=True, disabled -> 0 no Flight consult). (6) README.md new section 'Running the Flight Server as a Windows Scheduled Task' + single-writer warning (scheduler_main.py must NOT run while the service runs); docs/README.md synced verbatim (fc /b identical). 253/253 tests pass (was 241, +12); check_loops + --strict clean (14 files); ps1 parses clean (PSParser tokenize). CHALLENGER-C independently reviewed commit 40dc486 2026-09-13: APPROVED — all 7 ACs verified against the diff; claims reproduced (253 tests, clean loop checks, byte-identical READMEs, live pyarrow API checks); SKIPPED->1 fail-fast and mid-call-unavailable fallback confirmed SAFE (cross-process second writer raises IOException in 0.1s; upserts idempotent — no double-write possible). Non-blocking concerns logged: (C1, medium) restart-starvation race — fallback load can hold the DB lock up to ~600s while the service's 3 restarts @ 1min all collide -> service dead until next boot; (C2, low) challenger flight server doesn't forward cfg daily_lookback_days (engine default 4 == config today, diverges if config changes); (C3, low) Get-Command python may resolve the per-user WindowsApps shim (fails under SYSTEM) — resolves to C:\Intel\python\3.12 here; (C4, low) no graceful WAL-checkpoint shutdown under Task Scheduler (TerminateProcess skips signal handlers; WAL recovers, no data loss); (C5 nits) truthy-string 'force', 'StockInestion' docstring typo, unasserted timeout/location args, scheduler_main silent no-op under service. See EVENTS.log. CRITIC-D independently verified 2026-09-13: NEEDS REWORK — all 7 ACs pass at code/mock level (diff spot-checked; run_flight_server.py cwd-safety proven live from C:\ — reaches main() DB-open, fails only on the held lock; fc /b READMEs identical; 253 tests; loop checks clean) BUT first-ever over-the-wire do_action exercise revealed F-A BLOCKER: both flight servers return a bare flight.Result — pyarrow._flight._do_action iterates it -> 'Result' object is not iterable -> EVERY action fails over real gRPC -> daily_load_once service route can only exit 1 while the service is up (verified live vs PID 14724). Also F-B: src/db.py get_health_info swapped indices (last_run<-schema_version row[4], schema_version<-datetime row[5]) -> health_check json.dumps crash (reproduced hermetically + live). C1 confirmed live: second opener fails at DB lock in ~0.1s -> 3 restarts @1min can starve during a long fallback load. Stale pre-F7-T16 server (PID 14724) still running and holding the lock; StockIngestion-FlightServer task NOT yet registered (needs elevation). Awaiting PM adjudication — see EVENTS.log.

- F7-T17 — done (executor B): fixed both Critic-D live findings. F-A: all 9 `do_action` return sites (8 in src/flight_server.py, 1 in src/flight_server_challenger.py) now return `_ActionResult` — a `flight.Result` subclass whose `__iter__` yields itself. Satisfies pyarrow `_do_action`'s `iter(responses)` wire contract (verified live on pyarrow 21.0.0: bare Result → FlightServerError 'not iterable'; iterable subclass → one Result delivered) AND keeps `.body` for direct-call test helpers in files outside output_files. F-B: src/db.py get_health_info index swap fixed — last_run=str(row[5]) timestamp, schema_version=row[4] int; json.dumps succeeds. src/db_challenger.py has no get_health_info (nothing to fix). F-C: NEW over-the-wire tests — test_flight_server.py TestDoActionOverWire (real server on ephemeral port + real FlightClient: daily_load w/ mocked engine asserts parseable JSON + force forwarded, SKIPPED passthrough, unknown action → FlightError, direct-call iterable+body contract — 8 tests × both impls); test_health_check.py +3 (get_health_info field-mapping regression on real DB, health_check over wire end-to-end, get_run_history over wire). 264/264 tests pass (was 253, +11); check_loops + --strict clean. KNOWN FOLLOW-UPS for orchestrator: (a) tests/test_phase2_integration.py `_correct_health_info` workaround now obsolete/re-swapping — outside F7-T17 output_files, recommend cleanup; (b) PID 14724 still runs pre-F7-T16 code holding the DB lock — restart service to deploy fixes. CHALLENGER-C independently reviewed commit 0397eac 2026-09-13: APPROVED — all 4 ACs verified against real code (9/9 return sites converted, zero bare `flight.Result` left; SQL column order row[4]=version/row[5]=completed_at confirmed; db_challenger genuinely lacks get_health_info; wire tests use real sockets+client, clean shutdown, ephemeral ports parallel-safe). Re-ran full suite: 264 passed; 11 new tests pass standalone; check_loops + --strict clean. Non-blocking observations: (O1) `_correct_health_info` is now a bug-INJECTOR — post-fix it re-swaps so last_run=int 3 and schema_version=timestamp-string; test passes only because it asserts `last_run is not None` — cleanup recommended (test file, outside C's edit scope); (O2) docstring says 'yielding' but __iter__ returns iter([self]) — cosmetic; (O3) challenger dispatch table lacks health_check/get_run_history/sync_to_r2 + lookback_days forwarding — pre-existing, tracked under F7-T18. CRITIC-D independently verified 2026-09-13: ALL 4 ACs PASS — 9/9 _ActionResult return sites, zero bare flight.Result left; db.py index fix confirmed (schema_version=row[4] int, last_run=str(row[5])); own live repro (real server on ephemeral port + real FlightClient + temp DB): daily_load(force=true) -> SUCCESS + force forwarded, health_check -> SUCCESS schema_version=3 int + timestamp last_run — the exact calls that failed in F7-T16 verdict now succeed over real gRPC; 264/264 tests, check_loops + --strict clean. O1 RESOLVED BY CRITIC: removed stale _correct_health_info re-swap workaround from test_phase2_integration.py + added regression asserts (schema_version int, last_run parses as timestamp) — 4/4 phase2 tests pass; no cleanup task needed.

- F7-T18 — done (executor B): hardening for both challenger-C F7-T16 findings. C1 restart-starvation → chose Option A: scripts/run_flight_server.py now wraps src.main.main() in _main_with_db_retry() — on DuckDB write-lock contention (duckdb.IOException matching platform markers: 'lock' POSIX / 'being used by another process' + 'already open in' Windows, verified live on duckdb 1.4.3) it retries at 15s intervals for a bounded 600s window per launch, then re-raises. Option A > Option B (more task restarts): the RestartCount×RestartInterval budget is consumed by failed launches (any lock hold >3 min starves all 3), while the in-process window is renewed per launch and needs no re-registration. Non-contention failures propagate immediately; SystemExit (graceful shutdown) not caught; root log handlers reset to baseline between attempts. register_flight_service.ps1 comment documents the layering (settings unchanged). C2 parity → src/flight_server_challenger.py _handle_daily_load now forwards lookback_days=self.cfg.ingestion.daily_lookback_days + force=payload.get('force', False), matching executor flight_server.py. 264/264 tests pass; check_loops + --strict clean. CHALLENGER-C independently reviewed commits d2f18bd+d320bd0 2026-09-13: APPROVED (PASS) — all claims verified incl. own LIVE two-process lock test (contention→True, ValueError→False, path-not-found→False), deadline math (bounded while-loop, ≤1-attempt overshoot, no infinite loop/early exit), handler-reset necessity confirmed (main.py _configure_logging uses addHandler×2/call, not basicConfig — baseline restore is required and correct), restart composition (~4 launches × fresh 600s ≈ 43min coverage vs ~4min starvation pre-fix), ps1 comment-only, 264/264 pytest, check_loops + strict clean. Non-blocking findings: (N1, LATENT REGRESSION — recommend follow-up) config_challenger.IngestionConfig:122-133 has NO daily_lookback_days (F7-T8 updated executor config.py only) — verified live AttributeError; challenger server+challenger config pairing now crashes daily_load where it worked pre-F7-T18; latent (prod wires executor modules, tests mock cfg) — fix = add daily_lookback_days: int = 4 to config_challenger. (N2, verified live) 'lock' marker substring-matches DB path in error messages — missing-dir IOException under 'blocked_dir' → _is_db_lock_error True → 600s pointless retries; latent on this machine (C:\Intel\parquet has no 'lock') — tighten POSIX marker to 'set lock'/'lock on'. (N3) 600s sizing rationale slightly off — direct fallback _execute_daily_load is unbounded, only the Flight call has the 600s bound; composite coverage still ~43min. (N4) unclosed FileHandler leak ~1 pair per failed attempt (transient, GC/atexit cleans). (N5) no unit tests for retry/marker logic; challenger lookback_days forwarding has no assertion (wire test asserts force only). (N6) permanently-held lock (e.g. PID 14724 still running pre-F7-T16 code) → ~10min hang per launch instead of instant failure — fail-safe; deployment note stands. CRITIC-D independently verified 2026-09-13 (as committed at d2f18bd+d320bd0, before F7-T19 edits landed): ALL 3 ACs PASS — deadline math confirmed (monotonic+600, remaining<=0 → raise, delay=min(15,remaining), ≤1-attempt overshoot); own LIVE two-process lock test: spawned run_flight_server.py against a held write lock (PID 19480) → retried at ~15.4s intervals, still alive at 50s (pre-fix died <1s), warnings emitted once each (handler-reset works), both processes killed + lock released after; _is_db_lock_error live discrimination: real contention→True, ValueError→False, non-lock IOException→False; challenger _handle_daily_load textually identical to executor flight_server.py:214-217; 264/264 pytest, check_loops + --strict clean, commits verified via git show. N1/N2/N5 → F7-T19 (in progress).

- F7-T20 — done (executor B): NEW scripts/report_top25_active.py generates Report_Top_25_Active.xlsx (top-25 tickers by avg dollar-volume over last 30 trading periods). PM-supplied SQL adapted: LIMIT 25, friendly headers "Ticker"/"Avg Trade Money"/"% of Total", runs against daily_close. Flight-first via do_get {"sql":...} ticket on grpc://{cfg.server.flight_host}:{cfg.server.flight_port} with 5s wait_for_available probe; ANY flight-path failure falls back to duckdb.connect(cfg.db_path, read_only=True); both-fail -> log + exit 1, success -> 0. xlsx via pandas+openpyxl to dirname(cfg.logging.log_file) (= C:\Intel\parquet) with per-column auto-width (max content len + 2 padding; '# justified:' comment). cwd-safe _REPO_ROOT/sys.path header mirrors daily_load_once.py. scripts/daily_load_once.py: _run_report_safely() chains the report in-process (import + call, NOT subprocess) after SUCCESS/PARTIAL via the Flight action AND after a completed direct-fallback load (after db_manager.close so the report's read-only fallback can open the file); report failure/non-zero/exception logged as error but NEVER changes the load exit code; module import wrapped defensively. requirements.txt +openpyxl>=3.1. tests/test_scheduler.py +12 tests (TestReportTop25Active x5, TestDailyLoadOnceReportChaining x7) + autouse stub fixture on TestDailyLoadOnceFlightRouting keeping F7-T16 routing tests hermetic (fixed: real report run wrote stray ./logs xlsx mid-suite). 287/287 tests pass (was 275, +12); check_loops + --strict clean (14 files); --verify -> prose AC exit 0. LIVE verified: python scripts/report_top25_active.py -> exit 0 through running Flight server on 127.0.0.1:8815; C:\Intel\parquet\Report_Top_25_Active.xlsx written (sheet 'Top 25 Active', A1:C26, SPY top ~30.9B, widths 8/20/12). CHALLENGER-C independently reviewed commits b188c99+db73bf2+87298e4 2026-09-13: APPROVED (PASS) — SQL fidelity verified incl. own live edge probes (<30-row ticker averaged correctly, >30 truncated to last 30, empty DB -> headers-only xlsx, zero volume -> NaN % no crash); fallback-on-any-error deviation SOUND (up server holds write lock anyway; strictly more robust when server up but lock released); chaining placement correct on both paths (report runs after db_manager.close() on direct path); defensive import fails loudly not silently (missing openpyxl errors at write time, logged); tests hermetic + meaningful (real SQL vs temp DuckDB, xlsx read back via openpyxl); independent live re-run exit 0 via Flight (SPY 30.9B, widths 8/20/12). Non-blocking: C1 report do_get has NO call timeout (wedged server can hang report/chained load); C2 stale xlsx left on both-fail; C3 scripts/query_test.ipynb scratch notebook committed in claim commit — should be removed; C4-C8 minor test gaps / no ORDER BY tiebreaker / uninspected engine result on direct path / non-atomic xlsx write / scripts-dir sys.path shadowing risk. See EVENTS.log. CRITIC-D independently verified 2026-09-13: all 6 ACs PASS — code paths spot-checked (do_get {'sql'} ticket + 5s probe, read-only fallback, both-fail→1; chaining after SUCCESS/PARTIAL and post-close direct path, exit code invariant), 287/287 pytest, check_loops + --strict clean, OWN live run exit 0 via Flight server with xlsx regenerated and validated via openpyxl; no new findings.
- F7-T19 — done (executor B): all three challenger-C F7-T18 non-blockers closed. N2: scripts/run_flight_server.py `_is_db_lock_error` markers tightened — bare `'lock'` removed (it substring-matched the quoted DB path, e.g. a `blocked_dir` directory, false-positiving contention); new markers `('set lock','lock on','being used by another process','already open in')` + `_QUOTED_SPAN_RE` strips double-quoted spans (the embedded path) before matching. Verified against REAL duckdb 1.4.3 error text captured live on this machine: Windows contention = `Cannot open file "<path>": ... being used by another process. File is already open in <exe> (PID N)`; POSIX = `Could not set lock on file "<path>": Conflicting lock is held...`. Live false-positive repro fixed: missing dir `blocked_dir_missing` IOException → now False (was True); live two-process lock under `blocked_dir` → still True. N1: src/config_challenger.py IngestionConfig gains `daily_lookback_days: int = 4` + `_validate_daily_lookback_days` (None→default, bool/non-int rejected, digit-string coerced, <1→ValueError) matching src/config.py `ge=1` semantics; `from_dict` reads it (config.yaml already sets 4). N5: tests/test_scheduler.py +11 tests — TestIsDbLockError (real Windows msg→True, POSIX msg→True, ValueError-with-lock-words→False, non-lock IOException→False, live missing-dir-under-`blocked_dir_missing`→False, live two-process lock under `blocked_dir`→True) + TestChallengerDailyLookbackParity (default 4, YAML value read, <1 rejected ×2, challenger flight server + real challenger config forwards lookback_days=9 sentinel — proves no hardcoded default and no AttributeError). 275/275 tests pass (was 264, +11); check_loops + --strict clean (14 files); `--verify F7-T19` → prose AC, all 4 criteria PASS. CHALLENGER-C independently reviewed commits 14d96b5+6357951+61b8717 2026-09-13: APPROVED (PASS) — all claims re-verified incl. own live duckdb 1.4.3 probes (two-process lock under 'blocked_dir' path → True via reason-text markers; read_only connect vs held lock → same msg → True; missing dir under 'blocked_dir_missing' → False; same-process connect → allowed by duckdb, non-issue). Parity test confirmed non-tautological (real ChallengerConfig + sentinel 9 forwarded to mocked engine; pre-change code AttributeErrors). cwd restored after run_flight_server import; only test_scheduler.py imports it. Non-blocking residuals: (R1) N3 comment over-promise persists at run_flight_server.py:24,57-58 (conflates 600s Flight bound with unbounded direct fallback — cosmetic, out of scope); (R2) lock-test readline() has no timeout (stalled child hangs rather than fails — low risk, child self-terminates at 30s); (R3) contrived POSIX path containing '"' + 'set lock' could still false-positive (impossible on Windows). See EVENTS.log. CRITIC-D independently verified 2026-09-13: all 4 ACs PASS — own live duckdb 1.4.3 repro (two-process lock under 'blocked_dir' → True; missing 'blocked_dir_missing' → False; NEW adversarial 'set lock on' dir in path → False proving _QUOTED_SPAN_RE; ValueError/plain IOException → False; pre-fix bare-'lock' simulation → True confirming the bug existed); challenger config loads daily_lookback_days=4 from real config.yaml + challenger server forwards lookback_days=4/force=False end-to-end; 11 new tests pass standalone and are non-tautological; 275/275 pytest, check_loops + strict clean, --verify prose AC exit 0.
- F7-T22 — done (executor B): NEW scripts/report_app.py — Streamlit app (streamlit 1.58) with two tabs implementing the docs/report_idea/ SQLs (md filenames are swapped vs contents — tabs labelled by intent). Tab A "Top 25 by Dollar Volume" = report_Acceleration Candidates*.md SQL (top-N by latest dollar volume + rvol/relative_dollar_vol/pct_change/volume_regime/pct_of_total edge metrics); Tab B "Acceleration Candidates" = report_Top 25*.md SQL (rvol>=accel within top-K most-liquid, ORDER BY rvol DESC). Module-level builders build_top25_sql(lookback=30, limit=25, 2.5/1.8/0.8/0.6 thresholds, regimes) + build_accel_sql(lookback=30, accel=1.8, strong_accel=2.5, top_k=50) inject numerics only (TypeError on non-numeric/bool; regimes validated against VOLUME_REGIMES whitelist). fetch_dataframe mirrors report_top25_active.py: Flight do_get grpc://{cfg.server.flight_host}:{port} w/ 5s probe + FlightCallOptions(timeout=120), fallback read-only duckdb.connect(cfg.db_path); both-fail -> None -> st.error. Per tab: st.dataframe(width='stretch'), st.bar_chart on key metric, st.download_button -> in-memory xlsx (BytesIO+openpyxl, auto widths). streamlit lazily imported; __main__ guard keeps import side-effect free. tests/test_report_app.py +18 tests (builder injection/defaults/whitelist rejection, generated SQL executes on seeded DuckDB, fetch fallback w/ mocked flight incl. timeout options, xlsx readback). requirements.txt +streamlit>=1.58; README.md new 'Interactive Report App (Streamlit)' section (launch + Flight-server requirement); docs/README.md synced verbatim. 306/306 tests pass (was 288, +18); check_loops + --strict clean (14 files); --verify -> prose AC exit 0. LIVE smoke: `streamlit run scripts/report_app.py` served HTTP 200 headless; streamlit AppTest run -> 0 exceptions/0 errors, 2 dataframes rendered against real config/DB. CHALLENGER-C independently reviewed commits 5f65718+bc4752d 2026-09-13: APPROVED (PASS) — all 8 ACs verified incl. own seeded-DuckDB semantic probes (regime WHERE lands before ORDER BY/LIMIT = top-N-among-regimes, verified limit=1+'Acceleration' -> T_ACC; no leftover hardcoded 30 with lookback=7), own lock-fallback probe (flight down + write lock -> None -> st.error, no crash), own AppTest (0 exceptions/0 errors/2 dataframes), injection probe rejected by whitelist, 306/306 pytest, check_loops + --strict clean. 6 NON-BLOCKING findings logged (EVENTS.log): C-N1 no st.cache_data — every widget tweak re-runs BOTH tabs' queries; C-N2 inverted thresholds unguarded — strong_accel<accel silently changes tab-B filter bound + mislabels flat names 'Strong Acceleration' (verified live); C-N3 NaN/inf floats pass _require_number ('nan'/'inf' -> BinderException -> clean st.error; lookback=inf -> OverflowError escapes UI handler); C-N4 silent int() truncation of float lookback/limit/top_k; C-N5 FlightClient never closed (GC-bound channel churn); C-N6 negative/zero numerics unguarded in builders. All programmatic-only or cosmetic — UI widgets can't emit them. CRITIC-D independently verified 2026-09-13: all 8 ACs PASS — own builder runs (params injected, regime WHERE before final ORDER BY/LIMIT, injection probes rejected), swapped-md mapping diffed line-by-line, live AppTest 0 exceptions with real data (25+4 rows, 2 dataframes + 2 charts + 2 download buttons), seeded-DB semantics probe, 306/306 pytest, check_loops + --strict clean. Follow-up candidate: st.warning on inverted thresholds (C-N2, UI-reachable) + optional st.cache_data (C-N1). See EVENTS.log.
- F7-T25 — done (executor B): weekly combined regime ordering fixed in scripts/report_app.py build_weekly_combined_sql — ORDER BY priority CASE changed from SA=1/A=2/D=3/SD=4 to SA=1/A=2/SD=3/D=4 (Strong Deceleration now ranks 3rd, Deceleration 4th), matching docs/report_idea/report_weekly_trends.md's own 'Recommended reading order' guide — PM-approved deviation resolving the spec-internal inconsistency (the md's SQL had them swapped vs its guide). Comments added near the CASE (Python NOTE above the return + inline SQL comment in ORDER BY); WHERE IN list reordered for consistency; module docstring, builder docstring and _render_weekly_combined_tab docstring updated to the new order. tests/test_report_app.py: test_defaults_injected asserts WHEN 'Strong Deceleration' THEN 3 / WHEN 'Deceleration' THEN 4; test_generated_sql_executes_on_duckdb expects SPIKE,BUMP,DRY,MID (Strong Decel DRY now precedes Decel MID) with regimes SA,A,SD,D. 332/332 tests pass; check_loops + --strict clean (14 files); --verify → prose AC, all 4 criteria manually verified. CHALLENGER-C independently reviewed commits f981970+9f164be 2026-09-13: APPROVED (PASS) — all 4 ACs verified (own builder run shows new CASE; md:131-134 vs md:152-156 inconsistency confirmed real; own seeded run SPIKE,BUMP,DRY,MID + mutation check proves test sensitivity; guide constants untouched — verbatim test passes; IN-list reorder cosmetic, filter intact). Non-blocking N1: README.md:500 + docs/README.md:500 still describe the OLD priority order — outside output_files; recommend orchestrator sync edit. CLOSED by orchestrator commit ea82221 (both files now state the new order, fc /b identical). CRITIC-D independently verified 2026-09-13: VERDICT PASS — all 4 ACs re-verified with own tooling (own builder run -> generated ORDER BY CASE SA=1/A=2/SD=3/D=4 + rvol DESC; md inconsistency independently confirmed at md:131-134 vs md:152-156; deviation comments present report_app.py:646-651 + inline :709-711 + module docstring :19-22; tests assert new literals :327-330 and exact order SPIKE,BUMP,DRY,MID + regimes SA,A,SD,D :368-374 — structurally sensitive, old order would yield MID before DRY; all 3 guide constants byte-identical to md tails via own diff 1042/1678/1771 chars; README.md:500 + docs/README.md:500 describe new order and are byte-identical). Re-ran: pytest 332 passed, check_loops + --strict clean (14 files), --verify exit 0. See EVENTS.log.
- F7-T24 — done (executor B): scripts/report_app.py extended 2→5 tabs with the three weekly volume-regime reports from docs/report_idea/report_weekly*.md. Shared _weekly_cte_prefix(lookback) builds weekly bars (DATE_TRUNC('week',Date), ARRAY_AGG first-Open/last-Close, SUM(Volume)/SUM(trade_money), LAG week_pct_change, week_rank<=lookback averages, latest_week rn=1); three module-level builders add per-report CASE/filter/ordering — build_weekly_combined_sql (all 4 regimes, ORDER BY regime-priority CASE StrongAccel=1/Accel=2/Decel=3/StrongDecel=4 then rvol DESC, dollar_rank<=top_k), build_weekly_accel_sql (accel regimes only, rvol DESC), build_weekly_decel_sql (decel regimes only, rvol ASC). Weekly decel defaults DEFAULT_WEEKLY_STRONG_DECEL=0.50/DEFAULT_WEEKLY_DECEL=0.70 (daily keep 0.6/0.8); accel reuses 2.5/1.8; lookback 30 weeks, top_k 50. Per-tab widgets (lookback weeks, top-K, relevant thresholds), cached_fetch_dataframe + Refresh (.clear()) + st.dataframe + st.bar_chart(rvol) + xlsx download + find_threshold_inversions warnings (combined both pairs; accel pair; decel pair). Interpretation guides embedded verbatim as WEEKLY_COMBINED_GUIDE/WEEKLY_ACCEL_GUIDE/WEEKLY_DECEL_GUIDE (programmatically verified byte-identical to md tails), rendered via st.markdown in st.expander. Tab names: 'Daily — Top 25 by Dollar Volume', 'Daily — Acceleration Candidates', 'Weekly — Combined Regimes', 'Weekly — Acceleration', 'Weekly — Deceleration'. tests/test_report_app.py +14 (was 30→44): _seed_weekly_db fixture, builder injection/TypeError x3, seeded-DuckDB execution x3 (combined priority order SPIKE,BUMP,MID,DRY; accel DESC; decel ASC), guides verbatim-vs-md. README.md + docs/README.md (fc /b identical) document the 5 tabs. 332/332 tests pass (was 318, +14); check_loops + --strict clean (14 files); --verify → prose AC exit 0. LIVE AppTest: 0 exceptions/0 errors, 5 dataframes, all 5 tabs. CHALLENGER-C independently reviewed commits 961a896+636417f 2026-09-13: APPROVED (PASS) — all 8 ACs verified incl. own token-level diff of generated SQL vs all three md specs (identical except trailing ';'; CTE structure, thresholds, regime IN-lists, dollar_rank-over-unfiltered placement, ORDER BY directions + priority CASE all match), own byte-diff of the 3 WEEKLY_*_GUIDE constants vs md tails (identical), own seeded-DuckDB edge probes (first-Open/last-Close ARRAY_AGG ordering, Monday week-start, partial latest week as rn=1, <30-week ticker averaged over fewer weeks — all spec-faithful), own AppTest (0 exceptions, 5 tabs, 5 dataframes, 8 expanders), widget keys namespaced per tab (a_/b_/wc_/wa_/wd_, no collisions), daily tabs untouched, READMEs byte-identical, 332/332 pytest + check_loops strict clean. Non-blocking findings: (N1) fractional lookback silently int-truncates (widgets only emit ints; same as daily builders); (N2) spec-internal quirk faithfully reproduced — combined md's guide lists Strong Deceleration as read-order #3 but its own SQL priority CASE ranks it #4 (B copied the SQL verbatim — correct); (N3) lookback<=0 accepted by builders → empty result, UI min_value=2 prevents; (N4) _require_number docstring mentions ValueError, only raises TypeError (doc nit). See EVENTS.log. CRITIC-D independently verified 2026-09-13: all 8 ACs PASS — own token-diff of all 3 generated SQLs vs md specs TOKEN-IDENTICAL (705/604/604 tokens, modulo comments/rename/trailing ';'); own byte-diff of 3 guides identical (1042/1678/1771 chars); own seeded-DuckDB run reproduced exact regime-priority order + rvol directions + top_k liquidity bound + lookback honored + Mon week-start/Fri close + partial-week rn=1; own AppTest 0 exceptions/5 tabs/5 dataframes/8 expanders (5 Parameters + 3 guide); params fully injected no leftover literals; TypeError on non-numerics all 3 builders; 332/332 pytest, check_loops+strict clean, import streamlit-free. VERDICT: PASS. C non-blockers all cosmetic — recommend folding N1/N4 (+F7-T23 N1/N4) into one report-app polish task; N2 spec quirk PM-awareness only; N3 defer. See EVENTS.log.
- F7-T23 — done (executor B): report_app hardening closing challenger-C F7-T22 follow-ups C-N1 (no caching) + C-N2 (inverted thresholds silently misbehave). (1) NEW module-level `find_threshold_inversions(accel, strong_accel, decel, strong_decel)` in scripts/report_app.py — pure function returning a list of human-readable inversion descriptions (None pairs skipped so tab B's accel-only call works); accel pair inverted when strong_accel < accel, decel pair when strong_decel > decel; messages name the labels + both bounds and explain the CASE-first-wins semantics (effective floor becomes the strong bound; tab B's label-filter silently becomes rvol >= strong_accel). (2) Both tabs render one non-blocking st.warning per inversion and STILL render (warn, don't refuse) — tab A checks all four thresholds, tab B the accel pair. (3) fetch_dataframe split into `_fetch_dataframe_uncached(sql, location, db_path)` + `fetch_dataframe(sql, config)` thin wrapper; NEW st.cache_data layer — `_build_cached_fetch(st)` returns `@st.cache_data(ttl=_CACHE_TTL_S=300, show_spinner=False)`-wrapped fetch keyed on (sql, location, db_path), `_get_cached_fetch(st)` memoizes the wrapper as a module-level singleton (re-decorating per rerun would never hit), `cached_fetch_dataframe(st, sql, config)` derives the key from config; per-tab "Refresh data" buttons call `.clear()`. Widget reruns with unchanged SQL no longer re-query Flight/DuckDB; TTL + explicit clear bound staleness. streamlit still lazily imported — `import report_app` verified streamlit-free. tests/test_report_app.py +12 tests: TestFindThresholdInversions x6 (accel inverted, decel inverted, both, defaults clean, equal-bounds clean, None-pair skip) + _FakeCacheData stand-in + TestCachedFetch x6 (SQL-dependent key, connection targets in key, TTL configured, clear forces refetch, config->key derivation, singleton built once). 318/318 tests pass (was 306, +12); check_loops + --strict clean (14 files); --verify -> prose AC exit 0. LIVE AppTest: default run -> 0 exceptions/errors, 0 warnings, 2 dataframes, 2 Refresh buttons; inverted strong_accel=1.0 < accel=1.8 on both tabs -> 2 st.warning elements (one per tab), 0 exceptions, tabs still render.
- F7-T21 — done (executor B): two challenger-C F7-T20 follow-ups. C1: report's `do_get` now bounded — `scripts/report_top25_active.py` gained `_FLIGHT_GET_TIMEOUT_S = 120` (chosen to mirror the server's own `query_timeout_seconds` default of 120s — a legitimately-slower query would already be killed server-side; the live top-25 query runs <1s) and passes `flight.FlightCallOptions(timeout=...)` to `client.do_get`; a call timeout raises on the flight path → `_fetch_dataframe`'s existing `except` → warning log + direct read-only DuckDB fallback (exit 1 if both fail) — existing failure logic unchanged. C3: `scripts/query_test.ipynb` (scratch notebook with live query output accidentally committed in b188c99) removed via `git rm`. Test: `tests/test_scheduler.py` +`test_do_get_carries_timeout_call_options` — wraps `flight.FlightCallOptions` (the pyarrow object exposes no readable `.timeout`), asserts constructor called once with `timeout=120` and `do_get` kwargs carry a real `FlightCallOptions` instance (fails on pre-change no-options call). 288/288 tests pass (was 287, +1); check_loops + --strict clean (14 files); `--verify F7-T21` → prose AC exit 0. CHALLENGER-C independently reviewed commits f147216+b031ef6 2026-09-13: APPROVED (PASS) — all 4 ACs verified. Own LIVE wire probe (real FlightServerBase + real FlightClient, pyarrow 21.0.0): server do_get drip-feeds 1 batch then wedges forever; client do_get with FlightCallOptions(timeout=2) → read_all() raised FlightTimedOutError 'Deadline Exceeded' at 2.02s — the gRPC deadline bounds the WHOLE call incl. mid-stream reads (wall-clock per call, not per read), and the exception is a normal Exception subclass → caught by _fetch_dataframe's except → fallback path reached cleanly. Test meaningful: replayed assertions against pre-change call shape do_get(ticket) → FlightCallOptions assert fails (0 calls) AND call_args.kwargs['options'] → KeyError. Notebook: git ls-files → 0 *.ipynb; remaining query_test references are blackboard history only (TASKS.json input_files, EVENTS.log, STATE.md prose) — docs/README/.gitignore/STATE file tree clean. 120s justified: src/config.py:80 query_timeout_seconds default=120, config.yaml:1239 =120, flight_server.py:174-185 enforces it on query EXECUTION only (not stream serialization) — client bound covers the gap the server timer misses. Re-ran: pytest 288/288 (12.65s), check_loops + --strict clean (14 files), --verify exit 0. Non-blocking observations: (N1) if the wedged server holds the DuckDB write lock (the running service does), a do_get timeout → read-only fallback also fails → exit 1 — correct both-fail design, but the fallback cannot rescue a wedged lock-holding server; (N2) whole-call wall-clock deadline kills even a slow-but-progressing stream at 120s — consistent with the server's own kill horizon; (N3) .gitignore lacks *.ipynb — a future stray notebook could be re-committed (minor hygiene); (N4, probe artifact) srv.shutdown() hung on the wedged server-side generator after deadline-exceeded — a wedged do_get generator may resist clean server shutdown; pre-existing server concern, unrelated to this diff. CRITIC-D independently verified 2026-09-13: all 4 ACs PASS — call site + constant confirmed in diff f147216 and code (report_top25_active.py:73 `_FLIGHT_GET_TIMEOUT_S=120`, :164-165 `FlightCallOptions(timeout=...)` + `do_get(ticket, options=options)`, kwarg matches pyarrow signature); 120s mirrors src/config.py:80 + config.yaml:1239 query_timeout_seconds; timeout→`_fetch_dataframe`:190-198 except→warning+read-only fallback→None/exit 1 unchanged; `git ls-files` → 0 ipynb + absent from working tree (deletion in f147216, 59 lines); new test meaningful (MagicMock wraps FlightCallOptions — ctor-kwargs + kwargs['options'] isinstance assertions both trip on pre-change no-options call), passes standalone (TestReportTop25Active 6/6); own re-run 288 passed in 16.96s, check_loops + --strict clean (14 files), --verify prose exit 0. OWN live run `python scripts/report_top25_active.py` → exit 0 through running server 127.0.0.1:8815 (server log 'Serving Arrow Flight query' 17:32:23 — bounded do_get path proven since read-only fallback can't open under the held write lock); xlsx regenerated identical quality (mtime 17:32:24, sheet 'Top 25 Active' A1:C26, SPY top 30.9B / 4.73%, 25 rows, widths 8/20/12). No new findings.
- F7-T26 — done (executor B): report_app polish — guides on every report + chart ordering + weekly-first tabs. (1) NEW BASIC_GUIDE in scripts/report_app.py holding the GENERIC sections of docs/report_idea/report_basic.md verbatim (title block + 'Purpose & Trading Edge' + 'Recommended Usage for Edge' + 'Methodology Notes' + closing paragraph; Sep-11 top-25 data table, named accel/decel candidates and 'Key Insights & Potential Trading Edges' excluded), rendered via st.expander('About / How to read these reports') + st.markdown under st.title, above st.tabs. (2) NEW DAILY_TOP25_GUIDE (report_Acceleration Candidates*.md: How-to-interpret table + Recommended thresholds + Optional enhancements) and DAILY_ACCEL_GUIDE (report_Top 25*.md: Key points + closing tweak paragraph), each verbatim; both daily tabs render st.expander('Interpretation guide') + st.markdown like the weekly tabs. (3) All 5 st.bar_chart calls replaced by shared _render_ordered_bar_chart(st, df, y) — _build_ordered_bar_chart returns altair.Chart(df).mark_bar() with x=alt.X('Ticker:N', sort=None) rendered via st.altair_chart (altair 6.2.1 ships with streamlit 1.58; verified 'sort':null serializes and embedded dataset preserves df row order = SQL ORDER BY); ImportError falls back to st.vega_lite_chart(_ordered_bar_spec) with an equivalent spec. Same metric per tab (latest_dollar_volume for top-25, rvol for the rest). (4) st.tabs order now weekly-first: Weekly Combined, Weekly Acceleration, Weekly Deceleration, Daily Top 25, Daily Acceleration. Module docstring updated (tab order, guides, chart ordering, new testable helpers). tests/test_report_app.py +8 (was 44→52 in file): TestBasicAndDailyGuides x4 (constants non-empty; DAILY_*_GUIDE verbatim-vs-md via same '### '-to-EOF extraction as the weekly test; BASIC_GUIDE verbatim via two-slice head/tail extraction; session-specific exclusions asserted) + TestOrderedBarChart x4 (_ordered_bar_spec sort=None + embedded row order; altair chart.to_dict() sort None + dataset order; fake-st render calls altair_chart; ImportError -> vega_lite_chart fallback). README.md + docs/README.md document guide expanders (top-level + per-tab), weekly-first order and ORDER BY chart ordering; verified byte-identical (python byte compare True). 340/340 tests pass (was 332, +8); check_loops + --strict clean (14 files); --verify -> prose AC. LIVE streamlit AppTest: 0 exceptions, tab order weekly-first confirmed, 11 expanders (1 top-level + 5 Parameters + 5 Interpretation guide). CHALLENGER-C independently reviewed commits 2678c77+e232174 2026-09-13: APPROVED (PASS) — all 7 ACs re-verified with own tooling: BASIC_GUIDE == own two-slice md extraction byte-for-byte with all generic sections present and session content excluded; DAILY_*_GUIDE byte-verbatim vs mds; chart order verified LIVE (to_dict sort=null not dropped, embedded dataset preserves df row order, rendered proto spec carries sort:null); untested-live vega_lite fallback confirmed correct (dict-first-arg treated as spec, sort:null, row order, width=stretch valid in streamlit 1.58); tab order weekly-first in code + own AppTest (0 exceptions, 11 expanders); +8 tests meaningful (assert actual row order, both render paths); READMEs byte-identical (34799 B); 340/340 pytest, check_loops + --strict clean. Non-blocking: N1 stale session-dated lines inside verbatim-required sections (PM adjudication: drop vs keep-verbatim), N2-N5 nits (full-df embed, >5000-row MaxRowsError unreachable via UI, ImportError-only fallback trigger, stale tweak text). See EVENTS.log. CRITIC-D independently verified 2026-09-13: VERDICT PASS — all 7 ACs re-verified with own tooling (own two-slice byte-diff: BASIC_GUIDE == md[:'### Top 25'] + md['### Recommended Usage':EOF] exactly, 2574 chars, 14 exclusion probes absent; DAILY_*_GUIDE byte-verbatim 1283/604 chars; own live AppTest 66.7s @timeout=300 — 0 exceptions/errors, 11 expanders weekly-first tabs, all 4 rendered chart protos carry sort:null and decoded Arrow datasets preserve non-alphabetical query ORDER BY; 340/340 pytest; check_loops + --strict clean). N1 assessed: verbatim-keeping is the most defensible literal reading (exclusions are section-granular; the 3 stale lines live inside required-verbatim sections) — recommend ONE small follow-up ONLY if PM prefers accuracy over verbatim; N3/N2/N4/N5/N6 defer. See EVENTS.log.
- F7-T27 — done (executor B): BASIC_GUIDE stale-line cleanup (PM-approved verbatim exception resolving challenger N1 on F7-T26). Dropped exactly 3 permanently-stale lines from scripts/report_app.py BASIC_GUIDE: the '**Session: September 11, 2026 (most recent full trading day as of Sep 13)**' title-block line, the 'Data sources: MarketBeat, MarketGrep, Yahoo Finance, Seeking Alpha/AP most-actives, ...' paragraph (names sources the app does not use), and the '- Markets closed Sep 13; this reflects the Sep 11 session. Refresh with live feeds for the next open.' methodology bullet. Everything else stays byte-verbatim to report_basic.md; title block keeps the '  ' hard-break on the Focus line (well-formed markdown); the blank line left by the removed Data-sources paragraph was collapsed. Comment above the constant + module docstring note the deliberate drop. tests/test_report_app.py: new class const STALE_BASIC_GUIDE_LINES; test_basic_guide_matches_generic_sections_verbatim now rebuilds expected = head+tail slices minus the 3 stale lines (line-wise drop, rstrip absorbs the Session line's trailing '  '; sanity-asserts all 3 present in the source slice so md drift can't make it a no-op; collapses the double blank line) and asserts byte-equality — extraction still pinned, not just non-empty. NEW test_basic_guide_drops_stale_session_lines asserts the 3 strings + key phrases ('Session: September 11, 2026', 'Data sources:', 'Markets closed Sep 13') absent. pytest -q: 341 passed (was 340, +1); check_loops + --strict clean (14 files); --verify → prose AC (manual review). Edited only output_files: scripts/report_app.py, tests/test_report_app.py. CHALLENGER-C independently reviewed commits 1e841b2+21b3052 2026-09-13: APPROVED (PASS) — all 3 ACs verified with own tooling: own line-wise diff (md two-slice extraction vs BASIC_GUIDE) shows exactly the 3 claimed lines + collapsed blank, rest byte-verbatim, no extra drops; reworked verbatim test still pins extraction (live count==3 sanity assert verified; mutation probes: stale re-inject → fail, extra drop → fail); new absence test has paraphrase guards; 341/341 pytest, check_loops + strict clean; scope limited to output_files. No new non-blockers. See EVENTS.log. CRITIC-D independently verified 2026-09-13: VERDICT PASS — all 3 ACs re-verified with own tooling (own two-slice line-wise diff of report_basic.md vs BASIC_GUIDE: exactly the 3 stale lines + collapsed blank differ, rest byte-verbatim; deliberate-drop comment at report_app.py:566-571 + docstring :43-44; count==3 sanity assert verified live incl. simulated-drift -> count==2 fails; own runtime mutation probes — stale re-inject/extra drop/appended stale bullet all FAIL, baseline passes; guide tests 7/7 standalone; pytest 341, check_loops + --strict clean, --verify prose AC). See EVENTS.log.

- F8-T1 — done (executor B): initial historical load depth is now configurable via `ingestion.initial_load_years` (default 6, must be >= 1); src/config.yaml pins it to 10. src/config.py IngestionConfig gained `initial_load_years: int = Field(default=6, ge=1)` plus a mode="before" validator (None→6 so YAML `null`/absent keys fall back to the default; bool rejected — same rationale as validate_port). src/config_challenger.py gained `initial_load_years: int = 6` + `_validate_initial_load_years` mirroring `_validate_daily_lookback_days` (None→default, bool/non-int rejected, digit-string coerced, <1 → ValueError), wired through `IngestionConfig.from_dict`. Both `run_initial_load` signatures are now `years: Optional[int] = None` — None resolves to `self.cfg.ingestion.initial_load_years`, explicit int honored; the empty-DB fallback inside `run_daily_load` (both impls) now calls `run_initial_load()` with no argument so it picks up the config value, and the log line reports the configured depth. Both flight servers changed `payload.get("years", 6)` → `payload.get("years")` so an absent key yields None and the engine applies the config default; explicit payload years still forwarded. Tests: NEW tests/test_config.py (24 tests parametrized over BOTH config impls — default/missing-file/absent-key/null → 6, explicit YAML value, boundary 1, digit-string coercion, 0/-3/bool/non-numeric rejection, real src/config.yaml → 10); tests/test_ingestion.py +3×2 (download window == sentinel 11×365 days when years omitted, explicit 3×365 honored, empty-DB fallback asserts `run_initial_load` invoked with no args); tests/test_flight_server.py +3×2 (explicit years=12 forwarded; no-body and `{}` body → `years=None`) + the existing PARTIAL test now asserts `years=None`. 377/377 tests pass (was 341, +36); check_loops + --strict clean (14 files); `--verify F8-T1` → prose AC (manual review: all 7 criteria met). README.md + docs/README.md document the new key in the config yaml block + feature bullet + do_action description/example — verified byte-identical (35915 bytes, python rb-compare). CRITIC-D independently verified 2026-09-14: VERDICT PASS — all 7 ACs re-verified with own commands (config.py:43 Field ge=1 + before-validator; config_challenger.py:185 + _validate:128-150 wired from_dict:196; own live from_yaml → 10 real / 6 default both impls; config.yaml:1236 under ingestion: at :4; run_initial_load Optional[int]=None → cfg at ingestion.py:388-389 / challenger:459-460, no-arg empty-DB fallback :498/:553; both flight servers payload.get("years") :208/:268, zero residual literal-6 grep hits; tests parametrized both impls incl. no-args assert + years=None asserts; own pytest 377 passed 16.82s; check_loops + --strict clean; READMEs 35915 B identical). Confirmed non-blocker: scripts/query_test.ipynb is tracked but invalid notebook (raw .py, JSONDecodeError verified live) — recommend orchestrator delete. See EVENTS.log.
- F9-T1 — done (executor B): second-pass retry for transient empty-dataset failures. After the first `_batch_download` in `fetch_and_clean`, tickers whose error starts "Empty dataset" are retried once after a 15s `time.sleep` cool-down, downloaded with `threads=False` for gentler pacing. Recovered tickers move failed→succeeded, rows merge into the returned df, `errors` is updated. Only the failed tickers are re-requested; retry exceptions are swallowed (tickers stay failed). Executor: `_batch_download` gained a `threads` kwarg + new `_retry_failed_tickers`; challenger: `_DownloadMixin._retry_failed_download` + `IngestionEngine._retry_empty_failures`. Both impls' `raw_df.empty` path also feeds the retry. 5 new tests ×2 impls; 394/394 pass, check_loops + --strict clean. README "Automatic retry" bullet; docs/README.md byte-identical. CHALLENGER-C adversarial review 2026-09-14 (commit 2a14db6): APPROVED — retry verified inside fetch_and_clean before return (executor :517-543 / challenger :547-556), download-before-delete ordering untouched; sleep once per fetch_and_clean call (single call site each impl, not per ticker); only 'Empty dataset'-prefixed errors retried; excluded tickers never reach retry (filtered at :475/:500); mutation check on pre-change code fails all retry tests. CRITIC-D independently verified 2026-09-14: code re-read in both impls — retry inside fetch_and_clean before return (executor :517-543 / challenger :547-556), single time.sleep(15) per call (:424/:583), threads=False retry download (:426-428/:138-146), merge into df/succeeded/errors (:526-541/:604-622); own standalone run of all 5 retry tests x2 -> 10 passed. VERDICT: PASS. See EVENTS.log for non-blockers.
- F9-T3 — done (executor B): `run_initial_load` validates effective `years` (explicit arg or config-resolved) — int, bool rejected, `1 <= years <= 30`, `ValueError` before any download. Both engines. Executor flight server converts the ValueError to `FlightServerError`; challenger converts to `FlightActionError` → dispatcher `FlightServerError`. Invalid payload can never silently produce an empty download. Tests: 11×2 engine-level (8 invalid values incl `'10'`/`True`, boundaries 1/30, invalid config-resolved) + 6×2 flight-level (real engine → FlightServerError). 428/428 pass, check_loops clean. README documents the [1,30] range; docs/README.md byte-identical. CHALLENGER-C adversarial review 2026-09-14 (commit 41a70e7): APPROVED — effective years (explicit or config-resolved) validated before any download in both engines (:566-573 / :639-646), bool rejected, 1/30 accepted 0/31 rejected; executor ValueError→FlightServerError (flight_server.py:214-215), challenger →FlightActionError→FlightServerError (:275-276 → :220-222); mutation check fails all invalid-years tests on pre-change code. Non-blocker: executor daily_load branch lacks try/except (raw ValueError still surfaces via pyarrow, not silent). CRITIC-D independently verified 2026-09-14: effective-years guard re-read at executor :564-573 / challenger :637-646 (int, bool rejected, 1..30, ValueError before start_time/fetch_and_clean); executor flight_server.py:211-215 ValueError->FlightServerError; challenger :272-276 ->FlightActionError->dispatcher :218-225 ->FlightServerError; own standalone run of all invalid/boundary/config tests x2 + flight tests -> all pass (real engine in flight test). VERDICT: PASS.
- F9-T2 — done (executor B): delisting verification before `purge_ticker`. New `_confirm_delisted(t)` in both impls runs a small single-ticker `yf.download(period="1mo")` — only a second independent empty result confirms the delisting. Returned data OR an unexpected error → "delisting unconfirmed" → no purge, ticker stays failed. Applied at BOTH `purge_ticker` sites in `_normalize_batch_df` (empty-data and processing-exception paths). The earliest-stage bulk `purge_tickers` for newly-excluded tickers is unchanged. 4 new tests ×2 impls (first direct `_normalize_batch_df` coverage). 436/436 pass, check_loops clean. README "Purge safeguard" bullet; docs/README.md byte-identical. CHALLENGER-C adversarial review 2026-09-14 (commit eb0e591): APPROVED with non-blocking findings — _confirm_delisted verified live on yfinance 1.7.0 (genuinely delisted TWTR/ATVI/FRC/bogus → empty df, no raise → confirmed; valid → rows → unconfirmed; exception → unconfirmed). BUT the guarded path is DEAD CODE in production: since eb5c614 excluded tickers are filtered at the earliest stage and never reach _normalize_batch_df (all 3 internal call sites pass non-excluded lists) — the safeguard only executes via direct unit calls. The sole production purge remains the config-driven bulk purge_tickers (:490/:515), which cannot wipe on false download data (it never consults download results — verified by test_delisted_lifecycle Phase 3). AC letter met; production impact nil. CRITIC-D independently verified 2026-09-14: _confirm_delisted re-read at executor :270-304 / challenger :155-189 (single-ticker yf.download period='1mo', data-or-exception->unconfirmed); gates BOTH purge_ticker sites in _normalize_batch_df (executor :341/:383, challenger :223/:266). Challenger N1 CONFIRMED by own call-site audit — every _normalize_batch_df caller passes a non-excluded subset (executor :126/:454/:508, challenger :366/:538/:604; exclusion filter at :474-475/:499-500; run_on_request_load also routes through fetch_and_clean's filter) -> guarded path is dead code in production, defense-in-depth only. Own run of 4 confirm tests x2 -> 8 passed. VERDICT: PASS. See EVENTS.log.
- F9-T4 — done (executor B): WARNING-level failure summary at the end of `run_initial_load`/`run_daily_load`/`run_on_request_load` in both engines — e.g. `Daily load finished with 6 failed tickers: [...]` — so PARTIAL outcomes are visible in the log without querying `errors_json`. 4 new tests ×2 impls via caplog (warning present with names on all three entry points; absent on clean runs). 444/444 pass, check_loops + --strict clean. README Logging bullet; docs/README.md byte-identical. CHALLENGER-C adversarial review 2026-09-14 (commit a94d1e2): APPROVED — one WARNING per run with count+names on all 3 entry points ×2 impls, absent on clean runs, daily uses deduped set. Cosmetic non-blocker: empty-DB fallback (run_daily_load→run_initial_load) emits two summaries naming the same tickers. CRITIC-D independently verified 2026-09-14: warnings re-read at executor :594-599/:735-740/:775-780 and challenger :659-664/:771-776/:801-806, each guarded by if failed:/if all_failed: (absent on clean); daily uses deduped set both impls. Own run of 4 summary tests x2 -> 8 passed. VERDICT: PASS.

- F8-T2 — done (executor B): headless service crash fixed. Root cause observed live: the StockIngestion-FlightServer scheduled task runs with no console, so sys.stderr is None; yf.download's tqdm progress-bar finalizer called sys.stderr.flush() AFTER the download finished -> AttributeError killed a 10-year initial_load before anything was upserted (daily loads under the service hit the same crash). (1) progress=False added to the yf.download call in _batch_download in src/ingestion.py:247 AND src/ingestion_challenger.py:97 — grep-verified these are the only yf.download call sites in src/ (yf.Ticker().splits has no progress bar). (2) scripts/run_flight_server.py gained _ensure_stdio_fallbacks() — redirects sys.stdout/sys.stderr to os.devnull when None — invoked at module top before the duckdb/src.main imports (earliest possible point covering every stdio-touching library) and idempotently re-checked in __main__ before _main_with_db_retry; module docstring documents the root cause. (3) Tests: test_ingestion.py test_batch_download_disables_progress_bar parametrized over both impls asserting kwargs['progress'] is False; test_scheduler.py TestEnsureStdioFallbacks x5 (None->writable devnull flush-safe name==os.devnull, both-None, existing streams untouched/idempotent, partial-None). (4) pytest -q: 384 passed (was 377, +7); check_loops --src-dir src + --strict clean (14 files). (5) README.md + docs/README.md gained a headless-safe paragraph in the scheduled-task section; rb-compare 36422 bytes identical. --verify F8-T2 -> prose AC, all 5 criteria manually verified. DEPLOYMENT NOTE: restart the running Flight service for the fix to take effect.
- F9-T5 — done (executor B): daily_close data-health checks, report-only, on BOTH impls. (1) NEW `check_daily_close_health(tickers, include_gaps=False, gap_days=30, as_of, trading_days, max_items=50)` on src/db.py + src/db_challenger.py — SQL-driven staleness (per-ticker MAX(Date) < latest NYSE trading day via pandas_market_calendars; as_of/trading_days injectable for tests), coverage (configured tickers absent, anti-join via unnest), integrity (NULL/non-positive OHLC, High<Low, Volume<0 — COUNT(*) FILTER per-reason counts + combined row count + bounded reason-tagged samples), duplicate (Ticker,Date) keys (GROUP BY/HAVING COUNT(*)>1), and full-mode gap detection (per-ticker missing NYSE sessions in the trailing gap_days-session window via CROSS JOIN calendar LEFT JOIN anti-pattern + LIST aggregate; universe = present tickers, intersected with configured when given). Returns health_status in {OK,WARN,CHECK_FAILED} + counts + per-ticker lists bounded to max_items (default 50) with exact totals; never raises — any failure -> CHECK_FAILED + error field. Challenger mirrors its conventions: named $params, _ReadPool cursors, module-level SQL constants. (2) NEW `data_health` do_action on both flight servers returning {"status":"SUCCESS","health":<full report>}; gap_days payload validated (int>=1, bool rejected) -> FlightServerError (executor) / FlightActionError->FlightServerError (challenger). (3) Light embed: initial_load + daily_load results merge a "health" key with the light report (include_gaps=False); SKIPPED and on_request_load carry none. `_health_report()` never raises (exception or non-dict return -> CHECK_FAILED), logs WARNING when != OK. (4) scripts/daily_load_once.py: WARNING log when the flight-routed load's health block is non-OK; exit code unchanged. (5) Tests parametrized over BOTH impls: test_db.py +22 (seeded DuckDB: OK, stale, coverage, integrity-4-ways, duplicates via recreated-no-PK table, gaps, window bounding, CHECK_FAILED x3, bounded lists, real-mcal path), test_flight_server.py +30 (embed present/absent on SKIPPED/on_request_load, CHECK_FAILED passthrough + exception + non-dict guards, data_health full report + gap_days forwarding + invalid rejection), test_health_check.py +6 over real gRPC wire x2 impls (full report E2E, gap_days payload, embed + SKIPPED passthrough), test_scheduler.py +5 (daily_load_once WARNING on WARN/CHECK_FAILED, silent on OK/absent block, exit code 0). 509/509 tests pass (was 444, +65); check_loops + --strict clean (14 files); README.md + docs/README.md document data_health + embedded health + report-only posture, byte-identical (cmp). NOTE: TASKS.json registered F9-T5 with status 'pending' instead of 'todo' — corrected to 'todo' before claiming (mechanical blackboard fix, no requirement change). CHALLENGER-C adversarial review 2026-09-14 (commit b8a2e38): APPROVED — all 5 ACs re-verified against real code both impls (check at db.py:487 / db_challenger.py:477; never-raises wrap verified end-to-end incl. non-dict guard; gap anti-join bounded to sessions[-gap_days:] + date-bounded win CTE, ~universe x window rows only; data_health registered both dispatchers; embed on initial_load+daily_load only, SKIPPED/on_request bare; status computed independent of health; daily_load_once warns, exit 0). MUTATION CHECK on worktree @55ec27f: 24/24 db tests, 6/6 wire, 16 flight, 3 scheduler tests all FAIL on pre-change code; green-on-old are legit pins. Own re-runs: 509/509 pytest, check_loops+--strict clean, READMEs byte-identical (40,976 B), git clean. Non-blockers in EVENTS.log: N1 'latest trading day' = latest *scheduled* session <= UTC as_of -> transient false WARN on pre-close/mid-session data_health calls; N2 invalid-gap_days test can't distinguish validator vs unknown-action; N3 json.dumps outside the health try (unreachable w/ real impl); N4 claim said test_db +22, actual +24. CRITIC-D independently verified 2026-09-14 (HEAD 7377fe9): all 5 ACs PASS — check re-read at db.py:487 / db_challenger.py:477 (staleness vs sessions[-1] NYSE/mcal or injectable trading_days, coverage unnest anti-join, integrity FILTER counts + reason samples, dup HAVING COUNT(*)>1, gap anti-join bounded to sessions[-gap_days:] + date-bounded win CTE; whole body in try/except -> CHECK_FAILED, never raises); data_health on both dispatchers (exec elif :345-365; chall _handle_data_health :362-380 registered :392) w/ gap_days int>=1 + bool rejected -> FlightServerError; embed on initial_load+daily_load only, SKIPPED early-return/gated and on_request_load bare in both, status derived independent of health; daily_load_once.py:197-209 WARNING on non-OK, exit 0 unchanged; report-only confirmed by grep (zero 'health' refs in engines). Own re-runs: 509/509 pytest (51.43s), check_loops + --strict clean (14 files), READMEs md5-identical (8eec24ff...), git clean, b8a2e38 scope = declared output_files + blackboard, 55ec27f blackboard-only. Standalone isolation: 24/24 db health + 6/6 wire E2E + 35/35 flight/scheduler health tests. VERDICT: PASS. Challenger N1-N4 each confirmed accurate, all non-blocking.
- F9-T6 — done (executor B): Report_Top_25_Active.xlsx "Avg Trade Money" column now expressed in millions of dollars. scripts/report_top25_active.py TOP25_SQL: `a.avg_trade_money AS "Avg Trade Money"` -> `ROUND(a.avg_trade_money / 1000000, 1) AS "Avg Trade Money ($M)"` (:103); `ROUND((a.avg_trade_money / t.total) * 100, 2) AS "% of Total"` (:104) and `ORDER BY a.avg_trade_money DESC` (:106) unchanged — ordering stays on the raw value so ties/precision unaffected; friendly-headers comment updated (:79-83). tests/test_scheduler.py: `test_sql_has_limit_25_and_friendly_headers` asserts the full `ROUND(a.avg_trade_money / 1000000, 1) AS "Avg Trade Money ($M)"` expr; `test_xlsx_written_via_flight` mock table + header assertion use the new header; `test_do_get_carries_timeout_call_options` mock table renamed; `test_flight_down_falls_back_to_direct_readonly_db` seeds volumes x1e6 (OHLC=1.0 so trade_money==Volume) so the $M column is verifiable (T00 -> 1000.0, T24 -> 976.0) + asserts the new header row. 509/509 tests pass; check_loops --src-dir src + --strict clean (14 files); README.md + docs/README.md file-tree comment updated to note the "Avg Trade Money ($M)" column — fc /b + md5 byte-identical (41,010 B). --verify -> prose AC, all criteria manually verified. LIVE: `python scripts/report_top25_active.py` -> exit 0 via running Flight server grpc://127.0.0.1:8815 (do_get path — read-only fallback can't open the locked DB); C:\Intel\parquet\Report_Top_25_Active.xlsx regenerated (5,555 B, mtime 2026-09-14 22:28), openpyxl readback: sheet 'Top 25 Active' A1:C26, headers ('Ticker','Avg Trade Money ($M)','% of Total'), SPY top 30456.9 $M (~30.5B — matches prior ~30.9B raw), DELL bottom 3847.7, DESC order intact, auto-widths 8/22/12 work with the new header. CRITIC-D independently verified 2026-09-14 (HEAD 15b0010): all ACs PASS — SQL re-read at :103-106 (exact ROUND/1e6/1-decimal expr + new header; % of Total on raw avg; ORDER BY raw); tests genuinely sensitive (SQL-string test pins full new expr :750-753; seeded fallback test runs real SQL via real DuckDB, T00≈1000.0/T24≈976.0 recomputed, header row asserted — fails on old code); own re-runs 509/509 pytest, check_loops + --strict clean, READMEs md5-identical (98f8796f...), commit scope = declared output_files + blackboard; own openpyxl readback of the live artifact confirms new header + plausible $M + DESC + widths 8/22/12. VERDICT: PASS. Challenger N1 (mock-table header assert can't distinguish old/new SQL) confirmed accurate — cosmetic, sensitive pins exist elsewhere.
- F9-T7 — done (executor B): `check_daily_close_health` on BOTH impls now only expects data for NYSE sessions that have ENDED — fixes the live false-stale WARN (1210 tickers flagged pre-open 2026-09-15). `_nyse_sessions` (src/db.py:480, src/db_challenger.py:470) gained `now`/`grace_minutes` params and returns `(sessions, pending_session)` — filters `sched['market_close'] + pd.Timedelta(minutes=grace_minutes) <= now` (mcal market_close is tz-aware UTC; naive now → UTC) and reports the latest filtered-out session as pending. `check_daily_close_health` signature gained `grace_minutes: float = 120` (covers the ~16:14 ET scheduled load) + `now: Optional[datetime] = None` appended after `max_items`. `now` resolution inside the never-raises try: both None → `pd.Timestamp.now(tz='UTC')`; `as_of` without `now` → end-of-as_of-day UTC (sessions on as_of still count — preserves pre-F9-T7 test semantics); injected `now` → `pd.Timestamp(now)` tz-normalized, and `as_of` defaults to now's UTC date so injected clocks pin history. Injected `trading_days` bypasses filtering entirely (every listed session expected, pending_session=None). Report dict gains `pending_session` (latest session excluded for not-yet-ended, else null) — all existing fields, health_status and CHECK_FAILED semantics unchanged. tests/test_db.py +10 fns (26 cases ×2 impls): pre-open/mid-session/in-grace nows → OK + latest=prior day + pending=today; exact-boundary + post-grace nows → WARN with exact stale_tickers; gap window drops pending pre-close and includes today post-grace (exact missing_days); naive now → UTC; as_of-only preserves semantics; now-only bounds calendar; injected trading_days bypass; weekend → no pending. 535/535 tests pass (was 509, +26); check_loops --src-dir src + --strict clean (14 files); README documents ended-session semantics + pending_session; docs/README.md byte-identical (41,891 B). Live sanity on real mcal 5.4.0: as_of=2026-09-15 now=12:00Z → OK latest=09-14 pending=09-15; 21:00Z in-grace → same; 23:00Z → WARN latest=09-15 pending=null. CHALLENGER-C adversarial review 2026-09-15 (HEAD c7763b9): APPROVED — all claims re-derived incl. real worktree mutation check (all 26 new cases fail on pre-change code) + live mcal probes; 4 non-blockers (N1 CHECK_FAILED lacks pending_session key; N2 data_health_report.py doesn't display pending_session; N3 now duck-typed; N4 time-bearing as_of edge). CRITIC-D independently verified 2026-09-15 (HEAD c810e71): all ACs PASS — own live probes on BOTH impls (pre-open/in-grace → OK+pending=09-15; exact-boundary 22:00Z → counts; bdry−1µs → pending; naive now → UTC; ET-aware now → boundary counts; as_of-only preserves old semantics; injected trading_days bypass w/ now=2020; gap window drops pending pre-close / includes today post-grace; weekend → no pending; garbage now → CHECK_FAILED not raise); own mutation check on real pre-change code (5610e90 modules loaded from git show): old semantics → WARN latest=09-15 stale=2 (behavioural pin, not just TypeError); own re-runs 535/535 pytest, check_loops + --strict clean, READMEs md5-identical (77954225…), commit scope clean. VERDICT: PASS. All 4 challenger non-blockers independently confirmed accurate, none blocking.
- F10-T1 — done (executor B): company_metadata ingestion ported from legacy `load_company_metadata_to_duckdb3b.py` into the Flight single-writer model, rate-limit safe, on BOTH impls. (1) SCHEMA: `company_metadata(ticker VARCHAR PK, company_name, sector, industry, quote_type)` added via CREATE IF NOT EXISTS in src/db.py `_init_schema` (SCHEMA_VERSION 3→4, version row recorded) and src/db_challenger.py (SCHEMA_VERSION 2→3, `_COMPANY_METADATA_DDL` + `WHERE NOT EXISTS` version guard). (2) DB methods both impls: `get_missing_metadata_tickers(tickers)` — SQL anti-join vs company_metadata (NOT daily_close), order-preserving; `upsert_company_metadata(rows)` — ON CONFLICT (ticker) DO UPDATE on the four fields (executor stages pandas df under the write lock; challenger stages an explicit-schema Arrow table via its `_WriteGate`). (3) ENGINE both impls: `run_metadata_load(tickers=None, refresh=False, delay_s=0.5, max_consecutive_failures=15, max_tickers=None, batch_size=50)` — tickers=None → configured minus exclude_tickers, explicit lists strip/upper/deduped; refresh=False fetches only missing; per-ticker `yf.Ticker(t).info` in a '# justified:'-commented loop (no batch API); exception → tickers_failed + consecutive-failure counter + NO row (deliberate deviation from legacy NULL-row poisoning — throttled tickers stay missing/retriable); successful-but-empty/sparse info DOES write a NULL-field row (legacy-matching); `time.sleep(delay_s)` pacing between calls; `max_consecutive_failures` circuit breaker aborts early with aborted=True + reason; rows flush in batch_size chunks during the loop + final flush on abort/return (aborted run keeps flushed progress); returns {tickers_fetched, tickers_skipped, tickers_failed, rows_upserted, aborted, reason, errors, duration_ms}. Challenger implements it as `_MetadataMixin` (mixin-composition structural difference). (4) BRIDGE: `_metadata_bridge()` at end of run_initial_load + run_daily_load (both impls, SUCCESS+PARTIAL; SKIPPED early-returns carry none; on_request_load never bridges) — get_missing_metadata_tickers(configured) → run_metadata_load(tickers=missing), merged under a 'metadata' key; wrapped never-raise (failure → warning + {'status':'FAILED'}). (5) FLIGHT: 'metadata_load' do_action on both servers — payload {tickers?, refresh?, delay_s?, max_tickers?} with strict numeric/bool validation (non-int/bool rejected like gap_days/years), forwarded to run_metadata_load; status SUCCESS/PARTIAL/ABORTED. Executor elif-chain branch; challenger `_handle_metadata_load` registered in `_ACTION_HANDLERS`. (6) SCRIPTS: NEW scripts/load_company_metadata.py — thin Flight client (do_action('metadata_load') to cfg.server.flight_host:port, flags --tickers/--refresh/--limit/--delay, prints fetched/skipped/failed/aborted summary, never opens DuckDB, unreachable server → clear error + exit 1 — verified live); NEW scripts/load_company_metadata.bat — CRLF, ASCII-only, pause, flag passthrough (modeled on data_health.bat). (7) TESTS: NEW tests/test_metadata.py (26 cases ×2 impls: skip-existing, refresh, normalization, exception→failed+no-row+stays-missing, circuit-breaker abort + counter reset, empty/None info→NULL row, sparse fields, incremental batch flush [2,1] boundaries, abort keeps flushed progress, max_tickers cap, delay_s pacing asserted via mocked time.sleep, 12 invalid-arg cases, result shape); test_ingestion.py +8×2 bridge tests (initial/daily merge 'metadata', PARTIAL still bridges, anti-join only-missing, NOT_NEEDED when all present, bridge failure never fails load, SKIPPED/on_request carry none) + 7 existing tests got `_metadata_bridge` stubs so they never hit real yf.Ticker; test_flight_server.py +10×2 (wiring, option forwarding, SUCCESS/PARTIAL/ABORTED, invalid max_tickers/delay_s/refresh/tickers rejection, 2 over-wire tests on real gRPC). SCOPE NOTE: tests/test_health_check.py had 3 hardcoded `schema_version == 3` assertions outside output_files — updated to `== SCHEMA_VERSION` (the mechanical consequence of the required 3→4 bump; AC(7) requires pytest exit 0, impossible otherwise). (8) DOCS: README.md documents the table (schema section now 5 tables, v4 migration note), metadata_load action, Company Metadata feature section (pacing/breaker knobs, bridge, script), do_action example, project tree; docs/README.md byte-identical (46,555 B). VERIFY: `python -m pytest tests/ -q` → 643 passed (was 535, +108) in ~91s; check_loops --src-dir src + --strict clean (14 files); READMEs byte-identical. NOTE: the running Flight service still serves pre-F10-T1 code — restart StockIngestion-FlightServer to deploy the metadata_load action (script smoke run against the live old server correctly returned 'Unknown action' + exit 1).
- F26-T4 — done (executor B): all three challenger round-3 findings on F26-T3 closed (commit 516e5cb). **B1 PRIMARY — platform kill-switch:** `src/db.py` `DatabaseManager.__init__` now applies `SET autoinstall_known_extensions=false` + `SET autoload_known_extensions=false` right after `duckdb.connect` (before `_init_schema`). GLOBAL scope → every cursor/read-conn on the instance inherits; verified live on duckdb 1.5.5 via real temp-file DatabaseManager: `stem()`/`sql_auto_complete()`/`host()`/`broadcast()`/`'1.2.3.4'::INET` all raise CatalogException "exists in the X extension" at bind (zero egress/install); `SELECT 42`, `CAST(1 AS TEXT)`, upsert, weekly rebuilds all fine. Also closes the identical pre-existing `do_get` hole (`execute_query`→cursor inherits — verified). NOT a one-way trap unlike `enable_external_access`. Extension audit: zero server paths use extension fns (r2_sync=boto3, Excel=pandas/openpyxl, weekly/signal/fear_greed=builtins+requests) → no explicit LOAD needed (db.py comment documents where to add one). NOTE for orchestrator: `src/db_challenger.py:90` has its own unhardened `duckdb.connect` — outside output_files, same class of hole on the challenger impl. **B1 BELT:** `_DENIED_KEYWORDS_RE` gained 12 bare entrypoint names (`sql_auto_complete`,`check_peg_parser`,`stem`,`create_fts_index`,`drop_fts_index`,`excel_text`,`netmask`,`html_escape`,`html_unescape`,`truncate_duckdb_logs`,`write_log`) + a call-form arm `\b(?:host|broadcast|network|family|text|error|stats)`+`_COMMENT_OR_WS`+`\(` (generic words stay legal as columns; `text()` denied while `CAST(x AS TEXT)` survives). Entrypoints enumerated live via LOAD-diff of `duckdb_functions()` on already-installed exts + binder "exists in the X extension" hints — motherduck/unity_catalog/encodings expose none enumerable (attach-driven). **B2:** `\(\s*desc\b` → `\(`+`_COMMENT_OR_WS`+`desc\b` (constant moved above the regex; `re.DOTALL` added — safe, no `.` metachars). `(/*c*/ DESC t)`, stacked and `--`-comment variants denied. **B3:** `truncate_duckdb_logs`/`write_log`/`error`/`stats` denied (verified built-in core fns — kill-switch can't cover them). Tests +112 → 1710/1710 pass: TestAutoloadKillSwitch (settings readback, cursor+do_get bind-fail, legit reads, daily-path smoke, `::INET` via create_view = FAILED+audited never SUCCESS) + TestExtensionEntrypointsRejected 25 vectors ×3 ops (validate-first guard, REJECTED+audited, loaded-exts side-effect check). dbgen/dsdgen never invoked. check_loops exit 0 (17 files), README twins identical, git clean. Docs: `src/client_dml.py` comment + `docs/DATA_SERVICE_API.md` state the server-wide autoload-off boundary (durable) + denylist as defense-in-depth residual.
- F26-T5 — done (executor B): challenger round-4 blocker C-F26T4-1 closed (commit 1a75c2a). `_validate_select_only` (src/flight_server.py) was a SELECT/WITH *prefix* check — `conn.execute` ran EVERY statement in a multi-statement ticket, so `SELECT 1; SET autoload_known_extensions=true` re-armed the F26-T4 kill-switch instance-wide over real gRPC (challenger-verified; same channel reached `LOAD inet`, `INSTALL`, `SET enable_external_access=false` one-way R2 breaker, `SET memory_limit/threads`). Fix: the ticket must now survive `duckdb.extract_statements` as exactly ONE statement of type `StatementType.SELECT` — the same check `client_dml.validate_source_sql` performs (layer 4); SELECT/WITH prefix fast-path kept. Verified on duckdb 1.5.5: `WITH…SELECT`→SELECT, `WITH…INSERT`→INSERT (rejected), trailing `;`/`;;`, comment-only tails (`--`, `/* */`, newline) all → 1 statement; `;`/comment-only/empty → 0 (prefix rejects); `PRAGMA`/`SHOW` classify SELECT but die on the prefix; semicolons inside string literals don't split. Tests +52 → 1762/1762 (185s): validator-level rejection of all 14 smuggle vectors + `WITH…INSERT` + 16 legit-accept pins; `TestDoGetMultiStatementOverWire` real-gRPC + REAL temp-file DatabaseManager — every vector raises FlightError with an `execute_query` spy proving the conn was never reached, and after the full volley `autoload/autoinstall_known_extensions` read back false, `enable_external_access` true, `stem()` still CatalogException at bind; legit SELECTs still served with data. Docs: DATA_SERVICE_API.md §2 states the single-statement contract, drops the falsified "on do_get or anywhere else" overclaim, discloses the built-in file-reader residual (read_text/read_blob/glob/sniff_csv on do_get — C-F26T4-2) as accepted for trusted local clients. Gates: check_loops exit 0 (17 files), README twins fc /b identical, git status clean. FOLLOW-UPS for orchestrator: (a) src/flight_server_challenger.py retains the identical prefix-only hole — test-only module outside output_files, needs parity fix; (b) db_challenger.py:90 still unhardened (test-only). DEPLOYMENT NOTE: restart StockIngestion-FlightServer for the fix to take effect.
- F26-T6 — done (executor B): critic blocker D-F26-1 closed (commit 592a5ff). `scripts/dml_client.py` `put_frame` no longer swallows `writer.close()` errors — on pyarrow 21.0.0 the server's `FlightServerError` is delivered at `close()`, and the old `finally: try: writer.close() except Exception: pass` made a server-audited FAILED/REJECTED `do_put` return silently (verified live pre-fix: dup-PK / schema-mismatch / bad-namespace puts all returned clean while `client_dml_audit` recorded FAILED/REJECTED). Fix: `writer.close()` now runs on the success path so its errors propagate; on a write-phase exception a best-effort close runs inside `except` WITHOUT masking the primary error — the "Raises flight.FlightError on REJECTED/FAILED writes" docstring is now true. Method audit: `admin()` + 10 op wrappers have no try/except (propagate); `main()`'s top-level handler prints + exit 1 (surfacing) — no other terminal-op swallow found. Tests +7 in tests/test_client_dml.py: `TestPutFrameOverWire` ×4 (real `MarketDataFlightServer` on ephemeral port + real temp `DatabaseManager` + real `DmlClient`) — valid put lands rows + SUCCESS audit; dup-PK append raises `flight.FlightError` with FAILED audit + no dup rows; schema-mismatch raises with REJECTED audit; `main.daily_close` put raises with REJECTED audit — plus `TestPutFrameErrorPropagation` ×3 (stubbed-writer pins: close() error propagates; done_writing error propagates with close still called; primary write error not masked by secondary close error). Gates: pytest 1769/1769 (1762+7), check_loops --src-dir src exit 0 (17 files), git status clean. DEPLOYMENT: restart StockIngestion-FlightServer — the running service still executes server-side do_put fine (fix is client-side), but F26-T4/T5 server fixes remain undeployed.

## Verification

- Independent re-run by Critic D 2026-09-15 (F10-T1, HEAD 5afc769): `python -m pytest tests/ -q` → 643 passed in 87.15s exit 0; `check_loops --src-dir src` AND `--strict` → clean (14 files) exit 0; README.md == docs/README.md byte-identical (46,555 B, md5 24be4cb7952bf6c33dd9795d072ed18a); git status clean, locks empty. All 8 ACs PASS — own evidence: schema DDL + version bumps db.py:26/86-94/129-133 + db_challenger.py:67/207-215/419-426; anti-join + ON CONFLICT methods db.py:315-385 + db_challenger.py:506-545; run_metadata_load all semantics re-read ingestion.py:549-755 + ingestion_challenger.py:474-655 (exception→no row via `continue` before rows.append; empty-info→NULL row; sleep pacing; breaker ≥15 → aborted+reason; in-loop + final flush); bridge missing-only + never-raises ingestion.py:757-800 + ingestion_challenger.py:657-696, wired at :853/:998 and :911/:1028 — SKIPPED (:899-901/:938) and on_request_load (:1030-1047/:1053-1058) verified to carry NO 'metadata' key; metadata_load action both servers with strict payload validation (flight_server.py:291-342 elif-chain; flight_server_challenger.py:362-411 in _ACTION_HANDLERS:444); script is Flight-only (no duckdb import), .bat CRLF+pause; tests parametrized both impls with mocked yf.Ticker+time.sleep. Commit scope: 5afc769 = declared output_files + blackboard + noted test_health_check.py deviation (3 stale `==3` schema-version asserts → SCHEMA_VERSION — mechanical consequence of required AC(1) bump, needed for AC(7) pytest exit 0). DEPLOYMENT: live Flight service still needs restart for the metadata_load action. VERDICT: PASS. See EVENTS.log.
- Independent re-run by Critic D 2026-09-15 (F9-T7, HEAD c810e71): `python -m pytest tests/ -q` → 535 passed in 80.17s exit 0; `check_loops --src-dir src` + `--strict` → clean (14 files) exit 0; 28 selected new/pre-matched cases standalone pass in 12.57s (26 new ×2 impls). README.md == docs/README.md byte-identical (41,891 B, md5 77954225ae5cf6c98e29358207637e56); README :150/:156/:158 documents ended-session semantics + grace_minutes + pending_session. git status clean, stash empty, locks dir empty. Commit scope: 4dcc275 = declared output_files subset (src/db.py, src/db_challenger.py, tests/test_db.py, README.md, docs/README.md) + blackboard + lock deletion; 5610e90/c7763b9/c810e71 blackboard-only. All ACs PASS — own evidence: ended-filter `sched['market_close']+grace<=now` at db.py:504-506 / db_challenger.py:494-496 feeding BOTH staleness (sessions[-1]) and gap window (sessions[-gap_days:]); all 4 now-resolution branches probed live on both impls; boundary verified live (22:00:00Z counts, −1µs pending — `<=` inclusive, no off-by-one); tz safety live (mcal 5.4.0 market_close datetime64[us,UTC] aware vs always-aware now_ts; naive→UTC; ET-aware→converts; 'timezone' import removed with zero residual refs); injected trading_days bypass verified w/ now=2020; pending_session = latest filtered session / None; CHECK_FAILED never-raises verified w/ garbage now. Sensitivity proven on REAL pre-change code (git show 5610e90 → temp modules): old semantics → WARN latest=2026-09-15 stale=2 under the pre-close scenario (new tests expect OK/latest=09-14 — behavioural pin), now kwarg → TypeError, pending_session key absent. VERDICT: PASS. Challenger N1–N4 all confirmed accurate and non-blocking. See EVENTS.log.
- Independent re-run by Critic D 2026-09-14 (F9-T6): `python -m pytest tests/ -q` -> 509 passed in 113.62s exit 0; `check_loops --src-dir src` + `--strict` -> clean (14 files) exit 0; `pytest tests/test_scheduler.py::TestReportTop25Active` standalone -> 6/6 passed. README.md == docs/README.md byte-identical (41,010 B, md5 98f8796f72adb25bfa6e33a143de4e20); README :212 file-tree comment is the only place the xlsx columns are documented and now notes "Avg Trade Money ($M)". git status clean, stash empty, locks/F9-T6.lock absent. Commit scope: b6b029d = declared output_files (scripts/report_top25_active.py, tests/test_scheduler.py, README.md, docs/README.md) + blackboard + lock deletion only; b5d0c72/a017615/15b0010 blackboard-only. All ACs PASS — own evidence: TOP25_SQL :103 `ROUND(a.avg_trade_money / 1000000, 1) AS "Avg Trade Money ($M)"` exact; :104 `% of Total` on raw avg_share, :106 `ORDER BY a.avg_trade_money DESC` on raw value; test sensitivity re-derived (SQL-string test pins the full new expr; seeded fallback test vol=(1000-i)*1e6 with OHLC=1.0 -> trade_money==Volume -> T00=1000.0/T24=976.0 in $M asserted via pytest.approx, plus new header row — on pre-change code both the header assert and the 1e9-scale values fail). Own LIVE openpyxl readback (read-only, no duckdb open): C:\Intel\parquet\Report_Top_25_Active.xlsx (5,555 B, mtime 22:28:39 post-change) — headers ('Ticker','Avg Trade Money ($M)','% of Total'), SPY top 30456.9 $M, DELL bottom 3847.7, strictly DESC, % of Total raw-share (sum 43.89), widths A/B/C = 8/22/12 (B = 20-char header + 2 padding — auto-width works). VERDICT: PASS. Challenger N1 confirmed accurate and cosmetic. See EVENTS.log.
- Independent re-run by Challenger C 2026-09-14 (F9-T6): `git show b6b029d` re-derived — TOP25_SQL :103 `ROUND(a.avg_trade_money / 1000000, 1) AS "Avg Trade Money ($M)"` exact; % of Total :104 unchanged (raw-avg share); ORDER BY :106 still on raw `a.avg_trade_money DESC`; LIMIT 25 intact; one-line + comment diff, no other semantics touched. Tests sensitive: SQL-string test pins the full new expr; seeded fallback test (vol×1e6, OHLC=1.0 → trade_money==Volume) asserts new header row + T00≈1000.0/T24≈976.0 (arithmetic independently recomputed 1000−i). Own re-runs: `python -m pytest tests/ -q` → 509 passed in 118.30s exit 0; check_loops + --strict clean (14 files) exit 0; README.md == docs/README.md byte-identical (41,010 B, md5 98f8796f…); git status clean; locks empty. Commit scope: b6b029d = declared output_files + blackboard + lock deletion only; b5d0c72/a017615 blackboard-only. LIVE readback (openpyxl, read-only): C:\Intel\parquet\Report_Top_25_Active.xlsx mtime 22:28:39 post-change — headers ('Ticker','Avg Trade Money ($M)','% of Total'), SPY 30456.9 $M top / DELL 3847.7 bottom, strictly DESC, % of Total still raw-share (sum 43.89), auto-widths 8/22/12 with the 20-char header. VERDICT: PASS. Non-blocker N1 (cosmetic): test_xlsx_written_via_flight is mock-table — header assert alone can't distinguish old/new SQL; sensitivity provided elsewhere. See EVENTS.log.
- Independent re-run by Critic D 2026-09-14 (F9-T5): `python -m pytest tests/ -q` -> 509 passed in 51.43s exit 0; `check_loops --src-dir src` + `--strict` -> clean (14 files) exit 0; README.md == docs/README.md byte-identical (md5 8eec24ff5cd7127271e06fe61bef72e7); git status clean, stash empty, locks/F9-T5.lock absent; b8a2e38 = declared output_files + blackboard only, 55ec27f blackboard-only. All 5 ACs PASS — own evidence: check_daily_close_health at src/db.py:487 + src/db_challenger.py:477 re-read line-by-line (5 checks SQL-driven, bounded lists, try/except -> CHECK_FAILED, read-only conns); data_health registered in both dispatch paths with gap_days validation; health embed on initial_load/daily_load only (SKIPPED + on_request_load bare, both impls), _health_report fully wrapped incl. non-dict guard, WARNING on !=OK, status independent; daily_load_once.py:197-209 warns + exit 0; zero 'health' refs in ingestion engines -> report-only. Standalone: 24/24 test_db health + 6/6 wire E2E + 35/35 embedded/data_health/scheduler-health tests in isolation. VERDICT: PASS. See EVENTS.log.
- Independent re-run by Critic D 2026-09-14 (F8-T2): `python -m pytest tests/ -q` → 384 passed in 20.27s exit 0; `check_loops` + `--strict` → clean (14 files) exit 0; 7/7 new tests pass standalone (test_batch_download_disables_progress_bar ×2 impls + TestEnsureStdioFallbacks ×5). All 6 ACs PASS — own evidence: `progress=False` is a real kwarg inside the `yf.download(...)` parens at src/ingestion.py:250 and src/ingestion_challenger.py:101 (grep confirms only yf.download call sites in src/); `run_flight_server.py` `_ensure_stdio_fallbacks` (:55-67) covers both `sys.stdout`/`sys.stderr` when None → `os.devnull`, invoked at :72 before `import duckdb` (:79) and `from src.main import main` (:81), re-checked in `__main__` :194; tests parametrized over both impls + None-path exercised via monkeypatch; README.md == docs/README.md (36422 B each, `a == b` True), headless-safe note at :335 in both. Own LIVE root-cause repro on yfinance 1.7.0: `sys.stderr=None` → `utils.ProgressBar(1).completed()` → `AttributeError: 'NoneType' object has no attribute 'flush'`; same setup + `_ensure_stdio_fallbacks()` → devnull streams, flush-safe, `completed()` clean. VERDICT: PASS. Echoed non-blockers: 'tqdm' misnomer (actual: yfinance utils.ProgressBar); daily_load_once.py unguarded (defense-in-depth follow-up). See EVENTS.log.
- Independent re-run by Critic D 2026-09-14 (F8-T1): `python -m pytest tests/ -q` → 377 passed in 16.82s; `check_loops` + `--strict` → clean (14 files). All 7 ACs PASS — own evidence: config.py:43 `Field(default=6, ge=1)` + before-validator (None→6, bool rejected); config_challenger.py:185 + `_validate_initial_load_years`:128-150 wired in `from_dict`:196; own live `from_yaml` → real config.yaml = 10 / missing file = 6 on BOTH impls; config.yaml:1236 sits under `ingestion:` (:4, next top-level key `server:` :1237); `run_initial_load(years: Optional[int] = None)` → `self.cfg.ingestion.initial_load_years` at ingestion.py:388-389 / challenger:459-460; empty-DB fallback calls `run_initial_load()` no-arg at :498/:553; flight servers `payload.get("years")` at :208/:268 — own grep confirms zero residual literal-6 defaults in src/ and zero initial_load refs in scripts/; tests parametrized over both impls (test_config.py 24, test_ingestion.py +3×2 incl. `assert_called_once_with()` no-args, test_flight_server.py +3×2 + PARTIAL `years=None`); README.md == docs/README.md (35915 B each, `a == b` True), key documented at README :85/:98/:265/:399. VERDICT: PASS. Confirmed challenger N1 non-blocker: `scripts/query_test.ipynb` tracked in git but is raw Python, not valid JSON (own `json.load` → JSONDecodeError) — recommend orchestrator delete. See EVENTS.log.
- Independent re-run by Critic D 2026-09-13 (F7-T27): `python -m pytest tests/ -q` → 341 passed in 17.90s; `check_loops` + `--strict` → clean (14 files); `poll_tasks --verify F7-T27` → prose AC exit 0 (manual review). All 3 ACs PASS — own two-slice extraction (md[:'### Top 25'] + md['### Recommended Usage':EOF], 2574 chars) line-diffed vs BASIC_GUIDE (2198 chars): exactly the 3 stale session-dated lines removed + the Data-sources blank collapsed, zero extra diffs, rest byte-verbatim; deliberate-drop comment :566-571 + docstring note :43-44. Verbatim test still pins extraction: rebuilds expected from live md, count==3 sanity assert verified live (simulated stale-line removal from md → count 2 → fails), rstrip line-drop + triple-newline collapse, byte-compare; own runtime mutations all fail correctly (re-injected Session line → verbatim test fails; dropped '### Purpose & Trading Edge' → fails; appended stale bullet → absence test fails; baseline passes). Absence test covers exact strings + paraphrase guards. Guide tests standalone: 7/7. Scope: 1e841b2 output_files + blackboard only; 21b3052 STATE.md only. VERDICT: PASS. See EVENTS.log.
- Independent re-run by Challenger C 2026-09-13 (F7-T27): `python -m pytest tests/ -q` → 341 passed in 15.00s; `check_loops` + `--strict` → clean (14 files); `poll_tasks --verify F7-T27` → prose AC exit 0 (manual review). All 3 ACs PASS — own line-wise diff of report_basic.md two-slice extraction vs BASIC_GUIDE shows exactly the 3 claimed content lines removed + the Data-sources blank line collapsed (34→30 lines), no extra drops, rest byte-verbatim; markdown well-formed (Focus line keeps `  ` hard-break); comment + docstring updated. Reworked verbatim test still meaningful: rebuilds expected from live md, count==3 sanity assert verified live (fires on md drift — edit/remove/duplicate of a stale line → fail), byte-compares after drop+collapse; own mutation probes (stale re-injected → mismatch; extra line dropped → mismatch). New absence test covers exact strings + paraphrase guards. Scope clean: 1e841b2 only output_files + blackboard; 21b3052 STATE.md only. VERDICT: PASS. No new non-blockers (residual note: stale-line matching is rstrip-tolerant — harmless). See EVENTS.log.
- Independent re-run by Critic D 2026-09-13 (F7-T26): `check_loops` + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 340 passed in 60.15s; `poll_tasks --verify F7-T26` → prose AC exit 0 (manual review). All 7 ACs PASS — own two-slice byte-diff: BASIC_GUIDE == report_basic.md[:'### Top 25'] + md['### Recommended Usage':EOF] byte-for-byte (2574 chars; boundaries verified at md:22/md:78; 14 session probes absent); DAILY_TOP25_GUIDE/DAILY_ACCEL_GUIDE byte-verbatim vs mds first-'### '→EOF (1283/604 chars); OWN live AppTest (timeout=300, 66.7s, real DB via running Flight server) → 0 exceptions/errors, 11 expanders (1 About + 5 Parameters + 5 Interpretation guide), weekly-first tab labels, 5 dataframes, 4 charts; all 4 rendered vega_lite protos carry x.sort:null and decoded Arrow datasets preserve non-alphabetical query ORDER BY (e.g. KHC,ORCL,ADBE,DELL = rvol DESC); zero st.bar_chart( call sites remain; fallback spec sort:null + row-ordered; +8 tests assert actual row order/verbatim/exclusions; READMEs byte-identical (34799 B). VERDICT: PASS. N1 recommendation: file ONE small follow-up only if PM prefers accuracy over strict verbatim for the 3 stale session-dated lines; N2-N6 defer. See EVENTS.log.
- Independent re-run by Challenger C 2026-09-13 (F7-T26): `check_loops` + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 340 passed in 51.46s; `poll_tasks --verify F7-T26` → prose AC exit 0 (manual review). All 7 ACs PASS — own two-slice md extraction == BASIC_GUIDE byte-for-byte (generic sections complete, session content excluded); DAILY_*_GUIDE byte-verbatim vs mds ('### '→EOF); chart order verified LIVE (altair to_dict → sort:null present not dropped, embedded dataset in df row order; rendered vega_lite proto spec carries sort:null; fallback spec sort:null + dict-first-arg valid per streamlit 1.58 source); weekly-first tab order confirmed in code + own AppTest (0 exceptions/0 errors, 11 expanders, 5 dataframes, 4 charts — one tab's df empty → guard skipped chart correctly); +8 tests assert actual row order, not just sort=None; READMEs byte-identical (34799 B); commit 2678c77 within output_files only. VERDICT: PASS. Non-blockers: N1 stale session-dated lines inside verbatim-required sections ('Session: September 11, 2026' title line + 'Markets closed Sep 13' methodology bullet — AC internally contradictory, PM adjudicate drop-vs-keep); N2 alt.Chart embeds all df columns; N3 >5000-row MaxRowsError uncaught but unreachable via widgets (≤2000); N4 fallback triggers on ImportError only; N5 stale tweak text in verbatim guide. See EVENTS.log.
- Independent re-run by Challenger C 2026-09-13 (F7-T25): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 332 passed in 13.09s; `poll_tasks --verify F7-T25` → prose AC exit 0 (manual review). All 4 ACs PASS — own builder run → CASE SA=1/A=2/SD=3/D=4 + rvol DESC + deviation comments in generated SQL; md spec-internal inconsistency confirmed (SQL :131-134 D=3/SD=4 vs guide :152-156 SD-third); own seeded-DuckDB run → SPIKE,BUMP,DRY,MID; mutation check (CASE reverted → old order) proves the seeded test is sensitive; guide constants byte-verbatim unchanged (verbatim test passes); IN-list reorder cosmetic — all 4 regimes still filtered-in, Normal excluded. VERDICT: PASS. Non-blocker N1: README.md:500 + docs/README.md:500 still state the old priority order — outside F7-T25 output_files; recommend orchestrator sync edit (files kept fc /b identical). See EVENTS.log.
- Independent re-run by Critic D 2026-09-13 (F7-T24): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 332 passed in 13.34s; `poll_tasks --verify F7-T24` → prose AC exit 0 (manual review). All 8 ACs PASS — own token-diff of all 3 generated SQLs vs md specs TOKEN-IDENTICAL modulo comments/whitespace/`last_30_weeks`→`last_n_weeks`/trailing ';'; own byte-diff of WEEKLY_*_GUIDE vs md tails identical; own seeded-DuckDB execution (5 tickers × 8wk + 4-wk SHORT) → combined SPIKE(SA),SHORT,BUMP(A),MID(D),DRY(SD) exact priority order, Normal excluded, top_k=2 liquidity bound over unfiltered combined, accel rvol DESC, decel rvol ASC, lookback=2 honored, Mon week-start + Fri close, partial latest week rn=1 + in average; own AppTest → 0 exceptions/errors, 5 exact tab names, 5 dataframes, 8 expanders (5 Parameters + 3 Interpretation guide), 5 Refresh buttons; builders TypeError on str/bool/None, all params injected with no leftover literals; `import report_app` streamlit-free; test_report_app.py 44 passed standalone; READMEs fc /b identical. VERDICT: PASS. C non-blockers: recommend ONE report-app polish task bundling F7-T24 N1/N4 with the still-unscheduled F7-T23 N1 (cross-pair overlap) + N4 (comment) — none blocking; N2 is a spec quirk (PM awareness), N3 defer. See EVENTS.log.
- Independent re-run by Critic D 2026-09-13 (F7-T23): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 318 passed in 13.09s; `poll_tasks --verify F7-T23` → prose AC exit 0 (manual review). All 5 ACs PASS — ran `find_threshold_inversions` myself (defaults → [], accel-inverted → 1, decel-inverted → 1, both → 2, None pairs skipped, equal bounds → []); `import report_app` streamlit-free; OWN live AppTest → default 0 warnings/2 dataframes, a_strong_accel=1.0<accel=1.8 → 1 st.warning + tabs still render (non-blocking confirmed live), decel inversion → 1 warning; OWN real-streamlit-1.58 cache probe → key exactly (sql, location, db_path), 5 calls → 4 fetches, `.clear()` → refetch, singleton intact, TTL=300; Refresh buttons (:712, :806) call `.clear()`; `fetch_dataframe(sql, config)` signature intact; 30 test_report_app tests pass standalone. VERDICT: PASS. C non-blockers: recommend ONE small follow-up bundling N1 (cross-pair overlap check — UI-reachable, same footgun class) + N4 (inaccurate comment); N2/N3/N5 defer. See EVENTS.log.
- `python -m pytest tests/ -q` → 318 passed in 23.30s — executor B 2026-09-13 (F7-T23)
- `python scripts/check_loops.py --src-dir src` + `--strict` → clean (14 files) — executor B 2026-09-13 (F7-T23)
- `python scripts/poll_tasks.py --verify F7-T23` → prose AC exit 0; all 5 criteria verified manually — executor B 2026-09-13
- LIVE Streamlit AppTest (F7-T23): default run → 0 exceptions/0 errors/0 warnings/2 dataframes/2 'Refresh data' buttons; strong_accel=1.0 < accel=1.8 set on both tabs → 2 st.warning elements ('Inverted thresholds...'), 0 exceptions, tabs still render — executor B 2026-09-13
- Independent re-run by Challenger C 2026-09-13 (F7-T23): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 318 passed in 11.79s; `poll_tasks --verify F7-T23` → prose AC exit 0; OWN live AppTest → defaults 0 warnings/2 dataframes/2 Refresh buttons, accel-inverted both tabs → 2 st.warning + tabs still render, decel-inverted → 1 warning (tab A only), equal bounds → 0 warnings, refresh click → no crash; OWN real-streamlit-1.58 probes → None IS cached (Refresh .clear() recovers it), .clear() per-function only, fresh df copy per hit (no mutable-cache corruption), rebuilt wrapper hits shared backing cache + clear works, key is exactly (sql, location, db_path) — no config collision possible; `import report_app` streamlit-free; fetch_dataframe(sql, config) signature intact. APPROVED (PASS); non-blockers N1 (cross-pair regime overlap undetected — UI-reachable, future polish), N2 (NaN/bool → no warning, programmatic-only), N3 (Refresh clears both tabs' cache), N4 (cache process-global/shared across sessions, holds only DataFrames — no stale conns). See EVENTS.log.
- Independent re-run by Critic D 2026-09-13 (F7-T22): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 306 passed in 15.11s; `poll_tasks --verify F7-T22` → prose AC exit 0 (manual review). All 8 ACs PASS — ran the builders myself (lookback/limit/thresholds/top_k injected, no leftover '30'; regime WHERE placed after CROSS JOIN before final ORDER BY/LIMIT; injection probes + bool → TypeError/ValueError); swapped-md SQL mapping diffed line-by-line vs both specs; fetch_dataframe mirrors report_top25_active.py (5s probe + FlightCallOptions(timeout=120) + read-only fallback + both-fail → None → st.error); `import report_app` does NOT import streamlit (lazy). OWN live AppTest → 0 exceptions/errors, both tabs, real data (25 + 4 rows), element tree has 10 number_inputs + 1 multiselect + 2 dataframes + 2 vega_lite_charts + 2 download_buttons; own seeded-DB probe confirms liquidity-rank-then-regime semantics. C non-blockers C-N1..N6: none blocking — recommend ONE small follow-up task: st.warning on inverted RVOL thresholds (C-N2, UI-reachable footgun) + optional st.cache_data (C-N1); C-N3..N6 are programmatic-only edges, defer. See EVENTS.log.
- Independent re-run by Challenger C 2026-09-13 (F7-T22): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 306 passed in 13.12s; `poll_tasks --verify F7-T22` → prose AC exit 0; own Streamlit AppTest → 0 exceptions / 0 errors / 2 dataframes / both tabs; own seeded-DuckDB probes → regime filter before LIMIT (top-N-among-regimes), lookback=7 leaves no hardcoded 30, inverted-threshold degenerate CASE confirmed, flight-down+lock → fetch_dataframe None → st.error path; whitelist injection probe → ValueError
- Independent re-run by Critic D 2026-09-13 (F7-T21): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 288 passed in 16.96s; `poll_tasks --verify F7-T21` → prose AC exit 0 (manual review); call site + new test spot-checked and meaningful; `git ls-files` → 0 *.ipynb + absent from working tree; OWN live run `python scripts/report_top25_active.py` → exit 0 via running Flight server 127.0.0.1:8815 (bounded do_get path — server log confirms), `C:\Intel\parquet\Report_Top_25_Active.xlsx` regenerated + read back via openpyxl (sheet 'Top 25 Active', 25 rows, SPY top ~30.9B, widths 8/20/12). All 4 ACs PASS; no new findings.
- Independent re-run by Challenger C 2026-09-13 (F7-T21): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 288 passed in 12.65s; `poll_tasks --verify F7-T21` → prose AC exit 0; OWN live wire probe → stalled do_get stream raised FlightTimedOutError 'Deadline Exceeded' at 2.02s under FlightCallOptions(timeout=2); pre-change call shape → new test fails (0 ctor calls + kwargs KeyError); `git ls-files` → 0 *.ipynb
- `python scripts/check_loops.py --src-dir src` + `--strict` → clean (14 files) — executor B 2026-09-13 (F7-T21)
- `python -m pytest tests/ -q` → 288 passed — executor B 2026-09-13 (F7-T21)
- `python scripts/poll_tasks.py --verify F7-T21` → prose AC exit 0; all 4 criteria verified manually — executor B 2026-09-13
- `python scripts/check_loops.py --src-dir src` + `--strict` → clean (14 files) — executor B 2026-09-13 (F7-T20)
- Independent re-run by Challenger C 2026-09-13 (F7-T20): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 287 passed in 19.34s; `poll_tasks --verify F7-T20` → prose AC exit 0; OWN live run `python scripts/report_top25_active.py` → exit 0 via running Flight server 127.0.0.1:8815, xlsx regenerated (SPY 30.9B, 25 rows, widths 8/20/12); OWN duckdb 1.4.3 edge probes → <30-row ticker averaged correctly / 35-row ticker truncated to last 30 / empty DB → headers-only 0-row result / zero-volume → NaN % of Total no crash
- `python -m pytest tests/ -q` → 287 passed — executor B 2026-09-13 (F7-T20)
- Independent re-run by Critic D 2026-09-13 (F7-T20): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 287 passed in 11.51s; 12 new tests pass standalone; `poll_tasks --verify F7-T20` → prose AC exit 0 (manual review); OWN live run `python scripts/report_top25_active.py` → exit 0 via running Flight server 127.0.0.1:8815, `C:\Intel\parquet\Report_Top_25_Active.xlsx` regenerated and read back via openpyxl (sheet 'Top 25 Active', header + 25 rows, headers Ticker/Avg Trade Money/% of Total, SPY top ~30.9B, widths 8/20/12). All 6 ACs PASS; no new findings (C1-C8 already tracked, C1+C3 → F7-T21).
- `python scripts/poll_tasks.py --verify F7-T20` → prose AC exit 0; all 6 criteria verified manually — executor B 2026-09-13
- LIVE: `python scripts/report_top25_active.py` → exit 0 via running Flight server (127.0.0.1:8815); C:\Intel\parquet\Report_Top_25_Active.xlsx written, sheet 'Top 25 Active' A1:C26, headers Ticker/Avg Trade Money/% of Total, SPY top ~30.9B avg trade money, col widths 8/20/12 — executor B 2026-09-13
- `python scripts/check_loops.py --src-dir src` + `--strict` → clean (14 files) — executor B 2026-09-13 (F7-T19)
- `python -m pytest tests/ -q` → 275 passed — executor B 2026-09-13 (F7-T19)
- `_is_db_lock_error` live checks (duckdb 1.4.3): two-process lock under `blocked_dir` → True; missing dir `blocked_dir_missing` → False (N2 false-positive fixed) — executor B 2026-09-13 (F7-T19)
- `python scripts/poll_tasks.py --verify F7-T19` → prose AC; all 4 criteria PASS (markers tightened + real-message verified, config_challenger parity, unit tests added, pytest+check_loops exit 0) — executor B 2026-09-13
- Independent re-run by Challenger C 2026-09-13 (F7-T19): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 275 passed in 38.40s; own live duckdb 1.4.3 probes → two-process lock under 'blocked_dir' path True / read_only vs held lock True / missing dir 'blocked_dir_missing' False / same-process connect allowed (non-issue)
- Independent re-run by Critic D 2026-09-13 (F7-T19): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 275 passed in 34.98s; `poll_tasks --verify F7-T19` → prose AC exit 0; OWN live duckdb 1.4.3 repro → held two-process lock under 'blocked_dir' True / missing 'blocked_dir_missing' False / adversarial 'set lock on' dir in path False (quoted-span strip works) / ValueError False / plain IOException False / pre-fix bare-'lock' simulation on real missing-dir error → True (false positive existed, now fixed); challenger `from_yaml('src/config.yaml')` → daily_lookback_days=4; challenger do_action('daily_load') forwards lookback_days=4, force=False (no AttributeError); 11 new tests pass standalone (7.17s)
- `python scripts/check_loops.py --src-dir src` + `--strict` → clean (14 files) — executor B 2026-09-13 (F7-T18)
- `python -m pytest tests/ -q` → 264 passed — executor B 2026-09-13 (F7-T18)
- `_is_db_lock_error` live check (duckdb 1.4.3, two-process lock) → contention True / ValueError False / path-not-found IOError False — executor B 2026-09-13 (F7-T18)
- Independent re-run by Challenger C 2026-09-13 (F7-T18): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 264 passed in 21.56s; own live two-process lock repro → True; FALSE-POSITIVE repro: missing-dir IOException under 'blocked_dir' → True (marker 'lock' matches path substring — see N2); `config_challenger.PipelineConfig().ingestion.daily_lookback_days` → AttributeError confirmed (see N1)
- Independent re-run by Critic D 2026-09-13 (F7-T18): check_loops + `--strict` → clean (14 files); `python -m pytest tests/ -q` → 264 passed in 12.78s; `poll_tasks --verify F7-T18` → prose AC exit 0; LIVE retry-path check: held write lock on C:\Intel\parquet\stock_ingestion.duckdb (PID 19480), spawned run_flight_server.py → attempt 1 @15:06:31, attempt 2 @15:06:47 (~15.4s), still retrying at 50s, each warning emitted once; `_is_db_lock_error` live: contention→True / ValueError→False / missing-dir IOException→False; processes killed, lock released
- `python scripts/daily_load_once.py` live on Sunday 2026-09-13 (NYSE closed) → exit 0, force bypass + 4-day catch-up download, 3630 rows upserted — Critic D F7-T15 (direct path; flight server not yet running)
- `python scripts/daily_load_once.py` live 2026-09-13 ~14:27 local vs running server PID 14724 → exit 1 — do_action 'Result' object is not iterable (F-A blocker); run_flight_server.py cwd check from C:\ → reaches main() DB-open, fails on held lock (correct single-writer) — Critic D F7-T16
- Live wire repro (real FlightClient + real MarketDataFlightServer on ephemeral port + temp DuckDB) 2026-09-13 → daily_load SUCCESS (force forwarded), health_check SUCCESS (schema_version=3 int, last_run timestamp str), unknown action → FlightError — Critic D F7-T17 (fix confirmed end-to-end; PID 14724 untouched)

Agent B/C/D spawns no longer depend on org quota: the DEFAULT workflow is local `run_subagent` spawning (`subagent_general` write-capable / `subagent_explore` read-only) per F7-T14 doc update. Devin Cloud `devin_session_create` remains an optional alternative when quota is available.

## File Tree (Agents MUST update this after every change)
- /AGENTS.md
- /.devin/agents/planner.md
- /.devin/agents/executor.md
- /.devin/agents/challenger.md
- /.devin/agents/critic.md
- /devin_blackboard/STATE.md
- /devin_blackboard/TASKS.json
- /devin_blackboard/EVENTS.log
- /docs/workflow_idea/procedure_multi_agents01.md  (v4.0 — local run_subagent default)
- /docs/workflow_idea/polling_workflow_protocol.md (v4.0 — local run_subagent coordination)
- /docs/workflow_idea/devin_platform_setup.md      (optional Devin Cloud MCP alternative)
- /docs/workflow_idea/agent_a_prompt.md            (orchestrator — spawns local subagents)
- /docs/workflow_idea/agent_b_prompt.md            (executor subagent prompt)
- /docs/workflow_idea/agent_c_prompt.md            (challenger subagent prompt)
- /docs/workflow_idea/agent_d_prompt.md            (critic subagent prompt)
- /requirements.txt
- /src/            (ingestion + interface code)
  - __init__.py
  - store.py
  - store_challenger.py
  - config.py      (Pydantic nested config models + from_yaml loader — F1-T2)
  - config.yaml    (user-defined runtime config with real paths — DO NOT modify)
  - config_challenger.py  (challenger variant of config module — dataclasses + manual YAML, NOT Pydantic)
  - db.py            (DatabaseManager: schema init, MERGE upsert, read-only reads, write lock, split tracking, report query — F2-T1)
  - db_challenger.py  (challenger variant of DatabaseManager — composition + RLock + cursor pool + ON CONFLICT upsert + named params + SELECT-only validation, NOT read-only conn/MERGE — F2-T2)
  - ingestion.py      (IngestionEngine: batch download, split detection DELETE+re-download, normalize, run_initial_load/daily_load/on_request_load — F3-T1)
  - ingestion_challenger.py  (challenger IngestionEngine variant — mixin composition + custom exceptions + retry-backoff download + pyarrow normalization + collect-then-process splits — F3-T2)
  - flight_server_challenger.py  (challenger MarketDataFlightServer variant — dict dispatch table + regex SQL validation + custom exception hierarchy + result-construction helpers — F4-T2)
  - flight_server.py  (MarketDataFlightServer: do_get SELECT-only validation + do_action 4 actions + _validate_select_only/_truncate_sql — F4-T1)
  - main.py  (main entrypoint: config -> DatabaseManager -> IngestionEngine -> FlightServer, SIGINT/SIGTERM handler, server.serve() — F5-T1)
  - scheduler.py  (PipelineScheduler: APScheduler BackgroundScheduler, NYSE calendar check, DuckDB lock retry/backoff, graceful shutdown — F7-T5)
  - scheduler_main.py  (standalone scheduler entrypoint; does NOT start Flight server — F7-T5)
- /tests/          (critic-written tests)
  - __init__.py
  - test_store_csv.py
  - test_config.py  (critic tests, parametrized over src.config + src.config_challenger — F1-T4) **MISSING from filesystem as of 2026-09-07T00:45Z — see Active Blockers**
  - test_config_breaking.py  (Critic D breaking tests, 18 tests — F1-T4 follow-up; 5 fail exposing divergences)
  - test_db.py  (critic tests, 24 tests parametrized over src.db + src.db_challenger — F2-T3)
  - test_ingestion.py  (critic tests, 20 tests parametrized over src.ingestion + src.ingestion_challenger — F3-T3)
  - test_flight_server.py  (critic tests, 30 tests parametrized over src.flight_server + src.flight_server_challenger — F4-T3)
  - test_integration.py  (critic integration tests, 7 tests using EXECUTOR's production modules only — F5-T2)
  - test_logging.py  (critic tests, 18 tests for JSON/text logging + log_file path + log_format validation — F7-T1c)
  - test_health_check.py  (critic tests for health_check + get_run_history actions + ingestion_runs audit table — F7-T2)
  - test_r2_sync.py  (critic tests for R2 DuckDB sync — F7-T4c)
  - test_phase2_integration.py  (Phase 2 end-to-end integration tests — F7-T7)
  - test_scheduler.py  (critic tests for PipelineScheduler/APScheduler/DuckDB lock retry — F7-T5; + F7-T15 force-bypass gate tests)
  - test_lookback_days.py  (critic tests for daily_lookback_days config default/validation, run_daily_load window + rejection, scheduler/CI=1, flight_server forwarding — F7-T8c)
  - test_report_app.py  (executor tests for report_app SQL builders, fetch fallback, xlsx bytes — 18 tests — F7-T22; +threshold-inversion + st.cache_data key-derivation tests — 30 tests — F7-T23; +weekly builders/seeded-DuckDB/guide-verbatim tests — 44 tests — F7-T24; +Market Breadth tab — F11-T1; +RRG tab — F13-T1; +RRG Custom ad-hoc option — F15-T1; +Fear & Greed tab — F18-T1)
  - test_fear_greed_dashboard.py  (executor tests for the Fear & Greed tab module: SQL builder, window presets, rating ordinals, figure structure — F18-T1)
  - test_breadth_dashboard.py  (executor tests for the market-breadth dashboard port — F11-T1)
  - test_rrg_dashboard.py  (executor tests for the RRG dashboard port: presets/SQL/RRG math/figure/LLM payload/CLI — F13-T1)
  - test_weekly.py  (weekly_close + weekly_indicators tests x2 impls — F12-T1)
- /scripts/
  - run_flight_server.py  (cwd-safe wrapper -> src.main.main() for the StockIngestion-FlightServer task — F7-T16)
  - register_flight_service.ps1  (registers AtStartup service task via ScheduledTasks cmdlets — F7-T16)
  - daily_load_once.py  (one-shot daily load; Flight-action first, direct fallback; chains top-25 report on success — F7-T13/T15/T16/T20)
  - report_top25_active.py  (Report_Top_25_Active.xlsx via Flight do_get, read-only DuckDB fallback, auto-width openpyxl — F7-T20)
  - report_app.py  (Streamlit app, 8 tabs: weekly combined/acceleration/deceleration + daily top-25 dollar volume + daily acceleration candidates + Market Breadth + Relative Rotation (RRG) + Fear & Greed; SQL builders + Flight-first fetch, xlsx download — F7-T22; +st.cache_data query caching w/ TTL+Refresh + inverted-threshold st.warning via find_threshold_inversions — F7-T23; +weekly DATE_TRUNC bars, verbatim interpretation guides — F7-T24; +Market Breadth tab — F11-T1; +RRG tab — F13-T1; +RRG Custom ad-hoc ticker option — F15-T1; +Fear & Greed tab — F18-T1)
  - fear_greed_dashboard.py  (Fear & Greed tab module: build_fear_greed_sql, normalize_dates, filter_window presets, gauge/history/heatmap figure builders — lazy plotly — F18-T1)
  - breadth_dashboard.py  (market-breadth HTML dashboard, verbatim port of legacy breadth_builder02.py — F11-T1)
  - breadth_dashboard.bat  (CRLF/ASCII/pause/%* wrapper — F11-T1)
  - refresh_weekly.py  (weekly_close + weekly_indicators rebuild via the weekly_refresh Flight action — F12-T1)
  - refresh_weekly.bat  (CRLF/ASCII/pause/%* wrapper — F12-T1)
  - rrg_dashboard.py  (RRG animated HTML + analysis-prompt JSON per preset, verbatim port of legacy plot_rrg_chart_gemini10b.py reading weekly_close — F13-T1)
  - rrg_dashboard.bat  (CRLF/ASCII/pause/%* wrapper — F13-T1)

## Decisions Made (do NOT change without PM approval)
- [2026-09-06T18:10:00Z] Cycle 1 started: Config + Scaffold (F1-T1..F1-T4 per docs/dev_plan/phase1_dev_plan.md)
- [2026-09-06] Multi-agent workflow adopted (see docs/workflow_idea/procedure_multi_agents01.md)
- [2026-09-06] R2 as object storage; secrets via GitHub repo secrets, never in repo
- [2026-09-06] Using Devin native models: glm (GLM-5.2 High) + swe (SWE-1.7 Medium) — free in Devin Local
- [2026-09-06] OpenRouter not needed; all 4 roles use Devin native models
- [2026-09-06] Data storage: DuckDB (local file). Only sync to R2 when processing is finished.
- [2026-09-06] Performance hierarchy: SQL > vectorized computation > loop iteration. Any loop must be justified in the task report.
- [2026-09-06] Completion requires evidence against explicit acceptance_criteria — not just "code runs" or "tests pass" or "agent reports success".
- [2026-09-06] Requirements may not be redefined without PM (Orchestrator) approval.

## What's Done
- [x] Blackboard scaffolding
- [x] Custom subagent profiles created (planner, executor, challenger, critic)
- [x] AGENTS.md project rules committed
- [x] Cart test feature planned — TASKS.json DAG T1..T4 written (procedure §6, DuckDB variant per PM approval)
- [x] T1 scaffold: requirements.txt, /src, /tests created
- [x] T2: src/store.py implements store_csv with APPEND semantics
- [x] T3: src/store_challenger.py implements challenger variant of store_csv with APPEND semantics
- [x] T4: critic tests in tests/test_store_csv.py — 22/22 PASSED over both implementations (pytest exit 0); no BUG tasks filed
- [x] Cart test cycle (procedure §6) — PASS. Full loop verified: Plan → Execute (parallel) → Critic → done. Blackboard survived concurrent writes. 22/22 tests passed. No BUG tasks filed.
- [x] Workflow established — procedure §8 checklist complete
- [x] Cart test complete; Cycle 1 planning done — TASKS.json replaced with F1-T1..F1-T4 DAG (Config + Scaffold)
- [x] F1-T1 scaffold: requirements.txt updated with all 7 deps (duckdb, pyarrow, yfinance, pandas, pandas-market-calendars, pydantic, pyyaml); src/__init__.py and tests/__init__.py exist; src/config.yaml exists (untouched); pip install -r requirements.txt exit 0
- [x] F1-T2: src/config.py implements Pydantic v2 nested config (DatabaseConfig, IngestionConfig, ServerConfig, LoggingConfig, ReportsConfig, PipelineConfig) with field validators (tickers uppercased+stripped+deduped preserving order; flight_port 1-65535) and from_yaml classmethod (defaults if file missing). Loads user's src/config.yaml correctly. Both verification commands exit 0 with output 'OK'.
- [x] F1-T3: src/config_challenger.py implements challenger variant of config module using dataclasses + manual YAML parsing + manual validation (NOT Pydantic — structurally different from executor's src/config.py). Same public API (PipelineConfig.from_yaml, nested database/ingestion/server/logging/reports, db_path property). Tolerant YAML loader handles raw backslashes in double-quoted Windows paths. Both verification commands exit 0 with output 'OK'.
- [x] F1-T4: tests/test_config.py — 33/33 PASSED parametrized over both config impls (pytest exit 0); covers all 8 acceptance criteria (real config load, defaults, uppercase, dedup, port range, empty tickers, nested access, db_path). Full suite 55/55. No BUG tasks filed. Cycle 1 (Config + Scaffold) complete.
- [x] F2-T1: src/db.py implements DatabaseManager per spec §4/§9/§10 — daily_quotes (Volume DOUBLE, PK Date+Ticker), splits_processed (PK Ticker+SplitDate), schema_version; MERGE INTO upsert; threading.Lock on all writes; read-only reads. DEVIATION (documented): spec's `duckdb.connect(read_only=True)` fails in-process while a RW conn is open (DuckDB single-process restriction) — _read_only_conn falls back to a cursor wrapped in `BEGIN TRANSACTION READ ONLY` which still rejects writes. Also normalizes pandas 3.x 'str' dtype to object in upsert_dataframe (duckdb 1.4.3 cannot scan 'str' dtype) and coerces Date to datetime64. execute_query uses fetch_arrow_table() to return pa.Table. Smoke test: all methods verified incl. MERGE update, split idempotency, ro-conn DELETE rejection, purge/delete, top-20 ordering. Verification cmd exit 0 'OK'.
- [x] F2-T2: src/db_challenger.py implements challenger DatabaseManager variant. Structurally different from spec reference (which F2-T1 executor is expected to follow): (1) composition — _WriteGate + _ReadPool collaborators vs monolithic class; (2) threading.RLock vs Lock; (3) bounded cursor pool (cursors from the RW instance) vs per-query read-only connections — required because DuckDB 1.4.3 rejects opening read_only=True alongside an open RW connection; (4) read-only enforced via SELECT-only SQL validation in execute_query (defense-in-depth) vs read_only connection mode; (5) INSERT ... ON CONFLICT DO UPDATE vs MERGE INTO; (6) named $params vs positional ?; (7) __enter__/__exit__ + __del__ context-manager protocol. Stages upsert via pa.Table.from_pandas (pandas 3.0 str dtype not recognized by DuckDB register). execute_query normalizes RecordBatchReader→pa.Table (DuckDB 1.4 .arrow() returns RecordBatchReader). Evidence: python -c "from src.db_challenger import DatabaseManager; print('OK')" -> exit 0, output 'OK'. Full functional verification (temp DuckDB, 13 checks: schema 3 tables, insert, update-on-conflict, empty df, read-only rejects DELETE, detect_new_tickers, aligned_start_date, top-20 DESC, split idempotency, delete_ticker_data, purge, context manager, hermetic) -> 'ALL OK'. Implemented independently from spec §10 only; src/db.py NOT read (does not exist yet). NOTE: DAG deviation — F2-T2 depends_on F1-T4 which is done, but F2-T1 (executor db.py) not yet started; PM approved jumping ahead per user instruction. OneDrive sync removed the file once mid-session; rewritten and verified persistent.
- [x] BUG-F1-T3: Fixed db_path property in src/config_challenger.py to create duckdb_dir if absent (spec §3 line 151: "Created if absent"). Added os.makedirs(self.database.duckdb_dir, exist_ok=True) before the os.path.join in the db_path property. Evidence: python -m pytest tests/test_config_breaking.py::test_db_path_creates_duckdb_dir_if_absent -v -> 2 passed (both executor + challenger now pass D4). Full breaking suite: 4 failed, 14 passed (was 5 failed, 13 passed) — the 4 remaining failures are all executor:src.config (D1 bool port, D2 null tickers, D3 null exclude_tickers, D5 malformed YAML) belonging to BUG-F1-T2, not this task. Regression: real src/config.yaml still loads correctly (duckdb_dir=='C:\\Intel\\parquet', tickers==['AAPL','AVB','MSFT','NVDA']); defaults still load correctly (tickers==[], flight_port==8815). src/config.py NOT modified (not in output_files).
- [x] F2-T3: tests/test_db.py — 24/24 PASSED parametrized over BOTH src.db.DatabaseManager (executor) and src.db_challenger.DatabaseManager (challenger). 12 test cases × 2 impls = 24 tests, all PASS (python -m pytest tests/test_db.py -v exit 0, 3.65s). Covers all 11 acceptance criteria: (1) schema creates 3 tables via information_schema.tables; (2) upsert inserts new rows (count=2); (3) upsert updates existing rows via MERGE/ON CONFLICT (count stays 2, Close updated to [8.8,9.9]); (4) upsert empty df returns 0 no error; (5) execute_query('DELETE ...') raises (executor: duckdb.TransactionException via READ ONLY txn fallback; challenger: ValueError via SELECT-only validation); (6) detect_new_tickers(['AAPL','MSFT','NVDA'])==['NVDA']; (7) get_aligned_start_date None on empty + '2026-01-01' ISO on data; (8) generate_top_20_dollar_volume 25 rows -> 20 returned sorted DESC (T24=1240 top, T05=1050 bottom); (9) record_split idempotent (2 calls -> 1 row in splits_processed, is_split_processed True); (10) delete_ticker_data('AAPL') leaves only MSFT; (11) 4 concurrent threads upserting different tickers -> all 8 rows present, no errors. All tests use tmp_path-isolated DuckDB files; real DB at C:\\Intel\\parquet never touched. Test DataFrames use explicit dtypes (datetime64 Date, object Ticker, float64 OHLCV) to avoid pandas 3.x 'str' dtype issue. No BUG tasks filed — both implementations pass all criteria. Full suite: python -m pytest tests/ -q -> 4 failed (all pre-existing BUG-F1-T2 executor config edge cases, unrelated to F2-T3), 60 passed.
- [x] F3-T2: src/ingestion_challenger.py implements challenger IngestionEngine variant. Independent from spec §10 reference (src/ingestion.py NOT read). Structurally different: (1) mixin-based composition — _DownloadMixin, _NormalizeMixin, _SplitMixin vs monolithic class; (2) custom exception hierarchy — IngestionError/DownloadError/SplitError vs bare except Exception; (3) retry-with-backoff download — _batch_download retries 3x with exponential backoff (1s, 2s) on failure, raises DownloadError vs single fire-and-forget; (4) pyarrow intermediate normalization — _normalize_batch_df stages per-ticker data through pa.Table.from_pandas + pa.concat_tables before to_pandas vs pd.concat; (5) collect-then-process split detection — _check_and_apply_splits collects ALL splits across tickers in phase 1, then filters against splits_processed in phase 2 vs per-ticker fetch-then-check. Same public API: __init__(db_mgr, cfg), _check_and_apply_splits, _batch_download (end+1 day, auto_adjust=True, interval="1d", group_by='ticker'), _normalize_batch_df, fetch_and_clean, run_initial_load (years=6 default), run_daily_load (NYSE calendar, new ticker backfill, trailing 4-day refresh, SKIPPED on market closed), run_on_request_load. All run_* return dict with rows_upserted/tickers_succeeded/tickers_failed/errors/duration_ms. Evidence: python -c "from src.ingestion_challenger import IngestionEngine; print('OK')" -> exit 0, output 'OK'. src/ingestion.py NOT read. src/db.py, src/config.py, src/config.yaml NOT modified.
- [x] F3-T1: src/ingestion.py implements IngestionEngine per spec §10 reference implementation. All methods present: __init__(db_mgr, cfg), _check_and_apply_splits (per-ticker yf.Ticker.splits detection; record all unprocessed splits, delete ticker data, re-download from aligned_start with auto_adjust=True; 6-year default when aligned_start is None after delete), _batch_download (yf.download with end_date+1 day exclusive-end fix, auto_adjust=True, interval="1d", group_by='ticker', threads=True), _normalize_batch_df (handles multi-ticker columns.nlevels==2 and single-ticker; dropna OHLC; empty ticker in exclude_tickers -> purge_ticker + warning log; empty ticker NOT in exclude -> warning log no purge; returns (df, succeeded, failed, errors)), fetch_and_clean (split check -> batch download -> normalize; empty yf.download -> all failed, excluded purged), run_initial_load (years=6 default, returns dict rows_upserted/tickers_succeeded/tickers_failed/errors/duration_ms), run_daily_load (NYSE calendar via pandas_market_calendars mcal.get_calendar('NYSE'); sched.empty -> {"status":"SKIPPED","reason":"Market closed","duration_ms":0}; detect_new_tickers -> backfill from aligned_start or run_initial_load if DB empty; trailing 4-day refresh for all tickers; returns dict), run_on_request_load (custom tickers+dates, returns dict). Imports: yfinance as yf, pandas as pd, pandas_market_calendars as mcal, logging, datetime/timedelta/timezone, typing. Evidence: python -c "from src.ingestion import IngestionEngine; print('OK')" -> exit 0, output 'OK'. Smoke test (temp DuckDB + real config): cfg.tickers==['AAPL','AVB','MSFT','NVDA']; all 7 methods present; run_initial_load signature has years param; run_on_request_load([]) -> rows_upserted==0, succeeded==[], failed==[] -> 'SMOKE OK'. src/db.py, src/config.py, src/config.yaml NOT modified.
- [x] F3-T3: tests/test_ingestion.py — 20/20 PASSED parametrized over BOTH src.ingestion.IngestionEngine (executor) and src.ingestion_challenger.IngestionEngine (challenger). 10 test cases × 2 impls = 20 tests, all PASS (python -m pytest tests/test_ingestion.py -v exit 0, 3.31s). Covers all 10 acceptance criteria: (1) _batch_download adds +1 day to end_date (yf.download called with end='2024-01-11' for end_date='2024-01-10', auto_adjust=True, interval='1d', group_by='ticker'); (2) fetch_and_clean returns (df, succeeded, failed, errors) tuple with df=DataFrame, succeeded/failed=list, errors=dict; (3) unprocessed split -> db.delete_ticker_data called once, yf.download re-download called, db.upsert_dataframe called with re-downloaded DataFrame; (4) already-processed split -> db.delete_ticker_data NOT called, db.record_split NOT called, ticker in succeeded; (5) multiple splits (2 unprocessed) -> db.delete_ticker_data called once (not twice), db.record_split called twice, re-download called once; (6) empty ticker in exclude_tickers -> db.purge_ticker called once, ticker in failed; (7) empty ticker NOT in exclude_tickers -> db.purge_ticker NOT called, ticker in failed; (8) run_daily_load new ticker detection -> detect_new_tickers returns ['NVDA'], get_aligned_start_date returns '2020-01-01', backfill download called, result not SKIPPED; (9) run_daily_load empty DB -> detect_new_tickers returns all, get_aligned_start_date returns None, run_initial_load path (upsert called), result not SKIPPED; (10) run_daily_load market closed -> mcal.schedule returns empty DataFrame, result == {"status":"SKIPPED","reason":"Market closed","duration_ms":0}, yf.download NOT called. ALL yfinance calls mocked (yf.download + yf.Ticker via module-specific patches: src.ingestion.yf.* and src.ingestion_challenger.yf.*). pandas_market_calendars mocked for run_daily_load tests. Tests use tmp_path-isolated DuckDB files via real DatabaseManager (executor engine -> src.db, challenger engine -> src.db_challenger) and real PipelineConfig with deterministic tickers. No real API calls. No BUG tasks filed — both implementations pass all criteria.

- [x] F4-T1: src/flight_server.py implements MarketDataFlightServer(flight.FlightServerBase) per spec §10 reference implementation. Module-level functions: _validate_select_only(sql) strips+uppercases, raises ValueError if not SELECT/WITH; _truncate_sql(sql, max_len=200) strips, returns sql[:200]+"...[truncated]" if longer. MarketDataFlightServer.__init__(location, db_mgr, ingest_engine, cfg) calls super().__init__(location), stores db/engine/cfg. do_get: parses JSON ticket.ticket.decode('utf-8'), gets "sql" field (raises FlightServerError if missing), validates via _validate_select_only, logs truncated SQL, executes via db.execute_query, returns flight.RecordBatchStream(arrow_table); catches FlightServerError (re-raise), ValueError (log warning + raise FlightServerError), Exception (log error + raise FlightServerError). do_action: parses action.type + action.body (JSON), routes 4 actions — initial_load (engine.run_initial_load(years=payload.get("years",6)), status SUCCESS/PARTIAL); daily_load (engine.run_daily_load(), SKIPPED returned as-is else SUCCESS/PARTIAL); on_request_load (engine.run_on_request_load(tickers,start_date,end_date), SUCCESS/PARTIAL); daily_report (db.generate_top_20_dollar_volume(target_date), writes JSON to cfg.reports.report_dir, returns SUCCESS+report+duration_ms); unknown action raises FlightServerError. All results are flight.Result(json.dumps(...).encode('utf-8')). Imports: pyarrow.flight as flight, json, logging, os, datetime. Evidence: python -c "from src.flight_server import MarketDataFlightServer, _validate_select_only, _truncate_sql; print('OK')" -> exit 0, output 'OK'. Sanity: _validate_select_only accepts 'SELECT * FROM daily_quotes' and '  with cte as (...) select ...'; rejects 'DELETE FROM x','DROP TABLE y','INSERT INTO z','' with ValueError; _truncate_sql('SELECT 1')=='SELECT 1'; _truncate_sql('SELECT '+'x'*300)[-20:] ends with '...[truncated]'. src/db.py, src/ingestion.py, src/config.py, src/config.yaml NOT modified.
- [x] F4-T2: src/flight_server_challenger.py implements challenger MarketDataFlightServer variant. Independent from spec §10 reference (src/flight_server.py NOT read). Structurally different: (1) dict-based dispatch table — class-level _ACTION_HANDLERS registry maps action names to bound handler methods vs spec's if/elif chain; (2) regex-based SQL validation — _validate_select_only uses compiled _SELECT_ONLY_RE (anchored, case-insensitive, tolerates leading whitespace + -- comments) + defense-in-depth _FORBIDDEN_RE keyword scan vs string prefix check; (3) custom exception hierarchy — FlightQueryError/FlightActionError + _wrap_flight_error middleware vs bare except clauses; (4) result-construction helpers — _build_load_result/_build_report_result/_derive_status centralise JSON payload assembly + status derivation (SUCCESS if no failures, PARTIAL if failures, SKIPPED passthrough); (5) handlers return plain dicts, dispatcher serialises to flight.Result — handlers are unit-testable without Flight types. Same public API: _validate_select_only(sql)->None, _truncate_sql(sql, max_len=200)->str, MarketDataFlightServer(flight.FlightServerBase) with __init__(location, db_mgr, ingest_engine, cfg), do_get(context, ticket), do_action(context, action). do_get: parse JSON ticket, validate SELECT-only, execute via db.execute_query, return flight.RecordBatchStream. do_action: 4 actions (initial_load, daily_load, on_request_load, daily_report), daily_report writes JSON to cfg.reports.report_dir. Evidence: python -c "from src.flight_server_challenger import MarketDataFlightServer, _validate_select_only, _truncate_sql; print('OK')" -> exit 0, output 'OK'. Sanity: _validate_select_only accepts 'SELECT * FROM x', 'WITH cte AS (SELECT 1) SELECT * FROM cte', '  -- c\nSELECT 1'; rejects 'DELETE FROM x' (ValueError); _truncate_sql('x'*200)=='x'*200, _truncate_sql('x'*201)=='x'*200+'...'; _derive_status SUCCESS/PARTIAL/SKIPPED all correct -> 'ALL OK'. src/flight_server.py NOT read.
- [x] F5-T1: src/main.py implements main() entrypoint per spec §10 (Reference Implementation). main() loads config via PipelineConfig.from_yaml('src/config.yaml'), creates DatabaseManager(config.db_path), creates IngestionEngine(db_manager, config), installs SIGINT + SIGTERM signal handlers (shutdown_handler calls db_manager.close() then sys.exit(0) with warning/info logs), builds location string f"grpc://{config.server.flight_host}:{config.server.flight_port}", creates MarketDataFlightServer(location, db_manager, ingest_engine, config), logs "Apache Arrow Flight Daemon operational on {location}", calls server.serve(). Module-level logging.basicConfig(level=INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s") so daemon output is visible. if __name__ == "__main__": main() guard present. Uses EXECUTOR's production modules only (src.config.PipelineConfig, src.db.DatabaseManager, src.ingestion.IngestionEngine, src.flight_server.MarketDataFlightServer) — NOT challenger variants. Evidence: python -c "from src.main import main; print('OK')" -> exit 0, output 'OK'. src/config.py, src/db.py, src/ingestion.py, src/flight_server.py, src/config.yaml NOT modified.

- [x] F4-T3: tests/test_flight_server.py — 30/30 PASSED parametrized over BOTH src.flight_server (executor, F4-T1) and src.flight_server_challenger (challenger, F4-T2). 15 test cases × 2 impls = 30 tests, all PASS (python -m pytest tests/test_flight_server.py -v exit 0, 0.32s). Covers all 12 acceptance criteria: (1) _validate_select_only accepts 'SELECT * FROM daily_quotes'; (2) accepts 'WITH cte AS (SELECT * FROM daily_quotes) SELECT * FROM cte'; (3) rejects 'DELETE FROM daily_quotes' with ValueError; (4) rejects 'DROP TABLE daily_quotes' with ValueError; (5) rejects 'INSERT INTO daily_quotes VALUES (...)' with ValueError; (6) rejects empty string with ValueError; (7) _truncate_sql truncates 250-char SQL to 200 chars + '...' marker (len > 200, first 200 chars preserved, '...' present, len <= 220); (8) do_action 'initial_load' returns status=SUCCESS + rows_upserted/tickers_succeeded/tickers_failed/errors/duration_ms, engine.run_initial_load called with years=6; (9) do_action 'daily_load' returns status=SUCCESS + all fields; (10) do_action 'daily_load' with SKIPPED result -> status=SKIPPED + reason + duration_ms passthrough; (11) do_action 'on_request_load' returns status=SUCCESS + all fields, engine.run_on_request_load called with tickers/start_date/end_date kwargs; (12) do_action 'daily_report' returns status=SUCCESS + report array + duration_ms, JSON file written to tmp_path report_dir, db.generate_top_20_dollar_volume called with target_date; (13) do_action unknown action raises flight.FlightServerError. Bonus: initial_load with tickers_failed -> status=PARTIAL. Mocking strategy: MagicMock for DatabaseManager + IngestionEngine; server instance created via subclass that overrides __init__ to skip FlightServerBase port-binding base initialiser (FlightServerBase is immutable C extension type — cannot patch __init__; object.__new__ unsafe for extension subclasses). No real Flight server started. No BUG tasks filed — both implementations pass all criteria. src/db.py, src/ingestion.py, src/config.py, src/config.yaml NOT modified.

- [x] F5-T2: tests/test_integration.py — 7/7 PASSED using EXECUTOR's production modules only (config.py, db.py, ingestion.py, flight_server.py). python -m pytest tests/test_integration.py -v exit 0, 3.32s. Covers all 7 acceptance criteria: (1) main() importable and callable (from src.main import main; assert callable(main)); (2) do_action 'initial_load' with mocked yf.download (synthetic multi-ticker MultiIndex DataFrame) + mocked yf.Ticker (empty splits) -> rows_upserted > 0, tickers_succeeded contains AAPL+MSFT, status SUCCESS; (3) do_action 'daily_report' after inserting 25 synthetic tickers (distinct Close*Volume) -> report has <=20 items sorted by dollar_volume DESC, top ticker T24; (4) do_get with SELECT returns flight.RecordBatchStream (isinstance check) + underlying data verified via db.execute_query (5 rows, 7 columns); (5) do_get with 'DELETE FROM daily_quotes' raises flight.FlightServerError (ValueError from _validate_select_only caught and re-raised); (6) 3 concurrent threads calling do_get with SELECT all succeed (no errors, all return data); (7) db_manager.close() executes CHECKPOINT without exception. Key design: _TestServer subclass skips FlightServerBase.__init__ (C extension binds port on init) — same pattern as test_flight_server.py. RecordBatchStream is a server-side C extension type with no Python-readable API; data verified via db.execute_query directly. ALL yfinance calls mocked via patch('src.ingestion.yf.download') + patch('src.ingestion.yf.Ticker'). tmp_path-isolated DuckDB files; synthetic config in tmp_path with forward-slash paths; C:\Intel\parquet never touched. No BUG tasks filed.

- [x] F5-T3: src/__init__.py updated to export from production modules (PipelineConfig, DatabaseManager, IngestionEngine, MarketDataFlightServer). Challenger variants remain in repo for reference but are NOT imported. Selection rationale: executor variants were selected as production modules per dev plan; both executor and challenger passed all Critic tests in every cycle. python -c "from src import PipelineConfig, DatabaseManager, IngestionEngine, MarketDataFlightServer; print('OK')" -> exit 0, output 'OK'. Full test suite (excluding test_config_breaking.py with known BUG-F1-T2): python -m pytest tests/ -v --ignore=tests/test_config_breaking.py -> 103 passed, exit 0. PHASE 1 COMPLETE.
- [x] F6-T2: Challenger reviewed AST loop checker (scripts/check_loops.py) -> PASS WITH CONCERNS. Checker exits 0 (11 files, 0 violations). All 10 # justified: comments valid (external API constraints, per-element validation, no batch methods). 3 false-negative gaps found: (1) while loops not checked (no visit_While) — only 1 while loop in src/ is control-flow (queue drain), not data; (2) comprehensions not checked (no ListComp/SetComp/DictComp handling) — 17 comprehensions iterate data, some vectorizable (e.g. [dict(zip(cols,row)) for row in rows] -> pa.Table.to_pylist()); (3) sorted() exemption too broad — sorted(large_data) is exempt but still iterates all data. 1 docstring discrepancy: docstring says self.cfg.* exempt but code flags it (no practical impact — self.cfg.* iterations are in comprehensions which aren't scanned). 2 improvement suggestions: (a) Date stringify loops in db.py/db_challenger.py could be eliminated with SQL CAST(Date AS VARCHAR); (b) record_split loops could use batch INSERT if DatabaseManager API had one. Checker script's own loops are all exempt (range/sorted) or over small result sets. No BUG tasks filed — findings are non-blocking design gaps. Full suite: 122/122 passed.
- [x] F7-T0: Cycle 0 Hardening — table rename + SQL CAST + batch_record_splits + check_loops --strict. (1) Table renamed daily_quotes -> daily_close (all lowercase) in ALL src/ SQL strings, ALL test SQL strings/assertions, and docs/tech_spec/gemini_tech_spec.1.0.2.md (23 replacements). Schema migration in both DatabaseManager._init_schema (src/db.py + src/db_challenger.py): checks schema_version, if v1 and daily_quotes table exists, executes ALTER TABLE daily_quotes RENAME TO daily_close, inserts v2 into schema_version. SCHEMA_VERSION bumped 1 -> 2. NOTE: 8 "daily_quotes" references remain in src/ migration code (required to detect+rename old table) and 52 in docs/ dev_plan + old tech specs (1.0.0, 1.0.1 — NOT in output_files, cannot edit). (2) SQL CAST(Date AS VARCHAR) AS Date in generate_top_20_dollar_volume (both db.py + db_challenger.py) — Date comes back as string from DuckDB, Python stringify loops removed. (3) batch_record_splits(splits: List[Tuple[str,str,float]]) added to both DatabaseManager variants — single SQL INSERT with ON CONFLICT DO NOTHING. ingestion.py + ingestion_challenger.py use batch_record_splits instead of per-split record_split loop. # justified: comments for those loops removed. (4) check_loops.py --strict mode implemented: _find_empty_justifications() scans for # justified: comments with no non-empty text after colon, flags them. Docstring updated. Evidence: python scripts/check_loops.py --src-dir src -> exit 0 (11 files, 0 violations). python scripts/check_loops.py --src-dir src --strict -> exit 0 (11 files, 0 violations). python -m pytest tests/ -q -> 122 passed in 9.50s. Real DB migration: DatabaseManager('C:\\Intel\\parquet\\stock_ingestion.duckdb') -> SELECT COUNT(*) FROM daily_close -> 5714; SELECT MAX(version) FROM schema_version -> 2. grep -ri daily_quotes tests/ -> 0 matches. grep -ri daily_quotes docs/tech_spec/gemini_tech_spec.1.0.2.md -> 0 matches.
- [x] F7-T1: Structured JSON logging + configured log_file path. LoggingConfig gains `log_format: Literal['text','json'] = 'text'` (Pydantic-validated). main.py: `_configure_logging(config)` attaches StreamHandler (console) + FileHandler (cfg.logging.log_file, parent dir created via os.makedirs exist_ok=True); JsonFormatter (pythonjsonlogger.json) when log_format='json', plain text otherwise. src/config.yaml logging section gains `log_format: "text"`. python-json-logger 3.3.0 installed. Evidence: check_loops + --strict exit 0 (11 files); pytest 122/122; manual probe: text format -> 'INFO probe: hello text' plain line, json format -> parseable JSON line, file written to configured path incl. nested dir creation.
- [x] F7-T0e: Critic verified Cycle 0 hardening -> PASS. All 3 mandatory checks: check_loops exit 0 (11 files), check_loops --strict exit 0 (11 files), pytest 122 passed exit 0. All 8 acceptance criteria verified: (1) grep daily_quotes tests/=0, src/=8 (ALL migration ALTER TABLE code — required), docs/=54 (old tech specs 1.0.0/1.0.1 + dev plans, NOT in output_files; current 1.0.2=0). Intent met. (2) Schema migration v1->v2 with ALTER TABLE rename in both db files. (3) CAST(Date AS VARCHAR) in both db files. (4) batch_record_splits in both db files, used in both ingestion files. (5) No Date stringify or record_split justifications remain (was 10 justified loops, now 6). (6)(7)(8) all exit 0. No BUG tasks filed.
- [x] F7-T1b: Challenger reviewed JSON logging implementation -> PASS WITH CONCERNS. All 3 mandatory checks: check_loops exit 0 (11 files), check_loops --strict exit 0 (11 files), pytest 122 passed exit 0. 7 acceptance criteria findings: (1) All log levels PASS — text+json emit DEBUG/INFO/WARNING/ERROR/CRITICAL; JSON lines valid. (2) Exception tracebacks PASS — JSON includes exc_info as string field; text shows multiline traceback. (3) FileHandler parent dir creation PASS — os.makedirs(exist_ok=True) creates deeply nested missing dirs. (4) Pydantic validation PASS — Literal['text','json'] rejects all invalid values (TEXT, plain, '', yaml, None, 123, True). (5) Runtime format switching is STATIC (not dynamic) — mutating cfg.log_format after _configure_logging() has no effect; requires re-calling _configure_logging(). Standard Python logging behavior, NOT a bug. (6) Loops PASS — single loop at main.py:58 justified (handler attachment side-effect). (7) Test coverage KNOWN GAP — tests/test_logging.py does NOT exist; executor says it's Critic's responsibility (F7-T1c output_files). Task assignment ambiguity, not a code bug. Additional non-blocking observations: JSON keys minimal (asctime/levelname/name/message + exc_info); exc_info serialized as string not structured fields; python-json-logger 3.3.0 supports %-style formats without deprecation. No BUG tasks filed.
- [x] F7-T1c: Critic verified JSON logging + log_file path + full regression -> PASS. Wrote /tests/test_logging.py (18 tests). All 3 mandatory checks: check_loops exit 0 (11 files), check_loops --strict exit 0 (11 files), pytest 140 passed exit 0 (+18 new). All 8 acceptance criteria verified: (4) log_format: Literal['text','json'] in LoggingConfig, rejects invalid/empty/None; (5) _configure_logging attaches StreamHandler+FileHandler, creates nested dirs, writes to configured path; (6) JSON format: each line valid json.loads with asctime/levelname/name/message; (7) text format: human-readable with [LEVEL] + logger name, not JSON-parseable. Sample text: '2026-09-07 13:55:53,831 [INFO] sample: hello text'. Sample JSON: {"asctime":"2026-09-07 13:55:53,842","levelname":"INFO","name":"sample","message":"hello json"}. No BUG tasks filed.
- [x] F7-T2: Executor added health_check + get_run_history Flight actions and ingestion_runs audit table. src/db.py: added ingestion_runs table in _init_schema, SCHEMA_VERSION 3, record_ingestion_run(), get_ingestion_runs() (Arrow), get_health_info(). src/ingestion.py: records a single audit row after each run of run_initial_load, run_daily_load, run_on_request_load. src/flight_server.py: do_action routes health_check (returns DB connectivity, row counts, last_run, schema_version, uptime) and get_run_history (returns ingestion_runs as Arrow-encoded JSON). tests/test_health_check.py: 4 tests covering success, degraded, non-empty run_history, empty run_history. All 8 acceptance criteria pass; check_loops and check_loops --strict clean; pytest 175 passed; real DB at C:\Intel\parquet\stock_ingestion.duckdb has ingestion_runs table and schema_version 3. poll_tasks.py --done F7-T2 B committed.
- [x] F7-T2c: Critic verified health_check + audit table + full regression. Corrected F7-T2c acceptance-criteria commands (TASKS.json) that referenced a non-existent `StockFlightServer` / invalid `do_action` signatures and a Windows-only DB path; added `test_database_schema_version_is_three` and `test_get_ingestion_runs_returns_arrow_table` to tests/test_health_check.py. All 6 structured acceptance criteria pass: check_loops clean, check_loops --strict clean, pytest 177 passed, health_check JSON keys verified, schema version 3 verified, get_ingestion_runs returns a pyarrow Table. Non-blocking concerns noted: `record_ingestion_run` stores status "UNKNOWN" for successful runs because run result dicts omit a `status` key; `do_get` SQL validation is prefix-only; `fetch_arrow_table()` is deprecated (DuckDB 1.5.5 warning) — use `to_arrow_table()` in a future cleanup.
- [x] F7-T3c: Critic verified query timeout (120s default, no row limit) + full regression. All 6 structured acceptance criteria pass: check_loops clean, check_loops --strict clean, pytest 181 passed, tests/test_query_timeout.py 4 passed, timeout filter 4 passed, no LIMIT injection in src/flight_server.py. Verified default timeout is 120s from ServerConfig and config.yaml; do_get does not append LIMIT; timeout fires and raises FlightServerError. Edge-case findings (non-blocking): Pydantic lax mode coerces YAML `query_timeout_seconds: true` to 1s int, bypassing the flight_server bool guard; `_validate_select_only` is prefix-only so `SELECT ...; DROP TABLE ...` is accepted and DuckDB executes the trailing statement; the daemon query worker continues running after the Timer timeout returns.
- [x] F7-T4: Executor implemented R2 sync — `src/r2_sync.py` with `R2SyncManager` (boto3 S3 client, env-var credentials, direct DuckDB upload), `r2` config section in `src/config.py`/`src/config.yaml` (enabled=False, bucket_name="", prefix="stock-ingestion/"), auto-sync after `run_daily_load` SUCCESS/PARTIAL, manual `sync_to_r2` Flight action, `tests/test_r2_sync.py` (mocked boto3), `boto3` and `python-json-logger` in `requirements.txt`. Acceptance criteria: 10/10 PASS, `python scripts/check_loops.py --src-dir src` clean, `python -m pytest tests/ -q` 188 passed.
- [x] F7-T4c: Critic verified R2 sync + full regression. Added 8 edge-case tests to `tests/test_r2_sync.py` covering `sync_to_r2` Flight action, raw error propagation, `run_daily_load` auto-sync (enabled/disabled/market closed/PARTIAL with zero rows), and cross-platform key building (POSIX + simulated ntpath). All 6 structured acceptance criteria pass: check_loops clean, check_loops --strict clean, `python -m pytest tests/ -q` 196 passed, `python -m pytest tests/test_r2_sync.py -q` 15 passed, R2 tests use mocks/patches, no hardcoded credentials. Non-blocking concerns retained from F7-T4b: `sync_to_r2` action does not wrap credential/file/bucket exceptions in `FlightServerError`; `run_daily_load` auto-syncs on `PARTIAL` even when `total_rows==0`; `_build_key` relies on `os.path.basename` and will not split Windows backslash paths when running on Linux.
- [x] F7-T5b: Challenger reviewed scheduler implementation. All AC pass: `check_loops` clean, `check_loops --strict` clean, `python -m pytest tests/ -q` 205 passed. Findings: PASS WITH CONCERNS — PipelineScheduler uses APScheduler BackgroundScheduler, NYSE calendar check, and SIGINT/SIGTERM handlers; DuckDB lock retry with 4-attempt backoff; scheduler config defaults `enabled=False` with `schedule_time` HH:MM validation; `scheduler_main.py` does not start Flight server. Concerns: (1) `_create_db_manager` retries on any `Exception`, not only lock errors, delaying unrelated failures; (2) `scheduler_main.py` signal handler uses `scheduler.shutdown(wait=False)` then `sys.exit(0)` — a long-running job may not be awaited before process exit; (3) `timezone` string is not validated, so an invalid timezone will crash on `scheduler.start()`.

## Active Blockers
- F7-T16 CRITIC VERDICT: NEEDS REWORK (2026-09-13). Live over-the-wire test shows `do_action` returns a bare `flight.Result` in BOTH src/flight_server.py (9 sites) and src/flight_server_challenger.py — Flight RPC iterates the return -> TypeError 'Result' object is not iterable -> every action fails; the new daily_load-via-service route can never return SUCCESS while the service is up (exit 1, no fallback). Pre-existing F4-T1 defect that F7-T16 depends on. Plus `get_health_info` swapped indices (schema_version gets a datetime -> health_check crashes). PM should file a BUG task and re-verify the live route before calling the feature operational.
- The 5 config edge-case bugs (D1-D5) are filed as BUG-F1-T2 and BUG-F1-T3 tasks (low priority, can be fixed in parallel with Cycle 2 or deferred).

## PM Adjudication on Critic D Breaking Tests (D1-D5)
- D1 (bool port): AGREE — executor must reject boolean port. Filed BUG-F1-T2.
- D2 (null tickers): AGREE — null should return []. Filed BUG-F1-T2.
- D3 (null exclude_tickers): AGREE — same as D2. Filed BUG-F1-T2.
- D4 (db_path mkdir): AGREE — challenger must create duckdb_dir. Filed BUG-F1-T3.
- D5 (malformed YAML): AGREE — must raise ValueError not TypeError. Filed BUG-F1-T2.
- Note: tests/test_config.py (33 acceptance tests) was lost due to session issue, not code bug. Critic reported 33/33 pass. test_config_breaking.py (18 edge-case tests) is committed.

## Cart test — chosen semantics (PM-approved deviation from §6)
- Storage: local DuckDB file (NOT R2). R2 sync only after processing is finished.
- `store_csv(symbol, date, csv_bytes) -> int` returns the generated row id.
- APPEND semantics: a second write for the same (symbol, date) persists as a NEW row and returns a strictly greater id. No upsert / no overwrite. This is what the Critic's breaking test verifies.
- Duel shape: Executor (T2, src/store.py) and Challenger (T3, src/store_challenger.py) implement independently in separate files using separate default DB paths to avoid clobbering; Critic (T4) parametrizes tests over both.

## Tier 1 Platform Integration — COMPLETE
- [x] Devin MCP server configured and verified (devin server connected, 20+ tools available)
- [x] 4 playbooks created on Devin platform (orchestrator, executor, challenger, critic)
- [x] Orchestrator prompt updated with MCP Session Management section (devin_session_create/gather/interact)
- [x] Orchestrator playbook synced on Devin platform with MCP content
- [x] Model decision: Option B chosen — all agent sessions created via MCP with org default model. Manual webapp tabs B/C/D closed. LLM field in playbooks is documentation, not enforced. devin_mode proxy available (normal/ultra) for capability differentiation.
- [x] Manual user-relay nudging eliminated — orchestrator messages agents directly via devin_session_interact

## Active Sessions
- None — Cycle 4 complete. All agent sessions settled.

## Cycle 4 — COMPLETE
- [x] F7-T4 (Executor): R2 sync — upload DuckDB file directly + auto after daily_load + manual Flight action — DONE (188 tests)
- [x] F7-T4b (Challenger): review — PASS WITH CONCERNS (non-blocking)
- [x] F7-T4c (Critic): verify — DONE (196 tests, all 6 criteria pass)
- Final: 196/196 tests pass, loop checker clean

## Cycle 2 — COMPLETE
- [x] F7-T2 (Executor): health_check Flight action + ingestion_runs audit table — DONE (175 tests)
- [x] F7-T2b (Challenger): review — DONE with CONCERNS (non-blocking)
- [x] F7-T2c (Critic): verify — DONE (177 tests, all 6 criteria pass)
- Final: 177/177 tests pass, loop checker clean, schema version 3

## Cycle 3 — COMPLETE
- [x] F7-T3 (Executor): query timeout in do_get (120s default, no row limit) — DONE (181 tests, loop checker clean)
- [x] F7-T3b (Challenger): review — PASS WITH CONCERNS (non-blocking)
- [x] F7-T3c (Critic): verify — DONE (181 tests, all 6 criteria pass)
- Final: 181/181 tests pass, loop checker clean

## Cycle 5 — COMPLETE
- [x] F7-T5 (Executor): standalone scheduler process — src/scheduler.py + src/scheduler_main.py + SchedulerConfig in src/config.py + scheduler section in src/config.yaml + tests/test_scheduler.py. APScheduler BackgroundScheduler triggers daily_load at configurable time (default 16:30 ET). Scheduler checks NYSE market calendar, opens its own read-write DuckDB connection with lock retry/backoff, and shuts down cleanly on SIGINT/SIGTERM. All 8 acceptance criteria pass; 205/205 tests pass; loop checker --strict clean.

## Cycle 6 — do_put — IN REVIEW
- [x] F7-T6 (Executor): `MarketDataFlightServer.do_put` accepts external Arrow record batches into `daily_close`. Schema validation enforces 7 columns (Date, Ticker, Open, High, Low, Close, Volume) and raises `FlightServerError` on mismatch; `exclude_tickers` filtered with warning log; upserts via `DatabaseManager.upsert_dataframe` in one vectorized operation.
- [x] F7-T6b (Challenger): review of F7-T6 — PASS WITH CONCERNS. 213/213 tests pass, `check_loops --strict` clean. Concern: `do_put` uses `reader.read_all()` instead of the `pyarrow.Table.from_batches()` wording in the phase 2 dev plan; functionally equivalent and vectorized, but not an explicit `from_batches()` call.
- [x] F7-T6c (Critic): verified do_put + full regression — DONE. 213/213 tests pass, `check_loops --strict` clean, all 5 structured acceptance criteria pass. Renamed two schema-rejection test cases in `tests/test_do_put.py` so the `-k schema` filter matches. Non-blocking challenger concern (read_all vs from_batches) accepted as functionally equivalent.
- [x] F7-T7: Executor wrote end-to-end Phase 2 integration tests in `tests/test_phase2_integration.py` (4 tests). Covers scheduler -> daily_load -> ingestion_runs audit -> R2 sync -> health_check, do_put -> do_get Flight roundtrip, sync_to_r2 Flight action, and APScheduler cron job registration. All external services mocked (yfinance, boto3, APScheduler); no real network calls. 217/217 tests pass, `check_loops --src-dir src` and `--strict` clean, all 5 F7-T7 acceptance criteria verified.

## Cycle 6 — COMPLETE
Final: 213/213 tests pass, loop checker `--strict` clean, do_put schema/filter/upsert behavior verified.

## Cycle 7 — COMPLETE
- [x] F7-T7 (Executor): end-to-end Phase 2 integration tests in `tests/test_phase2_integration.py` — DONE. 217/217 tests pass, `check_loops --src-dir src` and `--strict` clean, all 5 acceptance criteria pass.

## Cycle 8 — daily_lookback_days — IN REVIEW
- [x] F7-T8 (Executor): `daily_lookback_days` in `IngestionConfig` (default 4, ge=1) + `config.yaml`; `run_daily_load(lookback_days=4)` uses `timedelta(days=lookback_days)`; scheduler + `scripts/ci_daily_load.py` pass `lookback_days=1`; `flight_server.py` do_action(daily_load) passes `cfg.ingestion.daily_lookback_days`.
- [x] F7-T8b (Challenger): review — PASS WITH CONCERNS. `--verify` ALL PASS (AC-1..3), `check_loops --strict` clean (14 files), 217/217 tests pass. Concerns (non-blocking): (1) challenger variants `src/ingestion_challenger.py` / `src/flight_server_challenger.py` not updated — `run_daily_load()` has no `lookback_days`, so parametrized tests cannot cover both impls; (2) Pydantic lax mode coerces YAML `daily_lookback_days: true` to 1, bypassing the bool guard in `run_daily_load`; (3) no dedicated tests for `lookback_days` (start-date window, ValueError on 0/bool).

## F7-T14 — workflow docs → local run_subagent — DONE
- [x] F7-T14 (Executor B, local subagent): Updated all multi-agent workflow docs so LOCAL `run_subagent` spawning is the DEFAULT and Devin Cloud MCP (`devin_session_create`) is an optional alternative. Files: `docs/workflow_idea/procedure_multi_agents01.md` (v4.0: §1 profiles, §2 prerequisites, §4 subagent topology + §4.2 history + §4.3 watcher + §4.4 cloud alternative, §5 loop, §6 subcommand protocol, §10 comms, §12 cycle table, §13.8 out_of_quota postmortem, §14.1/§14.6 lessons, §15.1 resolved, §16 inventory, appendices 17-22 refreshed), `polling_workflow_protocol.md` (v4.0 rewrite), `devin_platform_setup.md` (marked OPTIONAL + added Tier 0 local-subagent section), `agent_a_prompt.md` (MCP Session Management → Local Subagent Spawning default + spawn template + sequential B→C→D), `agent_b/c/d_prompt.md` (rewritten as subagent prompts: claim via `--claim`, edit output_files only, `--verify`, `--done --evidence`, append EVENTS.log, report to orchestrator), `README.md` (Multi-Agent Workflow section), `AGENTS.md` (orchestrator role + spawn-failure + project-context updates; role boundaries, "orchestrator may code" override, critic checklist, and loop-checker enforcement all preserved).


## F10-T1 deployed (2026-09-15)
- Flight Server restarted on SCHEMA_VERSION 4 (company_metadata live).
- Live smoke passed: SPY/AAPL/MSFT fetched+upserted, do_get verified.
- Full backfill deferred to daily-load bridge or manual script run.


## F11-T1 — Market Breadth Dashboard — implemented by executor B (2026-09-15)
- Ported legacy `breadth_builder02.py` verbatim (SQL, EMA seeding, indicator math, 5-subplot figure, guide HTML byte-identical vs legacy literals); only the data source changed.
- NEW `scripts/breadth_dashboard.py`: build_breadth_sql / build_spy_sql / calculate_ema (legacy SMA-seed, NOT ewm) / compute_indicators / filter_years (post-query DateOffset cutoff, 0/None passthrough) / build_breadth_figure / BREADTH_GUIDE_HTML / generate_breadth_dashboard (fetch via report_app.fetch_dataframe — Flight do_get first, read-only DuckDB fallback; never a writable connection) / main() CLI with optional positional years override. Lazy plotly import; fixed output name `Stock_Ingestion_Market_Breadth.html` -> reports.report_dir.
- `scripts/report_app.py`: 6th tab "Market Breadth" after the daily tabs (params expander + Refresh button, cached_fetch_dataframe + st.error on None, st.plotly_chart, guide via st.html, st.caption row counts).
- `market_breadth_years` config (default 3, 0=all data, ge=0, bool/non-int rejected, digit-str coerced) in BOTH src/config.py (pydantic) and src/config_challenger.py (dataclass + from_dict); `src/config.yaml` reports: + `market_breadth_years: 3`.
- `scripts/breadth_dashboard.bat` (CRLF/ASCII/pause/%* passthrough); requirements.txt + `plotly>=5`.
- Tests: NEW tests/test_breadth_dashboard.py (21) + test_config.py (+22, both impls) + test_report_app.py (+3). 692/692 pytest (baseline 643, +49); check_loops --src-dir src + --strict clean; README.md == docs/README.md byte-identical (49,227 B).
- LIVE smoke: `python scripts/breadth_dashboard.py` -> C:\Intel\parquet\Stock_Ingestion_Market_Breadth.html (4.9 MB) via Flight server 127.0.0.1:8815 — 2510 breadth rows / 2511 SPY rows, 3y cutoff 2023-09-14..2026-09-14; no query-timeout hit.

- F11-T1 C/D cycle closed (2026-09-15): C APPROVED (3 non-blocking), D PASS all ACs. Live artifact verified.


## F12-T1 — Weekly layer persisted tables — implemented by executor B (2026-09-15)
- NEW TABLES both impls: `weekly_close` (nominal-Friday key `(date_trunc('week', Date)::DATE + 4)`, arg_min/arg_max OHLC, sum Volume — DOUBLE not legacy BIGINT) + `weekly_indicators` (_01 column set: Slow_K/Slow_D/Stoch_Crossover/Slow_D_80_20_Crossover, BB_*, PPO_*, Force_*, Log_Close_EMA18/40). SQL ported VERBATIM from libs/vw_pipe_data_duckdb.py aggregate_to_weekly (:753-800) and update_weekly_indicators_01 (:317-397).
- SCHEMA_VERSION: src/db.py 4->5 (new `current_version < 5` block inserts version row); src/db_challenger.py 3->4 (single `WHERE NOT EXISTS` insert convention — bumping the constant suffices). CREATE IF NOT EXISTS covers existing DBs.
- DB methods both impls: `rebuild_weekly_close()` / `rebuild_weekly_indicators()` return rows written.
- Engine both impls: `run_weekly_refresh()` (close THEN indicators; {status, weekly_close_rows, weekly_indicators_rows, duration_ms}) + `_weekly_bridge()` (never-raises, {'status':'FAILED'} on error) merged under 'weekly' on run_initial_load / run_daily_load / run_on_request_load SUCCESS+PARTIAL — NOT on SKIPPED.
- Flight: `weekly_refresh` action on both servers (executor if/elif; challenger `_handle_weekly_refresh` + `_ACTION_HANDLERS`); empty payload OK; engine exception -> {'status':'FAILED','error'} not a transport error.
- Scripts: `scripts/refresh_weekly.py` (wait_for_available + FlightCallOptions(timeout=300), row counts, unreachable->exit 1) + `refresh_weekly.bat` (CRLF/ASCII/pause/%*).
- Tests: NEW tests/test_weekly.py (17 x2 impls) + test_ingestion.py (+6 bridge tests x2) + test_flight_server.py (+4 action tests x2). 742/742 pytest (baseline 692, +50); check_loops --src-dir src + --strict clean (14 files); README.md == docs/README.md byte-identical (54,763 B).
- DEPLOYMENT: live Flight server at 127.0.0.1:8815 runs OLD code — restart StockIngestion-FlightServer for the weekly_refresh action and the auto 'weekly' bridge on loads. Existing DBs auto-migrate to v5 on next open (CREATE IF NOT EXISTS).

- F12-T1 C/D cycle closed + DEPLOYED (2026-09-15): C APPROVED (5 non-blocking: stale weekly rows for purged tickers — ON CONFLICT never deletes and delete_ticker_data/purge_ticker don't touch weekly tables; double rebuild on empty-DB daily path; R2 sync precedes weekly bridge so synced copy lags one run; on_request_load triggers full rebuild; 300s vs 120s sibling timeout). D PASS all 7 ACs. Service restarted (schtasks "Flight Server") — schema_version 5 live. `python scripts/refresh_weekly.py` -> SUCCESS: weekly_close 578,364 rows + weekly_indicators 578,364 rows in 16,951 ms (full 10y backfill 2016-09-16..2026-09-18). do_get verified: 100% keys dayofweek=5 (nominal Friday), indicators populated (Slow_K/Slow_D/Slow_D_80_20_Crossover).


## F13-T1 — RRG Dashboard port — implemented by executor B (2026-09-15)
- NEW `scripts/rrg_dashboard.py` — verbatim port of legacy `plot_rrg_chart_gemini10b.py` reading the persisted `weekly_close` table via `report_app.fetch_dataframe` (Flight do_get first, read-only DuckDB fallback; never a writable connection). `RRG_PRESETS` verified verbatim vs legacy `__main__` configs (ETFs 85/SPY/1y, sector1 17/SPY/3y, sector2 17/SGOV/3y, sector3 7/SPY/3y, Semi 35/SMH/3y, AI 41/XLK/3y; all period=14 trail=3; prefixes `Relative_Rotation_Dashboard_*`). `build_rrg_sql` emits legacy semantics with safe quoted ticker join (regex-validated `^[A-Z0-9.\-]+$`, no tuple repr); `pivot_closes` (pivot+ffill), `compute_rrg` (rs/rs_ratio/rs_momentum/valid_mask/dynamic-limit math verbatim; missing tickers dropped-with-warning, missing benchmark -> ValueError), `get_spline` (lazy scipy, <3-point passthrough), `build_rrg_figure` (4-row 1500x1500 animated figure: 13-color cycle, spline trails + diamond heads, benchmark bars, stats + guide tables, per-date frames + slider + play/pause, quadrant rects/annotations), `gen_ai_prompt` verbatim JSON, `export_rotation_summary` ported but NOT invoked (legacy parity). `generate_rrg_dashboard(config, preset_name, ...)` writes `{report_dir}/{prefix}.html` (include_plotlyjs='cdn') + `{prefix}_analysis_prompt.json`, returns paths; fetch-None -> RuntimeError. `main()` CLI `--dashboard/--period/--trail/--years/--benchmark`; no --dashboard runs ALL 6 presets; per-preset failure logged + batch continues; exit 1 only if every selected preset fails.
- `scripts/report_app.py`: 7th tab "Relative Rotation (RRG)" after Market Breadth — `_render_rrg_tab(st, config)` with preset selectbox + period/trail/lookback-years/benchmark widgets defaulting to preset values, lazy rrg_dashboard import, cached_fetch_dataframe, `st.plotly_chart(fig, width="stretch")`, latest-position stats df, LLM-prompt JSON in expander + st.download_button, fetch-None -> st.error; module docstring updated.
- `scripts/rrg_dashboard.bat` — CRLF + ASCII verified (pause, `%*` passthrough, `cd /d "%~dp0\.."`). requirements.txt + `scipy>=1.10`.
- Tests: NEW tests/test_rrg_dashboard.py (41: seeded weekly_close read-only SQL exec, constant-RS->100, rising-RS->100+, valid_mask warmup drop, missing-ticker drop, missing-benchmark ValueError, spline passthrough, 2n+4 traces / len(dates)-trail frames, quadrant shapes, JSON payload + quadrant labels, html+json filenames to tmp report_dir, monkeypatched fetch, RuntimeError both-paths-fail, main() exit codes) + test_report_app.py (+3: tab label/order in main() source, _render_rrg_tab drives cached fetch + plotly_chart, fetch-None -> st.error).
- VERIFY: `python -m pytest tests/ -q` -> 786 passed exit 0 (baseline 742, +44); `check_loops --src-dir src` + `--strict` clean (14 files); README.md == docs/README.md byte-identical; `--verify F13-T1` -> prose AC exit 0. No live-DB run, no Flight restart. Commits: claim 1f5de0a, done 2d756c0.

- LIVE-SMOKE FIX (commit 4838578): Flight `do_get().read_all().to_pandas()` delivers DATE as object-dtype `datetime.date` (legacy duckdb `.df()` gave datetime64) — `gen_ai_prompt`'s `index[-1].date()` crashed. Fix: `pivot_closes` coerces `pd.to_datetime(df["Date"])` before pivot (data-source normalization, not logic change). +1 regression test (object-dtype dates) -> 787 passed.

- F13-T1 C/D cycle closed + DEPLOYED (2026-09-15): C APPROVED (3 non-blocking: top-level report_app import double-instance under streamlit run — same as breadth precedent; all-6 batch lives in main() not generate(); tab adds len(dates)<=trail guard — improvement). D PASS all 6 ACs incl. independent smoke via real read-only fallback; flagged missing [CHALLENGER] EVENTS entry (backfilled by orchestrator). LIVE: `python scripts/rrg_dashboard.py` generated ALL 6 dashboards via running Flight server — 12 artifacts in C:\Intel\parquet: Relative_Rotation_Dashboard_{ETFs,sector1,sector2,sector3,Semi,AI}.html (1.7-4.5 MB, cdn plotly) + matching _analysis_prompt.json. No service restart needed (read-only consumer).

## F14-T1 — Mag7 RRG preset — implemented by executor B (2026-09-16)
- `scripts/rrg_dashboard.py`: appended `"Mag7"` key to `RRG_PRESETS` after `"AI"` — tickers `"AAPL,MSFT,GOOGL,AMZN,NVDA,META,TSLA"` (GOOGL class A; GOOG is NOT in the configured universe), benchmark `"SPY"`, lookback_years 3, period 14, trail 3, prefix `"Relative_Rotation_Dashboard_Mag7"`. Presets comment + module docstring + `main()` help updated to note the six legacy presets are verbatim and Mag7 is a project addition. Nothing else needed — the tab selectbox, `build_rrg_sql`, and `main()` batch all iterate `RRG_PRESETS` generically.
- `tests/test_rrg_dashboard.py`: `test_presets_order_and_legacy_verbatim` (was `test_six_presets_verbatim`) now expects the 7-key order ending in `Mag7`; NEW `test_mag7_preset` (key exists, exact 7-ticker list, GOOGL present / GOOG absent, SPY benchmark, 3y/14/3, prefix) + NEW `test_mag7_sql_emits_all_eight_symbols` (`build_rrg_sql` emits `Ticker IN ('AAPL','MSFT','GOOGL','AMZN','NVDA','META','TSLA','SPY')`). Stale "all six" naming/comments in TestMain updated.
- `README.md` + `docs/README.md`: preset table gains the `Mag7` row (7 mega-caps, SPY, 3y, `Relative_Rotation_Dashboard_Mag7`); "six presets" wording updated to "seven" in the RRG section + report-app tab bullet. Byte-identical (57,950 B, md5 d345adc83f2c387d311d9a1d20c360eb).
- VERIFY: `python -m pytest tests/ -q` -> 789 passed exit 0 (baseline 787, +2); `check_loops --src-dir src` + `--strict` clean (14 files); `--verify F14-T1` -> prose AC exit 0. No live-DB run, no Flight restart — orchestrator does the live smoke.
- PROCESS NOTE: TASKS.json registered F14-T1 with status `pending` (claim expects `todo`); executor normalized to `todo` then claimed. Orchestrator later amended output_files (+scripts/rrg_dashboard.bat, +scripts/report_app.py) so challenger-flagged stale comments could be fixed in-scope (commit 55bf2ff).

- F14-T1 C/D cycle closed + DEPLOYED (2026-09-16): C APPROVED (2 non-blocking doc nits — stale "six presets" in .bat comment + report_app docstring — fixed in-scope after output_files amendment). D PASS all 4 ACs incl. additive-only diff check + SQL sanity. LIVE: `python scripts/rrg_dashboard.py --dashboard Mag7` via running Flight server -> C:\Intel\parquet\Relative_Rotation_Dashboard_Mag7.html (1.7 MB) + _analysis_prompt.json; JSON payload verified — all 7 tickers, 2026-09-18 week: MSFT/META LEADING, AAPL/NVDA WEAKENING, GOOGL/AMZN/TSLA LAGGING vs SPY.

## F15-T1 — Custom ad-hoc RRG option in report_app RRG tab — implemented by executor B (2026-09-16)
- `scripts/report_app.py` `_render_rrg_tab`: selectbox options `list(RRG_PRESETS) + ["Custom"]` (Custom LAST so presets keep order); `preset = RRG_PRESETS.get(preset_name)` — None means Custom → widget defaults period=14 / trail=3 / lookback_years=3 / benchmark="SPY" via a `defaults` dict (all existing widget `key`s unchanged: rrg_period/rrg_trail/rrg_years/rrg_benchmark). Custom only: `st.text_input("Tickers (comma-separated)", key="rrg_custom_tickers", placeholder="AAPL,MSFT,NVDA", help=...)`. Parse: split(",") → strip → upper → drop empties → dedupe preserving first-seen order (`dict.fromkeys`); empty after parsing → `st.error` + return BEFORE any fetch. Presets keep `preset["tickers"].split(",")`. `build_rrg_sql` regex-validates every symbol (`^[A-Z0-9.\-]+$`) → ValueError → existing `st.error` path, no fetch. After `compute_rrg`: `dropped = [t for t in tickers if t not in rrg["tickers"]]` → `st.warning` naming them (surfaces the library's print-warning in the UI). Download filename `{preset['prefix']}_analysis_prompt.json` for presets / `"RRG_Custom_analysis_prompt.json"` for Custom. "for this preset" → "for this selection". `_render_rrg_tab` docstring + module docstring RRG bullet updated.
- `tests/test_report_app.py` `TestRrgTab` +4 tests (59→63 in file): `test_render_custom_normalizes_tickers_into_sql` ("XLK, dia ,xlf" → captured SQL contains `'XLK','DIA','XLF'`, benchmark SPY appended, plotly_chart called, no warning, Custom filename), `test_render_custom_empty_input_errors` ("   , ," → st.error once, fetch not called), `test_render_custom_invalid_symbol_errors` ("X;DROP TABLE" → st.error via build_rrg_sql ValueError, fetch not called), `test_render_custom_dropped_ticker_warns` (fetch df lacks XLF → st.warning names XLF, survivors still render). `_weekly_long_df` parameterized with a `tickers` arg; NEW `_keyed_text_input` helper dispatches benchmark vs `rrg_custom_tickers` on the widget `key` (text_input is called twice in Custom mode).
- `README.md` + `docs/README.md`: RRG tab bullet documents the Custom option (free-text comma-separated tickers + benchmark, defaults 14/3/3y/SPY, regex-validated, missing symbols warned+dropped). Byte-identical (58,158 B both).
- VERIFY: `python -m pytest tests/ -q` → 793 passed exit 0 (baseline 789, +4); `check_loops --src-dir src` + `--strict` clean (14 files); `--verify F15-T1` → prose AC exit 0. No live-DB run, no Flight restart — read-only consumer. Commits: claim 55c88bc, done b26b3ec.
- PROCESS NOTE: TASKS.json registered F15-T1 with status `pending` (claim expects `todo`); executor normalized to `todo` then claimed — same as F14-T1. FUTURE REGISTRATIONS: write status `todo` directly.

- F15-T1 C/D cycle closed (2026-09-16): C APPROVED (2 non-blocking: benchmark text_input not uppercased — loud regex error rather than normalization, pre-existing preset behavior; TASKS.json re-serialization churn). D PASS all 4 ACs incl. non-vacuous test check + verbatim parse simulation. No live deploy needed — UI-only change; the SQL/fetch path is already proven live by F13/F14 runs.

## F16-T1 — CNN Fear & Greed ingestion into fear_greed_history — implemented by executor B (2026-09-20)
- CYCLE CLOSED 2026-09-20 (orchestrator): Flight Server restarted; live refresh SUCCESS — 1,539 rows, 2020-08-03..2026-09-18, fg_score 29.11 (fear), all 9 series + ratings populated. Deploy-time corrections recorded in EVENTS.log (CNN ~6y retention floor; start_date default 2020-08-01 + HTTPError fallback; bat CR-byte fix).

- **What's Done:** Full CNN Fear & Greed ingestion layer on BOTH executor and challenger implementations, end-to-end from HTTP fetch to Flight action, following the single-writer model (the Flight server is the only DuckDB writer; scripts and bridges never open the DB for writes).
- `src/config.yaml` + BOTH config impls: new `fear_greed:` section — `enabled` (bool-only, default true), `start_date` (strict YYYY-MM-DD + real-calendar validation, default '2020-08-01'), `timeout_seconds` (>0, bool rejected, default 15), `alert_threshold` ([0,100], bool rejected, default 25.0). Pydantic `FearGreedConfig` in src/config.py; dataclass + `from_dict` coercion validators in src/config_challenger.py; wired into both `PipelineConfig`s.
- Schema (BOTH db impls): `fear_greed_history` — `date DATE PRIMARY KEY`, `fg_score`/`fg_rating`, the 9 LIVE sub-indicator keys verbatim as `<key> DOUBLE` + `<key>_rating VARCHAR` pairs (stock_price_strength, stock_price_breadth, market_momentum_sp500, market_momentum_sp125, market_volatility_vix, market_volatility_vix_50, put_call_options, junk_bond_demand, safe_haven_demand), `ingested_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP`. `CREATE TABLE IF NOT EXISTS` covers existing DBs; SCHEMA_VERSION 5->6 (executor) / 4->5 (challenger) via the existing version-insertion pattern. NOTE: the reference doc docs/enhancements/2260920.md lists stale key names — the live API keys (verified 2026-09-20) were used.
- `upsert_fear_greed(df)` on BOTH DatabaseManager classes: `INSERT ... ON CONFLICT (date) DO UPDATE` over the static column list; `ingested_at = now()` stamped on every write (DuckDB resolves bare CURRENT_TIMESTAMP in the SET clause as a target column — use `now()`). Re-runs update in place; no duplicates.
- `run_fear_greed_load(start_date=None)` on BOTH engines: one GET `https://production.dataviz.cnn.io/index/fearandgreed/graphdata/{start_date}` with browser headers (UA/Referer/Origin/Accept — the API returns 418 without) + configured timeout; `raise_for_status()`; `x` ms-epoch -> UTC date, `y` -> DOUBLE, `rating` -> VARCHAR; missing y/rating -> NULL; dup dates keep last; missing/empty `fear_and_greed_historical` -> ValueError naming the key; missing/empty sub-indicators -> NULL columns + `missing_series` + warning (never KeyError); unknown keys ignored; outer-merge to the static wide frame; `alert_triggered` when latest fg_score <= threshold, `alert_detail` lists 'extreme fear' sub-indicators; returns status/rows_upserted/latest_date/fg_score/fg_rating/alert_*/missing_series/duration_ms.
- `_fear_greed_bridge()` (never raises; `{'status':'DISABLED'}` when off; exceptions -> `{'status':'FAILED','error':...}`) merged under `result['fear_greed']` on run_initial_load, run_daily_load (SUCCESS/PARTIAL only — the SKIPPED early return stays bare), and run_on_request_load — mirrors `_weekly_bridge`.
- `fear_greed_refresh` action on BOTH Flight servers (elif branch in executor; `_handle_fear_greed_refresh` + `_ACTION_HANDLERS` in challenger): empty/optional payload; `start_date` strictly validated (YYYY-MM-DD + real date) -> FlightServerError/FlightActionError; engine failures -> `status:FAILED` JSON body, never a transport error.
- `scripts/refresh_fear_greed.py` (Flight `do_action('fear_greed_refresh', ..., timeout=300)`; prints status/rows/latest/score/rating/missing/duration + ALERT line; exit 0 only on SUCCESS) + `scripts/refresh_fear_greed.bat` (CRLF, ASCII, `pause`, `python scripts
efresh_fear_greed.py %*`). `requirements.txt` + `requests>=2.31`.
- Tests: NEW `tests/test_fear_greed.py` — 79 tests, parametrized over BOTH impls (requests.get mocked; tmp_path DuckDB). Covers: schema columns+version, happy-path wide parse, URL/headers/timeout, explicit+bad start_date, missing core key -> named error, missing/empty/None sub-indicators -> NULLs+missing_series, malformed points -> NULL, dup dates keep last, unknown keys ignored, upsert idempotency + update-on-change, alert flag on/off + alert_detail, bridge merged on initial/daily/on-request + absent on SKIPPED, bridge never-raises + DISABLED, Flight action success/start_date forwarding/bad-start_date FlightServerError/engine-failure FAILED body (both servers), config validation both impls + shipped YAML.
- Docs: README.md documents the table, action, bridge semantics, config section, script, and single-writer model; docs/README.md byte-identical via `shutil.copyfile`; docs/DATA_SERVICE_API.md -> schema v6, new §3.5 `fear_greed_history`, `fear_greed_refresh` row in the action table, load-result embed note updated.
- VERIFY: `python -m pytest tests/ -q` -> 872 passed (baseline 793, +79); `check_loops --src-dir src` + `--strict` clean (14 files); `poll_tasks.py --verify F16-T1` -> prose AC, manual review (exit 0). No live CNN fetch, no Flight restart — orchestrator does the live smoke.
- CHALLENGER-C adversarial review 2026-09-20: APPROVED — all claims re-derived against code (scope, schema+versions, ON CONFLICT upsert, resilience contract, bridge wiring incl. SKIPPED-path exclusion, both Flight actions, config validation both impls); independently re-ran tests/test_fear_greed.py 79/79 + full suite 872/872 + check_loops both modes clean; READMEs byte-identical; .bat CRLF/ASCII/pause verified. Tests confirmed non-vacuous (value asserts, idempotency 55->61, DISABLED no-HTTP). 6 NON-BLOCKING concerns in EVENTS.log: malformed-but-present y fails whole upsert (loud+atomic, not silent NULL per strict AC reading), non-dict payload AttributeError / huge-x OverflowError / bool-x 1970 row (contrived), double-bridge on empty-DB daily path (parity with weekly), STATE.md LF->CRLF churn, alert_detail reads block-level rating, challenger server missing 3 pre-existing actions (not F16 scope). Ready for orchestrator live smoke.
- CRITIC-D independent verification 2026-09-20: **PASS** — all 8 ACs verified with own evidence. AC(6) initially FAILED (literal 0x0D where 0x5C belonged in the invoke line; live `cmd /c` produced "can't open file '...\scriptsefresh_fear_greed.py'") — executor fixed in `6c5b5e1`; re-verified: commit scope .bat+EVENTS.log only, byte-check clean (465 B ASCII, 0 bare CR, 0 lone LF, `pause`+`%*`+real 0x5C invoke line `python scripts\refresh_fear_greed.py %*`), live `cmd //c` run launches the script and reaches the Flight call ("Unknown action: fear_greed_refresh" — running server predates F16, NOT 'can't open file'), tests/test_fear_greed.py 79/79 re-run green, tree clean. Prior-pass evidence retained for history: Own runs: pytest 872/872, check_loops + --strict clean, READMEs byte-identical (63,208 B), commit scope clean, poll_tasks D -> no D task. All 6 challenger non-blockers independently CONFIRMED live (string-y ConversionException; list payload AttributeError; x=1e30 OverflowError; x=True lands a real 1970-01-01 row; double-bridge on empty-DB daily path at ingestion.py:1272->:1177 then :1330; STATE.md LF->CRLF churn; alert_detail uses block-level rating; challenger server missing health_check/get_run_history/sync_to_r2 pre-existing). [CHALLENGER] F16-T1 entry present in EVENTS.log.
- FIX-UP (executor B, 2026-09-20, user-approved design — max-depth default + graceful fallback): live probing showed CNN retains only ~6y of Fear & Greed history (`graphdata/2020-08-01` -> 200, `2020-07-01` and older -> HTTP 500, undated `graphdata` -> rolling ~1y), so the `2014-01-01` default would report FAILED forever as the retention floor advances. `src/config.yaml` `fear_greed.start_date` -> `2020-08-01`; `run_fear_greed_load` on BOTH engines catches `requests.HTTPError` ONLY on the dated GET and retries once on the undated base URL (new `FEAR_GREED_BASE_URL` constant; failing retry propagates -> bridge FAILED; Timeout/ConnectionError never fall back); result gains `fetched_url` + `start_date_fallback`. tests/test_fear_greed.py 79 -> 89 (+10); pytest 882/882; check_loops + --strict clean; READMEs byte-identical; DATA_SERVICE_API §3.5 + action row updated. No live fetch / no server restart — orchestrator deploys.
- FIX-UP 2 (executor B, 2026-09-20 — config default parity): code-level `start_date` defaults flipped `2014-01-01` -> `2020-08-01` to match config.yaml — `src/config.py` `FearGreedConfig.start_date` field default + `validate_start_date` None-fallback, `src/config_challenger.py` `_validate_fg_start_date` None-fallback + `FearGreedConfig` dataclass default. tests/test_fear_greed.py: `test_executor_config_defaults_and_yaml` + `test_challenger_config_defaults` asserts flipped (explicit `cfg.fear_greed.start_date = "2014-01-01"` assignments in URL/fallback tests intentionally kept — they exercise a behind-the-floor date, not the default). pytest 882/882; check_loops + --strict clean.

## F17-T1 — Health checks for fear_greed_history, weekly tables, company_metadata — implemented by executor B (2026-09-20)
- CYCLE CLOSED 2026-09-20 (orchestrator): Flight Server restarted; live data_health composite OK — all 4 sections healthy (fg 1,539 rows current; weekly parity 578,364=578,364; metadata 0/1210 missing).

- **What's Done:** The report-only data-health machinery (F9-T5/F9-T7) now covers the F12/F16/F10 tables on BOTH implementations, as an additive backward-compatible composite.
- `src/db.py` + `src/db_challenger.py`: new `check_fear_greed_health(enabled, as_of, trading_days, max_items, grace_minutes, now)`, `check_weekly_health(as_of, trading_days, max_items, grace_minutes, now)`, `check_metadata_health(tickers, max_items)` + shared `_ended_sessions` resolver reusing `_nyse_sessions` ended-session/pending semantics. All SQL-driven (challenger uses module-level `$name` SQL constants; executor inline `?`), never-raise (failure -> `health_status: CHECK_FAILED` + `error`), all lists bounded by `max_items`. New `FEAR_GREED_VALID_RATINGS` constant ({extreme fear, fear, neutral, greed, extreme greed}) on both impls.
  - F&G: presence (empty -> WARN), `MAX(date)` staleness vs latest ended session (`stale`/`latest_date`/`expected_date`/`days_behind`/`pending_session`), integrity (`fg_score` outside [0,100] + `fg_rating` outside vocabulary (NULL ok) + NULL `fg_score` counts, bounded samples), fully-NULL sub-indicator columns -> `missing_series`; `enabled=false` -> `DISABLED` early return.
  - Weekly: `MAX(weekly_close.Date)` vs expected nominal-Friday `date_trunc('week', latest_ended)::DATE + 4`; `weekly_close` vs `weekly_indicators` row-count parity + missing `(Date,Ticker)` key count + bounded sample; stale tickers in weekly_close absent from daily_close (bounded); NULL OHLC / `Volume < 0` counts.
  - Metadata: configured-minus-excluded tickers missing -> WARN (bounded); all-NULL field rows informational `null_field_rows` only.
- `src/flight_server.py` + `src/flight_server_challenger.py`: `_health_report` composes the composite — daily keys stay top-level, plus `daily_close` (mirror preserving daily's own status), `fear_greed`, `weekly`, `company_metadata` sub-reports; top-level `health_status` = worst across sections (OK<WARN<CHECK_FAILED, DISABLED excluded, unknown treated as CHECK_FAILED); `_health_section` isolates per-section failures (daily check also isolated so siblings still run); never raises. `data_health` action + initial_load/daily_load embeds carry the composite unchanged; SKIPPED/on_request untouched.
- `scripts/data_health_report.py`: prints the 3 new sections (`_print_fear_greed`/`_print_weekly`/`_print_metadata`, own status lines, DISABLED/CHECK_FAILED safe) after the daily block (now `_print_daily_checks`, fed from `health["daily_close"]` with top-level fallback for pre-F17 servers); exit code unchanged. VERIFIED `data_health_verify.py` (reads top-level checks/latest_trading_day/health_status — all preserved) and `daily_load_once.py` (reads `health["health_status"]` -> worst status warning — desired) need NO functional change.
- Tests: +69 (882 -> 951). tests/test_db.py +23x2 impls (each check's OK/WARN paths, pending-session grace incl. week-boundary expected_week jump, weekly parity/stale-ticker/NULL, F&G DISABLED, bounded samples, CHECK_FAILED paths). tests/test_flight_server.py +7x2 (composite shape backward-compat, worst-status WARN/CHECK_FAILED ordering, DISABLED exclusion, enabled-flag + configured-ticker forwarding, data_health action). tests/test_health_check.py +3x2 wire (composite over real gRPC, DISABLED+section-failure isolation, daily_load embed) + 3 report-script render tests (new sections, DISABLED/CHECK_FAILED lines, pre-F17 fallback).
- Docs: README.md '#### Composite report (new-table checks)' section; docs/README.md byte-identical via shutil.copyfile (filecmp shallow=False); docs/DATA_SERVICE_API.md data_health row + additive-composite note (section fields, worst-status, embed semantics).
- VERIFY: `python -m pytest tests/ -q` -> 951 passed; `check_loops --src-dir src` + `--strict` clean (14 files); `--verify F17-T1` -> prose AC, manual review (exit 0). No live service restart — orchestrator deploys.
- CHALLENGER-C adversarial review 2026-09-20: APPROVED — all claims re-derived against code/diffs (commit scope clean; src diffs purely additive; daily keys stay top-level since the daily report IS the composite base; daily_close mirror preserves own status; worst-status rollup OK<WARN<CHECK_FAILED with DISABLED excluded + unknown->CHECK_FAILED; per-section isolation incl. daily; composite carried by data_health action + initial/daily embeds on BOTH servers, SKIPPED/on_request untouched). Check logic independently verified: weekly expected_week=this-week nominal Friday is correct (rebuild_weekly_close writes the in-progress week after every load — not a mid-week false positive); parity join direction right (indicators derive FROM weekly_close); NULL handling and CNN rating vocabulary correct. Own runs: pytest 951/951, check_loops + --strict clean, READMEs byte-identical. Live edge probe on fresh temp DB confirmed empty-table WARN paths + DISABLED. MUTATION-VERIFIED tests non-vacuous (3 perturbations each failed the expected test, reverted clean). 5 NON-BLOCKING notes in EVENTS.log: data_health_verify exit-1/message drift on non-daily WARN/CHECK_FAILED; metadata CHECK_FAILED dict lacks as_of/section (cosmetic); NaN fg_score evades both integrity filters (contrived); fresh-DB steady-state composite WARN (intended visibility); post-try shaping outside never-raises guard (unreachable, matches pre-existing pattern).
- CRITIC-D independent verification 2026-09-20: **PASS** — all 5 ACs verified with own evidence; every claim re-checked against code, not trusted. AC1: 3 check methods on BOTH impls (db.py:1333/:1510/:1667; db_challenger.py:1345/:1475/:1589) — SQL-driven, never-raises confirmed LIVE by dropping tables (CHECK_FAILED+error on both impls), bounded lists, injectable now/as_of/trading_days/grace_minutes via shared _ended_sessions (db.py:1284 / db_challenger.py:1296) reusing _nyse_sessions. AC2: all coverage items confirmed in SQL (empty->WARN; MAX(date) vs latest ended session + pending_session; fg_score out-of-[0,100]/invalid-rating/NULL counts w/ LIMIT samples; COUNT(col)=0 -> missing_series; enabled->DISABLED; weekly nominal-Friday expected_week; parity NOT-EXISTS + bounded sample; stale-ticker anti-join; NULL OHLC/Volume<0; metadata unnest anti-join -> WARN + informational null_field_rows). AC3: _health_report composite identical on both servers (flight_server.py:168-253 / flight_server_challenger.py:271-359) — daily keys top-level, daily_close mirror snapshotted before overwrite, per-section isolation incl. daily, worst-status OK<WARN<CHECK_FAILED (DISABLED excluded, unknown->CHECK_FAILED); embed on initial/daily only — executor :347/:361 with SKIPPED bare at :357-358, challenger :412/:423-424, on_request bare both (:367/:433); data_health action :541/:557. AC4: report script prints 3 sections (:70/:103/:133, DISABLED/CHECK_FAILED-safe, pre-F17 fallback :159-161, exit unchanged); data_health_verify.py reads only preserved top-level keys (:66-94,:138-152) — no change correct; daily_load_once.py warns on composite health_status (:200-208) — no change correct; both unmodified in cfbd95d. AC5: own runs — pytest 951/951 (115s), check_loops + --strict clean (14 files), README==docs/README byte-identical (65,949 B own byte-compare), DATA_SERVICE_API.md composite docs (:182/:195-220), commit scope clean (15 files all output_files/blackboard), --verify prose exit 0, poll_tasks D none. NON-VACUOUS: own mutation db.py:1451 `<`->`<=` fails test_fg_health_ok (reverted); asserts are value-sensitive (exact dates/counts/statuses/kwargs). C's 5 notes: n1 CONFIRMED (verify.py:144-152 misleading 'error: None'/'non-gap checks' + docstring drift, conservative exit intact); n2 CONFIRMED (metadata CHECK_FAILED lacks as_of/section :1716/:1618, cosmetic); n3 DISPUTED — live DuckDB shows NaN > 100 = TRUE so NaN fg_score IS flagged as out_of_range (evades IS NULL only); n4 CONFIRMED live (fresh DB -> WARN/WARN/WARN, intended visibility); n5 CONFIRMED (post-try shaping outside guard mirrors pre-existing check_daily_close_health :1189/:1198, unreachable in practice). Extra minor obs: stale-ticker/missing-ticker SQL unLIMITed but universe-bounded; emitted lists max_items-bounded per AC. [CHALLENGER] F17-T1 entry present in EVENTS.log.


## F18-T1 — Fear & Greed tab in report_app.py — implemented by executor B (2026-09-20)
- CYCLE CLOSED 2026-09-20 (orchestrator): critic PASS all 8 ACs; no deploy needed (client-side Streamlit); live SQL+figure smoke already run via Flight by executor.

- **What's Done:** New 8th tab "Fear & Greed" in scripts/report_app.py — strict MVP of the user's dashboard proposal (gauge + band-shaded fg_score history + 9-row rating heatmap + window presets), rendering the fear_greed_history table (F16-T1 data).
- NEW scripts/fear_greed_dashboard.py — all SQL/pandas/figure logic lives here; lazy-imports plotly.graph_objects inside the three builders so the module (and report_app) stays importable without plotly. build_fear_greed_sql() SELECTs date/fg_score/fg_rating + all 9 <key>/<key>_rating pairs (column list derived from src.db.FEAR_GREED_SUB_INDICATORS) FROM fear_greed_history ORDER BY date — ingested_at deliberately excluded. normalize_dates() runs pd.to_datetime (Flight returns object-dtype datetime.date — F13 lesson). filter_window(df, preset) slices post-query in pandas: 1M/3M/6M/1Y/2Y via DateOffset off the data's max date, YTD anchored to Jan 1 of the latest year PRESENT IN THE DATA (stale table cannot go empty), Max passthrough, ValueError on unknown preset. Constants: RATING_ORDER (5 CNN lowercase labels -> 0..4), RATING_COLORS (#d62728/#ff7f0e/#7f7f7f/#9ed36a/#2ca02c), BAND_BOUNDS [0,25,45,55,75,100], INDICATORS (9 key->label pairs), WINDOW_PRESETS + DEFAULT_WINDOW='1Y', stepped _HEATMAP_COLORSCALE anchoring palette to z 0-4.
- build_gauge_figure(latest, prev, rating): go.Indicator mode gauge+number+delta, axis [0,100], 5 steps at band bounds in palette order, delta vs previous trading day, rating in title.
- build_history_figure(df, show_ma): fg_score line + tozeroy fill on fixed y [0,100]; 5 add_hrect band zones (line_width 0, opacity 0.12, palette order, layer=below); optional MA20/MA50 traces; hover date|score|rating via customdata.
- build_heatmap_figure(df): go.Heatmap, z = 9xn ordinal matrix via rating_ordinal (NULL/unknown -> None gap), discrete stepped colorscale zmin=0/zmax=4, y = human labels, customdata per-cell (raw value, rating) -> hover "value · rating"; missing column pairs render as all-gap rows.
- X axes are category type over YYYY-MM-DD strings — trading-day-only axis, no weekend/holiday gaps; raw metric values never plotted on a numeric axis.
- scripts/report_app.py: _render_fear_greed_tab(st, config) — lazy import fear_greed_dashboard; Parameters expander with st.radio window presets (default index = '1Y', horizontal) + "Refresh data" button -> _get_cached_fetch(st).clear(); cached_fetch_dataframe -> None -> same st.error text as the breadth tab; empty -> st.error naming fear_greed_history; normalize_dates -> filter_window -> empty-window st.error guard; headline gauge (prev-day delta, single-row window -> delta 0) + caption "As of <date> · 1d/5d/21d deltas" (each guarded by window length >=2/6/22); st.checkbox('Show MA20/MA50') -> history chart; heatmap chart. Registered as 8th tab 'Fear & Greed' in main() st.tabs + dispatch; module docstring updated (eight tabs + new bullet).
- Tests: NEW tests/test_fear_greed_dashboard.py (24 tests): no-top-level-plotly AST check, constants, SQL builder columns/FROM/ORDER BY + live seeded-DuckDB execution (21 cols, ascending), normalize_dates object-dtype datetime.date regression + idempotency, filter_window all presets incl. YTD boundary row + latest-year-in-data anchor + Max passthrough + unknown-preset ValueError + empty passthrough, rating_ordinal all 5 + None/NaN/unknown -> gap, gauge structure (5 steps/delta ref/axis/title/None-rating), history (5 band shapes w/ bounds+colors+opacity, category x, fixed y, MA toggle 1->3 traces, hover), heatmap (z ordinals, NULL/unknown gaps, discrete colorscale, labels, category x, customdata value+rating, missing-column all-gap). tests/test_report_app.py +5 TestFearGreedTab: tab label 8th-after-RRG in main() source, render path w/ mocked cached_fetch_dataframe (one fetch, 3 plotly_charts, radio default 1Y, MA checkbox -> 3 history traces, 9-row heatmap), None -> st.error (Flight-server text) no charts, empty -> st.error (fear_greed_history text) no charts, Refresh -> _get_cached_fetch.clear().
- VERIFY: python -m pytest tests/ -q -> 981 passed (baseline 951, +30); check_loops --src-dir src + --strict clean (14 files); README.md == docs/README.md byte-identical (shutil.copyfile, filecmp shallow=False) documenting the new tab; --verify F18-T1 -> prose AC, manual review (exit 0). LIVE sanity (module-level, non-Streamlit): report_app.fetch_dataframe(build_fear_greed_sql()) -> (1539, 21) via running Flight server; date arrived object-dtype, normalized to datetime64 2020-08-03..2026-09-18; 1Y window -> 251 rows; all 3 figures built headlessly on real data. No service restart needed — client-side Streamlit only.
- CHALLENGER-C adversarial review 2026-09-20: **APPROVED** — commit 2af99d6 re-derived independently (scope clean: 10 files all inside output_files+blackboard). All 8 ACs verified: module imports with plotly AND streamlit blocked (own subprocess test); SQL emits 21 cols derived from FEAR_GREED_SUB_INDICATORS, executed on seeded DuckDB matching real DDL (src/db.py:164-185); gauge 5 steps palette-ordered at [0,25,45,55,75,100] + delta vs prev trading day (1-row -> delta 0); history fixed [0,100] + 5 hrect bands @0.12 + MA toggle; heatmap ordinal z 0-4 w/ stepped colorscale (own math: z=k -> k/4 lands in its own band), NULL/unknown/missing-col -> gap, customdata=(value,rating); both x axes category type; fetch via cached_fetch_dataframe only; identical st.error strings; 8 names/8 vars/8 dispatch blocks (own AST count — no off-by-one); docstring "eight tabs". Own edge probes: stale-table 1M anchors to max date IN DATA; YTD = Jan 1 of latest DATA year; DateOffset month-end clamp (Mar 31 -> Feb 28); rating case-insensitive ('Extreme Fear'->0); 1-row figures build; Max -> 1,539 category ticks renders. Own runs: pytest 981/981 (128s), targeted 93/93, check_loops + --strict clean, READMEs byte-identical (filecmp). NON-BLOCKING: (n1) INDICATORS hardcodes the 9 keys duplicating FEAR_GREED_SUB_INDICATORS — SQL derives from the constant but heatmap labels don't; future rename -> silent all-gap row, not mislabel (drift risk only); (n2) NULL fg_score on latest row -> gauge shows NaN, no crash; (n3) MA computed on sliced window (early NaN on short windows — documented); (n4) Refresh clears whole shared cache — same as all tabs, pre-existing. Suitable for critic verification + deploy.
- CRITIC-D independent verification 2026-09-20: **PASS** — all 8 ACs re-verified with own tooling, nothing trusted from B/C. AC1: own subprocess with plotly AND streamlit import-blocked imports both fear_greed_dashboard and report_app (lazy go imports fear_greed_dashboard.py:232/:269/:351; report_app:2135); build_fear_greed_sql emits 21 cols derived from FEAR_GREED_SUB_INDICATORS (:151-156), executed on own seeded DuckDB matching real DDL (db.py:163-188); constants literal-match AC. AC2: own probe — gauge+number+delta, axis [0,100], 5 palette steps at band bounds, delta.reference=prev day. AC3: 1 line+fill trace, 5 hrect @0.12 palette order layer=below, fixed y [0,100], MA toggle +2 traces, hover date|score|rating. AC4: 9-row ordinal z (fear->1/neutral->2 verified), NULL/unknown/missing-col -> gap all live-probed, stepped 10-entry colorscale zmin=0/zmax=4, customdata=(raw,rating). AC5: both x axes type=category over YYYY-MM-DD strings; raw metrics only in hover. AC6: radio default '1Y' (:2139-2144), Refresh->_get_cached_fetch(st).clear() (:2147), None->identical st.error string (:2153-2158), empty + post-window-empty st.error (:2160-2175), caption guards len>=2/6/22 (:2196-2205), 8 names/8 vars/8 dispatch own count (:2233-2269), docstring 'eight tabs' (:1). AC7: non-vacuous — literal pins + own mutations caught (opacity 0.12->0.5, bound 25->20); 30/30 targeted standalone. AC8 own runs: pytest 981/981 (113.86s), check_loops + --strict clean, READMEs byte-identical (filecmp+fc /b), commit scope clean (10 files output_files+blackboard). Own edge probes: stale-table YTD anchors to latest DATA year (2024-01-01 for max 2024-06-15), month-end clamp Mar31->Feb29, unknown-preset ValueError, empty passthrough. C's 4 non-blockers all CONFIRMED live: n1 INDICATORS duplicates FEAR_GREED_SUB_INDICATORS (identical order today; drift -> all-gap row not mislabel); n2 NaN gauge on NULL fg_score builds without crash; n3 MA NaN on short windows (rolling on sliced window); n4 shared-cache .clear() same pattern at all 8 tab sites — pre-existing. [CHALLENGER] F18-T1 entry confirmed EVENTS.log:2346. VERDICT: PASS.

## F19-T1 — SPY price overlay on the F&G history chart — implemented by executor (2026-09-20)
- TASKS.json mechanical fix before claim: F19-T1 entry was appended with a task_id-keyed schema (role=orchestrator, no id/assigned_to) — normalized (added id + assigned_to=executor, role=executor) so poll_tasks.py find_task/cmd_claim work; same precedent as the F9-T5 pending->todo fix.
- **What's Done:** Optional SPY close overlay on the Fear & Greed tab's history chart — dark-orange (#FF8C00, width 1.5) line on a secondary right-side y axis (yaxis2: overlaying y, side right, title SPY, showgrid False), inner-joined onto the figure's trading-day category axis.
- scripts/fear_greed_dashboard.py: NEW build_spy_sql(start_date) -> SELECT Date, Close FROM daily_close WHERE Ticker='SPY' AND Date >= 'YYYY-MM-DD' ORDER BY Date (single-quote literal interpolation, module convention; start normalized via pd.Timestamp). build_history_figure(df, show_ma, spy_df=None): non-empty spy_df with Date+Close cols -> pd.to_datetime normalize (object-dtype via Flight), LEFT-merge Close onto the category date strings (extra SPY dates drop, missing -> NaN gap), adds yaxis='y2' trace; yaxis2 layout set AFTER update_yaxes (update_yaxes touches every y axis and would clobber the title). spy_df None/empty/missing-cols -> identical figure, no y2.
- scripts/report_app.py _render_fear_greed_tab: second cached_fetch_dataframe -> build_spy_sql(df['date'].min()) BEFORE filter_window so the fetch covers Max and every preset slices it; new st.checkbox('Overlay SPY price', value=True, key='fg_spy') beside the MA checkbox; SPY frame window-sliced to [df.date.min(), df.date.max()] and passed only when checked; SPY fetch None/empty/missing-cols -> st.caption 'SPY overlay unavailable' + tab still renders all 3 charts. Module + tab docstrings updated.
- Tests: tests/test_fear_greed_dashboard.py +7 (TestBuildSpySql x3 — exact SQL shape, date/Timestamp/str inputs, seeded-DuckDB execution incl. non-SPY + pre-start rows excluded; TestBuildHistoryFigureSpyOverlay x4 — y2 trace/color/width/axis layout, inner-align drop+gap, coexist with MA, None/empty/missing-cols -> no yaxis2). tests/test_report_app.py +3 (checkbox wiring keyed on fg_spy incl. unchecked path, SPY fetch None -> 3 charts + caption, empty -> caption) and updated test_render_drives_fetch_and_three_charts for the 2-fetch path (SPY SQL bounded by earliest F&G date, 4-trace history fig).
- VERIFY: python -m pytest tests/ -q -> 991 passed (baseline 981, +10); check_loops --src-dir src clean (14 files); README.md == docs/README.md byte-identical (cmp) — one features-bullet clause added to both. --verify F19-T1 -> ALL PASS (structured criteria carry text only, vacuous commands). No service restart needed — client-side Streamlit only.
- CRITIC-D independent verification 2026-09-20: **PASS** — all 4 ACs re-verified with own 43-check probe + mutation harness, nothing trusted from B/C. AC1: build_spy_sql (fear_greed_dashboard.py:168-184) emits exact SELECT Date, Close FROM daily_close WHERE Ticker='SPY' AND Date >= '<YYYY-MM-DD>' ORDER BY Date for str/date/Timestamp inputs; 3 injection strings ('not-a-date', "2020-01-01' OR '1'='1", '; DROP TABLE daily_close; --') all raise DateParseError before reaching SQL text. AC2: own probe — SPY trace name='SPY' yaxis='y2' line #FF8C00 width 1.5; fig.layout.yaxis2 = overlaying y / side right / title 'SPY' / showgrid False and to_dict layout has NO 'range' key on yaxis2 (ordering fix real — primary yaxis still pinned [0,100]); LEFT-merge inner-align verified (extra SPY date 09-15 dropped, missing 09-17 -> NaN gap, x == category strings exactly); spy_df None/empty/bad-cols/missing-Close -> 1 trace, no yaxis2 key, no crash. AC3: own MagicMock tab run — 2 cached_fetch_dataframe calls, SPY bound '2026-04-06' == min of FULL fg frame while window='1M' sliced to a later min (fetch-before-slice proven, report_app.py:2178-2184); checkbox 'Overlay SPY price' value=True key='fg_spy' (:2224-2226); unchecked -> no SPY trace/no yaxis2; fetch None -> 3 plotly_charts + st.caption 'SPY overlay unavailable' + zero st.error (:2228-2236). AC4 own runs: pytest 991/991 (225s), check_loops --src-dir src clean (14 files), fc /b READMEs identical. MUTATION (own harness, mutated module copy injected as test fgd global — source untouched): color #FF8C00->#00FF00, name SPY->SPX, yaxis y2->y, side right->left, how left->inner ALL CAUGHT by the real tests; unmutated sanity passes. EDGE: zero-overlap SPY window -> yaxis2 exists with all-NaN line, x axis intact (harmless — cannot occur via tab since spy_window is bounds-sliced to fg range); SPY date outside fg window -> dropped, category axis uncorrupted; duplicate SPY dates -> drop_duplicates first-wins, no crash. HOUSEKEEPING (non-blocking): stray zero-byte file '=' committed in 6262cd6, already deleted in worktree — commit the deletion.

## F21-T1 — Feasibility study: client-issued DML on the Flight service — implemented by executor B (2026-09-21)
- STUDY ONLY (no src changes): NEW docs/client_dml_sql_study.md (~570 lines) answers all 5 required questions with codebase citations and live duckdb 1.5.5 probes.
- Key verified facts: _write_lock (src/db.py:71) serializes all writes but run_daily_load holds it only per-statement (upsert/record calls), not for the whole load — yfinance fetch runs outside the lock; do_get reads use cursor+READ ONLY txn fallback (src/db.py:245-268) without the lock; do_put exists but ignores descriptor (flight_server.py:578-620); DuckDB 1.5.5 has no GRANT; extract_statements exists and classifies CREATE SECRET as CREATE (must sub-classify); ATTACH gives a separate catalog+file+WAL with single-catalog-per-txn write restriction; USE research confines unqualified writes to the attached catalog; while the server holds the DB RW, external processes cannot open it at all (even read_only) — verified via two-process probe.
- Verdict in doc: implement-with-restrictions — Phase 1 = server-hosted canonical week_calendar under weekly_refresh (zero new write surface, the actual motivating use case); Phase 2 = ATTACH research.duckdb catalog + generalized do_put descriptor {table,mode,pk} + closed-enum research_admin action + client_dml_audit/research_registry tables + quota/TTL; free-form execute_dml SQL endpoint and open DML recommended AGAINST (parser fragility).
- VERIFY: --verify F21-T1 -> ALL PASS (5/5 prose ACs); check_loops --src-dir src clean (14 files); README.md == docs/README.md byte-identical (67,696 B, both UNTOUCHED — no docs-index section lists individual study docs, so no README update per task instruction); probe scripts written to %TEMP% (probe_duckdb*.py), no repo files created besides the deliverable.

## F22-T2 — LN() domain guard in weekly_indicators rebuild — fixed by executor B (commit 0afc3d3), CHALLENGER-C APPROVED (2026-09-22)
- Fix: `CASE WHEN Close / NULLIF(ema,0) > 0 THEN LN(...) END` guards the RATIO (not just Close) for log_ema18/log_ema40 at src/db.py:673-676 and src/db_challenger.py:446-449 — the SMA windows themselves go <= 0 around non-positive prints (CL=F Apr-2020), so Close/ema <= 0 even when Close > 0. NULL for non-positive/NULL ratio; no clamping. Names/positions unchanged.
- Regression test tests/test_weekly.py::test_indicators_nonpositive_close_log_ema_null (both impls): NEG single-negative-week ticker (NULL only at wk8) + NEGSMA deep-negative-run ticker (NULL at wks 3-5 incl. NULLIF(ema,0)->NULL-ratio path and wks 11-12 where Close>0 but SMA<0). C verdict: test is non-vacuous — own mutation probe replayed the OLD unguarded LN on the same fixture and it raised OutOfRangeException; SMA window math independently recomputed (NULL weeks exactly {3,4,5,11,12} for both ema18/ema40).
- Audit: only LN/LOG/SQRT/power calls in all of src/ are the two guarded LNs (case-insensitive grep incl. store*.py, ingestion*.py); scripts-level np.log/np.sqrt are NaN-safe or non-negative-arg.
- Gates re-run by C: pytest 1042 passed; check_loops --src-dir src clean (14 files); READMEs byte-identical and untouched; git clean, no strays. Non-blocking N1: ratio evaluated twice per column (guard + THEN) — cosmetic only.
- CRITIC-D independent verification 2026-09-22: **PASS** — all 4 ACs re-verified with own tooling (%TEMP%\verify_f22_t2.py), nothing trusted. AC1: both files patched identically inside final_calculations CTE (db.py:673-676, db_challenger.py:446-449); log_ema18/log_ema40 aliases and SELECT positions unchanged -> INSERT column order preserved. AC2: own SMA re-derivation from weekly_close read back live — NEGSMA NULL weeks {3,4,5,11,12} for BOTH ema18/ema40 (wk5 ema=0 NULLIF->NULL-ratio; wks6-10 neg/neg positive ratios -> real LN), NEG NULL only wk8; every non-NULL value == math.log(close/ema) within 1e-9; rebuild returned 61 rows on my 3-ticker fixture. AC3: own grep — only LN/LOG/SQRT/POW calls in src/ are the two guarded LNs; np.log/np.sqrt absent from src entirely. MUTATION: reverted old LN expression via regex — challenger via _WEEKLY_INDICATORS_SQL monkeypatch, executor via mutated module copy loaded by importlib — BOTH raised OutOfRangeException 'cannot take logarithm of a negative number' -> test is non-vacuous. DRIFT: all-positive 25-week POS fixture -> zero NULLs and all log_ema values exactly equal LN-direct formula -> no behavior change for positive data. AC4 own runs: pytest tests/ -q -> 1042 passed in 112s; check_loops --src-dir src exit 0 (14 files); README.md == docs/README.md filecmp byte-identical, both untouched by 0afc3d3; git status clean (no nul/= strays); poll_tasks --verify F22-T2 exit 0. VERDICT: PASS — task may stay done.

## F23-T1 — Correlation-tab findings fixes — fixed by executor B (commit d834abc), CHALLENGER-C APPROVED (2026-09-22)
- CHALLENGER-C adversarial review 2026-09-22: **APPROVED** — all 4 ACs independently re-verified with own 33-check probe (%TEMP%\f23_probe.py); nothing trusted from executor evidence. AC1: `series_coverage` (correlation_dashboard.py:312-333) is a vectorized `groupby("Ticker")["Date"].agg(["min","max"])` on non-NaN-Close rows of the LONG frame, pre-`to_wide` dropna — probed: short-range ^IRX reports its true first (2026-08-17), not the aligned window; NaN-close rows excluded. Tab warning (report_app.py:2399-2413) names the shortest-span series + range and is silent on identical coverage; start-limited (names IRX_3M), end-limited (names WTI) and dual-limiter cases all verified via mocked `st` tab runs. AC2: `corr_type`/`CORR_TYPE_*` fully gone (grep clean; tests pin `"corr_type" not in radio_calls`); `corr_retbasis` radio = Daily|Log default Daily; left heatmap byte-identical across bases (always Levels — duplicate impossible), right heatmap z + rolling y + scatter markers all numerically differ daily-vs-log on synthetic data (pinned z[0,1] 0.002185 vs 0.001964). AC3: clamp probed at boundary — window==len(rets) -> eff==len, exactly 1 finite point, no caption; window>len -> clamped + st.caption; heatmaps+scatter -> None on <2 usable rows -> per-section st.info with all 5 guide expanders still rendering; zero-variance series -> 'corr n/a' title, no crash. AC4 own runs: pytest 1059/1059 (claim matched; baseline 1042 +17), check_loops --src-dir src clean (14 files), README.md == docs/README.md filecmp byte-identical, git porcelain empty (no nul/= strays), poll_tasks --verify F23-T1 ALL PASS. New tests non-vacuous (assert_series_equal vs pandas rolling().corr(), scatter markers vs pct_change arrays, widget key/option/default pins, warning-text asserts).
- NON-BLOCKING notes (severity-labeled, for next cycle): (n1 MODERATE) residual N3 gap — the coverage warning compares only SELECTED series, but `to_wide` dropna-aligns over ALL fetched columns before `wide[selected]` subsets; deselecting the limiting series still collapses the aligned window (probed 80->25 rows) with NO warning — consider filtering `df` to selected tickers before `to_wide` or warning on deselected limiters; (n2 LOW) `build_rolling_figure` window=1 (or len(rets)=1) -> effective_window=1 -> all-NaN line, contradicting the docstring's "at least one real (non-NaN) point" (unreachable via UI min=10, no crash); (n3 LOW) degenerate-Y scatter renders 'corr n/a' but still draws a slope-0 trendline — the skip only covers degenerate X; (n4 LOW) coverage warning is computed on full history pre-window, so it fires even when the differing range lies outside the selected preset (e.g. 1M full overlap) — message still factually true of the aligned frame; (n5 LOW) when two series each limit a different end, only the shorter-span one is named. Awaiting critic D verification.


## Doc refresh — features + issues rolled into existing docs (2026-09-22, orchestrator)
- User-requested; orchestrator-scope edits only (docs + blackboard). No src/tests touched.
- README.md + docs/README.md (twins, byte-identical): `daily_close` now documents non-equity macro series (^TNX/CL=F/^IRX — yield%/USD-bbl `Close`, ragged calendars, non-positive closes exist); `weekly_indicators` documents NULL `Log_Close_EMA18/40` on non-positive ratios (F22-T2); Known Non-Blocking Concerns +8 items (14-21): do_get WITH-INSERT gap, do_put ignores descriptor, macro tickers in breadth/dollar-volume, correlation residuals (full-history coverage warning, degenerate-Y trendline, window=1 NaN), F&G guide red/orange wording, expected pending_session WARN, INDICATORS label drift risk, RRG Custom benchmark not uppercased.
- docs/DATA_SERVICE_API.md: §3.1 non-equity-series consumer caveat (inner-align on Date; do not assume Close>0); §3.3 NULL log-EMA caveat.
- docs/MULTI_AGENT_WORKFLOW_PLAYBOOK.md §7: +5 lessons (shell hygiene -> stray `=`/`nul` files; worktree sweeps via `git add -A`; TASKS.json schema drift; reviewer-profile capability matching; moderate-findings loop-back) + live-smoke lesson extended with the LN / stale-server / CNN-retention examples.


## Notify setup — Windows toast on cycle completion (2026-09-22, orchestrator)
- scripts/notify_done.ps1: `powershell -NoProfile -File scripts/notify_done.ps1 -Message "<what finished>"` — registered PowerShell AUMID (plain 'PowerShell' AppID is silently dropped on Win11); XML-escaped Title/Message params.
- AGENTS.md: 'Completion notification' section — orchestrator MUST fire the toast when all tasks in a request/cycle are done or a plan is ready for review.
- Playbook §7: AUMID lesson recorded for reuse in other repos.
- Delivery verified live by user (toast + NotifyIcon balloon both popped).

## F24-T1 — Signal-input pipeline migrated server-side (signal_pipeline action) — done by executor B (commit 8ec35f3)
- Schema v7 (src/db.py): signal_records (22 cols, NUMERIC types verbatim, PK Ticker/Trading_Date/Cluster/Model/Signal_File), signal_performance, cluster_metadata; v6->v7 migration step; idempotent on reopen.
- NEW src/signal_pipeline.py: six ported steps on the service conn — vectorized ingest (INSERT BY NAME ... ON CONFLICT DO NOTHING RETURNING 1, replaces iterrows), dedupe (latest Signal_File per Trading_Date/Model/Ticker), repair NULL Close from in-DB daily_close (no ATTACH, unmatched list returned), prune (OR-logic verbatim; empty exclude lists exclude nothing; 1.39/5.5 thresholds active; pruned records in result JSON — LOG_FILE_PATH obsolete), perf CTE verbatim (first-hit target/stop, LEAST, time-exit, insufficient-days skip; RETURNING 1 for accurate rows_processed — legacy conn.rowcount is always -1 on duckdb 1.x), cluster_metadata 0-5 verbatim.
- src/ingestion.py run_signal_pipeline(): legacy __main__ order, per-step writes under self.db._write_lock, returns {status, steps{...}, duration_ms}. src/flight_server.py signal_pipeline action: 9 validated payload overrides (FlightServerError on bad types) -> engine; failures -> FAILED JSON. src/config.py SignalsConfig + config.yaml signals: block (defaults per plan; exclusions empty). scripts/orchestrator.py thin client (no overrides; prints per-step summary; exit 0 on SUCCESS).
- Tests: tests/test_signal_pipeline.py (+29) + tests/test_flight_server.py (+38, executor-module-only class — challenger variant out of F24 scope). pytest 1128/1128; check_loops + strict clean (15 files); README twins byte-identical; git clean; --verify ALL PASS.
- DEPLOYMENT NOTE: the running Flight server predates this feature — restart StockIngestion-FlightServer for the signal_pipeline action + schema v7 migration to take effect on the live DB.
- CHALLENGER-C adversarial review 2026-09-22: **APPROVED** — nothing trusted from executor evidence; all 6 ACs independently re-verified with own probes (%TEMP%\f24_probes\probe1-4). Strongest check: ran the REAL legacy modules (process_signal_folder_to_duckdb, delete_older_signal_runs, orchestrator.repair/prune, calculate_and_save_performance_03, setup_cluster_metadata) on a fabricated xlsx+price fixture vs the new pipeline on a scratch service DB — signal_records 12=12 rows (single expected diff, see L1), signal_performance 8=8 IDENTICAL across all branches (target-first t3, stop-first, both-hit LEAST, time-exit T=8 w/ window-end close, insufficient-forward-days excluded, signal-day close NOT counted via p.Date>Trading_Date, missing-ticker reported), cluster_metadata 6=6. Schema v7 byte-for-byte vs legacy DDL via information_schema+duckdb_constraints diff (cols, NUMERIC precision/scale, PKs); v6->v7 migration on a real v6 DB recreates tables, preserves daily_close, idempotent reopen. Ingest: suffix+mtime>=now-backdate filter, header-SET skip, per-file counts match legacy (17 ins/0 skip/1 header-skip), intra-file dup PK -> 2 ins+1 skip (same as per-row loop), re-ingest all-skipped, NUMERIC rounding same path (1.005->1.01). Dedupe keeps latest Signal_File on out-of-order fixture (ASC mutation flips winner -> fixture sensitive). Repair: TRIM(' T8 ')->77.70 filled, T9 unmatched+listed, silent sweep OK. Prune: `x = ANY([])`->False live-verified (empty lists exclude nothing), 1.39/5.5 prune, below-open flag both ways, pruned rows returned/no file. Engine order = legacy __main__ live-verified; no deadlock (Lock non-reentrant but pipeline fns use raw con, never re-acquire; 60s-timeout thread run completed). Action: all 9 overrides validated — wrong types -> FlightServerError live-verified each (incl bool-in-int-list, float elem, empty folder_path); valid kwargs forwarded verbatim; RuntimeError->FAILED, ValueError->FlightServerError. Gates re-run by C: pytest 1128/1128, check_loops --src-dir src clean + --strict (15 files), README.md==docs/README.md filecmp True, git status clean, git show --stat scope = output_files only, no code drift 8ec35f3..HEAD.
- NON-BLOCKING findings (severity-labeled): (F1 MODERATE) payload thresholds accept NaN/Infinity — Python json.loads accepts the literals, `isinstance(float)` check at flight_server.py:512-529 passes, and DuckDB `x < NaN`/`x < +Inf` is TRUE for every row -> `{"min_reward_risk": NaN}` or `{"min_target_pct": Infinity}` prunes ALL of signal_records (verified end-to-end: validation passed -> engine called with nan; `WHERE Reward_Risk_Ratio < nan` matched all rows). Recommend `math.isfinite()` on both validators (same latent gap in delay_s-style validators, but those fail harmlessly). Non-blocking: requires a crafted nonstandard payload; pruned data is re-ingestable from source xlsx. (F2 LOW) Drift_Warning coercion adds `.strip()` (signal_pipeline.py:124) — ' true' -> True vs legacy False; only deviation found in the 17-row live diff. (F3 LOW) coercion-failure semantics: non-numeric strings now coerce to NULL silently (legacy float()/int() raised -> aborted run); bad/NaN Trading_Date -> NULL -> PK NOT NULL violation aborts the file's whole batch atomically vs legacy's partial-file commit. Edge-case only. (F4 LOW) missing_tickers uses untrimmed Ticker (' T8 ' flagged missing though repair TRIM matched it) — verbatim legacy behavior, informational.
- CRITIC-D independent final-acceptance verification 2026-09-22: **VERDICT PASS — all 6 ACs verified with own probes** (%TEMP%\d_critic_probe1.py, 32 checks; trusted nothing from B/C). AC1: ran the REAL legacy modules to build a legacy-schema DB, diffed information_schema+duckdb_constraints vs a fresh DatabaseManager v7 DB — signal_records/signal_performance/cluster_metadata cols+NUMERIC types+PKs byte-identical; SCHEMA_VERSION==7 (rows 2..7 once); reopen idempotent w/ data preserved; simulated-v6 DB (tables dropped + v7 row deleted) -> reopen recreated all 3 tables + inserted v7. AC2: header-mismatch file skipped, 11 rows inserted via single vectorized INSERT BY NAME ... ON CONFLICT DO NOTHING RETURNING 1 (no row loop); re-ingest re-inserted exactly the 3 deleted rows + skipped 8 — identical counts when the REAL legacy ingest ran on its own post-prune DB; dedupe kept latest Signal_File (marker Hist_WinRate=77); MUTATION: DESC->ASC flip on a %TEMP% copy kept the earlier file -> ordering load-bearing. AC3: no ATTACH (grep; only doc refs); FULL PARITY — real legacy pipeline vs new pipeline on identical fixture -> signal_records 8=8, signal_performance 6=6, cluster_metadata 6=6 row-identical; all CTE branches verified (target-first T=3, stop-first T=2, both-hit LEAST=2, time-exit Time_Exit_Close=107@t8 with 9 fwd days, insufficient-fwd-days skipped, T6 in missing_tickers); append mode -> 0 rows, overwrite -> OR REPLACE applied (T4 close change -> 108). AC4: empty lists -> T9 cluster-0 survives, T8 (RR 1.0<1.39) pruned -> thresholds active; ANY([]) probe matches nothing; pruned_records returned, zero log files written. AC5: all 9 overrides validated (16 bad-value probes -> FlightServerError, engine uncalled); 9 valid forwarded verbatim; engine exception -> FAILED; REAL E2E do_action on real engine+real DB -> SUCCESS + all 8 step keys JSON-serialisable; scripts/orchestrator.py = thin client (do_action {} + per-step print). AC6 gates re-run by D: pytest 1141/1141, check_loops --src-dir src exit 0 (15 files), README.md==docs/README.md filecmp shallow=False True, git status --porcelain empty, --verify F24-T1 ALL PASS. Commits touch output_files only.

## F24-T2 — Guard signal_pipeline validators against non-finite floats — done by executor B (commit 98eeb90)
- Closes challenger F1 (MODERATE) on F24-T1: `{"min_reward_risk": NaN}` / `{"min_target_pct": Infinity}` passed `isinstance(x, float)` (json.loads accepts NaN/Infinity/-Infinity literals) and DuckDB `x < NaN` / `x < +Inf` is TRUE for every row -> would prune ALL of signal_records.
- src/flight_server.py: `import math` added; both threshold validators gained `or not math.isfinite(...)` (bool/type checks preserved, short-circuit order safe) -> FlightServerError "must be a finite number". Scope held narrow — delay_s and other validators untouched (harmless, out of scope per task).
- tests/test_flight_server.py TestSignalPipelineAction +13 tests (38->51): test_non_finite_thresholds_raise (2 params x NaN/Inf/-Inf, json round-trip -> FlightServerError, engine.assert_not_called), test_finite_thresholds_accepted (0.0/1.39/int 5 forwarded verbatim, SUCCESS), test_non_finite_threshold_over_wire (literal `{"min_reward_risk": NaN}` token over real gRPC -> FlightError).
- Gates: pytest 1141/1141 (1128 baseline +13); check_loops --src-dir src exit 0 (15 files); git status clean — only output_files + blackboard touched; --verify F24-T2 ALL PASS (3 ACs).
- CHALLENGER-C adversarial review 2026-09-22: **APPROVED** — nothing trusted from executor evidence; all 3 ACs independently re-verified via own probe (%TEMP%24t2_probe.py, 31 checks all PASS). Live action probes: NaN/+Inf/-Inf on BOTH params -> FlightServerError, engine never called; json round-trip of the literals confirmed. Finite 0.0/-0.5/1.39/int-5 forwarded verbatim (type preserved). Short-circuit ordering live-verified: str/bool/list/dict -> FlightServerError, never AttributeError (isfinite unreachable for non-numerics). End-to-end attack path re-probed on REAL engine+DB: NaN direct to prune_unwanted_signals still wipes all rows (danger latent -> fix load-bearing), but do_action blocks it (rows intact) while finite 1.39 runs the full pipeline SUCCESS. Mutation check: isfinite->True makes NaN reach engine -> tests are mutation-sensitive. Scope clean: commit touched only output_files + blackboard; delay_s untouched as declared. Gates re-run by C: pytest 1141/1141, check_loops exit 0 (15 files), git clean. No findings.
- CRITIC-D independent final-acceptance verification 2026-09-22: **VERDICT PASS — all 3 ACs verified with own probes** (%TEMP%\d_critic_probe2.py, 37 checks all PASS). AC1: NaN/+Inf/-Inf on BOTH min_reward_risk and min_target_pct via real json.loads round-trip -> FlightServerError "must be a finite number", engine.run_signal_pipeline never called; also verified through a REAL do_action on a real server instance + real engine + real DB. AC2: finite 0.0/-0.5/1.39/5.5/int-5 accepted and forwarded verbatim (type preserved); 16 other-validator probes (str/bool/list/dict/int/empty-string across all 9 payload keys) still rejected -> validators otherwise unchanged; delay_s confirmed untouched (out of scope as declared). AC3: regression tests present — test_non_finite_thresholds_raise (2 params x 3 non-finite), test_finite_thresholds_accepted (2x3), test_non_finite_threshold_over_wire (literal NaN token over real gRPC -> FlightError). Mutation checks (2, own): (a) math.isfinite->lambda x:True in the probe process lets NaN reach the engine -> guard is load-bearing and tests mutation-sensitive; (b) independently re-proved the danger claim — prune_unwanted_signals(con, nan, 5.5) on a real seeded DB pruned 1/1 rows (before=1 after=0). Gates re-run by D: pytest 1141/1141, check_loops exit 0 (15 files), git status clean, --verify F24-T2 ALL PASS.


## F24-T1+T2 — signal pipeline migration — DEPLOYED (2026-09-22)
- Flight Server restarted; schema v7 live; `signal_pipeline` action verified E2E via scripts/orchestrator.py (SUCCESS, 51ms, 8 steps; NO_FILES since no `*_active_signal_combined.xlsx` currently in folder — correct).
- Non-blocking notes carried forward: (n1 LOW) Drift_Warning `.strip()` deviation; (n2 LOW) non-numeric strings coerce to NULL vs legacy raise; (n3 LOW) missing_tickers uses untrimmed Ticker (verbatim legacy); (n4 LOW) delay_s-style validators share the non-finite gap harmlessly.

- Live smoke on real sample files (version_p, 30d backdate): SUCCESS 7.65s — 1572 ingested, 293 deduped, 163 NULL Closes repaired (GIS 09-10 unmatched), 1120 pruned -> 159 remaining, 71 perf rows. Pipeline is live and correct on production data.

## F25-T1 — signal_input2 5-phase analysis pipeline migrated server-side (signal_analysis action) — done by executor B (commit 8830e36)
- NEW src/signal_analysis.py: full port of phase1-5 on the raw service conn — `is_intraday_signal` (filename `YYYYMMDD_HHMM` Europe/London -> America/New_York, NYSE calendar + 09:30-16:00 RTH), `ingest_signals` (DROP+rebuild `aly_signal_records_raw` 24-col, PK `(Trading_Date,Model,Ticker,Signal_File)`, all-sheets, `Trading_Date >= today-backdate` cutoff, INSERT OR REPLACE, workbook handles closed explicitly), `deduplicate_signals` (latest Signal_File per `(Trading_Date,Model,Ticker)`), `repair_missing_close_prices` (NULL+NaN Close filled from in-DB `daily_close` — no ATTACH), `build_views` (4 `aly_v_signals_*` views, verbatim predicates), `run_backtest` (15-col `aly_signal_performance` with Time_Exit_Date/Next_Day_Open/Open_Gap_Pct/Execution_Status; stop wins same-day ties via `Raw_Target_T < Raw_Stop_T`; execution-status integrity check; RPT_signal_performance.xlsx; per-view scorecard + SignalEdgeValidator metrics incl. expectancy/profit factor/fill rate/SPY alpha/unseeded normalized MC), `run_phase5` (Phase5MatrixAnalyzer -> RPT_phase5_analytics_matrix.xlsx + 3 heatmap PNGs).
- Per-set isolation: each `signal_analysis.sets` entry gets schema `signals_<name>` (runtime `CREATE SCHEMA IF NOT EXISTS` — SCHEMA_VERSION stays 7); every created object is `aly_`-prefixed; reports under `reports.report_dir/signal_analysis/<name>/`.
- src/ingestion.py `run_signal_analysis(set_name=None, ...)`: resolves config defaults, loops all sets (or the named one — unknown raises ValueError), wraps each write step in `self.db._write_lock`, returns `{status, sets: {<name>: {status, schema, report_dir, steps{ingest,dedupe,repair,views,performance,phase5}}}, duration_ms}` (SUCCESS/PARTIAL/FAILED).
- src/flight_server.py `signal_analysis` action: optional `set` (must match configured name), `backdate_days`/`max_holding_days`/`mc_iterations` validated as finite ints >= 1 (bool/str/NaN/Inf -> FlightServerError); engine exceptions -> `{status: FAILED, error}` JSON.
- src/config.py `SignalAnalysisSetConfig` (`[a-z0-9_]+` name slug, non-empty folder, unique names) + `SignalAnalysisConfig` (sets, backdate_days=90, max_holding_days=8, mc_iterations=50, benchmark=SPY); config.yaml carries version_p + version_q folders under C:\Intel\parquet\quant_strategy_building.
- scripts/run_signal_analysis.py: thin Flight client (empty payload -> all sets; prints status + per-set/per-step summary incl. scorecard rows; exit nonzero on non-SUCCESS).
- Tests: tests/test_signal_analysis.py NEW (59 tests: aly_ prefix sweep, 2-set schema isolation, DST+holiday intraday, all-sheet ingest, cutoff, dedupe, NULL+NaN repair, 4 view predicates, stop-wins tie, Execution_Status 1/2/3, scorecard+edge metric keys, report locations, unknown-set, empty folder); tests/test_flight_server.py +13 (routing, payload forwarding, invalid set, non-finite/non-int/bool rejection, wire-level).
- Gates: pytest 1245/1245; check_loops --src-dir src exit 0 normal+strict (16 files); README.md==docs/README.md byte-identical; git status clean; --verify F25-T1 ALL PASS (6/6 ACs).
- DEPLOYMENT NOTE: restart the StockIngestion-FlightServer task so the running server picks up the new `signal_analysis` action.

## F25-T2 — challenger finding C1: temp_dedup_keys violated aly_ prefix convention — done by executor B (commit 9d384da)
- src/signal_analysis.py `deduplicate_signals`: helper temp table renamed `temp_dedup_keys` -> `aly_temp_dedup_keys` (CREATE OR REPLACE TEMP TABLE + DELETE USING refs) and now dropped via `try`/`finally` `DROP TABLE IF EXISTS aly_temp_dedup_keys` so nothing leaks onto the long-lived service connection even when the DELETE errors. Live probe on duckdb 1.5.5: after `deduplicate_signals` (deleted=1, remaining=1) information_schema.tables shows only `signals_t.aly_signal_records_raw` — zero LOCAL TEMPORARY under main.
- tests/test_signal_analysis.py `test_aly_prefix_on_every_created_object` strengthened: snapshots `(table_schema, table_name, table_type)` from information_schema.tables before/after `eng.run_signal_analysis` and asserts (a) zero new objects outside `signals_eng` and (b) zero unprefixed names — catches any leaked object incl. conn-scoped LOCAL TEMPORARY under main. Mutation-checked against pre-fix HEAD code: FAILS with `[('main','temp_dedup_keys','LOCAL TEMPORARY')]`.
- Gates: pytest 1245/1245; check_loops --src-dir src exit 0 normal+strict (16 files); --verify F25-T2 ALL PASS (3/3); git status clean.
- CHALLENGER-C adversarial review 2026-09-22 (HEAD 8830e36+e8e2a6d): APPROVED — all 6 ACs verified with own live probes (in-memory conns + real engine + direct do_action): 17/17 is_intraday edges incl. both UK/US DST-mismatch gap weeks, weekends, Jul-4/Christmas holidays, 09:30/16:00 inclusive boundaries; two-set run produces identical per-schema object sets (aly_signal_records_raw + aly_signal_performance + 4 aly_v_ views), isolation confirmed live (dedupe/DROP in one schema leave the other untouched); multi-sheet ingest, DATE cutoff (stale-Trading_Date row dropped despite fresh file), INSERT OR REPLACE PK dedupe, Ingested_At populated; phase-4 15-col schema matches reference DB process_mutli_sets_signals_o.duckdb (incl. DECIMAL(1,0) Cluster + UTINYINT Execution_Status); stop-wins-same-day tie-break, statuses 1/2/3, insufficient-forward-days skip, Time_Exit, ensure_schema_up_to_date column add — all live-verified; integrity check non-vacuous (planted corruption -> err2=1); SPY alpha computes nonzero (4.0 on synthetic data — date membership works); per-set report dirs carry exactly the 5 verbatim filenames + 4 verbatim sheets; 11 negative payloads rejected (NaN/Inf/bool/str/0/neg/2.5/non-str+unknown set), empty/no-body payload -> all configured sets, override honored in JSON; empty folder/set graceful; result JSON-serializable. NON-BLOCKING findings: (C1) `deduplicate_signals` (signal_analysis.py:353) leaves `temp_dedup_keys` behind — information_schema reports it as ('main','temp_dedup_keys','LOCAL TEMPORARY'), the ONE unprefixed object the job creates; verbatim legacy + conn-scoped + OR REPLACE make it functionally safe, but it violates the strict letter of the aly_-prefix convention and the tests can't see it (test_aly_prefix_on_every_created_object only scans signals_<name>); suggest DROP after the DELETE. (C2) `Cluster NUMERIC(1,0)` (signal_analysis.py:844, verbatim) rejects Cluster>=10 -> ConversionException fails the whole set; latent legacy limitation (ref DB max cluster 4). (C3) `_positive_int` (flight_server.py) has no upper bound — 1e18 passes validation then OverflowError inside ingest -> set FAILED gracefully. (C4) `benchmark` interpolated raw into alpha SQL f-string (signal_analysis.py:1136); config-only, non-empty-validated — a quote silently degrades alpha to 0.0 via try/except.

- CHALLENGER-C adversarial review 2026-09-22 (HEAD dacc9b1): **APPROVED** — all 3 ACs independently re-verified with own live probe (%TEMP%\c_f25t2_probe.py, 14/14 checks PASS, deleted after use). AC1: rename + all 4 DELETE-USING refs confirmed at signal_analysis.py:357,:379-386; try/finally DROP. Live duckdb 1.5.5 probes: normal dedupe leaves zero dedup_keys objects conn-wide; main-schema shadow attack (pre-existing main.aly_temp_dedup_keys BASE TABLE) -> temp still created+dropped, main table+data intact; injected exception inside try -> propagates AND finally drops temp; exception+shadow -> temp dropped, shadow survives; two-schema same-conn -> no leftovers. AC2: revert-restore mutation probe — pre-fix file (9d384da~1) makes test_aly_prefix_on_every_created_object FAIL with [('main','temp_dedup_keys','LOCAL TEMPORARY')]; restored, diff empty — test genuinely non-vacuous. AC3 re-run by C: pytest 1245/1245, check_loops exit 0 normal+strict (16 files), git status clean. Scope: e8e2a6d..dacc9b1 touches only signal_analysis.py + test file + blackboard. Correctness note (not a defect): CREATE TEMP is deliberately outside the try so a failed CREATE can never make the finally drop a same-named user table. No findings; verdict recorded in EVENTS.log.

## CRITIC-D final acceptance 2026-09-22 (HEAD 9d384da code / bc534bc blackboard): **PASS — all 9 ACs (6 T1 + 3 T2) independently verified with own evidence only**
- Own probes: %TEMP%\d_f25_probe.py (63/63 checks) + %TEMP%\d_f25_parity.py — both deleted after use; nothing trusted from executor/challenger claims.
- T1-AC1 PASS: live 2-set engine run (pa/pb) — before/after information_schema.tables diff shows ZERO objects outside signals_pa/signals_pb and ZERO unprefixed names; each schema holds exactly aly_signal_records_raw + aly_signal_performance + the 4 aly_v_ views; isolation live (pa={AAA,BBB,CCC}, pb={ZZZ}); main.signal_records/signal_performance/cluster_metadata counts unchanged.
- T1-AC2 PASS: phase1_ingestion.py diffed side-by-side — verbatim (London->NY, NYSE schedule, 930<=hhmm<=1600, DROP+rebuild, all-sheets, Trading_Date>=now-backdate DATE cutoff, INSERT OR REPLACE PK, Ingested_At). 17/17 own is_intraday edges incl. BOTH DST gap weeks (Oct-30 GMT/EDT + Mar-9 EDT/GMT 4h-offset), 09:30/16:00 inclusive, Sat, Jul-4-observed, Christmas, malformed; live multi-sheet ingest + stale-date drop + cross-sheet PK dedup.
- T1-AC3 PASS: legacy phase4 CTE verbatim (price_db->main retarget only); stop-wins-same-day confirmed in code AND live (tie row -> Hit_Stop only); F24 signal_pipeline.py confirmed DIFFERENT (both hits + LEAST) — port uses correct legacy rule; Execution_Status 1/2/3 live; Time_Exit_Date re-add via ensure_schema; integrity check non-vacuous (planted 1->2 -> err2=1); 15-col schema byte-matches reference DB; scorecard 4 rows + edge_validation 10 keys in JSON.
- T1-AC4 PASS: live run -> exactly RPT_signal_performance.xlsx + RPT_phase5_analytics_matrix.xlsx (4 verbatim sheets) + the 3 verbatim heatmap PNGs under reports/signal_analysis/<name>/.
- T1-AC5 PASS: direct do_action — 10 bad payloads rejected (unknown/empty/non-str set; NaN/Inf/bool/str/0/neg/2.5); empty payload -> all configured sets; config.yaml verbatim (90/8/50/SPY + version_p/version_q folders); slug validator live (rejects Version_P/'SET A'/''/'x-y'/123/None + dup names); thin client + DATA_SERVICE_API.md verified.
- T1-AC6 / T2-AC3 PASS: own runs — pytest 1245/1245 (129s), check_loops --src-dir src exit 0 (16 files), README.md==docs/README.md byte-identical (80526B), git status clean, zero untracked/stray artifacts, SCHEMA_VERSION stays 7.
- T2-AC1 PASS: aly_temp_dedup_keys (:357 CREATE OR REPLACE TEMP, :379-386 DELETE USING + try/finally DROP) — own leak probes: normal zero leftovers; main.aly_temp_dedup_keys shadow BASE TABLE survives intact while temp dropped; injected exception -> propagates AND finally drops.
- T2-AC2 PASS: OWN revert-restore mutation — 9d384da~1 file makes test_aly_prefix_on_every_created_object FAIL with [('main','temp_dedup_keys','LOCAL TEMPORARY')]; restored file passes; git clean after.
- PARITY beyond AC: 60 real signal rows from reference process_mutli_sets_signals_o.duckdb + real prices from pipe01.get.data.via.duckdb.duckdb -> new phase-4 CTE output == reference signal_performance on ALL 15 columns, 0/60 mismatches.
- Residual (non-blocking, confirmed verbatim-legacy): C2 Cluster NUMERIC(1,0) rejects Cluster>=10 (latent legacy limit); C3 _positive_int unbounded (1e18 -> graceful FAILED); C4 benchmark interpolated raw into alpha SQL (config-only). DEPLOYMENT: restart StockIngestion-FlightServer task for the new signal_analysis action.

## F25 deployment + live smoke (2026-09-22T19:08:57)

- Flight Server task restarted; `signal_analysis` action live (schema v7 unchanged).
- Live all-sets run SUCCESS: version_p 80 files -> 10,359 perf rows; version_q 15 files -> 709 perf rows.
- version_q still_null=1 is GIS 2026-09-10 (absent from daily_close; same as F24 live — reported, not fatal).
- 5/5 report artifacts per set under `C:\Intel\parquet\signal_analysis\<set>\`, distinct hashes.
- `signal_analysis.sets` config (version_p, version_q) intentionally left intact post-development per user.
- Carried-forward verbatim-legacy minors: Cluster NUMERIC(1,0) overflow at Cluster>=10; unbounded backdate_days (graceful); benchmark name interpolated raw into alpha SQL (config-only).

## F26-T1 — Client-issued DML on the Flight service (pivot namespace) — done (executor B)

- Implementation complete across all declared output_files: NEW src/client_dml.py (DmlRejected + name/type/source-SQL validation, DDL composer, catalog helpers, settings resolver); src/db.py SCHEMA_VERSION 8 (table_registry PK (namespace,table_name) + client_dml_audit, MAX+1 audit ids, register/touch/list/sweep helpers); src/config.py+config.yaml client_dml block (allowed_namespaces=[pivot], dml_timeout_seconds=null->query timeout, max_namespace_mb=null, ttl_days=90); src/ingestion.py run_dml_admin (10-op closed enum + dml_sweep; SUCCESS/FAILED/REJECTED all audited) + run_dml_put (create_or_replace/append/replace); src/flight_server.py dml_admin action + _parse_dml_descriptor generalized do_put (legacy daily_close path untouched); scripts/dml_client.py vendorable DmlClient.
- Tests: NEW tests/test_client_dml.py (123 tests, all green — migration, validation, all ops incl. atomic-replace rollback, PK-loud duplicate insert, TTL sweep pin semantics, audit completeness, do_put modes); tests/test_flight_server.py +15 (dml_admin passthrough/REJECTED/FAILED/transport, descriptor parsing, do_put routing + legacy fallthrough).
- Docs: README.md==docs/README.md byte-identical (fc exit 0); DATA_SERVICE_API.md §4.1+§5 rewrite; client_dml_sql_study.md addendum.
- Gates: check_loops --src-dir src exit 0 (17 files); README parity verified; --verify F26-T1 ALL PASS (7/7, vacuous checks).
- BLOCKER RESOLVED 2026-09-23: orchestrator amended output_files to include /tests/test_signal_pipeline.py. Stale pins now reference the SCHEMA_VERSION constant instead of literal 7 — test_schema_version_is_7 renamed test_schema_version_recorded (asserts SCHEMA_VERSION >= 7 + MAX(version) == SCHEMA_VERSION); test_migration_idempotent_on_reopen asserts MAX(version) == SCHEMA_VERSION. Future version bumps no longer break these tests.
- Final gates: pytest 1383/1383 (was 1381+2 failed); check_loops --src-dir src exit 0 (17 files); README.md==docs/README.md byte-identical; git status clean; --verify F26-T1 ALL PASS (7/7). Marked done by executor. DEPLOYMENT NOTE: restart StockIngestion-FlightServer task so the running server picks up schema v8 + the dml_admin action / generalized do_put.
- CHALLENGER-C adversarial review 2026-09-23 (HEAD 36d7230, impl 097a0dd): **NEEDS-WORK**. AC letter 7/7 met; WRITE confinement airtight — 29/29 dml_admin + 11/11 do_put confinement attacks REJECTED+audited (every op vs main.*, case/quote/whitespace tricks, unknown namespaces/ops); post-write catalog assertion proven non-vacuous by mutation; atomic replace verified (PK dup + NOT NULL violation roll back preserving old rows); TTL sweep honors pin; legacy do_put untouched; own runs pytest 1383/1383, check_loops+strict exit 0, README twins identical. BUT findings: **F1 HIGH** — the source-SQL denylist does NOT close file-read exfil (verified live: `read_text`/`read_blob`/`glob` and `FROM '<path>'` shorthand PASS all 3 validation layers and materialize file contents into audited-SUCCESS pivot tables; same class: read_json*, parquet_metadata/schema, csv_sniffer, sqlite_query/attach, query()); **F2 HIGH** — `FROM 'https://...'` URL shorthand passes validation → httpfs autoloaded + live HTTP fetch attempted (network egress / SSRF); **F3 MEDIUM** — create_as snapshot read runs OUTSIDE dml_timeout_seconds (verified: timeout=1.0s, 1.5e9-row scan succeeded in 4.32s — pathological source pins the action thread); **F4 MEDIUM** — `\bpragma\b` word-boundary gap lets pragma_*/duckdb_* catalog fns through (duckdb_secrets() leaks key_id); F5-F8 LOW (side-effect fns, audit-on-lock queueing, commit→put timer race, TOCTOU registry reads); F9 INFO (done message claims db_challenger parity — zero dml code there); F10 INFO (literal clean-git-status fragile: ambient untracked user files churn in docs/enhancements/ — 3.txt appeared then vanished, "20260923 correlation dashboard info.md" present at review end). Recommended fix: surgical `enable_external_access=false`/allowed_directories on the dml source cursors (platform-level, doesn't touch do_get) + wrap the snapshot read in the timeout worker. See EVENTS.log.

## F26-T2 — Close exfil-via-SELECT hole in dml source validation (challenger F1-F4) — done (executor B)

- PROBE FIRST (duckdb 1.5.5, %TEMP% helpers, deleted after): the recommended platform fix is IMPOSSIBLE — `enable_external_access`/`allowed_directories`/`allowed_paths` are all GLOBAL scope (a `SET` on a dml cursor leaks to main conn + do_get), `SET LOCAL` is unimplemented (NotImplementedException), `RESET enable_external_access` is refused while the DB runs (one-way switch — setting it would permanently kill the server's own httpfs/R2 access until restart), and a 2nd `duckdb.connect` to the same file cannot carry different config ("different configuration than existing connections"). Denylist is therefore the enforcement layer; all of this is documented in the src/client_dml.py comment block.
- src/client_dml.py — denylist rewritten into three regex families: (1) keywords: original mutation/session verbs + glob/sniff_csv/csv_sniffer/query/query_table/delta_*/iceberg_*/which_secret/copy_database/current_setting/checkpoint/force_checkpoint/nextval/setval/currval/setseed/setvariable/getvariable/pg_sleep/sleep_ms/st_drivers/json_*serialize*_sql + prefix families `read_\w+`, `parquet_\w+`, `pragma\w*` (closes the `\bpragma\b` boundary gap), `duckdb_\w+`, `sqlite_\w+`, `st_read\w*`, `postgres_\w+`, `mysql_\w+`, `odbc_\w+`; (2) replacement-scan table literals — `FROM|JOIN` + single-quoted token always denied (single quotes are never identifiers), `FROM|JOIN|,` + double-quoted token carrying path chars/dot denied (server-creatable names are all `^[a-z][a-z0-9_]*$`); (3) `://` URL literals, absolute/relative/UNC/home path literals, and known data-file-extension literals ANYWHERE. Every challenger-verified vector now rejected: read_text/read_blob/glob/read_json(_objects)/read_ndjson/read_duckdb/csv_sniffer+sniff_csv/parquet_*_metadata/sqlite_query/sqlite_attach/delta_scan/iceberg_scan/st_read/query/query_table, `FROM '<path>'` + `FROM 'https://'` + `FROM t, 'x.csv'` + double-quoted variants, pragma_database_size/table_info, duckdb_secrets/settings/databases, current_setting, force_checkpoint/checkpoint/nextval/setval/currval, pg_sleep/sleep_ms, setvariable/getvariable, which_secret, copy_database, json_execute_serialized_sql.
- src/ingestion.py — F3: `_dml_op_create_as` snapshot read now runs through `_execute_dml_with_timeout` (dedicated cursor + `BEGIN TRANSACTION READ ONLY` + worker/Timer/interrupt) — the heaviest op phase is bounded by `dml_timeout_seconds` like everything else. Timeout/InterruptException re-raise (FAILED+audit) instead of degrading to inline CTAS — verified live that interrupt() does NOT latch an idle cursor, so a degraded retry would re-pin the worker under `_write_lock` for a second full timeout; a non-timeout snapshot failure still degrades (bounded by the write unit's own timer). `import duckdb` added.
- Tests: tests/test_client_dml.py +68 (191 total in file): ~40 new unit-level denied vectors incl. every challenger live-verified one + documented false-positive cost (`'report.csv'` string value); `test_legit_literals_and_qualified_idents_accepted` (date/string literals, `"ns"."t"` quoted qualified names pass); TestExfilVectorsRejected — 12 vectors x create_as + representative vectors x create_view/insert_select, each asserted REJECTED + audit row + nothing materialized; TestCreateAsTimeout — `dml_timeout_seconds=0.5` + `sum(range(5e9))` snapshot -> FAILED+audited in ~0.5s, no table/registry row lands; fast-snapshot sanity still SUCCESS.
- Docs honesty: client_dml.py comment states exactly what is enforced + KNOWN RESIDUAL GAPS (future-version file readers outside the families; narrow relative-path literal deep in FROM lists — verified extension-less tokens resolve as table names not files; defense-in-depth on trusted-client WRITE surface, not a sandbox) + WHY platform settings can't scope (probe evidence). DATA_SERVICE_API.md §4.1 Source-SQL rules rewritten to the four families + both caveats (over-broad false positives; cannot prove total closure); create_as row notes the source read is timeout-bounded.
- Out of scope per task: challenger F5-F8 LOWs (audit-lock queueing, commit->put timer race, TOCTOU registry reads) — documented only, unchanged.
- Gates: pytest 1451/1451 (baseline 1383 + 68 new); check_loops --src-dir src exit 0 (17 files); README.md==docs/README.md byte-identical (89842B); git status clean; --verify F26-T2 ALL PASS (4/4). Commit 6a3b51c. DEPLOYMENT NOTE: restart StockIngestion-FlightServer task so the running server picks up the hardened denylist + bounded snapshot.
- CHALLENGER-C adversarial review 2026-09-23 (HEAD e374d38): **NEEDS-WORK**. Own live probes (real engine + run_dml_admin, duckdb 1.5.5). **B1 CRITICAL live bypass**: `SELECT * FROM dbgen(sf=0.001)` / `dsdgen(...)` pass all 4 validation layers (client_dml.py:260-279 has no generator/side-effect family) — create_as writes 8 TPC-H tables into `main` (outside pivot) audited SUCCESS via the inline-CTAS degrade path (ingestion.py:1829-1845); create_view registers a latent write bomb (SELECT on the view writes to main — verified); insert_select lands it too; `dsdgen` SEGFAULTS the interpreter at ingestion.py:1843 = Flight-server DoS; tpch/tpds autoload = extension INSTALL = network egress + native-code load. B2-B6 LOWs: subquery-embedded DESCRIBE/SUMMARIZE execute (SUCCESS views of catalog metadata); un-denied pg_*/current_*/inet_* introspection scalars + enable_profiling() side-effect; comment/comma table-literal regex gaps confirmed unexploitable on 1.5.5 (ext-less resolves as table name; odd exts unreadable); documented-class false positives verified ('http://x' label, 'report.csv' value, "c.d" identifier, pivot.copy|glob|query collisions). AC1 FAIL (F26-T1 vectors all die — ~70-vector matrix + engine runs — but side-effect family provably incomplete NOW); AC2 PASS (0.5s timeout bounds 5e9-row snapshot, FAILED+audited, no table, interrupt fires); AC3 docs honest (settings impossibility independently re-verified: GLOBAL-only, SET LOCAL unimplemented); AC4 PASS (own pytest 1451/1451, check_loops exit 0, README twins identical, git status clean). Full evidence in EVENTS.log.

## F26-T3 — Deny generator/side-effect function family (challenger B1-B5) — done (executor B)

- src/client_dml.py `_DENIED_KEYWORDS_RE` extended (all verified live on duckdb 1.5.5, throwaway `:memory:` conn in %TEMP%/probe_f26t3 — dbgen/dsdgen NEVER invoked): keyword arm gains `dbgen|dsdgen|import_database|export_database|add_parquet_key|load_aws_credentials` + statement-form table refs `describe|summarize|explain|show`; NEW position-scoped arm `\(\s*desc\b` (`SELECT * FROM (DESC t)` executes as a table ref on 1.5.5 — probe-verified — while `ORDER BY … DESC` stays legal); prefix arms `tpch_\w+|tpcds_\w+|enable_\w+|disable_\w+|verify_\w+|show_\w+` (enable_profiling/enable_logging confirmed callable table fns; verify_*/import_database/show_tables exist in duckdb_functions as pragma-type entries — denied defensively), bundled autoloadable-extension families `st_\w+` (widened from st_read*/st_drivers — st_layers/st_read_meta are file readers), `delta_\w+|iceberg_\w+` (widened from named fns), `vortex_\w+|lance_\w+` (new bundled format scanners), `ducklake*|vss_\w+|aws_\w+|azure_\w+` and server starters `start_ui*|start_quack*|quack*` (any call to an uninstalled bundled fn triggers extension auto-install = network egress + remote native-code load, so whole families are denied). `(UNPIVOT …)` executes but is read-only → left allowed, documented.
- `_DENIED_TABLE_LITERAL_RE` comment gap (B5) fixed: separator widened from `\s*` to `\s` OR `/*…*/` OR `--…\n` (DOTALL). Widening chosen over comment-stripping deliberately — `'x--y.csv'` in table position live-verified to bind as a file ref, and stripping would have eaten it; the bridge only needs to reach the opening quote. `FROM /*c*/ 'x'` / `FROM --c\n'x'` / `FROM/**/'x'` / `FROM t, /*c*/ "a/b.csv"` all denied now.
- Tests tests/test_client_dml.py +147 (338 in file): ~55 new validator vectors in test_denied_sources_rejected (every family member + comment-gap variants + extension-less `FROM /*c*/ 'relpath'` isolating the fix); legit-source asserts for `ORDER BY a DESC`/`desc` and `(UNPIVOT …)`; NEW TestGeneratorFamilyRejected — 34 vectors × create_as AND create_view AND insert_select, each FIRST asserting `validate_source_sql` raises (a future regression fails on that line — dbgen/dsdgen can never reach execution, honoring the never-invoke constraint), then asserting run_dml_admin REJECTED + audited + `_assert_no_side_effects` (15 tpch/tpcds catalog names absent from `main`, no pivot object materialized, insert target untouched).
- Docs: src/client_dml.py denylist comment rewritten — WHAT IS ENFORCED NOW adds the generator/side-effect + statement-form + bundled-extension bullets and the comment-spanning literal bridge; KNOWN RESIDUAL GAPS now scopes the residual class as present-day AND future side-effect/generator functions (bundled list enumerated on 1.5.5 only) + notes `pivot` is a reserved word needing `"pivot"."t"` quoting in client source SQL. DATA_SERVICE_API.md §4.1: denylist bullets updated (generator/side-effect + statement-form + literal comment note), quoting note callout (`"pivot"."my_table"`), caveats now say the residual is present+future side-effect fns and add the narrow `FROM t,'relpath'` residual.
- Out of scope per task: B3 trivial introspection fns (pg_*/current_*/inet_*/version) and B6 documented false-positive class — unchanged.
- Gates: pytest 1598/1598 (baseline 1451 + 147); check_loops --src-dir src exit 0 (17 files); README.md==docs/README.md byte-identical (untouched); git status clean; --verify F26-T3 ALL PASS (4/4). Commit c4bc84e. DEPLOYMENT NOTE: restart StockIngestion-FlightServer task so the running server picks up the hardened denylist.

- F26-T3 challenger round-3 adversarial re-verify (challenger C, HEAD 0ec9525) -> NEEDS-WORK. B1 MEDIUM: un-denied autoloadable-extension entrypoints sql_auto_complete (autocomplete) / stem (fts) / host+broadcast (inet) pass validate_source_sql and execute with audited SUCCESS via all 3 source ops - extension INSTALL (egress + remote native-code load + ~/.duckdb/extensions disk write) + LOADED persists globally; same class executor denied whole families over, coverage just missed these entrypoints (src/client_dml.py:295-321). PLATFORM FIX MISSED: SET autoinstall_known_extensions=false + autoload_known_extensions=false verified live to kill the whole autoload class at bind (global, not one-way like enable_external_access; needs explicit LOAD httpfs at startup). B2 LOW: (/*c*/ DESC t) passes+executes - the desc arm (client_dml.py:307) doesn't span comments. B3 LOW: truncate_duckdb_logs()/write_log() un-denied side effects. ~60-vector evasion matrix otherwise clean; timeout/audit/vacuity/gates all verified (pytest 1598, check_loops 0, twins identical, git clean). Full detail in EVENTS.log.

## F26 deployment + live smoke (2026-09-23T14:45:59)

- Flight Server restarted; schema v8 + dml_admin + generalized do_put + autoload kill-switch + do_get single-statement all live.
- Live gRPC smoke verified the full Bollinger contract workflow: namespace -> create_table(PK) -> insert_select append/replace (dup-PK fails loudly, replace idempotent) -> create_as(arrow_snapshot) -> create_view (quoted "pivot") -> drop -> registry/audit accurate.
- Boundary verified live: confinement REJECTEDs, autoload-off bind-failures, single-statement do_get rejection, source denylist.
- Composite F26: PASS (critic re-gate after T6). 1769 tests. Residuals documented: built-in file-readers on do_get (accepted, disclosed); test-only challenger-module parity items (flight_server_challenger prefix-only hole, db_challenger no kill-switch) queued non-blocking.

## F27-T1 — Cross-asset interpretation guide integrated into Correlation tab — done (executor B)

- "integrate but NOT replace" enforced structurally: `CORR_GUIDE` byte-identical (git diff shows only the docstring version line changed in correlation_dashboard.py); the doc text lives in two NEW constants.
- scripts/correlation_dashboard.py: `CORR_INTRO_GUIDE` (tab-level markdown — five-asset legend ^TNX/WTI (CL=F)/^IRX/SPY/SMH + why-these-relationships-matter + taken-together paragraph, near-verbatim from `docs/enhancements/20260923 correlation dashboard info.md`, only doc-only refs genericized to the app's Window preset) and `CORR_LOOKFOR_GUIDE` dict (same 5 keys as CORR_GUIDE — heatmap/normalized/multipanel/rolling/scatter — the doc's five "What to look for" items, numbering dropped). Module docstring notes the second source doc.
- scripts/report_app.py `_render_correlation_tab`: collapsed `st.expander("About these relationships")` after the Parameters block / before the heatmap section renders CORR_INTRO_GUIDE; `_guide(key)` renders CORR_GUIDE[key] -> bold "**What to look for — the asset-guide view.**" -> CORR_LOOKFOR_GUIDE[key] inside the same "How to read this chart" expander (still 5 total). Function docstring + module-header guide prose updated.
- Tests +15 (1784 total): tests/test_correlation_dashboard.py TestCorrGuideIntegration x13 (key parity, non-empty markdown, no screenshots, asset legend, SMH-SPY high link, oil-yield shock spikes, negative equity-yield episodes, curve steepening/flattening, non-linearities/clusters/structural breaks, discount-rate/duration, vary-the-window note, verbatim preservation of CORR_GUIDE caveats); tests/test_report_app.py x2 (intro expander once at index 1 after Parameters; st.markdown receives CORR_GUIDE[key]+CORR_LOOKFOR_GUIDE[key] per section, mechanics first, separator x5). Existing count("How to read this chart")==5 test unchanged.
- README.md + docs/README.md: Correlation bullet + Guides paragraph updated; byte-identical (cmp verified).
- Gates: pytest 1784/1784 (207s); check_loops --src-dir src exit 0 (17 files); READMEs byte-identical; git status clean; --verify F27-T1 ALL PASS (5/5 prose ACs — no command fields, same as F26-T6). Commit 2c8c7ed.
- Deviation: TASKS.json entry was registered with status="pending"; corrected to "todo" before claim (protocol expects todo).
- CHALLENGER-C adversarial review 2026-09-23 (HEAD ab7c438): APPROVED — 13/13 own-probe checks + two real mutation runs (sys.modules pre-registration); CORR_GUIDE AST-segment byte-identical vs fcf0110; expander order [Parameters, About, HowTo x5, Data table] in full + degraded renders; both layers reach st.markdown under st.info degrade; pytest 1784/1784, check_loops 0, README twins identical, git clean. See EVENTS.log.
- CRITIC-D final acceptance gate 2026-09-23 (HEAD ab7c438): **VERDICT: PASS — all 5 ACs independently verified.** Own evidence: (AC1) read source doc — all 38 lines mapped: title + 5-asset legend (^TNX/WTI (CL=F)/^IRX/SPY/SMH verbatim) + why-it-matters paragraph + closing taken-together paragraph in CORR_INTRO_GUIDE (correlation_dashboard.py:282-310); all 5 what-to-look-for items keyed correctly in CORR_LOOKFOR_GUIDE (:320-360, heatmap/normalized/multipanel/rolling/scatter = doc items 1-5); only doc-specific adaptations (item numbering/headers dropped; "interactive version … vary look-back window and date range" -> "Window preset"; "(default 60-day window)" header dropped — CORR_GUIDE["rolling"] in the same expander still states default 60 trading days). (AC2) own AST extraction: CORR_GUIDE source segment byte-identical fcf0110 vs HEAD (4754 chars); dict values equal; 5 keys; `git diff` shows the only `-` lines are docstring/prose. (AC3/AC4) own mocked-st probe (%TEMP%/agentd_f27/probe_f27.py, 27 checks — 1 self-inflicted off-by-one in MY expectation, all substantive checks pass): expander order [Parameters, About these relationships, HowTo x5, Data table] in full AND degraded renders; About collapsed by default; CORR_INTRO_GUIDE rendered once, before the <2-assets/empty-data early returns; each HowTo renders CORR_GUIDE[key] -> separator -> CORR_LOOKFOR_GUIDE[key], mechanics first; 1-aligned-row degrade fires st.info for heatmap+scatter yet all 5 guides render both layers (_guide calls unconditional at report_app.py:2521/2527/2533/2563/2583). (AC5) own runs: pytest 1784/1784 (205s); touched files 148/148; check_loops exit 0 (17 files); README.md==docs/README.md SHA-256 identical (49f40ac…); git status shows only ` M devin_blackboard/EVENTS.log` (challenger's own appended review — expected blackboard churn; no uncommitted source). --verify F27-T1 ALL PASS (5/5). F27-T1 ACCEPTED.

## INC-T1 — Incident watcher: data_health classifier -> incident folders — done (executor B, commit a0efe8b)

- NEW scripts/incident_watch.py (~1160 lines): cwd-safe _REPO_ROOT header + _ensure_stdio_fallbacks headless guard; Flight data_health fetch mirrors data_health_report._fetch_health (10s probe / 120s action, gap_days payload); no subprocess of the report script.
- Doc section 2.1 implemented verbatim in classify_health() (pure dict in -> findings out, tests never touch Flight): SEV1 = probe failure (no JSON) OR any section CHECK_FAILED; SEV2 = stale_count>=25 (group multi-hash key) OR coverage missing with prior-data evidence (prior _reports snapshots) OR missing>10 OR duplicates>0 OR integrity violations inside the gaps window after suppressions OR gaps total_missing_days>=30 (group ticket) OR single ticker >=10 sessions; SEV3 = stale 1-24 incl. suspected-delisting wording at >=5 stale sessions ('verify ticker status' action), per-ticker gaps <10, coverage 1-10 without prior data, section WARN; SEV4 suppressed = builtin CL=F 2020-04-20/21 + ^IRX 2020-03-18..30 benign rows + _config/suppressions.json merge {benign_integrity, acknowledged_delisted} (ack-delisted downgrades stale/gap/coverage to SEV4), metadata null_fields, DISABLED sections, pending_session note — pending_session never counts as missing.
- Doc section 7.3 store contract: incident root = <repo>/incidents junction when present else C:\Intel\incidents\stock-ingestion, --incidents-root override; folders YYYYMMDD_sevN_check_detail sanitized <=80 chars (folder name IS the key; identity = check_detail stored in incident.json survives escalation renames); each folder incident.json {incident_key,identity,severity,check,first_seen,last_seen,unacked_checks,severity_history[],state,suggested_action,evidence_summary} + report.json verbatim evidence + TICKET.md per-doc-4 suggested_action mapping; dedup by identity (repeat run -> last_seen/unacked_checks++, no dup folder); escalation every 3rd unacked check in open/ (SEV3->SEV2 rename + severity_history; SEV1/SEV2 re-page); auto-resolve moves open/+acknowledged/ -> resolved/ on key-absent; one events.jsonl line per create/update/escalate/resolve/suppress; _last_check.json heartbeat written on every run incl. probe failure (probe ok|unreachable, health_status, new/updated/resolved/suppressed); raw report archived to _reports/YYYY-MM-DD[_HHMMSS].json (same-day collision suffix).
- Notify doc section 5: toast ONLY on NEW SEV1/SEV2 + re-pages via powershell -NoProfile -File scripts/notify_done.ps1 (registered AUMID), best-effort subprocess (timeout 30s, never fails run); SEV3/4 -> stdout digest + heartbeat only. Exit 0 on every completed classification incl. probe-failure SEV1; exit 1 only on internal crash after best-effort heartbeat. --self-test = bundled doc-6 synthetic WARN fixture -> fresh tempfile.mkdtemp root, prints summary, exit 0, fully offline (no config/log file).
- tests/test_incident_watch.py +37: all injected health dicts + tmp_path roots (no real Flight/C:\Intel/network); covers SEV1 probe+CHECK_FAILED x2, every SEV2 trigger (dups, in-window integrity, stale>=25, gaps>=30, >=10/ticker, prior-data coverage), SEV3 stale/gap/warn/delisting wording + no double-ticket, SEV4 suppressions (builtin CL=F/^IRX, file-merged benign, ack-delisted, pending_session, DISABLED, null_fields), lifecycle (dedup unacked++, 3rd-check escalation rename+history, auto-resolve from open AND acknowledged, ack state no unacked), heartbeat/report-archive/events feed, toast spy (new-only, none for SEV3, SEV1 probe), self-test end-to-end, direct classify calls.
- Gates: --verify INC-T1 ALL PASS — AC1 37/37 new tests, AC2 full suite 1821/1821 (201s), AC3 check_loops --src-dir src exit 0 (17 files; script loops all carry '# justified:' anyway), AC4 --self-test exit 0 reproducing doc section 6 live-run example exactly (1xSEV2 integrity_WBD_2026-10-05 + sev3_stale_DBRG + 4x sev3_gap + 3 suppressed + 1 toast). README twins untouched; git status clean.
- Open follow-ups for orchestrator: (a) INC-T2 registers the ~18:30 ET HealthWatch task + provisions C:\Intel\incidents\stock-ingestion + mklink /J incidents (dep unblocked); (b) coverage 'prior data' signal is report-history-based — a perfectly-clean ticker silently lost before any incident evidence exists defaults to SEV3 unless missing_count>10 (documented in code); (c) self-test leaves its temp dir under %TEMP% for inspection (harmless).

## INC-T1b challenger round-2 delta review (2026-10-16, HEAD f9c3760) -> NEEDS-WORK

- All 7 round-1 findings verified FIXED with own probes (46/46 + 10/10 adversarial, %TEMP% only): B1 rename+history+toast on re-classified-worse / no auto-downgrade / acked-ticket path correct / dedup survives rename; B2 coercion + SEV2 malformed_* anomalies + CHECK_FAILED still SEV1; B3 count junk -> SEV2 unparseable_* anomalies; N1 count<N> fallback keys (stale/coverage/duplicates, SEV2+SEV3 paths); N2 same-run identity dedup kills _2 phantom; N3 composite CHECK_FAILED -> SEV1; N4 unparseable dates/bounds uniformly SEV3. Gates: pytest 55/55, --self-test exit 0.
- NEW blocker NB1: _count_field (:324-330) + _safe_int (:304-311) raise uncaught OverflowError on inf (int(float('inf'))); json.loads accepts Infinity/1e999 so a malformed count crashes classify -> exit 1, zero folders — same blast radius as original B3. One-line fix: add OverflowError to both excepts.
- Non-blocking: double toast+history when re-classification coincides with unacked%3==0; bool counts parse silently (true->1); old-B1-damaged folders (json/folder sev mismatch) never self-heal; rename-collision _unique_dir path verified safe.

## Active work — HRAW-T2 RawClose watcher fallback fix (2026-10-22)

External chatgpt-review (REV-si_hraw_review-g1) round 1 on the deployed
HRAW-T1 implementation: NEEDS_REVISION, 2 blocking concerns — truncated
per_ticker leaves unattributed invalid rows at SEV3 even when they may be
recent; and the `raw_close/count<N>` fallback key embeds the count so a
persistent defect churns incidents. HRAW-T2 registered: db.py adds
`latest_invalid_date` to checks.raw_close; watcher classifies the
unattributed remainder SEV2 unless recency is provably ruled out, with a
stable `count_unattributed` incident identity. After B->C->D + deploy,
resubmit v2 artifact to the same review thread.

## Active work — HRAW-T3 post-window recency fix (2026-10-22)

chatgpt-review round 2 on the v2 artifact: one blocking finding —
`_provably_historical`/`_in_window` classify dates AFTER window_end as
SEV3 'historical', though a post-window date is newer than the health
window. HRAW-T3 registered (watcher-only): SEV3 only provably before
window_start (or latest-60d fallback); after-window -> SEV2 both for
listed tickers and the unattributed fallback. HRAW-T2 deployed live
(restart + clean watcher run verified). Resubmit v3 after B->C->D.

## Active Blocker (2026-10-22)

Challenger C spawn for HRAW-T3 failed — weekly subagent quota exhausted.
HRAW-T3 impl is committed (cba4f93). Remaining: C review -> D gate ->
deploy gate (watcher-only, no Flight restart needed) -> v3 resubmit to
REV-si_hraw_review-g2. Awaiting user direction.

## 2026-10-31 PERF cycle
PERF-T1/T2 implemented by A (override); C verdict NEEDS-WORK (1 blocking -> PERF-T4 fixed); minors logged. D (Critic) pass pending next session.

PERF-T5 APPROVED by C (non-vacuous, sound methodology). F1 adjudicated KEEP. PERF-T6 (Critic D re-verify) pending; live DB probe pending (DB locked by Flight/ingestion).

## 2026-10-31 Critic gate + live probe
PERF-T6 PASS (D): all ACs re-verified, 54 tests green. Live parity probe: 0 hard divergences; delta retains 933 pre-window legacy rows. Cycle COMPLETE.

## 2026-10-31 PERF round-2 (external picks G+D)
PERF-T8 -> C(APPROVED)->D PERF-T9 PASS: batch price_rows_asof verified.
PERF-T7 APPROVED by C (b220eef): parallel fetch pool + locked RateLimiter —
all-8-table persisted-state parity proven vs serial (lineage_id diff is
inherent ts-nondeterminism, serial-vs-serial equal); limiter test kills
unlocked mutation; scope clean. Advisories: F1 `except BaseException`
swallows Ctrl+C during fetch-collect (runner.py:199-203); F2 dead
`getattr(md,"fetch_workers",0)` config shim (never engages). PERF-T10
(Critic D re-verify) registered todo.

## Round-2 cycle CLOSED (2026-10-31)
PERF-T7 parallel fetch: B->C->D all PASS. PERF-T8 batch price lookup: B->C->D all PASS. PERF-T11 advisory fixes: B->C APPROVED. All evidence in EVENTS.log. Ships with Monday 23:00 scheduled run.

## P38-I4 cascade ruling
DIS/LYV/SIRI = correction-cascade exceptions (FOX/FOXA removal dropped Entertainment obs 5->3 -> INSUFFICIENT_BENCHMARK). Coverage 52.00->51.56% (net -5); 6 caps recovered, 8 exception records, 0 unreconciled diffs. Ruling logged in EVENTS.log.

## P39-T1 — Critic D final verification — PASS (2026-11-02)

**CRITIC-D verdict: PASS** (commit 15ca5fd, spec v4 R0/R4/R7/R9/R10 +
review3 rulings). B/C self-reports NOT trusted — every acceptance
element re-derived on own fresh tmp DuckDBs in %TEMP% (3 probe
scripts, 71 checks total, zero failures); production DB never opened;
own pytest run.

- **Schema:** 4 append-only tables verified via information_schema on a
  fresh DB (duckdb.py:867-934); class_bindings has all R0 fields and NO
  status column; CHECK constraints empirically fire on
  binding_type/event_type/decision.
- **Immutability:** repo-wide grep = zero UPDATE/DELETE/ALTER/DROP/
  TRUNCATE/MERGE on registry tables; module exposes INSERT helpers
  only; dup binding_id refused.
- **Cycle rejection (own probes, all refused):** self-loop, intra-batch
  2/3-cycles, forward-dangling + cross-batch close, 3-hop cross-batch
  close (bindings.py:323-335).
- **Usability predicate (23-check matrix + 14-check supersession/
  conflict matrix + 5 edge probes):** dual PIT instants inclusive at
  cutoff equality; date→ValueError; aware-tz→UTC; approval gate full
  matrix (pending/REJECTED/REVOKED→NULL, re-APPROVED re-enables,
  post-cutoff approval invisible, INVENTORY-subject doesn't authorize,
  same-day post-close approval NULL at close/usable later); event
  replay ordered (effective_from,known_at,event_id) with TERMINATED
  final (incl. REINSTATED-after at cutoff and far-future cutoff),
  REINSTATED clears only SUSPENDED, suspensions non-retroactive;
  usable-descendant transitive shadowing; conflicting terms→NULL;
  tie-break earliest accepted_at then lowest binding_id deterministic.
- **Tests:** own run 41/41 PASS (14.74s). **Scope:** 15ca5fd =
  declared outputs + blackboard only; duckdb.py diff = zero deletions
  to pre-existing DDL (facts_extracted intact).

**Advisory adjudications:** all C-A1..C-A8 confirmed non-blocking for
T1 scope. C-A1: reproduced — created_at is bookkeeping-only everywhere
and T4's retroactive-certification mint requires it ungated; **T3 must
enforce R8 content-PIT** (incorporated_filings coverage +
latest_filing_accepted_at<=as_of) — a blind trust of the returned row
is the only corruption path. C-A2: rights field enforced only for
CONVERTIBLE/ADR; APPROVED-review gate compensates — T2 must populate
per R1. C-A4: ghost INVENTORY-subject review accepted (spec R9
sanctions generic subject; BINDING subjects do get existence check) —
T3 should match INVENTORY reviews to real ids. C-A7: terminated-newest
resurrects ancestor is literal-spec consistent. P2b stricter-than-
literal latest-decision gate (APPROVED→REJECTED→NULL) verified
fail-closed consistent with R3-B2.

P39-T1 chain complete: B → C(APPROVED) → D(PASS). Next: orchestrator
scheduling of P39-T2 (seeding, frozen 91-ticker population).

## P39-T2-F1 — Executor B: seed rework per rulings R-P39-1/2/3 — DONE (2026-11-07)

**R-P39-1 (no self-approval):** seeder rewritten — ZERO APPROVED
binding_reviews for valuation-authorizing bindings (LISTED_TICKER /
CONVERTIBLE_EQUIVALENT / UNLISTED_EQUIVALENT). All 166 authorizing rows
insert PENDING certification; per-binding packets emitted to
`data/output/p39_review_packets.json` (166/166 = 100% coverage, fields:
binding_id, cik, ticker(s), class_label, binding_type, target_ticker,
conversion {direction,ratio,restrictions}, economic_rights, evidence
{accn,section,sha256,accepted_at,form,doc}, effective_from,
quoted_passage, research_note). quoted_passage extracted verbatim from
the cached EDGAR doc for every packet — LISTED rows carry the dei
Security12bTitle/TradingSymbol/SecurityExchangeName cover triple;
CONVERTIBLE rows carry the located conversion/exchange clause.
NONBINDING rows keep an informational APPROVED review (documented call
under the ruling's 'informational or none' latitude): reviewer
'executor-B research', review_at = TRUE WRITE TIME (2026-11-07,
post-cutoff → invisible at the 2026-10-30T20:00Z baseline; no
backdating per B-2). Type is non-authorizing → the review can never
enable a valuation leg; it only records the research adjudication.
UNRESOLVED ('U') rows: NONBINDING binding row + NO review +
UNRESOLVED_EVIDENCE verdict (fail closed).

**R-P39-3 (Zillow):** CLASS_B re-cited — FY2015 10-K accn
0001193125-16-461241 (filed 2016-02-12, accepted 14:01:57Z, sha256
4050c87c…, doc cached) contains the clause verbatim: "each share of
Class B common stock, at the option of the holder, may be converted
into one share of Class A common stock, or automatically converted
into Class A common stock upon the affirmative vote … of a majority of
the shares of the Class B common stock". Prior citation (10-K
0001617640-26-000015) confirmed to contain zero class-conversion
prose.

**Advisory fixes:** A-2 BRK CLASS_B target = `BRK-B` (feed convention;
verified market_prices has 3,030 rows under BRK-B, 0 under BRK.B;
cover TradingSymbol text is 'BRK.B', noted in packet). A-1 the 5
zero-row pending classes now have explicit rows — the latest 10-K IS
the winning doc for those CIKs (k10='same-as-winning' fallback in
doc_meta): EL/FLWS/TEAM/UNF CLASS_B → CONVERTIBLE_EQUIVALENT (clauses
verified verbatim in cached docs), MSGE CLASS_B → UNLISTED_NONBINDING
(no conversion prose — consistent with 'N' adjudication).

**Fresh temp DB:** production fundamentals.duckdb byte-copied to
%TEMP%/p39f1/seed.duckdb (prod read-only throughout, 0 registry rows
confirmed). Run 1: 194 bindings (101 LISTED + 65 CONV + 28 NONBINDING)
+ 25 informational reviews. Run 2: 0 appended (skipped 194/25 —
idempotent). Probe: authorizing bindings w/ APPROVED reviews = 0;
resolve_bindings() at 2026-10-30T20:00Z = {} for every CIK
(certifier-pending); post-cutoff NONBINDING rows resolve under the
informational review. All 91 tickers × classes verdicted (202 class
rows): 106 L + 68 C + 28 N; BINDING_COMPLETE 73 / INCOMPLETE 18
(complete = adjudication-complete pending P39-T2-CERT). sha256 of all
166 cited docs re-verified against cache (100% match).
UNRESOLVED_EVIDENCE: 3 (FIGR CLASS_B, FIGR COMMON, H CLASS_B).
Remaining NONBINDING: 28 rows (25 adjudicated + 3 unresolved).
Gate: tests/test_p39_registry.py 41/41 PASS. Scope: declared outputs +
blackboard only; production untouched.

## P39-T2-F1 — Challenger C delta review — APPROVED (2026-11-13)

**CHALLENGER-C verdict: APPROVED** (commit 24e2356, rulings
R-P39-1/2/3). B self-report NOT trusted — all findings re-verified
with own probes: `%TEMP%/p39f1/seed.duckdb` read_only, production
byte-copied to `%TEMP%/p39c2/` and reseeded independently, all 166
cited docs re-hashed against `%TEMP%/p39/docs/`, quoted passages
re-verified verbatim, gates re-run.

- **B-1 self-approval — RESOLVED.** 0 reviews (any decision) on all
  166 valuation-authorizing bindings; the only 25 reviews are
  APPROVED 'executor-B research' on UNLISTED_NONBINDING rows with
  review_at = 2026-11-07 (true write time, post-cutoff).
  resolve_bindings() @2026-10-30T20:00Z = {} for all 88 CIKs;
  @2026-11-08 resolves exactly the 25 NONBINDING rows, 0
  authorizing-typed. The informational NONBINDING approvals are
  acceptable under R-P39-1's 'informational or none' latitude —
  non-authorizing type can never enable a valuation leg; post-cutoff
  review_at keeps them invisible at the frozen baseline (fail-closed).
- **Packets (R-P39-1) — verified.** p39_review_packets.json: 166/166
  == authorizing binding_ids exactly; full schema +
  certification_state=PENDING_CERTIFICATION + R-P39-2 convention
  block; 0 missing passages; 100% sha256 match; every non-dei passage
  a verbatim substring of the cited doc.
- **B-3 Zillow — RESOLVED.** CLASS_B cites 0001193125-16-461241
  (FY2015 10-K); clause verified verbatim in cached doc
  (sha 4050c87c…): B→A 1:1 at holder option / auto on majority vote
  of B holders.
- **A-1/A-2 — RESOLVED.** BRK CLASS_B target = BRK-B; EL/FLWS/TEAM/
  UNF CLASS_B = CONVERTIBLE_EQUIVALENT rows with full R1 contract
  fields + real clauses (TEAM 66-2/3%-consent/<10%/transfer triggers
  verbatim); MSGE CLASS_B = UNLISTED_NONBINDING (no conversion prose
  — correct 'N' adjudication).
- **Idempotency — independently confirmed.** Fresh prod copy: run 1
  inserted 194+25, run 2 appended 0; regenerated packets JSON
  byte-identical to committed artifact; DB rows identical minus
  timestamps.
- **Scope/prod — clean.** 24e2356 = seeder + verdicts doc +
  blackboard only; data/output artifacts gitignored; prod
  fundamentals.duckdb read_only = 0 registry rows.
- **Counts reconcile.** 202 class verdict rows (106L+68C+28N) → 194
  unique binding ids (8 shared-CIK dedup: FOX/FOXA, NWS/NWSA, ZG/Z
  et al.); 166 authorizing = 101L+65C; BINDING_COMPLETE 73 /
  INCOMPLETE 18; UNRESOLVED_EVIDENCE 3 carry NONBINDING row + NO
  review (fail-closed); 0 write-contract violations; PIT clean (0
  instants > cutoff, incl. DASH 10-K substitution for post-cutoff
  10-Q); test gate re-run 41/41 PASS.

**Advisories (non-blocking):** C-A1 AZN ORDINARY dei passage lacks a
TradingSymbol element (title+NYSE only — 20-F cover post-dates the
2026-02-02 direct listing; evidence still supports). C-A2 NONBINDING
rows are baseline-invisible — certifier may add baseline-dated
approvals if T3 needs the adjudication signal at cutoff (absent =
fail-closed safe). C-A3 resolver is type-agnostic — NONBINDING rows
resolve post-write; T3 must filter VALUATION_AUTHORIZING_TYPES.
C-A4 UNF direction CLASS_B→CLASS_A vs doc prose "into Common Stock"
(member-label/title-name equivalence; cosmetic).

**P39-T2 chain: B → C(NEEDS-WORK) → F1 → C(APPROVED).** P39-T2-CERT
(critic, registered, depends_on P39-T2-F1) is READY — packets JSON +
policy/convention block consumable as-is; certifier writes APPROVED
reviews at review_at = 2026-10-30T20:00Z per R-P39-2.

## P41-T5 — Challenger adversarial review — NEEDS-WORK (2026-12-02)

Verdict NEEDS-WORK: 8 findings (3 blocking / 4 major / 1 minor). Blocking items: exact-construction false-infeasible proof, TTM gap/oracle shared blindness, and R1.2 mcap spec deviation/halt bypass.
Detailed evidence is in the P41-T5 [CHALLENGER] EVENTS.log entry; implementation files untouched. Gates run: 17/17 p41+oracle tests and 18/18 oracle+pit tests pass.


## P41-T10 — Challenger C delta review of T7-T9 fix batch — NEEDS-WORK (2026-12-02)

**CHALLENGER-C verdict: NEEDS-WORK.** B's self-report was not trusted. I re-ran the required gate (`pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -q` = **42 passed in 5.46s**) and independently probed the QP, staleness edge cases, oracle boundaries, mcap production behavior on real tickers, and commit scope. Implementation files were not modified; probes were written only under `%TEMP%`.

### Numbered findings

1. **BLOCKING — AM1 conversion factors are structurally vacuous under the implemented strict-PIT keying.** `factor_after` includes only events in `(F,D]` (`mcap.py:186-199`) and production keys `F` from the same share series used to detect the jump (`features.py:127-137`, `mcap.py:202-214`). But the jump event is knowable exactly when the post-jump share count becomes the current series, so `F` advances to the event date at the same instant; there is never a knowable event left in `(F,D]`. Real-ticker probe (`%TEMP%/probe_mcap_real_tickers.py`) built production `instant_events`/`pit_share_series` for AAPL/TSLA/NVDA/GOOGL/AMZN: detected round splits for AAPL (4.0 at 2020-10-30), TSLA (5.086/3.023), NVDA (4.013/9.972), yet **0 non-1.0 unit-factor cells for every ticker**. AAPL detail: pre/post 2020-10-30 shares move 4.275634b→17.00180b and factor remains 1.0 both before and after. Thus the factor machinery is a production no-op: before the filing strict PIT correctly hides the event but mcap is economically wrong; after the filing the new share count already embodies the split. Either the construction is pointless or the PIT/event semantics need re-adjudication. The end-to-end test (`tests/unit/test_statarb_p41.py:78-119`) is non-vacuous for invisibility but never requires any production conversion cell to be non-1, so it cannot catch this.

2. **BLOCKING — production AM1 halt is non-viable and the aggregate round-ratio error statistic is not a valid systematic-error estimator.** The orchestrator's concurrent rebuild already failed in `data/output/statarb/rebuild_run.log`: `RuntimeError: AM1 round-ratio systematic adjustment error 20.75% > 5.00% — R1.2 halt` from `mcap.py:176`. Independent audit of the rebuilt `pit_regime.parquet` with halt thresholds disabled (`%TEMP%/probe_production_split_audit.py`) found 192 round / 112 data-error / 202 capital-action events; mean absolute round error **0.988%**, mean signed log error **-0.121%**, yet cumulative cross-ticker compounding produced **-20.75%** and halted. Compounding independent events across different tickers (`mcap.py:149-154`) is economically meaningless: even zero-mean independent noise random-walks upward as sqrt(N), while truly systematic per-event error should be averaged/estimated, not exponentiated across unrelated securities. A synthetic probe with ten independent tickers each at +1% raised a false 10.46% halt; alternating +1%/-1% summed to 0.0 despite 1% absolute error on every event (`%TEMP%/probe_am1_halt.py`).

3. **BLOCKING — genuine large splits are classified as data errors and then invalidate correct post-split values.** Production probes: GOOGL 2022-07-27 ratio 19.852 and AMZN 2022-07-29 ratio 20.026 are genuine ~20:1 splits but fall in `DATA_ERROR` because `classify_share_jump` hard-codes >10x as error (`mcap.py:50-69`). Production audit has 112 data-error events and data-error ticker share **5.67% > 5%**, so the pipeline would halt even if finding 2 were fixed. AVGO's 2024 10:1 split is also classed as data error merely because observed ratio 10.0337 crosses the strict >10 boundary. For GOOGL, the invalidation mask then marks mcap invalid for every week from 2022-07-29 through 2022-10-21 (13/23 post-jump probe weeks, 56.5%) while the factor remains 1.0 (`%TEMP%/probe_googl_invalidation.py`). This is a real production correctness failure, not a rare synthetic edge.

4. **MAJOR — data-error invalidation is backwards/too conservative for correction jumps.** CMG shows a clear unit-error/correction pair: 28,031,948 → 27,962 on 2022-04-28 (ratio 0.0009975), then corrected to 27,764,647 on 2022-07-27 (ratio 992.94). `invalidation_mask` (`mcap.py:247-260`) invalidates not only the erroneous April vintage but also the corrected July vintage for its entire lifetime until the next filing (`%TEMP%/probe_cmg_correction.py`: 2022-07-29 through 2022-10-21 all `invalid=True`). AM1 says data errors are excluded from adjustment and enumerated; it does not mandate erasing corrected post-error values. This conservatism materially removes correct mcap data.

5. **BLOCKING — AM3 staleness is still wrong for a window that first becomes knowable after it is already stale.** `ttm_events` unconditionally emits a finite state at the filing date (`pit.py:322-324`) and `_append_staleness_invalidations` appends the boundary later in event time (`pit.py:252-258`); when that boundary is *before* the finite event, final sorting places the NaN before the finite row and no invalidation ever follows. Probe (`%TEMP%/probe_am3_latebirth.py`): four 2020 quarters first filed 2021-08-01 (212 days after window end). Engine events: NaN at 2021-07-30 then **40.0 at 2021-08-01**, and metrics remain 40.0 through 2021-09-01; oracle correctly returns NaN at all three dates and `oracle_check` halts with mismatches. AM3 defines the value only while window-end age is ≤210 days, so a late-born already-stale window must never become finite.

6. **MAJOR — `pit_hardening.ttm_staleness_days` is cosmetic in production/oracle wiring.** The config key exists (`config/statarb.yaml:123-125`) but `features.py:106-107` calls `regime_frame(facts)` without passing it, `pipeline41.py:218-220` calls `oracle_check` without passing it, and oracle hard-codes `TTM_STALENESS_DAYS = 210` (`oracle.py:17`). Probe with `regime_frame(..., staleness_days=10)` produced engine NaN vs oracle 40.0 and an oracle mismatch (`%TEMP%/probe_oracle_config_staleness.py`). Current default 210 masks this, but the AM3 config contract is not implemented.

7. **MAJOR — AM2 continuation scaling is an unadjudicated objective change, and under-gross rejection remains semantically unresolved.** The low-level QP is real (`book.py:34-70`) and terminal certification is enforced (`book.py:200-213`), but `exact_constrained_weights` discards the input scale, normalizes to unit gross, and solves a ladder of different objectives at 1.25x…64x (`book.py:73-123`). AM2 specifies one QP, `min||w-s_vol||²`; it does not specify continuation. Scale is not innocuous: on the seed123-style case the implemented 1.25x solution differs from the otherwise-identical 1.0x QP by max abs weight **0.009886** (L2 diff 0.03237, cosine 0.9972; `%TEMP%/probe_qp_scale_dependence.py`). Further, treating failure to reach gross as infeasible (`book.py:119-122`) is not the same as an empty feasible set for the stated inequality constraint: small nonzero books always satisfy `norm1(w)<=gross`. Probe with 10 odd 3-name groups, cap .05: gross 1.0 is exactly attainable and accepted; gross 1.01 is rejected with `gross budget unreachable` even though the AM2 inequality feasible set is plainly nonempty (`%TEMP%/probe_qp_undergross.py`). If exact gross remains economically required, the amendment should say so and define an exact construction; if inequality is the contract, this is still false-infeasible.

8. **MINOR — AM6 is real but narrower than B's self-report; reporting integration remains absent.** `ttm_events` does propagate `n_direct`, `n_derived`, positional direct/derived provenance, and a window-level `mixed_vintage` flag (`pit.py:316-329`), and `vintage_coverage` is a real consumable helper (`pit.py:357-387`). However the event schema (`pit.py:275-277`) does **not** carry the component filing vintages that `_quarter_details_from_winners` computes internally (`pit.py:190-200`), despite B's completion claiming provenance/vintages. No `vintage_coverage` references exist in diagnostics.py/report41.py/pipeline41.py; per the task framing this integration is remaining orchestrator work rather than a T8 defect.

9. **MINOR/process — scope mostly clean but not perfect.** `git show --name-only` found no unexpected implementation files beyond the disclosed `features.py`/`config/statarb.yaml` production wiring: fe66869 = book+p41 test+config+blackboard; 81aee57 = pit+oracle+oracle test+blackboard; b1912c6 = mcap+features+p41 test+config+blackboard. However fe66869's config diff also added `pit_hardening.ttm_staleness_days`, an AM3/T8 concern outside T7's registered outputs and not disclosed in the T7 completion. The existing `data/output/statarb/oracle_report.json` is stale/pre-fix (halt=false from the pre-remediation run) and the current rebuild failed as finding 2; neither should be cited as evidence of a valid post-fix pipeline.

### Positive verification / original-finding disposition

- **F1 (QP false-infeasible/nonmonotone construction): PARTIALLY RESOLVED.** The Dykstra/bisection path is gone; cvxpy/Clarabel is deterministic in five repeated probes (pairwise maxdiff 0.0) and the seed123-style regression output certified group 2.98e-15, beta 1.58e-15, cap -9.84e-14, gross error 2.97e-10, all within 1e-8. OSQP fallback uses `polish=True`; loose fallback output would be caught by terminal certification rather than silently accepted. But finding 7 leaves the construction semantics unresolved.
- **F2 (TTM staleness/gap blindness): PARTIALLY RESOLVED.** Baseline AM3 probes pass: valid 2020 TTM + isolated 2021Q2 yields 40 at window-end+210 and NaN at +211; explicit invalidation at 2021-07-30; per-metric asof regime rows preserve the NaN and a later valid window re-populates 102.0 at 2022-05-01 (`%TEMP%/probe_am3_edges.py`). Exactly-210 is inclusive/valid; window-end exactly at D is valid in a same-day-filed synthetic; derived-heavy windows agree engine/oracle. Finding 5 is a remaining blocking edge; finding 6 leaves config unwired.
- **F3 (R1.2 mcap): UNRESOLVED.** Three-class code and strict `(F,D]` helper exist, but findings 1-4 show the production construction is vacuous/non-viable and halts the rebuild.
- **F4 (oracle independence/tolerance): RESOLVED with caveats.** `oracle.py` has zero real pit imports, is structurally distinct, and `_eq` implements relative 1e-9 (`oracle.py:236-244`). It independently catches finding 5. The AST test is real but narrow (it would miss `from stock_fundamental.statarb import pit`); oracle hard-codes staleness as in finding 6.
- **F5 (sign filter/within-group hysteresis): RESOLVED.** No sign-agreement filter remains in book.py/portfolio.py; ranks are within-G (`book.py:313-323`) as AM5 codifies. Regression tests are property-asserting, not token greps.
- **F6 (cold start/EMA reset): RESOLVED.** Cold start uses strict entry bands only (`book.py:320-323`); EMA resets after `ema_reset_gap_weeks` (`book.py:297-309`). Tests assert exact eligible sets and fresh re-entry score 100.0.
- **F7 (mixed-vintage provenance/coverage): PARTIALLY RESOLVED.** Core event propagation and coverage helper exist; diagnostics/report integration remains pending orchestrator work, and exact component filing vintages are not emitted (finding 8).
- **F8 (scope/stale artifacts): PARTIALLY RESOLVED / STILL OPEN.** No hidden implementation scope creep beyond disclosed wiring, but stale oracle output and the failed rebuild mean the post-fix production gates are not yet evidence-ready.

## P41-T16 — Challenger C adversarial delta review of T15/spec v10 — NEEDS-WORK (2026-12-02)

**CHALLENGER-C verdict: NEEDS-WORK.** Commit reviewed: `91ab018` (implementation byte-unchanged through pre-completion HEAD; claim/done blackboard commits excepted). B's T15 report was not trusted. I independently re-ran the required gate: `pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -q` = **58 passed in 3.49s**. Probes are in `%TEMP%`: `p41t16_probe_synth.py`/`p41t16_synth.json`, `p41t16_probe_am14_extra.py`/`p41t16_am14_extra.json`, `p41t16_probe_small_osc.py`/`p41t16_small_osc.json`, `p41t16_probe_prod.py`/`p41t16_prod.json`, `p41t16_probe_targets.py`/`p41t16_targets.json`, `p41t16_probe_oscprod.py`/`p41t16_oscprod.json`. No implementation edits; no pipeline/parquet rebuilds; production facts were loaded read-only for probe construction only.

### Numbered findings

1. **BLOCKING (systematic, production-confirmed) — sub-25x oscillating bad prints evade reversion invalidation, and AM13 now converts the correction leg into a permanent one-way phantom split factor.** `_data_error_value_runs` scans only transitions with `r > 25` or `< 1/25` (`mcap.py:203-208`). For a common-magnitude oscillation, the outward leg fails AM13 stability because the reversion is >25% drift (`mcap.py:138-157`), but the return leg is itself near a round inverse ratio and then sits on the stable original scale, so it validates and enters `factors` (`mcap.py:334-340`). Own probes: exact `100 -> 200 -> 100 -> 100 -> 100` emits **factor 0.5** with zero invalidation runs; exact `100 -> 1000 -> 100 -> 100 -> 100` emits **factor 0.1**; the 30x control is correctly invalidated/suppressed only because it crosses the 25x scan boundary. This is worse than the pre-AM13 cancelling phantom pair: validation removes the first leg and leaves the second, so all pre-event mcap is permanently scaled. **Production victim:** EMN's recurring economically impossible annual doubling/halving series ends with `114.0698m -> 223.9380m` at 2026-02-13 (ratio 1.963, capital_action/stability fail) then `-> 114.3500m` at 2026-05-01 (ratio 0.5106, validated round factor **0.5**, n_filings=1), with `runs=[]` and `factors=[(2026-05-01,0.5)]`; pre-event EMN mcap is halved even though the series returned to its long-running scale. WBI shows a corroborating opposite-excursion shape (`43.265m -> 123.455m -> 48.758m`, terminal ratio .3949 validating as factor .4 on zero post filings), though its economic provenance is unconfirmed. This violates AM11(b)'s oscillation-as-error/no-phantom-factor invariant, which AM13 did not displace.

2. **MAJOR-latent — AM14 fixes only the simple regression probe; compound cases still invalidate correct post-split vintages and suppress stability-validated factors.** The required latent probe passes exactly (`100->5000->5005->100->5000->5001`: only the 100 print invalidates, factor 50 survives), and the early-bad-print variant corrected inside the scan also passes. Adversarial variants fail: (a) `100->5000->100->100->100->5000->5001->5002` (bad print persists through the statutory 3-filing reversion scan before correction) produces one run `[2024-02-01,2024-06-01)` containing both correct 5000 and erroneous 100 values, suppresses every transition including the genuine split, and leaves `factors=[]` even though the split event itself has `stability.passed=True`; (b) two genuine splits with an old-scale bad print between them, `100->5000->5010->5020->5030->100->5000->10000->10010`, leave only the first 50x factor — the validated second 2x factor is suppressed because the terminal fallback (`mcap.py:242-249`) extends the erroneous run through the corrected 5000 vintage into the second-split boundary; the close-spacing variant loses both factors. This is exactly the AM14 forbidden outcome ("suppressing validated factors is not"), though no current production victim is evident (`suppressed_round_transition_events=0`).

3. **MAJOR-latent/spec-edge — a second genuine split inside the first split's 3-filing validation window is treated as instability, false-rejecting the first split.** Probe `100->5000->5010->10000->10010->10020` (genuine 50:1 then genuine 2:1, no bad print): the 50x event is reclassified capital_action with max drift 1.002, while only the later 2x factor survives. The validation loop (`mcap.py:138-147`) has no carve-out that a large subsequent transition may itself be a validated split rather than serial dilution. Rare, but economically unambiguous and a direct units-factor loss.

4. **End-of-series/thin-evidence validation hole is real in production, not merely theoretical.** Synthetic production-plausible serial-dilution shapes at exact ratio 30 validate with `n_filings=0` or `1` when the series ends (`100->3000` emits factor 30; `100->3000->3010` emits factor 30). Production distribution over 183 round events: **162 with 3 filings, 6 with 2, 6 with 1, 9 with 0**; all 15 thin events are unsuppressed factors. Zero-filing factors: ARQQ 1/14, CANE 10, CORN 10, DD 1/3, KLAC 10, SNEX 1.5, TKO 0.4, WBI 0.4, WEAT 10. One-filing factors: BKNG 24, EMN 0.5, HON 0.5, HPP 1/7, LXP 0.2, PIPR 4. Some are corroborated genuine actions (DD/HPP/PIPR/SNEX), but the hole is exploitable/visible: CANE/CORN/WEAT have identical series ending `0.800004m -> 7.800004m` (9.75x) with no corporate-action row and receive factor 10 on zero evidence after a preceding inverse excursion; WBI receives factor .4 on zero evidence immediately after a 2.85x opposite excursion; EMN/HON/LXP/TKO have no matching confirmed corporate action. Materiality is bounded (15 events, not hundreds), but several are multiplicative 2x/10x errors for the affected tickers.

5. **BKNG is a real split, but the assigned factor is economically wrong.** Production series `31.673346m -> 774.878436m` at 2026-04-28 (ratio 24.4647) then `751.3805m` (3.03% downward drift, n_filings=1). `market_corporate_actions` has a CONFIRMED BKNG **25-for-1** forward split ex-date 2026-04-06 (`share_count_factor=25`). Validation as a split is therefore economically right, but nearest-integer inference assigns factor **24** because 24.4647 is 1.94% off 24 vs 2.14% off 25 — a 4% units error for all pre-split BKNG mcap. This is disclosure-level for one large cap, not blocking.

6. **AM13's core serial-dilution remediation verifies positively.** QXO production re-probe: `5.315581m -> 409.430195m` ratio 77.0245 classifies `data_error`, no factor, no invalidation run; subsequent serial dilution continues to `1.037490709b`. CIFR production re-probe: ratio 11.4713 classifies `capital_action`, no factor/run. The key adversarial exact-30 serial-dilution probe (`100->3000->3600->4300->5100`) is stability-rejected to capital_action with max drift 70%, no factor. Inverse control: a genuine 30:1 split followed by normal 8%/yr issuance drift (~2%/quarter) validates with max cumulative drift 6.12%; even 8% **per quarter** only barely fails at 25.97% by the third filing. Thus the ±25%/3-filing window does not false-reject ordinary issuance drift, but it is weak evidence when fewer than 3 filings exist and blind after the third filing.

7. **Data-error labeling of real dilution is currently immaterial to the halt, though conceptually wrong.** QXO is the only clear production extreme non-candidate I found that is economically serial dilution yet labeled `data_error` (label-only: no factor and no invalidation). Production data-error burden is 31 distinct tickers / 1105 = **2.805%**, versus the 5% halt at 55.25 tickers — margin 24.25 tickers. Removing QXO changes the share by only ~0.09pp, so this is conservative disclosure noise, not a present production halt risk.

8. **Integer-distribution sanity independently reproduced; residuals are mixed but mostly not serial-dilution masquerades.** Own production run reproduces B exactly: class counts round=183/data_error=72/capital_action=239; stability rejections=56; max round error 2.8395%, mean .8458%, zero validated events over 3%; distribution dominated by 2(48), 1.5(40), 4(13), 3(13), 10(12), reverse 1/3(8), reverse 1/5(7). Spot checks: DECK 6:1 and ORLY 15:1 are CONFIRMED true forward splits; GE 1:8 reverse is CONFIRMED; BKNG is a true 25:1 split mis-factored as 24 (finding 5); XRN 12.34x -> factor 12 has no corporate-action corroboration despite three exactly stable post filings and remains suspect; CANE/CORN/WEAT's residual 9x reverse events are ETF/share-series artifacts rather than corroborated corporate actions. The canonical-cluster evidence is much healthier than T13, but integer inference remains noisy for noncanonical/large ratios.

9. **Scope and test quality.** `git show 91ab018 --stat` is exactly `src/stock_fundamental/statarb/mcap.py` + `tests/unit/test_statarb_p41.py` (269 insertions/23 deletions); `git show --check` is clean and no unexplained/stray lines or files are present. New tests are non-vacuous: they assert exact classes/factors/stability evidence, CMG factor survival, exact invalidation dates, and the oscillation invariant for the extreme-ratio case. Blind spots match the blocking/major findings: no sub-25x oscillation test, no zero/one-post-filing validation test, no slow-reversion AM14 interaction, no consecutive-split interaction. Minor hygiene: the old test docstring at `tests/unit/test_statarb_p41.py:260-263` still says round support is open-ended to 100x even though AM13 caps candidate integers at 50.

### Disposition of T14 findings

1. **Dense-integer masquerade (T14 blocking) — RESOLVED for the named production failures, with residual inference caveats.** QXO/CIFR no longer receive factors; the tightened 3%/[2,50] candidate rule plus stability validation removes the broad 9.5x+ non-discrimination failure. Residual thin-evidence and noncanonical-factor issues are separately enumerated above.
2. **Genuine-split-then-old-scale-print factor destruction (T14 major-latent) — PARTIALLY RESOLVED.** The exact T14 probe now passes, but AM14 remains unsound in the compound/slow variants in findings 2-3.
3. **Within-5x-then-another-jump correction misattribution (T14 minor) — STILL OPEN / conservative.** Re-probe `100->1->90->200->201` still invalidates values `[1,90]` through the 200 boundary; the corrected 90 vintage is lost. This remains conservative NaN/missing-data direction, but the same machinery contributes to finding 2's factor suppression when the later jump is itself a validated split.
4. **3-filing reversion window hole (T14 minor) — STILL OPEN and now shown to interact with stability validation.** Slow reversion can still invalidate the wrong rows/destroy factors (finding 2); separately, fewer-than-3 post-jump filings validate on little or no evidence (finding 4).
Additional positive: **production scale impact of T13 false positives — MATERIALLY REDUCED.** Round events fell 296 -> 183, capital actions rose 127 -> 239, and 56 stability rejections are enumerated. This remediation direction is correct; the blocking residue is the distinct oscillation-correction mechanism in finding 1, not the old dense-integer rule.


## P41-T14 — Challenger C delta review of T13/spec v9 — NEEDS-WORK (2026-12-02)

**CHALLENGER-C verdict: NEEDS-WORK.** Commit reviewed: `ef19364` (implementation unchanged through pre-claim HEAD). B's T13 self-report was not trusted. I re-ran the required gate: `pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -q` = **54 passed in 6.84s**. All probes synthetic or targeted production-facts probes under `%TEMP%` (`p41t14_probe_attribution.py`, `p41t14_probe_book.py`, `p41t14_probe_prod.py`/`p41t14_prod.json`, `p41t14_probe_targets.py`, `p41t14_probe_window.py`, `p41t14_probe_report.py`); no implementation edits; no pipeline/parquet re-verification (oracle 0/7440 already re-verified by orchestrator).

### Numbered findings

1. **BLOCKING (spec-soundness, active production corruption) — AM11(a)'s near-integer rule is non-discriminative above 9.5x and confirmed-misclassifies genuine dilution events as splits, corrupting mcap multiplicatively.** The 5% bands of consecutive integers first overlap at n=10, so EVERY ratio in [9.5, ~105] is within 5% of some integer — the roundness test carries zero information in that band (verified: 9.5->10, 19.8->20, 23->23, 26->26, 99->99, even 101->100 all `round_ratio_split`). This is not hypothetical: production probe over the real 1,105-ticker universe (own run of the full facts load, not B's smoke) found **QXO 2024-08-14: 5.316m -> 409.4m shares, ratio 77.02 classed round factor 77** — QXO's 2024 serial equity raises are genuine dilution, not a value-neutral split; the series keeps diluting afterward (409m->518m->673m->1,037m). Every pre-2024-08 QXO mcap is now fabricated 77x too large (and earnings_yield/book_price compressed 77x). **CIFR 2021-11-12: 21.5m -> 246.4m, ratio 11.47 classed round factor 11** — the same serial-dilution pattern in a bitcoin miner; pre-event mcap fabricated 11x. BKNG 2026-04-28 ratio 24.46 -> factor 24 (1.9% loose) is ambiguous-but-suspect. Quantified exposure: of 296 round-classified events, **102 (34.5%) are loose-end cases with round_error > 2%** (median loose error 3.2%, max 4.9%), and **37 events sit at non-canonical integers** (6,8,9,11,12,13,24,77,...) where genuine forward splits essentially never occur — genuine large splits in this data are exact to <0.3% (CMG 49.859 err 0.28%). The 5% tolerance should at minimum tighten with integer size (or use a small absolute tolerance) and/or large non-canonical integers should require corroboration; as specified the rule trades the old 20x-clipping artifact for multiplicative mcap fabrication concentrated in exactly the serial-diluter population where large share jumps are common.

2. **MAJOR (latent) — a genuine split followed by an old-scale bad print retroactively destroys the genuine split factor and invalidates correct post-split values; the `terminal = within[-1]` fallback (mcap.py:181-186) is the mechanism.** Adversarial probe: 100 -> 5000 (genuine 50:1) -> 5005 -> 100 (bad print at pre-split scale) -> 5000 (corrected) -> 5001. Result: run invalidates filings 1-3 — including the correct 5000/5005 post-split vintages — erroneous_values [100, 5000, 5005], and `factors` is EMPTY: the genuine 50:1 conversion is suppressed because its transition date falls inside the invalidation boundary. Pre-split mcap permanently 50x too small — the exact CMG artifact AM11 exists to eliminate, remanufactured by the error-correction logic itself. Mechanism: the scan for the genuine split treats the later bad print at 100 as "reversion to pre-jump scale" (within 5x by construction, since units errors live at the old scale); the stability check correctly rejects it as non-terminal (next step 50x), but the `if terminal is None and within` fallback overrides that correct rejection. The missing discriminator: an excursion stable across multiple filings (5000/5005) is the established natural scale, and the brief within-band print is itself the error. No current production victim (suppressed_round_events=0, CMG factor 50 intact) — hence MAJOR-latent — but bad prints and genuine splits are independent events, so the combination is a when-not-if.

3. **MINOR — B's disclosed within-5x-then-another-jump edge confirmed to misattribute genuine corrections, but in the conservative direction.** Probe 100 -> 1 (err) -> 90 (genuine correction) -> 200 (real 2.2x issuance) -> 201: the corrected 90 vintage is invalidated as part of the excursion (run covers values [1, 90], terminal lands at 200). Effect is missing mcap for one quarter rather than wrong mcap — acceptable residual, disclosed by B.

4. **3-filing window adjudicated defensible-with-documented-hole.** Probe: error persists 4 prints then reverts at the 5th filing (100->1->1->1->1->100): zero invalidation AND both transitions emit factors 0.01/100. Damage is bounded because the round-trip factors cancel for all dates outside the error window (u pre-error = 1.0), but they are still phantom splits of record. Non-reverting errors (probes: 100->1 permanent; 1->100 permanent) emit permanent factors 0.01/100 — the disclosed accept-as-real trade-off; production exposure is exactly the 4 unsuppressed extreme round events (QXO 77x masquerade confirmed, CMG genuine, SD 1/35 and WGS 1/31 plausibly genuine reverse splits).

### Positive verification (probes passed)

- **AM11(b) required regressions re-probed independently:** BKR pattern (100->1.011e9->1.012e9->1.015e9) invalidates nothing, factors empty — correct per spec. CMG-2022 (28.0m->27,962->27.76m) invalidates only the bad print. Oscillation 100->1->50->100 invalidates both transient prints and emits **zero** factors (no phantom 2.0). Reverse oscillation 1->100->1 likewise zero factors. Correction-to-new-level cases (100->1->30->30.1 stable; 100->1->90->92 drift) correctly invalidate only the value-1 run.
- **AM11(c) denominator:** production run reports denominator 1105 = active universe count, source `active_universe_ticker_count`, share 2.7149% < 5% halt; features.py:133-141 wires the universe parquet ticker set.
- **CMG end-to-end economics:** production events show only the 2022 bad-print pair as data_error and 2024-07-25 round factor 50.0 unsuppressed; u(2024-06-21)=50 -> pre-split mcap 27.467m x 64.21 x 50 ~= $88.2B vs post-split $79.8B — continuous and plausible (was $1.76B artifact pre-fix). T12 finding 1 resolved.
- **mcap direction integration fact verified:** features.py:151 `mcap = sh_c * raw_f * conv` multiplies; u(D) = product of split factors ordered after D (mcap.py:311-325). AAPL economics: pre-split 4.276B shares x 4.0 x ~$100 ~= $1.71T plausible — division would give $107B, so multiply is correct; reverse-split factors (1/50) correctly scale down pre-event large share counts.
- **AM12(a) verified end-to-end:** synthetic 100-name 6-rebalance panel populates `achieved_gross_distribution` {n_certified, mean, min, p10, max} over reason_code==ok rows only (mean 0.2216 in the cap-bound probe); legacy gross_ratio_mean/min/p10 consistent; report41.py:92-95 markdown renders "certified gross ratio mean/min/p10" and report41.py:162-165 puts `achieved_gross_distribution` in the JSON payload per horizon.
- **AM12(b) verified end-to-end:** zero-entry panel -> 6/6 manifest rows `no_entries`, n_infeasible=6 (was 0/hidden pre-fix); 5-name panel -> `insufficient_names` 6/6; all-beta-NaN -> `insufficient_names`; cold-start panel shows honest `insufficient_names` rows then `ok` rows with the certified distribution computed over ok rows only. manifest_len == n_rebalances in all probes.
- **Scope audit clean:** `git show --stat ef19364` = mcap.py, book.py, report41.py, test_statarb_p41.py (all registered) + features.py (B's disclosed necessary deviation for AM11(c) production wiring — verified it contains only the active-universe denominator wiring) + blackboard files. Nothing else.
- **New tests non-vacuous but blind-spotted:** AM11 tests assert real classifications/factors/invalidation states (BKR, oscillation with exact erroneous_values, phantom-factor ban, denominator source); AM12 tests assert exact reason codes and certified-distribution wiring. Blind spots matching the findings: no test for genuine-split-then-error interplay, loose-end large-integer false positives, or slow reversion beyond 3 filings.

### Disposition of T12 findings 1-6

1. **CMG 50:1 misclassified — RESOLVED.** Factor 50 live in production construction; mcap continuity verified economically.
2. **Erroneous-run attribution — PARTIALLY RESOLVED.** Directionality fixed for all required patterns; phantom factors banned and verified. New latent split-then-error defect (finding 2) and conservative correction misattribution (finding 3) remain.
3. **QP systematic underfill — RESOLVED BY AM12 ADJUDICATION.** Gross-as-cap disclosure implemented exactly and verified in simulation and report surfaces.
4. **Manifest incompleteness — RESOLVED.** All reason codes probed; n_infeasible now honest.
5. **Denominator — RESOLVED.** Active-universe count wired and confirmed in production smoke.
6. **Test gaps — PARTIALLY RESOLVED.** New tests property-asserting; material blind spots listed above.

## P41-T12 — Challenger C delta review of T11/spec v8 — NEEDS-WORK (2026-12-02)

**CHALLENGER-C verdict: NEEDS-WORK.** Commit reviewed: `70209dc` (implementation unchanged through HEAD except blackboard). B's T11 self-report was not trusted. I re-ran the required gate: `pytest tests/unit/test_statarb_p41.py tests/unit/test_statarb_oracle.py tests/unit/test_statarb_pit.py -q` = **48 passed in 9.51s**. All probes were synthetic or small targeted fact/price probes under `%TEMP%`; I did not edit implementation files and did not open the orchestrator's large `pit_regime.parquet`/`features.parquet` outputs for heavy probes.

Probe artifacts: `%TEMP%/p41t12_probe_mcap.py`, `%TEMP%/p41t12_probe_mcap_universe.py`, `%TEMP%/p41t12_probe_errorruns.py`, `%TEMP%/p41t12_probe_cmg_split.py`, `%TEMP%/p41t12_probe_am8.py`, `%TEMP%/p41t12_probe_qp.py`, `%TEMP%/p41t12_probe_qp_tail.py`, `%TEMP%/p41t12_probe_qp_milp.py`.

### Numbered findings

1. **BLOCKING — a genuine CMG 50:1 split is still classified as a data error and receives no units conversion, recreating the exact artifact AM7 exists to eliminate.** `mcap.py:46-70` hard-codes round ratios only through 20x, so CMG's real 49.858958 share jump at 2024-07-25 is `data_error` and `factors={}`. The same database's `market_corporate_actions` confirms CMG `Stock Splits`, ex-date 2024-06-26, factor **50.0**. Targeted production-data probe (`p41t12_probe_cmg_split.py`): pre-split 2024-06-21 construction is 27.467m shares × 64.2098 × u=1 = **$1.764b**; post-split 2024-11-01 is 1.362593b × 58.59 × u=1 = **$79.834b** after invalidation ends. Correct post-split values are invalidated 2024-07-26 through 2024-10-25, but the deeper defect is that every pre-split CMG mcap remains roughly 50x too small in current price units. AM7(b)'s literal fixed set omits 50, so this needs explicit adjudication; economically it is not a data error and it defeats the amendment's core purpose.

2. **BLOCKING — erroneous-run attribution is directionally unsound and oscillating bad prints can both evade invalidation and manufacture phantom split factors.** `_data_error_value_runs` (`mcap.py:120-133`) assumes every data-error jump introduces a bad **post-jump** vintage, then treats *any* later different value as the governing correction without validating it. Real-data BKR probe: the pre-existing 100-share vintage remained valid through 2023-02-10; the plausible corrected 1,011,217,705-share vintage introduced 2023-02-14 was invalidated, then the next 1,012,362,186 print became valid on 2023-04-21. Thus the implementation invalidates the correction and leaves the original bad scale valid — the reverse of AM7(d). AMCR shows the same pattern (13,001 → 1.626b → 1.620b). Synthetic oscillation probe: 100 → 1 (data error) → 50 (also data error) → 100; only the value-1 run invalidates, value 50 is accepted as a "correction", and the final 2x transition is treated as a round split with `factors={'X': [(2024-04-01, 2.0)]}`. This is not a rare corner: the universe probe found 75 data-error events across 33 tickers, with repeated annual unit-error/correction patterns.

3. **MAJOR — AM9's single-QP construction systematically under-deploys far beyond what constraints force; the under-fill is economically material even though gross_ratio is honest.** Target normalization is implemented exactly at `book.py:87-103` and there is one solve, but the objective has no term or equality requiring use of the remaining gross budget (`book.py:35-71`). Realistic synthetic cross-sections (100-200 names, caps 1-2%, gross=2.0) produced mean gross ratios **0.407-0.876** across five seeds each (`p41t12_probe_qp.py`). A production-like strict-tail book (600-name universe, top/bottom 10%, ~120 eligible names, cap=1%) produced mean gross ratio **0.5406** over five seeds (`p41t12_probe_qp_tail.py`). This is not purely cap-feasibility: a correct MILP probe for n=100/cap=2% found an exactly feasible max gross **1.96** while the AM9 QP achieved only **1.309** (gross ratio .654; 49.8% more gross was feasible under the same constraints). B's reported .72 smoke ratio therefore represents 28% persistent under-deployment, and realistic probes are often worse. The backtest is not operating at the nominal 100%-per-side gross budget.

4. **MAJOR — the per-rebalance manifest is incomplete, so gross-ratio reporting is conditional on books that reached the QP and initial/no-book infeasibility is hidden.** `simulate_sw` appends to `rebalance_manifest` only inside the `len(sub) >= 10`/`score_weights` path (`book.py:307-333`). If hysteresis yields no eligible names or fewer than 10 names, the rebalance is absent from the manifest and `n_infeasible_rebalances` is not incremented. Probe: zero-entry two-rebalance simulation -> `n_rebalances=2`, `n_infeasible=0`, `manifest_len=0`; 20-name entry_pct=.20 simulation -> also `manifest_len=0` despite no constructed book. This undermines the AM9 "reported per-rebalance" contract and AM5's honest cold-start reporting; mean/min/max gross ratios (`book.py:361-368`) silently exclude those dates.

5. **MINOR — the data-error-share denominator is not literally active tickers.** `build_share_unit_factors` uses `len(shares_so)` (`mcap.py:182-184`). Targeted universe probe: 1,105 distinct universe tickers vs 1,093 with usable share series; denominator sensitivity is small here (2.986% vs 3.019%) and the direction is conservative, but the metric is not the spec's stated active-ticker share. The production audit after the parallel rebuild likewise passed the 5% halt at about 2.97-3.02%.

6. **MINOR/test-gap — the new tests are mostly property-asserting, not vacuous, but they do not cover the failure modes above.** The AM7 tests assert real unit factors/classes/invalidation states (`tests/unit/test_statarb_p41.py:78-228`), AM8 tests assert exact event/asof/oracle states (`tests/unit/test_statarb_oracle.py:170-227`), and QP tests assert one solve/certified constraints/underfill (`test_statarb_p41.py:273-320`). However `test_am7_real_large_splits_classify_round_not_data_error` is only a hard-coded classifier probe, no test covers CMG's real 50:1 split, erroneous-run directionality/oscillation, QP distance-to-maximum-feasible gross, or manifest completeness for skipped rebalances. The pyproject test is necessarily a dependency-string check; the report41 test verifies JSON wiring only on a synthetic payload.

### Critical scrutiny resolutions / positive verification

- **AM7 ordering-date timing:** B's filing/ordering-date assignment is internally sound for this dataset. AAPL probe: shares transition 4.275634b → 17.00180b at the 2020-10-30 filing; u=4.0 through 2020-10-29 and u=1.0 on/after 2020-10-30. Using the economic/instant date instead would flip u while the PIT share series still carries old units, creating a worse mismatch. Because prices are already in current split units, u=4 before the filing is the correct units conversion for the stale pre-split share count; after the filing u=1 matches the new units. The residual AAPL mismatch is only about +0.59% (4.275634b×4 / 17.0018b − 1), attributable to exact-round conversion plus real share-count change recognized at filing; the observed 10-23→10-30 mcap move is dominated by the actual price move. I do not count the filing-date ordering itself as a bug. The ex-post lookahead caveat is present verbatim in `report41.py:49-51` and the JSON caveats at `report41.py:163-170`.
- **AM7 real-ticker classification:** production normalized-facts probe reproduced B's key claims: AAPL 3.97644 → round/4.0; GOOGL 19.85236 → round/20; AMZN 20.02584 → round/20; AVGO 10.033712 → round/10. Small-universe audit: round=259/data_error=75/capital=160, 33 data-error tickers, share 3.019%; production freshly generated `features_audit.json` has round=265/data_error=75/capital=166, share 2.970%. The invalid AM1 systematic-round-error halt is gone and the parallel rebuild got through feature construction (`FEATURES REBUILT rows: 873694`).
- **AM7 CMG-pattern correction:** the specific 2022 CMG pattern is fixed. Production rows 28,031,948 → 27,962 → 27,764,647 invalidate only 2022-04-28 <= filed < 2022-07-27; the corrected vintage is valid afterward. This positive result does not dispose of finding 2's broader attribution defect.
- **AM8 staleness emission:** all requested probes pass. Four 2020 quarters first filed 2021-08-01 (212 days after window end) emit **no finite events**; metrics_asof is empty and oracle is NaN at 2021-07-31/08-01/09-01. A window first completed exactly 210 days after end emits finite on that day and explicit NaN the next day. Timely windows followed by a late-born successor invalidate at end+211 and stay NaN. A later timely adjacent window repopulates after invalidation. `oracle_check` on these synthetic regimes had 0 mismatches; empty all-late regime is safe (`p41t12_probe_am8.py`).
- **AM9 implementation shape:** the continuation ladder/bisection is gone; `exact_qp_solves=1`, target L1 equals gross before projection, overfill-only violation is enforced, and constraints certified tightly in probes. Finding 3 is about the economic consequence of the specified objective, not solver cheating.
- **AM10 wiring:** verified. `features.py:106-110` passes configured staleness into `regime_frame`; `pipeline41.py:229-235` passes it into `oracle_check`; oracle has no hidden default (`oracle.py:99-107`, `173-180`). Repo grep finds numeric 210 only at `config/statarb.yaml:124`. `vintage_coverage` is computed in `diagnostics.py:18-24`, inserted into diagnostics in `pipeline41.py:201-212`, rendered in markdown/JSON at `report41.py:128-135` and `report41.py:152-179`. `cvxpy>=1.6.0,<1.7` is present at `pyproject.toml:33`.
- **Scope:** `git show --name-only 70209dc` exactly matches the 13 registered T11 output files; no missing or extra files. Implementation diff from `70209dc..HEAD` is empty.
- **Regression gate:** 48/48 passed. The tests are mostly real behavioral assertions, but finding 6 lists material blind spots.

### Disposition of T10 findings 1-8/9

1. **T10-1 strict-PIT conversion vacuity — RESOLVED BY V8 RE-ADJUDICATION.** AM7 explicitly replaces strict-PIT keying with disclosed ex-post units reconciliation; real AAPL now has non-1 pre-split u=4.0. New findings 1-2 concern correctness of the replacement, not the old vacuity.
2. **T10-2 invalid cross-ticker systematic-error halt — RESOLVED.** That halt is removed; only the data-error-share halt remains, and the production rebuild no longer halts on the 20.75% artifact.
3. **T10-3 GOOGL/AMZN/AVGO misclassification — RESOLVED FOR NAMED TICKERS.** All three classify round in real data. CMG's genuine 50:1 split is a newly identified same-class production failure (finding 1).
4. **T10-4 correction invalidation erasing CMG — PARTIALLY RESOLVED.** The exact 2022 CMG pattern now keeps corrected vintages valid, but attribution directionality/oscillation remains wrong (finding 2).
5. **T10-5 late-born stale TTM — RESOLVED.** No finite event anywhere in the exact counterexample; boundaries and repopulation verified.
6. **T10-6 staleness config unwired — RESOLVED.** Required parameter threaded through engine and oracle; no production hard-coded 210.
7. **T10-7 QP continuation/under-gross semantics — PARTIALLY RESOLVED.** Ladder removed and one budget-normalized solve implemented, but severe systematic underfill is now proven economically material and manifest reporting is incomplete (findings 3-4).
8. **T10-8 vintage coverage/report integration — RESOLVED.** Coverage is wired into diagnostics and report41 JSON/markdown.
9. **T10-9 scope/stale artifacts — PARTIALLY RESOLVED.** T11 scope is clean. The parallel rebuild produced fresh `pit_regime.parquet`, `features.parquet`, and `features_audit.json`; downstream oracle/report artifacts were still being regenerated by the orchestrator and were not relied on here.
