"""P4.3 long-horizon economics (validation-only measurement).

This module is intentionally additive: it reuses the P4.x label, decile, and
retail-cost machinery by import, reads frozen prediction caches, and never
refits a model.  Horizons are trading-day counts.  The primary inference uses
feature-date grids whose entry positions are separated by at least the horizon
length; overlapping weekly measurements are secondary descriptive statistics.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from .decomp42 import assign_deciles
from .experiments import half_spread_bps, retail_event_cost_details, retail_settings
from .groups import resolve_groups
from .labels import _forward_ret, _ols_beta
from .prices import load_config, load_or_fetch_panel, pivot
from .residuals import load_sic_classification
from .universe import friday_grid
from .verify import nw_tstat

HORIZONS = (63, 126, 189, 252)
TRADING_DAYS_PER_YEAR = 252.0
HOLDOUT_START = pd.Timestamp("2025-01-01")
BOOK_SIZES = (100000.0, 250000.0, 500000.0)
TICKET_CAP_DOLLARS = 8000.0
REBALANCE_PERIODS_PER_YEAR = {
    "monthly": 12.0,
    "quarterly": 4.0,
    "semi_annual": 2.0,
    "annual": 1.0,
}
HORIZON_MATCHED_FREQUENCY = {
    63: "quarterly",
    126: "semi_annual",
    # Nine months has no exact frequency in the user-specified set.  Semi-annual
    # is the nearest disclosed compromise; annual is also present in the matrix.
    189: "semi_annual",
    252: "annual",
}
PREDICTION_FILES = {
    "baseline": "backtest_cache_v2_prediction_only_strict_am18_5_lgbm_label_rank_features.parquet",
    "fund_only": "backtest_cache_v2_prediction_only_strict_am18_5_lgbm_label_rank_features_decomp42_fund_only.parquet",
    "fund_pure_only": "backtest_cache_v2_prediction_only_strict_am18_5_lgbm_label_rank_features_decomp42_fund_pure_only.parquet",
    "price_only": "backtest_cache_v2_prediction_only_strict_am18_5_lgbm_label_rank_features_decomp42_price_only.parquet",
    "minus_reversal": "backtest_cache_v2_prediction_only_strict_am18_5_lgbm_label_rank_features_decomp42_minus_reversal.parquet",
    "reversal_only": "backtest_cache_v2_prediction_only_strict_am18_5_lgbm_label_rank_features_decomp42_reversal_only.parquet",
}
OUTCOME_COLUMNS = {"raw": "fwd_ret", "industry_residual": "resid_industry"}


# ---------------------------------------------------------------------------
# R3.1 label construction


def entry_indices_after_feature(feature_dates: pd.DatetimeIndex | list,
                                trading_dates: pd.DatetimeIndex | list) -> np.ndarray:
    """Positional index of the first trading session strictly after each feature date.

    This is the same calendar convention as labels.py: feature Friday D maps to
    the next XNYS session, even when D itself is a trading session.  Dates with
    no following session receive NaN.
    """
    td = pd.DatetimeIndex(trading_dates)
    fd = pd.DatetimeIndex(feature_dates)
    pos = td.searchsorted(fd, side="right")
    out = pos.astype(float)
    out[pos >= len(td)] = np.nan
    return out


def build_horizon_label_frame(panel: pd.DataFrame, horizon: int,
                              feature_dates: pd.DatetimeIndex | None = None,
                              members: pd.DataFrame | None = None,
                              classification: pd.DataFrame | None = None,
                              min_group_n: int = 5) -> pd.DataFrame:
    """Build one long-horizon label frame using labels.py's exact forward-return kernel.

    ``fwd_ret`` is adjusted-open(entry) to adjusted-close(entry+H-1), entry day
    counting as day 1.  ``resid_industry`` subtracts the same-date median of
    the shared P4.1 neutralization group (industry if sufficiently populated,
    then sector, then global), matching the industry-median machinery in
    labels.py.  Entry/exit dates and positions are retained for holdout and
    overlap control.
    """
    close = pivot(panel, "Close")
    open_ = pivot(panel, "Open")
    trading_dates = close.index
    if feature_dates is None:
        feature_dates = friday_grid(trading_dates)
    else:
        feature_dates = pd.DatetimeIndex(feature_dates)
    entry_i = entry_indices_after_feature(feature_dates, trading_dates)
    fwd = _forward_ret(close, open_, entry_i, int(horizon), pd.DatetimeIndex(feature_dates))

    wide = fwd.copy()
    wide.index.name = "date"
    wide.columns.name = "ticker"
    long = wide.stack().rename("fwd_ret").reset_index().dropna(subset=["fwd_ret"])
    long["date"] = pd.to_datetime(long["date"]).astype("datetime64[ns]")

    meta_rows = []
    for d, ei in zip(pd.DatetimeIndex(feature_dates), entry_i):
        if np.isnan(ei):
            continue
        ei = int(ei)
        xi = ei + int(horizon) - 1
        if xi >= len(trading_dates):
            continue
        meta_rows.append({
            "date": d,
            "entry_date": trading_dates[ei],
            "exit_date": trading_dates[xi],
            "entry_pos": float(ei),
            "exit_pos": float(xi),
        })
    meta = pd.DataFrame(meta_rows)
    long = long.merge(meta, on="date", how="left")

    if members is not None and classification is not None:
        mem = members[["date", "ticker"]].copy()
        mem["date"] = pd.to_datetime(mem["date"]).astype("datetime64[ns]")
        cls = classification.set_index("ticker") if "ticker" in classification.columns else classification
        grp = resolve_groups(mem, cls, int(min_group_n))
        long = long.merge(grp.rename("group").reset_index(), on=["date", "ticker"], how="left")
        gmed = long.groupby(["date", "group"], observed=True)["fwd_ret"].transform("median")
        long["resid_industry"] = long["fwd_ret"] - gmed
    else:
        long["group"] = np.nan
        long["resid_industry"] = np.nan

    cols = ["date", "ticker", "fwd_ret", "resid_industry", "group",
            "entry_date", "exit_date", "entry_pos", "exit_pos"]
    return long[cols].sort_values(["date", "ticker"], ignore_index=True)


def ensure_long_horizon_labels(out_dir: str | Path, panel: pd.DataFrame,
                               members: pd.DataFrame, classification: pd.DataFrame,
                               horizons: tuple[int, ...] = HORIZONS,
                               rebuild: bool = False) -> dict[int, Path]:
    """Persist labels_Hd.parquet for each horizon, reusing existing files by default."""
    out_dir = Path(out_dir)
    paths: dict[int, Path] = {}
    for h in horizons:
        path = out_dir / f"labels_{h}d.parquet"
        if rebuild or not path.exists():
            lab = build_horizon_label_frame(panel, h, members=members,
                                            classification=classification)
            lab.to_parquet(path, index=False)
        paths[int(h)] = path
    return paths


# ---------------------------------------------------------------------------
# R3.2 decile economics and overlap-aware inference


def load_prediction_cache(path: str | Path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    need = {"date", "ticker", "pred"}
    if not need.issubset(df.columns):
        raise ValueError(f"prediction cache {path} lacks columns {sorted(need)}")
    out = df[["date", "ticker", "pred"]].copy()
    out["date"] = pd.to_datetime(out["date"]).astype("datetime64[ns]")
    return out.dropna(subset=["pred"])


def merge_prediction_labels(pred: pd.DataFrame, labels: pd.DataFrame,
                            holdout_start: pd.Timestamp = HOLDOUT_START) -> pd.DataFrame:
    """Join frozen predictions to labels and enforce exit strictly pre-holdout."""
    lab = labels.copy()
    lab["date"] = pd.to_datetime(lab["date"]).astype("datetime64[ns]")
    df = pred.merge(lab, on=["date", "ticker"], how="inner")
    df = df[pd.to_datetime(df["exit_date"]) < pd.Timestamp(holdout_start)]
    return df.dropna(subset=["pred", "fwd_ret"])


def decile_mean_matrix(df: pd.DataFrame, outcome_col: str,
                       pred_col: str = "pred", n_deciles: int = 10) -> pd.DataFrame:
    """Date x decile matrix of cross-sectional mean outcomes.

    Vectorized implementation of decomp42.assign_deciles: ordinal first-hit
    ranks within date, scaled by that date's complete-case count.  The row order
    inside each date is deterministic because prediction/label merges are ticker
    sorted; ties therefore receive the same deterministic buckets as the looped
    implementation.
    """
    clean = df.dropna(subset=[pred_col, outcome_col]).copy()
    if clean.empty:
        return pd.DataFrame()
    gd = clean.groupby("date", sort=True)
    n = gd[pred_col].transform("size").astype(float)
    r = gd[pred_col].rank(method="first")
    clean["decile"] = np.ceil(r / n * n_deciles).clip(1, n_deciles).astype(int)
    clean = clean[n >= n_deciles]
    if clean.empty:
        return pd.DataFrame()
    mat = clean.pivot_table(index="date", columns="decile", values=outcome_col,
                            aggfunc="mean", observed=True)
    mat = mat.reindex(columns=list(range(1, n_deciles + 1)))
    mat["n_names"] = clean.groupby("date").size()
    return mat.sort_index()


def top_bottom_spread(decile_mat: pd.DataFrame, n_deciles: int = 10) -> pd.Series:
    if decile_mat.empty:
        return pd.Series(dtype=float)
    return (decile_mat[n_deciles] - decile_mat[1]).dropna()


def annualization_scale(horizon: int) -> float:
    """Arithmetic annualization scale for a horizon measured in trading days."""
    if horizon <= 0:
        raise ValueError("horizon must be positive")
    return TRADING_DAYS_PER_YEAR / float(horizon)


def annualize_mean_return(mean_return: float, horizon: int) -> float:
    """Arithmetic annualization: mean H-day return times 252/H."""
    return float(mean_return) * annualization_scale(int(horizon))


def _mean_t(x: pd.Series | np.ndarray) -> tuple[float, float, int]:
    s = pd.Series(x).dropna()
    n = int(len(s))
    if n == 0:
        return np.nan, np.nan, 0
    mean = float(s.mean())
    sd = float(s.std(ddof=1)) if n > 1 else np.nan
    t = mean / (sd / math.sqrt(n)) if n > 1 and np.isfinite(sd) and sd > 0 else np.nan
    return mean, t, n


def choose_nonoverlap_step(entry_positions: pd.Series | np.ndarray, horizon: int) -> int:
    """Smallest feature-date step whose minimum entry-position gap is >= horizon.

    Positions are integer trading-calendar locations.  Using the minimum gap is
    important because holiday weeks make ceil(H/5) insufficient at long horizons.
    """
    pos = np.asarray(pd.Series(entry_positions).dropna(), dtype=float)
    pos = pos[np.isfinite(pos)]
    if len(pos) < 2:
        return 1
    pos.sort()
    for step in range(1, len(pos)):
        gaps = pos[step:] - pos[:-step]
        if len(gaps) and float(np.min(gaps)) >= float(horizon):
            return int(step)
    return int(len(pos))


def nonoverlapping_grid_inference(spread: pd.Series, entry_positions: pd.Series,
                                  horizon: int) -> dict:
    """Primary inference over all offset grids of non-overlapping entry windows."""
    s = pd.Series(spread).dropna().sort_index()
    if s.empty:
        return {"step_feature_dates": 0, "n_grids": 0, "grids": [], "aggregate": {}}
    pos_in = pd.Series(entry_positions)
    if len(pos_in) == len(s) and not pos_in.index.equals(s.index):
        # Positional input (common in tests/synthetic use) is aligned by order;
        # production input is already indexed by feature date.
        pos = pd.Series(pos_in.to_numpy(dtype=float), index=s.index)
    else:
        pos = pos_in.reindex(s.index)
    if pos.isna().any():
        # Last-resort fallback preserves spacing in feature-date count, but
        # production labels always carry positions and never use this branch.
        pos = pd.Series(np.arange(len(s), dtype=float), index=s.index)
    step = choose_nonoverlap_step(pos, horizon)
    scale = annualization_scale(horizon)
    grids = []
    for offset in range(step):
        idx = np.arange(offset, len(s), step, dtype=int)
        ss = s.iloc[idx]
        mean_h, t, n = _mean_t(ss)
        grids.append({
            "offset": int(offset),
            "n": n,
            "mean_horizon_spread": mean_h,
            "annualized_spread": mean_h * scale if np.isfinite(mean_h) else np.nan,
            "tstat_iid_within_grid": t,
            "first_date": str(ss.index.min().date()) if n else None,
            "last_date": str(ss.index.max().date()) if n else None,
        })
    means = np.array([g["annualized_spread"] for g in grids], dtype=float)
    ts = np.array([g["tstat_iid_within_grid"] for g in grids], dtype=float)
    positive = np.array([g["mean_horizon_spread"] > 0 for g in grids], dtype=float)
    finite = np.isfinite(means)
    aggregate = {
        "mean_of_grid_annualized_spreads": float(np.mean(means[finite])) if finite.any() else np.nan,
        "median_grid_annualized_spread": float(np.median(means[finite])) if finite.any() else np.nan,
        "min_grid_annualized_spread": float(np.min(means[finite])) if finite.any() else np.nan,
        "max_grid_annualized_spread": float(np.max(means[finite])) if finite.any() else np.nan,
        "median_grid_tstat": float(np.nanmedian(ts)) if np.isfinite(ts).any() else np.nan,
        "min_grid_tstat": float(np.nanmin(ts)) if np.isfinite(ts).any() else np.nan,
        "max_grid_tstat": float(np.nanmax(ts)) if np.isfinite(ts).any() else np.nan,
        "frac_grids_positive_mean": float(np.mean(positive[finite])) if finite.any() else np.nan,
        "min_grid_n": int(min(g["n"] for g in grids)) if grids else 0,
        "max_grid_n": int(max(g["n"] for g in grids)) if grids else 0,
    }
    return {"step_feature_dates": int(step), "n_grids": int(step),
            "minimum_entry_gap_trading_days": float(np.min(pos.diff().dropna())) if len(pos) > 1 else np.nan,
            "grids": grids, "aggregate": aggregate,
            "interpretation": "offset grids are alternative partitions, not additional non-overlapping replications"}


def overlapping_inference(spread: pd.Series, horizon: int) -> dict:
    """Secondary overlapping-sample descriptive inference."""
    s = pd.Series(spread).dropna().sort_index()
    mean_h, t, n = _mean_t(s)
    scale = annualization_scale(horizon)
    lag = int(math.ceil(float(horizon) / 5.0)) + 1
    return {
        "n_feature_dates": n,
        "mean_horizon_spread": mean_h,
        "annualized_spread": mean_h * scale if np.isfinite(mean_h) else np.nan,
        "tstat_iid_descriptive": t,
        "tstat_newey_west_descriptive": nw_tstat(s, lag) if n else np.nan,
        "nw_lag_weeks": lag,
        "frac_positive": float((s > 0).mean()) if n else np.nan,
        "warning": "overlapping horizons make even Newey-West inference secondary/low-power",
    }


def assign_decile_column_fast(df: pd.DataFrame, pred_col: str = "pred",
                              n_deciles: int = 10) -> pd.DataFrame:
    """Return rows with deterministic within-date deciles, matching decile_mean_matrix."""
    clean = df.dropna(subset=[pred_col]).copy()
    if clean.empty:
        clean["decile"] = []
        return clean
    gd = clean.groupby("date", sort=True)
    n = gd[pred_col].transform("size").astype(float)
    r = gd[pred_col].rank(method="first")
    clean["decile"] = np.ceil(r / n * n_deciles).clip(1, n_deciles).astype(int)
    return clean[n >= n_deciles].copy()


def spy_horizon_returns(labels: pd.DataFrame, panel: pd.DataFrame,
                        market_ticker: str = "SPY") -> pd.Series:
    """Exact open-to-close horizon return of the market ticker for each label date."""
    close = pivot(panel, "Close")
    open_ = pivot(panel, "Open")
    if market_ticker not in close.columns:
        return pd.Series(dtype=float)
    meta = labels.drop_duplicates("date").set_index("date")[["entry_pos", "exit_pos"]].dropna()
    c = close[market_ticker].to_numpy(dtype=float)
    o = open_[market_ticker].to_numpy(dtype=float)
    vals = []
    for ei, xi in zip(meta["entry_pos"].astype(int), meta["exit_pos"].astype(int)):
        vals.append(c[xi] / o[ei] - 1.0 if 0 <= ei < len(c) and 0 <= xi < len(c) else np.nan)
    return pd.Series(vals, index=pd.DatetimeIndex(meta.index), name="spy_fwd_ret")


def beta_volatility_frame(labels: pd.DataFrame, panel: pd.DataFrame,
                          market_ticker: str = "SPY", window: int = 120) -> pd.DataFrame:
    """Trailing and forward beta/volatility measurements for each label row.

    Trailing beta is the exact labels.py rolling OLS slope fitted on data <= the
    feature date.  Trailing volatility is the same-window daily-return standard
    deviation, annualized.  Forward values are realized inside the entry-to-exit
    holding window and are measurement diagnostics, never model inputs.
    """
    close = pivot(panel, "Close")
    ret = close.pct_change(fill_method=None)
    if market_ticker not in ret.columns:
        raise ValueError(f"market ticker {market_ticker} absent from price panel")
    feature_dates = pd.DatetimeIndex(sorted(labels["date"].unique()))
    beta_wide = _ols_beta(ret.drop(columns=[market_ticker]), ret[market_ticker], int(window))
    vol_wide = ret.drop(columns=[market_ticker]).rolling(int(window), min_periods=int(window)).std() * math.sqrt(TRADING_DAYS_PER_YEAR)
    b_at = beta_wide.reindex(feature_dates, method="ffill")
    v_at = vol_wide.reindex(feature_dates, method="ffill")
    tb = b_at.stack().rename("trailing_beta_120d").reset_index()
    tb.columns = ["date", "ticker", "trailing_beta_120d"]
    tv = v_at.stack().rename("trailing_vol_120d_ann").reset_index()
    tv.columns = ["date", "ticker", "trailing_vol_120d_ann"]
    out = tb.merge(tv, on=["date", "ticker"], how="outer")

    arr = ret.to_numpy(dtype=float, copy=False)
    tickers = np.array(ret.columns)
    mi = int(ret.columns.get_loc(market_ticker))
    meta = labels.drop_duplicates("date")[["date", "entry_pos", "exit_pos"]].dropna()
    recs = []
    for row in meta.itertuples(index=False):
        ei, xi = int(row.entry_pos), int(row.exit_pos)
        if ei < 0 or xi >= arr.shape[0] or xi < ei:
            continue
        Y = arr[ei:xi + 1, :]
        x = Y[:, mi]
        valid = np.isfinite(Y) & np.isfinite(x[:, None])
        n = valid.sum(axis=0).astype(float)
        xsum = np.where(valid, x[:, None], 0.0).sum(axis=0)
        ysum = np.where(valid, Y, 0.0).sum(axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            xm = xsum / n
            ym = ysum / n
            xc = np.where(valid, x[:, None] - xm, 0.0)
            yc = np.where(valid, Y - ym, 0.0)
            denom = np.maximum(n - 1.0, 1.0)
            cov = (xc * yc).sum(axis=0) / denom
            varx = (xc * xc).sum(axis=0) / denom
            vary = (yc * yc).sum(axis=0) / denom
            fbeta = cov / np.where(np.abs(varx) > 1e-12, varx, np.nan)
            fvol = np.sqrt(vary) * math.sqrt(TRADING_DAYS_PER_YEAR)
            fbeta[n < 20] = np.nan
            fvol[n < 2] = np.nan
        recs.append(pd.DataFrame({
            "date": pd.Timestamp(row.date),
            "ticker": tickers,
            "forward_beta_window": fbeta,
            "forward_vol_window_ann": fvol,
        }))
    fwd = pd.concat(recs, ignore_index=True) if recs else pd.DataFrame(
        columns=["date", "ticker", "forward_beta_window", "forward_vol_window_ann"])
    out = out.merge(fwd, on=["date", "ticker"], how="outer")
    out["date"] = pd.to_datetime(out["date"]).astype("datetime64[ns]")
    return out


def long_short_decomposition(merged: pd.DataFrame, entry_positions: pd.Series,
                             horizon: int, spy_fwd: pd.Series) -> dict:
    """Separate long-side, benchmark-excess, and short-leg economics.

    The short-leg contribution is the negative of bottom-decile excess return:
    positive values mean shorting the bottom decile added benchmark-relative
    return; negative values mean the short leg cost money.  Long-short is thus
    decomposed instead of being treated as the default retail object.
    """
    need = ["pred", "fwd_ret", "resid_industry"]
    work = merged.dropna(subset=["pred", "fwd_ret"]).copy()
    if work.empty:
        return {}
    work = assign_decile_column_fast(work)
    work["excess_equal_weight"] = work["fwd_ret"] - work.groupby("date")["fwd_ret"].transform("mean")
    smap = work["date"].map(pd.Series(spy_fwd)).astype(float) if len(spy_fwd) else np.nan
    work["spy_fwd_ret"] = smap
    work["excess_spy"] = work["fwd_ret"] - work["spy_fwd_ret"]
    work["excess_industry_median"] = work["resid_industry"]

    scale = annualization_scale(horizon)
    benchmarks = {
        "equal_weight_universe": "excess_equal_weight",
        "spy": "excess_spy",
        "industry_median": "excess_industry_median",
    }
    out = {"horizon_days": int(horizon), "benchmarks": {}, "raw_totals": {}}
    raw_mat = work.pivot_table(index="date", columns="decile", values="fwd_ret", aggfunc="mean", observed=True)
    for dec, side in [(1, "d1_bottom"), (10, "d10_top")]:
        s = raw_mat[dec].dropna() if dec in raw_mat else pd.Series(dtype=float)
        m, t, n = _mean_t(s)
        out["raw_totals"][side] = {
            "mean_horizon_total_return": m,
            "annualized_total_return": m * scale if np.isfinite(m) else np.nan,
            "overlapping": overlapping_inference(s, horizon),
            "nonoverlapping": nonoverlapping_grid_inference(s, entry_positions.reindex(s.index), horizon),
        }
    for bname, col in benchmarks.items():
        mat = work.dropna(subset=[col]).pivot_table(index="date", columns="decile", values=col,
                                                    aggfunc="mean", observed=True)
        if mat.empty or 1 not in mat or 10 not in mat:
            continue
        long_s = mat[10].dropna()
        d1_s = mat[1].dropna()
        short_contrib = (-mat[1]).dropna()
        pos = entry_positions.reindex(long_s.index)
        lm, lt, ln = _mean_t(long_s)
        dm, dt, dn = _mean_t(d1_s)
        sm, st, sn = _mean_t(short_contrib)
        out["benchmarks"][bname] = {
            "long_only_excess": {
                "mean_horizon_excess": lm,
                "annualized_excess": lm * scale if np.isfinite(lm) else np.nan,
                "overlapping": overlapping_inference(long_s, horizon),
                "nonoverlapping": nonoverlapping_grid_inference(long_s, pos, horizon),
            },
            "bottom_decile_excess_before_shorting": {
                "mean_horizon_excess": dm,
                "annualized_excess": dm * scale if np.isfinite(dm) else np.nan,
            },
            "short_leg_contribution": {
                "mean_horizon_contribution": sm,
                "annualized_contribution": sm * scale if np.isfinite(sm) else np.nan,
                "overlapping": overlapping_inference(short_contrib, horizon),
                "nonoverlapping": nonoverlapping_grid_inference(short_contrib, pos, horizon),
                "sign_convention": "positive adds return to a short implementation; negative is a cost",
            },
            "n_dates_long": int(ln), "n_dates_bottom": int(dn), "n_dates_short_contrib": int(sn),
        }
    return out


def beta_vol_exposure(merged: pd.DataFrame, entry_positions: pd.Series,
                      horizon: int) -> dict:
    """Decile-level trailing/forward beta and volatility plus market-residual spread."""
    cols = ["pred", "fwd_ret", "trailing_beta_120d", "trailing_vol_120d_ann",
            "forward_beta_window", "forward_vol_window_ann", "spy_fwd_ret"]
    if not set(cols).issubset(merged.columns):
        return {"available": False, "reason": "beta/volatility inputs missing"}
    work = merged.dropna(subset=["pred", "fwd_ret"]).copy()
    work = assign_decile_column_fast(work)
    work["resid_market_only"] = work["fwd_ret"] - work["trailing_beta_120d"] * work["spy_fwd_ret"]
    rows = []
    for dec in range(1, 11):
        g = work[work["decile"] == dec]
        rows.append({
            "decile": dec,
            "trailing_beta_120d_mean": float(g["trailing_beta_120d"].mean()),
            "trailing_vol_120d_ann_mean": float(g["trailing_vol_120d_ann"].mean()),
            "forward_beta_window_mean": float(g["forward_beta_window"].mean()),
            "forward_vol_window_ann_mean": float(g["forward_vol_window_ann"].mean()),
            "coverage_trailing_beta": float(g["trailing_beta_120d"].notna().mean()),
        })
    r = {x["decile"]: x for x in rows}
    b1, b10 = r[1]["trailing_beta_120d_mean"], r[10]["trailing_beta_120d_mean"]
    imbalance_ratio = b10 / b1 if np.isfinite(b10) and np.isfinite(b1) and abs(b1) > 1e-12 else np.nan
    dm = decile_mean_matrix(work.dropna(subset=["resid_market_only"]), "resid_market_only")
    msp = top_bottom_spread(dm)
    pos = entry_positions.reindex(msp.index)
    raw_dm = decile_mean_matrix(work, "fwd_ret")
    rsp = top_bottom_spread(raw_dm)
    raw_mean, _, _ = _mean_t(rsp)
    mo_mean, _, _ = _mean_t(msp)
    scale = annualization_scale(horizon)
    reduction = 1.0 - mo_mean / raw_mean if np.isfinite(raw_mean) and raw_mean != 0 and np.isfinite(mo_mean) and np.sign(raw_mean) == np.sign(mo_mean) else np.nan
    if not np.isfinite(mo_mean) or not np.isfinite(raw_mean):
        verdict = "indeterminate"
    elif mo_mean <= 0 < raw_mean:
        verdict = "raw_spread_not_surviving_market_beta_residualization"
    elif np.isfinite(reduction) and reduction >= 0.75:
        verdict = "largely_beta_or_market_exposure_explained"
    elif np.isfinite(reduction) and reduction >= 0.25:
        verdict = "partly_beta_or_market_exposure_explained"
    else:
        verdict = "not_primarily_explained_by_market_beta"
    return {
        "available": True,
        "per_decile": rows,
        "long_short_trailing_beta_imbalance_ratio_d10_over_d1": imbalance_ratio,
        "long_short_trailing_beta_difference_d10_minus_d1": b10 - b1 if np.isfinite(b10) and np.isfinite(b1) else np.nan,
        "market_only_residual_spread": {
            "mean_horizon_spread": mo_mean,
            "annualized_spread": mo_mean * scale if np.isfinite(mo_mean) else np.nan,
            "overlapping": overlapping_inference(msp, horizon),
            "nonoverlapping": nonoverlapping_grid_inference(msp, pos, horizon),
        },
        "raw_horizon_spread_for_comparison": raw_mean,
        "beta_explanatory_reduction_fraction": reduction,
        "beta_verdict": verdict,
    }


def truncation_disclosure(pred_dates: pd.Series | pd.DatetimeIndex,
                          usable_dates: pd.Series | pd.DatetimeIndex) -> dict:
    all_d = pd.DatetimeIndex(pd.Series(pred_dates).unique())
    use_d = pd.DatetimeIndex(pd.Series(usable_dates).unique())
    return {
        "prediction_first_date": str(all_d.min().date()) if len(all_d) else None,
        "prediction_last_date": str(all_d.max().date()) if len(all_d) else None,
        "prediction_n_feature_dates": int(len(all_d)),
        "usable_first_date": str(use_d.min().date()) if len(use_d) else None,
        "usable_last_date": str(use_d.max().date()) if len(use_d) else None,
        "usable_n_feature_dates": int(len(use_d)),
        "dropped_n_feature_dates": int(len(all_d) - len(use_d)),
        "dropped_fraction": float((len(all_d) - len(use_d)) / len(all_d)) if len(all_d) else np.nan,
        "holdout_rule": "label exit_date strictly before 2025-01-01",
    }


def regime_spread_sensitivity(spread: pd.Series, horizon: int) -> dict:
    """Ex-2020 and rolling three-year formation-window sensitivity."""
    s = pd.Series(spread).dropna().sort_index()
    scale = annualization_scale(horizon)
    ex = s[s.index.year != 2020]
    exm, ext, exn = _mean_t(ex)
    fullm, _, fulln = _mean_t(s)
    rolling = []
    if len(s):
        years = sorted(s.index.year.unique())
        for y0 in range(int(min(years)), int(max(years)) - 1):
            w = s[(s.index.year >= y0) & (s.index.year <= y0 + 2)]
            m, t, n = _mean_t(w)
            rolling.append({
                "formation_years": f"{y0}-{y0 + 2}",
                "n_feature_dates": n,
                "mean_horizon_spread": m,
                "annualized_spread": m * scale if np.isfinite(m) else np.nan,
                "tstat_descriptive": t,
                "frac_positive": float((w > 0).mean()) if n else np.nan,
            })
    return {
        "exclude_2020_formation_year": {
            "n_feature_dates": exn,
            "mean_horizon_spread": exm,
            "annualized_spread": exm * scale if np.isfinite(exm) else np.nan,
            "tstat_descriptive": ext,
            "frac_positive": float((ex > 0).mean()) if exn else np.nan,
            "full_sample_annualized_spread": fullm * scale if np.isfinite(fullm) else np.nan,
            "full_sample_n_feature_dates": fulln,
        },
        "rolling_3y_windows": rolling,
    }


def evaluate_prediction_horizon(pred: pd.DataFrame, labels: pd.DataFrame,
                                horizon: int, exposure: pd.DataFrame | None = None,
                                spy_fwd: pd.Series | None = None) -> dict:
    """Raw/residual decile economics plus long-short and beta decomposition."""
    merged = merge_prediction_labels(pred, labels)
    if exposure is not None and len(merged):
        merged = merged.merge(exposure, on=["date", "ticker"], how="left")
    if spy_fwd is not None and len(merged):
        merged["spy_fwd_ret"] = merged["date"].map(pd.Series(spy_fwd)).astype(float)
    out = {"merged_rows": int(len(merged)),
           "truncation": truncation_disclosure(pred["date"], merged["date"]),
           "outcomes": {}}
    entry_pos = merged.drop_duplicates("date").set_index("date")["entry_pos"]
    scale = annualization_scale(horizon)
    for outcome_name, col in OUTCOME_COLUMNS.items():
        dm = decile_mean_matrix(merged, col)
        spread = top_bottom_spread(dm)
        pos = entry_pos.reindex(spread.index)
        dec_means = {}
        for dec in range(1, 11):
            if dec in dm.columns:
                m = float(dm[dec].mean())
                dec_means[str(dec)] = {
                    "mean_horizon_return": m,
                    "annualized_return": m * scale,
                }
        by_year = spread.groupby(spread.index.year).mean() * scale if len(spread) else pd.Series(dtype=float)
        out["outcomes"][outcome_name] = {
            "decile_means": dec_means,
            "overlapping": overlapping_inference(spread, horizon),
            "nonoverlapping": nonoverlapping_grid_inference(spread, pos, horizon),
            "mean_cross_sectional_names": float(dm["n_names"].mean()) if "n_names" in dm else np.nan,
            "by_year_annualized_spread": {str(k): float(v) for k, v in by_year.items()},
            "regime_sensitivity": regime_spread_sensitivity(spread, horizon),
        }
    sf = spy_fwd if spy_fwd is not None else pd.Series(dtype=float)
    out["long_short_decomposition"] = long_short_decomposition(merged, entry_pos, horizon, sf)
    out["beta_vol_exposure"] = beta_vol_exposure(merged, entry_pos, horizon)
    return {"merged": merged, "summary": out}


def accrual_decomposition(pred: pd.DataFrame, labels5: pd.DataFrame,
                          common_dates: pd.DatetimeIndex | list,
                          long_annualized_spread: float,
                          horizon: int) -> dict:
    """Compare 5d spread annualized arithmetic equivalent with long-horizon spread.

    The 5d comparison is restricted to the same usable feature dates as the long
    horizon, so sample-period truncation cannot masquerade as signal decay.
    """
    lab = labels5[["date", "ticker", "fwd_ret"]].copy()
    lab["date"] = pd.to_datetime(lab["date"]).astype("datetime64[ns]")
    df = pred.merge(lab, on=["date", "ticker"], how="inner")
    dates = pd.DatetimeIndex(common_dates)
    df = df[df["date"].isin(set(dates))]
    dm = decile_mean_matrix(df, "fwd_ret")
    sp5 = top_bottom_spread(dm)
    mean5, t5, n5 = _mean_t(sp5)
    ann5 = annualize_mean_return(mean5, 5) if np.isfinite(mean5) else np.nan
    ratio = float(long_annualized_spread / ann5) if np.isfinite(long_annualized_spread) and np.isfinite(ann5) and ann5 != 0 else np.nan
    if not np.isfinite(ratio):
        cls = "indeterminate"
    elif np.sign(long_annualized_spread) != np.sign(ann5):
        cls = "sign_flips_at_long_horizon"
    elif ratio < 0.8:
        cls = "decaying_or_fast_component"
    elif ratio <= 1.2:
        cls = "approximately_linear_accrual"
    else:
        cls = "long_horizon_accrues_faster_than_5d"
    return {
        "n_common_feature_dates": int(n5),
        "mean_5d_spread": mean5,
        "annualized_5d_spread": ann5,
        "tstat_5d_descriptive": t5,
        "long_horizon_annualized_spread": float(long_annualized_spread),
        "long_over_5d_annualized_ratio": ratio,
        "classification": cls,
        "classification_bands": "opposite signs are sign-flips; same-sign ratios <0.8 decaying, 0.8-1.2 approximately linear, >1.2 faster long-horizon accrual",
    }


# ---------------------------------------------------------------------------
# R3.3 rank churn, turnover, and retail costs


def _period_key(dates: pd.DatetimeIndex, frequency: str) -> pd.Series:
    d = pd.Series(dates)
    if frequency == "monthly":
        return pd.Series(zip(d.dt.year, d.dt.month), index=dates)
    if frequency == "quarterly":
        return pd.Series(zip(d.dt.year, d.dt.quarter), index=dates)
    if frequency == "semi_annual":
        return pd.Series(zip(d.dt.year, (d.dt.month > 6).astype(int) + 1), index=dates)
    if frequency == "annual":
        return pd.Series(d.dt.year.to_numpy(), index=dates)
    raise ValueError(f"unknown rebalancing frequency {frequency!r}")


def select_rebalance_dates(feature_dates: pd.DatetimeIndex | list, frequency: str) -> pd.DatetimeIndex:
    """First available feature Friday in each calendar frequency bucket."""
    dates = pd.DatetimeIndex(pd.Series(feature_dates).dropna().unique()).sort_values()
    if len(dates) == 0:
        return pd.DatetimeIndex([])
    keys = _period_key(dates, frequency)
    chosen = []
    seen = set()
    for d, k in zip(dates, keys.loc[dates]):
        if k not in seen:
            chosen.append(d)
            seen.add(k)
    return pd.DatetimeIndex(chosen)


def decile_portfolio_weights(pred: pd.DataFrame, rebalance_dates: pd.DatetimeIndex,
                             book_size: float, ticket_cap: float = TICKET_CAP_DOLLARS) -> dict:
    """Equal-weight long-top/short-bottom decile target weights with a per-name dollar cap.

    Weights are signed fractions of book.  Each side targets gross 1 before the
    ticket cap; if the cap binds, gross deployment is lower and is disclosed.
    """
    if book_size <= 0:
        raise ValueError("book_size must be positive")
    cap_weight = float(ticket_cap) / float(book_size)
    out = {}
    deployment = {}
    counts = {}
    p = pred.set_index(["date", "ticker"]).sort_index()
    for d in pd.DatetimeIndex(rebalance_dates):
        try:
            g = p.loc[d].reset_index()
        except KeyError:
            continue
        g = g.dropna(subset=["pred"])
        if len(g) < 10:
            continue
        g["decile"] = assign_deciles(g["pred"])
        longs = g[g["decile"] == 10]["ticker"].tolist()
        shorts = g[g["decile"] == 1]["ticker"].tolist()
        if not longs or not shorts:
            continue
        wl = min(1.0 / len(longs), cap_weight)
        ws = min(1.0 / len(shorts), cap_weight)
        w = pd.Series({t: wl for t in longs} | {t: -ws for t in shorts}, dtype=float)
        # A name cannot be in both deciles; the dict union above is therefore exact.
        out[pd.Timestamp(d)] = w.sort_index()
        deployment[pd.Timestamp(d)] = float(abs(w).sum() / 2.0)
        counts[pd.Timestamp(d)] = {"n_long": len(longs), "n_short": len(shorts),
                                   "long_weight": wl, "short_weight": ws,
                                   "cap_bound_long": bool(wl < 1.0 / len(longs) - 1e-15),
                                   "cap_bound_short": bool(ws < 1.0 / len(shorts) - 1e-15)}
    return {"weights": out, "deployment": deployment, "counts": counts}


def transition_stats(weights: dict[pd.Timestamp, pd.Series]) -> dict:
    """Rank-churn and total-traded-notional turnover, excluding initial formation."""
    dates = sorted(weights)
    rows = []
    for i in range(1, len(dates)):
        d0, d1 = dates[i - 1], dates[i]
        w0, w1 = weights[d0], weights[d1]
        delta = w1.sub(w0, fill_value=0.0).fillna(0.0)
        long0, long1 = set(w0[w0 > 0].index), set(w1[w1 > 0].index)
        short0, short1 = set(w0[w0 < 0].index), set(w1[w1 < 0].index)
        long_churn = 1.0 - len(long0 & long1) / len(long0) if long0 else np.nan
        short_churn = 1.0 - len(short0 & short1) / len(short0) if short0 else np.nan
        rows.append({
            "date": d1,
            "prev_date": d0,
            "turnover_total_traded_per_book": float(delta.abs().sum()),
            "long_rank_churn": float(long_churn),
            "short_rank_churn": float(short_churn),
            "mean_rank_churn": float(np.nanmean([long_churn, short_churn])),
            "delta": delta,
        })
    return {"rows": rows,
            "mean_turnover_per_rebalance": float(np.mean([r["turnover_total_traded_per_book"] for r in rows])) if rows else np.nan,
            "mean_rank_churn": float(np.mean([r["mean_rank_churn"] for r in rows])) if rows else np.nan}


def retail_delta_cost(delta: pd.Series, date: pd.Timestamp,
                      raw_close: pd.DataFrame, adv_millions: pd.DataFrame,
                      cfg: dict, book_size: float) -> dict:
    """Retail cost for one signed target-weight change using AM21/AM22 primitives."""
    try:
        px_row = raw_close.loc[date]
    except Exception:
        px_row = pd.Series(dtype=float)
    try:
        adv_row = adv_millions.loc[date]
    except Exception:
        adv_row = pd.Series(dtype=float)
    # Vectorized implementation of retail_event_cost_details.  This matters in
    # the ladder, where millions of small netted weight events would otherwise
    # dominate runtime; the commission/spread/regulatory formulas are unchanged.
    d = pd.Series(delta).replace([np.inf, -np.inf], np.nan).dropna()
    d = d[d != 0.0]
    total_events = int(len(d))
    if d.empty:
        return {"date": pd.Timestamp(date), "cost_return": 0.0, "n_events": 0,
                "traded_notional": 0.0, "commission_usd": 0.0,
                "spread_usd": 0.0, "regulatory_usd": 0.0,
                "n_missing_price_events": 0, "n_missing_adv_events": 0,
                "n_weight_events": 0}
    tickers = d.index
    px = px_row.reindex(tickers).to_numpy(dtype=float) if len(px_row) else np.full(len(d), np.nan)
    adv = adv_row.reindex(tickers).to_numpy(dtype=float) if len(adv_row) else np.full(len(d), np.nan)
    w = d.to_numpy(dtype=float)
    aw = np.abs(w)
    notional = aw * float(book_size)
    valid_px = np.isfinite(px) & (px > 0)
    adv_bad = valid_px & (~np.isfinite(adv) | (adv <= 0))
    adv_use = np.where(np.isfinite(adv) & (adv > 0), adv, 0.1)

    commission_usd = np.zeros_like(notional)
    spread_usd = np.zeros_like(notional)
    regulatory_usd = np.zeros_like(notional)
    if valid_px.any():
        shares = notional[valid_px] / px[valid_px]
        commission_usd[valid_px] = np.minimum(np.maximum(1.0, 0.005 * shares), 0.01 * notional[valid_px])
        sell = w[valid_px] < 0
        reg = float(cfg["cat_per_share"]) * shares
        reg[sell] += float(cfg["sec_fee_rate"]) * notional[valid_px][sell] + float(cfg["taf_per_share"]) * shares[sell]
        regulatory_usd[valid_px] = reg
    adv_for_spread = np.where(valid_px, adv_use, 0.1)
    sp_bps = float(cfg["spread_s0"]) + float(cfg["spread_s1"]) / np.sqrt(np.maximum(adv_for_spread, 1e-12))
    spread_usd = notional * sp_bps / 1e4
    if (~valid_px).any():
        # Same conservative fallback as the scalar path: 1%-of-value commission
        # plus floor-ADV spread, without pass-through regulatory fees.
        commission_usd[~valid_px] = 0.01 * notional[~valid_px]
    total_usd = commission_usd + spread_usd + regulatory_usd
    cost = float(total_usd.sum() / float(book_size))
    return {"date": pd.Timestamp(date), "cost_return": cost, "n_events": total_events,
            "traded_notional": float(notional.sum()), "commission_usd": float(commission_usd.sum()),
            "spread_usd": float(spread_usd.sum()), "regulatory_usd": float(regulatory_usd.sum()),
            "n_missing_price_events": int((~valid_px).sum()),
            "n_missing_adv_events": int(adv_bad.sum()),
            "n_weight_events": total_events}


def estimate_retail_cost_drag(pred: pd.DataFrame, feature_dates: pd.DatetimeIndex | list,
                              raw_close: pd.DataFrame, adv_millions: pd.DataFrame,
                              frequency: str, book_size: float,
                              ticket_cap: float = TICKET_CAP_DOLLARS) -> dict:
    """Annual retail cost drag from rank-churn transitions using AM21/AM22 primitives.

    Costs include exact-share IBKR fixed commission, sell-side SEC/TAF, CAT, and
    the imported liquidity-scaled half-spread.  Prices are decision-date raw
    closes as a disclosed approximation to next-session executable opens.
    Initial formation cost is reported separately; steady-state annual drag is
    mean transition cost times the number of rebalances per year.
    """
    dates = select_rebalance_dates(feature_dates, frequency)
    pw = decile_portfolio_weights(pred, dates, book_size, ticket_cap)
    weights = pw["weights"]
    trans = transition_stats(weights)
    cfg = retail_settings()
    cost_rows = []
    missing_price_events = 0
    missing_adv_events = 0
    total_events = 0
    for row in trans["rows"]:
        d = row["date"]
        cr = retail_delta_cost(row["delta"], d, raw_close, adv_millions, cfg, book_size)
        cost_rows.append(cr)
        total_events += cr["n_weight_events"]
        missing_price_events += cr["n_missing_price_events"]
        missing_adv_events += cr["n_missing_adv_events"]
    per_year = REBALANCE_PERIODS_PER_YEAR[frequency]
    mean_cost = float(np.mean([r["cost_return"] for r in cost_rows])) if cost_rows else np.nan
    deployment_vals = list(pw["deployment"].values())
    turnover_annual = trans["mean_turnover_per_rebalance"] * per_year if np.isfinite(trans["mean_turnover_per_rebalance"]) else np.nan

    # Endpoint accounting is explicit rather than silently excluded.  The annual
    # drag above remains the perpetual-steady-state transition object; endpoint
    # costs below are one-time and are also shown amortized over the observed
    # formation schedule only as a conservative finite-sample comparison.
    wdates = sorted(weights)
    formation = liquidation = None
    endpoint_total = np.nan
    endpoint_inclusive_annual = np.nan
    if wdates:
        formation = retail_delta_cost(weights[wdates[0]], wdates[0], raw_close, adv_millions, cfg, book_size)
        liquidation = retail_delta_cost(-weights[wdates[-1]], wdates[-1], raw_close, adv_millions, cfg, book_size)
        endpoint_total = float(formation["cost_return"] + liquidation["cost_return"])
        total_events += formation["n_weight_events"] + liquidation["n_weight_events"]
        missing_price_events += formation["n_missing_price_events"] + liquidation["n_missing_price_events"]
        missing_adv_events += formation["n_missing_adv_events"] + liquidation["n_missing_adv_events"]
        years = max((wdates[-1] - wdates[0]).days / 365.25, 1.0 / max(per_year, 1.0))
        finite_cost_sum = float(np.nansum([r["cost_return"] for r in cost_rows])) if cost_rows else 0.0
        endpoint_inclusive_annual = (finite_cost_sum + endpoint_total) / years

    # First-order weight-drift bound: before rebalancing, a static share position
    # with weight w and intervening simple return r moves approximately by w*r.
    # Summing absolute displacements bounds target-vs-drifted weight mismatch to
    # first order; denominator-level portfolio-wide drift is disclosed, not hidden.
    drift_vals = []
    for row in trans["rows"]:
        d0, d1 = row.get("prev_date"), row["date"]
        if d0 not in weights or d0 not in raw_close.index or d1 not in raw_close.index:
            continue
        w0 = weights[d0]
        rr = (raw_close.loc[d1, w0.index] / raw_close.loc[d0, w0.index] - 1.0).replace([np.inf, -np.inf], np.nan)
        drift_vals.append(float((w0.abs() * rr.abs()).sum()))
    drift_mean = float(np.mean(drift_vals)) if drift_vals else np.nan
    drift_max = float(np.max(drift_vals)) if drift_vals else np.nan
    return {
        "frequency": frequency,
        "book_size_dollars": float(book_size),
        "n_rebalance_periods": int(len(dates)),
        "n_transition_rebalances": int(len(cost_rows)),
        "mean_rank_churn_per_rebalance": trans["mean_rank_churn"],
        "mean_total_traded_per_book_per_rebalance": trans["mean_turnover_per_rebalance"],
        "annual_turnover_total_traded_per_book": turnover_annual,
        "mean_cost_per_rebalance_return": mean_cost,
        "annual_cost_drag_return": mean_cost * per_year if np.isfinite(mean_cost) else np.nan,
        "annual_cost_drag_bps_of_book": mean_cost * per_year * 1e4 if np.isfinite(mean_cost) else np.nan,
        "mean_deployment_fraction_vs_gross2": float(np.mean(deployment_vals)) if deployment_vals else np.nan,
        "ticket_cap_dollars": float(ticket_cap),
        "n_cost_events": int(total_events),
        "n_missing_price_events": int(missing_price_events),
        "n_missing_adv_events": int(missing_adv_events),
        "initial_formation_cost_return": formation["cost_return"] if formation else np.nan,
        "final_liquidation_cost_return": liquidation["cost_return"] if liquidation else np.nan,
        "roundtrip_endpoint_cost_return": endpoint_total,
        "endpoint_inclusive_sample_annual_cost_drag_return": endpoint_inclusive_annual,
        "cost_model_state": "annual_cost_drag_return is perpetual steady-state transition cost; endpoint costs are separately disclosed",
        "weight_drift_first_order_bound": {
            "mean_per_rebalance_per_book": drift_mean,
            "max_per_rebalance_per_book": drift_max,
            "formula": "sum(abs(target_weight * intervening simple return)); first-order target-vs-drifted-weight displacement bound",
            "limitation": "cost model re-establishes target weights at each rebalance but does not financing-adjust drifted weights inside the holding interval",
        },
        "cost_rows": [{"date": str(r["date"].date()), **{k: v for k, v in r.items() if k != "date"}}
                      for r in cost_rows],
    }


# ---------------------------------------------------------------------------
# Accrual curves, net offset grids, and staggered-ladder implementation


def moving_block_bootstrap_mean_ci(x: pd.Series | np.ndarray, block_len: int,
                                   n_boot: int = 399, seed: int = 43) -> dict:
    """Circular moving-block bootstrap CI for a time-series mean."""
    a = pd.Series(x).dropna().to_numpy(dtype=float)
    n = len(a)
    if n == 0:
        return {"mean": np.nan, "ci95_low": np.nan, "ci95_high": np.nan,
                "n": 0, "block_len": int(block_len), "n_boot": 0}
    if n == 1:
        return {"mean": float(a[0]), "ci95_low": float(a[0]), "ci95_high": float(a[0]),
                "n": 1, "block_len": int(block_len), "n_boot": 0}
    b = max(1, min(int(block_len), n))
    rng = np.random.default_rng(seed)
    boots = np.empty(int(n_boot), dtype=float)
    pos = np.arange(b)
    for j in range(int(n_boot)):
        vals = []
        while sum(len(v) for v in vals) < n:
            st = int(rng.integers(0, n))
            vals.append(a[(st + pos) % n])
        boots[j] = np.concatenate(vals)[:n].mean()
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return {"mean": float(a.mean()), "ci95_low": float(lo), "ci95_high": float(hi),
            "n": int(n), "block_len": int(b), "n_boot": int(n_boot),
            "method": "circular moving-block bootstrap of weekly spread observations"}


def accrual_curve_with_uncertainty(pred: pd.DataFrame, labels_by_horizon: dict[int, pd.DataFrame],
                                   common_dates: pd.DatetimeIndex | list,
                                   horizons: tuple[int, ...] = (5, 10, 20, 40, 63, 126, 189, 252)) -> list[dict]:
    """Cumulative top-minus-bottom spread curve on one common formation-date set."""
    dates = set(pd.DatetimeIndex(common_dates))
    rows = []
    for h in horizons:
        if int(h) not in labels_by_horizon:
            rows.append({"horizon": int(h), "available": False})
            continue
        lab = labels_by_horizon[int(h)][["date", "ticker", "fwd_ret"]].copy()
        lab["date"] = pd.to_datetime(lab["date"]).astype("datetime64[ns]")
        df = pred.merge(lab, on=["date", "ticker"], how="inner")
        df = df[df["date"].isin(dates)]
        dm = decile_mean_matrix(df, "fwd_ret")
        sp = top_bottom_spread(dm).dropna().sort_index()
        block = int(math.ceil(float(h) / 5.0)) + 1
        ci = moving_block_bootstrap_mean_ci(sp, block, seed=4300 + int(h))
        rows.append({"horizon": int(h), "available": True,
                     "mean_cumulative_spread": ci["mean"],
                     "ci95_low": ci["ci95_low"], "ci95_high": ci["ci95_high"],
                     "n_feature_dates": ci["n"], "bootstrap_block_len_weeks": ci["block_len"],
                     "frac_positive": float((sp > 0).mean()) if len(sp) else np.nan})
    return rows


def net_offset_grid_analysis(economics: dict, cost_estimates: dict,
                             variants: tuple[str, ...] = ("baseline", "fund_only")) -> dict:
    """Net annualized spread for every non-overlapping offset grid and book size."""
    detailed = []
    summary = []
    for variant in variants:
        for h in HORIZONS:
            grids = economics[variant][str(h)]["outcomes"]["raw"]["nonoverlapping"]["grids"]
            for freq in REBALANCE_PERIODS_PER_YEAR:
                for book in BOOK_SIZES:
                    ce = cost_estimates[variant][freq][str(int(book))]
                    deploy = ce["mean_deployment_fraction_vs_gross2"]
                    drag = ce["annual_cost_drag_return"]
                    grows = []
                    ggross = []
                    for g in grids:
                        gross = g["annualized_spread"] * deploy if np.isfinite(g["annualized_spread"]) and np.isfinite(deploy) else np.nan
                        net = gross - drag if np.isfinite(gross) and np.isfinite(drag) else np.nan
                        rec = {"variant": variant, "horizon": int(h), "frequency": freq,
                               "matched_frequency": bool(freq == HORIZON_MATCHED_FREQUENCY[h]),
                               "book_size_dollars": float(book), "offset": g["offset"],
                               "n": g["n"], "gross_annualized_spread_deployed": gross,
                               "cost_drag_annual": drag, "net_annualized_spread": net}
                        detailed.append(rec)
                        grows.append(net)
                        ggross.append(gross)
                    arr = pd.Series(grows).dropna()
                    garr = pd.Series(ggross).dropna()
                    summary.append({"variant": variant, "horizon": int(h), "frequency": freq,
                                    "matched_frequency": bool(freq == HORIZON_MATCHED_FREQUENCY[h]),
                                    "book_size_dollars": float(book),
                                    "min_gross_annualized_deployed": float(garr.min()) if len(garr) else np.nan,
                                    "median_gross_annualized_deployed": float(garr.median()) if len(garr) else np.nan,
                                    "max_gross_annualized_deployed": float(garr.max()) if len(garr) else np.nan,
                                    "min_net_annualized": float(arr.min()) if len(arr) else np.nan,
                                    "median_net_annualized": float(arr.median()) if len(arr) else np.nan,
                                    "max_net_annualized": float(arr.max()) if len(arr) else np.nan,
                                    "frac_offsets_net_positive": float((arr > 0).mean()) if len(arr) else np.nan,
                                    "n_offsets": int(len(arr))})
    return {"detailed": detailed, "summary": summary,
            "definition": "net = raw non-overlapping grid annualized spread x capped deployment - steady-state annual retail transition cost"}


def _ladder_cohort_count(horizon: int) -> int:
    return int(math.ceil(float(horizon) / 5.0))


def simulate_staggered_ladder(pred: pd.DataFrame, labels: pd.DataFrame, horizon: int,
                              raw_close: pd.DataFrame, adv_millions: pd.DataFrame,
                              book_size: float, mode: str = "long_short",
                              ticket_cap: float = TICKET_CAP_DOLLARS) -> dict:
    """Simplified weekly staggered-cohort ladder with netted weekly weight changes.

    Approximations, deliberately conservative/simple rather than hidden: cohorts
    roll on weekly formation dates; each cohort is assigned the exact H-day label
    return even though 5 x n_cohorts may differ by a few trading days; weights do
    not drift inside cohorts; overlapping names are netted before cost calculation;
    all residual positions are liquidated at the final formation date while the
    performance denominator extends through the last label exit.
    """
    if mode not in {"long_only", "long_short"}:
        raise ValueError("mode must be long_only or long_short")
    df = merge_prediction_labels(pred, labels)
    if df.empty:
        return {"available": False, "reason": "no usable formation dates"}
    ncoh = _ladder_cohort_count(horizon)
    alloc = 1.0 / float(ncoh)
    cap_weight = float(ticket_cap) / float(book_size)
    cohorts = {}
    rets = {}
    exits = {}
    for d, g0 in df.groupby("date", sort=True):
        g = assign_decile_column_fast(g0)
        if g.empty:
            continue
        longs = g[g["decile"] == 10]
        shorts = g[g["decile"] == 1]
        if longs.empty or shorts.empty:
            continue
        wl = alloc / len(longs)
        ws = alloc / len(shorts)
        w = pd.Series({t: wl for t in longs["ticker"]}, dtype=float)
        lr = float(longs["fwd_ret"].mean())
        sr = float(shorts["fwd_ret"].mean())
        if mode == "long_short":
            w = pd.concat([w, pd.Series({t: -ws for t in shorts["ticker"]}, dtype=float)])
            cohort_ret = lr - sr
        else:
            cohort_ret = lr
        w = w.groupby(level=0).sum().sort_index()
        cohorts[pd.Timestamp(d)] = w
        rets[pd.Timestamp(d)] = float(cohort_ret)
        exits[pd.Timestamp(d)] = pd.Timestamp(g["exit_date"].iloc[0])
    dates = pd.DatetimeIndex(sorted(cohorts))
    if len(dates) < ncoh + 2:
        return {"available": False, "reason": "too few formation dates for ladder"}
    cfg = retail_settings()
    prev = pd.Series(dtype=float)
    raw_active = pd.Series(dtype=float)
    total_cost = total_turnover = 0.0
    n_events = 0
    gross_long_vals, gross_short_vals = [], []
    for i, d in enumerate(dates):
        # Maintain a running sum of active cohort weights.  Recomputing the sum
        # over up to 51 overlapping cohorts every week is needlessly quadratic;
        # add the entering cohort and subtract only the expiring cohort instead.
        raw_active = raw_active.add(cohorts[d], fill_value=0.0).fillna(0.0)
        if i >= ncoh:
            raw_active = raw_active.sub(cohorts[dates[i - ncoh]], fill_value=0.0).fillna(0.0)
        # Aggregate per-name ticket cap across cohorts; clipping lowers deployment.
        w = raw_active.clip(lower=-cap_weight, upper=cap_weight)
        delta = w.sub(prev, fill_value=0.0).fillna(0.0)
        delta = delta[delta.abs() > 1e-15]
        cr = retail_delta_cost(delta, d, raw_close, adv_millions, cfg, book_size)
        total_cost += float(cr["cost_return"])
        total_turnover += float(delta.abs().sum())
        n_events += int(cr["n_events"])
        gross_long_vals.append(float(w[w > 0].sum()))
        gross_short_vals.append(float(-w[w < 0].sum()))
        prev = w
    # Explicit final liquidation of the aggregate net book.
    final_cost = retail_delta_cost(-prev, dates[-1], raw_close, adv_millions, cfg, book_size)
    total_cost += float(final_cost["cost_return"])
    total_turnover += float(prev.abs().sum())
    n_events += int(final_cost["n_events"])

    gross_total = alloc * float(np.nansum([rets[d] for d in dates]))
    last_exit = max(exits[d] for d in dates)
    first_entry = pd.Timestamp(df["entry_date"].min())
    years = max((last_exit - first_entry).days / 365.25, 1e-9)
    gross_ann = gross_total / years
    cost_ann = total_cost / years
    mean_short = float(np.mean(gross_short_vals)) if gross_short_vals else 0.0
    borrow_rates = (0.0, 0.005, 0.01, 0.03)
    borrow_scenarios = {}
    for br in borrow_rates:
        borrow_total = mean_short * br * years if mode == "long_short" else 0.0
        net_total = gross_total - total_cost - borrow_total
        borrow_scenarios[f"{br:.3f}"] = {
            "borrow_rate_annual_on_short_notional": br,
            "borrow_cost_annualized": borrow_total / years,
            "net_total_return_over_sample": net_total,
            "net_annualized_return": net_total / years,
        }
    return {
        "available": True,
        "mode": mode,
        "horizon": int(horizon),
        "book_size_dollars": float(book_size),
        "n_cohorts": int(ncoh),
        "capital_per_cohort_fraction_of_side": alloc,
        "n_weekly_formations": int(len(dates)),
        "first_entry_date": str(first_entry.date()),
        "last_cohort_exit_date": str(pd.Timestamp(last_exit).date()),
        "years": float(years),
        "gross_total_return_per_book": gross_total,
        "gross_annualized_return": gross_ann,
        "transaction_cost_total_per_book": total_cost,
        "transaction_cost_annualized": cost_ann,
        "transaction_cost_bps_annual": cost_ann * 1e4,
        "turnover_total_traded_per_book_over_sample": total_turnover,
        "turnover_annualized_total_traded_per_book": total_turnover / years,
        "n_costed_trade_events": int(n_events),
        "mean_long_gross": float(np.mean(gross_long_vals)) if gross_long_vals else np.nan,
        "mean_short_gross": mean_short,
        "borrow_scenarios": borrow_scenarios,
        "net_annualized_no_borrow": borrow_scenarios["0.000"]["net_annualized_return"],
        "approximations": [
            "weekly cohort roll date is used as a proxy for exact H-day expiration",
            "cohort PnL uses the exact H-day label return; 5*n_cohorts can differ by a few trading days",
            "weights are fixed within cohorts; price drift inside cohorts is not financed or rebalanced",
            "overlapping positions are netted before weekly transaction-cost calculation",
            "residual positions are liquidated at final formation for cost conservatism, while final cohort PnL accrues through its label exit",
        ],
    }


# ---------------------------------------------------------------------------
# R3.5 concentrated-pair grid (amendments P43-A1 / P43-A2)
#
# A1: evaluate N in {5, 10, 20} pairs x rebalance {3, 6, 9, 12} months; top-N
# score long / bottom-N short, equal-weight within side, entered at the
# rebalance date and held to the next rebalance.  A2 supersedes: long:short
# ratio 10:3 (long name = book x (10/13)/N, short name = book x (3/13)/N) and
# the USD 8,000 per-ticket cap is CANCELLED -- no cap logic exists here.
#
# Formation schedules are the non-overlapping offset grids at the matching
# trading-day horizon (3mo=63d, 6mo=126d, 9mo=189d, 12mo=252d).  Each offset
# grid is one alternative calendar path; dispersion across offsets is the
# honest path-dispersion object, not additional independent replication.

CONCENTRATED_PAIR_COUNTS = (5, 10, 20)
CONCENTRATED_MONTH_TO_HORIZON = {3: 63, 6: 126, 9: 189, 12: 252}
PAIR_LONG_SHARE = 10.0 / 13.0
PAIR_SHORT_SHARE = 3.0 / 13.0
CONCENTRATED_BORROW_RATES = (0.005, 0.01, 0.03)
CONCENTRATED_GRID_VARIANTS = ("baseline", "price_only", "fund_only")


def concentrated_membership(g: pd.DataFrame, n_pairs: int) -> tuple[list, list]:
    """Deterministic top-N (long) and bottom-N (short) tickers by score.

    ``rank(method="first")`` on the ticker-sorted cross-section is the same
    deterministic tie convention as ``decile_mean_matrix``.  Dates with fewer
    than ``2 * n_pairs`` scored names cannot form disjoint sides and are
    skipped by the caller.
    """
    gg = g.dropna(subset=["pred"])
    if len(gg) < 2 * int(n_pairs):
        return [], []
    r = gg["pred"].rank(method="first", ascending=False)
    longs = gg.loc[r <= n_pairs, "ticker"].tolist()
    shorts = gg.loc[r > len(gg) - n_pairs, "ticker"].tolist()
    return longs, shorts


def concentrated_weights(longs: list, shorts: list, mode: str = "pair") -> pd.Series:
    """Signed target weights per amendment A2.

    ``pair`` mode sizes each long at book x (10/13)/N and each short at
    book x (3/13)/N: gross 1.0x book, net long +7/13 (~+0.538).  ``long_only``
    mode deploys the full book into the top-N names -- the retail-relevant
    alternative when short-side economics are borrow/negative dominated.  The
    USD 8,000 per-ticket cap is cancelled by A2, so there is deliberately no
    cap or deployment-clipping logic in this function.
    """
    if mode == "long_only":
        if not longs:
            return pd.Series(dtype=float)
        return pd.Series({t: 1.0 / len(longs) for t in longs},
                         dtype=float).sort_index()
    if mode != "pair":
        raise ValueError("mode must be 'pair' or 'long_only'")
    w: dict[str, float] = {}
    if longs:
        wl = PAIR_LONG_SHARE / len(longs)
        for t in longs:
            w[t] = wl
    if shorts:
        ws = PAIR_SHORT_SHARE / len(shorts)
        for t in shorts:
            w[t] = -ws
    return pd.Series(w, dtype=float).sort_index()


def concentrated_formation_table(merged: pd.DataFrame, n_pairs: int) -> dict:
    """Per-usable-date membership, target weights (pair and long_only), labels."""
    rows: dict[pd.Timestamp, dict] = {}
    skipped = 0
    for d, g in merged.groupby("date", sort=True):
        longs, shorts = concentrated_membership(g, n_pairs)
        if not longs or not shorts:
            skipped += 1
            continue
        rows[pd.Timestamp(d)] = {
            "longs": longs,
            "shorts": shorts,
            "w_pair": concentrated_weights(longs, shorts, "pair"),
            "w_long_only": concentrated_weights(longs, shorts, "long_only"),
            "fwd": g.set_index("ticker")["fwd_ret"].astype(float),
        }
    return {"dates": pd.DatetimeIndex(sorted(rows)), "rows": rows,
            "n_skipped_insufficient_names": int(skipped)}


def concentrated_schedule_costs(weight_list: list[pd.Series],
                                member_lists: list[tuple[list, list]],
                                sched_dates: pd.DatetimeIndex | list,
                                raw_close: pd.DataFrame, adv_millions: pd.DataFrame,
                                cfg: dict, book_size: float,
                                periods_per_year: float) -> dict:
    """Steady-state transition costs, churn, and endpoints for one offset schedule.

    Reuses the exact AM21/AM22 retail machinery via ``retail_delta_cost``:
    IBKR fixed commission, sell-side SEC/TAF, CAT, and the liquidity-scaled
    half-spread, at decision-date raw closes (same disclosed approximation as
    the calendar cost model).  Annual drag is mean transition cost times the
    number of rebalances per year; formation and liquidation are disclosed
    separately rather than silently excluded.
    """
    sched_dates = list(sched_dates)
    cost_rows = []
    turnovers = []
    churn_long = []
    churn_short = []
    for i in range(1, len(sched_dates)):
        w0, w1 = weight_list[i - 1], weight_list[i]
        delta = w1.sub(w0, fill_value=0.0).fillna(0.0)
        delta = delta[delta.abs() > 1e-15]
        cr = retail_delta_cost(delta, sched_dates[i], raw_close, adv_millions,
                               cfg, book_size)
        cost_rows.append(cr)
        turnovers.append(float(delta.abs().sum()))
        l0, s0 = member_lists[i - 1]
        l1, s1 = member_lists[i]
        churn_long.append(1.0 - len(set(l0) & set(l1)) / len(l0) if l0 else np.nan)
        churn_short.append(1.0 - len(set(s0) & set(s1)) / len(s0) if s0 else np.nan)
    formation = retail_delta_cost(weight_list[0], sched_dates[0], raw_close,
                                  adv_millions, cfg, book_size)
    liquidation = retail_delta_cost(-weight_list[-1], sched_dates[-1], raw_close,
                                    adv_millions, cfg, book_size)
    mean_cost = float(np.mean([r["cost_return"] for r in cost_rows])) if cost_rows else 0.0
    mean_turnover = float(np.mean(turnovers)) if turnovers else np.nan
    return {
        "book_size_dollars": float(book_size),
        "n_transition_rebalances": int(len(cost_rows)),
        "mean_cost_per_rebalance_return": mean_cost,
        "annual_cost_drag_return": mean_cost * periods_per_year,
        "mean_turnover_per_rebalance_per_book": mean_turnover,
        "annual_turnover_total_traded_per_book": mean_turnover * periods_per_year
        if np.isfinite(mean_turnover) else np.nan,
        "mean_rank_churn_long": float(np.nanmean(churn_long)) if churn_long else np.nan,
        "mean_rank_churn_short": float(np.nanmean(churn_short)) if churn_short else np.nan,
        "mean_rank_churn": float(np.nanmean(churn_long + churn_short))
        if churn_long else np.nan,
        "initial_formation_cost_return": float(formation["cost_return"]),
        "final_liquidation_cost_return": float(liquidation["cost_return"]),
        "n_cost_events": int(sum(r["n_events"] for r in cost_rows)
                             + formation["n_events"] + liquidation["n_events"]),
    }


def _side_period_returns(r: pd.Series, longs: list, shorts: list) -> tuple[float, float]:
    """Equal-weight side means for one period; NaN-priced members are dropped."""
    rl = r.reindex(longs).dropna()
    rs = r.reindex(shorts).dropna()
    lr = float(rl.mean()) if len(rl) else np.nan
    sr = float(rs.mean()) if len(rs) else np.nan
    return lr, sr


def concentrated_grid_cell(merged: pd.DataFrame, open_wide: pd.DataFrame,
                           horizon: int, n_pairs: int,
                           raw_close: pd.DataFrame, adv_millions: pd.DataFrame,
                           cfg: dict,
                           book_sizes: tuple[float, ...] = BOOK_SIZES) -> dict:
    """One concentrated-pair cell: every non-overlapping offset schedule.

    Construction (A1): top-N scores long, bottom-N short, equal-weight within
    side, sized 10:3 per A2.  Holding-period PnL is exact open-to-open from
    each formation's entry to the next formation's entry ("held until next
    rebalance"); the terminal formation of each schedule exits on its label
    exit (open to H-day close), which is also the secondary label-convention
    series reported for continuity with the decile machinery.
    """
    months = {v: k for k, v in CONCENTRATED_MONTH_TO_HORIZON.items()}.get(
        int(horizon), int(round(horizon / 21.0)))
    ppy = float(annualization_scale(horizon))
    cell = {"available": False, "horizon_days": int(horizon),
            "rebalance_months": int(months), "n_pairs": int(n_pairs),
            "sizing_long_short": "10:3", "pair_long_share_of_book": PAIR_LONG_SHARE,
            "pair_short_share_of_book": PAIR_SHORT_SHARE,
            "net_exposure_share_of_book": PAIR_LONG_SHARE - PAIR_SHORT_SHARE,
            "ticket_cap": "cancelled_per_A2_no_cap_applied",
            "periods_per_year": ppy, "grids": []}
    table = concentrated_formation_table(merged, n_pairs)
    cell["n_skipped_insufficient_names"] = table["n_skipped_insufficient_names"]
    if len(table["dates"]) < 3:
        cell["reason"] = "too few usable formation dates"
        return cell
    epos_full = (merged.drop_duplicates("date").set_index("date")["entry_pos"]
                 .astype(float))
    D = table["dates"].intersection(epos_full.index)
    epos = epos_full.reindex(D).dropna()
    D = epos.index
    if len(D) < 3:
        cell["reason"] = "too few formation dates with entry positions"
        return cell
    step = choose_nonoverlap_step(epos, horizon)
    cell["step_feature_dates"] = int(step)
    open_arr = open_wide.to_numpy(dtype=float, copy=False)
    ocols = open_wide.columns
    grids = []
    for offset in range(int(step)):
        ds = D[offset::step]
        if len(ds) < 2:
            continue
        e = epos.loc[ds].to_numpy(dtype=int)
        if e[-1] >= open_arr.shape[0]:
            continue
        rows = table["rows"]
        per_long, per_short, per_pair, per_lms, per_lpair = [], [], [], [], []
        n_missing_next_open = 0
        for i, d in enumerate(ds):
            row = rows[d]
            if i < len(ds) - 1:
                # Held to next rebalance: exact open-to-open total-return move.
                vec = open_arr[int(e[i + 1])] / open_arr[int(e[i])] - 1.0
                r = pd.Series(vec, index=ocols)
                memb = r.reindex(row["longs"] + row["shorts"])
                n_missing_next_open += int((~np.isfinite(memb)).sum())
            else:
                # Terminal formation exits on its label exit date.
                r = row["fwd"]
            lr, sr = _side_period_returns(r, row["longs"], row["shorts"])
            fl, fs = _side_period_returns(row["fwd"], row["longs"], row["shorts"])
            per_long.append(lr)
            per_short.append(sr)
            per_pair.append(PAIR_LONG_SHARE * lr - PAIR_SHORT_SHARE * sr
                            if np.isfinite(lr) and np.isfinite(sr) else np.nan)
            per_lms.append(lr - sr if np.isfinite(lr) and np.isfinite(sr) else np.nan)
            per_lpair.append(PAIR_LONG_SHARE * fl - PAIR_SHORT_SHARE * fs
                             if np.isfinite(fl) and np.isfinite(fs) else np.nan)
        long_s = pd.Series(per_long).dropna()
        short_s = pd.Series(per_short).dropna()
        pair_s = pd.Series(per_pair).dropna()
        lms_s = pd.Series(per_lms).dropna()
        lp_s = pd.Series(per_lpair).dropna()
        lm, lt, ln = _mean_t(long_s)
        sm, st, sn = _mean_t(short_s)
        pm, pt, pn = _mean_t(pair_s)
        lmm, lmt, lmn = _mean_t(lms_s)
        lpm, _, _ = _mean_t(lp_s)
        members = [(rows[d]["longs"], rows[d]["shorts"]) for d in ds]
        w_pair = [rows[d]["w_pair"] for d in ds]
        w_lo = [rows[d]["w_long_only"] for d in ds]
        per_book = {}
        for book in book_sizes:
            pc = concentrated_schedule_costs(w_pair, members, ds, raw_close,
                                             adv_millions, cfg, book, ppy)
            lc = concentrated_schedule_costs(w_lo, members, ds, raw_close,
                                             adv_millions, cfg, book, ppy)
            borrow = {}
            for br in (0.0,) + CONCENTRATED_BORROW_RATES:
                bdrag = br * PAIR_SHORT_SHARE
                net = (pm * ppy - pc["annual_cost_drag_return"] - bdrag
                       if np.isfinite(pm) else np.nan)
                borrow[f"{br:.3f}"] = {
                    "borrow_rate_annual_on_short_notional": br,
                    "borrow_cost_annualized": bdrag,
                    "net_annualized_pair_return": net,
                }
            lo_net = (lm * ppy - lc["annual_cost_drag_return"]
                      if np.isfinite(lm) else np.nan)
            per_book[str(int(book))] = {
                "pair": {"cost": pc,
                         "net_annualized_no_borrow": pm * ppy - pc["annual_cost_drag_return"]
                         if np.isfinite(pm) else np.nan,
                         "borrow_scenarios": borrow},
                "long_only": {"cost": lc,
                              "net_annualized_return": lo_net},
            }
        grids.append({
            "offset": int(offset),
            "n_periods": int(pn),
            "first_date": str(ds[0].date()), "last_date": str(ds[-1].date()),
            "long_ann": lm * ppy if np.isfinite(lm) else np.nan,
            "short_ann": sm * ppy if np.isfinite(sm) else np.nan,
            "pair_ann_10_3": pm * ppy if np.isfinite(pm) else np.nan,
            "long_minus_short_ann_1_1": lmm * ppy if np.isfinite(lmm) else np.nan,
            "label_pair_ann_10_3": lpm * ppy if np.isfinite(lpm) else np.nan,
            "long_t": lt, "short_t": st, "pair_t": pt, "lms_t": lmt,
            "pair_period_std": float(pair_s.std(ddof=1)) if pn > 1 else np.nan,
            "pair_period_min": float(pair_s.min()) if pn else np.nan,
            "pair_cumulative_total_per_book": float(pair_s.sum()),
            "n_long_periods": int(ln), "n_short_periods": int(sn),
            "n_missing_next_open_events": int(n_missing_next_open),
            "per_book": per_book,
        })
    cell["grids"] = grids
    if not grids:
        cell["reason"] = "no non-overlapping offset schedules"
        return cell
    cell["available"] = True

    def _agg(key):
        v = pd.Series([g[key] for g in grids], dtype=float).dropna()
        return {"median": float(v.median()), "min": float(v.min()),
                "max": float(v.max()), "mean": float(v.mean())}

    pt_v = pd.Series([g["pair_t"] for g in grids], dtype=float).dropna()
    agg = {
        "n_grids": int(len(grids)),
        "n_periods_min": int(min(g["n_periods"] for g in grids)),
        "n_periods_max": int(max(g["n_periods"] for g in grids)),
        "long_ann": _agg("long_ann"),
        "short_ann": _agg("short_ann"),
        "pair_ann_10_3": _agg("pair_ann_10_3"),
        "long_minus_short_ann_1_1": _agg("long_minus_short_ann_1_1"),
        "label_pair_ann_10_3": _agg("label_pair_ann_10_3"),
        "pair_t_median": float(pt_v.median()) if len(pt_v) else np.nan,
        "pair_t_min": float(pt_v.min()) if len(pt_v) else np.nan,
        "pair_t_max": float(pt_v.max()) if len(pt_v) else np.nan,
        "frac_grids_pair_positive": float(np.mean([g["pair_ann_10_3"] > 0 for g in grids])),
        "pair_period_std_ann_equiv_median": float(
            np.nanmedian([g["pair_period_std"] * math.sqrt(ppy) for g in grids])),
        "worst_period_pair_return": float(
            np.nanmin([g["pair_period_min"] for g in grids])),
        "pair_cumulative_total_per_book": _agg("pair_cumulative_total_per_book"),
        "n_missing_next_open_events_total": int(
            sum(g["n_missing_next_open_events"] for g in grids)),
    }
    per_book_agg = {}
    for book in book_sizes:
        bk = str(int(book))
        drag_p = pd.Series([g["per_book"][bk]["pair"]["cost"]["annual_cost_drag_return"]
                            for g in grids], dtype=float)
        drag_l = pd.Series([g["per_book"][bk]["long_only"]["cost"]["annual_cost_drag_return"]
                            for g in grids], dtype=float)
        turn = pd.Series([g["per_book"][bk]["pair"]["cost"]
                          ["annual_turnover_total_traded_per_book"] for g in grids],
                         dtype=float)
        churn = pd.Series([g["per_book"][bk]["pair"]["cost"]["mean_rank_churn"]
                           for g in grids], dtype=float)
        nets = {}
        for br in (0.0,) + CONCENTRATED_BORROW_RATES:
            v = pd.Series([g["per_book"][bk]["pair"]["borrow_scenarios"][f"{br:.3f}"]
                           ["net_annualized_pair_return"] for g in grids], dtype=float).dropna()
            nets[f"{br:.3f}"] = {"median": float(v.median()) if len(v) else np.nan,
                                 "min": float(v.min()) if len(v) else np.nan,
                                 "max": float(v.max()) if len(v) else np.nan,
                                 "frac_grids_positive": float((v > 0).mean()) if len(v) else np.nan}
        lo_net = pd.Series([g["per_book"][bk]["long_only"]["net_annualized_return"]
                            for g in grids], dtype=float).dropna()
        per_book_agg[bk] = {
            "pair_cost_drag_ann_median": float(drag_p.median()),
            "long_only_cost_drag_ann_median": float(drag_l.median()),
            "annual_turnover_median": float(turn.median()),
            "mean_rank_churn_median": float(churn.median()),
            "pair_net_ann_by_borrow": nets,
            "long_only_net_ann": {"median": float(lo_net.median()) if len(lo_net) else np.nan,
                                  "min": float(lo_net.min()) if len(lo_net) else np.nan,
                                  "max": float(lo_net.max()) if len(lo_net) else np.nan},
        }
    agg["per_book"] = per_book_agg
    cell["aggregate"] = agg

    short_med = agg["short_ann"]["median"]
    pair_med = agg["pair_ann_10_3"]["median"]
    mid_book = str(int(book_sizes[min(1, len(book_sizes) - 1)]))
    pair_net1 = agg["per_book"][mid_book]["pair_net_ann_by_borrow"]["0.010"]["median"]
    lo_net = agg["per_book"][mid_book]["long_only_net_ann"]["median"]
    dominated = bool(np.isfinite(short_med) and short_med > 0)
    if not np.isfinite(pair_net1) or not np.isfinite(lo_net):
        rel = "indeterminate"
    elif lo_net >= pair_net1:
        rel = "long_only_N_dominates_pair_at_1pct_borrow"
    else:
        rel = "pair_dominates_long_only_at_1pct_borrow"
    cell["short_side_verdict"] = {
        "bottomN_total_return_ann_median": short_med,
        "short_contribution_to_pair_ann_median": (-PAIR_SHORT_SHARE * short_med
                                                  if np.isfinite(short_med) else np.nan),
        "borrow_drag_1pct_annual_on_short_notional": 0.01 * PAIR_SHORT_SHARE,
        "bottomN_names_rallied_so_short_leg_lost_gross": dominated,
        "pair_vs_long_only_net_at_mid_book": rel,
        "interpretation": ("positive short_contribution means shorting the bottom-N "
                           "added pair return; when bottom-N names rallied, the short "
                           "leg is a drag before borrow and the long-only-N variant is "
                           "the retail-relevant comparison"),
    }
    cell["idiosyncratic_variance_disclosure"] = {
        "single_name_weight_of_book_long": PAIR_LONG_SHARE / n_pairs,
        "single_name_weight_of_book_short": PAIR_SHORT_SHARE / n_pairs,
        "statement": ("at N=%d a single long name is %.1f%% of book; period pair "
                      "returns are means of %d names per side, so idiosyncratic "
                      "single-name shocks dominate the per-period variance"
                      % (n_pairs, 100.0 * PAIR_LONG_SHARE / n_pairs, n_pairs)),
    }
    return cell


def run_concentrated_pair_grid(preds: dict, labels: dict[int, pd.DataFrame],
                               economics: dict,
                               open_wide: pd.DataFrame, raw_close: pd.DataFrame,
                               adv_millions: pd.DataFrame,
                               net_offset_grids: dict,
                               variants: tuple[str, ...] = CONCENTRATED_GRID_VARIANTS,
                               book_sizes: tuple[float, ...] = BOOK_SIZES) -> dict:
    """R3.5 orchestration: variant x N x rebalance-month concentrated-pair grid.

    Each cell is compared against the same-frequency full-decile net result
    from the T3 machinery (``net_offset_grids`` summary, matched frequencies:
    3mo->quarterly, 6mo->semi_annual, 9mo->semi_annual nearest, 12mo->annual).
    Variants outside the T3 cost-estimate set (e.g. price_only) get the same
    full-decile baseline computed on the fly with identical machinery.
    """
    cfg = retail_settings()
    fd_index = {}
    for r in net_offset_grids.get("summary", []):
        if r.get("matched_frequency"):
            fd_index[(r["variant"], int(r["horizon"]),
                      float(r["book_size_dollars"]))] = r
    extra_fd_costs: dict[tuple, dict] = {}

    def full_decile_baseline(variant: str, pred: pd.DataFrame, h: int,
                             book: float) -> dict | None:
        r = fd_index.get((variant, int(h), float(book)))
        if r:
            return {
                "frequency": r["frequency"],
                "full_decile_net_ann_median": r["median_net_annualized"],
                "full_decile_net_ann_min": r["min_net_annualized"],
                "full_decile_net_ann_max": r["max_net_annualized"],
                "full_decile_frac_offsets_net_positive":
                    r["frac_offsets_net_positive"],
            }
        # Variant not covered by the T3 cost run: compute the identical
        # matched-frequency full-decile economics directly.
        freq = HORIZON_MATCHED_FREQUENCY[int(h)]
        key = (variant, freq, float(book))
        if key not in extra_fd_costs:
            all_dates = pd.DatetimeIndex(sorted(pred["date"].unique()))
            extra_fd_costs[key] = estimate_retail_cost_drag(
                pred, all_dates, raw_close, adv_millions, freq, float(book))
        ce = extra_fd_costs[key]
        grids = (economics.get(variant, {}).get(str(int(h)), {})
                 .get("outcomes", {}).get("raw", {})
                 .get("nonoverlapping", {}).get("grids", []))
        deploy = ce["mean_deployment_fraction_vs_gross2"]
        drag = ce["annual_cost_drag_return"]
        nets = pd.Series([
            g["annualized_spread"] * deploy - drag
            for g in grids
            if np.isfinite(g["annualized_spread"]) and np.isfinite(deploy)
            and np.isfinite(drag)
        ], dtype=float).dropna()
        if nets.empty:
            return None
        return {
            "frequency": freq,
            "computed_for_variant_outside_t3_cost_set": True,
            "full_decile_net_ann_median": float(nets.median()),
            "full_decile_net_ann_min": float(nets.min()),
            "full_decile_net_ann_max": float(nets.max()),
            "full_decile_frac_offsets_net_positive": float((nets > 0).mean()),
        }

    cells = []
    for variant in variants:
        pred = preds[variant]
        for months, h in sorted(CONCENTRATED_MONTH_TO_HORIZON.items()):
            t0 = time.time()
            merged = merge_prediction_labels(pred, labels[int(h)])
            for n in CONCENTRATED_PAIR_COUNTS:
                cell = concentrated_grid_cell(merged, open_wide, int(h), int(n),
                                              raw_close, adv_millions, cfg,
                                              book_sizes)
                cell["variant"] = variant
                fd = {}
                for book in book_sizes:
                    base = full_decile_baseline(variant, pred, int(h), book)
                    if base:
                        fd[str(int(book))] = base
                cell["full_decile_comparison"] = {
                    "note": ("same-frequency full-decile 1x-long/1x-short book from "
                             "the T3 machinery; construction differs (market-neutral "
                             "deciles vs +7/13 net-long concentrated pair), so levels "
                             "are not directly fungible"),
                    "by_book": fd,
                }
                cells.append(cell)
            print(f"P43 stage: concentrated {variant} {months}m in "
                  f"{time.time() - t0:.1f}s", flush=True)
    mid_book = str(int(book_sizes[min(1, len(book_sizes) - 1)]))
    ranked = []
    for c in cells:
        if not c.get("available"):
            continue
        net = c["aggregate"]["per_book"][mid_book]["pair_net_ann_by_borrow"]["0.010"]["median"]
        ranked.append({"variant": c["variant"], "n_pairs": c["n_pairs"],
                       "rebalance_months": c["rebalance_months"],
                       "net_annualized_pair_at_1pct_borrow_median": net})
    ranked = [r for r in ranked if np.isfinite(
        r["net_annualized_pair_at_1pct_borrow_median"])]
    ranked.sort(key=lambda r: r["net_annualized_pair_at_1pct_borrow_median"],
                reverse=True)
    conclusion = {
        "certified_positive_net_alpha_any_cell": False,
        "certification_reason": ("no concentrated cell can be certified: offset-grid "
                                 "dispersion is wide, effective formation counts are "
                                 "single- to low-double-digit at 9-12m rebalancing, "
                                 "small-N idiosyncratic variance dominates, and no "
                                 "family-wise multiple-testing control is applied"),
        "n_cells_median_net_positive_at_1pct_borrow_descriptive": int(
            sum(r["net_annualized_pair_at_1pct_borrow_median"] > 0 for r in ranked)),
        "n_cells_evaluated": int(len(ranked)),
        "best_cell_by_median_net_at_mid_book_1pct_borrow": ranked[0] if ranked else None,
        "worst_cell_by_median_net_at_mid_book_1pct_borrow": ranked[-1] if ranked else None,
    }
    return {
        "spec": "P43-A1 + P43-A2 (A2 supersedes: 10:3 ratio, $8k ticket cap cancelled)",
        "construction": ("top-N score long / bottom-N score short, equal-weight "
                         "within side; long name = book x (10/13)/N, short name = "
                         "book x (3/13)/N; entered at formation, held to next "
                         "formation entry (open-to-open); terminal formation exits "
                         "on its label exit"),
        "pair_counts": list(CONCENTRATED_PAIR_COUNTS),
        "rebalance_months": sorted(CONCENTRATED_MONTH_TO_HORIZON),
        "variants": list(variants),
        "book_sizes": list(book_sizes),
        "borrow_rates_annual_on_short_notional": list(CONCENTRATED_BORROW_RATES),
        "cells": cells,
        "conclusion": conclusion,
    }


# ---------------------------------------------------------------------------
# Report orchestration and serialization


def _json_safe(x):
    if isinstance(x, dict):
        return {str(k): _json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_safe(v) for v in x]
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        return float(x) if np.isfinite(float(x)) else None
    if isinstance(x, (pd.Timestamp, datetime)):
        return x.isoformat()
    return x


def _pct(x, digits=2):
    if x is None or not np.isfinite(float(x)):
        return "NA"
    return f"{100.0 * float(x):.{digits}f}%"


def generate_markdown(report: dict) -> str:
    lines = []
    lines.append("# P4.3 long-horizon economics (validation-only)")
    lines.append("")
    lines.append(f"Generated: {report['generated_utc']}")
    lines.append("")
    lines.append("## Holdout truncation")
    lines.append("")
    lines.append("| horizon | usable feature dates | last usable | dropped |")
    lines.append("|---:|---:|---|---:|")
    for h in HORIZONS:
        tr = report["truncation_by_horizon"][str(h)]
        lines.append(f"| {h} | {tr['usable_n_feature_dates']} | {tr['usable_last_date']} | "
                     f"{tr['dropped_n_feature_dates']} ({tr['dropped_fraction']:.1%}) |")
    lines.append("")
    lines.append("## Annualized top-minus-bottom decile spreads")
    lines.append("")
    lines.append("Primary inference is the mean across non-overlapping offset grids; overlapping is secondary. "
                 "Units are arithmetic annualized simple-return fractions.")
    lines.append("")
    lines.append("| variant | horizon | raw overlap | raw nonoverlap grid mean | raw median grid t | non-overlapping n/grid | resid overlap | resid nonoverlap grid mean | resid median grid t |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for variant in report["variants"]:
        for h in HORIZONS:
            e = report["economics"][variant][str(h)]
            raw = e["outcomes"]["raw"]
            res = e["outcomes"]["industry_residual"]
            rag = raw["nonoverlapping"]["aggregate"]
            lines.append(
                f"| {variant} | {h} | {_pct(raw['overlapping']['annualized_spread'])} | "
                f"{_pct(rag['mean_of_grid_annualized_spreads'])} | "
                f"{rag['median_grid_tstat']:.2f} | "
                f"{rag['min_grid_n']}-{rag['max_grid_n']} | "
                f"{_pct(res['overlapping']['annualized_spread'])} | "
                f"{_pct(res['nonoverlapping']['aggregate']['mean_of_grid_annualized_spreads'])} | "
                f"{res['nonoverlapping']['aggregate']['median_grid_tstat']:.2f} |"
            )
    lines.append("")
    lines.append("## Long-only and short-leg decomposition (H1)")
    lines.append("")
    lines.append("H-period total returns are cumulative simple returns. Excess/contribution columns are arithmetic annualized, shown as overlapping / mean-across-non-overlapping-grids. Short contribution is negative bottom-decile excess: negative means shorting costs money versus that benchmark.")
    lines.append("")
    lines.append("| variant | horizon | benchmark | D10 total H | D1 total H | D10 excess ann. ov/nonov | D1 excess ann. | short contribution ann. ov/nonov | long med grid t | short med grid t |")
    lines.append("|---|---:|---|---:|---:|---:|---:|---:|---:|---:|")
    for variant in report["variants"]:
        for h in HORIZONS:
            dec = report["economics"][variant][str(h)].get("long_short_decomposition", {})
            totals = dec.get("raw_totals", {})
            d10t = totals.get("d10_top", {}).get("mean_horizon_total_return", np.nan)
            d1t = totals.get("d1_bottom", {}).get("mean_horizon_total_return", np.nan)
            for bname, b in dec.get("benchmarks", {}).items():
                lo = b["long_only_excess"]
                sc = b["short_leg_contribution"]
                lo_cell = f"{_pct(lo['overlapping']['annualized_spread'])} / {_pct(lo['nonoverlapping']['aggregate']['mean_of_grid_annualized_spreads'])}"
                sc_cell = f"{_pct(sc['overlapping']['annualized_spread'])} / {_pct(sc['nonoverlapping']['aggregate']['mean_of_grid_annualized_spreads'])}"
                lines.append(f"| {variant} | {h} | {bname} | {_pct(d10t)} | {_pct(d1t)} | {lo_cell} | "
                             f"{_pct(b['bottom_decile_excess_before_shorting']['annualized_excess'])} | {sc_cell} | "
                             f"{lo['nonoverlapping']['aggregate']['median_grid_tstat']:.2f} | "
                             f"{sc['nonoverlapping']['aggregate']['median_grid_tstat']:.2f} |")
    lines.append("")
    lines.append("## Beta and volatility exposure (H3)")
    lines.append("")
    lines.append("Per-decile trailing/forward beta and volatility are in the JSON. Endpoint deciles are summarized here; market residual is r - trailing-beta x SPY over the same holding window.")
    lines.append("")
    lines.append("| variant | horizon | D1 beta/vol | D10 beta/vol | beta imbalance D10/D1 | raw spread ann. | market-residual spread ann. | verdict |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---|")
    for variant in report["variants"]:
        for h in HORIZONS:
            bx = report["economics"][variant][str(h)].get("beta_vol_exposure", {})
            if not bx.get("available"):
                continue
            pr = {r["decile"]: r for r in bx["per_decile"]}
            mr = bx["market_only_residual_spread"]
            lines.append(f"| {variant} | {h} | {pr[1]['trailing_beta_120d_mean']:.2f}/{_pct(pr[1]['trailing_vol_120d_ann_mean'],0)} | "
                         f"{pr[10]['trailing_beta_120d_mean']:.2f}/{_pct(pr[10]['trailing_vol_120d_ann_mean'],0)} | "
                         f"{bx['long_short_trailing_beta_imbalance_ratio_d10_over_d1']:.2f} | "
                         f"{_pct(bx['raw_horizon_spread_for_comparison'] * annualization_scale(h))} | "
                         f"{_pct(mr['annualized_spread'])} | {bx['beta_verdict']} |")
    lines.append("")
    lines.append("## Accrual curves with block-bootstrap uncertainty (M2)")
    lines.append("")
    lines.append("Cumulative top-minus-bottom spread on the common 252d-usable formation dates; intervals are circular moving-block bootstrap percentile intervals and are not certified confidence intervals under overlap.")
    lines.append("")
    lines.append("| variant | horizon | mean cumulative spread | 95% block-bootstrap interval | frac positive |")
    lines.append("|---|---:|---:|---:|---:|")
    for variant in report["variants"]:
        for row in report.get("accrual_curves", {}).get(variant, []):
            if not row.get("available"):
                continue
            lines.append(f"| {variant} | {row['horizon']} | {_pct(row['mean_cumulative_spread'])} | "
                         f"[{_pct(row['ci95_low'])}, {_pct(row['ci95_high'])}] | {row['frac_positive']:.2f} |")
    lines.append("")
    lines.append("## Regime sensitivity (M4)")
    lines.append("")
    lines.append("| variant | horizon | full raw ann. | ex-2020 raw ann. | ex-2020 frac positive | full resid ann. | ex-2020 resid ann. |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for variant in report["variants"]:
        for h in HORIZONS:
            oc = report["economics"][variant][str(h)]["outcomes"]
            rr = oc["raw"]["regime_sensitivity"]["exclude_2020_formation_year"]
            ri = oc["industry_residual"]["regime_sensitivity"]["exclude_2020_formation_year"]
            lines.append(f"| {variant} | {h} | {_pct(rr['full_sample_annualized_spread'])} | {_pct(rr['annualized_spread'])} | "
                         f"{rr['frac_positive']:.2f} | {_pct(ri['full_sample_annualized_spread'])} | {_pct(ri['annualized_spread'])} |")
    lines.append("")
    lines.append("Rolling three-year raw annualized spreads (formation-year windows):")
    lines.append("")
    windows = []
    for variant in report["variants"]:
        rws = report["economics"][variant]["252"]["outcomes"]["raw"]["regime_sensitivity"]["rolling_3y_windows"]
        for w in rws:
            if w["formation_years"] not in windows:
                windows.append(w["formation_years"])
    lines.append("| variant | horizon | " + " | ".join(windows) + " |")
    lines.append("|---|---:|" + "---:|" * len(windows))
    for variant in report["variants"]:
        for h in HORIZONS:
            rws = report["economics"][variant][str(h)]["outcomes"]["raw"]["regime_sensitivity"]["rolling_3y_windows"]
            mp = {w["formation_years"]: w["annualized_spread"] for w in rws}
            lines.append(f"| {variant} | {h} | " + " | ".join(_pct(mp.get(w, np.nan)) for w in windows) + " |")
    lines.append("")
    lines.append("## Endpoint accrual-ratio diagnostic retained from R3.2")
    lines.append("")
    lines.append("| variant | horizon | annualized 5d spread | annualized long spread | long/5d ratio | classification |")
    lines.append("|---|---:|---:|---:|---:|---|")
    for variant in report["variants"]:
        for h in HORIZONS:
            a = report["accrual"][variant][str(h)]
            ratio = a["long_over_5d_annualized_ratio"]
            lines.append(f"| {variant} | {h} | {_pct(a['annualized_5d_spread'])} | "
                         f"{_pct(a['long_horizon_annualized_spread'])} | "
                         f"{ratio:.2f} | {a['classification']} |")
    lines.append("")
    lines.append("## Cost-adjusted retail economics")
    lines.append("")
    lines.append("Net uses raw annualized spread scaled by capped-ticket deployment minus annual cost drag, before borrow. "
                 "This is a long-short implementation, not the default retail object; borrow scenarios follow below. "
                 "The frequency marked * is the nearest holding-period-consistent frequency (189d has no exact match).")
    lines.append("")
    lines.append("| variant | horizon | frequency | book | gross raw ann. | deployment | cost drag | net ann. | annual turnover |")
    lines.append("|---|---:|---|---:|---:|---:|---:|---:|---:|")
    for row in report["net_cost_rows"]:
        star = "*" if row["matched_frequency"] else ""
        lines.append(f"| {row['variant']} | {row['horizon']} | {row['frequency']}{star} | "
                     f"${row['book_size_dollars']/1000:.0f}k | {_pct(row['gross_raw_annualized_spread'])} | "
                     f"{row['deployment']:.3f} | {_pct(row['annual_cost_drag_return'])} | "
                     f"{_pct(row['net_annualized_spread'])} | {row['annual_turnover_total_traded_per_book']:.2f}x |")
    lines.append("")
    lines.append("## Single-calendar net-by-offset-grid dispersion (H2a)")
    lines.append("")
    lines.append("Holding-period-matched frequencies only. Each row summarizes all alternative non-overlapping entry offsets; they are alternative partitions, not additional non-overlapping replications. Every per-offset net number is retained in JSON `net_offset_grids.detailed`.")
    lines.append("")
    lines.append("| variant | horizon | frequency | book | gross min/median/max | net min/median/max | frac offsets net positive |")
    lines.append("|---|---:|---|---:|---:|---:|---:|")
    for row in report.get("net_offset_grids", {}).get("summary", []):
        if not row.get("matched_frequency"):
            continue
        gcell = "/".join(_pct(row[k]) for k in ["min_gross_annualized_deployed", "median_gross_annualized_deployed", "max_gross_annualized_deployed"])
        ncell = "/".join(_pct(row[k]) for k in ["min_net_annualized", "median_net_annualized", "max_net_annualized"])
        lines.append(f"| {row['variant']} | {row['horizon']} | {row['frequency']} | ${row['book_size_dollars']/1000:.0f}k | "
                     f"{gcell} | {ncell} | {row['frac_offsets_net_positive']:.2f} |")
    lines.append("")
    lines.append("Calendar long-short borrow sensitivity (matched frequencies; short notional approximated by measured deployment):")
    lines.append("")
    lines.append("| variant | horizon | frequency | book | net ann. borrow 0% / 0.5% / 1% / 3% |")
    lines.append("|---|---:|---|---:|---:|")
    for row in report["net_cost_rows"]:
        if not row["matched_frequency"]:
            continue
        bs = row.get("borrow_scenarios", {})
        if not bs:
            continue
        cell = " / ".join(_pct(bs[k]["net_annualized_spread"]) for k in ["0.000", "0.005", "0.010", "0.030"])
        lines.append(f"| {row['variant']} | {row['horizon']} | {row['frequency']} | ${row['book_size_dollars']/1000:.0f}k | {cell} |")
    lines.append("")
    lines.append("## Simplified staggered-cohort ladder implementation (H2b)")
    lines.append("")
    lines.append("Weekly cohorts are held approximately H trading days, receive equal side capital per cohort, and overlapping names are netted before charging retail costs on aggregate net weight changes. Endpoint formation/liquidation is included. This remains an approximation: weights do not drift inside cohorts and weekly roll dates proxy exact expiry.")
    lines.append("")
    lines.append("| variant | horizon | implementation | book | gross ann. | trading cost ann. | net ann. borrow 0% / 0.5% / 1% / 3% | turnover ann. |")
    lines.append("|---|---:|---|---:|---:|---:|---:|---:|")
    for sim in report.get("staggered_ladders", []):
        if not sim.get("available"):
            continue
        bs = sim["borrow_scenarios"]
        netcell = " / ".join(_pct(bs[k]["net_annualized_return"]) for k in ["0.000", "0.005", "0.010", "0.030"])
        lines.append(f"| {sim['variant']} | {sim['horizon']} | {sim['mode']} | ${sim['book_size_dollars']/1000:.0f}k | "
                     f"{_pct(sim['gross_annualized_return'])} | {_pct(sim['transaction_cost_annualized'])} | {netcell} | "
                     f"{sim['turnover_annualized_total_traded_per_book']:.2f}x |")
    lines.append("")
    lines.append("## Endpoint and weight-drift cost accounting (M1)")
    lines.append("")
    lines.append("Steady-state calendar cost excludes endpoints by construction; formation and liquidation costs are explicit below. Drift is a first-order target-weight displacement bound, not a financing simulation.")
    lines.append("")
    lines.append("| variant | frequency | book | steady cost ann. | formation | liquidation | endpoint-inclusive sample cost ann. | mean/max drift bound |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for variant in ["baseline", "fund_only"]:
        for freq in REBALANCE_PERIODS_PER_YEAR:
            for book in BOOK_SIZES:
                ce = report["cost_estimates"][variant][freq][str(int(book))]
                wd = ce["weight_drift_first_order_bound"]
                lines.append(f"| {variant} | {freq} | ${book/1000:.0f}k | {_pct(ce['annual_cost_drag_return'])} | "
                             f"{_pct(ce['initial_formation_cost_return'],3)} | {_pct(ce['final_liquidation_cost_return'],3)} | "
                             f"{_pct(ce['endpoint_inclusive_sample_annual_cost_drag_return'])} | "
                             f"{_pct(wd['mean_per_rebalance_per_book'],2)}/{_pct(wd['max_per_rebalance_per_book'],2)} |")
    lines.append("")
    lines.append("## Per-year raw annualized spread regimes")
    lines.append("")
    lines.append("These are overlapping formation-year means and do not constitute non-overlapping observations.")
    for variant in report["variants"]:
        lines.append("")
        lines.append(f"### {variant}")
        lines.append("| horizon | " + " | ".join(str(y) for y in report["regime_years"]) + " |")
        lines.append("|---:|" + "---:|" * len(report["regime_years"]))
        for h in HORIZONS:
            by = report["economics"][variant][str(h)]["outcomes"]["raw"]["by_year_annualized_spread"]
            vals = [_pct(by.get(str(y), np.nan)) for y in report["regime_years"]]
            lines.append(f"| {h} | " + " | ".join(vals) + " |")
    lines.append("")
    lines.append("## Concentrated-pair grid — R3.5 (amendments A1/A2)")
    lines.append("")
    cp = report.get("concentrated_pairs", {})
    cells = [c for c in cp.get("cells", []) if c.get("available")]
    if cells:
        lines.append("Construction: top-N scores long / bottom-N scores short, equal-weight within side. "
                     "A2 sizing: long name = book x (10/13)/N, short name = book x (3/13)/N "
                     "(gross 1.0x book, net long +7/13 ~ +0.538). The $8,000 ticket cap is "
                     "CANCELLED — no cap compliance applies. Positions are held open-to-open "
                     "to the next formation entry; each schedule's terminal formation exits on "
                     "its label exit. Offset grids are alternative calendar paths, not "
                     "independent replications.")
        lines.append("")
        lines.append("Gross annualized side returns (median across offset schedules; pair is the 10:3 book):")
        lines.append("")
        lines.append("| variant | rebal months | N | long ann. med | bottom-N ann. med | pair 10:3 ann. med [min/max] | 1:1 L-S ann. med | med pair t | periods/grid | pair per-period std ann. | worst period | turnover ann. | rank churn |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for c in cells:
            a = c["aggregate"]
            pb = a["per_book"]
            mid = pb[sorted(pb, key=int)[min(1, len(pb) - 1)]]
            pa = a["pair_ann_10_3"]
            lines.append(
                f"| {c['variant']} | {c['rebalance_months']} | {c['n_pairs']} | "
                f"{_pct(a['long_ann']['median'])} | {_pct(a['short_ann']['median'])} | "
                f"{_pct(pa['median'])} [{_pct(pa['min'])}/{_pct(pa['max'])}] | "
                f"{_pct(a['long_minus_short_ann_1_1']['median'])} | "
                f"{a['pair_t_median']:.2f} | {a['n_periods_min']}-{a['n_periods_max']} | "
                f"{_pct(a['pair_period_std_ann_equiv_median'],0)} | "
                f"{_pct(a['worst_period_pair_return'])} | "
                f"{mid['annual_turnover_median']:.2f}x | {mid['mean_rank_churn_median']:.2f} |")
        lines.append("")
        lines.append("Net annualized pair return after exact retail costs at 1% borrow "
                     "(median across offsets; borrow drag = rate x 3/13 of book):")
        lines.append("")
        books = sorted({int(b) for c in cells for b in c["aggregate"]["per_book"]})
        hdr = "| variant | rebal months | N |" + "".join(f" net@{b//1000}k med [min/max] |" for b in books)
        lines.append(hdr)
        lines.append("|---|---:|---:|" + "---:|" * len(books))
        for c in cells:
            row = f"| {c['variant']} | {c['rebalance_months']} | {c['n_pairs']} |"
            for b in books:
                nets = c["aggregate"]["per_book"][str(b)]["pair_net_ann_by_borrow"]["0.010"]
                row += f" {_pct(nets['median'])} [{_pct(nets['min'])}/{_pct(nets['max'])}] |"
            lines.append(row)
        lines.append("")
        lines.append("Borrow sensitivity of the pair (net annualized, median across offsets, mid book):")
        lines.append("")
        mid_b = str(books[min(1, len(books) - 1)])
        lines.append("| variant | rebal months | N | net borrow 0.5% | net borrow 1% | net borrow 3% | short-ann med | short contribution ann. med |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        for c in cells:
            nets = c["aggregate"]["per_book"][mid_b]["pair_net_ann_by_borrow"]
            sv = c["short_side_verdict"]
            lines.append(
                f"| {c['variant']} | {c['rebalance_months']} | {c['n_pairs']} | "
                f"{_pct(nets['0.005']['median'])} | {_pct(nets['0.010']['median'])} | "
                f"{_pct(nets['0.030']['median'])} | "
                f"{_pct(sv['bottomN_total_return_ann_median'])} | "
                f"{_pct(sv['short_contribution_to_pair_ann_median'])} |")
        lines.append("")
        lines.append("Long-only-N retail-relevant comparison (full book in top-N, no borrow), "
                     "net annualized median across offsets:")
        lines.append("")
        lines.append("| variant | rebal months | N | long gross ann. med |" +
                     "".join(f" long-only net@{b//1000}k |" for b in books) +
                     " pair net mid-book | full-decile net mid-book | verdict |")
        lines.append("|---|---:|---:|---:|" + "---:|" * len(books) + "---:|---:|---|")
        for c in cells:
            agg = c["aggregate"]
            row = (f"| {c['variant']} | {c['rebalance_months']} | {c['n_pairs']} | "
                   f"{_pct(agg['long_ann']['median'])} |")
            for b in books:
                row += f" {_pct(agg['per_book'][str(b)]['long_only_net_ann']['median'])} |"
            pair_net = agg["per_book"][mid_b]["pair_net_ann_by_borrow"]["0.010"]["median"]
            fdc = c.get("full_decile_comparison", {}).get("by_book", {}).get(mid_b, {})
            row += (f" {_pct(pair_net)} | "
                    f"{_pct(fdc.get('full_decile_net_ann_median', np.nan))} | "
                    f"{c['short_side_verdict']['pair_vs_long_only_net_at_mid_book']} |")
            lines.append(row)
        lines.append("")
        lines.append("Honest-inference notes for concentrated cells:")
        lines.append("")
        lines.append("- At N=5 a single long name is ~15.4% of book; per-period pair returns are "
                     "means of N names per side, so single-name idiosyncratic shocks dominate. "
                     "The per-period std and worst-period columns above quantify this directly.")
        lines.append("- Effective formation counts per offset schedule are the periods/grid "
                     "column: ~25-30 at 3 months, ~5-7 at 12 months — descriptive, not certified.")
        lines.append("- 'short contribution' negative means shorting the bottom-N names lost "
                     "gross return before borrow; where the long-only-N net exceeds the pair "
                     "net, the verdict column says so explicitly.")
        concl = cp.get("conclusion", {})
        best = concl.get("best_cell_by_median_net_at_mid_book_1pct_borrow") or {}
        worst = concl.get("worst_cell_by_median_net_at_mid_book_1pct_borrow") or {}
        lines.append(f"- Certified-positive net alpha in any concentrated cell: "
                     f"**{bool(concl.get('certified_positive_net_alpha_any_cell', False))}** "
                     f"({concl.get('n_cells_median_net_positive_at_1pct_borrow_descriptive', 0)}"
                     f"/{concl.get('n_cells_evaluated', 0)} cells descriptively median-net-positive at 1% borrow).")
        if best:
            lines.append(f"- Best cell: {best.get('variant')} N={best.get('n_pairs')} "
                         f"{best.get('rebalance_months')}m net "
                         f"{_pct(best.get('net_annualized_pair_at_1pct_borrow_median', np.nan))} "
                         f"(net-long +0.54 book; total return incl. market beta, not alpha); "
                         f"worst: {worst.get('variant')} N={worst.get('n_pairs')} "
                         f"{worst.get('rebalance_months')}m net "
                         f"{_pct(worst.get('net_annualized_pair_at_1pct_borrow_median', np.nan))}.")
        lines.append(f"- {concl.get('certification_reason', '')}")
        lines.append("")

    lines.append("## Investable-economics conclusion")
    lines.append("")
    ic = report.get("investable_conclusion", {})
    best = ic.get("best_observed_ladder_before_inference") or {}
    lines.append(f"- Certified-positive investable economics: **{bool(ic.get('certified_positive_investable_economics', False))}**.")
    if best:
        lines.append(f"- Best descriptive ladder before inference: {best.get('variant')} {best.get('horizon')}d {best.get('mode')} "
                     f"at ${best.get('book_size_dollars', 0)/1000:.0f}k, net {_pct(best.get('net_annualized_return', np.nan))} annualized.")
    lines.append(f"- {ic.get('static_premium_conclusion', 'data do not demonstrate stable positive long-horizon fundamental premium')}.")
    lines.append(f"- Certification limitation: {ic.get('certification_reason', '')}")
    lines.append("")
    lines.append("## Honest caveats (R3.4)")
    lines.append("")
    for c in report["caveats"]:
        lines.append(f"- {c}")
    lines.append("")
    return "\n".join(lines)


def run_measurement(out_dir: str | Path = "data/output/statarb",
                    config_path: str | Path = "config/statarb.yaml",
                    rebuild_labels: bool = False) -> dict:
    """Run the complete P4.3 measurement and write JSON/Markdown reports."""
    out_dir = Path(out_dir)
    cfg = load_config(config_path)
    panel = load_or_fetch_panel(cfg)
    members = pd.read_parquet(out_dir / cfg["paths"]["universe"])
    classification = load_sic_classification()
    label_paths = ensure_long_horizon_labels(
        out_dir, panel, members, classification, rebuild=rebuild_labels)

    labels = {}
    for h, p in label_paths.items():
        lab = pd.read_parquet(p)
        lab["date"] = pd.to_datetime(lab["date"]).astype("datetime64[ns]")
        labels[h] = lab
    labels5 = pd.read_parquet(out_dir / cfg["paths"]["labels_5d"])
    accrual_labels = {5: labels5}
    for h, key in [(10, "labels_10d"), (20, "labels_20d")]:
        accrual_labels[h] = pd.read_parquet(out_dir / cfg["paths"][key])
    # labels_40d was not part of the original aux set; build it in memory with
    # the identical alignment kernel rather than writing a non-report artifact.
    accrual_labels[40] = build_horizon_label_frame(panel, 40)
    for h in HORIZONS:
        accrual_labels[h] = labels[h]

    preds = {name: load_prediction_cache(out_dir / fn) for name, fn in PREDICTION_FILES.items()}
    pred_date_union = sorted(set().union(*[set(p["date"]) for p in preds.values()]))

    # Beta/vol diagnostics are variant-independent price objects, computed once
    # per horizon and then cut by each variant's decile membership.  Restricting
    # the expensive frame to cached prediction dates avoids material 2012-2016
    # rows that can never enter validation economics.
    exposures = {}
    spy_fwds = {}
    market_ticker = cfg.get("flight", {}).get("market_ticker", "SPY")
    beta_window = int(cfg.get("labels", {}).get("sensitivity_beta_window", 120))
    for h in HORIZONS:
        t0 = time.time()
        lab_exp = labels[h][labels[h]["date"].isin(pred_date_union)].copy()
        exposures[h] = beta_volatility_frame(lab_exp, panel, market_ticker, beta_window)
        spy_fwds[h] = spy_horizon_returns(labels[h], panel, market_ticker)
        print(f"P43 stage: beta/vol frame {h}d in {time.time() - t0:.1f}s", flush=True)

    economics: dict[str, dict] = {}
    accrual: dict[str, dict] = {}
    usable_dates_store: dict[str, dict[int, pd.DatetimeIndex]] = {}
    for variant, pred in preds.items():
        economics[variant] = {}
        accrual[variant] = {}
        usable_dates_store[variant] = {}
        for h in HORIZONS:
            t0 = time.time()
            ev = evaluate_prediction_horizon(pred, labels[h], h,
                                             exposure=exposures[h], spy_fwd=spy_fwds[h])
            print(f"P43 stage: economics {variant} {h}d in {time.time() - t0:.1f}s", flush=True)
            merged = ev["merged"]
            summ = ev["summary"]
            economics[variant][str(h)] = summ
            common_dates = pd.DatetimeIndex(sorted(merged["date"].unique()))
            usable_dates_store[variant][h] = common_dates
            raw_ann = summ["outcomes"]["raw"]["overlapping"]["annualized_spread"]
            accrual[variant][str(h)] = accrual_decomposition(
                pred, labels5, common_dates, raw_ann, h)
            del merged, ev

    # M2 accrual curves: all horizons are restricted to the longest-horizon
    # usable formation dates for each variant, avoiding endpoint/sample mixing.
    accrual_curves = {}
    for variant, pred in preds.items():
        common252 = usable_dates_store[variant][252]
        accrual_curves[variant] = accrual_curve_with_uncertainty(
            pred, accrual_labels, common252)

    truncation_by_horizon = {}
    for h in HORIZONS:
        # Use baseline because all caches share the certified prediction-date grid.
        truncation_by_horizon[str(h)] = economics["baseline"][str(h)]["truncation"]

    # Cost estimates are frequency/variant/book objects independent of horizon;
    # net rows then pair them with every horizon and disclose the nearest match.
    raw_close = pivot(panel, "RawClose") if "RawClose" in panel.columns else pivot(panel, "Close")
    adv_millions = (raw_close * pivot(panel, "Volume")).rolling(20, min_periods=20).median() / 1e6
    raw_close = raw_close.ffill()
    adv_millions = adv_millions.ffill()
    cost_estimates = {}
    for variant in ["baseline", "fund_only"]:
        pred = preds[variant]
        all_dates = pd.DatetimeIndex(sorted(pred["date"].unique()))
        cost_estimates[variant] = {}
        for freq in REBALANCE_PERIODS_PER_YEAR:
            cost_estimates[variant][freq] = {}
            for book in BOOK_SIZES:
                t0 = time.time()
                cost_estimates[variant][freq][str(int(book))] = estimate_retail_cost_drag(
                    pred, all_dates, raw_close, adv_millions, freq, book)
                print(f"P43 stage: calendar cost {variant} {freq} ${int(book/1000)}k in {time.time() - t0:.1f}s", flush=True)

    net_cost_rows = []
    for variant in ["baseline", "fund_only"]:
        for h in HORIZONS:
            gross = economics[variant][str(h)]["outcomes"]["raw"]["overlapping"]["annualized_spread"]
            for freq in REBALANCE_PERIODS_PER_YEAR:
                for book in BOOK_SIZES:
                    ce = dict(cost_estimates[variant][freq][str(int(book))])
                    deploy = ce["mean_deployment_fraction_vs_gross2"]
                    drag = ce["annual_cost_drag_return"]
                    gross_deployed = gross * deploy if np.isfinite(gross) and np.isfinite(deploy) else np.nan
                    net = gross_deployed - drag if np.isfinite(gross_deployed) and np.isfinite(drag) else np.nan
                    borrow_scen = {}
                    for br in (0.0, 0.005, 0.01, 0.03):
                        borrow_drag = br * deploy if np.isfinite(deploy) else np.nan
                        borrow_scen[f"{br:.3f}"] = {
                            "borrow_rate_annual_on_short_notional": br,
                            "borrow_cost_annualized": borrow_drag,
                            "net_annualized_spread": net - borrow_drag if np.isfinite(net) and np.isfinite(borrow_drag) else np.nan,
                        }
                    net_cost_rows.append({
                        "variant": variant,
                        "horizon": int(h),
                        "frequency": freq,
                        "matched_frequency": bool(freq == HORIZON_MATCHED_FREQUENCY[h]),
                        "book_size_dollars": float(book),
                        "gross_raw_annualized_spread": gross,
                        "deployment": deploy,
                        "gross_deployed_annualized_spread": gross_deployed,
                        "annual_cost_drag_return": drag,
                        "net_annualized_spread": net,
                        "borrow_scenarios": borrow_scen,
                        "annual_turnover_total_traded_per_book": ce["annual_turnover_total_traded_per_book"],
                        "mean_rank_churn_per_rebalance": ce["mean_rank_churn_per_rebalance"],
                    })

    net_offset_grids = net_offset_grid_analysis(economics, cost_estimates)

    # R3.5 concentrated-pair grid (amendments A1/A2): N x rebalance-month cells
    # on baseline/price_only/fund_only, 10:3 sizing, no ticket cap.  Runs after
    # net_offset_grids so each cell cites the same-frequency full-decile net.
    open_wide = pivot(panel, "Open")
    concentrated_pairs = run_concentrated_pair_grid(
        preds, labels, economics, open_wide, raw_close, adv_millions,
        net_offset_grids)

    # H2(b): the implementable object is a staggered ladder, not a single
    # Cartesian horizon/frequency pair.  Simulate both long-only and long-short
    # implementations explicitly; neither is silently privileged as "the" object.
    ladder_rows = []
    for variant in ["baseline", "fund_only"]:
        pred = preds[variant]
        for h in HORIZONS:
            for mode in ["long_only", "long_short"]:
                t0 = time.time()
                for book in BOOK_SIZES:
                    sim = simulate_staggered_ladder(
                        pred, labels[h], h, raw_close, adv_millions, book, mode=mode)
                    sim["variant"] = variant
                    ladder_rows.append(sim)
                print(f"P43 stage: ladder {variant} {h}d {mode} in {time.time() - t0:.1f}s", flush=True)

    years = sorted({int(y) for variant in economics for h in economics[variant]
                    for y in economics[variant][h]["outcomes"]["raw"]["by_year_annualized_spread"]})
    positive_ladders = []
    best_ladder = None
    for sim in ladder_rows:
        if not sim.get("available"):
            continue
        net = sim["borrow_scenarios"]["0.010"]["net_annualized_return"] if sim["mode"] == "long_short" else sim["net_annualized_no_borrow"]
        rec = {"variant": sim["variant"], "horizon": sim["horizon"], "mode": sim["mode"],
               "book_size_dollars": sim["book_size_dollars"], "net_annualized_return": net}
        if net > 0:
            positive_ladders.append(rec)
        if best_ladder is None or net > best_ladder["net_annualized_return"]:
            best_ladder = rec
    investable_conclusion = {
        "certified_positive_investable_economics": False,
        "best_observed_ladder_before_inference": best_ladder,
        "n_positive_ladder_configurations_descriptive": len(positive_ladders),
        "positive_ladder_configurations_descriptive": positive_ladders,
        "certification_reason": "even descriptively positive ladder means are not certified: formation-window count is low, offset/window dispersion is material, no family-wise control is applied, and weight drift/financing approximations remain",
        "static_premium_conclusion": "data do not demonstrate stable positive long-horizon fundamental premium",
    }
    caveats = [
        "Long-horizon inference is inherently low-power: the 2017-2024 validation span contains only about seven non-overlapping annual observations at the 12m horizon, and the cross-sectional width does not cure the thin time dimension.",
        "Multiple variants, horizons, rebalancing frequencies, implementations, and book sizes are examined; no family-wise multiple-testing control is applied, so isolated large t-statistics must not be interpreted as certified significance.",
        "Raw long-horizon top-minus-bottom returns include beta, industry, and static-factor/characteristic exposure. They are not necessarily alpha; long-only benchmark excess, market-only residual, and industry-residual results are reported separately.",
        "Long-short is only one implementation. Bottom-decile positive benchmark-relative performance makes the short leg a cost, not a source of profit, in several important configurations.",
        "The industry-residual column uses the shared P4.1 industry/sector/global fallback neutralization groups, exactly as in the label-ranking machinery; it is not a full factor model residual and does not remove within-industry beta tilt.",
        "The 2017-2024 validation window includes a strong quality/growth regime. Per-year, ex-2020, and rolling three-year rows are overlapping formation-window evidence, not non-overlapping samples.",
        "Arithmetic annualization (mean H-day spread times 252/H) is used for comparability and accrual accounting; it is not a compounded portfolio return and ignores financing, margin, tax, and implementation constraints.",
        "Cost estimates use decision-date raw closes rather than exact next-open executions and exclude market impact beyond the AM21 half-spread proxy. Steady-state cost excludes endpoints; initial formation and final liquidation are separately disclosed. The ladder includes weekly netted entries/exits and final liquidation.",
        "Short implementations include no borrow in the base cost model; 0%, 0.5%, 1%, and 3% annual borrow-on-short-notional scenarios are separately tabulated. Margin interest and borrow recall/locate risk remain excluded.",
        "Weights drift with prices between rebalances. A first-order displacement bound is reported for calendar schedules; the ladder fixes cohort weights internally and discloses rather than hides this approximation.",
        "The $8,000 per-name ticket cap can reduce gross deployment when a decile is small; net rows scale gross spread by measured deployment rather than assuming unused capital earns the spread. For the concentrated-pair grid (R3.5) the cap is CANCELLED per amendment A2 and no cap applies there.",
        "Concentrated-pair cells are net-long +7/13 of book (~+0.54), not market-neutral: raw pair returns embed market beta as well as any selection effect, and the 10:3 asymmetry was chosen because the short leg has no demonstrated selection value.",
        "Concentrated-pair inference is weak by construction: at N=5 a single long name is ~15.4% of book and each period return is a mean of only 5 names per side, so single-name idiosyncratic shocks dominate; per-period standard deviation and worst-period losses are reported per cell, and offset-grid dispersion is the honest path-uncertainty object.",
        "Concentrated-pair effective samples are tiny at slow rebalancing: roughly 25-30 formations per offset schedule at 3 months down to roughly 5-7 at 12 months. Median/min/max across offset grids are descriptive, not certified intervals.",
        "Concentrated-pair holding returns are open-to-open to the next formation entry; the terminal formation of each schedule exits on its label exit, and the secondary label-convention series is reported alongside for continuity.",
        "Concentrated-pair borrow uses the constant 3/13-of-book short notional at 0.5/1/3% annual scenarios; real borrow on small concentrated books can spike or fail to locate in hard-to-borrow names, which is not modeled.",
        "Concentrated-pair annualization uses nominal 252/H periods-per-year, but realized formation-to-formation gaps run ~5-11% longer than H (calendar-stepped non-overlapping grids), so headline annualized nets are ~5-10% above a per-actual-year figure in both return and cost terms; signs and rankings are unaffected and the same-frequency full-decile comparison mildly favors the pair.",
        "Static-premium conclusion: data do not demonstrate stable positive long-horizon fundamental premium.",
    ]
    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "spec": "docs/tasks/P4.3_long_horizon.md",
        "horizons": list(HORIZONS),
        "variants": list(PREDICTION_FILES),
        "prediction_files": PREDICTION_FILES,
        "holdout_start": str(HOLDOUT_START.date()),
        "annualization": "arithmetic mean H-day spread times 252/H",
        "truncation_by_horizon": truncation_by_horizon,
        "economics": economics,
        "accrual": accrual,
        "accrual_curves": accrual_curves,
        "cost_estimates": cost_estimates,
        "net_cost_rows": net_cost_rows,
        "net_offset_grids": net_offset_grids,
        "concentrated_pairs": concentrated_pairs,
        "staggered_ladders": ladder_rows,
        "investable_conclusion": investable_conclusion,
        "regime_years": years,
        "caveats": caveats,
    }
    safe = _json_safe(report)
    json_path = out_dir / "longhorizon43_report.json"
    md_path = out_dir / "longhorizon43_report.md"
    json_path.write_text(json.dumps(safe, indent=2), encoding="utf-8")
    md_path.write_text(generate_markdown(report), encoding="utf-8")
    return safe


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="P4.3 long-horizon economics measurement")
    ap.add_argument("--out-dir", default="data/output/statarb")
    ap.add_argument("--config", default="config/statarb.yaml")
    ap.add_argument("--rebuild-labels", action="store_true")
    args = ap.parse_args(argv)
    rep = run_measurement(args.out_dir, args.config, rebuild_labels=args.rebuild_labels)
    print(json.dumps({
        "json": str(Path(args.out_dir) / "longhorizon43_report.json"),
        "md": str(Path(args.out_dir) / "longhorizon43_report.md"),
        "variants": rep["variants"],
        "horizons": rep["horizons"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
