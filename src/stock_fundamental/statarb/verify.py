"""P4.0 R7 — the CSER2 seven-check verification table."""
from __future__ import annotations

import numpy as np
import pandas as pd


def weekly_ic(pred: pd.DataFrame, label_col: str = "label_rank") -> pd.Series:
    """Per-date Spearman IC of pred vs label (Pearson on ranks — no scipy)."""
    ics = {}
    for d, g in pred.groupby("date"):
        x = g.set_index("ticker")["pred"]
        y = g.set_index("ticker")[label_col]
        both = pd.concat([x, y], axis=1).dropna()
        if len(both) >= 20:
            ics[d] = both.iloc[:, 0].rank().corr(both.iloc[:, 1].rank())
    return pd.Series(ics)


def decile_returns(pred: pd.DataFrame, ret_col: str = "fwd_ret") -> pd.Series:
    """Mean realized return by predicted decile (monotonicity check)."""
    df = pred.copy()
    df["dec"] = df.groupby("date")["pred"].transform(
        lambda s: pd.qcut(s.rank(method="first"), 10, labels=False))
    return df.groupby("dec")[ret_col].mean()


def verify_all(pred: pd.DataFrame, weekly: pd.DataFrame, importances: np.ndarray | None,
               feature_names: list[str], cost2x_weekly: pd.DataFrame | None) -> dict:
    """The seven CSER2 checks. pred cols: date,ticker,pred,label_rank,fwd_ret."""
    ic = weekly_ic(pred)
    checks = {
        "ic_mean": ic.mean(),
        "ic_tstat": ic.mean() / (ic.std() / np.sqrt(len(ic))) if len(ic) > 2 else np.nan,
        "ic_n_weeks": len(ic),
        "ic_by_year": ic.groupby(ic.index.year).mean().to_dict(),
        "ic_pos_years": int((ic.groupby(ic.index.year).mean() > 0).sum()),
    }
    dec = decile_returns(pred)
    checks["deciles"] = dec.to_dict()
    checks["decile_monotonic"] = bool(dec.diff().dropna().gt(-dec.abs().mean() * 2).all())
    checks["decile_spread_top_bottom"] = dec.get(9, np.nan) - dec.get(0, np.nan)

    # shuffled-label check
    sh = pred.copy()
    rng = np.random.default_rng(0)
    sh["label_rank"] = sh.groupby("date")["label_rank"].transform(
        lambda s: pd.Series(rng.permutation(s.values), index=s.index))
    checks["ic_shuffled"] = weekly_ic(sh).mean()

    # +1w lagged decay: this week's pred vs NEXT week's label
    dates = sorted(pred["date"].unique())
    next_of = {d: dates[i + 1] for i, d in enumerate(dates) if i + 1 < len(dates)}
    lag = pred[["date", "ticker", "pred"]].copy()
    lag["date"] = lag["date"].map(next_of)
    lag = lag.dropna(subset=["date"])
    merged = lag.merge(pred[["date", "ticker", "label_rank"]],
                       on=["date", "ticker"])
    checks["ic_lag1w"] = weekly_ic(merged).mean()

    # net Sharpe at 1x and 2x cost
    if len(weekly):
        r = weekly["ret"]
        checks["sharpe_1x"] = r.mean() / r.std() * np.sqrt(52) if r.std() > 0 else np.nan
        if cost2x_weekly is not None and len(cost2x_weekly):
            r2 = cost2x_weekly["ret"]
            checks["sharpe_2x"] = r2.mean() / r2.std() * np.sqrt(52) if r2.std() > 0 else np.nan
        checks["ann_ret_1x"] = r.mean() * 52
        checks["avg_turnover_wk"] = weekly["turnover"].mean()

    if importances is not None and len(importances):
        imp = pd.Series(importances, index=feature_names)
        checks["top_feature_share"] = float(imp.max() / imp.sum()) if imp.sum() > 0 else np.nan
        checks["top_feature"] = imp.idxmax()
    return checks
