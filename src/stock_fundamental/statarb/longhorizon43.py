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
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from .decomp42 import assign_deciles
from .experiments import half_spread_bps, retail_event_cost_details, retail_settings
from .groups import resolve_groups
from .labels import _forward_ret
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
            "interpretation": "offset grids are alternative partitions, not independent replications"}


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


def evaluate_prediction_horizon(pred: pd.DataFrame, labels: pd.DataFrame,
                                horizon: int) -> dict:
    """Raw and industry-residual decile economics for one variant x horizon."""
    merged = merge_prediction_labels(pred, labels)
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
        }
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
            "turnover_total_traded_per_book": float(delta.abs().sum()),
            "long_rank_churn": float(long_churn),
            "short_rank_churn": float(short_churn),
            "mean_rank_churn": float(np.nanmean([long_churn, short_churn])),
            "delta": delta,
        })
    return {"rows": rows,
            "mean_turnover_per_rebalance": float(np.mean([r["turnover_total_traded_per_book"] for r in rows])) if rows else np.nan,
            "mean_rank_churn": float(np.mean([r["mean_rank_churn"] for r in rows])) if rows else np.nan}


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
        try:
            px_row = raw_close.loc[d]
        except Exception:
            px_row = pd.Series(dtype=float)
        try:
            adv_row = adv_millions.loc[d]
        except Exception:
            adv_row = pd.Series(dtype=float)
        cost = 0.0
        commission = spread = regulatory = 0.0
        traded_notional = 0.0
        n_events = 0
        for t, signed_weight in row["delta"].items():
            if not np.isfinite(signed_weight) or signed_weight == 0:
                continue
            px = float(px_row.get(t, np.nan))
            adv = float(adv_row.get(t, np.nan))
            total_events += 1
            if not np.isfinite(px) or px <= 0:
                # Conservative 1%-of-value commission fallback plus floor spread;
                # production universe rows almost never enter this branch.
                notional = abs(float(signed_weight)) * float(book_size)
                c = 0.01 * notional
                sp = notional * half_spread_bps(0.1, cfg) / 1e4
                cost += (c + sp) / float(book_size)
                commission += c
                spread += sp
                traded_notional += notional
                missing_price_events += 1
                n_events += 1
                continue
            if not np.isfinite(adv) or adv <= 0:
                adv = 0.1
                missing_adv_events += 1
            ev = retail_event_cost_details(float(signed_weight), px, adv, cfg,
                                           book_size_dollars=float(book_size))
            cost += float(ev["cost_return"])
            commission += float(ev["commission_usd"])
            spread += float(ev["spread_usd"])
            regulatory += float(ev["sec_fee_usd"] + ev["taf_usd"] + ev["cat_fee_usd"])
            traded_notional += float(ev["notional_usd"])
            n_events += 1
        cost_rows.append({"date": d, "cost_return": cost, "n_events": n_events,
                          "traded_notional": traded_notional,
                          "commission_usd": commission, "spread_usd": spread,
                          "regulatory_usd": regulatory})
    per_year = REBALANCE_PERIODS_PER_YEAR[frequency]
    mean_cost = float(np.mean([r["cost_return"] for r in cost_rows])) if cost_rows else np.nan
    deployment_vals = list(pw["deployment"].values())
    turnover_annual = trans["mean_turnover_per_rebalance"] * per_year if np.isfinite(trans["mean_turnover_per_rebalance"]) else np.nan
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
        "cost_rows": [{"date": str(r["date"].date()), **{k: v for k, v in r.items() if k != "date"}}
                      for r in cost_rows],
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
    lines.append("| variant | horizon | raw overlap | raw nonoverlap grid mean | raw median grid t | independent n/grid | resid overlap | resid nonoverlap grid mean | resid median grid t |")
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
    lines.append("## Accrual decomposition (raw returns, common feature dates)")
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
    lines.append("Net uses raw annualized spread scaled by capped-ticket deployment minus annual cost drag. "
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
    lines.append("## Per-year raw annualized spread regimes")
    lines.append("")
    lines.append("These are overlapping formation-year means and are not independent observations.")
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

    preds = {name: load_prediction_cache(out_dir / fn) for name, fn in PREDICTION_FILES.items()}
    economics: dict[str, dict] = {}
    accrual: dict[str, dict] = {}
    merged_store = {}
    for variant, pred in preds.items():
        economics[variant] = {}
        accrual[variant] = {}
        merged_store[variant] = {}
        for h in HORIZONS:
            ev = evaluate_prediction_horizon(pred, labels[h], h)
            merged = ev["merged"]
            summ = ev["summary"]
            economics[variant][str(h)] = summ
            merged_store[variant][h] = merged
            common_dates = pd.DatetimeIndex(sorted(merged["date"].unique()))
            raw_ann = summ["outcomes"]["raw"]["overlapping"]["annualized_spread"]
            accrual[variant][str(h)] = accrual_decomposition(
                pred, labels5, common_dates, raw_ann, h)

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
                cost_estimates[variant][freq][str(int(book))] = estimate_retail_cost_drag(
                    pred, all_dates, raw_close, adv_millions, freq, book)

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
                        "annual_turnover_total_traded_per_book": ce["annual_turnover_total_traded_per_book"],
                        "mean_rank_churn_per_rebalance": ce["mean_rank_churn_per_rebalance"],
                    })

    years = sorted({int(y) for variant in economics for h in economics[variant]
                    for y in economics[variant][h]["outcomes"]["raw"]["by_year_annualized_spread"]})
    caveats = [
        "Long-horizon inference is inherently low-power: the 2017-2024 validation span contains only about seven independent annual observations at the 12m horizon, and the cross-sectional width does not cure the thin time dimension.",
        "Multiple variants, horizons, rebalancing frequencies, and book sizes are examined; no family-wise multiple-testing control is applied, so isolated large t-statistics must not be interpreted as certified significance.",
        "Raw long-horizon top-minus-bottom returns include beta, industry, and static-factor/characteristic exposure. They represent what a naive buy-and-holder would earn, not necessarily alpha; industry-residual results are therefore reported alongside raw results.",
        "The industry-residual column uses the shared P4.1 industry/sector/global fallback neutralization groups, exactly as in the label-ranking machinery; it is not a full factor model residual.",
        "The 2017-2024 validation window includes a strong quality/growth regime. Per-year rows are overlapping formation-year means and are descriptive regime evidence, not independent samples.",
        "Arithmetic annualization (mean H-day spread times 252/H) is used for comparability and accrual accounting; it is not a compounded portfolio return and ignores financing, borrow, margin, tax, and implementation constraints.",
        "Cost estimates are rank-churn-based approximations for equal-weight top/bottom deciles. They use decision-date raw closes rather than exact next-open executions, exclude borrow fees and market impact beyond the AM21 half-spread proxy, and treat steady-state transition costs separately from initial formation.",
        "The $8,000 per-name ticket cap can reduce gross deployment when a decile is small; net rows scale gross spread by measured deployment rather than assuming unused capital earns the spread.",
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
        "cost_estimates": cost_estimates,
        "net_cost_rows": net_cost_rows,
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
