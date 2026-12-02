"""P4.0 R3 — CSER2 §3 feature matrix at weekly Fridays.

All raw features computed on data <= D; then cross-sectionally z-scored
within industry (fallback sector -> global, min n per config), clipped.
Fitted transformations must be train-fold-only (C5) — cross-sectional
z-scoring uses only date-D's own cross-section (permissible).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .pit import load_facts, regime_frame, metrics_asof
from .prices import load_or_fetch_panel, pivot
from .residuals import load_sic_classification
from .universe import friday_grid

WINDOWS = {"mom_12_1": (252, 21), "mom_6_1": (126, 21), "rev_1w": (5, 0), "rev_1m": (21, 0)}


def _ret_between(close: pd.DataFrame, back: int, skip: int) -> pd.DataFrame:
    past = close.shift(back)
    ref = close.shift(skip)
    return ref / past - 1.0


def _zscore_grouped(df: pd.DataFrame, group: pd.Series, min_n: int) -> pd.DataFrame:
    """Per-date cross-sectional z within group; NaN where group n < min_n."""
    g = df.T.groupby(group)
    mu = g.mean().T
    sd = g.std().T
    n = g.count().T
    gmap = df.columns.map(group)
    idx = np.searchsorted(mu.columns, gmap.values)
    mu_v = mu.to_numpy()[:, idx]
    sd_v = sd.to_numpy()[:, idx]
    n_v = n.to_numpy()[:, idx]
    with np.errstate(invalid="ignore", divide="ignore"):
        z = (df.to_numpy() - mu_v) / sd_v
    z[n_v < min_n] = np.nan
    return pd.DataFrame(z, index=df.index, columns=df.columns)


def zscore_with_fallback(feat: pd.DataFrame, cls: pd.DataFrame, min_n: int) -> pd.DataFrame:
    """industry -> sector -> global fallback chain for cross-sectional z."""
    ind = pd.Series(feat.columns.map(cls["industry"]), index=feat.columns).fillna("Unknown")
    sec = pd.Series(feat.columns.map(cls["sector"]), index=feat.columns).fillna("Unknown")
    z_i = _zscore_grouped(feat, pd.Series(ind, index=feat.columns), min_n)
    z_s = _zscore_grouped(feat, pd.Series(sec, index=feat.columns), min_n)
    g_mu = feat.mean(axis=1)
    g_sd = feat.std(axis=1)
    z_g = feat.sub(g_mu, axis=0).div(g_sd, axis=0)
    return z_i.fillna(z_s).fillna(z_g)


def build_features(cfg: dict, panel: pd.DataFrame | None = None,
                   resid: pd.DataFrame | None = None) -> pd.DataFrame:
    if panel is None:
        panel = load_or_fetch_panel(cfg)
    F = cfg["features"]
    min_n = F["z_group_min_n"]

    close = pivot(panel, "Close")
    raw = pivot(panel, "RawClose")
    vol = pivot(panel, "Volume")
    ret = close.pct_change(fill_method=None)
    dollar_vol = raw * vol

    fridays = friday_grid(close.index)
    cls = load_sic_classification().set_index("ticker")

    # ---- price-derived features (date x ticker frames) ----
    feats = {
        "mom_12_1": _ret_between(close, *WINDOWS["mom_12_1"]),
        "mom_6_1": _ret_between(close, *WINDOWS["mom_6_1"]),
        "rev_1w": _ret_between(close, *WINDOWS["rev_1w"]),
        "rev_1m": _ret_between(close, *WINDOWS["rev_1m"]),
        "vol_20d": ret.rolling(20, min_periods=20).std(),
        "turnover_chg": dollar_vol.rolling(20).median() / dollar_vol.rolling(60).median(),
        "abnormal_vol": vol / vol.rolling(20).median(),
        "amihud": (ret.abs() / dollar_vol).rolling(20).mean(),
    }
    feats["vol_of_vol"] = feats["vol_20d"].rolling(60).std()

    # ---- residuals (idio vol + stat-arb signals) ----
    if resid is None:
        rpath = Path(cfg["paths"]["out_dir"]) / cfg["paths"]["residuals"]
        resid = pd.read_parquet(rpath)
    r = resid.set_index(["date", "ticker"])
    resid_mat = r["resid"].unstack()
    feats["idio_vol"] = resid_mat.rolling(20, min_periods=20).std()
    rz = r["resid_z"].unstack().reindex(close.index)
    rc5 = r["resid_cum5"].unstack().reindex(close.index)
    feats["resid_z"] = rz
    feats["resid_cum5"] = rc5

    raw_feats = {k: v.reindex(fridays) for k, v in feats.items()}

    # ---- PIT fundamentals (regime map, filed <= D) ----
    rpath = Path(cfg["paths"]["out_dir"]) / "pit_regime.parquet"
    if rpath.exists():
        regime = pd.read_parquet(rpath)
    else:
        facts = load_facts(F["fact_map"], [c for c in close.columns if c != cfg["flight"]["market_ticker"]])
        regime = regime_frame(facts)
        regime.to_parquet(rpath, index=False)
    pit = metrics_asof(regime, fridays).set_index(["date", "ticker"])
    px = raw.reindex(fridays).stack().rename("px")
    px.index.names = ["date", "ticker"]
    mcap = pit["diluted_shares"] * px
    qual = pd.DataFrame(index=pit.index)
    qual["gross_profitability"] = pit["gross_profit_ttm"] / pit["total_assets"]
    qual["roe"] = pit["net_income_ttm"] / pit["equity"]
    qual["fcf_margin"] = (pit["ocf_ttm"] - pit["capex_ttm"]) / pit["revenue_ttm"]
    qual["earnings_yield"] = pit["net_income_ttm"] / mcap
    qual["book_price"] = pit["equity"] / mcap
    qual = qual.unstack("ticker")

    for c in qual.columns.levels[0]:
        raw_feats[c] = qual[c].reindex(close.columns, axis=1)

    # ---- z-score within industry (fallback chain) ----
    z_feats = {k: zscore_with_fallback(v, cls, min_n).clip(-F["winsorize_z"], F["winsorize_z"])
               for k, v in raw_feats.items()}

    # ---- context: per-industry cross-sectional dispersion of each feature ----
    ind_map = cls["industry"]
    for k, v in raw_feats.items():
        ind = ind_map.reindex(v.columns).fillna("Unknown")
        disp = v.T.groupby(ind).std().T              # date x industry
        feats[f"{k}_disp"] = disp.loc[:, ind].set_axis(v.columns, axis=1)

    z_all = {**z_feats}
    for k, v in feats.items():
        if k.endswith("_disp"):
            z_all[k] = zscore_with_fallback(v, cls, min_n).clip(-F["winsorize_z"], F["winsorize_z"])

    out = (
        pd.concat(z_all, names=["feature"])
        .stack()
        .rename("value")
        .reset_index()
    )
    out.columns = ["feature", "date", "ticker", "value"]
    out = out.pivot_table(index=["date", "ticker"], columns="feature", values="value").reset_index()

    path = Path(cfg["paths"]["out_dir"]) / cfg["paths"]["features"]
    out.to_parquet(path, index=False)
    return out
