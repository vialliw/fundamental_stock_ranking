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


def train_lgbm(Xtr, ytr, Xte, params: dict) -> tuple[np.ndarray, np.ndarray]:
    import lightgbm as lgb
    m = lgb.LGBMRegressor(**params, verbose=-1)
    m.fit(Xtr, ytr)
    return m.predict(Xte), m.feature_importances_
