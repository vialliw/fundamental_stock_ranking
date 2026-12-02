"""P4.0 R4 — forward residual-return labels, 5d + 20d (user-locked).

Day-count convention (spec C9): entry session = day 1; exit = close of the
H-th trading day counting entry. Entry = first XNYS session after feature
Friday D (adjusted Open). Example: D=Fri 2026-01-02 -> entry Mon 01-05 open
-> 5d exits Fri 01-09 close; 20d exits Fri 01-30 close.

Residualizations (both required, AC6):
  - industry-median subtraction (independent of the OLS feature model)
  - market-only: r - beta*r_SPY, beta = rolling 120d OLS r_i~r_SPY fitted <= D
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .prices import load_or_fetch_panel, pivot
from .residuals import load_sic_classification
from .universe import friday_grid


def _forward_ret(close: pd.DataFrame, open_: pd.DataFrame, entry_i: np.ndarray, H: int,
                 fridays: pd.DatetimeIndex) -> pd.DataFrame:
    """fwd return open(entry)->close(entry+H-1); entry_i = positional idx per Friday.

    Rows are keyed by the feature Friday D (join key vs features); the return
    itself runs from the entry session after D through exit = entry+H-1.
    """
    dates = close.index
    vals = np.full((len(entry_i), close.shape[1]), np.nan)
    for j, ei in enumerate(entry_i):
        if np.isnan(ei):
            continue
        ei = int(ei)
        xi = ei + H - 1
        if xi < len(dates):
            vals[j] = (close.iloc[xi].to_numpy() / open_.iloc[ei].to_numpy()) - 1.0
    return pd.DataFrame(vals, index=fridays, columns=close.columns)


def _median_grouped(df: pd.DataFrame, group: pd.Series, min_n: int) -> pd.DataFrame:
    g = df.T.groupby(group)
    n = g.count().T          # date x group member counts
    med = g.median().T       # date x group medians
    gmap = df.columns.map(group)
    med_v = med.to_numpy()[:, np.searchsorted(med.columns, gmap.values)]
    n_v = n.to_numpy()[:, np.searchsorted(n.columns, gmap.values)]
    out = pd.DataFrame(med_v, index=df.index, columns=df.columns)
    return out.where(pd.DataFrame(n_v, index=df.index, columns=df.columns) >= min_n)


def _ols_beta(r_i: pd.DataFrame, r_m: pd.Series, W: int) -> pd.DataFrame:
    """Rolling OLS slope of r_i on r_m, window W, fitted <= each date."""
    sm = r_m.rolling(W, min_periods=W).mean()
    sm2 = (r_m ** 2).rolling(W, min_periods=W).mean()
    sy = r_i.rolling(W, min_periods=W).mean()
    smy = r_i.mul(r_m, axis=0).rolling(W, min_periods=W).mean()
    cov = smy - sy.mul(sm, axis=0)
    var = sm2 - sm ** 2
    return cov.div(var.where(var.abs() > 1e-12), axis=0)


def build_labels(cfg: dict, panel: pd.DataFrame | None = None) -> dict[int, pd.DataFrame]:
    if panel is None:
        panel = load_or_fetch_panel(cfg)
    L = cfg["labels"]
    min_n = L["median_min_n"]
    mkt = cfg["flight"]["market_ticker"]

    close = pivot(panel, "Close")
    open_ = pivot(panel, "Open")
    ret = close.pct_change(fill_method=None)

    fridays = friday_grid(close.index)
    dates = close.index
    pos = {d: i for i, d in enumerate(dates)}
    entry_i = np.array([
        float(next((pos[d] for d in dates if d > f), np.nan)) for f in fridays
    ])

    cls = load_sic_classification().set_index("ticker")
    ind = pd.Series(close.columns.map(cls["industry"]).fillna("Unknown"), index=close.columns)
    sec = pd.Series(close.columns.map(cls["sector"]).fillna("Unknown"), index=close.columns)
    glob = pd.Series("all", index=close.columns)

    # market beta for the sensitivity label (fitted on <=D trailing window)
    r_m = ret[mkt]
    beta_m = _ols_beta(ret.drop(columns=[mkt]), r_m, L["sensitivity_beta_window"])

    out = {}
    for H in L["horizons"]:
        fwd = _forward_ret(close, open_, entry_i, H, fridays)
        fwd_fri = fwd.loc[fwd.index.notna()]
        # industry median -> sector median -> global median fallback (C22)
        med_i = _median_grouped(fwd_fri, ind, min_n)
        med_s = _median_grouped(fwd_fri, sec, min_n)
        med_g = _median_grouped(fwd_fri, glob, 1)
        resid_im = fwd_fri - med_i.fillna(med_s).fillna(med_g)
        # market-only residualization (same entry window, beta from <=D)
        beta_at = beta_m.reindex(fwd_fri.index, method="ffill")
        spy_fwd = fwd_fri[mkt] if mkt in fwd_fri.columns else np.nan
        resid_mo = fwd_fri.sub(beta_at.mul(pd.Series(spy_fwd, index=fwd_fri.index), axis=0))

        lab = pd.DataFrame({
            "fwd_ret": fwd_fri.stack(),
            "label_rank": resid_im.rank(axis=1, pct=True).stack(),
            "label_rank_mkt": resid_mo.rank(axis=1, pct=True).stack(),
        }).reset_index()
        lab.columns = ["date", "ticker", "fwd_ret", "label_rank", "label_rank_mkt"]

        out[H] = lab
        path = Path(cfg["paths"]["out_dir"]) / cfg["paths"][f"labels_{H}d"]
        lab.to_parquet(path, index=False)
    return out
