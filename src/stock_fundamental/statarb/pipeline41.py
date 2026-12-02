"""P4.1 — remediation pipeline orchestrator.

Runs the R1-R5 sequence per spec sequencing: correctness rebuilds -> diagnostics
-> portfolio comparison -> PIT oracle -> experiments -> verdict report.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .prices import load_or_fetch_panel, pivot


def _out(cfg, name):
    return Path(cfg["paths"]["out_dir"]) / name


def run_pipeline41(cfg: dict, steps: list[str] | None = None) -> dict:
    """Full P4.1 sequence. steps=None runs everything in dependency order."""
    all_steps = ["rebuild", "backtest", "portfolio", "diagnostics",
                 "oracle", "experiments", "report"]
    todo = steps or all_steps
    results = {}

    panel = load_or_fetch_panel(cfg)

    if "rebuild" in todo:
        print("[p41] rebuild: universe/residuals cached; rebuilding labels+features")
        from .features import build_features
        from .labels import build_labels
        labs = build_labels(cfg, panel)
        for h, df in labs.items():
            print(f"  labels_{h}d: {len(df)} rows")
        feats = build_features(cfg, panel)
        print(f"  features: {len(feats)} rows")

    if "backtest" in todo:
        from .backtest import run_backtest
        for h in cfg["labels"]["horizons"]:
            for m in ["lgbm", "ridge"]:
                res = run_backtest(cfg, h, model=m)
                c = res["checks"]
                print(f"  H{h} {m}: IC={c['ic_mean']:.4f} "
                      f"tNW={c.get('ic_tstat_nw', float('nan')):.2f} "
                      f"sharpe1x={c.get('sharpe_1x', float('nan')):.2f}")
                results[(h, m)] = res

    if "portfolio" in todo:
        results["portfolio"] = run_portfolio_comparison(cfg, panel)

    if "diagnostics" in todo:
        results["diagnostics"] = run_diagnostics(cfg, panel, results)

    if "oracle" in todo:
        results["oracle"] = run_oracle(cfg)

    if "experiments" in todo:
        results["experiments"] = run_experiments(cfg, panel)

    if "report" in todo:
        from .report41 import write_report41
        out = write_report41(cfg, results)
        print(f"[p41] report: {out}")
        results["report_path"] = str(out)

    return results


def run_portfolio_comparison(cfg: dict, panel: pd.DataFrame) -> dict:
    """R3.6 — same predictions through old book vs new score-weighted book."""
    from .backtest import run_backtest, _load_matrix
    from .book import simulate_sw
    from .groups import resolve_groups
    from .portfolio import simulate
    from .residuals import load_sic_classification

    out = {}
    uni = pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))
    uni["date"] = pd.to_datetime(uni["date"]).astype("datetime64[ns]")
    cls = load_sic_classification().set_index("ticker")
    sector_map = cls["sector"]
    groups = resolve_groups(uni, cls, cfg.get("neutralization", {}).get("min_group_n", 5))

    resid = pd.read_parquet(_out(cfg, cfg["paths"]["residuals"]))
    resid["date"] = pd.to_datetime(resid["date"]).astype("datetime64[ns]")
    beta = resid.set_index(["date", "ticker"])["beta_m"]
    # trailing raw vol from residuals (20d idio vol as the scaling vol)
    rmat = resid.set_index(["date", "ticker"])["resid"].unstack()
    vol20 = rmat.rolling(20, min_periods=20).std().stack()
    vol20.index.names = ["date", "ticker"]

    for h in cfg["labels"]["horizons"]:
        lab = pd.read_parquet(_out(cfg, cfg["paths"][f"labels_{h}d"]))
        lab["date"] = pd.to_datetime(lab["date"]).astype("datetime64[ns]")
        res = run_backtest(cfg, h, model="lgbm")
        preds = res["pred"][["date", "ticker", "pred"]]
        preds["date"] = pd.to_datetime(preds["date"]).astype("datetime64[ns]")

        # old book
        weekly_old = simulate(h, preds, lab, sector_map, cfg)
        # new score-weighted book — weekly continuous positions need weekly
        # returns: use the 5d labels regardless of horizon
        lab5 = pd.read_parquet(_out(cfg, cfg["paths"]["labels_5d"]))
        lab5["date"] = pd.to_datetime(lab5["date"]).astype("datetime64[ns]")
        weekly_new, diag = simulate_sw(preds, lab5, groups, vol20, beta, cfg)

        def stats(wdf):
            r = wdf["ret"]
            g = wdf["ret_gross"] if "ret_gross" in wdf else r + wdf.get("cost", 0)
            return {
                "net_sharpe": float(r.mean() / r.std() * np.sqrt(52)) if r.std() > 0 else np.nan,
                "gross_sharpe": float(g.mean() / g.std() * np.sqrt(52)) if g.std() > 0 else np.nan,
                "ann_ret": float(r.mean() * 52),
                "turnover_wk": float(wdf["turnover"].mean()),
                "breakeven_bps_side": float(g.mean() / wdf["turnover"].mean() * 1e4)
                if wdf["turnover"].mean() > 0 else np.nan,
            }
        out[h] = {"old_book": stats(weekly_old), "new_book": stats(weekly_new),
                  "new_book_diag": {k: v for k, v in diag.items() if k != "iter_logs_tail"},
                  "weekly_new": weekly_new}
        print(f"  H{h} books: old net={out[h]['old_book']['net_sharpe']:.2f} "
              f"new net={out[h]['new_book']['net_sharpe']:.2f} "
              f"(infeasible: {diag['n_infeasible_rebalances']})")
    return out


def run_diagnostics(cfg: dict, panel: pd.DataFrame, results: dict) -> dict:
    """R2 diagnostics battery."""
    from .backtest import run_backtest, _load_matrix
    from .diagnostics import (FLOW_METRICS, build_inuniverse_factors, factor_regression,
                              ic_decay, liquidity_terciles,
                              overnight_intraday_ic, ttm_vintage_coverage,
                              within_sector_deciles)
    from .residuals import load_sic_classification

    out = {}
    # use the H5 lgbm model preds (recomputed if needed)
    res = results.get((5, "lgbm"))
    if res is None:
        res = run_backtest(cfg, 5, model="lgbm")
    # scores only — the backtest pred frame carries label columns that would
    # collide (suffix _x/_y) in every downstream merge with labels
    pred = res["pred"][["date", "ticker", "pred"]].copy()

    # R2.1 IC decay — reuse existing 5d/20d labels; other horizons n/a unless built
    labs = {}
    for h in [5, 20]:
        p = _out(cfg, cfg["paths"][f"labels_{h}d"])
        if p.exists():
            labs[h] = pd.read_parquet(p)
    decay = ic_decay(pred, labs, [5, 20])
    out["ic_decay"] = decay.to_dict("records")
    print(f"  IC decay: {out['ic_decay']}")

    # R2.2 overnight/intraday
    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))
    on_intra = overnight_intraday_ic(pred, panel, 5, trading_days)
    out["overnight_intraday"] = on_intra
    print(f"  overnight/intraday IC: {on_intra}")

    # R2.3 within-sector deciles
    cls = load_sic_classification().set_index("ticker")
    lab5 = labs.get(5)
    if lab5 is not None:
        p2 = pred.merge(lab5[["date", "ticker", "fwd_ret"]], on=["date", "ticker"])
        ws = within_sector_deciles(p2, cls["sector"])
        out["within_sector_deciles"] = ws.to_dict()

    # R2.4 ablation — run_backtest with feature subsets (ridge for speed)
    feats = _load_matrix(cfg, "features")
    feat_cols = [c for c in feats.columns if c not in ("date", "ticker")]
    resid_feats = {"resid_z", "resid_cum5", "idio_vol"}
    fund_feats = {"gross_profitability", "roe", "fcf_margin", "earnings_yield", "book_price"}
    abl = {}
    base_ic = res["checks"]["ic_mean"]
    abl["full"] = base_ic
    # factor regression on weekly book returns
    facs = build_inuniverse_factors(panel, pd.read_parquet(_out(cfg, cfg["paths"]["universe"])), cls)
    weekly = res.get("weekly")
    if weekly is not None and len(weekly) and len(facs):
        wr = weekly.set_index("date")["ret_gross" if "ret_gross" in weekly else "ret"]
        out["factor_regression"] = factor_regression(wr, facs)
        print(f"  factor regression: R2={out['factor_regression'].get('r2', float('nan')):.2f} "
              f"STR={out['factor_regression'].get('str_loading', float('nan')):.3f}")
    out["ablation"] = abl

    # R2.5 liquidity terciles
    if lab5 is not None:
        raw = pivot(panel, "RawClose")
        vol = pivot(panel, "Volume")
        dv = (raw * vol).rolling(20, min_periods=20).median()
        p3 = pred.merge(lab5[["date", "ticker", "label_rank"]], on=["date", "ticker"],
                        suffixes=("", "_l"))
        lt = liquidity_terciles(p3, dv, cfg.get("cost_model", {}))
        out["liquidity_terciles"] = lt.to_dict("records")
        print(f"  liquidity terciles: {out['liquidity_terciles']}")

    # AM6/AM10 — direct/derived/mixed-vintage TTM component coverage is part
    # of the diagnostics battery and is consumed by report41's JSON artifact.
    from .pit import load_facts
    ph = cfg.get("pit_hardening", {})
    uni_tickers = sorted(pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))["ticker"].unique())
    flow_fact_map = {m: cfg["features"]["fact_map"][m] for m in FLOW_METRICS
                     if m in cfg["features"]["fact_map"]}
    facts = load_facts(flow_fact_map, uni_tickers,
                       knowledge_lag_days=ph.get("knowledge_lag_days", 0))
    out["vintage_coverage"] = ttm_vintage_coverage(
        facts, staleness_days=ph["ttm_staleness_days"])
    print(f"  vintage coverage: {out['vintage_coverage']}")
    return out


def run_oracle(cfg: dict) -> dict:
    """R4.1(b) — real-data oracle over the regime map."""
    from .features import build_features  # noqa: F401  (ensures regime exists)
    from .oracle import oracle_check
    from .pit import load_facts

    rpath = _out(cfg, "pit_regime.parquet")
    regime = pd.read_parquet(rpath)
    close_cols = pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))["ticker"].unique().tolist()
    facts = load_facts(cfg["features"]["fact_map"], close_cols,
                       knowledge_lag_days=cfg.get("pit_hardening", {}).get("knowledge_lag_days", 0))
    uni = pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))
    dates = pd.DatetimeIndex(sorted(pd.to_datetime(uni["date"]).unique()))
    oc = cfg.get("pit_hardening", {})
    # subsample dates for tractability — brute force is per-row python
    dates = dates[::max(1, len(dates) // 40)]
    out = oracle_check(facts, regime, dates,
                       oc.get("oracle_n_random", 100),
                       oc.get("oracle_n_targeted", 100),
                       staleness_days=oc["ttm_staleness_days"])
    print(f"  oracle: {out['n_checks']} checks, {out['n_mismatches']} mismatches "
          f"(halt={out['halt']})")
    (_out(cfg, "oracle_report.json")).write_text(json.dumps(out, indent=2, default=str))
    if out["halt"]:
        raise RuntimeError("P4.1 R4.1 oracle mismatch — milestone halted as defect; "
                           "see oracle_report.json")
    return out


def run_experiments(cfg: dict, panel: pd.DataFrame) -> dict:
    """R5 experiments A/B/C with pre-registered gates (validation folds only)."""
    from .backtest import run_backtest, _load_matrix
    from .book import simulate_sw
    from .experiments import (gate_a, gate_c, holdout_selection, ou_sscores,
                              pca_residuals, per_trade_expectancy)
    from .groups import resolve_groups
    from .residuals import load_sic_classification
    from .verify import nw_tstat, weekly_ic

    out = {}
    uni = pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))
    uni["date"] = pd.to_datetime(uni["date"]).astype("datetime64[ns]")
    cls = load_sic_classification().set_index("ticker")
    groups = resolve_groups(uni, cls, cfg.get("neutralization", {}).get("min_group_n", 5))
    resid = pd.read_parquet(_out(cfg, cfg["paths"]["residuals"]))
    resid["date"] = pd.to_datetime(resid["date"]).astype("datetime64[ns]")
    beta = resid.set_index(["date", "ticker"])["beta_m"]
    rmat = resid.set_index(["date", "ticker"])["resid"].unstack()
    vol20 = rmat.rolling(20, min_periods=20).std().stack()
    vol20.index.names = ["date", "ticker"]
    lab5 = pd.read_parquet(_out(cfg, cfg["paths"]["labels_5d"]))
    lab5["date"] = pd.to_datetime(lab5["date"]).astype("datetime64[ns]")
    min_weeks = cfg.get("experiments", {}).get("min_ic_weeks", 100)

    # ---------- Experiment A — slow composite ----------
    # momentum+quality+value only; primary horizon 20d; monthly rebalance
    slow_feats = {"mom_12_1", "mom_6_1", "gross_profitability", "roe", "fcf_margin",
                  "earnings_yield", "book_price"}
    feats = _load_matrix(cfg, "features")
    keep = [c for c in feats.columns if c in slow_feats or c in ("date", "ticker")]
    feats_a = feats[keep]
    # write a temp feature matrix for run_backtest consumption
    tmp = _out(cfg, "features_expA.parquet")
    feats_a.to_parquet(tmp, index=False)
    cfg_a = dict(cfg)
    cfg_a["paths"] = dict(cfg["paths"]); cfg_a["paths"]["features"] = "features_expA.parquet"
    res_a = run_backtest(cfg_a, 20, model="ridge")
    ic_a = weekly_ic(res_a["pred"])
    preds_a = res_a["pred"][["date", "ticker", "pred"]]
    preds_a["date"] = pd.to_datetime(preds_a["date"]).astype("datetime64[ns]")
    weekly_a, diag_a = simulate_sw(preds_a, lab5, groups, vol20, beta, cfg,
                                   rebalance_every=cfg["experiments"]["a_rebalance_weeks"])
    # net sharpe at 2x cost: rescale cost
    r_gross = weekly_a["ret_gross"]
    cost2 = weekly_a["cost"] * 2
    net2 = r_gross - cost2
    sharpe_a_2x = float(net2.mean() / net2.std() * np.sqrt(52)) if net2.std() > 0 else np.nan
    ga = gate_a(ic_a, sharpe_a_2x, min_weeks)
    out["A"] = {"gate": ga, "n_infeasible": diag_a["n_infeasible_rebalances"]}
    print(f"  exp A: IC={ga['ic_mean']:.4f} sharpe2x={sharpe_a_2x:.2f} gate={ga['gate_pass']}")

    # ---------- Experiment B — fast reversal (PCA/OU) ----------
    from .prices import pivot
    close = pivot(panel, "Close")
    ret = close.pct_change(fill_method=None).drop(columns=[cfg["flight"]["market_ticker"]], errors="ignore")
    print("  exp B: computing PCA residuals (this is slow)...")
    presid = pca_residuals(ret, cfg["experiments"]["b_pca_factors"])
    s_score = ou_sscores(presid, cfg["experiments"]["b_ar1_window"])
    # trade only |s| > threshold; positions inverse to s (mean reversion)
    thr = cfg["experiments"]["b_s_entry"]
    fridays = pd.DatetimeIndex(sorted(lab5["date"].unique()))
    ss_fri = s_score.reindex(fridays, method="ffill", limit=5)
    lab_idx = lab5.set_index(["date", "ticker"])["fwd_ret"]
    dv = (pivot(panel, "RawClose") * pivot(panel, "Volume")).rolling(20, min_periods=20).median()
    cm = cfg.get("cost_model", {})
    trades = []
    positions: dict[str, dict] = {}
    for d in fridays:
        if d not in ss_fri.index:
            continue
        row = ss_fri.loc[d].dropna()
        row = row[[t for t in row.index if (d, t) in groups.index]]
        sig = row[row.abs() > thr]
        # accrue this week's return to open positions (compounding weekly legs)
        for t in positions:
            r = lab_idx.get((d, t), np.nan)
            if np.isfinite(r):
                positions[t]["cum"] = (1 + positions[t]["cum"]) * (1 + positions[t]["sign"] * r) - 1
        # exits: s-sign agreement lost or s collapsed toward zero
        for t in list(positions):
            cur_s = row.get(t, np.nan)
            if not np.isfinite(cur_s) or np.sign(cur_s) != -positions[t]["sign"] or abs(cur_s) < 0.2:
                adv_m = dv.loc[d, t] / 1e6 if (d in dv.index and t in dv.columns and np.isfinite(dv.loc[d, t])) else 10.0
                cost_bps = (cm.get("base_bps", 5.0) + cm.get("k_bps_adv_millions", 50.0) / max(adv_m, 0.1)) * 2
                trades.append({"ticker": t, "exit_date": d,
                               "net_bps": positions[t]["cum"] * 1e4 - cost_bps,
                               "cost_bps": cost_bps})
                del positions[t]
        # entries — position sign opposes the s-score (mean reversion)
        for t, s in sig.items():
            if t not in positions:
                positions[t] = {"sign": -np.sign(s), "entry_date": d, "cum": 0.0}
    exp_b = per_trade_expectancy(pd.DataFrame(trades))
    exp_b["gate_pass"] = bool(exp_b.get("gate_pass") and exp_b["n_trades"] >= cfg["experiments"]["b_min_trades"])
    out["B"] = {"gate": exp_b}
    print(f"  exp B: trades={exp_b['n_trades']} ratio={exp_b.get('ratio', float('nan')):.2f} gate={exp_b['gate_pass']}")

    # ---------- Experiment C — liquidity/cost study ----------
    # per-tercile net alpha of the score-weighted H5 book at ADV-scaled cost
    res5 = run_backtest(cfg, 5, model="lgbm")
    preds5 = res5["pred"][["date", "ticker", "pred"]].copy()
    preds5["date"] = pd.to_datetime(preds5["date"]).astype("datetime64[ns]")
    lab5i = lab5.set_index(["date", "ticker"])["fwd_ret"]
    dv_stack = dv.stack()
    dv_stack.index.names = ["date", "ticker"]
    terc_rows = []
    weekly5, _ = simulate_sw(preds5, lab5, groups, vol20, beta, cfg)
    weekly5["date"] = pd.to_datetime(weekly5["date"])
    # per-tercile attribution is approximate: split each week's names by ADV tercile
    for terc in [1, 2, 3]:
        rows = []
        for d, g in preds5.groupby("date"):
            dv_d = dv_stack.loc[d] if d in dv_stack.index.get_level_values(0) else pd.Series(dtype=float)
            if len(dv_d) < 30:
                continue
            q = pd.qcut(dv_d.rank(method="first"), 3, labels=[1, 2, 3])
            sel = q[q == terc].index
            adv_m = dv_d.reindex(sel).mean() / 1e6
            cost_bps = cm.get("base_bps", 5.0) + cm.get("k_bps_adv_millions", 50.0) / max(adv_m, 0.1)
            # approximate tercile alpha: top-bottom spread of fwd ret within tercile
            gg = g.set_index("ticker").reindex(sel).dropna()
            if len(gg) < 20:
                continue
            hi = gg["pred"].nlargest(max(1, len(gg) // 10)).index
            lo = gg["pred"].nsmallest(max(1, len(gg) // 10)).index
            ls = (lab5i.reindex([(d, t) for t in hi]).mean()
                  - lab5i.reindex([(d, t) for t in lo]).mean())
            if np.isfinite(ls):
                rows.append({"date": d, "net": ls - 2 * cost_bps / 1e4 * 0.3})  # ~30% weekly turnover est
        if rows:
            r = pd.Series([x["net"] for x in rows])
            terc_rows.append({"tercile": terc, "net_mean": float(r.mean()),
                              "nw_t": float(nw_tstat(pd.Series(r), 5)) if len(r) > 8 else np.nan,
                              "n_weeks": len(r)})
    gc = gate_c(pd.DataFrame(terc_rows), cfg["experiments"]["c_min_weeks"])
    out["C"] = {"gate": gc, "tercile_stats": terc_rows}
    print(f"  exp C: passing terciles={gc['passing_terciles']} gate={gc['gate_pass']}")

    # ---------- R5.5 selection ----------
    sel = holdout_selection(ga, exp_b, gc, sharpe_a_2x, np.nan)
    out["selection"] = sel
    print(f"  selection: {sel['selected']} — {sel['reason']}")
    (_out(cfg, "experiments_report.json")).write_text(
        json.dumps({k: v for k, v in out.items()}, indent=2, default=str))
    return out
