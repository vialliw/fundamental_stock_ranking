"""P4.0 — backtest orchestrator: folds -> train -> predict -> verify -> report."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .harness import label_window, folds, purge_train, assert_no_overlap
from .model import train_ridge, train_lgbm, ridge_alpha_cv
from .portfolio import simulate
from .prices import load_or_fetch_panel, pivot
from .residuals import load_sic_classification
from .verify import verify_all, weekly_ic

FEAT_EXCLUDE = {"date", "ticker"}


def _load_matrix(cfg: dict, name: str) -> pd.DataFrame:
    return pd.read_parquet(Path(cfg["paths"]["out_dir"]) / cfg["paths"][name])


def _cache_path(cfg: dict, horizon: int, label_col: str, model: str) -> Path:
    fstem = Path(cfg["paths"]["features"]).stem
    return Path(cfg["paths"]["out_dir"]) / f"backtest_cache_{horizon}_{model}_{label_col}_{fstem}.parquet"


def _fresh(cfg: dict, cache: Path, horizon: int) -> bool:
    """Cache is fresh when newer than both input matrices."""
    if not cache.exists():
        return False
    import os
    cmt = os.path.getmtime(cache)
    for name in ["features", f"labels_{horizon}d"]:
        fp = Path(cfg["paths"]["out_dir"]) / cfg["paths"][name]
        if fp.exists() and os.path.getmtime(fp) > cmt:
            return False
    return True


def run_backtest(cfg: dict, horizon: int, label_col: str = "label_rank",
                 model: str = "lgbm", use_cache: bool = True) -> dict:
    cache = _cache_path(cfg, horizon, label_col, model)
    if use_cache and _fresh(cfg, cache, horizon):
        blob = pd.read_parquet(cache)
        import json as _json
        meta = _json.loads(cache.with_suffix(".json").read_text())
        return {"pred": blob, "checks": meta["checks"], "fold_log": meta["fold_log"],
                "weekly": pd.read_parquet(str(cache) + ".weekly.parquet") if (Path(str(cache) + ".weekly.parquet")).exists() else None,
                "importances": meta.get("importances")}
    feats = _load_matrix(cfg, "features")
    lab = _load_matrix(cfg, f"labels_{horizon}d")
    panel = load_or_fetch_panel(cfg)
    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))

    df = feats.merge(lab, on=["date", "ticker"], how="inner").dropna(subset=[label_col])
    df = df.rename(columns={"date": "feat_date"})
    H = cfg["harness"]
    df = df[df["feat_date"] >= H["train_start"]]

    windows = label_window(df["feat_date"].unique(), trading_days, horizon)
    windows = windows.set_index("feat_date")
    win_map = windows
    dates = pd.DatetimeIndex(sorted(df["feat_date"].unique()))
    fold_defs = folds(dates, H["holdout_years"])

    feat_cols = [c for c in feats.columns if c not in FEAT_EXCLUDE]
    # P4.1 R1.4 — degenerate within-industry-constant context features are
    # excluded from the ridge feature set entirely (kept for lgbm pending R2.4)
    if model == "ridge" and cfg.get("ridge_drop_disp", True):
        feat_cols = [c for c in feat_cols if not c.endswith("_disp")]
    sector_map = load_sic_classification().set_index("ticker")["sector"]

    preds = []
    importances = []
    fold_log = []
    for f in fold_defs:
        test = df[df["feat_date"].dt.year == f["test_year"]]
        train = df[df["feat_date"].dt.year.isin(f["train_years"])]
        t_entries = windows.loc[test["feat_date"].unique(), "entry"]
        t_exits = windows.loc[test["feat_date"].unique(), "exit"]
        test_window = (t_entries.min(), t_exits.max())
        tr, n_purged = purge_train(train, windows.reset_index(),
                                   test_window, horizon, trading_days)
        tw = windows.reindex(tr["feat_date"])
        assert_no_overlap(tw, test_window)

        Xtr = tr[feat_cols].to_numpy(float)
        ytr = tr[label_col].to_numpy(float)
        Xte = test[feat_cols].to_numpy(float)
        if model == "ridge":
            alpha = cfg["model"]["ridge_alpha"]
            cv_log = None
            if "model_cv" in cfg:
                tr_cv = tr[["feat_date"] + feat_cols].copy()
                tr_cv["__label__"] = ytr
                alpha, cv_log = ridge_alpha_cv(
                    tr_cv, None, feat_cols, windows, trading_days, horizon,
                    cfg["model_cv"]["ridge_alpha_grid"],
                    cfg["model_cv"]["inner_folds"], purge_train)
            p = train_ridge(Xtr, ytr, Xte, alpha)
            imp = None
        else:
            cv_log = None
            p, imp = train_lgbm(Xtr, ytr, Xte, cfg["model"]["lgbm"])
            importances.append(imp)
        t = test[["feat_date", "ticker", label_col, "fwd_ret"]].copy()
        t = t.rename(columns={"feat_date": "date", label_col: "label_rank"})
        t["pred"] = p
        preds.append(t)
        fold_log.append({"test_year": f["test_year"], "n_train": len(tr),
                         "n_test": len(test), "n_purged": n_purged,
                         "ridge_alpha": cv_log.get("chosen") if cv_log else None,
                         "ridge_alpha_scores": cv_log.get("alpha_scores") if cv_log else None})

    pred = pd.concat(preds, ignore_index=True)
    _pred_cache = pred  # noqa: F841
    weekly = simulate(horizon, pred[["date", "ticker", "pred"]],
                      lab, sector_map, cfg)
    # 2x cost variant
    cfg2 = dict(cfg); cfg2["portfolio"] = dict(cfg["portfolio"])
    cfg2["portfolio"]["cost_bps_per_side"] = cfg["portfolio"]["cost_bps_per_side"] * 2
    weekly2 = simulate(horizon, pred[["date", "ticker", "pred"]], lab, sector_map, cfg2)

    imp_mean = np.mean(importances, axis=0) if importances else None
    checks = verify_all(pred, weekly, imp_mean, feat_cols, weekly2, horizon=horizon)
    checks["model"] = model
    checks["horizon"] = horizon
    checks["folds"] = fold_log
    # sensitivity: market-only label residualization
    if label_col == "label_rank" and "label_rank_mkt" in lab.columns:
        ic_mkt = weekly_ic(
            pred.merge(lab[["date", "ticker", "label_rank_mkt"]], on=["date", "ticker"]),
            label_col="label_rank_mkt")
        checks["ic_mean_mkt_label"] = ic_mkt.mean()
        checks["ic_tstat_mkt_label"] = (ic_mkt.mean() / (ic_mkt.std() / np.sqrt(len(ic_mkt)))
                                      if len(ic_mkt) > 2 else np.nan)
    if use_cache:
        import json as _json
        pred.to_parquet(cache, index=False)
        if weekly is not None:
            weekly.to_parquet(str(cache) + ".weekly.parquet", index=False)
        cache.with_suffix(".json").write_text(_json.dumps(
            {"checks": checks, "fold_log": fold_log}, default=str))
    return {"checks": checks, "pred": pred, "weekly": weekly}
