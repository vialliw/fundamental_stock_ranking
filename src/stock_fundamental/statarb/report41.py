"""P4.1 — verdict report writer: correctness + diagnostics + portfolio +
oracle + experiments + verdict section."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np


def _fmt(v, pct=False):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "n/a"
    return f"{v*100:.2f}%" if pct else (f"{v:.4f}" if isinstance(v, float) else str(v))


def _jsonable(obj):
    """Recursively convert report payloads to strict-JSON-safe values."""
    if obj is None or isinstance(obj, (str, int, bool)):
        return obj
    if isinstance(obj, float):
        return obj if np.isfinite(obj) else None
    if isinstance(obj, np.generic):
        return _jsonable(obj.item())
    if isinstance(obj, np.ndarray):
        return [_jsonable(x) for x in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(x) for x in obj]
    if hasattr(obj, "isoformat"):
        try:
            return obj.isoformat()
        except Exception:
            pass
    return str(obj)


def _read_json_artifact(path: Path):
    """Read an optional artifact; malformed existing artifacts fail closed."""
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"corrupt P4.1 report input artifact: {path}") from exc


def load_persisted_step_artifacts(cfg: dict, results: dict) -> dict:
    """Merge small pipeline-step JSON artifacts into report inputs.

    In-memory same-invocation results win.  This is the cross-invocation
    contract that lets ``report`` run after ``backtest``/``portfolio``/
    ``knowledge_lag`` in a separate process without dropping the R3.6 or
    validation tables from the final verdict report.
    """
    merged = dict(results)
    out_dir = Path(cfg["paths"]["out_dir"])

    bt_art = _read_json_artifact(out_dir / "backtest_results.json") or {}
    if bt_art and bt_art.get("artifact_schema") != "p41_backtest_results_v1":
        raise ValueError("backtest_results.json has unsupported artifact_schema")
    for key, entry in (bt_art.get("results") or {}).items():
        try:
            h_s, model = str(key).split("|", 1)
            h = int(h_s)
        except Exception:
            continue
        if (h, model) not in merged and isinstance(entry, dict) and "checks" in entry:
            merged[(h, model)] = {"checks": entry["checks"]}

    pf_art = _read_json_artifact(out_dir / "portfolio_comparison.json") or {}
    if pf_art and pf_art.get("artifact_schema") != "p41_portfolio_comparison_v1":
        raise ValueError("portfolio_comparison.json has unsupported artifact_schema")
    if merged.get("portfolio") is None and isinstance(pf_art.get("portfolio"), dict):
        pf = {}
        for h, cmp_ in pf_art["portfolio"].items():
            if not isinstance(cmp_, dict):
                continue
            try:
                hk = int(h)
            except Exception:
                hk = h
            cmp2 = dict(cmp_)
            diag = dict(cmp2.get("new_book_diag") or {})
            if "achieved_gross_distribution" not in diag and cmp2.get("achieved_gross_distribution") is not None:
                diag["achieved_gross_distribution"] = cmp2["achieved_gross_distribution"]
            cmp2["new_book_diag"] = diag
            pf[hk] = cmp2
        if pf:
            merged["portfolio"] = pf

    kl = merged.get("knowledge_lag_sensitivity")
    if kl is None:
        kl_art = _read_json_artifact(out_dir / "knowledge_lag_sensitivity.json")
        if isinstance(kl_art, dict) and kl_art.get("artifact_schema") == "p41_knowledge_lag_sensitivity_v1":
            kl = kl_art
            merged["knowledge_lag_sensitivity"] = kl
    if kl is not None and merged.get("diagnostics") is not None:
        dg = dict(merged.get("diagnostics") or {})
        dg.setdefault("knowledge_lag_sensitivity", kl)
        merged["diagnostics"] = dg
    return merged


def write_report41(cfg: dict, results: dict) -> Path:
    from .experiments import compute_verdict
    results = load_persisted_step_artifacts(cfg, results)
    lines = [
        f"# P4.1 CSER3-remediation verdict report — {date.today().isoformat()}",
        "",
        "**Disclosures:** surviving-liquid universe (no delisted constituents); "
        "industry membership approximated by current SIC (drift unbounded); "
        "no borrow data; 8-K earnings releases precede 10-Q/10-K filings — "
        "filed-date knowledge is delayed by days-to-weeks (under-measures "
        "fundamentals, misaligns event windows); flight-missing tickers absent. "
        "AM7 methodological caveat: mcap uses split-unit information technically "
        "unavailable at D, with zero predictive content, in exchange for eliminating "
        "artifactual k× size-feature discontinuities.",
        "",
    ]

    # correctness fixes evidence
    audit_p = Path(cfg["paths"]["out_dir"]) / "features_audit.json"
    if audit_p.exists():
        audit = json.loads(audit_p.read_text())
        lines += ["## R1 correctness evidence", "", "```json",
                  json.dumps(audit, indent=2, default=str)[:2000], "```", ""]

    # backtest table
    bt = {k: v for k, v in results.items() if isinstance(k, tuple)}
    if bt:
        lines += ["## Corrected backtest (post R1 fixes)", "",
                  "| horizon | model | IC | t(iid) | t(NW) | netSharpe1x | grossSharpe | cost drag/yr | breakeven bps |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for (h, m), res in sorted(bt.items()):
            c = res["checks"]
            lines.append(
                f"| {h}d | {m} | {_fmt(c['ic_mean'])} | {_fmt(c['ic_tstat'])} | "
                f"{_fmt(c.get('ic_tstat_nw'))} | {_fmt(c.get('sharpe_1x'))} | "
                f"{_fmt(c.get('sharpe_gross'))} | {_fmt(c.get('cost_drag_pct_yr'))}% | "
                f"{_fmt(c.get('breakeven_cost_bps_side'))} |")
        lines.append("")

        # AM18 explicit validation-window disclosure.  The strict row rule —
        # not merely calendar feature-date filtering — governs every reported
        # validation metric in backtests, diagnostics, portfolio comparison,
        # and experiment gates.
        first = next(iter(bt.values()))["checks"]
        lines += ["## validation window and holdout discipline", "",
                  f"- locked holdout start: {first.get('holdout_start')}",
                  "- validation row rule: a row is validation iff its label exit is strictly before the locked holdout start",
                  "- metrics are computed fresh after masking; prediction caches are prediction-only and metric-free",
                  ""]
        rows = []
        for (h, m), res in sorted(bt.items()):
            c = res["checks"]
            rows.append(f"| {h}d | {m} | {c.get('validation_feature_date_min')} .. {c.get('validation_feature_date_max')} | "
                        f"{c.get('n_pred_rows_validation')} | {c.get('n_rows_dropped_holdout_boundary')} |")
        if rows:
            lines += ["| horizon | model | validation feature-date range | rows used | rows dropped at boundary |",
                      "|---|---|---|---|---|"] + rows + [""]

    # portfolio comparison
    pf = results.get("portfolio")
    if pf:
        lines += ["## R3.6 old vs new book", "",
                  "| horizon | book | net Sharpe | gross Sharpe | turnover/wk | breakeven bps |",
                  "|---|---|---|---|---|---|"]
        for h, cmp_ in sorted(pf.items()):
            for book in ["old_book", "new_book"]:
                s = cmp_[book]
                lines.append(
                    f"| {h}d | {book} | {_fmt(s['net_sharpe'])} | {_fmt(s['gross_sharpe'])} | "
                    f"{_fmt(s['turnover_wk'])} | {_fmt(s['breakeven_bps_side'])} |")
            lines.append(f"| {h}d | infeasible rebalances | {cmp_['new_book_diag']['n_infeasible_rebalances']} / {cmp_['new_book_diag']['n_rebalances']} | | | |")
            if "gross_ratio_mean" in cmp_["new_book_diag"]:
                lines.append(
                    f"| {h}d | certified gross ratio mean/min/p10 | "
                    f"{_fmt(cmp_['new_book_diag'].get('gross_ratio_mean'))} / "
                    f"{_fmt(cmp_['new_book_diag'].get('gross_ratio_min'))} / "
                    f"{_fmt(cmp_['new_book_diag'].get('gross_ratio_p10'))} | | | |")
        lines.append("")

    # diagnostics
    dg = results.get("diagnostics")
    if dg:
        lines += ["## R2 diagnostics", ""]
        if "ic_decay" in dg:
            lines += ["### IC decay curve", "", "| horizon | IC | n weeks | t(NW) |", "|---|---|---|---|"]
            for r in dg["ic_decay"]:
                lines.append(f"| {r['horizon']}d | {_fmt(r['ic'])} | {r['n_weeks']} | {_fmt(r.get('ic_tstat_nw'))} |")
            lines.append("")
        if "overnight_intraday" in dg and dg["overnight_intraday"]:
            oi = dg["overnight_intraday"]
            lines += ["### overnight vs intraday IC", "",
                      "Execution-leg definitions (AM19d): entry occurs at the entry-day open; "
                      "exit occurs at the exit-day close. The pre-entry close→open overnight is "
                      "excluded. Overnight legs therefore run entry-day close→next open through "
                      "exit-day open; intraday legs run entry-day open→close through exit-day open→close.",
                      "",
                      f"- overnight component IC: {_fmt(oi.get('ic_overnight'))}",
                      f"- intraday component IC: {_fmt(oi.get('ic_intraday'))}", ""]
        if "within_sector_deciles" in dg:
            wsd = dg["within_sector_deciles"]
            lines += ["### within-sector vol-adjusted deciles", "",
                      "| decile | resid mean | vol-adjusted resid mean |", "|---|---|---|"]
            rm = wsd.get("resid_mean", {}) if isinstance(wsd, dict) else {}
            va = wsd.get("resid_voladj_mean", {}) if isinstance(wsd, dict) else {}
            for dec in sorted(set(rm) | set(va), key=lambda x: int(x)):
                lines.append(f"| {dec} | {_fmt(rm.get(dec))} | {_fmt(va.get(dec))} |")
            lines.append("")
        if "factor_regression" in dg:
            fr = dg["factor_regression"]
            lines += ["### factor regression (ex-ante in-universe raw FF5 + MOM + STR)", "",
                      f"- timing: {dg.get('factor_timing', 'formation-date sorts only')}",
                      f"- R²: {_fmt(fr.get('r2'))} — STR loading: {_fmt(fr.get('str_loading'))} "
                      f"({'we have NOT just rebuilt STR' if abs(fr.get('str_loading') or 0) < 0.3 else 'heavily STR-driven'})",
                      f"- loadings: { {k: round(v, 5) for k, v in fr.get('loadings', {}).items()} }", ""]
        if "raw_characteristics" in dg:
            rc = dg["raw_characteristics"]
            lines += ["### raw characteristics construction (AM16)", "",
                      rc.get("definition", ""),
                      "",
                      "These raw matrices — not the clipped industry-z-scored model feature "
                      "columns — are the inputs to FF5/MOM/STR formation and raw-vol diagnostics.",
                      ""]
        if "ablation" in dg:
            ab = dg["ablation"]
            lines += ["### R2.4 feature ablation battery", "",
                      ab.get("delta_definition", "IC delta is full minus ablated"), "",
                      "| run | dropped features | IC | n weeks | IC delta vs full |",
                      "|---|---|---|---|---|"]
            for name in ["full", "minus_residual_features", "minus_fundamentals"]:
                r = ab.get(name, {})
                if isinstance(r, dict):
                    lines.append(
                        f"| {name} | {', '.join(r.get('dropped_features', [])) or '—'} | "
                        f"{_fmt(r.get('ic_mean'))} | {r.get('n_weeks', 0)} | "
                        f"{_fmt(r.get('ic_delta_full_minus_ablated', 0.0 if name == 'full' else None))} |")
            lines.append("")
        if "liquidity_terciles" in dg:
            lines += ["### liquidity terciles (realized net alpha, ADV-scaled costs)", "",
                      "| tercile | IC | adv $M | cost bps/side | net alpha/wk | NW t | n weeks | turnover/wk |",
                      "|---|---|---|---|---|---|---|---|"]
            for r in dg["liquidity_terciles"]:
                lines.append(
                    f"| {int(r['tercile'])} | {_fmt(r['ic'])} | {_fmt(r['adv_millions_mean'])} | "
                    f"{_fmt(r['adv_cost_bps_side'])} | {_fmt(r.get('net_alpha_mean'))} | "
                    f"{_fmt(r.get('net_alpha_nw_t'))} | {r.get('net_alpha_n_weeks', 0)} | "
                    f"{_fmt(r.get('turnover_wk_mean'))} |")
            lines.append("")
        if "ic_decay_summary" in dg:
            lines += ["### IC decay summary", "", dg["ic_decay_summary"], ""]
        if "jackknife_ic" in dg and dg["jackknife_ic"]:
            jk = dg["jackknife_ic"]
            lines += ["### jackknife IC stability (leave-one-year-out)", "",
                      f"- full-sample IC: {_fmt(jk.get('ic_full'))}",
                      f"- leave-one-year-out range: [{_fmt(jk.get('loo_min'))}, {_fmt(jk.get('loo_max'))}] "
                      f"(std {_fmt(jk.get('loo_std'))})",
                      f"- sign consistent across all leave-one-year-out folds: {jk.get('sign_consistent')}",
                      ""]
        if "turnover_distribution" in dg and dg["turnover_distribution"]:
            td = dg["turnover_distribution"]
            lines += ["### turnover distribution (traded notional per unit book, weekly)", "",
                      f"- mean/p10/p50/p90/max: {_fmt(td.get('mean'))} / {_fmt(td.get('p10'))} / "
                      f"{_fmt(td.get('p50'))} / {_fmt(td.get('p90'))} / {_fmt(td.get('max'))}",
                      f"- cost bps mean/p90/max: {_fmt(td.get('cost_bps_mean'))} / "
                      f"{_fmt(td.get('cost_bps_p90'))} / {_fmt(td.get('cost_bps_max'))}",
                      ""]
        if "failure_modes" in dg and dg["failure_modes"]:
            fm = dg["failure_modes"]
            lines += ["### failure-mode enumeration", "",
                      f"- negative-IC week share: {_fmt(fm.get('ic_negative_week_share'), pct=True)}",
                      f"- decile inversion share (bottom decile beats top): "
                      f"{_fmt(fm.get('decile_inversion_share'), pct=True)} over "
                      f"{fm.get('decile_inversion_n_weeks', 0)} weeks",
                      f"- worst IC weeks: {fm.get('worst_ic_weeks', {})}",
                      f"- net book max drawdown: {_fmt(fm.get('net_book_max_drawdown'), pct=True)}",
                      "",
                      "**Fabrication-likelihood discussion.** The diagnostics above bound the "
                      "plausibility that the measured IC is fabricated by construction artifacts: "
                      "the shuffled-label control (~0 IC), the leave-one-year-out sign consistency, "
                      "the oracle exact-match harness over PIT snapshots, and the failure-mode "
                      "enumeration jointly constrain the room for silent lookahead or unit errors. "
                      "Residual fabrication channels that cannot be excluded: survivorship in the "
                      "liquid universe, classification drift in current-SIC industry membership, "
                      "and 8-K-lag misalignment of fundamentals knowledge.",
                      ""]
        if "vintage_coverage" in dg:
            vc = dg["vintage_coverage"]
            lines += ["### TTM vintage coverage (AM6)", "",
                      f"- windows: {vc.get('n_windows')}",
                      f"- direct component share: {_fmt(vc.get('direct_component_share'), pct=True)}",
                      f"- derived component share: {_fmt(vc.get('derived_component_share'), pct=True)}",
                      f"- mixed-vintage window share: {_fmt(vc.get('mixed_vintage_window_share'), pct=True)}",
                      ""]

    # oracle
    oc = results.get("oracle")
    if oc:
        lines += ["## R4.1 oracle", "",
                  f"- pairs: {oc['n_pairs']}, checks: {oc['n_checks']}, "
                  f"mismatches: {oc['n_mismatches']} (rate {_fmt(oc['mismatch_rate'], pct=True)})",
                  ""]
        if oc["mismatches"]:
            lines += ["first mismatches:", "```json",
                      json.dumps(oc["mismatches"][:10], indent=2), "```", ""]

    # R4.2/AC8/AC11 knowledge-lag sensitivity and acceptance-time uncertainty
    kl = results.get("knowledge_lag_sensitivity")
    if kl:
        base = kl.get("baseline") or {}
        shifted = kl.get("shifted_plus_1d") or {}
        lines += ["## R4.2 knowledge-lag sensitivity (+1 trading day)", "",
                  f"- method: {kl.get('shift_method')}",
                  f"- equivalence regression: {kl.get('equivalence_regression')}",
                  f"- baseline validation IC: {_fmt(base.get('ic_mean'))} "
                  f"(n weeks {base.get('n_weeks')}, rows {base.get('n_pred_rows_validation')})",
                  f"- +1 trading-day validation IC: {_fmt(shifted.get('ic_mean'))} "
                  f"(n weeks {shifted.get('n_weeks')}, rows {shifted.get('n_pred_rows_validation')})",
                  f"- IC delta (shifted - baseline): {_fmt(kl.get('ic_delta_shifted_minus_baseline'))}",
                  "",
                  (kl.get("acceptance_time_uncertainty") or
                   "Filed-date acceptance timing uncertainty is quantified by this sensitivity run."),
                  ""]

    # experiments + computed verdict (R5.4/R5.5 — no hard-coded outcome)
    cost_model_verdicts = {}
    exp = results.get("experiments") or {}
    if exp:
        lines += ["## R5 experiments — pre-registered gates (validation folds only)", ""]
        for name in ["A", "B", "C"]:
            if name in exp and "gate" in exp[name]:
                g = exp[name]["gate"]
                lines.append(f"### experiment {name}: gate {'PASS' if g.get('gate_pass') else 'FAIL'}")
                lines.append("")
                lines.append("```json")
                lines.append(json.dumps(g, indent=2, default=str)[:1500])
                lines.append("```")
                if name == "A" and "h60" in exp[name]:
                    lines.append(f"60d (reported, gate-free): {exp[name]['h60']}")
                if name == "C" and "construction" in exp[name]:
                    lines.append(f"construction: {exp[name]['construction']}")
                lines.append("")
        cmc = exp.get("cost_model_comparison") or {}
        if cmc:
            primary = cmc.get("primary_model", exp.get("cost_model", "retail"))
            lines += ["## AM21 retail cost model — dual-cost presentation", ""]
            rcfg = cmc.get("retail_config") or {}
            lines += [
                f"- primary cost model: `{primary}` (config `cost_model.model`)",
                f"- retail book size: ${float(rcfg.get('book_size_dollars', 250000.0)):,.0f}",
                "- commission: exact IBKR Fixed per trade, `min(max($1.00, $0.005 x shares), 1% x trade value)`, shares = notional/historical-traded-unit executable price; production prices are next-session opens aligned to the decision date and converted by AM7 split-unit factors at the execution session",
                f"- pass-throughs: SEC rate {rcfg.get('sec_fee_rate')} x notional (sell-side) + TAF {rcfg.get('taf_per_share')} x shares (sell-side) + CAT {rcfg.get('cat_per_share')} x shares (both sides)",
                f"- half-spread proxy: {rcfg.get('spread_s0')} + {rcfg.get('spread_s1')} / sqrt(ADV $mm) bps per side",
                "- market impact: zero at retail scale, audited by position/ADV participation rather than assumed",
                "- 2x sensitivity: commission+spread doubled; fixed SEC/TAF/CAT pass-throughs remain at their actual 1x amount",
                "",
                "**Residual limitation:** no quote data exists in the dataset, so the half-spread is an ADV-calibrated proxy rather than measured bid/offer spread. SEC/TAF/CAT pass-throughs are modeled continuously without per-trade cent rounding or SEC-rate vintage changes; AM21 notes the BMNR sell residual (~$0.05, ~1bp) as an immaterial open item.",
                "",
            ]
            efa = cmc.get("execution_unit_factor_audit") or {}
            uva = efa.get("unconfirmed_costed_trade_volume_audit") or {}
            if efa:
                lines += [
                    "### AM23 fail-closed split-unit conversion audit", "",
                    f"- policy: {efa.get('conversion_policy')}",
                    f"- corpus-confirmed conversions / unconfirmed share-jump events forced to factor 1.0: "
                    f"{efa.get('n_corpus_confirmed_converted_events')} / {efa.get('n_unconfirmed_share_jump_events_no_conversion')}",
                    f"- costed volume inside unconfirmed-event windows: "
                    f"${float(uva.get('affected_costed_trade_volume_usd', 0.0) or 0.0):,.0f} across "
                    f"{uva.get('affected_costed_leg_count')} legs "
                    f"(definition: {uva.get('definition')})",
                    "",
                ]
            ra = cmc.get("retail_audit") or {}
            lines += [
                "### retail zero-impact and commission decomposition audit", "",
                f"- maximum position/ADV participation across costed trades: {_fmt(ra.get('max_participation'), pct=True)} "
                f"({'PASS <1%' if ra.get('participation_pass') else 'INVALID-IMPACT-UNVERIFIED'}); "
                f"max across sensitivity book sizes: {_fmt(ra.get('max_participation_at_sensitivity_book_sizes'), pct=True)}; "
                f"binding zero-impact verdict: {ra.get('zero_impact_verdict', 'INVALID-IMPACT-UNVERIFIED')}",
                f"- total commission/spread/SEC/TAF/CAT dollars: {_fmt(ra.get('commission_usd'))} / "
                f"{_fmt(ra.get('spread_usd'))} / {_fmt(ra.get('sec_fee_usd'))} / {_fmt(ra.get('taf_usd'))} / {_fmt(ra.get('cat_fee_usd'))}",
                f"- commission share partial-adjustment vs full-rebalance/lifecycle: "
                f"{_fmt(ra.get('commission_share_partial_adjustment'), pct=True)} vs "
                f"{_fmt(ra.get('commission_share_full_rebalance'), pct=True)}",
                f"- price fallback counts (current/trailing/conservative-cap): "
                f"{(ra.get('price_fallback_counts') or {}).get('current', 0)} / "
                f"{(ra.get('price_fallback_counts') or {}).get('last_known_own_price', 0)} / "
                f"{(ra.get('price_fallback_counts') or {}).get('unavailable_price_conservative_cap', 0)}; "
                f"ADV fallback uses: {ra.get('fallback_uses')}",
                f"- decomposition definition: {ra.get('commission_decomposition_definition')}",
                f"- aggregation caveat: {ra.get('aggregation_disclosure')}",
                "",
            ]
            book_rows = []
            for brow in ra.get("participation_by_book_size") or []:
                book_rows.append(
                    f"| ${float(brow.get('book_size_dollars', 0.0)):,.0f} | "
                    f"{_fmt(brow.get('max_participation'), pct=True)} | "
                    f"{'PASS <1%' if brow.get('participation_pass') else 'FAIL >=1%'} | "
                    f"{brow.get('zero_impact_verdict', 'INVALID-IMPACT-UNVERIFIED')} |")
            if book_rows:
                lines += ["| book size | max participation | participation audit | zero-impact verdict |",
                          "|---|---|---|---|"] + book_rows + [""]
            comp_rows = []
            for comp_name in ["A", "B", "C"]:
                compx = (ra.get("components") or {}).get(comp_name) or {}
                if compx:
                    comp_rows.append(
                        f"| {comp_name} | {_fmt(compx.get('commission_usd'))} | "
                        f"{_fmt(compx.get('commission_share_partial_adjustment'), pct=True)} / "
                        f"{_fmt(compx.get('commission_share_full_rebalance'), pct=True)} | "
                        f"{_fmt(compx.get('max_participation'), pct=True)} |")
            if comp_rows:
                lines += ["| experiment | commission dollars | partial/full commission share | max participation |",
                          "|---|---|---|---|"] + comp_rows + [""]
            comp = (ra.get("components") or {}).get("B") or {}
            if comp.get("position_sizing_disclosure"):
                lines += [f"- experiment-B sizing disclosure: {comp.get('position_sizing_disclosure')}", ""]
            # Cost-model-specific views replace only the cost-dependent gates.
            # The locked-holdout one-shot discipline remains primary-model only;
            # alternate-model continuations are explicitly counterfactual and
            # therefore not falsely certified as completed final verdicts.
            for m in ["retail", "institutional"]:
                em = dict(exp)
                for name in ["A", "B", "C"]:
                    node = dict(exp.get(name) or {})
                    res = (node.get("cost_model_results") or {}).get(m) or {}
                    if res.get("gate") is not None:
                        node["gate"] = res["gate"]
                    em[name] = node
                em["selection"] = (cmc.get("selections") or {}).get(m) or {}
                if m != primary:
                    em["holdout"] = None
                    em["holdout_access_log"] = {
                        "reason": "counterfactual cost-model comparison only; one-shot holdout is reserved for the primary retail/selected cost model"}
                vv_m = compute_verdict(em)
                if m == "retail":
                    primary_book = float(rcfg.get("book_size_dollars", 250000.0))
                    for brow in ra.get("participation_by_book_size") or []:
                        if abs(float(brow.get("book_size_dollars", 0.0)) - primary_book) < 1e-9 and not brow.get("participation_pass", False):
                            vv_m = dict(vv_m)
                            vv_m["verdict"] = "INVALID-IMPACT-UNVERIFIED"
                            vv_m["body"] = (vv_m.get("body", "") +
                                            " Retail zero-impact accounting is not certified at this book size because the "
                                            "binding participation audit breached 1%; impact is unverified rather than silently zero.")
                            break
                if m != primary and ((cmc.get("selections") or {}).get(m) or {}).get("touch_holdout"):
                    # The alternate model is a counterfactual comparison: its validation
                    # selection is shown, but the single locked-holdout touch is reserved
                    # for the primary pre-registered cost model and must not be cloned.
                    vv_m = dict(vv_m)
                    vv_m["verdict"] = "COUNTERFACTUAL-SELECTION-NOT-CERTIFIED"
                    vv_m["body"] = (vv_m.get("body", "") +
                                    " Alternate-cost-model validation selection is reported, but no alternate holdout "
                                    "evaluation was performed or implied; the one-shot holdout is primary-model only.")
                cost_model_verdicts[m] = vv_m
            lines += ["### cost-model verdict comparison", "",
                      "| cost model | A gate | B gate | C gate | selection | verdict interpretation |",
                      "|---|---|---|---|---|---|"]
            for m in ["retail", "institutional"]:
                selm = (cmc.get("selections") or {}).get(m) or {}
                gates = []
                for name in ["A", "B", "C"]:
                    node = exp.get(name) or {}
                    res = (node.get("cost_model_results") or {}).get(m) or {}
                    gate = res.get("gate") or (node.get("gate") if node.get("cost_model") == m else {}) or {}
                    gates.append("PASS" if gate.get("gate_pass") else "FAIL")
                vv = cost_model_verdicts[m]
                interp = vv["verdict"]
                if m != primary and (selm or {}).get("touch_holdout"):
                    interp += " (counterfactual — alternate-model holdout not evaluated)"
                lines.append(f"| {m}{' (primary)' if m == primary else ''} | {gates[0]} | {gates[1]} | {gates[2]} | "
                             f"{selm.get('selected')} | {interp} |")
            div = (cmc.get("divergence") or {})
            lines += ["",
                      f"- divergence explanation: {div.get('explanation')}",
                      f"- observed gate/selection differences: {div.get('gate_differences') or 'none'}",
                      ""]
            b_grid = (exp.get("B") or {}).get("retail_book_size_sensitivity") or []
            if b_grid and any("ticket_dollars" in row for row in b_grid):
                b_reason = (exp.get("B") or {}).get("nondeployable_gate_reasoning")
                lines += ["#### experiment B retail ticket x book grid (AM22/AM23 gate measurement)", ""]
                if b_reason:
                    lines += [f"**NON-DEPLOYABLE constraint reasoning:** {b_reason}", ""]
                lines += ["| book | ticket | expectancy/cost | mean cost bps | gate/deployability statement | zero-impact verdict | deployable at 1x |",
                          "|---|---|---|---|---|---|---|"]
                for row in b_grid:
                    lines.append(
                        f"| ${float(row.get('book_size_dollars', 0.0)):,.0f} | "
                        f"${float(row.get('ticket_dollars', 0.0)):,.0f} | "
                        f"{_fmt(row.get('expectancy_cost_ratio'))} | {_fmt(row.get('mean_cost_bps'))} | "
                        f"{row.get('gate_statement')} | {row.get('zero_impact_verdict')} | "
                        f"{row.get('deployability_status', 'DEPLOYABLE' if row.get('position_count_feasible_at_1x') else 'NON-DEPLOYABLE')} "
                        f"({row.get('max_concurrent_positions_observed')}/{row.get('max_positions_allowed_at_1x')} observed/allowed) |")
                lines.append("")
                lb_rows = (exp.get("B") or {}).get("cap_weight_lower_bound") or []
                if lb_rows:
                    lines += ["Cap-weight pricing is shown only as an optimistic nonlinear-commission lower bound and is **not** a gate measurement:", "",
                              "| book | cap-weight ticket | expectancy/cost lower-bound | label |",
                              "|---|---|---|---|"]
                    for row in lb_rows:
                        lines.append(
                            f"| ${float(row.get('book_size_dollars', 0.0)):,.0f} | "
                            f"${float(row.get('ticket_dollars', 0.0)):,.0f} | "
                            f"{_fmt(row.get('expectancy_cost_ratio'))} | {row.get('label')} |")
                    lines.append("")
            for name in ["A", "B", "C"]:
                sens = (exp.get(name) or {}).get("retail_book_size_sensitivity") or []
                if sens and name == "C":
                    fixed_disc = ((exp.get("C") or {}).get("fixed_composition_disclosure")
                                  or sens[0].get("fixed_composition_disclosure"))
                    lines += ["#### experiment C retail book-size sensitivity", ""]
                    if fixed_disc:
                        lines += [f"**Fixed-composition disclosure:** {fixed_disc}", ""]
                    lines += ["| book size | passing terciles | gate | max participation | zero-impact verdict |",
                              "|---|---|---|---|---|"]
                    for row in sens:
                        lines.append(
                            f"| ${float(row.get('book_size_dollars', 0.0)):,.0f} | "
                            f"{row.get('passing_terciles')} | "
                            f"{'PASS' if row.get('gate_pass') else 'FAIL'} | "
                            f"{_fmt(row.get('participation_max'), pct=True)} | "
                            f"{row.get('zero_impact_verdict', 'INVALID-IMPACT-UNVERIFIED')} |")
                    lines.append("")
                if sens:
                    lines += [f"#### experiment {name} retail book-size sensitivity machine payload", "", "```json",
                              json.dumps(sens, indent=2, default=str)[:1800], "```", ""]
        sel = exp.get("selection") or {}
        lines += ["### R5.5 selection", "",
                  f"- selected: {sel.get('selected')}",
                  f"- reason: {sel.get('reason')}",
                  f"- holdout start: {exp.get('holdout_start')}",
                  "- validation window: only feature rows whose label exit is strictly before that holdout start are reported as validation metrics",
                  ""]
        hal = exp.get("holdout_access_log") or {}
        if hal:
            lines += ["### persistent one-shot holdout guard", "",
                      f"- artifact-hash key: {hal.get('artifact_hashset_key')}",
                      f"- guard action/status: {hal.get('guard_action')} / {hal.get('status')}",
                      f"- persistent record: {hal.get('persistent_path')}",
                      f"- repeat disclosure: {hal.get('repeat_disclosure', 'none — first evaluation for this artifact-hash set')}",
                      ""]
        if exp.get("artifact_hashes"):
            lines += ["### R5.5(g) artifact hashes (recorded pre-holdout)", "", "```json",
                      json.dumps(exp["artifact_hashes"], indent=2, default=str), "```", ""]
        if exp.get("holdout"):
            lines += ["### single holdout evaluation (R5.5(h) — reported whatever it shows)", "",
                      "```json", json.dumps(exp["holdout"], indent=2, default=str)[:2000], "```", ""]
        elif exp.get("holdout_access_log"):
            lines += [f"- holdout not evaluated: {exp['holdout_access_log'].get('reason')}", ""]

    if exp:
        v = compute_verdict(exp)
        lines += ["## verdict", "",
                  f"**{v['verdict']}**",
                  "",
                  v["gates_line"], "",
                  v["body"], ""]
    else:
        lines += ["## verdict", "",
                  "**INCOMPLETE** — experiments step did not produce results; no verdict "
                  "can be computed. The pipeline must complete the experiments step before "
                  "this report carries a verdict.", ""]
    out = Path(cfg["paths"]["out_dir"]) / f"statarb_p41_report_{date.today().isoformat()}.md"
    out.write_text("\n".join(lines), encoding="utf-8")

    # AM10 machine-readable report JSON.  This is the manifest-level artifact
    # carrying vintage coverage and per-rebalance gross_ratio entries; the
    # markdown above remains the human verdict document.
    pf_json = {}
    for h, cmp_ in (pf or {}).items():
        if isinstance(cmp_, dict):
            pf_json[str(h)] = {
                "old_book": cmp_.get("old_book"),
                "new_book": cmp_.get("new_book"),
                "new_book_diag": cmp_.get("new_book_diag"),
                "validation_window": cmp_.get("validation_window"),
                # AM12(a) explicit machine-readable deployment disclosure.
                "achieved_gross_distribution": (
                    cmp_.get("new_book_diag", {}).get("achieved_gross_distribution")
                ),
            }
    first_bt_checks = next(iter(bt.values()))["checks"] if bt else {}
    bt_json = {}
    corrected_backtest_table = []
    backtest_validation_table = []
    for (h, m), res in sorted(bt.items()):
        c = res.get("checks", {})
        key = f"{h}|{m}"
        bt_json[key] = {"checks": c}
        corrected_backtest_table.append({
            "horizon": h, "model": m, "ic_mean": c.get("ic_mean"),
            "ic_tstat": c.get("ic_tstat"), "ic_tstat_nw": c.get("ic_tstat_nw"),
            "net_sharpe_1x": c.get("sharpe_1x"), "gross_sharpe": c.get("sharpe_gross"),
            "cost_drag_pct_yr": c.get("cost_drag_pct_yr"),
            "breakeven_cost_bps_side": c.get("breakeven_cost_bps_side"),
        })
        backtest_validation_table.append({
            "horizon": h, "model": m,
            "validation_feature_date_min": c.get("validation_feature_date_min"),
            "validation_feature_date_max": c.get("validation_feature_date_max"),
            "n_pred_rows_validation": c.get("n_pred_rows_validation"),
            "n_rows_dropped_holdout_boundary": c.get("n_rows_dropped_holdout_boundary"),
        })
    payload = {
        "report_date": date.today().isoformat(),
        "validation_window": {
            "holdout_start": (results.get("experiments") or {}).get(
                "holdout_start", first_bt_checks.get("holdout_start")),
            "row_rule": "validation iff label exit is strictly pre-holdout",
            "applies_to": ["backtest", "portfolio", "diagnostics", "experiment_gates"],
        },
        "methodological_caveats": {
            "mcap_am7_units_reconciliation":
                "mcap uses split-unit information technically unavailable at D, "
                "with zero predictive content, in exchange for eliminating "
                "artifactual k× size-feature discontinuities",
            "acceptance_time_uncertainty":
                (kl or {}).get("acceptance_time_uncertainty"),
        },
        "vintage_coverage": (dg or {}).get("vintage_coverage"),
        "knowledge_lag_sensitivity": kl,
        "diagnostics": dg or {},
        "backtest": bt_json,
        "corrected_backtest_table": corrected_backtest_table,
        "backtest_validation_table": backtest_validation_table,
        "portfolio": pf_json,
        "oracle": oc or {},
        "experiments": results.get("experiments", {}),
        "cost_model_verdicts": cost_model_verdicts,
        "verdict": (compute_verdict(results["experiments"]) if results.get("experiments")
                    else {"verdict": "INCOMPLETE"}),
    }
    json_out = out.with_suffix(".json")
    json_out.write_text(json.dumps(_jsonable(payload), indent=2, allow_nan=False),
                        encoding="utf-8")
    return out
