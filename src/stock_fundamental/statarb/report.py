"""P4.0 R8 — markdown verdict report -> data/output/statarb_report_<date>.md"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np


def _fmt(v, pct=False):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "n/a"
    return f"{v*100:.2f}%" if pct else (f"{v:.4f}" if isinstance(v, float) else str(v))


def write_report(cfg: dict, results: dict[tuple, dict]) -> Path:
    """results: {(horizon, model): run_backtest() output}."""
    lines = [
        f"# stat-arb / CSER verdict report — {date.today().isoformat()}",
        "",
        "**How to read:** IC = weekly Spearman rank correlation of prediction vs "
        "forward residual-return rank. Pass bar per CSER2: mean IC 0.02–0.05, "
        "t-stat >3, positive most years, monotonic deciles, shuffled-label ≈0, "
        "net Sharpe >0 at 2× costs. **Disclosures:** surviving-liquid universe "
        "(no delisted constituents); industry membership approximated by "
        "current SIC (historical drift unbounded — unresolved limitation); "
        "no borrow data; flight-missing tickers excluded by absence.",
        "",
    ]
    for (horizon, model), res in sorted(results.items()):
        c = res["checks"]
        lines += [
            f"## horizon={horizon}d model={model}",
            "",
            "| check | value |",
            "|---|---|",
            f"| mean weekly IC | {_fmt(c['ic_mean'])} (t={_fmt(c['ic_tstat'])}, n={c['ic_n_weeks']} wks) |",
            f"| IC by year | {c['ic_by_year']} |",
            f"| positive years | {c['ic_pos_years']} |",
            f"| decile spread (top-bottom) | {_fmt(c['decile_spread_top_bottom'], pct=True)} |",
            f"| deciles | { {k: round(v, 5) for k, v in c['deciles'].items()} } |",
            f"| shuffled-label IC | {_fmt(c['ic_shuffled'])} |",
            f"| lagged +1w IC | {_fmt(c['ic_lag1w'])} |",
            f"| net Sharpe @1x cost | {_fmt(c.get('sharpe_1x'))} (ann ret {_fmt(c.get('ann_ret_1x'), pct=True)}, avg turnover {_fmt(c.get('avg_turnover_wk'))}) |",
            f"| net Sharpe @2x cost | {_fmt(c.get('sharpe_2x'))} |",
            f"| top feature | {c.get('top_feature', 'n/a')} ({_fmt(c.get('top_feature_share'), pct=True)} of importance) |",
        ]
        if "ic_mean_mkt_label" in c:
            lines.append(f"| sensitivity: market-only label IC | {_fmt(c['ic_mean_mkt_label'])} (t={_fmt(c['ic_tstat_mkt_label'])}) |")
        lines += ["", f"folds: {c['folds']}", ""]
    out = Path(cfg["paths"]["out_dir"]) / f"statarb_report_{date.today().isoformat()}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out
