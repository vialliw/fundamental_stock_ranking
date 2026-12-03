"""P4.4 factor-attribution verification probes (validation-only measurement).

External-review probes on the frozen certified prediction cache.  No model is
refit and no holdout outcome is used: every score/label row is strictly
pre-holdout by label exit (the AM18 mask in :func:`decomp42.load_validation_baseline`),
and every portfolio holding window in the long-book probe ends strictly before
the 2025-01-01 holdout start.

Probes
------
P1  Within-top-set monotonicity.  Inside each week's top decile (and
    separately the top-30 names), split by within-set score rank into
    quintiles and measure the within-set Spearman IC of score vs label and
    per-bucket mean forward returns.
P2  Score orthogonalization.  Weekly rank correlation of the score against
    trailing characteristics (120d beta, log mcap, log ADV, 60d realized vol,
    12-1 momentum, 1-week reversal), then successive cross-sectional
    rank-z-score OLS residualization of the score on each characteristic
    alone and on all jointly; the question is whether the residualized rank
    IC collapses toward zero.
P3  Long-book monthly excess attribution.  Monthly-rebalanced equal-weight
    top-20 portfolio, open(entry)->open(next entry) total returns, OLS on
    the market series with Newey-West t-statistics.
P4  Low-vol/liquidity proxy check.  Which characteristics the score loads on
    most strongly, reported as a correlation table plus a verdict string.

All characteristics are trailing quantities known at the feature date.  The
report deliberately does not claim to distinguish a static factor tilt from
stock-selection skill where the measurement cannot separate them.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .decomp42 import (
    NW_LAG,
    _jsonable,
    _series_stats,
    assign_deciles,
    load_validation_baseline,
)
from .diagnostics import raw_characteristics
from .experiments import holdout_start_date
from .labels import _ols_beta
from .longhorizon43 import entry_indices_after_feature, select_rebalance_dates
from .prices import load_config, load_or_fetch_panel, pivot
from .verify import nw_tstat

log = logging.getLogger(__name__)

HORIZON = 5
LABEL_COL = "label_rank"
TRADING_DAYS_PER_YEAR = 252
MONTHLY_NW_LAG = 3

CHAR_BETA = "trailing_beta_120d"
CHAR_LOG_MCAP = "log_mcap"
CHAR_LOG_ADV = "log_adv_dollar"
CHAR_VOL60 = "vol_60d_ann"
CHAR_MOM = "mom_12_1"
CHAR_REV = "rev_1w"

# The six review-specified characteristics used in the joint orthogonalization.
ORTHOGONALIZATION_CHARS = [
    CHAR_BETA, CHAR_LOG_MCAP, CHAR_LOG_ADV, CHAR_VOL60, CHAR_MOM, CHAR_REV,
]
# Additional price/volume diagnostics used only for the P4 proxy check.
PROXY_EXTRA_CHARS = [
    "vol_20d", "idio_vol", "amihud", "turnover_chg", "mom_6_1", "rev_1m",
]


# ---------------------------------------------------------------------------
# Characteristic construction (all trailing, known at the feature date)


def characteristic_matrices(panel: pd.DataFrame,
                            feature_dates: pd.DatetimeIndex,
                            cfg: dict,
                            residuals: pd.DataFrame | None = None,
                            pit_regime: pd.DataFrame | None = None,
                            active_universe_tickers=None,
                            corpus_events: dict | None = None) -> dict[str, pd.DataFrame]:
    """Trailing characteristic matrices (date x ticker) on the feature grid.

    Conventions follow the certified machinery: 120d rolling OLS market beta
    from labels.py, 20d-median dollar-volume ADV as in longhorizon43.py, raw
    economic momentum/reversal windows from features.py WINDOWS, and the AM7
    split-unit-reconciled PIT market cap from diagnostics.raw_characteristics.
    Values are ffilled onto the feature grid from prior trading days only
    (``reindex(..., method="ffill")``), matching the beta convention in
    decomp42/longhorizon43; nothing forward-looking is used.
    """
    close = pivot(panel, "Close")
    raw = pivot(panel, "RawClose")
    vol = pivot(panel, "Volume")
    mkt = cfg["flight"]["market_ticker"]
    ret = close.pct_change(fill_method=None)
    fd = pd.DatetimeIndex(feature_dates)
    beta_window = int(cfg["labels"]["sensitivity_beta_window"])

    mats: dict[str, pd.DataFrame] = {}
    beta_wide = _ols_beta(ret.drop(columns=[mkt], errors="ignore"), ret[mkt], beta_window)
    mats[CHAR_BETA] = beta_wide.reindex(fd, method="ffill")

    mats[CHAR_VOL60] = (ret.rolling(60, min_periods=60).std()
                        * math.sqrt(TRADING_DAYS_PER_YEAR)).reindex(fd, method="ffill")
    mats["vol_20d"] = ret.rolling(20, min_periods=20).std().reindex(fd, method="ffill")

    dollar_vol = raw * vol
    adv = dollar_vol.rolling(20, min_periods=20).median()
    mats[CHAR_LOG_ADV] = np.log(adv.where(adv > 0)).reindex(fd, method="ffill")

    # Raw economic momentum/reversal identical to the pre-z-score feature
    # inputs (features.py WINDOWS: close(D-skip)/close(D-back) - 1).
    mats[CHAR_MOM] = (close.shift(21) / close.shift(252) - 1.0).reindex(fd, method="ffill")
    mats["mom_6_1"] = (close.shift(21) / close.shift(126) - 1.0).reindex(fd, method="ffill")
    mats[CHAR_REV] = (close / close.shift(5) - 1.0).reindex(fd, method="ffill")
    mats["rev_1m"] = (close / close.shift(21) - 1.0).reindex(fd, method="ffill")

    mats["amihud"] = ((ret.abs() / dollar_vol).rolling(20).mean()).reindex(fd, method="ffill")
    mats["turnover_chg"] = (dollar_vol.rolling(20).median()
                            / dollar_vol.rolling(60).median()).reindex(fd, method="ffill")

    if residuals is not None and len(residuals):
        resid_mat = (residuals.set_index(["date", "ticker"])["resid"]
                     .unstack().sort_index())
        mats["idio_vol"] = (resid_mat.rolling(20, min_periods=20).std()
                            .reindex(fd, method="ffill"))

    if pit_regime is not None and len(pit_regime):
        chars = raw_characteristics(
            panel, pit_regime, residuals, fd, cfg,
            active_universe_tickers=active_universe_tickers,
            corpus_events=corpus_events)
        mc = chars["mcap"]
        mats[CHAR_LOG_MCAP] = np.log(mc.where(mc > 0))
    return mats


def stack_characteristics(mats: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Stack date x ticker characteristic matrices into a long frame."""
    frames = []
    for name, m in mats.items():
        s = m.stack().rename(name)
        s.index.names = ["date", "ticker"]
        frames.append(s)
    if not frames:
        return pd.DataFrame(columns=["date", "ticker"])
    out = pd.concat(frames, axis=1).reset_index()
    out["date"] = pd.to_datetime(out["date"]).astype("datetime64[ns]")
    return out


# ---------------------------------------------------------------------------
# Shared small statistics


def rank_z(s: pd.Series) -> np.ndarray:
    """Cross-sectional ranks standardized to mean 0 / population std 1."""
    r = s.rank(method="average").to_numpy(dtype=float)
    mu = float(np.nanmean(r))
    sd = float(np.sqrt(np.nanmean((r - mu) ** 2)))
    if sd <= 0:
        return np.full(len(r), np.nan)
    return (r - mu) / sd


def _spearman(x: np.ndarray, y: np.ndarray) -> float:
    """Spearman correlation on the complete-case intersection."""
    x = pd.Series(np.asarray(x, dtype=float))
    y = pd.Series(np.asarray(y, dtype=float))
    both = pd.concat([x, y], axis=1).dropna()
    if len(both) < 3:
        return np.nan
    rx = both.iloc[:, 0].rank().to_numpy(dtype=float)
    ry = both.iloc[:, 1].rank().to_numpy(dtype=float)
    rx = rx - rx.mean()
    ry = ry - ry.mean()
    den = math.sqrt(float((rx * rx).sum() * (ry * ry).sum()))
    return float((rx * ry).sum() / den) if den > 0 else np.nan


def _ols_residual(y: np.ndarray, xmat: np.ndarray) -> np.ndarray:
    """OLS residual of y on an intercept plus the columns of xmat."""
    x = np.column_stack([np.ones(len(xmat)), xmat])
    beta, *_ = np.linalg.lstsq(x, y, rcond=None)
    return y - x @ beta


def _ic_series_stats(ic: pd.Series) -> dict:
    """The decomp42 series-statistics block plus the certified NW t-stat."""
    out = _series_stats(pd.Series(ic).dropna())
    out["t_nw"] = nw_tstat(pd.Series(ic).dropna(), NW_LAG)
    out["nw_lag"] = NW_LAG
    return out


# ---------------------------------------------------------------------------
# P1 — within-top-set monotonicity


def within_top_set_frame(df: pd.DataFrame, mode: str = "decile",
                         top_n: int = 30, n_buckets: int = 5,
                         pred_col: str = "pred") -> pd.DataFrame:
    """Per-week top-set rows with within-set rank bucket labels 1..n_buckets.

    ``mode="decile"`` selects the top prediction decile via the certified
    :func:`assign_deciles`; ``mode="top_n"`` selects the ``top_n`` highest
    scores.  Buckets are within-set score-rank quintiles (or ``n_buckets``),
    deterministic under ``rank(method="first")`` ties.
    """
    if mode not in {"decile", "top_n"}:
        raise ValueError("mode must be 'decile' or 'top_n'")
    out = []
    for d, g0 in df.groupby("date", sort=True):
        g = g0.dropna(subset=[pred_col])
        if mode == "decile":
            if len(g) < 10:
                continue
            dec = assign_deciles(g[pred_col])
            sel = g.loc[dec[dec == dec.max()].index]
        else:
            sel = g.nlargest(int(top_n), pred_col)
        if len(sel) < n_buckets * 2:
            continue
        r = sel[pred_col].rank(method="first")
        bucket = np.ceil(r / len(sel) * n_buckets).clip(1, n_buckets).astype(int)
        sel = sel.copy()
        sel["within_bucket"] = bucket.to_numpy()
        out.append(sel)
    if not out:
        return pd.DataFrame(columns=list(df.columns) + ["within_bucket"])
    return pd.concat(out, ignore_index=True)


def within_top_set_monotonicity(df: pd.DataFrame, mode: str = "decile",
                                top_n: int = 30, n_buckets: int = 5,
                                label_col: str = LABEL_COL,
                                ret_col: str = "fwd_ret") -> dict:
    """Within-top-set weekly IC and bucketed forward-return monotonicity.

    The within-set IC is the Spearman correlation of score vs label computed
    on the top-set rows only, per week.  Bucket economics use per-week,
    per-bucket mean ``fwd_ret``; monotonicity evidence is the weekly
    top-bucket-minus-bottom-bucket spread series and adjacent-bucket
    differences, each with Newey-West t-statistics.
    """
    sel = within_top_set_frame(df, mode=mode, top_n=top_n, n_buckets=n_buckets)
    base = {
        "selection_mode": mode,
        "top_n": int(top_n) if mode == "top_n" else None,
        "n_buckets": int(n_buckets),
        "n_weeks": 0,
        "mean_within_set_size": np.nan,
        "within_set_ic_vs_label_rank": _ic_series_stats(pd.Series(dtype=float)),
        "within_set_ic_vs_fwd_ret": _ic_series_stats(pd.Series(dtype=float)),
        "bucket_mean_fwd_ret_bps": {},
        "bucket_mean_label_rank": {},
        "top_minus_bottom_bps": np.nan,
        "top_minus_bottom_t_nw": np.nan,
        "adjacent_bucket_diffs_bps": {},
        "frac_weeks_spread_positive": np.nan,
        "frac_weeks_buckets_weakly_monotone": np.nan,
        "frac_weeks_buckets_strictly_monotone": np.nan,
    }
    if sel.empty:
        return base

    ic_lab, ic_ret = {}, {}
    rows = []
    for d, g in sel.groupby("date", sort=True):
        ic_lab[d] = _spearman(g["pred"].to_numpy(), g[label_col].to_numpy())
        ic_ret[d] = _spearman(g["pred"].to_numpy(), g[ret_col].to_numpy())
        for b, gb in g.groupby("within_bucket", sort=True):
            rows.append({"date": d, "bucket": int(b),
                         "mean_ret": float(gb[ret_col].mean()),
                         "mean_label": float(gb[label_col].mean()),
                         "count": int(len(gb))})
    bt = pd.DataFrame(rows)
    ret_mat = bt.pivot(index="date", columns="bucket", values="mean_ret").sort_index()
    ret_mat = ret_mat.reindex(columns=list(range(1, n_buckets + 1)))
    lab_mat = bt.pivot(index="date", columns="bucket", values="mean_label").sort_index()
    lab_mat = lab_mat.reindex(columns=list(range(1, n_buckets + 1)))
    counts = sel.groupby("date")["ticker"].size()

    spread = (ret_mat[n_buckets] - ret_mat[1]).dropna()
    monotone_weak = ret_mat.apply(lambda r: bool(np.all(np.diff(r.to_numpy(dtype=float)) >= 0)), axis=1)
    monotone_strict = ret_mat.apply(lambda r: bool(np.all(np.diff(r.to_numpy(dtype=float)) > 0)), axis=1)
    adjacent = {}
    for b in range(1, n_buckets):
        diffs = (ret_mat[b + 1] - ret_mat[b]).dropna()
        adjacent[f"B{b + 1}_minus_B{b}"] = {
            "mean_bps": float(diffs.mean() * 1e4) if len(diffs) else np.nan,
            "t_nw": nw_tstat(diffs, NW_LAG),
            "frac_positive": float((diffs > 0).mean()) if len(diffs) else np.nan,
        }

    base.update({
        "n_weeks": int(len(ret_mat)),
        "mean_within_set_size": float(counts.mean()),
        "within_set_ic_vs_label_rank": _ic_series_stats(pd.Series(ic_lab)),
        "within_set_ic_vs_fwd_ret": _ic_series_stats(pd.Series(ic_ret)),
        "bucket_mean_fwd_ret_bps": {
            str(int(k)): float(v * 1e4) for k, v in ret_mat.mean().items()},
        "bucket_mean_label_rank": {
            str(int(k)): float(v) for k, v in lab_mat.mean().items()},
        "top_minus_bottom_bps": float(spread.mean() * 1e4) if len(spread) else np.nan,
        "top_minus_bottom_t_nw": nw_tstat(spread, NW_LAG),
        "adjacent_bucket_diffs_bps": adjacent,
        "frac_weeks_spread_positive": float((spread > 0).mean()) if len(spread) else np.nan,
        "frac_weeks_buckets_weakly_monotone": float(monotone_weak.mean()),
        "frac_weeks_buckets_strictly_monotone": float(monotone_strict.mean()),
    })
    t_lab = base["within_set_ic_vs_label_rank"]["t_nw"]
    t_ret = base["within_set_ic_vs_fwd_ret"]["t_nw"]
    t_spread = base["top_minus_bottom_t_nw"]
    dollar_detectable = ((np.isfinite(t_ret) and abs(t_ret) >= 2)
                         or (np.isfinite(t_spread) and abs(t_spread) >= 2))
    label_detectable = np.isfinite(t_lab) and abs(t_lab) >= 2
    if dollar_detectable:
        base["verdict"] = ("within-set score ordering shows statistically detectable "
                           "association with raw forward returns (unadjusted NW |t| >= 2 "
                           "on the within-set fwd_ret IC or the top-minus-bottom bucket "
                           "spread); conviction weighting inside the top set is supported "
                           "at the unadjusted level")
    elif label_detectable:
        base["verdict"] = ("within-set ordering predicts the industry-residualized "
                           "(within-group) rank label but NOT raw dollar forward returns "
                           "(within-set fwd_ret IC and bucket spread are null); the "
                           "within-industry-rank association does not translate into "
                           "economic separation, so in dollar terms this supports the "
                           "reviewer's claim that within-top-N ordering carries "
                           "little incremental information")
    else:
        base["verdict"] = ("no statistically detectable within-top-set ordering on either "
                           "label or dollar outcomes; consistent with the reviewer's claim "
                           "that within-top-N rank carries little incremental information")
    return base


# ---------------------------------------------------------------------------
# P2 — score orthogonalization on characteristics


def score_characteristic_correlations(df: pd.DataFrame,
                                      char_cols: list[str],
                                      pred_col: str = "pred") -> dict:
    """Weekly Spearman correlation of the score against each characteristic."""
    missing = [c for c in char_cols if c not in df.columns]
    if missing:
        log.warning("score_characteristic_correlations: characteristics absent "
                    "from frame and skipped: %s", missing)
    out = {}
    for c in char_cols:
        if c not in df.columns:
            continue
        ics = {}
        for d, g in df.groupby("date", sort=True):
            pair = g[[pred_col, c]].dropna()
            if len(pair) < 20:
                continue
            ics[d] = _spearman(pair[pred_col].to_numpy(), pair[c].to_numpy())
        st = _ic_series_stats(pd.Series(ics))
        st["n_weeks_with_data"] = int(len(ics))
        out[c] = st
    return out


def weekly_residualized_ic(df: pd.DataFrame, x_cols: list[str],
                           pred_col: str = "pred",
                           label_col: str = LABEL_COL,
                           min_n: int = 20) -> tuple[pd.Series, dict]:
    """Per-week Spearman IC of the score after rank-z residualization.

    Within each week, score and every x column are converted to standardized
    cross-sectional ranks (``rank_z``); the score rank-z is OLS-residualized
    on an intercept plus the characteristic rank-z's, and the Spearman
    correlation of the residual against the label is recorded.  Weeks with
    fewer than ``max(min_n, len(x_cols) + 2)`` complete cases are skipped.
    Returns ``(ic_series, coverage_dict)``; ``coverage_dict`` records which
    requested columns were present (``x_columns``) and which were dropped
    because they are absent from ``df`` (``x_columns_dropped``) — a missing
    characteristic silently weakens the joint removal, so it is disclosed.
    """
    x_cols_dropped = [c for c in x_cols if c not in df.columns]
    if x_cols_dropped:
        log.warning("weekly_residualized_ic: characteristic columns absent from "
                    "frame and dropped from residualization: %s", x_cols_dropped)
    x_cols = [c for c in x_cols if c in df.columns]
    need = [pred_col, label_col] + x_cols
    ics = {}
    n_used = []
    for d, g0 in df.groupby("date", sort=True):
        g = g0[need].dropna()
        if len(g) < max(int(min_n), len(x_cols) + 2):
            continue
        y = rank_z(g[pred_col])
        xz = np.column_stack([rank_z(g[c]) for c in x_cols]) if x_cols \
            else np.zeros((len(g), 0))
        resid = _ols_residual(y, xz) if x_cols else y
        ics[d] = _spearman(resid, g[label_col].to_numpy())
        n_used.append(len(g))
    cov = {
        "x_columns": x_cols,
        "x_columns_dropped": x_cols_dropped,
        "n_weeks": int(len(ics)),
        "mean_complete_cases": float(np.mean(n_used)) if n_used else np.nan,
        "min_complete_cases": int(np.min(n_used)) if n_used else 0,
    }
    return pd.Series(ics), cov


def orthogonalization_table(df: pd.DataFrame, char_cols: list[str],
                            pred_col: str = "pred",
                            label_col: str = LABEL_COL) -> dict:
    """Successive and joint characteristic-residualized rank IC table.

    All rows are evaluated on the common complete-case intersection of the
    score, the label, and every characteristic, so baseline and residualized
    ICs are directly comparable (the decomp42 reconciliation convention).
    """
    missing = [c for c in char_cols if c not in df.columns]
    if missing:
        log.warning("orthogonalization_table: requested characteristics absent "
                    "from frame and excluded from removal: %s", missing)
    chars = [c for c in char_cols if c in df.columns]
    need = [pred_col, label_col] + chars
    complete = df[["date", "ticker"] + need].dropna().copy()
    result = {
        "characteristics": chars,
        "missing_characteristics": missing,
        "residualization": ("per-week cross-sectional OLS of score rank-z on an intercept "
                            "plus characteristic rank-z's; Spearman IC of the residual vs label"),
        "sample": {
            "rows_input": int(len(df)),
            "rows_common_complete_case": int(len(complete)),
            "frac_rows_retained": (float(len(complete) / len(df))
                                   if len(df) else np.nan),
            "n_weeks": int(complete["date"].nunique()) if len(complete) else 0,
            "feature_date_min": str(complete["date"].min().date()) if len(complete) else None,
            "feature_date_max": str(complete["date"].max().date()) if len(complete) else None,
        },
    }
    base_ic, _ = weekly_residualized_ic(complete, [], pred_col, label_col)
    result["baseline_ic_matched_complete_case"] = _ic_series_stats(base_ic)
    result["single_characteristic"] = {}
    for c in chars:
        ic, cov = weekly_residualized_ic(complete, [c], pred_col, label_col)
        st = _ic_series_stats(ic)
        st["coverage"] = cov
        st["ic_delta_baseline_minus_residualized"] = (
            result["baseline_ic_matched_complete_case"]["mean"] - st["mean"])
        result["single_characteristic"][c] = st
    ic_all, cov_all = weekly_residualized_ic(complete, chars, pred_col, label_col)
    st_all = _ic_series_stats(ic_all)
    st_all["coverage"] = cov_all
    st_all["ic_delta_baseline_minus_residualized"] = (
        result["baseline_ic_matched_complete_case"]["mean"] - st_all["mean"])
    st_all["residual_ic_fraction_of_baseline"] = (
        st_all["mean"] / result["baseline_ic_matched_complete_case"]["mean"]
        if result["baseline_ic_matched_complete_case"]["mean"] else np.nan)
    result["joint_all_characteristics"] = st_all

    base_mean = result["baseline_ic_matched_complete_case"]["mean"]
    joint_mean = st_all["mean"]
    joint_t = st_all["t_nw"]
    if np.isfinite(joint_mean) and np.isfinite(base_mean) and base_mean != 0:
        frac = joint_mean / base_mean
        if np.isfinite(joint_t) and abs(joint_t) >= 2 and frac > 0.5:
            v = ("joint characteristic removal leaves a statistically detectable residual IC "
                 f"({frac:.0%} of baseline); a purely linear characteristic explanation does "
                 "NOT fully account for the score, though nonlinear factor exposure and "
                 "characteristic measurement error leave the factor-tilt hypothesis open")
        elif frac <= 0.25 or (np.isfinite(joint_t) and abs(joint_t) < 2):
            v = ("joint characteristic removal collapses the rank IC toward zero "
                 f"(residual {frac:.0%} of baseline, unadjusted NW t={joint_t:.2f}); "
                 "consistent with the reviewer's factor-tilt hypothesis, subject to the "
                 "linearity and proxy-quality caveats")
        else:
            v = ("joint characteristic removal removes a substantial share of the rank IC "
                 f"(residual {frac:.0%} of baseline, unadjusted NW t={joint_t:.2f}) but some "
                 "linearly-orthogonal component remains; factor tilt and residual skill are "
                 "not cleanly separated by this linear probe")
        result["verdict"] = v
    return result


# ---------------------------------------------------------------------------
# P3 — long-book monthly excess attribution


def nw_ols(y, x, lag: int) -> dict:
    """OLS y = alpha + beta*x with Newey-West (Bartlett HAC) coefficient t-stats."""
    y = np.asarray(y, dtype=float)
    x = np.asarray(x, dtype=float)
    ok = np.isfinite(y) & np.isfinite(x)
    y, x = y[ok], x[ok]
    T = len(y)
    if T < lag + 4:
        return {"n": int(T), "alpha": np.nan, "beta": np.nan,
                "se_alpha": np.nan, "se_beta": np.nan,
                "t_alpha_nw": np.nan, "t_beta_nw": np.nan,
                "r2": np.nan, "nw_lag": int(lag)}
    X = np.column_stack([np.ones(T), x])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ coef
    xxe = X * e[:, None]
    meat = xxe.T @ xxe
    for h in range(1, int(lag) + 1):
        g = xxe[h:].T @ xxe[:-h]
        meat += (1.0 - h / (lag + 1.0)) * (g + g.T)
    xtx_inv = np.linalg.inv(X.T @ X)
    varb = xtx_inv @ meat @ xtx_inv
    se = np.sqrt(np.maximum(np.diag(varb), 0.0))
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1.0 - float((e * e).sum()) / ss_tot if ss_tot > 0 else np.nan
    return {
        "n": int(T),
        "alpha": float(coef[0]),
        "beta": float(coef[1]),
        "se_alpha": float(se[0]),
        "se_beta": float(se[1]),
        "t_alpha_nw": float(coef[0] / se[0]) if se[0] > 0 else np.nan,
        "t_beta_nw": float(coef[1] / se[1]) if se[1] > 0 else np.nan,
        "r2": r2,
        "nw_lag": int(lag),
    }


def monthly_top_n_returns(pred: pd.DataFrame, panel: pd.DataFrame,
                          top_n: int = 20,
                          market_ticker: str = "SPY",
                          holdout_start: pd.Timestamp | None = None) -> pd.DataFrame:
    """Monthly-rebalanced EW top-N open-to-open total returns.

    Formation dates are the first available feature Friday of each month
    (longhorizon43.select_rebalance_dates).  Positions are conceptually
    established at the next session's open — the labels.py entry convention —
    and liquidated at the next formation's entry open.  A period is included
    only when its exit session is strictly before ``holdout_start``; the
    December-2024 formation exiting in January-2025 is therefore excluded.

    ``ret_market`` is the same-window return of the config market ticker;
    ``ret_ew_universe`` is the same-window equal-weight mean return of all
    scored names that week, a crude equal-weight market proxy.
    """
    open_ = pivot(panel, "Open")
    td = open_.index
    feature_dates = pd.DatetimeIndex(sorted(pred["date"].unique()))
    rebal = select_rebalance_dates(feature_dates, "monthly")
    if len(rebal) < 2:
        return pd.DataFrame(columns=["formation_date", "entry_date", "exit_date",
                                     "ret_port", "ret_market", "ret_ew_universe",
                                     "n_names", "n_universe"])
    entry_i = entry_indices_after_feature(rebal, td)
    p = pred.set_index(["date", "ticker"])["pred"]
    rows = []
    for i in range(len(rebal) - 1):
        d0, d1 = rebal[i], rebal[i + 1]
        e0, e1 = entry_i[i], entry_i[i + 1]
        if not (np.isfinite(e0) and np.isfinite(e1)):
            continue
        e0, e1 = int(e0), int(e1)
        if e1 <= e0 or e1 >= len(td):
            continue
        exit_date = td[e1]
        if holdout_start is not None and not (exit_date < holdout_start):
            continue
        g = p.loc[d0].dropna()
        if len(g) < top_n:
            continue
        top = g.nlargest(int(top_n)).index
        cols = open_.columns
        pos = cols.get_indexer(top)
        valid = pos >= 0
        px0 = open_.iloc[e0].to_numpy(dtype=float)
        px1 = open_.iloc[e1].to_numpy(dtype=float)
        r = px1[pos[valid]] / px0[pos[valid]] - 1.0
        r = r[np.isfinite(r)]
        if len(r) < 1:
            continue
        all_pos = cols.get_indexer(g.index)
        all_pos = all_pos[all_pos >= 0]
        ew = px1[all_pos] / px0[all_pos] - 1.0
        ew = ew[np.isfinite(ew)]
        mkt = np.nan
        if market_ticker in cols:
            mi = cols.get_loc(market_ticker)
            m0, m1 = px0[mi], px1[mi]
            if np.isfinite(m0) and np.isfinite(m1) and m0 > 0:
                mkt = m1 / m0 - 1.0
        rows.append({
            "formation_date": pd.Timestamp(d0),
            "entry_date": td[e0],
            "exit_date": exit_date,
            "holding_sessions": int(e1 - e0),
            "ret_port": float(np.mean(r)),
            "ret_market": float(mkt),
            "ret_ew_universe": float(np.mean(ew)) if len(ew) else np.nan,
            "n_names": int(len(r)),
            "n_universe": int(len(g)),
        })
    return pd.DataFrame(rows)


def long_book_attribution(pred: pd.DataFrame, panel: pd.DataFrame,
                          holdout_start: pd.Timestamp | None = None,
                          top_n: int = 20,
                          market_ticker: str = "SPY",
                          nw_lag: int = MONTHLY_NW_LAG) -> dict:
    """P3 regression table for the monthly top-N long book.

    Primary regression: portfolio monthly return on the market-ticker return
    (no risk-free series exists in the caches, so raw returns are used and the
    intercept absorbs any cash-rate component — disclosed).  The equal-weight
    scored-universe market proxy is reported as a sensitivity, as is the
    simple mean of the top-N-minus-market excess series.
    """
    series = monthly_top_n_returns(pred, panel, top_n=top_n,
                                   market_ticker=market_ticker,
                                   holdout_start=holdout_start)
    out = {
        "top_n": int(top_n),
        "rebalance_frequency": "monthly (first feature Friday per month)",
        "return_convention": ("equal-weight open(entry session after formation Friday) to "
                              "open(entry session after next formation); market and EW-universe "
                              "series use identical windows"),
        "holdout_rule": "period included only when its exit session is strictly pre-holdout",
        "n_periods": int(len(series)),
        "period_table": [],
    }
    if series.empty:
        out["verdict"] = "no usable periods"
        return out

    port = series["ret_port"]
    out["period_table"] = [
        {**{k: (str(v.date()) if hasattr(v, "date") else v)
            for k, v in row.items() if k in {"formation_date", "entry_date", "exit_date"}},
         **{k: float(v) for k, v in row.items()
            if k in {"ret_port", "ret_market", "ret_ew_universe", "n_names",
                     "n_universe", "holding_sessions"}}}
        for row in series.to_dict("records")
    ]
    out["port_monthly_mean"] = float(port.mean())
    out["port_annualized_mean"] = float(port.mean() * 12.0)
    out["port_annualized_vol"] = float(port.std() * math.sqrt(12.0)) if len(series) > 1 else np.nan
    out["market_monthly_mean"] = float(series["ret_market"].mean())
    out["mean_names"] = float(series["n_names"].mean())
    out["mean_universe_size"] = float(series["n_universe"].mean())
    out["ew_universe_self_weight"] = (
        float(top_n / series["n_universe"].mean())
        if series["n_universe"].mean() > 0 else np.nan)
    out["mean_holding_sessions"] = float(series["holding_sessions"].mean())
    out["formation_min"] = str(series["formation_date"].min().date())
    out["formation_max"] = str(series["formation_date"].max().date())

    reg_spy = nw_ols(port.to_numpy(), series["ret_market"].to_numpy(), nw_lag)
    reg_spy["alpha_annualized"] = reg_spy["alpha"] * 12.0 if np.isfinite(reg_spy["alpha"]) else np.nan
    out["ols_vs_market_ticker"] = reg_spy
    reg_ew = nw_ols(port.to_numpy(), series["ret_ew_universe"].to_numpy(), nw_lag)
    reg_ew["alpha_annualized"] = reg_ew["alpha"] * 12.0 if np.isfinite(reg_ew["alpha"]) else np.nan
    out["ols_vs_ew_universe"] = reg_ew

    excess = (port - series["ret_market"]).dropna()
    out["excess_vs_market"] = {
        "monthly_mean": float(excess.mean()),
        "annualized_mean": float(excess.mean() * 12.0),
        "t_nw": nw_tstat(excess, nw_lag),
        "frac_positive": float((excess > 0).mean()),
        "n": int(len(excess)),
    }
    excess_ew = (port - series["ret_ew_universe"]).dropna()
    out["excess_vs_ew_universe"] = {
        "monthly_mean": float(excess_ew.mean()),
        "annualized_mean": float(excess_ew.mean() * 12.0),
        "t_nw": nw_tstat(excess_ew, nw_lag),
        "frac_positive": float((excess_ew > 0).mean()),
        "n": int(len(excess_ew)),
    }

    t_a = reg_spy["t_alpha_nw"]
    beta = reg_spy["beta"]
    if np.isfinite(t_a) and abs(t_a) >= 2:
        out["verdict"] = (f"long-book intercept is detectable vs market (alpha "
                          f"{reg_spy['alpha_annualized']:.1%}/yr, NW t={t_a:.2f}, beta {beta:.2f}); "
                          "a single-market-factor regression does not attribute it to beta")
    else:
        out["verdict"] = (f"long-book intercept is not statistically distinguishable from zero "
                          f"vs market (alpha {reg_spy.get('alpha_annualized', np.nan):.1%}/yr, "
                          f"NW t={t_a:.2f}, beta {beta:.2f}); consistent with the return being "
                          "largely market exposure plus noise at this frequency")
    self_w = out["ew_universe_self_weight"]
    out["disclosure"] = (
        "No risk-free series exists in the caches; raw returns are regressed so the intercept "
        "absorbs any cash-rate component. Monthly equal-weight top-20 with open-to-open windows "
        "ignores costs, borrow, and within-period weight drift. A positive alpha here is NOT "
        "evidence against multi-factor tilt — only market beta is removed. "
        "The EW-universe sensitivity proxy is self-referential: it includes the top-"
        f"{int(top_n)} names themselves "
        f"(~{self_w:.1%} self-weight given the mean scored-universe size), which acts "
        "conservatively — it attenuates the measured alpha and pulls the estimated "
        "beta toward 1."
    )
    return out


# ---------------------------------------------------------------------------
# P4 — low-vol/liquidity proxy check


def proxy_check(corr_table: dict, strong_loading: float = 0.5) -> dict:
    """Rank the score's characteristic loadings and state the proxy verdict."""
    rows = []
    for c, st in corr_table.items():
        rows.append({
            "characteristic": c,
            "mean_weekly_rank_corr": st.get("mean", np.nan),
            "median": st.get("median", np.nan),
            "t_nw": st.get("t_nw", np.nan),
            "frac_positive": st.get("frac_positive", np.nan),
            "n_weeks": st.get("n", 0),
        })
    tab = pd.DataFrame(rows)
    if len(tab):
        tab["abs_mean"] = tab["mean_weekly_rank_corr"].abs()
        tab = tab.sort_values("abs_mean", ascending=False)
    ranked = tab.drop(columns="abs_mean").to_dict("records") if len(tab) else []
    top = tab.iloc[0]["characteristic"] if len(tab) else None
    top_rho = float(tab.iloc[0]["mean_weekly_rank_corr"]) if len(tab) else np.nan
    lowvol_liq = {"vol_20d", "idio_vol", "vol_60d_ann", "amihud",
                  "log_adv_dollar", "turnover_chg"}
    strong = tab[tab["mean_weekly_rank_corr"].abs() >= strong_loading] if len(tab) else tab
    strong_lowvol = [c for c in strong["characteristic"] if c in lowvol_liq] if len(strong) else []
    verdict = (
        f"strongest score loading is {top} (mean weekly rank corr {top_rho:+.3f}); "
        + (f"low-vol/liquidity characteristics with |rho| >= {strong_loading}: "
           f"{', '.join(strong_lowvol)}; the score partially behaves as a "
           "low-vol/liquidity proxy as the reviewer suspects"
           if strong_lowvol else
           f"no low-vol/liquidity characteristic reaches |rho| >= {strong_loading}; "
           "the score is not a pure low-vol/liquidity proxy at the linear rank level")
    )
    return {
        "strong_loading_threshold": strong_loading,
        "ranked_loadings": ranked,
        "strongest_loading": {"characteristic": top, "mean_rank_corr": top_rho},
        "low_vol_liquidity_set": sorted(lowvol_liq),
        "strong_low_vol_liquidity_loadings": strong_lowvol,
        "verdict": verdict,
    }


# ---------------------------------------------------------------------------
# Report assembly


def _fmt(x, digits=4):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "n/a"
    if not np.isfinite(v):
        return "n/a"
    return f"{v:.{digits}f}"


def _pct(x, digits: int = 1):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "n/a"
    if not np.isfinite(v):
        return "n/a"
    return f"{v:.{digits}%}"


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_jsonable(payload), indent=2, allow_nan=False),
                    encoding="utf-8")


def write_markdown(path: Path, report: dict) -> None:
    p1d = report["probe1_within_top_set"]["top_decile"]
    p1n = report["probe1_within_top_set"]["top_30"]
    p2 = report["probe2_orthogonalization"]
    p3 = report["probe3_long_book"]
    p4 = report["probe4_proxy_check"]

    # Attrition drivers: the lowest-coverage orthogonalization characteristics.
    _cov = report.get("characteristic_coverage", {})
    _drivers = sorted((c for c in p2.get("characteristics", []) if c in _cov),
                      key=lambda c: _cov[c])[:2]
    _drivers_txt = (", ".join(f"{c} ({_pct(_cov[c])} non-null)" for c in _drivers)
                    or "n/a")

    lines = [
        "# P4.4 factor-attribution verification probes",
        "",
        f"Generated: {report.get('generated_utc')}",
        "",
        "**Validation-only measurement.** Every score/label row is strictly pre-holdout by",
        "label exit (2025-01-01 boundary); the long-book probe additionally requires each",
        "monthly holding window to end strictly pre-holdout. No model is refit; the frozen",
        "certified prediction cache is the only score source. All statistics are unadjusted",
        "single-hypothesis Newey-West values, not family-wise controlled.",
        "",
        "## P1 — within-top-set monotonicity",
        "",
        "The within-set IC is measured against both label_rank — the industry-residualized",
        "(within-group) rank label, i.e. the within-(date, industry-group) percentile rank",
        "of fwd_ret minus the group median; since within-group ranks are invariant to the",
        "median shift this is equivalently the within-group rank of raw fwd_ret — and raw",
        "forward returns. The dollar spread is the top-vs-bottom within-set bucket mean",
        "5d forward return. label_rank is industry-median residualization only; the",
        "market/beta-residualized variant is a different column (label_rank_mkt) and is",
        "not the label used here.",
        "",
        "| set | weeks | IC vs label | NW t | IC vs fwd_ret | NW t | B5-B1 (bps/5d) | NW t | frac spread>0 | frac weeks monotone |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
        "| top decile | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            p1d["n_weeks"], _fmt(p1d["within_set_ic_vs_label_rank"]["mean"]),
            _fmt(p1d["within_set_ic_vs_label_rank"]["t_nw"], 2),
            _fmt(p1d["within_set_ic_vs_fwd_ret"]["mean"]),
            _fmt(p1d["within_set_ic_vs_fwd_ret"]["t_nw"], 2),
            _fmt(p1d["top_minus_bottom_bps"], 1),
            _fmt(p1d["top_minus_bottom_t_nw"], 2),
            _pct(p1d["frac_weeks_spread_positive"]),
            _pct(p1d["frac_weeks_buckets_weakly_monotone"])),
        "| top 30 | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            p1n["n_weeks"], _fmt(p1n["within_set_ic_vs_label_rank"]["mean"]),
            _fmt(p1n["within_set_ic_vs_label_rank"]["t_nw"], 2),
            _fmt(p1n["within_set_ic_vs_fwd_ret"]["mean"]),
            _fmt(p1n["within_set_ic_vs_fwd_ret"]["t_nw"], 2),
            _fmt(p1n["top_minus_bottom_bps"], 1),
            _fmt(p1n["top_minus_bottom_t_nw"], 2),
            _pct(p1n["frac_weeks_spread_positive"]),
            _pct(p1n["frac_weeks_buckets_weakly_monotone"])),
        "",
        f"- Top-decile verdict: {p1d.get('verdict', 'n/a')}",
        f"- Top-30 verdict: {p1n.get('verdict', 'n/a')}",
        "",
        "The label-vs-dollar gap is partly an estimand difference, not solely evidence",
        "of ordering weakness: the model was trained on label_rank (a within-industry-",
        "group ranking), so within-set IC vs label_rank mechanically exceeding the IC vs",
        "raw fwd_ret is partly by construction — it is not by itself evidence of",
        "shared-residualization inflation of the label-based measure.",
        "",
        "## P2 — score orthogonalization on characteristics",
        "",
        "Residualization: per-week OLS of score rank-z on intercept + characteristic rank-z's;",
        "IC is Spearman(residual, label_rank). Common complete-case sample:",
        f"{p2['sample']['rows_common_complete_case']} rows, {p2['sample']['n_weeks']} weeks —",
        f"retaining {_pct(p2['sample'].get('frac_rows_retained'))} of the "
        f"{p2['sample']['rows_input']} input rows; the attrition is concentrated in",
        f"characteristic coverage (lowest-coverage characteristics: {_drivers_txt}).",
        "",
        f"Baseline matched IC: mean {_fmt(p2['baseline_ic_matched_complete_case']['mean'])},",
        f"NW t {_fmt(p2['baseline_ic_matched_complete_case']['t_nw'], 2)}",
        "",
        "| removed | residual IC mean | NW t | delta vs baseline |",
        "|---|---|---|---|",
    ]
    for c, st in p2["single_characteristic"].items():
        lines.append("| {} | {} | {} | {} |".format(
            c, _fmt(st["mean"]), _fmt(st["t_nw"], 2),
            _fmt(st["ic_delta_baseline_minus_residualized"])))
    j = p2["joint_all_characteristics"]
    lines += [
        "| **all jointly** | {} | {} | {} |".format(
            _fmt(j["mean"]), _fmt(j["t_nw"], 2),
            _fmt(j["ic_delta_baseline_minus_residualized"])),
        "",
        f"Residual IC fraction of baseline: {_pct(j.get('residual_ic_fraction_of_baseline'))}.",
        "",
        f"**Verdict:** {p2.get('verdict', 'n/a')}",
        "",
        "## P3 — long-book monthly excess attribution (top-20 EW)",
        "",
        f"- Periods: {p3['n_periods']}; formations {p3.get('formation_min')} to {p3.get('formation_max')}",
        f"- Portfolio monthly mean {_pct(p3.get('port_monthly_mean'))} "
        f"({_pct(p3.get('port_annualized_mean'))}/yr), market monthly mean {_pct(p3.get('market_monthly_mean'))}",
    ]
    rs = p3.get("ols_vs_market_ticker", {})
    re_ = p3.get("ols_vs_ew_universe", {})
    ex = p3.get("excess_vs_market", {})
    lines += [
        f"- OLS vs {report.get('market_ticker', 'market')}: alpha {_pct(rs.get('alpha'))}/mo "
        f"({_pct(rs.get('alpha_annualized'))}/yr), NW t {_fmt(rs.get('t_alpha_nw'), 2)}; "
        f"beta {_fmt(rs.get('beta'), 2)} (NW t {_fmt(rs.get('t_beta_nw'), 2)}); R2 {_fmt(rs.get('r2'), 3)}",
        f"- OLS vs EW universe: alpha {_pct(re_.get('alpha_annualized'))}/yr, "
        f"NW t {_fmt(re_.get('t_alpha_nw'), 2)}; beta {_fmt(re_.get('beta'), 2)}",
        f"- Top-20 minus market excess: {_pct(ex.get('annualized_mean'))}/yr, "
        f"NW t {_fmt(ex.get('t_nw'), 2)}, frac positive {_pct(ex.get('frac_positive'))}",
        "",
        f"**Verdict:** {p3.get('verdict', 'n/a')}",
        "",
        f"**Disclosure:** {p3.get('disclosure', '')}",
        "",
        "## P4 — low-vol/liquidity proxy check",
        "",
        "| characteristic | mean weekly rank corr | median | NW t | frac positive |",
        "|---|---|---|---|---|",
    ]
    for r in p4["ranked_loadings"]:
        lines.append("| {} | {:+.4f} | {:+.4f} | {} | {} |".format(
            r["characteristic"], r["mean_weekly_rank_corr"], r["median"],
            _fmt(r["t_nw"], 2), _pct(r["frac_positive"])))
    lines += [
        "",
        f"**Verdict:** {p4.get('verdict', 'n/a')}",
        "",
        "## Overall read",
        "",
        report.get("overall_verdict", ""),
        "",
        "**Caveats.** Linear weekly cross-sectional residualization cannot remove nonlinear",
        "LightGBM characteristic usage or interactions; characteristic measurement error",
        "attenuates removal (biasing toward residual IC); and rank-z orthogonalization does",
        "not identify whether the score is a factor proxy or a genuine multi-characteristic",
        "stock-selection signal. Where the probes cannot distinguish factor tilt from",
        "stock-selection skill, that is stated rather than resolved.",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def overall_verdict(report: dict) -> str:
    p1d = report["probe1_within_top_set"]["top_decile"]
    p2 = report["probe2_orthogonalization"]
    p3 = report["probe3_long_book"]
    j = p2["joint_all_characteristics"]
    t_ret = p1d["within_set_ic_vs_fwd_ret"]["t_nw"]
    t_lab = p1d["within_set_ic_vs_label_rank"]["t_nw"]
    t_spread = p1d["top_minus_bottom_t_nw"]
    dollar_detectable = ((np.isfinite(t_ret) and abs(t_ret) >= 2)
                         or (np.isfinite(t_spread) and abs(t_spread) >= 2))
    parts = [
        "The reviewer's two claims were probed directly. ",
    ]
    if dollar_detectable:
        parts.append(
            f"(1) Within-top-decile ordering carries statistically detectable raw-dollar "
            f"forward-return information (within-set fwd_ret IC NW t={_fmt(t_ret, 2)}, "
            f"bucket spread NW t={_fmt(t_spread, 2)}); the 'no incremental information "
            "inside the top decile' claim is not supported at the unadjusted level. ")
    else:
        parts.append(
            f"(1) Within-top-decile ordering carries no detectable raw-dollar "
            f"forward-return information (within-set fwd_ret IC NW t={_fmt(t_ret, 2)}, "
            f"bucket spread NW t={_fmt(t_spread, 2)}, buckets non-monotone). The "
            f"within-set IC vs the industry-residualized (within-group) rank label is {_fmt(p1d['within_set_ic_vs_label_rank']['mean'])} "
            f"(NW t={_fmt(t_lab, 2)}), but it does not translate into dollar separation, "
            "so in economic terms the reviewer's claim that within-top-N ordering adds "
            "little — and that conviction weighting inside the top set is not evidenced "
            "to help — is supported. ")
    frac = j.get("residual_ic_fraction_of_baseline", np.nan)
    jt = j.get("t_nw", np.nan)
    if np.isfinite(frac) and (frac <= 0.25 or (np.isfinite(jt) and abs(jt) < 2)):
        parts.append(
            f"(2) Joint characteristic residualization collapses the score's rank IC "
            f"(residual {_pct(frac)} of baseline, NW t={_fmt(jt, 2)}); the factor-tilt "
            "hypothesis survives the cheap linear probe. ")
    else:
        parts.append(
            f"(2) A statistically detectable residual IC survives joint characteristic "
            f"removal ({_pct(frac)} of baseline, NW t={_fmt(jt, 2)}); the strongest form of "
            "the factor-tilt hypothesis — that the score is nothing but these six linear "
            "characteristics — is not supported, but this probe cannot distinguish factor "
            "tilt through nonlinear usage, interactions, or unmeasured characteristics from "
            "stock-selection skill. ")
    t_a = p3.get("ols_vs_market_ticker", {}).get("t_alpha_nw", np.nan)
    parts.append(
        f"(3) The monthly top-20 long book carries beta "
        f"{_fmt(p3.get('ols_vs_market_ticker', {}).get('beta'), 2)} with intercept NW "
        f"t={_fmt(t_a, 2)} vs the market proxy; this single-factor regression removes only "
        "market beta and is not a multi-factor attribution.")
    return "".join(parts)


def build_report(cfg: dict) -> dict:
    out_dir = Path(cfg["paths"]["out_dir"])
    json_path = out_dir / "factor_attribution44.json"
    md_path = out_dir / "factor_attribution44.md"
    report = {
        "artifact_schema": "factor_attribution44_v1",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "validation_window": "feature Fridays of the certified cache, strict pre-2025 label exits",
        "holdout_policy": ("holdout starts 2025-01-01; predictions are AM18-masked (label exit "
                           "strictly pre-holdout); monthly holding windows must end strictly "
                           "pre-holdout"),
        "baseline_model": "lgbm horizon-5 label_rank certified prediction-only strict cache",
        "label_definition": (
            "label_rank = within-(date, industry-group) percentile rank of fwd_ret minus "
            "the group median — industry-median residualization only. Within-group ranks "
            "are invariant to the median shift, so label_rank is equivalently the "
            "within-group rank of raw fwd_ret. The market/beta-residualized variant is a "
            "different column (label_rank_mkt, market-only residualization ranked across "
            "the full date cross-section) and is not the label used here."),
        "market_ticker": cfg["flight"]["market_ticker"],
        "units": {
            "ic": "Spearman correlation units",
            "fwd_ret": "simple return fraction per 5d label window; bps where noted",
            "portfolio_returns": "simple monthly open-to-open return fractions",
        },
    }
    panel = load_or_fetch_panel(cfg)
    lab = pd.read_parquet(out_dir / cfg["paths"]["labels_5d"])
    baseline = load_validation_baseline(cfg, panel=panel, lab=lab)
    feature_dates = pd.DatetimeIndex(sorted(baseline["date"].unique()))
    hs = holdout_start_date(lab["date"], cfg["harness"]["holdout_years"])
    report["holdout_start"] = str(pd.Timestamp(hs).date()) if hs is not None else None
    report["n_validation_weeks"] = int(len(feature_dates))

    print("[p44] building characteristic matrices", flush=True)
    residuals = pd.read_parquet(out_dir / cfg["paths"]["residuals"])
    pit_path = out_dir / "pit_regime.parquet"
    pit = pd.read_parquet(pit_path) if pit_path.exists() else None
    uni_path = out_dir / cfg["paths"]["universe"]
    active = (sorted(pd.read_parquet(uni_path)["ticker"].unique())
              if uni_path.exists() else None)
    mats = characteristic_matrices(
        panel, feature_dates, cfg, residuals=residuals, pit_regime=pit,
        active_universe_tickers=active)
    chars_long = stack_characteristics(mats)
    merged = baseline.merge(chars_long, on=["date", "ticker"], how="left")
    missing_chars = [c for c in ORTHOGONALIZATION_CHARS + PROXY_EXTRA_CHARS
                     if c not in merged.columns]
    if missing_chars:
        print(f"[p44] WARNING: characteristic columns missing from merged frame "
              f"and excluded from residualization/correlation probes: "
              f"{missing_chars}", flush=True)
    report["missing_characteristics"] = missing_chars
    report["characteristic_coverage"] = {
        c: float(merged[c].notna().mean()) for c in merged.columns
        if c in set(mats) or c in ORTHOGONALIZATION_CHARS or c in PROXY_EXTRA_CHARS
    }

    print("[p44] P1 within-top-set monotonicity", flush=True)
    report["probe1_within_top_set"] = {
        "top_decile": within_top_set_monotonicity(merged, mode="decile"),
        "top_30": within_top_set_monotonicity(merged, mode="top_n", top_n=30),
    }

    print("[p44] P2 score orthogonalization", flush=True)
    report["probe2_orthogonalization"] = orthogonalization_table(
        merged, ORTHOGONALIZATION_CHARS)

    print("[p44] P3 long-book monthly attribution", flush=True)
    report["probe3_long_book"] = long_book_attribution(
        baseline[["date", "ticker", "pred"]], panel,
        holdout_start=hs, top_n=20, market_ticker=cfg["flight"]["market_ticker"])

    print("[p44] P4 proxy check", flush=True)
    all_chars = ORTHOGONALIZATION_CHARS + PROXY_EXTRA_CHARS
    corr = score_characteristic_correlations(merged, all_chars)
    report["probe4_score_characteristic_correlations"] = corr
    report["probe4_proxy_check"] = proxy_check(corr)
    report["overall_verdict"] = overall_verdict(report)
    report["method_caveats"] = [
        ("Linear rank-z orthogonalization cannot remove nonlinear LightGBM characteristic "
         "usage or interactions; residual IC after joint removal is an upper bound on the "
         "linearly-explained share, not proof of stock-selection skill."),
        ("Characteristic measurement error attenuates residualization, biasing toward "
         "apparent residual IC."),
        ("The within-top-set probes condition on the score-selected set; within-set rank "
         "association is exactly the estimand the reviewer's conviction-weighting claim "
         "concerns."),
        ("The monthly long-book regression removes only single-market beta; it is not a "
         "multi-factor attribution and a nonzero intercept does not rule out factor tilt."),
    ]
    report["status"] = "complete"
    write_json(json_path, report)
    write_markdown(md_path, report)
    print(f"[p44] wrote {json_path} and {md_path}", flush=True)
    return report


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="config/statarb.yaml")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    return build_report(cfg)


if __name__ == "__main__":
    main()
