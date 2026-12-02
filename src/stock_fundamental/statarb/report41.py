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


def write_report41(cfg: dict, results: dict) -> Path:
    lines = [
        f"# P4.1 CSER3-remediation verdict report — {date.today().isoformat()}",
        "",
        "**Disclosures:** surviving-liquid universe (no delisted constituents); "
        "industry membership approximated by current SIC (drift unbounded); "
        "no borrow data; 8-K earnings releases precede 10-Q/10-K filings — "
        "filed-date knowledge is delayed by days-to-weeks (under-measures "
        "fundamentals, misaligns event windows); flight-missing tickers absent.",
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
                      f"- overnight component IC: {_fmt(oi.get('ic_overnight'))}",
                      f"- intraday component IC: {_fmt(oi.get('ic_intraday'))}", ""]
        if "within_sector_deciles" in dg:
            lines += ["### within-sector vol-adjusted deciles", "",
                      str({int(k): round(v, 5) for k, v in dg["within_sector_deciles"].items()
                           if np.isfinite(v)}), ""]
        if "factor_regression" in dg:
            fr = dg["factor_regression"]
            lines += ["### factor regression (in-universe FF-proxy + MOM + STR)", "",
                      f"- R²: {_fmt(fr.get('r2'))} — STR loading: {_fmt(fr.get('str_loading'))} "
                      f"({'we have NOT just rebuilt STR' if abs(fr.get('str_loading') or 0) < 0.3 else 'heavily STR-driven'})",
                      f"- loadings: { {k: round(v, 5) for k, v in fr.get('loadings', {}).items()} }", ""]
        if "liquidity_terciles" in dg:
            lines += ["### liquidity terciles (ADV-scaled costs)", "",
                      "| tercile | IC | adv $M | cost bps/side |", "|---|---|---|---|"]
            for r in dg["liquidity_terciles"]:
                lines.append(f"| {int(r['tercile'])} | {_fmt(r['ic'])} | {_fmt(r['adv_millions_mean'])} | {_fmt(r['adv_cost_bps_side'])} |")
            lines.append("")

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

    lines += ["## verdict", "", "_filled by experiments step — see completion report_", ""]
    out = Path(cfg["paths"]["out_dir"]) / f"statarb_p41_report_{date.today().isoformat()}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out
