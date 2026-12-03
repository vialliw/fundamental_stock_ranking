"""P4.2 alpha-decomposition diagnostics (validation-only measurement).

Refits use :func:`backtest.run_backtest` unchanged, so the purged expanding-window
protocol, cache contract, feature ordering, and strict pre-holdout masking are
identical to the certified baseline.  No holdout outcomes are used.

This v2 implementation corrects the P42-T2 review findings: both economically
coherent joint industry/beta residualizations are reported on a common complete-
case sample; decile-shape inference uses week-level bootstrap intervals rather
than inversion counting; rank and dollar estimands are compared qualitatively,
not through a ratio of t-statistics; and persistence/lag/middle-tail probes are
reported explicitly.
"""
from __future__ import annotations

import argparse
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from .backtest import PREDICTION_CACHE_COLUMNS, _cache_path, run_backtest
from .experiments import holdout_start_date, preholdout_feat_mask
from .prices import load_config, load_or_fetch_panel, pivot
from .verify import nw_tstat, weekly_ic

PRICE_VOLUME_BASE = [
    "mom_12_1", "mom_6_1", "rev_1w", "rev_1m", "resid_cum5", "resid_z",
    "vol_20d", "idio_vol", "amihud", "abnormal_vol", "turnover_chg",
    "vol_of_vol",
]
FUND_VALUATION_BASE = ["earnings_yield", "book_price"]
FUND_PURE_BASE = ["roe", "gross_profitability", "fcf_margin"]
FUND_ALL_BASE = FUND_PURE_BASE + FUND_VALUATION_BASE
REVERSAL_BASE = ["rev_1w", "rev_1m", "resid_cum5", "resid_z"]
VARIANT_NAMES = [
    "FUND_ONLY", "FUND_PURE_ONLY", "PRICE_ONLY", "MINUS_REVERSAL",
    "REVERSAL_ONLY",
]
HORIZON = 5
MODEL = "lgbm"
LABEL_COL = "label_rank"
NW_LAG = 2  # ceil(5 / 5) + 1, matching certified H5 diagnostics
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_CI_LEVEL = 0.95
BOOTSTRAP_SEED = 20261203

# Corrected joint residualization columns.  The superseded construction that
# subtracted full beta after industry-median subtraction is intentionally absent.
BETA_FIRST_INDUSTRY_COL = "resid_beta_first_industry_dollar"
INDUSTRY_EXCESS_BETA_COL = "resid_industry_excess_beta_dollar"
INDUSTRY_ONLY_COL = "resid_industry_dollar"


def with_disp(cols: Iterable[str]) -> list[str]:
    """Return base columns followed by their ``_disp`` companions."""
    cols = list(cols)
    return cols + [c + "_disp" for c in cols]


def ordered_subset(wanted: Iterable[str], available: Iterable[str]) -> list[str]:
    """Subset ``wanted`` while preserving certified matrix column order."""
    wanted_set = set(wanted)
    return [c for c in available if c in wanted_set]


def feature_subsets(feature_columns: list[str]) -> dict[str, list[str]]:
    """The five proper R2.1 feature subsets, exactly as specified."""
    reversal = set(with_disp(REVERSAL_BASE))
    wanted = {
        "FUND_ONLY": with_disp(FUND_ALL_BASE),
        "FUND_PURE_ONLY": with_disp(FUND_PURE_BASE),
        "PRICE_ONLY": with_disp(PRICE_VOLUME_BASE),
        "MINUS_REVERSAL": [c for c in feature_columns if c not in reversal],
        "REVERSAL_ONLY": with_disp(REVERSAL_BASE),
    }
    return {k: ordered_subset(v, feature_columns) for k, v in wanted.items()}


def load_certified_feature_columns(cfg: dict) -> list[str]:
    """Feature order from the certified baseline prediction-cache metadata."""
    meta_path = _cache_path(cfg, HORIZON, LABEL_COL, MODEL).with_suffix(".json")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    cols = list(meta["feature_columns"])
    if len(cols) != 34:
        raise ValueError(f"certified baseline metadata has {len(cols)} features, expected 34")
    return cols


def _series_stats(x: pd.Series) -> dict:
    """Descriptive stats for a weekly/transition series."""
    x = pd.Series(x).dropna()
    n = int(len(x))
    mean = float(x.mean()) if n else np.nan
    std = float(x.std()) if n > 1 else np.nan
    t = float(mean / (std / np.sqrt(n))) if n > 1 and std > 0 else np.nan
    if isinstance(x.index, pd.DatetimeIndex):
        by_year = {str(k): float(v) for k, v in x.groupby(x.index.year).mean().items()}
    else:
        by_year = {}
    return {
        "n": n,
        "n_weeks": n,  # backward-compatible alias for weekly IC series
        "mean": mean,
        "median": float(x.median()) if n else np.nan,
        "std": std,
        "t": t,
        "icir": float(mean / std) if n > 1 and std > 0 else np.nan,
        "frac_positive": float((x > 0).mean()) if n else np.nan,
        "q05": float(x.quantile(0.05)) if n else np.nan,
        "q95": float(x.quantile(0.95)) if n else np.nan,
        "by_year_mean": by_year,
    }


def ic_stats(pred: pd.DataFrame, label_col: str = LABEL_COL) -> dict:
    """Weekly Spearman rank-IC series statistics required by R2.1."""
    ic = weekly_ic(pred, label_col=label_col)
    out = _series_stats(ic)
    out["t_nw"] = nw_tstat(ic, NW_LAG)
    return out


def assign_deciles(scores: pd.Series, n_deciles: int = 10) -> pd.Series:
    """Assign cross-sectional ordinal deciles 1..N with deterministic ties."""
    s = pd.Series(scores)
    r = s.rank(method="first")
    n = int(s.notna().sum())
    out = pd.Series(np.nan, index=s.index, dtype=float)
    if n == 0:
        return out
    bins = np.ceil(r / n * n_deciles).clip(1, n_deciles)
    out.loc[s.notna()] = bins.loc[s.notna()].astype(float)
    return out


def weekly_decile_frame(df: pd.DataFrame, ret_col: str = "fwd_ret",
                        pred_col: str = "pred", n_deciles: int = 10) -> pd.DataFrame:
    """Per-week, per-decile mean outcomes and counts."""
    rows = []
    need = ["date", "ticker", pred_col, ret_col]
    clean = df[need].dropna(subset=[pred_col, ret_col])
    for d, g0 in clean.groupby("date", sort=True):
        if len(g0) < n_deciles:
            continue
        g = g0.copy()
        g["decile"] = assign_deciles(g[pred_col], n_deciles)
        for dec, gg in g.groupby("decile", sort=True):
            rows.append({
                "date": d,
                "decile": int(dec),
                "mean_ret": float(gg[ret_col].mean()),
                "count": int(len(gg)),
            })
    return pd.DataFrame(rows)


def _unit_profile(outcome_unit: str) -> tuple[float, str, str]:
    """Scale, displayed unit, and native unit for an outcome type."""
    if outcome_unit in {"dollar_return", "return", "fwd_ret"}:
        return 1e4, "bps_per_5d_week", "simple_return_fraction_per_5d_week"
    if outcome_unit in {"rank", "label_rank", "rank_units"}:
        return 1.0, "rank_units", "cross_sectional_percentile_rank_unit_interval"
    raise ValueError(f"unknown outcome_unit {outcome_unit!r}")


def _dist_summary(x: np.ndarray, ci_level: float = BOOTSTRAP_CI_LEVEL) -> dict:
    """Mean/std/percentile interval for one bootstrap distribution."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) == 0:
        return {"mean": np.nan, "std": np.nan, "ci_lower": np.nan, "ci_upper": np.nan}
    alpha = 1.0 - ci_level
    return {
        "mean": float(np.mean(x)),
        "std": float(np.std(x, ddof=1)) if len(x) > 1 else 0.0,
        "ci_lower": float(np.quantile(x, alpha / 2.0)),
        "ci_upper": float(np.quantile(x, 1.0 - alpha / 2.0)),
    }


def bootstrap_weekly_decile_inference(wd: pd.DataFrame, n_deciles: int = 10,
                                      n_boot: int = BOOTSTRAP_DRAWS,
                                      seed: int = BOOTSTRAP_SEED,
                                      scale: float = 1.0,
                                      ci_level: float = BOOTSTRAP_CI_LEVEL) -> dict:
    """Week-level bootstrap intervals for decile means and differences.

    Weeks are the resampling unit.  For each draw, weeks are resampled with
    replacement and the across-week mean of each prediction-decile outcome is
    recomputed.  The top-minus-bottom spread, every adjacent-decile difference,
    and the D2..D9 middle range are derived inside each draw.  Percentile
    intervals are univariate (not simultaneous) intervals.

    Only weeks with a complete decile panel enter the bootstrap.  ``scale``
    converts native outcome units into the reported unit (1e4 for bps, 1 for
    rank units).
    """
    empty = {
        "n_draws": int(n_boot),
        "ci_level": float(ci_level),
        "resampling_unit": "week",
        "n_weeks_with_complete_decile_panel": 0,
        "decile_means": {},
        "top_minus_bottom": {},
        "adjacent_differences": {},
        "middle_d2_d9_range": {},
        "middle_d2_d9_slope_per_decile": {},
    }
    if wd.empty or n_boot <= 0:
        return empty
    mat_df = wd.pivot(index="date", columns="decile", values="mean_ret").sort_index()
    mat_df = mat_df.reindex(columns=list(range(1, n_deciles + 1)))
    complete = mat_df.dropna(axis=0, how="any")
    if complete.empty:
        return empty
    mat = complete.to_numpy(dtype=float) * scale
    T = len(mat)
    rng = np.random.default_rng(seed)
    probs = np.full(T, 1.0 / T)
    # A multinomial count vector is exactly a with-replacement week resample;
    # ordering of the sampled weeks is irrelevant for across-week means.
    counts = rng.multinomial(T, probs, size=n_boot).astype(float)
    boot_means = (counts @ mat) / float(T)
    spread = boot_means[:, n_deciles - 1] - boot_means[:, 0]
    adjacent = np.diff(boot_means, axis=1)
    if n_deciles >= 9:
        middle = boot_means[:, 1:9]
        middle_range = middle.max(axis=1) - middle.min(axis=1)
        x = np.arange(2, 10, dtype=float)
        xc = x - x.mean()
        middle_slope = (middle @ xc) / float((xc * xc).sum())
    else:
        middle_range = np.full(n_boot, np.nan)
        middle_slope = np.full(n_boot, np.nan)

    return {
        "n_draws": int(n_boot),
        "ci_level": float(ci_level),
        "resampling_unit": "week",
        "n_weeks_with_complete_decile_panel": int(T),
        "decile_means": {
            str(d): _dist_summary(boot_means[:, d - 1], ci_level)
            for d in range(1, n_deciles + 1)
        },
        "top_minus_bottom": _dist_summary(spread, ci_level),
        "adjacent_differences": {
            f"D{d + 1}_minus_D{d}": _dist_summary(adjacent[:, d - 1], ci_level)
            for d in range(1, n_deciles)
        },
        "middle_d2_d9_range": _dist_summary(middle_range, ci_level),
        "middle_d2_d9_slope_per_decile": _dist_summary(middle_slope, ci_level),
        "interval_type": "univariate percentile bootstrap; not simultaneous/family-wise",
    }


def decile_metrics(df: pd.DataFrame, ret_col: str = "fwd_ret",
                   pred_col: str = "pred", n_deciles: int = 10,
                   outcome_unit: str = "dollar_return",
                   n_bootstrap: int = BOOTSTRAP_DRAWS,
                   bootstrap_seed: int = BOOTSTRAP_SEED) -> dict:
    """Decile means, top-minus-bottom statistics, and week-bootstrap intervals.

    Canonical numeric fields are ``decile_means`` and ``top_minus_bottom`` and
    are always accompanied by explicit unit metadata.  ``*_bps`` aliases are
    emitted only for dollar-return outcomes, never for rank-unit outcomes.
    """
    scale, unit, native_unit = _unit_profile(outcome_unit)
    wd = weekly_decile_frame(df, ret_col=ret_col, pred_col=pred_col, n_deciles=n_deciles)
    out = {
        "outcome_column": ret_col,
        "outcome_unit": outcome_unit,
        "units": {
            "native_outcome": native_unit,
            "outcome": unit,
            "decile_means": unit,
            "top_minus_bottom": unit,
            "bootstrap": unit,
        },
        "n_weeks": 0,
        "decile_means": {},
        "decile_counts_mean": {},
        "top_minus_bottom": np.nan,
        "top_minus_bottom_t": np.nan,
        "top_minus_bottom_t_nw": np.nan,
        "mean_cross_sectional_count": np.nan,
        "min_cross_sectional_count": 0,
        "max_cross_sectional_count": 0,
        "cross_sectional_count_by_week": {},
        "weekly_table": [],
        "bootstrap": bootstrap_weekly_decile_inference(
            pd.DataFrame(columns=["date", "decile", "mean_ret", "count"]),
            n_deciles=n_deciles, n_boot=n_bootstrap, scale=scale),
    }
    if outcome_unit in {"dollar_return", "return", "fwd_ret"}:
        out["decile_mean_bps"] = {}
        out["top_minus_bottom_bps"] = np.nan
    if wd.empty:
        return out

    pivot_ret = wd.pivot(index="date", columns="decile", values="mean_ret").sort_index()
    pivot_n = wd.pivot(index="date", columns="decile", values="count").sort_index()
    means = pivot_ret.mean(skipna=True)
    top = pivot_ret[n_deciles] if n_deciles in pivot_ret else pd.Series(index=pivot_ret.index, dtype=float)
    bottom = pivot_ret[1] if 1 in pivot_ret else pd.Series(index=pivot_ret.index, dtype=float)
    spread = (top - bottom).dropna()
    counts = pivot_n.mean(skipna=True)
    cs_counts = wd.groupby("date")["count"].sum()

    weekly_rows = []
    for _, r in wd.iterrows():
        value = float(r["mean_ret"] * scale)
        row = {
            "date": str(pd.Timestamp(r["date"]).date()),
            "decile": int(r["decile"]),
            "mean": value,
            "count": int(r["count"]),
        }
        if outcome_unit in {"dollar_return", "return", "fwd_ret"}:
            row["mean_bps"] = value
        else:
            row["mean_rank_units"] = value
        weekly_rows.append(row)

    decile_means = {str(int(k)): float(v * scale) for k, v in means.items()}
    tb = float(spread.mean() * scale) if len(spread) else np.nan
    out.update({
        "n_weeks": int(len(pivot_ret)),
        "decile_means": decile_means,
        "decile_counts_mean": {str(int(k)): float(v) for k, v in counts.items()},
        "top_minus_bottom": tb,
        "top_minus_bottom_t": (float(spread.mean() / (spread.std() / np.sqrt(len(spread))))
                               if len(spread) > 1 and spread.std() > 0 else np.nan),
        "top_minus_bottom_t_nw": nw_tstat(spread, NW_LAG),
        "mean_cross_sectional_count": float(cs_counts.mean()),
        "min_cross_sectional_count": int(cs_counts.min()),
        "max_cross_sectional_count": int(cs_counts.max()),
        "cross_sectional_count_by_week": {
            str(pd.Timestamp(d).date()): int(v) for d, v in cs_counts.items()
        },
        "weekly_table": weekly_rows,
        "bootstrap": bootstrap_weekly_decile_inference(
            wd, n_deciles=n_deciles, n_boot=n_bootstrap,
            seed=bootstrap_seed, scale=scale),
    })
    if outcome_unit in {"dollar_return", "return", "fwd_ret"}:
        out["decile_mean_bps"] = dict(decile_means)
        out["top_minus_bottom_bps"] = tb
    return out


def summarize_variant_predictions(pred: pd.DataFrame,
                                  n_bootstrap: int = BOOTSTRAP_DRAWS) -> dict:
    """All R2.1 validation statistics for one strict validation prediction frame."""
    return {
        "rank_ic": ic_stats(pred, LABEL_COL),
        "raw_fwd_ret_deciles": decile_metrics(
            pred, "fwd_ret", outcome_unit="dollar_return", n_bootstrap=n_bootstrap),
        "n_rows": int(len(pred)),
        "feature_date_min": str(pd.to_datetime(pred["date"]).min().date()) if len(pred) else None,
        "feature_date_max": str(pd.to_datetime(pred["date"]).max().date()) if len(pred) else None,
    }


def load_validation_prediction_cache(cfg: dict, cache: Path,
                                     panel: pd.DataFrame | None = None,
                                     lab: pd.DataFrame | None = None) -> pd.DataFrame:
    """Strictly validation-masked predictions with labels freshly joined."""
    pred = pd.read_parquet(cache)
    if list(pred.columns) != PREDICTION_CACHE_COLUMNS:
        raise ValueError(f"prediction cache schema violation in {cache}: {list(pred.columns)}")
    pred["date"] = pd.to_datetime(pred["date"]).astype("datetime64[ns]")
    if lab is None:
        lab = pd.read_parquet(Path(cfg["paths"]["out_dir"]) / cfg["paths"]["labels_5d"])
    lab = lab.copy()
    lab["date"] = pd.to_datetime(lab["date"]).astype("datetime64[ns]")
    if panel is None:
        panel = load_or_fetch_panel(cfg)
    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))
    hs = holdout_start_date(lab["date"], cfg["harness"]["holdout_years"])
    mask = preholdout_feat_mask(pred["date"], HORIZON, trading_days, hs)
    pred = pred[mask.to_numpy()].copy()
    return pred.merge(lab, on=["date", "ticker"], how="inner")


def load_validation_baseline(cfg: dict, panel: pd.DataFrame | None = None,
                             lab: pd.DataFrame | None = None) -> pd.DataFrame:
    """Certified baseline cache rows after the strict pre-holdout mask."""
    return load_validation_prediction_cache(
        cfg, _cache_path(cfg, HORIZON, LABEL_COL, MODEL), panel=panel, lab=lab)


def load_validation_variant(cfg: dict, name: str,
                            panel: pd.DataFrame | None = None,
                            lab: pd.DataFrame | None = None) -> pd.DataFrame:
    """Strictly validation-masked rows from one P4.2 prediction-only cache."""
    cache = _cache_path(cfg, HORIZON, LABEL_COL, MODEL,
                        cache_tag="decomp42_" + name.lower())
    return load_validation_prediction_cache(cfg, cache, panel=panel, lab=lab)


def cross_sectional_residualize(df: pd.DataFrame, y_col: str,
                                x_cols: list[str]) -> pd.DataFrame:
    """Per-date OLS residual of ``y_col`` on an intercept plus ``x_cols``."""
    out = []
    min_n = max(20, len(x_cols) + 2)
    for d, g0 in df.groupby("date", sort=True):
        cols = ["ticker", y_col] + list(x_cols)
        g = g0[cols].dropna()
        if len(g) < min_n:
            continue
        y = g[y_col].to_numpy(float)
        xmat = g[list(x_cols)].to_numpy(float)
        xmat = np.column_stack([np.ones(len(xmat)), xmat])
        beta, *_ = np.linalg.lstsq(xmat, y, rcond=None)
        resid = y - xmat @ beta
        out.append(pd.DataFrame({"date": d, "ticker": g["ticker"].to_numpy(),
                                 "residual": resid}))
    if not out:
        return pd.DataFrame(columns=["date", "ticker", "residual"])
    return pd.concat(out, ignore_index=True)


def reversal_residualized_ic(cfg: dict, baseline: pd.DataFrame | None = None) -> dict:
    """R2.2 reversal-residualized baseline rank IC, single and joint.

    This is deliberately a narrow linear-marginal diagnostic.  It does not
    identify total reversal contribution in a nonlinear, retrained LightGBM model.
    """
    if baseline is None:
        baseline = load_validation_baseline(cfg)
    feats = pd.read_parquet(Path(cfg["paths"]["out_dir"]) / cfg["paths"]["features"])
    feats["date"] = pd.to_datetime(feats["date"]).astype("datetime64[ns]")
    xcols = list(REVERSAL_BASE)
    df = baseline.merge(feats[["date", "ticker"] + xcols], on=["date", "ticker"], how="left")
    base_ic = ic_stats(df, LABEL_COL)
    result = {"baseline_rank_ic": base_ic, "reversal_features_joint": xcols}
    for key, xs in [("rev_1w_only", ["rev_1w"]), ("reversal_complex_joint", xcols)]:
        rr = cross_sectional_residualize(df, "pred", xs)
        m = rr.merge(df[["date", "ticker", LABEL_COL]], on=["date", "ticker"], how="inner")
        m = m.rename(columns={"residual": "pred"})
        st = ic_stats(m[["date", "ticker", "pred", LABEL_COL]], LABEL_COL)
        matched = df.merge(rr[["date", "ticker"]], on=["date", "ticker"], how="inner")
        matched_base = ic_stats(matched, LABEL_COL)
        result[key] = {
            "x_columns": xs,
            "rank_ic": st,
            "baseline_rank_ic_matched_complete_cases": matched_base,
            "ic_delta_baseline_minus_residualized": matched_base["mean"] - st["mean"],
            "ic_delta_vs_full_baseline_sample": base_ic["mean"] - st["mean"],
        }
    result["interpretation_caveat"] = (
        "These regressions measure only the linear cross-sectional marginal component of the "
        "already-fitted baseline prediction. Separately, a retrained MINUS_REVERSAL comparison "
        "measures only marginal/redundant value under retraining, not total reversal value. "
        "LightGBM can use reversal nonlinearly and through interactions, and retrained "
        "MINUS_REVERSAL trees can substitute correlated momentum, liquidity, and volatility "
        "features. Therefore small residualization or ablation deltas do not mean reversal "
        "information is unimportant in total."
    )
    return result


def industry_median_residual(df: pd.DataFrame, ret_col: str = "fwd_ret",
                             group_col: str = "group") -> pd.Series:
    """Within-(date,group) median-subtracted dollar returns (labels.py method)."""
    med = df.groupby(["date", group_col])[ret_col].transform("median")
    return df[ret_col] - med


def market_beta_residual(values: pd.Series, beta: pd.Series,
                         market_forward_return: pd.Series) -> pd.Series:
    """Subtract beta times the market forward return row-wise."""
    return values - beta * market_forward_return


def add_corrected_joint_residual_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Add industry-only and both corrected joint industry/beta residual columns.

    Input columns required: ``date``, ``group``, ``fwd_ret``, ``beta_mkt``, and
    ``spy_fwd_ret``.  This pure row/table transformation is kept separate from
    data loading so the two constructions are directly unit-testable.
    """
    out = df.copy()
    out[INDUSTRY_ONLY_COL] = industry_median_residual(out, "fwd_ret", "group")

    # A: beta-first market residual, then industry/shared-group median residual.
    out["beta_first_market_residual"] = market_beta_residual(
        out["fwd_ret"], out["beta_mkt"], out["spy_fwd_ret"])
    med_beta_first = out.groupby(["date", "group"])["beta_first_market_residual"].transform("median")
    out[BETA_FIRST_INDUSTRY_COL] = out["beta_first_market_residual"] - med_beta_first

    # B: industry median first, then only the stock's excess beta over the
    # same date/group median beta times the market forward return.
    out["group_median_beta_mkt"] = out.groupby(["date", "group"])["beta_mkt"].transform("median")
    out["excess_beta_mkt"] = out["beta_mkt"] - out["group_median_beta_mkt"]
    out[INDUSTRY_EXCESS_BETA_COL] = market_beta_residual(
        out[INDUSTRY_ONLY_COL], out["excess_beta_mkt"], out["spy_fwd_ret"])
    return out


def reconstruct_residual_dollar_label(cfg: dict, lab: pd.DataFrame | None = None,
                                      panel: pd.DataFrame | None = None) -> pd.DataFrame:
    """Reconstruct pre-rank dollar residuals using labels.py inputs and timing.

    Two joint industry/beta constructions are returned:

    A. ``resid_beta_first_industry_dollar``: first subtract full trailing-beta
       market exposure, ``r_i - beta_i r_m``, then subtract the same-date
       neutralization-group median of that market-residualized return.

    B. ``resid_industry_excess_beta_dollar``: first subtract the same-date
       neutralization-group median raw return, then subtract only excess-beta
       market exposure, ``(beta_i - median_{j in G} beta_j) r_m``.

    Construction B is the coherent industry-first order because the industry
    median already removes the group-median beta component of the market move.
    ``resid_industry_dollar`` is retained as the exact pre-rank ``label_rank``
    dollar residual audit series.  The misspecified industry-first/full-beta
    sequential construction is not emitted.
    """
    from .groups import resolve_groups
    from .labels import _ols_beta
    from .residuals import load_sic_classification

    out_dir = Path(cfg["paths"]["out_dir"])
    if lab is None:
        lab = pd.read_parquet(out_dir / cfg["paths"]["labels_5d"])
    lab = lab.copy()
    lab["date"] = pd.to_datetime(lab["date"]).astype("datetime64[ns]")

    members = pd.read_parquet(out_dir / cfg["paths"]["universe"])
    members["date"] = pd.to_datetime(members["date"]).astype("datetime64[ns]")
    cls = load_sic_classification().set_index("ticker")
    min_g = cfg.get("neutralization", {}).get("min_group_n", cfg["labels"]["median_min_n"])
    grp = resolve_groups(members, cls, min_g).rename("group").reset_index()
    df = lab.merge(grp, on=["date", "ticker"], how="left")

    if panel is None:
        panel = load_or_fetch_panel(cfg)
    close = pivot(panel, "Close")
    ret = close.pct_change(fill_method=None)
    mkt = cfg["flight"]["market_ticker"]
    window = cfg["labels"]["sensitivity_beta_window"]
    beta_wide = _ols_beta(ret.drop(columns=[mkt], errors="ignore"), ret[mkt], window)
    label_dates = pd.DatetimeIndex(sorted(df["date"].unique()))
    beta_at = beta_wide.reindex(label_dates, method="ffill")
    beta_long = beta_at.stack().rename("beta_mkt").reset_index()
    beta_long.columns = ["date", "ticker", "beta_mkt"]
    beta_long["date"] = beta_long["date"].astype("datetime64[ns]")
    df = df.merge(beta_long, on=["date", "ticker"], how="left")

    spy_fwd = lab.loc[lab["ticker"] == mkt, ["date", "fwd_ret"]].rename(
        columns={"fwd_ret": "spy_fwd_ret"})
    df = df.merge(spy_fwd, on="date", how="left")

    df = add_corrected_joint_residual_columns(df)

    return df[["date", "ticker", "fwd_ret", "label_rank", "group",
               INDUSTRY_ONLY_COL, "beta_mkt", "group_median_beta_mkt",
               "excess_beta_mkt", "spy_fwd_ret", "beta_first_market_residual",
               BETA_FIRST_INDUSTRY_COL, INDUSTRY_EXCESS_BETA_COL]]


def bootstrap_shape_assessment(tables: dict) -> dict:
    """Interval-based decile-shape summaries; no inversion-count test.

    The pre-specified within-middle screen inspects the seven adjacent intervals
    D3-D2 through D9-D8.  Tail steps are D2-D1 and D10-D9.  No binary
    flat/not-flat label is assigned; readers are given the intervals directly.
    """
    out = {}
    for name, tbl in tables.items():
        boot = tbl.get("bootstrap", {})
        adj = boot.get("adjacent_differences", {})
        middle_keys = [f"D{i + 1}_minus_D{i}" for i in range(2, 9)]  # D3-D2 ... D9-D8
        include_zero = 0
        for k in middle_keys:
            z = adj.get(k, {})
            if np.isfinite(z.get("ci_lower", np.nan)) and np.isfinite(z.get("ci_upper", np.nan)):
                include_zero += int(z["ci_lower"] <= 0.0 <= z["ci_upper"])
        unit = tbl.get("units", {}).get("outcome", "unknown")
        out[name] = {
            "method": ("week-level percentile bootstrap; within-middle adjacent intervals are "
                       "D3-D2 through D9-D8; tail steps are D2-D1 and D10-D9"),
            "units": unit,
            "within_middle_intervals_include_zero_count": int(include_zero),
            "within_middle_intervals_total": int(len(middle_keys)),
            "lower_tail_step_D2_minus_D1": adj.get("D2_minus_D1", {}),
            "upper_tail_step_D10_minus_D9": adj.get("D10_minus_D9", {}),
            "middle_d2_d9_range": boot.get("middle_d2_d9_range", {}),
            "middle_d2_d9_slope_per_decile": boot.get("middle_d2_d9_slope_per_decile", {}),
            "prespecified_shape_metric": (
                "middle_d2_d9_slope_per_decile: least-squares slope of bootstrapped decile means "
                "across D2..D9, in outcome units per decile step"
            ),
            "adjacent_difference_intervals": adj,
            "assessment_note": (
                "No inversion-count statistic or binary flat-middle label is used. "
                "Shape statements refer only to these week-bootstrap confidence intervals; "
                "they are univariate and not simultaneous."
            ),
        }
    return out


def decile_reconciliation(cfg: dict, baseline: pd.DataFrame | None = None,
                          n_bootstrap: int = BOOTSTRAP_DRAWS,
                          dollar: pd.DataFrame | None = None,
                          panel: pd.DataFrame | None = None,
                          lab: pd.DataFrame | None = None) -> dict:
    """R2.3 raw/residual-dollar/rank decile economics reconciliation.

    Every space is evaluated on the same complete-case intersection of rows
    having the baseline prediction and all five outcome spaces non-missing.
    """
    if baseline is None:
        baseline = load_validation_baseline(cfg, panel=panel, lab=lab)
    if dollar is None:
        dollar = reconstruct_residual_dollar_label(cfg, lab=lab, panel=panel)
    merged = baseline[["date", "ticker", "pred"]].merge(dollar, on=["date", "ticker"], how="inner")
    spaces = {
        "raw_fwd_ret": ("fwd_ret", "dollar_return"),
        "residual_beta_first_industry_dollar": (BETA_FIRST_INDUSTRY_COL, "dollar_return"),
        "residual_industry_excess_beta_dollar": (INDUSTRY_EXCESS_BETA_COL, "dollar_return"),
        "residual_industry_only_dollar": (INDUSTRY_ONLY_COL, "dollar_return"),
        "label_rank": ("label_rank", "rank"),
    }
    required = ["pred"] + [c for c, _ in spaces.values()]
    complete = merged.dropna(subset=required).copy()
    tables = {}
    for name, (col, unit) in spaces.items():
        x = complete[["date", "ticker", "pred", col]].rename(columns={col: "outcome"})
        tables[name] = decile_metrics(
            x, "outcome", outcome_unit=unit, n_bootstrap=n_bootstrap,
            bootstrap_seed=BOOTSTRAP_SEED + len(name))

    cs_counts = complete.groupby("date")["ticker"].size()
    missing_counts = {c: int(merged[c].isna().sum()) for c in required}
    common_ic = ic_stats(complete[["date", "ticker", "pred", "label_rank"]], LABEL_COL)
    full_ic = ic_stats(baseline, LABEL_COL)
    result = {
        "spaces": tables,
        "sample": {
            "definition": ("common complete-case intersection across baseline prediction, raw "
                           "fwd_ret, both corrected joint residualizations, industry-only dollar "
                           "residual, and label_rank"),
            "rows_after_prediction_label_merge": int(len(merged)),
            "rows_common_complete_case": int(len(complete)),
            "rows_excluded": int(len(merged) - len(complete)),
            "missing_rows_by_required_column_before_intersection": missing_counts,
            "n_weeks": int(complete["date"].nunique()),
            "feature_date_min": str(complete["date"].min().date()) if len(complete) else None,
            "feature_date_max": str(complete["date"].max().date()) if len(complete) else None,
            "mean_cross_sectional_count": float(cs_counts.mean()) if len(cs_counts) else np.nan,
            "min_cross_sectional_count": int(cs_counts.min()) if len(cs_counts) else 0,
            "max_cross_sectional_count": int(cs_counts.max()) if len(cs_counts) else 0,
        },
        "baseline_rank_ic_common_complete_case": common_ic,
        "baseline_rank_ic_full_validation_sample": full_ic,
        "flat_middle_tails_assessment": bootstrap_shape_assessment(tables),
        "rank_dollar_reconciliation": {
            "t_ratio_metric_withdrawn": True,
            "reason_t_ratio_is_invalid": (
                "Rank IC and top-minus-bottom dollar spreads are different estimands in different "
                "units with different sampling variation. Dividing their Newey-West t-statistics "
                "is not a valid effect-size measurement, so the previously reported ratio is withdrawn."
            ),
            "valid_comparison": (
                "Report the rank-IC distribution and bootstrap dollar/rank spread intervals side "
                "by side. The qualitative reconciliation is that strong, persistent ordinal "
                "rank-label association can coexist with small and uncertainty-prone economic "
                "separation in the extreme dollar deciles."
            ),
            "rank_ic_mean_common_sample": common_ic["mean"],
            "rank_ic_t_nw_common_sample_unadjusted": common_ic["t_nw"],
            "raw_spread_bps_common_sample": tables["raw_fwd_ret"]["top_minus_bottom"],
            "raw_spread_bootstrap_ci_bps": tables["raw_fwd_ret"]["bootstrap"]["top_minus_bottom"],
            "label_rank_spread_rank_units_common_sample": tables["label_rank"]["top_minus_bottom"],
            "label_rank_spread_bootstrap_ci_rank_units": tables["label_rank"]["bootstrap"]["top_minus_bottom"],
        },
        "methodology_note": (
            "A = beta-first-then-industry-median: (r - beta*r_mkt), then subtract the group "
            "median of that quantity. B = industry-first-then-excess-beta: subtract the raw "
            "group median, then subtract (beta_i - median beta_G)*r_mkt. Both use trailing "
            "120-trading-day beta fitted through the feature date and the same 5d SPY forward "
            "window as labels.py. All spaces share one complete-case sample."
        ),
    }
    return result


def week_to_week_rank_autocorrelation(df: pd.DataFrame, value_col: str,
                                      min_overlap: int = 20) -> pd.DataFrame:
    """Week-to-week cross-sectional Spearman rank autocorrelation of a value."""
    need = ["date", "ticker", value_col]
    clean = df[need].dropna().copy()
    if clean.empty:
        return pd.DataFrame(columns=["date", "next_date", "spearman_rank_autocorr", "n_overlap"])
    wide = clean.pivot(index="date", columns="ticker", values=value_col).sort_index()
    if len(wide) < 2:
        return pd.DataFrame(columns=["date", "next_date", "spearman_rank_autocorr", "n_overlap"])
    # Spearman correlation is Pearson correlation of within-week cross-sectional ranks.
    ranks = wide.rank(axis=1, method="average").to_numpy(dtype=float)
    rows = []
    dates = list(wide.index)
    for i in range(len(wide) - 1):
        x = ranks[i]
        y = ranks[i + 1]
        ok = np.isfinite(x) & np.isfinite(y)
        n = int(ok.sum())
        if n < min_overlap:
            continue
        xx = x[ok] - x[ok].mean()
        yy = y[ok] - y[ok].mean()
        den = np.sqrt(float((xx * xx).sum() * (yy * yy).sum()))
        rho = float((xx * yy).sum() / den) if den > 0 else np.nan
        rows.append({"date": dates[i], "next_date": dates[i + 1],
                     "spearman_rank_autocorr": rho, "n_overlap": n})
    return pd.DataFrame(rows)


def summarize_autocorrelation_probe(ac: pd.DataFrame) -> dict:
    """Summarize a transition-level rank-autocorrelation table."""
    if ac.empty:
        return {"n_transitions": 0, "mean": np.nan, "median": np.nan, "std": np.nan,
                "frac_positive": np.nan, "mean_n_overlap": np.nan,
                "q05": np.nan, "q95": np.nan}
    s = ac.set_index("date")["spearman_rank_autocorr"]
    out = _series_stats(s)
    out["n_transitions"] = int(len(ac))
    out["mean_n_overlap"] = float(ac["n_overlap"].mean())
    out["min_n_overlap"] = int(ac["n_overlap"].min())
    out["max_n_overlap"] = int(ac["n_overlap"].max())
    return out


def lagged_ic_decay(pred: pd.DataFrame, label_col: str = LABEL_COL,
                    min_n: int = 20, label_frame: pd.DataFrame | None = None) -> dict:
    """Contemporaneous vs next-week-label Spearman IC for the same predictions.

    The lag-1 row uses this week's prediction date as its grouping index but the
    same ticker's label from the next strict-validation feature week.  The
    contemporaneous matched IC is recomputed on exactly those rows so the decay
    ratio compares like with like.
    """
    clean = pred[["date", "ticker", "pred", label_col]].dropna().copy()
    dates = pd.DatetimeIndex(sorted(clean["date"].unique()))
    if len(dates) < 2 or clean.empty:
        empty_stats = _series_stats(pd.Series(dtype=float))
        return {"contemporaneous_ic_matched": empty_stats, "lagged_1w_ic": empty_stats,
                "decay_ratio": np.nan, "decay_ratio_definition": "lagged mean / contemporaneous matched mean"}
    next_of = {d: dates[i + 1] for i, d in enumerate(dates) if i + 1 < len(dates)}
    cur = clean.copy()
    cur["next_date"] = cur["date"].map(next_of)
    if label_frame is None:
        # Backward-compatible fallback used by unit tests. Production report
        # passes the full strict-validation label panel instead, so next-week
        # labels are not conditioned on next-week feature completeness.
        nxt_src = clean[["date", "ticker", label_col]].copy()
        label_source = "prediction-frame rows (feature-complete next week)"
    else:
        nxt_src = label_frame[["date", "ticker", label_col]].copy()
        nxt_src["date"] = pd.to_datetime(nxt_src["date"]).astype("datetime64[ns]")
        nxt_src = nxt_src[nxt_src["date"].isin(set(dates))]
        nxt_src = nxt_src.dropna(subset=[label_col])
        label_source = "full strict-validation label panel (not conditioned on next-week features)"
    nxt = nxt_src.rename(columns={"date": "next_date", label_col: "next_label"})
    m = cur.dropna(subset=["next_date"]).merge(nxt, on=["next_date", "ticker"], how="inner")
    rows = []
    for d, g in m.groupby("date", sort=True):
        if len(g) < min_n:
            continue
        rows.append({
            "date": d,
            "lagged_1w_ic": g["pred"].rank().corr(g["next_label"].rank()),
            "contemporaneous_ic_matched": g["pred"].rank().corr(g[label_col].rank()),
            "n": int(len(g)),
        })
    z = pd.DataFrame(rows)
    if z.empty:
        empty_stats = _series_stats(pd.Series(dtype=float))
        ratio = np.nan
        cont = empty_stats
        lag = empty_stats
        mean_n = np.nan
    else:
        cont = _series_stats(z.set_index("date")["contemporaneous_ic_matched"])
        lag = _series_stats(z.set_index("date")["lagged_1w_ic"])
        ratio = (lag["mean"] / cont["mean"]
                 if cont["mean"] and np.isfinite(cont["mean"]) and cont["mean"] != 0 else np.nan)
        mean_n = float(z["n"].mean())
    return {
        "contemporaneous_ic_full_validation_sample": ic_stats(pred, label_col),
        "contemporaneous_ic_matched": cont,
        "lagged_1w_ic": lag,
        "decay_ratio": ratio,
        "decay_ratio_definition": "lagged-1w IC mean divided by contemporaneous matched IC mean",
        "mean_matched_cross_sectional_count": mean_n,
        "next_label_source": label_source,
    }


def middle_tail_ic_decomposition(pred: pd.DataFrame, label_col: str = LABEL_COL,
                                 n_deciles: int = 10, min_n: int = 20) -> dict:
    """Weekly Spearman IC within middle-six prediction deciles and tails.

    Middle-six means prediction deciles 3..8.  Tail-combined means deciles
    1,2,9,10 and therefore includes cross-gap ordering; lower/upper tail rows
    are also reported separately to avoid over-reading that cross-gap component.
    """
    rows = []
    clean = pred[["date", "ticker", "pred", label_col]].dropna()
    for d, g0 in clean.groupby("date", sort=True):
        if len(g0) < n_deciles:
            continue
        g = g0.copy()
        g["decile"] = assign_deciles(g["pred"], n_deciles)
        masks = {
            "all": pd.Series(True, index=g.index),
            "middle6_d3_d8": g["decile"].between(3, 8),
            "tails4_d1_d2_d9_d10": g["decile"].isin([1, 2, 9, 10]),
            "lower_tail_d1_d2": g["decile"].le(2),
            "upper_tail_d9_d10": g["decile"].ge(9),
        }
        row = {"date": d}
        for k, mask in masks.items():
            z = g.loc[mask]
            row[k] = (z["pred"].rank().corr(z[label_col].rank())
                      if len(z) >= min_n else np.nan)
            row[k + "_n"] = int(len(z))
        rows.append(row)
    z = pd.DataFrame(rows)
    if z.empty:
        return {k: _series_stats(pd.Series(dtype=float)) for k in
                ["all", "middle6_d3_d8", "tails4_d1_d2_d9_d10", "lower_tail_d1_d2", "upper_tail_d9_d10"]}
    out = {}
    for k in ["all", "middle6_d3_d8", "tails4_d1_d2_d9_d10", "lower_tail_d1_d2", "upper_tail_d9_d10"]:
        out[k] = _series_stats(z.set_index("date")[k])
        out[k]["mean_cross_sectional_count"] = float(z[k + "_n"].mean())
    out["method_note"] = (
        "Entries are weekly Spearman correlations recomputed within the indicated prediction-decile "
        "subset. They are not additive contributions to total IC; the combined-tail subset includes "
        "ordering across the omitted middle."
    )
    return out


def persistence_probes(cfg: dict, baseline: pd.DataFrame | None = None,
                       variant_frames: dict[str, pd.DataFrame] | None = None,
                       dollar: pd.DataFrame | None = None,
                       panel: pd.DataFrame | None = None,
                       lab: pd.DataFrame | None = None) -> dict:
    """M7 persistence, lag-IC, and middle-vs-tail diagnostics."""
    if baseline is None:
        baseline = load_validation_baseline(cfg, panel=panel, lab=lab)
    if variant_frames is None:
        variant_frames = {k: load_validation_variant(cfg, k, panel=panel, lab=lab)
                          for k in ["FUND_ONLY", "PRICE_ONLY"]}
    if lab is None:
        lab = pd.read_parquet(Path(cfg["paths"]["out_dir"]) / cfg["paths"]["labels_5d"])
    fund = variant_frames["FUND_ONLY"]
    price = variant_frames["PRICE_ONLY"]

    pred_ac = {}
    for name, df in [("FUND_ONLY", fund), ("PRICE_ONLY", price)]:
        pred_ac[name] = summarize_autocorrelation_probe(
            week_to_week_rank_autocorrelation(df, "pred"))

    # Feature persistence is measured on the common validation prediction-row
    # universe of the two models, so slow-feature and fast-feature persistence
    # are comparable to the score persistence being diagnosed.
    keys = fund[["date", "ticker"]].merge(price[["date", "ticker"]], on=["date", "ticker"], how="inner")
    keys = keys.drop_duplicates()
    feats = pd.read_parquet(Path(cfg["paths"]["out_dir"]) / cfg["paths"]["features"])
    feats["date"] = pd.to_datetime(feats["date"]).astype("datetime64[ns]")
    fcols = ["roe", "gross_profitability", "fcf_margin", "rev_1w"]
    fdf = keys.merge(feats[["date", "ticker"] + fcols], on=["date", "ticker"], how="left")
    feat_ac = {c: summarize_autocorrelation_probe(week_to_week_rank_autocorrelation(fdf, c))
               for c in fcols}

    if dollar is None:
        dollar = reconstruct_residual_dollar_label(cfg, lab=lab, panel=panel)
    label_cols = ["label_rank", BETA_FIRST_INDUSTRY_COL, INDUSTRY_EXCESS_BETA_COL, INDUSTRY_ONLY_COL]
    ldf = baseline[["date", "ticker"]].merge(
        dollar[["date", "ticker"] + label_cols], on=["date", "ticker"], how="inner")
    ldf = ldf.dropna(subset=label_cols)
    label_ac = {c: summarize_autocorrelation_probe(week_to_week_rank_autocorrelation(ldf, c))
                for c in label_cols}

    lag = {
        "FUND_ONLY": lagged_ic_decay(fund, LABEL_COL, label_frame=lab),
        "PRICE_ONLY": lagged_ic_decay(price, LABEL_COL, label_frame=lab),
    }
    middle_tail = {
        "certified_baseline": middle_tail_ic_decomposition(baseline, LABEL_COL),
        "FUND_ONLY": middle_tail_ic_decomposition(fund, LABEL_COL),
        "PRICE_ONLY": middle_tail_ic_decomposition(price, LABEL_COL),
    }

    out = {
        "method": {
            "rank_autocorrelation": ("week-to-week cross-sectional Spearman correlation: values are "
                                     "ranked within each week and adjacent weeks are correlated on "
                                     "the overlapping ticker set"),
            "lagged_ic": "this week's prediction versus next strict-validation week's label_rank",
            "middle_tail": "weekly Spearman IC recomputed within prediction-decile subsets",
        },
        "prediction_rank_autocorrelation": pred_ac,
        "feature_rank_autocorrelation": feat_ac,
        "label_and_residual_rank_autocorrelation": label_ac,
        "lagged_1w_ic_decay": lag,
        "middle_tail_ic_decomposition": middle_tail,
        "sample_notes": {
            "feature_probe_row_universe": "intersection of FUND_ONLY and PRICE_ONLY validation prediction rows",
            "label_probe_rows": int(len(ldf)),
            "label_probe_weeks": int(ldf["date"].nunique()) if len(ldf) else 0,
        },
    }
    out["fund_paradox_verdict"] = fund_paradox_verdict(out)
    return out


def fund_paradox_verdict(probes: dict) -> dict:
    """Evidence-weighted interpretation of the FUND_ONLY persistence paradox."""
    fp = probes["prediction_rank_autocorrelation"]["FUND_ONLY"]["mean"]
    pp = probes["prediction_rank_autocorrelation"]["PRICE_ONLY"]["mean"]
    ffeat = np.nanmean([probes["feature_rank_autocorrelation"][c]["mean"]
                        for c in ["roe", "gross_profitability", "fcf_margin"]])
    rev = probes["feature_rank_autocorrelation"]["rev_1w"]["mean"]
    lab = probes["label_and_residual_rank_autocorrelation"]["label_rank"]["mean"]
    resa = probes["label_and_residual_rank_autocorrelation"][BETA_FIRST_INDUSTRY_COL]["mean"]
    resb = probes["label_and_residual_rank_autocorrelation"][INDUSTRY_EXCESS_BETA_COL]["mean"]
    fl = probes["lagged_1w_ic_decay"]["FUND_ONLY"]
    pl = probes["lagged_1w_ic_decay"]["PRICE_ONLY"]
    mt = probes["middle_tail_ic_decomposition"]["FUND_ONLY"]
    mid = mt["middle6_d3_d8"]["mean"]
    tails = mt["tails4_d1_d2_d9_d10"]["mean"]
    low = mt["lower_tail_d1_d2"]["mean"]
    high = mt["upper_tail_d9_d10"]["mean"]
    return {
        "fund_prediction_rank_autocorr_mean": fp,
        "price_prediction_rank_autocorr_mean": pp,
        "fundamental_feature_rank_autocorr_mean_of_three": ffeat,
        "rev_1w_rank_autocorr_mean": rev,
        "label_rank_autocorr_mean": lab,
        "corrected_residual_rank_autocorr_mean_beta_first": resa,
        "corrected_residual_rank_autocorr_mean_excess_beta": resb,
        "fund_lag1_ic_retention_ratio": fl["decay_ratio"],
        "price_lag1_ic_retention_ratio": pl["decay_ratio"],
        "fund_middle6_ic_mean": mid,
        "fund_tail_combined_ic_mean": tails,
        "fund_lower_tail_ic_mean": low,
        "fund_upper_tail_ic_mean": high,
        "verdict": (
            "FUND_ONLY score persistence is mechanical slow-feature persistence: its predictions and "
            "the pure fundamental inputs are highly week-to-week rank persistent, while rev_1w is not. "
            "But label_rank and the corrected dollar residuals are near-zero persistent, so persistent "
            "scores do not by themselves explain positive contemporaneous IC as repeated outcome "
            "persistence. The high lag-1 IC retention indicates a slow, multi-week ordinal signal. "
            "The positive middle-six IC shows genuine broad middle ordering, while combined-tail IC is "
            "larger and upper-tail ordering is stronger than lower-tail ordering. Thus the FUND_ONLY "
            "paradox is best read as genuine validation-window ordinal ordering with broad-but-small "
            "middle ordering plus asymmetric upper-tail ordering—not as a pure tail-alpha phenomenon, "
            "and not as an artifact produced solely by prediction persistence. Its economic expression "
            "in extreme dollar tails remains weak/uncertain."
        ),
        "caveat": (
            "These probes are descriptive validation-window diagnostics. Persistence does not prove "
            "causality, and the middle/tail subset ICs are not additive decompositions of total IC."
        ),
    }


def _jsonable(obj):
    if obj is None or isinstance(obj, (str, int, bool)):
        return obj
    if isinstance(obj, float):
        return obj if np.isfinite(obj) else None
    if isinstance(obj, np.generic):
        return _jsonable(obj.item())
    if isinstance(obj, np.ndarray):
        return [_jsonable(x) for x in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(x) for x in obj]
    if hasattr(obj, "isoformat"):
        try:
            return obj.isoformat()
        except Exception:
            pass
    return str(obj)


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_jsonable(payload), indent=2, allow_nan=False),
                    encoding="utf-8")


def _fmt(x, digits=4):
    return "NA" if x is None or not np.isfinite(x) else f"{x:.{digits}f}"


def _ci_text(z: dict, digits: int = 1) -> str:
    if not z or not np.isfinite(z.get("ci_lower", np.nan)):
        return "NA"
    return f"[{z['ci_lower']:.{digits}f}, {z['ci_upper']:.{digits}f}]"


def write_markdown(path: Path, report: dict) -> None:
    """Human-readable corrected P4.2 report."""
    rec = report.get("decile_reconciliation", {})
    spaces = rec.get("spaces", {})
    pers = report.get("persistence_probes", {})
    inference = report.get("statistical_inference", {})

    lines = [
        "# P4.2 Alpha Decomposition Diagnostics — corrected v2",
        "",
        "Validation-only measurement phase. Holdout (2025+) remains untouched; all rows are strictly pre-holdout by label exit.",
        "",
        "## Statistical-inference caveat (read first)",
        "",
        inference.get("multiple_comparisons_caveat", ""),
        "",
        "All Newey-West t statistics and all bootstrap intervals below are **unadjusted, non-simultaneous** statistics. Bootstrap intervals resample weeks but are univariate percentile intervals. No family-wise significance claim is made for any dollar spread.",
        "",
        "## Corrected residual-dollar reconciliation",
        "",
        "The former industry-first/full-beta construction is withdrawn because it double-counts market beta. The two coherent joint constructions are:",
        "",
        "- **A / beta-first-then-industry**: subtract `beta_i * r_SPY` first, then subtract the group median of that market residual.",
        "- **B / industry-first-then-excess-beta**: subtract the raw group median first, then subtract `(beta_i - median beta_G) * r_SPY`.",
        "",
        "All reconciliation spaces below use one common complete-case row intersection, so sample composition cannot explain spread differences.",
        "",
        "| label space | unit | D10-D1 spread | bootstrap 95% CI | NW t (unadj.) | weeks | mean count |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for nm, tbl in spaces.items():
        boot = tbl.get("bootstrap", {}).get("top_minus_bottom", {})
        lines.append(
            f"| {nm} | {tbl.get('units', {}).get('outcome', 'NA')} | {_fmt(tbl.get('top_minus_bottom'), 4 if tbl.get('units', {}).get('outcome') == 'rank_units' else 2)} | "
            f"{_ci_text(boot, 4 if tbl.get('units', {}).get('outcome') == 'rank_units' else 2)} | "
            f"{_fmt(tbl.get('top_minus_bottom_t_nw'), 2)} | {tbl.get('n_weeks', 0)} | {_fmt(tbl.get('mean_cross_sectional_count'), 1)} |")

    sample = rec.get("sample", {})
    lines += [
        "",
        f"Common sample: {sample.get('rows_common_complete_case', 'NA')} rows, {sample.get('n_weeks', 'NA')} weeks, mean cross-section {_fmt(sample.get('mean_cross_sectional_count'), 1)} (range {sample.get('min_cross_sectional_count', 'NA')}–{sample.get('max_cross_sectional_count', 'NA')}).",
        "",
        "### Bootstrap shape inference (replacement for inversion counts)",
        "",
        "No inversion-count statistic or binary flat/not-flat label is used. The pre-specified middle screen is the set of seven adjacent intervals D3-D2 through D9-D8 plus the least-squares slope of bootstrapped means across D2..D9; tail steps are D2-D1 and D10-D9.",
        "",
        "| space | middle adjacent intervals containing 0 | D2-D9 slope/decile 95% CI | lower-tail step 95% CI | upper-tail step 95% CI | D2-D9 range 95% CI |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for nm, a in rec.get("flat_middle_tails_assessment", {}).items():
        unit_rank = a.get("units") == "rank_units"
        digs = 4 if unit_rank else 2
        lines.append(
            f"| {nm} | {a.get('within_middle_intervals_include_zero_count', 'NA')}/{a.get('within_middle_intervals_total', 'NA')} | "
            f"{_ci_text(a.get('middle_d2_d9_slope_per_decile', {}), digs)} | "
            f"{_ci_text(a.get('lower_tail_step_D2_minus_D1', {}), digs)} | "
            f"{_ci_text(a.get('upper_tail_step_D10_minus_D9', {}), digs)} | "
            f"{_ci_text(a.get('middle_d2_d9_range', {}), digs)} |")
    lines += [
        "",
        "Because these are multiple univariate intervals, an interval containing zero is not proof of exact flatness and an interval excluding zero is not a family-wise-corrected rejection. The table is the shape evidence; no stronger shape claim is made.",
        "",
        "### Week-bootstrap intervals for reconciliation decile means",
        "",
        "| space | decile | bootstrap mean | bootstrap 95% CI |",
        "|---|---:|---:|---:|",
    ]
    for nm, tbl in spaces.items():
        unit_rank = tbl.get("units", {}).get("outcome") == "rank_units"
        digs = 4 if unit_rank else 2
        for dec in range(1, 11):
            z = tbl.get("bootstrap", {}).get("decile_means", {}).get(str(dec), {})
            lines.append(f"| {nm} | D{dec} | {_fmt(z.get('mean'), digs)} | {_ci_text(z, digs)} |")
    lines += [
        "",
        "### Week-bootstrap intervals for adjacent-decile differences",
        "",
        "| space | contrast | bootstrap mean | bootstrap 95% CI |",
        "|---|---|---:|---:|",
    ]
    for nm, tbl in spaces.items():
        unit_rank = tbl.get("units", {}).get("outcome") == "rank_units"
        digs = 4 if unit_rank else 2
        adj = tbl.get("bootstrap", {}).get("adjacent_differences", {})
        for dec in range(1, 10):
            key = f"D{dec + 1}_minus_D{dec}"
            z = adj.get(key, {})
            lines.append(f"| {nm} | {key} | {_fmt(z.get('mean'), digs)} | {_ci_text(z, digs)} |")
    lines += [
        "",
        "### Reconciliation decile means",
        "",
    ]
    for nm, tbl in spaces.items():
        dm = tbl.get("decile_means", {})
        unit = tbl.get("units", {}).get("outcome", "")
        digs = 4 if unit == "rank_units" else 2
        vals = " ".join(f"D{k}={_fmt(dm.get(str(k)), digs)}" for k in range(1, 11))
        lines.append(f"- **{nm}** ({unit}): {vals}")

    rdr = rec.get("rank_dollar_reconciliation", {})
    lines += [
        "",
        "### Rank-versus-dollar comparison without the invalid t-ratio",
        "",
        rdr.get("reason_t_ratio_is_invalid", ""),
        "",
        rdr.get("valid_comparison", ""),
        "",
        "## R2.1 Proper feature-subset refits",
        "",
        "| variant | nfeat | IC mean | IC NW t (unadj.) | ICIR | frac + | raw D10-D1 bps/5d | spread boot 95% CI | spread NW t (unadj.) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in VARIANT_NAMES:
        v = report.get("variants", {}).get(name)
        if not v:
            continue
        ic = v["rank_ic"]
        dm = v["raw_fwd_ret_deciles"]
        boot = dm.get("bootstrap", {}).get("top_minus_bottom", {})
        lines.append(
            f"| {name} | {v['n_features']} | {_fmt(ic['mean'])} | {_fmt(ic['t_nw'], 1)} | "
            f"{_fmt(ic['icir'])} | {_fmt(ic['frac_positive'], 3)} | {_fmt(dm['top_minus_bottom'], 1)} | "
            f"{_ci_text(boot, 1)} | {_fmt(dm['top_minus_bottom_t_nw'], 1)} |")
    lines += ["", "### Per-decile raw fwd_ret means (bps/5d week)", ""]
    for name in VARIANT_NAMES:
        v = report.get("variants", {}).get(name)
        if not v:
            continue
        dm = v["raw_fwd_ret_deciles"]["decile_means"]
        vals = " ".join(f"D{k}={_fmt(dm.get(str(k)), 1)}" for k in range(1, 11))
        lines.append(f"- **{name}**: {vals}")

    rr = report.get("reversal_residualized", {})
    rev_ic = report.get("variants", {}).get("REVERSAL_ONLY", {}).get("rank_ic", {}).get("mean")
    minus_ic = report.get("variants", {}).get("MINUS_REVERSAL", {}).get("rank_ic", {}).get("mean")
    base_ic = report.get("baseline", {}).get("rank_ic", {}).get("mean")
    lines += [
        "",
        "## R2.2 Reversal-residualized IC — narrow linear-marginal reading only",
        "",
        "| regression | IC mean | IC NW t (unadj.) | delta from matched baseline |",
        "|---|---:|---:|---:|",
    ]
    if rr:
        b = rr["baseline_rank_ic"]
        lines.append(f"| certified baseline | {_fmt(b['mean'])} | {_fmt(b['t_nw'], 1)} | 0.0000 |")
        for key, label in [("rev_1w_only", "pred residualized linearly on rev_1w"),
                           ("reversal_complex_joint", "pred residualized linearly on four reversal features")]:
            z = rr[key]["rank_ic"]
            delta = rr[key]["ic_delta_baseline_minus_residualized"]
            lines.append(f"| {label} | {_fmt(z['mean'])} | {_fmt(z['t_nw'], 1)} | {_fmt(delta)} |")
    lines += [
        "",
        f"REVERSAL_ONLY standalone mean IC is {_fmt(rev_ic)}: substantial standalone reversal information is present in this validation window. The small linear residualization deltas measure only the linear marginal component of the already-fitted baseline predictions. The MINUS_REVERSAL/full comparison ({_fmt(minus_ic)} vs {_fmt(base_ic)}) measures only marginal/redundant value under retraining conditional on the remaining feature set. Together they do **not** show reversal is unimportant: linear OLS cannot remove nonlinear LightGBM reversal usage or interactions, and retrained MINUS_REVERSAL trees can mask the effect by substituting correlated momentum/liquidity/volatility features.",
        "",
        "## M7 Persistence, lag-IC, and middle-tail probes",
        "",
        "### Week-to-week cross-sectional Spearman rank autocorrelation",
        "",
        "| object | mean rho | median | q05 | q95 | transitions |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for group, title in [
        ("prediction_rank_autocorrelation", "prediction"),
        ("feature_rank_autocorrelation", "feature"),
        ("label_and_residual_rank_autocorrelation", "label/residual"),
    ]:
        for nm, z in pers.get(group, {}).items():
            lines.append(
                f"| {title}: {nm} | {_fmt(z.get('mean'))} | {_fmt(z.get('median'))} | "
                f"{_fmt(z.get('q05'))} | {_fmt(z.get('q95'))} | {z.get('n_transitions', 0)} |")
    lines += [
        "",
        "### Contemporaneous vs lagged-1-week IC",
        "",
        "| model | contemporaneous matched IC | lagged-1w IC | lag/contemporaneous ratio |",
        "|---|---:|---:|---:|",
    ]
    for nm, z in pers.get("lagged_1w_ic_decay", {}).items():
        lines.append(
            f"| {nm} | {_fmt(z.get('contemporaneous_ic_matched', {}).get('mean'))} | "
            f"{_fmt(z.get('lagged_1w_ic', {}).get('mean'))} | {_fmt(z.get('decay_ratio'), 3)} |")
    lines += [
        "",
        "### Middle-vs-tail within-subset IC",
        "",
        "| model | all | middle6 D3-D8 | combined tails D1/D2/D9/D10 | lower tail D1-D2 | upper tail D9-D10 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for nm, z in pers.get("middle_tail_ic_decomposition", {}).items():
        lines.append(
            f"| {nm} | {_fmt(z.get('all', {}).get('mean'))} | {_fmt(z.get('middle6_d3_d8', {}).get('mean'))} | "
            f"{_fmt(z.get('tails4_d1_d2_d9_d10', {}).get('mean'))} | {_fmt(z.get('lower_tail_d1_d2', {}).get('mean'))} | "
            f"{_fmt(z.get('upper_tail_d9_d10', {}).get('mean'))} |")
    verdict = pers.get("fund_paradox_verdict", {})
    lines += [
        "",
        "### Verdict on the FUND_ONLY paradox",
        "",
        verdict.get("verdict", ""),
        "",
        verdict.get("caveat", ""),
        "",
        "## R2.4 Broken-ablation defect disclosure",
        "",
        report.get("ablation_defect", {}).get("disclosure", ""),
        "",
        "The two P4.1 ablations are marked **invalid evidence** and superseded by this phase. They must not be cited as evidence of price-versus-fundamental attribution.",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def defect_disclosure() -> dict:
    return {
        "defect_id": "P42-DEFECT-001",
        "status": "invalid evidence superseded by P4.2",
        "disclosure": (
            "P4.1 ablation_minus_fundamentals removed only the five raw fundamental columns "
            "but retained all five fundamental *_disp context columns, so fundamental information "
            "leaked into the supposedly non-fundamental model. P4.1 ablation_minus_residual_features "
            "removed only idio_vol/resid_cum5/resid_z while retaining rev_1w, rev_1m, and both momentum "
            "columns (and their dispersion contexts), so it did not remove the reversal/momentum complex. "
            "Consequently identical ICs across full and ablated runs were uninformative."
        ),
    }


@contextmanager
def _skip_unused_portfolio_simulation():
    """Skip only the expensive portfolio side calculation inside run_backtest.

    P4.2 consumes predictions and label outcomes, never the legacy book's net
    Sharpe/turnover metrics.  The patch is scoped to the run_backtest call and
    cannot affect fold construction, purging, model fitting, predictions, or
    the strict validation mask; it merely avoids computing unused portfolio
    metrics five times.
    """
    from . import backtest as bt
    original = bt.simulate

    def empty_simulate(*args, **kwargs):
        return pd.DataFrame()

    bt.simulate = empty_simulate
    try:
        yield
    finally:
        bt.simulate = original


def run_variant_refits(cfg: dict, variants: list[str] | None = None,
                       use_cache: bool = True,
                       progress_json: Path | None = None,
                       n_bootstrap: int = BOOTSTRAP_DRAWS) -> dict:
    """Run the five R2.1 refits through the unchanged certified machinery."""
    feature_columns = load_certified_feature_columns(cfg)
    subsets = feature_subsets(feature_columns)
    names = variants or VARIANT_NAMES
    out = {}
    for name in names:
        if name not in subsets:
            raise ValueError(f"unknown variant {name}")
        subset = subsets[name]
        print(f"[p42] refit {name}: {len(subset)} features", flush=True)
        with _skip_unused_portfolio_simulation():
            res = run_backtest(cfg, HORIZON, label_col=LABEL_COL, model=MODEL,
                               use_cache=use_cache, feature_subset=subset,
                               cache_tag="decomp42_" + name.lower())
        stats = summarize_variant_predictions(res["pred"], n_bootstrap=n_bootstrap)
        stats.update({
            "features": subset,
            "n_features": len(subset),
            "cache_hit": bool(res["checks"].get("cache_hit")),
            "fold_log": res["checks"].get("folds"),
            "cache_schema": res["checks"].get("prediction_cache_schema"),
            "validation_rule": res["checks"].get("validation_rule"),
        })
        out[name] = stats
        print(f"[p42] {name}: IC={stats['rank_ic']['mean']:.4f} "
              f"spread={stats['raw_fwd_ret_deciles']['top_minus_bottom']:.1f}bps", flush=True)
        if progress_json is not None:
            payload = {
                "artifact_schema": "decomp42_report_v2_partial",
                "generated_utc": datetime.now(timezone.utc).isoformat(),
                "status": "partial_refit_progress",
                "completed_variants": sorted(out),
                "variants": out,
                "ablation_defect": defect_disclosure(),
            }
            write_json(progress_json, payload)
    return out


def summarize_variant_cache(cfg: dict, name: str,
                            panel: pd.DataFrame | None = None,
                            lab: pd.DataFrame | None = None,
                            n_bootstrap: int = BOOTSTRAP_DRAWS) -> dict:
    """Recompute all consumable metrics fresh from a prediction-only cache."""
    feature_columns = load_certified_feature_columns(cfg)
    subset = feature_subsets(feature_columns)[name]
    pred = load_validation_variant(cfg, name, panel=panel, lab=lab)
    stats = summarize_variant_predictions(pred, n_bootstrap=n_bootstrap)
    cache = _cache_path(cfg, HORIZON, LABEL_COL, MODEL,
                        cache_tag="decomp42_" + name.lower())
    meta = json.loads(cache.with_suffix(".json").read_text(encoding="utf-8"))
    stats.update({
        "features": subset,
        "n_features": len(subset),
        "cache_hit": True,
        "fold_log": meta.get("fold_log"),
        "cache_schema": meta.get("cache_schema"),
        "validation_rule": ("validation iff label exit is strictly before holdout_start; "
                            "all metrics computed fresh after masking"),
    })
    return stats


def statistical_inference_metadata(report: dict) -> dict:
    """Explicit multiple-comparison caveats and observed dollar-t maximum."""
    ts = []
    for v in report.get("variants", {}).values():
        t = v.get("raw_fwd_ret_deciles", {}).get("top_minus_bottom_t_nw")
        if t is not None and np.isfinite(t):
            ts.append(float(abs(t)))
    for nm, tbl in report.get("decile_reconciliation", {}).get("spaces", {}).items():
        if tbl.get("units", {}).get("outcome") == "bps_per_5d_week":
            t = tbl.get("top_minus_bottom_t_nw")
            if t is not None and np.isfinite(t):
                ts.append(float(abs(t)))
    max_t = max(ts) if ts else np.nan
    return {
        "multiple_comparisons_caveat": (
            "This report examines five model variants, several dollar/rank reconciliation spaces, "
            "ten deciles per space, adjacent-decile contrasts, reversal regressions, persistence probes, "
            "lagged ICs, and middle/tail subsets. The inferential statistics are unadjusted and are not "
            "simultaneous. A conservative Bonferroni family over these dozens of comparisons would require "
            "much larger absolute t statistics than the observed dollar-spread statistics; the maximum "
            f"observed unadjusted dollar-spread |NW t| in this report is {max_t:.2f}. Accordingly, no "
            "dollar top-minus-bottom spread is claimed to survive family-wise multiple-comparison control. "
            "Some rank-IC statistics are numerically extreme even under conservative correction, but no formal "
            "family-wise testing procedure is pre-registered here; rank-IC and persistence results are therefore "
            "reported as unadjusted validation evidence, not as corrected economic-significance claims."
        ),
        "max_observed_unadjusted_abs_dollar_spread_t_nw": max_t,
        "bootstrap_interval_caveat": (
            "Week-bootstrap intervals are percentile intervals for individual estimands. They resample "
            "weeks to respect time-series dependence but are not simultaneous across deciles, spaces, or variants."
        ),
    }


def build_report(cfg: dict, run_refits: bool = True,
                 variants: list[str] | None = None,
                 use_cache: bool = True,
                 n_bootstrap: int = BOOTSTRAP_DRAWS) -> dict:
    out_dir = Path(cfg["paths"]["out_dir"])
    json_path = out_dir / "decomp42_report.json"
    report = {
        "artifact_schema": "decomp42_report_v2",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "validation_window": "feature Fridays 2017-01-06 through strict pre-2025 label exits",
        "holdout_policy": "holdout starts 2025-01-01; no holdout outcomes used",
        "baseline_model": "lgbm horizon-5 label_rank, certified 34-feature prediction-only strict cache",
        "units": {
            "dollar_return_reporting": "bps_per_5d_week; native simple return fractions multiplied by 1e4",
            "rank_reporting": "cross-sectional percentile-rank units on approximately [0,1]; never bps",
            "ic_and_autocorrelation": "Spearman correlation units",
            "bootstrap": "week-resampled percentile intervals in the accompanying outcome unit",
        },
        "ablation_defect": defect_disclosure(),
    }
    # Load the large price/label panels once and reuse them across all strict
    # validation masks and residual reconstructions in this report build.
    panel = load_or_fetch_panel(cfg)
    lab = pd.read_parquet(out_dir / cfg["paths"]["labels_5d"])
    if run_refits:
        report["variants"] = run_variant_refits(
            cfg, variants=variants, use_cache=use_cache, progress_json=json_path,
            n_bootstrap=n_bootstrap)
    else:
        # Metrics are never read from the prediction caches or trusted from a
        # prior report: recompute them from cached prediction scores and fresh labels.
        names = variants or VARIANT_NAMES
        report["variants"] = {}
        for name in names:
            print(f"[p42] recomputing metrics from cache {name}", flush=True)
            report["variants"][name] = summarize_variant_cache(
                cfg, name, panel=panel, lab=lab, n_bootstrap=n_bootstrap)

    print("[p42] loading certified baseline validation rows", flush=True)
    baseline = load_validation_baseline(cfg, panel=panel, lab=lab)
    report["baseline"] = summarize_variant_predictions(baseline, n_bootstrap=n_bootstrap)
    print("[p42] reversal residualization", flush=True)
    report["reversal_residualized"] = reversal_residualized_ic(cfg, baseline)
    print("[p42] reconstructing corrected residual dollar labels and reconciliation", flush=True)
    dollar = reconstruct_residual_dollar_label(cfg, lab=lab, panel=panel)
    report["decile_reconciliation"] = decile_reconciliation(
        cfg, baseline, n_bootstrap=n_bootstrap, dollar=dollar, panel=panel, lab=lab)
    print("[p42] persistence, lag-IC, and middle-tail probes", flush=True)
    report["persistence_probes"] = persistence_probes(
        cfg, baseline, dollar=dollar, panel=panel, lab=lab)
    report["statistical_inference"] = statistical_inference_metadata(report)
    report["status"] = "complete"
    write_json(json_path, report)
    md_path = out_dir / "decomp42_report.md"
    write_markdown(md_path, report)
    print(f"[p42] wrote {json_path} and {md_path}", flush=True)
    return report


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="config/statarb.yaml")
    ap.add_argument("--skip-refits", action="store_true",
                    help="reuse prediction-only caches and recompute all metrics fresh")
    ap.add_argument("--no-cache", action="store_true", help="force refit even when strict caches exist")
    ap.add_argument("--variants", nargs="*", choices=VARIANT_NAMES, default=None)
    ap.add_argument("--bootstrap-draws", type=int, default=BOOTSTRAP_DRAWS)
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    return build_report(cfg, run_refits=not args.skip_refits,
                        variants=args.variants, use_cache=not args.no_cache,
                        n_bootstrap=args.bootstrap_draws)


if __name__ == "__main__":
    main()
