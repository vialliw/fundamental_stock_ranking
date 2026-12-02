"""P4.0 R6 — ridge baseline + LightGBM (spec §4: LGBM must beat ridge)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def _fit_ridge(X: np.ndarray, y: np.ndarray, alpha: float):
    """Closed-form ridge; mean-impute fit on train only (C5)."""
    mu = np.nanmean(X, axis=0)
    mu = np.where(np.isnan(mu), 0.0, mu)
    Xi = np.where(np.isnan(X), mu, X)
    Xa = np.hstack([Xi, np.ones((len(Xi), 1))])
    reg = np.eye(Xa.shape[1]) * alpha
    reg[-1, -1] = 0.0
    w = np.linalg.solve(Xa.T @ Xa + reg, Xa.T @ y)
    return w, mu


def _pred_ridge(model, X: np.ndarray) -> np.ndarray:
    w, mu = model
    Xi = np.where(np.isnan(X), mu, X)
    return np.hstack([Xi, np.ones((len(Xi), 1))]) @ w


def train_ridge(Xtr, ytr, Xte, alpha: float) -> np.ndarray:
    return _pred_ridge(_fit_ridge(Xtr, ytr, alpha), Xte)


def ridge_alpha_cv(Xtr: pd.DataFrame, ytr: pd.Series, feat_cols: list[str],
                   windows: pd.DataFrame, trading_days: pd.DatetimeIndex,
                   horizon: int, grid: list[float], n_inner: int,
                   purge_fn) -> tuple[float, dict]:
    """P4.1 R1.6 — purged inner time-series CV for ridge alpha.

    Xtr: train rows with feat_date column; ytr: label aligned to rows.
    Inner splits: n_inner sequential validation windows over the train date
    range; for each, inner-train rows are purged with the same overlap+embargo
    semantics as the outer harness (embargo = experiment horizon). Selection by
    mean validation IC (Spearman of pred vs label per date, averaged).
    Returns (best_alpha, log).
    """
    dates = pd.DatetimeIndex(sorted(Xtr["feat_date"].unique()))
    if len(dates) < n_inner + 2:
        return grid[0], {"reason": "insufficient dates", "chosen": grid[0]}
    # validation windows = the last n_inner equal-sized contiguous date blocks
    blocks = np.array_split(dates, n_inner + 1)[1:]
    scores = {a: [] for a in grid}
    X = Xtr  # rows: feat_date + feat_cols + label
    for blk in blocks:
        if not len(blk):
            continue
        val_mask = X["feat_date"].isin(blk)
        val = X[val_mask]
        tr = X[~val_mask & (X["feat_date"] < blk[0])]
        if tr.empty or val.empty:
            continue
        t_entries = windows.loc[val["feat_date"].unique(), "entry"]
        t_exits = windows.loc[val["feat_date"].unique(), "exit"]
        test_window = (t_entries.min(), t_exits.max())
        trp, _ = purge_fn(tr, windows.reset_index(), test_window, horizon, trading_days)
        if len(trp) < 100:
            continue
        Xtrin = trp[feat_cols].to_numpy(float)
        ytrin = trp["__label__"].to_numpy(float)
        Xv = val[feat_cols].to_numpy(float)
        for a in grid:
            pv = train_ridge(Xtrin, ytrin, Xv, a)
            tmp = val[["feat_date", "__label__"]].copy()
            tmp["pred"] = pv
            ics = []
            for d, g in tmp.groupby("feat_date"):
                both = g.dropna()
                if len(both) >= 20:
                    ics.append(both["pred"].rank().corr(both["__label__"].rank()))
            if ics:
                scores[a].append(float(np.mean(ics)))
    mean_scores = {a: float(np.mean(v)) if v else -np.inf for a, v in scores.items()}
    best = max(mean_scores, key=mean_scores.get)
    if mean_scores[best] == -np.inf:
        best = grid[0]
    return best, {"alpha_scores": mean_scores, "chosen": best}


def train_lgbm(Xtr, ytr, Xte, params: dict) -> tuple[np.ndarray, np.ndarray]:
    import lightgbm as lgb
    m = lgb.LGBMRegressor(**params, verbose=-1)
    m.fit(Xtr, ytr)
    return m.predict(Xte), m.feature_importances_
