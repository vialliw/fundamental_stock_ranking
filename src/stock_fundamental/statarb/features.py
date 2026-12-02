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
        regime = regime_frame(
            facts,
            staleness_days=cfg.get("pit_hardening", {})["ttm_staleness_days"])
        regime.to_parquet(rpath, index=False)
    pit = metrics_asof(regime, fridays).set_index(["date", "ticker"])
    px = raw.reindex(fridays).stack().rename("px")
    px.index.names = ["date", "ticker"]

    # P4.1 R1.2/R1.3 — split-adjusted mcap with dei-share preference.
    # DATA REALITY (P4.1 R0 finding): flight prices are already split-adjusted
    # to current units (verified on AAPL 2020 4:1), so the spec's price-ratio
    # jump detection is impossible; splits are detected from dei share-count
    # jumps instead. Since prices are in current units:
    #   mcap(D) = shares_pit(D) x panel_price(D) x u(D)
    # where u(D) is the AM7 ex-post cumulative ratio of round-ratio split
    # events ordered after D.  This uses split-unit information technically
    # unavailable at D, with zero predictive content, solely to avoid
    # artifactual split-unit discontinuities in the size feature.
    from .mcap import (build_share_unit_factors, invalidation_mask,
                       pit_share_series, preferred_share_events, quantify_fallback,
                       unit_factor_matrix)
    cfg_m = cfg.get("mcap", {})
    fb = quantify_fallback(regime, cfg_m)
    fallback_ok = not fb["fallback_rejected"]
    sh, tier, fdates = pit_share_series(regime, fridays, cfg_m, fallback_ok)
    so_events = preferred_share_events(regime, cfg_m, fallback_ok)
    # AM11(c): the data-error-share denominator is the distinct active
    # universe ticker count, not merely tickers with a usable share series.
    active_universe_tickers = None
    upath = Path(cfg["paths"]["out_dir"]) / cfg["paths"]["universe"]
    if upath.exists():
        active_universe_tickers = sorted(pd.read_parquet(upath)["ticker"].unique())
    else:
        active_universe_tickers = [c for c in close.columns if c != cfg["flight"]["market_ticker"]]
    factors, unval, audit = build_share_unit_factors(
        so_events, fridays, cfg_m, active_universe_tickers=active_universe_tickers)
    common = [t for t in sh.columns if t in raw.columns]
    raw_f = raw.reindex(fridays)[common]
    sh_c = sh[common]
    fd_c = fdates[common]
    # AM7 ex-post units reconciliation: u(D) depends only on split events
    # ordered after the valuation date, not on the filing vintage of the share
    # count.  fd_c remains required for erroneous-value invalidation below.
    conv = unit_factor_matrix(factors, fridays, common)
    mcap_mat = sh_c * raw_f * conv
    inv = invalidation_mask(unval, fd_c, fridays).reindex(columns=common, fill_value=False)
    mcap_mat = mcap_mat.where(~inv)
    mcap = mcap_mat.stack().rename("mcap")
    mcap.index.names = ["date", "ticker"]
    mcap = mcap.reindex(pit.index)
    features_audit = {"mcap_fallback": fb, "split_audit": audit,
                      "tier2_share": float((tier[common] == 2).mean().mean()) if common else 0.0}
    import json
    (Path(cfg["paths"]["out_dir"]) / "features_audit.json").write_text(
        json.dumps(features_audit, indent=2, default=str))
    qual = pd.DataFrame(index=pit.index)
    qual["gross_profitability"] = pit["gross_profit_ttm"] / pit["total_assets"]
    qual["roe"] = pit["net_income_ttm"] / pit["equity"]
    qual["fcf_margin"] = (pit["ocf_ttm"] - pit["capex_ttm"]) / pit["revenue_ttm"]
    qual["earnings_yield"] = pit["net_income_ttm"] / mcap
    qual["book_price"] = pit["equity"] / mcap
    qual = qual.unstack("ticker")

    # P4.1 R4.4 — financial-sector tickers excluded from GP/FCF features
    # (GP/capex concepts not meaningful for banks/insurers; config-gated)
    excl_sectors = set(cfg.get("pit_hardening", {}).get(
        "financial_sector_exclusions", ["Financials"]))
    if excl_sectors:
        fin_tickers = cls.index[cls["sector"].isin(excl_sectors)]
        for c in ["gross_profitability", "fcf_margin"]:
            if c in qual.columns.levels[0]:
                drop = [t for t in fin_tickers if t in qual[c].columns]
                if drop:
                    col = qual[c].copy()
                    col.loc[:, drop] = np.nan
                    qual[c] = col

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
