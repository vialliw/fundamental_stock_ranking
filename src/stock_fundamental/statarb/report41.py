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


def write_report41(cfg: dict, results: dict) -> Path:
    from .experiments import compute_verdict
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

    # experiments + computed verdict (R5.4/R5.5 — no hard-coded outcome)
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
        },
        "vintage_coverage": (dg or {}).get("vintage_coverage"),
        "diagnostics": dg or {},
        "portfolio": pf_json,
        "oracle": oc or {},
        "experiments": results.get("experiments", {}),
        "verdict": (compute_verdict(results["experiments"]) if results.get("experiments")
                    else {"verdict": "INCOMPLETE"}),
    }
    json_out = out.with_suffix(".json")
    json_out.write_text(json.dumps(_jsonable(payload), indent=2, allow_nan=False),
                        encoding="utf-8")
    return out
