"""P4.0 R2 — residual engine (user-locked: rolling 120d OLS on SPY + industry-EW).

Classification = SIC path (spec R0.9): companies.sic -> sic_sectors.yaml via
SectorClassifier (static issuer attribute; disclosed limitation).
Vectorized rolling OLS via rolling sums -> per-element 2x2 normal-equation solve.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

import duckdb

from ..fundamentals.sector import SectorClassifier
from .prices import load_or_fetch_panel, pivot


def load_sic_classification() -> pd.DataFrame:
    """ticker -> (sector, industry) via the SIC path (spec R0.9)."""
    con = duckdb.connect("data/fundamentals.duckdb", read_only=True)
    rows = con.execute(
        "SELECT ticker, sic FROM companies WHERE sic IS NOT NULL").fetchall()
    con.close()
    clf = SectorClassifier()
    recs = [
        {"ticker": t, "sector": clf.classify(s)[0], "industry": clf.classify(s)[1]}
        for t, s in rows
    ]
    return pd.DataFrame(recs)


def _ex_self_group_mean(ret: pd.DataFrame, mapping: pd.Series) -> pd.DataFrame:
    """Leave-one-out equal-weight group mean of returns per date.

    For each group g: (sum_g - r_i) / (n_g - 1); requires n_g >= 2.
    Groups with n < 2 produce NaN (caller falls back to next level).
    """
    groups = ret.T.groupby(mapping).sum().T          # date x group
    counts = ret.T.groupby(mapping).count().T        # date x group (non-null n)
    g_of = ret.columns.map(mapping)
    gsum = groups.to_numpy()[:, np.searchsorted(groups.columns, g_of.values)]
    gn = counts.to_numpy()[:, np.searchsorted(counts.columns, g_of.values)]
    with np.errstate(invalid="ignore", divide="ignore"):
        ex = (gsum - ret.to_numpy()) / (gn - 1)
    ex[gn < 2] = np.nan
    return pd.DataFrame(ex, index=ret.index, columns=ret.columns)


def build_residuals(cfg: dict, panel: pd.DataFrame | None = None) -> pd.DataFrame:
    if panel is None:
        panel = load_or_fetch_panel(cfg)
    R = cfg["residuals"]
    W = R["ols_window_days"]
    mkt = cfg["flight"]["market_ticker"]

    close = pivot(panel, "Close")
    ret = close.pct_change(fill_method=None)
    r_m = ret[mkt]
    ret = ret.drop(columns=[mkt])

    cls = load_sic_classification().set_index("ticker")
    ind_map = ret.columns.map(cls["industry"]).fillna("Unknown")
    sec_map = ret.columns.map(cls["sector"]).fillna("Unknown")

    # industry-EW ex-self; fallback sector-EW ex-self where industry n<min_n or Unknown
    ind_ret = _ex_self_group_mean(ret, pd.Series(ind_map, index=ret.columns))
    sec_ret = _ex_self_group_mean(ret, pd.Series(sec_map, index=ret.columns))
    ind_n = pd.Series(ind_map).groupby(ind_map).transform("size")
    use_ind = (pd.Series(ind_map).values != "Unknown") & (ind_n.values >= R["min_group_n"])
    r_s = ind_ret.copy()
    r_s.loc[:, ~use_ind] = sec_ret.loc[:, ~use_ind]

    # Rolling sums for demeaned 2-regressor OLS (intercept via demeaning)
    def rs(df: pd.DataFrame) -> pd.DataFrame:
        return df.rolling(W, min_periods=W).sum()

    sm = r_m.rolling(W, min_periods=W).sum()
    sm2 = (r_m ** 2).rolling(W, min_periods=W).sum()
    ss = rs(r_s)
    ss2 = rs(r_s ** 2)
    sms = rs(r_s.mul(r_m, axis=0))
    sy = rs(ret)
    smy = rs(ret.mul(r_m, axis=0))
    ssy = rs(ret * r_s)

    # demeaned cross-products: Sxy = sum(xy) - sum(x)sum(y)/W
    v_m = pd.DataFrame((sm2 - sm * sm / W).values.reshape(-1, 1),
                       index=r_s.index, columns=[r_s.columns[0]])
    v_s = ss2 - ss * ss / W
    v_ms = sms - ss.mul(sm, axis=0)
    c_my = smy - sy.mul(sm, axis=0) / W
    c_sy = ssy - ss * sy / W

    den = v_m.values * v_s - v_ms ** 2
    with np.errstate(invalid="ignore", divide="ignore"):
        beta_m = (v_s * c_my - v_ms * c_sy) / den
        beta_s = (v_m.values * c_sy - v_ms * c_my) / den
    beta_m = beta_m.where(np.abs(den) > 1e-12)
    beta_s = beta_s.where(np.abs(den) > 1e-12)

    alpha = sy / W - beta_m.mul(sm, axis=0) / W - beta_s.mul(ss, axis=0) / W
    fitted = alpha + beta_m.mul(r_m, axis=0) + beta_s * r_s
    resid = ret - fitted

    resid_z = resid / resid.rolling(R["z_window_days"], min_periods=R["z_window_days"]).std()
    resid_cum5 = resid.rolling(5, min_periods=5).sum()

    frames = {
        "resid": resid, "resid_z": resid_z, "beta_m": beta_m,
        "beta_s": beta_s, "resid_cum5": resid_cum5,
    }
    out = (
        pd.concat(frames, names=["measure"])
        .stack()
        .rename("value")
        .reset_index()
    )
    out.columns = ["measure", "date", "ticker", "value"]
    out = out.pivot_table(index=["date", "ticker"], columns="measure", values="value").reset_index()

    path = Path(cfg["paths"]["out_dir"]) / cfg["paths"]["residuals"]
    out.to_parquet(path, index=False)
    return out
