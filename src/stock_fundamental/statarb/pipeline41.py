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
    """R2 diagnostics battery (R2.1-R2.6)."""
    from .backtest import run_backtest, _load_matrix
    from .diagnostics import (FLOW_METRICS, build_inuniverse_factors, factor_regression,
                              failure_modes, ic_decay, jackknife_ic, liquidity_terciles,
                              overnight_intraday_ic, ttm_vintage_coverage,
                              turnover_distribution, within_sector_deciles)
    from .residuals import load_sic_classification

    out = {}
    # use the H5 lgbm model preds (recomputed if needed)
    res = results.get((5, "lgbm"))
    if res is None:
        res = run_backtest(cfg, 5, model="lgbm")
    # scores only — the backtest pred frame carries label columns that would
    # collide (suffix _x/_y) in every downstream merge with labels
    pred = res["pred"][["date", "ticker", "pred"]].copy()

    # R2.1 IC decay — the SAME fitted H5 model scores evaluated against each
    # horizon's labels (no retraining). Horizons 1/2/3/10d come from the aux
    # label build; horizons without labels report NaN explicitly.
    diag_cfg = cfg.get("diagnostics", {})
    decay_horizons = diag_cfg.get("ic_decay_horizons", [1, 2, 3, 5, 10, 20])
    labs = {}
    for h in sorted(set(decay_horizons) | {5, 20}):
        key = f"labels_{h}d"
        if key in cfg["paths"]:
            pth = _out(cfg, cfg["paths"][key])
            if pth.exists():
                labs[h] = pd.read_parquet(pth)
    decay = ic_decay(pred, labs, decay_horizons)
    out["ic_decay"] = decay.to_dict("records")
    n_missing = sum(1 for r in out["ic_decay"] if r["n_weeks"] == 0)
    print(f"  IC decay: {out['ic_decay']}")
    out["ic_decay_summary"] = (
        f"IC of the fitted H5 model against labels at {len(decay_horizons)} horizons; "
        f"missing-label horizons: {n_missing}. Half-life read: the horizon at which IC "
        f"halves vs the shortest horizon measures the harvestable decay.")

    # R2.2 overnight/intraday decomposition — wired into the diagnostics
    # artifact and report payloads.
    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))
    on_intra = overnight_intraday_ic(pred, panel, diag_cfg.get("oi_horizon", 5), trading_days)
    out["overnight_intraday"] = on_intra
    print(f"  overnight/intraday IC: {on_intra}")

    cls = load_sic_classification().set_index("ticker")
    lab5 = labs.get(5)
    feats = _load_matrix(cfg, "features")

    # R2.3 within-sector vol-adjusted deciles
    if lab5 is not None:
        lab5 = lab5.copy()
        lab5["date"] = pd.to_datetime(lab5["date"]).astype("datetime64[ns]")
        pred2 = pred.copy()
        pred2["date"] = pd.to_datetime(pred2["date"]).astype("datetime64[ns]")
        p2 = pred2.merge(lab5[["date", "ticker", "fwd_ret"]], on=["date", "ticker"])
        vol_s = feats.set_index(["date", "ticker"])["idio_vol"] if "idio_vol" in feats else None
        if vol_s is not None:
            vol_s = vol_s.copy()
            vol_s.index = pd.MultiIndex.from_arrays(
                [pd.to_datetime(vol_s.index.get_level_values(0)).astype("datetime64[ns]"),
                 vol_s.index.get_level_values(1)])
        ws = within_sector_deciles(p2, cls["sector"], vol=vol_s)
        out["within_sector_deciles"] = {
            "resid_mean": {int(k): float(v) for k, v in ws["resid_mean"].items() if np.isfinite(v)},
            "resid_voladj_mean": {int(k): float(v) for k, v in ws["resid_voladj_mean"].items() if np.isfinite(v)},
        }
        print(f"  within-sector vol-adjusted deciles: {out['within_sector_deciles']['resid_voladj_mean']}")

    # R2.4 ablation + FF5+MOM+STR regression (all legs built in-universe)
    abl = {}
    abl["full"] = res["checks"]["ic_mean"]
    out["ablation"] = abl
    preg = _out(cfg, "pit_regime.parquet")
    pit_regime = pd.read_parquet(preg) if preg.exists() else None
    uni = pd.read_parquet(_out(cfg, cfg["paths"]["universe"]))
    facs = build_inuniverse_factors(panel, uni, cls, features=feats, pit_regime=pit_regime)
    out["factor_legs"] = list(facs.columns)
    weekly = res.get("weekly")
    if weekly is not None and len(weekly) and len(facs):
        wr = weekly.set_index(pd.to_datetime(weekly["date"]))["ret_gross" if "ret_gross" in weekly else "ret"]
        out["factor_regression"] = factor_regression(wr, facs)
        print(f"  factor regression: legs={list(facs.columns)} "
              f"R2={out['factor_regression'].get('r2', float('nan')):.2f} "
              f"STR={out['factor_regression'].get('str_loading', float('nan')):.3f}")

    # R2.5 liquidity terciles — realized net alpha per tercile at ADV-scaled cost
    if lab5 is not None:
        raw = pivot(panel, "RawClose")
        vol = pivot(panel, "Volume")
        dv = (raw * vol).rolling(20, min_periods=20).median()
        p3 = pred2.merge(lab5[["date", "ticker", "label_rank", "fwd_ret"]],
                         on=["date", "ticker"], suffixes=("", "_l"))
        lt = liquidity_terciles(p3, dv, cfg.get("cost_model", {}))
        out["liquidity_terciles"] = lt.to_dict("records")
        print(f"  liquidity terciles: {out['liquidity_terciles']}")

    # R2.6 — failure modes, turnover distribution, jackknife IC stability
    if lab5 is not None:
        p4 = pred2.merge(lab5[["date", "ticker", "label_rank", "fwd_ret"]],
                         on=["date", "ticker"], suffixes=("", "_l"))
        out["jackknife_ic"] = jackknife_ic(p4)
        out["failure_modes"] = failure_modes(p4, weekly)
        print(f"  jackknife IC loo range: [{out['jackknife_ic'].get('loo_min'):.4f}, "
              f"{out['jackknife_ic'].get('loo_max'):.4f}] "
              f"sign-consistent={out['jackknife_ic'].get('sign_consistent')}")
    if weekly is not None and len(weekly):
        out["turnover_distribution"] = turnover_distribution(weekly)
        print(f"  turnover distribution: {out['turnover_distribution']}")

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


def _holdout_eval_a(cfg: dict, cfg_a: dict, panel: pd.DataFrame,
                    holdout_start: pd.Timestamp, groups, vol20, beta,
                    lab5: pd.DataFrame) -> dict:
    """Single final holdout evaluation of experiment A's frozen configuration:
    one ridge fit on ALL pre-holdout rows (label exit strictly before the
    holdout), scored once on holdout feature dates. No re-tuning (R5.5(f))."""
    from .backtest import _load_matrix
    from .book import simulate_sw
    from .harness import label_window
    from .model import train_ridge
    from .verify import nw_tstat, weekly_ic

    feats = _load_matrix(cfg_a, "features")
    lab = _load_matrix(cfg_a, "labels_20d")
    df = feats.merge(lab, on=["date", "ticker"], how="inner").dropna(subset=["label_rank"])
    df = df.rename(columns={"date": "feat_date"})
    df = df[df["feat_date"] >= cfg["harness"]["train_start"]]
    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))
    horizon = 20
    windows = label_window(pd.Series(df["feat_date"].unique()), trading_days, horizon)
    windows = windows.set_index("feat_date")
    ex = df["feat_date"].map(windows["exit"])
    train = df[(ex < holdout_start).fillna(False)]
    test = df[df["feat_date"] >= holdout_start]
    if len(train) < 500 or len(test) < 50:
        return {"summary": f"insufficient rows train={len(train)} test={len(test)}",
                "n_train": len(train), "n_test": len(test)}
    feat_cols = [c for c in feats.columns if c not in ("date", "ticker")]
    if cfg.get("ridge_drop_disp", True):
        feat_cols = [c for c in feat_cols if not c.endswith("_disp")]
    p = train_ridge(train[feat_cols].to_numpy(float), train["label_rank"].to_numpy(float),
                    test[feat_cols].to_numpy(float), cfg["model"]["ridge_alpha"])
    pred = test[["feat_date", "ticker", "label_rank"]].rename(columns={"feat_date": "date"})
    pred["pred"] = p
    pred["date"] = pd.to_datetime(pred["date"]).astype("datetime64[ns]")
    ic = weekly_ic(pred)
    weekly, diag = simulate_sw(pred[["date", "ticker", "pred"]], lab5, groups, vol20, beta, cfg,
                               rebalance_every=cfg["experiments"]["a_rebalance_weeks"])
    from .experiments import validation_sharpe_2x
    r = weekly["ret"].astype(float)
    sharpe1 = float(r.mean() / r.std() * np.sqrt(52)) if len(r) > 4 and r.std() > 0 else np.nan
    sharpe2 = validation_sharpe_2x(weekly) if len(weekly) > 4 else np.nan
    icm = float(ic.mean()) if len(ic) else np.nan
    return {"n_train": int(len(train)), "n_test": int(len(test)),
            "ic_mean": icm,
            "ic_tstat_nw": float(nw_tstat(ic, 5)) if len(ic) > 8 else np.nan,
            "n_weeks": int(len(ic)),
            "net_sharpe_1x": sharpe1, "net_sharpe_2x": sharpe2,
            "n_infeasible": diag["n_infeasible_rebalances"],
            "summary": (f"holdout IC={icm:.4f} over {len(ic)} weeks, "
                        f"net Sharpe @1x={sharpe1:.2f} @2x={sharpe2:.2f}")}


def _holdout_eval_b(cfg: dict, panel: pd.DataFrame, holdout_start: pd.Timestamp,
                    s_score, dv, cm: dict) -> dict:
    """Single final holdout evaluation of experiment B's frozen configuration:
    the OU s-score trading simulation over holdout Fridays only (s-scores are
    trailing-window quantities — no lookahead)."""
    from .experiments import per_trade_expectancy

    lab5 = pd.read_parquet(_out(cfg, cfg["paths"]["labels_5d"]))
    lab5["date"] = pd.to_datetime(lab5["date"]).astype("datetime64[ns]")
    fridays = pd.DatetimeIndex(sorted(lab5["date"].unique()))
    fridays = fridays[fridays >= holdout_start]
    thr = cfg["experiments"]["b_s_entry"]
    ss_fri = s_score.reindex(fridays, method="ffill", limit=5)
    lab_idx = lab5.set_index(["date", "ticker"])["fwd_ret"]
    trades = []
    positions: dict[str, dict] = {}
    for d in fridays:
        if d not in ss_fri.index:
            continue
        row = ss_fri.loc[d].dropna()
        sig = row[row.abs() > thr]
        for t in positions:
            r = lab_idx.get((d, t), np.nan)
            if np.isfinite(r):
                positions[t]["cum"] = (1 + positions[t]["cum"]) * (1 + positions[t]["sign"] * r) - 1
        for t in list(positions):
            cur_s = row.get(t, np.nan)
            if not np.isfinite(cur_s) or np.sign(cur_s) != -positions[t]["sign"] or abs(cur_s) < 0.2:
                adv_m = dv.loc[d, t] / 1e6 if (d in dv.index and t in dv.columns and np.isfinite(dv.loc[d, t])) else 10.0
                cost_bps = (cm.get("base_bps", 5.0) + cm.get("k_bps_adv_millions", 50.0) / max(adv_m, 0.1)) * 2
                trades.append({"ticker": t, "exit_date": d,
                               "net_bps": positions[t]["cum"] * 1e4 - cost_bps,
                               "cost_bps": cost_bps})
                del positions[t]
        for t, s in sig.items():
            if t not in positions:
                positions[t] = {"sign": -np.sign(s), "entry_date": d, "cum": 0.0}
    if len(fridays) and positions:
        d = fridays[-1]
        for t in list(positions):
            adv_m = dv.loc[d, t] / 1e6 if (d in dv.index and t in dv.columns and np.isfinite(dv.loc[d, t])) else 10.0
            cost_bps = (cm.get("base_bps", 5.0) + cm.get("k_bps_adv_millions", 50.0) / max(adv_m, 0.1)) * 2
            trades.append({"ticker": t, "exit_date": d,
                           "net_bps": positions[t]["cum"] * 1e4 - cost_bps,
                           "cost_bps": cost_bps})
    stats = per_trade_expectancy(pd.DataFrame(trades)) if trades else {"n_trades": 0}
    stats["summary"] = (f"holdout trades={stats.get('n_trades', 0)} "
                        f"ratio={stats.get('ratio', float('nan')):.2f} "
                        f"mean_net_bps={stats.get('mean_net_bps', float('nan')):.1f}")
    return stats


def run_experiments(cfg: dict, panel: pd.DataFrame) -> dict:
    """R5 experiments A/B/C with pre-registered gates — validation folds only.

    AC10/R5.5: the locked holdout (final holdout_years calendar years) is
    excluded from ALL validation-fold evaluation: any feature row whose label
    exit window enters the holdout is dropped pre-evaluation, and experiment
    B/C simulations are truncated at the last fully-pre-holdout week. The
    holdout is evaluated at most once, after the deterministic R5.5 selection,
    with artifact hashes recorded first.
    """
    from .backtest import run_backtest, _load_matrix
    from .book import simulate_sw
    from .experiments import (artifact_hashes, gate_a, gate_c, holdout_selection,
                              holdout_start_date, ou_sscores, pca_residuals,
                              per_trade_expectancy, preholdout_feat_mask,
                              validation_sharpe_2x)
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

    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))
    all_dates = pd.DatetimeIndex(sorted(lab5["date"].unique()))
    holdout_start = holdout_start_date(all_dates, cfg["harness"]["holdout_years"])
    out["holdout_start"] = str(holdout_start.date()) if holdout_start is not None else None
    print(f"  holdout starts {out['holdout_start']} — validation evaluation excludes "
          f"any row whose label window enters the locked window")

    def mask_preholdout(pred_df: pd.DataFrame, horizon: int) -> pd.DataFrame:
        if holdout_start is None:
            return pred_df
        m = preholdout_feat_mask(pred_df["date"], horizon, trading_days, holdout_start)
        return pred_df[m.to_numpy()]

    # ---------- Experiment A — slow composite ----------
    slow_feats = {"mom_12_1", "mom_6_1", "gross_profitability", "roe", "fcf_margin",
                  "earnings_yield", "book_price"}
    feats = _load_matrix(cfg, "features")
    keep = [c for c in feats.columns if c in slow_feats or c in ("date", "ticker")]
    feats_a = feats[keep]
    tmp = _out(cfg, "features_expA.parquet")
    feats_a.to_parquet(tmp, index=False)
    cfg_a = dict(cfg)
    cfg_a["paths"] = dict(cfg["paths"]); cfg_a["paths"]["features"] = "features_expA.parquet"
    res_a = run_backtest(cfg_a, 20, model="ridge")
    pred_a = res_a["pred"].copy()
    pred_a["date"] = pd.to_datetime(pred_a["date"]).astype("datetime64[ns]")
    n_pre_filter = len(pred_a)
    pred_a = mask_preholdout(pred_a, 20)
    print(f"  exp A validation discipline: dropped {n_pre_filter - len(pred_a)} rows "
          f"whose 20d label window enters the holdout")
    ic_a = weekly_ic(pred_a)
    preds_a = pred_a[["date", "ticker", "pred"]]
    weekly_a, diag_a = simulate_sw(preds_a, lab5, groups, vol20, beta, cfg,
                                   rebalance_every=cfg["experiments"]["a_rebalance_weeks"])
    if holdout_start is not None and len(weekly_a):
        wm = preholdout_feat_mask(weekly_a["date"], 5, trading_days, holdout_start)
        weekly_a = weekly_a[wm.to_numpy()]
    sharpe_a_2x = validation_sharpe_2x(weekly_a)
    ga = gate_a(ic_a, sharpe_a_2x, min_weeks)
    out["A"] = {"gate": ga, "n_infeasible": diag_a["n_infeasible_rebalances"]}
    print(f"  exp A: IC={ga['ic_mean']:.4f} sharpe2x={sharpe_a_2x:.2f} gate={ga['gate_pass']}")

    # R5.1 — 60d horizon reported but NOT gated
    p60 = _out(cfg, cfg["paths"].get("labels_60d", "labels_60d.parquet"))
    if p60.exists():
        res_a60 = run_backtest(cfg_a, 60, model="ridge")
        pred_a60 = res_a60["pred"].copy()
        pred_a60["date"] = pd.to_datetime(pred_a60["date"]).astype("datetime64[ns]")
        pred_a60 = mask_preholdout(pred_a60, 60)
        ic60 = weekly_ic(pred_a60)
        out["A"]["h60"] = {"ic_mean": float(ic60.mean()) if len(ic60) else np.nan,
                           "ic_tstat_nw": float(nw_tstat(ic60, 13)) if len(ic60) > 16 else np.nan,
                           "n_weeks": int(len(ic60)), "gated": False}
        print(f"  exp A 60d (reported, gate-free): IC={out['A']['h60']['ic_mean']:.4f} "
              f"n={out['A']['h60']['n_weeks']}")
    else:
        out["A"]["h60"] = {"error": "labels_60d.parquet absent — rebuild labels with aux_horizons"}
        print("  exp A 60d: labels_60d.parquet absent (pending labels rebuild)")

    # ---------- Experiment B — fast reversal (PCA/OU) ----------
    from .prices import pivot
    close = pivot(panel, "Close")
    ret = close.pct_change(fill_method=None).drop(columns=[cfg["flight"]["market_ticker"]], errors="ignore")
    print("  exp B: computing PCA residuals (this is slow)...")
    presid = pca_residuals(ret, cfg["experiments"]["b_pca_factors"])
    s_score = ou_sscores(presid, cfg["experiments"]["b_ar1_window"])
    thr = cfg["experiments"]["b_s_entry"]
    fridays_all = pd.DatetimeIndex(sorted(lab5["date"].unique()))
    if holdout_start is not None:
        vmask = preholdout_feat_mask(pd.Series(fridays_all), 5, trading_days, holdout_start)
        fridays = fridays_all[vmask.to_numpy()]
    else:
        fridays = fridays_all
    ss_fri = s_score.reindex(fridays, method="ffill", limit=5)
    lab_idx = lab5.set_index(["date", "ticker"])["fwd_ret"]
    dv = (pivot(panel, "RawClose") * pivot(panel, "Volume")).rolling(20, min_periods=20).median()
    cm = cfg.get("cost_model", {})
    trades = []
    weekly_b = []
    positions: dict[str, dict] = {}
    for d in fridays:
        if d not in ss_fri.index:
            continue
        row = ss_fri.loc[d].dropna()
        row = row[[t for t in row.index if (d, t) in groups.index]]
        sig = row[row.abs() > thr]
        wk_cost = 0.0
        pos_rets = []
        for t in positions:
            r = lab_idx.get((d, t), np.nan)
            if np.isfinite(r):
                positions[t]["cum"] = (1 + positions[t]["cum"]) * (1 + positions[t]["sign"] * r) - 1
                pos_rets.append(positions[t]["sign"] * r)
        for t in list(positions):
            cur_s = row.get(t, np.nan)
            if not np.isfinite(cur_s) or np.sign(cur_s) != -positions[t]["sign"] or abs(cur_s) < 0.2:
                adv_m = dv.loc[d, t] / 1e6 if (d in dv.index and t in dv.columns and np.isfinite(dv.loc[d, t])) else 10.0
                cost_bps = (cm.get("base_bps", 5.0) + cm.get("k_bps_adv_millions", 50.0) / max(adv_m, 0.1)) * 2
                trades.append({"ticker": t, "exit_date": d,
                               "net_bps": positions[t]["cum"] * 1e4 - cost_bps,
                               "cost_bps": cost_bps})
                wk_cost += cost_bps / 1e4
                del positions[t]
        for t, s in sig.items():
            if t not in positions:
                adv_m = dv.loc[d, t] / 1e6 if (d in dv.index and t in dv.columns and np.isfinite(dv.loc[d, t])) else 10.0
                wk_cost += (cm.get("base_bps", 5.0) + cm.get("k_bps_adv_millions", 50.0) / max(adv_m, 0.1)) / 1e4
                positions[t] = {"sign": -np.sign(s), "entry_date": d, "cum": 0.0}
        # validation weekly book series (equal-notional positions, gross
        # normalized by open positions — documented research approximation for
        # the R5.5(d) net-Sharpe comparison; NOT the gate statistic)
        n_open = max(len(positions), 1)
        gross = float(np.mean(pos_rets)) if pos_rets else 0.0
        weekly_b.append({"date": d, "ret_gross": gross, "cost": wk_cost / n_open})
    # force-close residual positions at the last validation Friday — no
    # holdout-period P&L ever enters validation statistics
    if len(fridays) and positions:
        d = fridays[-1]
        for t in list(positions):
            adv_m = dv.loc[d, t] / 1e6 if (d in dv.index and t in dv.columns and np.isfinite(dv.loc[d, t])) else 10.0
            cost_bps = (cm.get("base_bps", 5.0) + cm.get("k_bps_adv_millions", 50.0) / max(adv_m, 0.1)) * 2
            trades.append({"ticker": t, "exit_date": d,
                           "net_bps": positions[t]["cum"] * 1e4 - cost_bps,
                           "cost_bps": cost_bps})
        positions = {}
    weekly_b = pd.DataFrame(weekly_b)
    exp_b = per_trade_expectancy(pd.DataFrame(trades))
    exp_b["gate_pass"] = bool(exp_b.get("gate_pass") and exp_b["n_trades"] >= cfg["experiments"]["b_min_trades"])
    sharpe_b_2x = validation_sharpe_2x(weekly_b) if len(weekly_b) > 8 else np.nan
    out["B"] = {"gate": exp_b, "net_sharpe_2x": sharpe_b_2x, "n_validation_weeks": int(len(weekly_b))}
    print(f"  exp B: trades={exp_b['n_trades']} ratio={exp_b.get('ratio', float('nan')):.2f} "
          f"sharpe2x={sharpe_b_2x:.2f} gate={exp_b['gate_pass']}")

    # ---------- Experiment C — liquidity/cost study ----------
    # certified-book (score-weighted simulate_sw) net alpha per ADV tercile at
    # 1x ADV-scaled cost on REALIZED turnover; validation weeks only
    res5 = run_backtest(cfg, 5, model="lgbm")
    preds5 = res5["pred"][["date", "ticker", "pred"]].copy()
    preds5["date"] = pd.to_datetime(preds5["date"]).astype("datetime64[ns]")
    n5_pre = len(preds5)
    preds5 = mask_preholdout(preds5, 5)
    print(f"  exp C validation discipline: dropped {n5_pre - len(preds5)} rows "
          f"whose 5d label window enters the holdout")
    dv_stack = dv.stack()
    dv_stack.index.names = ["date", "ticker"]
    cfg0 = dict(cfg); cfg0["portfolio"] = dict(cfg["portfolio"])
    cfg0["portfolio"]["cost_bps_per_side"] = 0.0   # ADV-scaled cost applied per week below
    terc_rows = []
    for terc in [1, 2, 3]:
        tparts = []
        for d, g in preds5.groupby("date"):
            if d not in dv_stack.index.get_level_values(0):
                continue
            dv_d = dv_stack.loc[d].dropna()
            if len(dv_d) < 30:
                continue
            q = pd.qcut(dv_d.rank(method="first"), 3, labels=[1, 2, 3])
            sel = set(q[q == terc].index)
            gg = g[g["ticker"].isin(sel)]
            if len(gg) >= 20:
                tparts.append(gg)
        if not tparts:
            terc_rows.append({"tercile": terc, "net_mean": np.nan, "nw_t": np.nan, "n_weeks": 0})
            continue
        pt = pd.concat(tparts)
        wt, _diagt = simulate_sw(pt, lab5, groups, vol20, beta, cfg0)
        rows = []
        for _, wrow in wt.iterrows():
            d = pd.Timestamp(wrow["date"])
            if d not in dv_stack.index.get_level_values(0):
                continue
            dv_d = dv_stack.loc[d].dropna()
            if len(dv_d) < 30:
                continue
            q = pd.qcut(dv_d.rank(method="first"), 3, labels=[1, 2, 3])
            mem = q[q == terc].index
            adv_m = dv_d.reindex(mem).mean() / 1e6
            rate = (cm.get("base_bps", 5.0) + cm.get("k_bps_adv_millions", 50.0) / max(adv_m, 0.1)) / 1e4
            net = wrow["ret_gross"] - wrow["turnover"] * rate
            if np.isfinite(net):
                rows.append({"date": d, "net": float(net)})
        if rows:
            r = pd.Series([x["net"] for x in rows],
                          index=pd.DatetimeIndex([x["date"] for x in rows]))
            terc_rows.append({"tercile": terc, "net_mean": float(r.mean()),
                              "nw_t": float(nw_tstat(r, 5)) if len(r) > 8 else np.nan,
                              "n_weeks": int(len(r))})
        else:
            terc_rows.append({"tercile": terc, "net_mean": np.nan, "nw_t": np.nan, "n_weeks": 0})
    gc = gate_c(pd.DataFrame(terc_rows), cfg["experiments"]["c_min_weeks"])
    out["C"] = {"gate": gc, "tercile_stats": terc_rows,
                "construction": "certified score-weighted book (simulate_sw) per tercile, "
                                "net of ADV-scaled cost on realized turnover, validation weeks only"}
    print(f"  exp C: passing terciles={gc['passing_terciles']} gate={gc['gate_pass']}")

    # R5.5(g): the artifact-hash record needs the on-disk config file; the
    # conventional default path is used when the loader did not thread one.
    if "_config_path" not in cfg:
        from pathlib import Path as _P
        for cand in ["config/statarb.yaml"]:
            if _P(cand).exists():
                cfg["_config_path"] = cand
                break

    # ---------- R5.5 selection (deterministic, pre-registered) ----------
    sel = holdout_selection(ga, exp_b, gc, sharpe_a_2x, sharpe_b_2x)
    out["selection"] = sel
    print(f"  selection: {sel['selected']} — {sel['reason']}")

    # ---------- single holdout evaluation (at most once) ----------
    if sel.get("touch_holdout") and holdout_start is not None:
        # R5.5(g): artifact hashes recorded BEFORE the holdout evaluation
        hashes = artifact_hashes(cfg)
        out["artifact_hashes"] = hashes
        out["holdout_access_log"] = {
            "recorded_before_evaluation": True,
            "timestamp": pd.Timestamp.utcnow().isoformat(),
            "selected": sel["selected"],
        }
        print(f"  artifact hashes recorded pre-holdout: git={hashes.get('git_sha')}")
        if sel["selected"] == "A":
            out["holdout"] = _holdout_eval_a(cfg, cfg_a, panel, holdout_start,
                                             groups, vol20, beta, lab5)
        else:
            out["holdout"] = _holdout_eval_b(cfg, panel, holdout_start, s_score, dv, cm)
        print(f"  holdout ({sel['selected']}): {out['holdout'].get('summary')}")
    else:
        out["holdout"] = None
        out["holdout_access_log"] = {"recorded_before_evaluation": False,
                                     "reason": "no holdout evaluation — selection hierarchy "
                                               "did not select a deployable configuration"}
        print("  no holdout evaluation per R5.5 (locked window untouched)")

    (_out(cfg, "experiments_report.json")).write_text(
        json.dumps({k: v for k, v in out.items()}, indent=2, default=str))
    return out
