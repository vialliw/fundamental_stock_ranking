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


def nw_tstat(x: pd.Series, lag: int) -> float:
    """Newey-West t-stat of the mean with Bartlett kernel, lag L (P4.1 R1.7).

    Overlapping-horizon ICs are autocorrelated; the iid t-stat overstates
    significance. var(mean) = (1/T) * sum_{h=-L..L} (1 - |h|/(L+1)) * cov_h.
    """
    x = pd.Series(x).dropna()
    T = len(x)
    if T < lag + 3:
        return np.nan
    xc = x - x.mean()
    gamma0 = float((xc * xc).mean())
    var_mean = gamma0
    for h in range(1, lag + 1):
        cov = float((xc.iloc[h:].to_numpy() * xc.iloc[:-h].to_numpy()).mean())
        var_mean += 2 * (1 - h / (lag + 1)) * cov
    var_mean /= T
    if var_mean <= 0:
        return np.nan
    return float(x.mean() / np.sqrt(var_mean))


def decile_returns(pred: pd.DataFrame, ret_col: str = "fwd_ret") -> pd.Series:
    """Mean realized return by predicted decile (monotonicity check)."""
    df = pred.copy()
    df["dec"] = df.groupby("date")["pred"].transform(
        lambda s: pd.qcut(s.rank(method="first"), 10, labels=False))
    return df.groupby("dec")[ret_col].mean()


def verify_all(pred: pd.DataFrame, weekly: pd.DataFrame, importances: np.ndarray | None,
               feature_names: list[str], cost2x_weekly: pd.DataFrame | None,
               horizon: int = 5, nw_lag: int | None = None) -> dict:
    """The seven CSER2 checks. pred cols: date,ticker,pred,label_rank,fwd_ret.

    P4.1: Newey-West t-stats for overlapping horizons (R1.7); cost decomposition
    — gross Sharpe, cost drag, break-even cost, traded-notional turnover (R1.8).
    """
    lag = nw_lag if nw_lag is not None else int(np.ceil(horizon / 5) + 1)
    ic = weekly_ic(pred)
    checks = {
        "ic_mean": ic.mean(),
        "ic_tstat": ic.mean() / (ic.std() / np.sqrt(len(ic))) if len(ic) > 2 else np.nan,
        "ic_tstat_nw": nw_tstat(ic, lag),
        "nw_lag": lag,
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

    # net Sharpe at 1x and 2x cost + cost decomposition (R1.8)
    if len(weekly):
        r = weekly["ret"]
        checks["sharpe_1x"] = r.mean() / r.std() * np.sqrt(52) if r.std() > 0 else np.nan
        if cost2x_weekly is not None and len(cost2x_weekly):
            r2 = cost2x_weekly["ret"]
            checks["sharpe_2x"] = r2.mean() / r2.std() * np.sqrt(52) if r2.std() > 0 else np.nan
        checks["ann_ret_1x"] = r.mean() * 52
        checks["avg_turnover_wk"] = weekly["turnover"].mean()
        if "ret_gross" in weekly.columns:
            g = weekly["ret_gross"]
            checks["sharpe_gross"] = g.mean() / g.std() * np.sqrt(52) if g.std() > 0 else np.nan
            checks["ann_ret_gross"] = g.mean() * 52
            cost_wk = weekly["cost"].mean() if "cost" in weekly.columns else np.nan
            checks["cost_drag_bps_wk"] = cost_wk * 1e4
            checks["cost_drag_pct_yr"] = cost_wk * 52 * 100
            # break-even cost per side (bps): gross weekly ret / weekly turnover
            to = weekly["turnover"].mean()
            checks["breakeven_cost_bps_side"] = (g.mean() / to) * 1e4 if to > 0 else np.nan

    if importances is not None and len(importances):
        imp = pd.Series(importances, index=feature_names)
        checks["top_feature_share"] = float(imp.max() / imp.sum()) if imp.sum() > 0 else np.nan
        checks["top_feature"] = imp.idxmax()
    return checks
