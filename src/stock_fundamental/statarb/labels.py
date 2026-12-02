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

from .groups import resolve_groups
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

    # P4.1 R1.5 — shared neutralization group G(t, D) over in-universe members
    uni_path = Path(cfg["paths"]["out_dir"]) / cfg["paths"]["universe"]
    members = pd.read_parquet(uni_path)
    members["date"] = pd.to_datetime(members["date"]).astype("datetime64[ns]")
    min_g = cfg.get("neutralization", {}).get("min_group_n", min_n)
    grp = resolve_groups(members, cls, min_g)          # (date,ticker) -> group
    vol_win = cfg.get("label_vol_window", 20)

    # market beta for the sensitivity label (fitted on <=D trailing window)
    r_m = ret[mkt]
    beta_m = _ols_beta(ret.drop(columns=[mkt]), r_m, L["sensitivity_beta_window"])

    out = {}
    # R2.1/R5.1: aux horizons (1/2/3/10d IC decay inputs + 60d experiment A) are
    # built through the identical pipeline but never enter the main backtest loop.
    all_horizons = sorted(set(L["horizons"]) | set(L.get("aux_horizons", [])))
    for H in all_horizons:
        fwd = _forward_ret(close, open_, entry_i, H, fridays)
        fwd_fri = fwd.loc[fwd.index.notna()]

        long = fwd_fri.stack().rename("fwd_ret").reset_index()
        long.columns = ["date", "ticker", "fwd_ret"]
        long["date"] = long["date"].astype("datetime64[ns]")
        long = long.merge(grp.rename("group").reset_index(), on=["date", "ticker"], how="left")
        in_universe = long["group"].notna()

        # within-G median residualization, then within-G pct rank (R1.5).
        # (ranking within group is invariant to the median shift, but the
        # residualized value is needed for the vol-scaled variant)
        gmed = long.groupby(["date", "group"])["fwd_ret"].transform("median")
        long["resid_g"] = long["fwd_ret"] - gmed
        long["label_rank"] = long.groupby(["date", "group"])["resid_g"].rank(pct=True)

        # vol-scaled variant: resid / trailing 20d idio vol, ranked within G
        rpath = Path(cfg["paths"]["out_dir"]) / cfg["paths"]["residuals"]
        resid_daily = pd.read_parquet(rpath).set_index(["date", "ticker"])["resid"].unstack()
        iv = (resid_daily.rolling(vol_win, min_periods=vol_win).std()
              .reindex(fwd_fri.index).stack().rename("idio_vol").reset_index())
        iv.columns = ["date", "ticker", "idio_vol"]
        iv["date"] = iv["date"].astype("datetime64[ns]")
        long = long.merge(iv, on=["date", "ticker"], how="left")
        long["resid_vs"] = long["resid_g"] / long["idio_vol"].where(long["idio_vol"] > 0)
        long["label_rank_volscaled"] = long.groupby(["date", "group"])["resid_vs"].rank(pct=True)

        # market-only residualization (same entry window, beta from <=D)
        beta_at = beta_m.reindex(fwd_fri.index, method="ffill")
        spy_fwd = fwd_fri[mkt] if mkt in fwd_fri.columns else np.nan
        resid_mo = fwd_fri.sub(beta_at.mul(pd.Series(spy_fwd, index=fwd_fri.index), axis=0))
        mo = resid_mo.stack().rename("resid_mo").reset_index()
        mo.columns = ["date", "ticker", "resid_mo"]
        mo["date"] = mo["date"].astype("datetime64[ns]")
        long = long.merge(mo, on=["date", "ticker"], how="left")
        long["label_rank_mkt"] = long.groupby("date")["resid_mo"].rank(pct=True)

        # ranks are only defined for in-universe members (the group resolution population)
        for c in ["label_rank", "label_rank_volscaled"]:
            long.loc[~in_universe, c] = np.nan

        lab = long[["date", "ticker", "fwd_ret", "label_rank",
                    "label_rank_volscaled", "label_rank_mkt"]].copy()

        out[H] = lab
        path = Path(cfg["paths"]["out_dir"]) / cfg["paths"][f"labels_{H}d"]
        lab.to_parquet(path, index=False)
    return out
