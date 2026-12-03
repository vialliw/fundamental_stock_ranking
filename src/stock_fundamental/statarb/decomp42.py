"""P4.2 alpha-decomposition diagnostics (validation-only measurement).

Refits use :func:`backtest.run_backtest` unchanged, so the purged expanding-window
protocol, cache contract, feature ordering, and strict pre-holdout masking are
identical to the certified baseline.  No holdout outcomes are used.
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
    """Descriptive stats for a weekly series."""
    x = pd.Series(x).dropna()
    n = int(len(x))
    mean = float(x.mean()) if n else np.nan
    std = float(x.std()) if n > 1 else np.nan
    t = float(mean / (std / np.sqrt(n))) if n > 1 and std > 0 else np.nan
    return {
        "n_weeks": n,
        "mean": mean,
        "std": std,
        "t": t,
        "icir": float(mean / std) if n > 1 and std > 0 else np.nan,
        "frac_positive": float((x > 0).mean()) if n else np.nan,
        "by_year_mean": {str(k): float(v) for k, v in x.groupby(x.index.year).mean().items()},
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


def decile_metrics(df: pd.DataFrame, ret_col: str = "fwd_ret",
                   pred_col: str = "pred", n_deciles: int = 10) -> dict:
    """Decile means in bps and weekly top-minus-bottom spread statistics."""
    wd = weekly_decile_frame(df, ret_col=ret_col, pred_col=pred_col, n_deciles=n_deciles)
    empty = {"n_weeks": 0, "decile_mean_bps": {}, "decile_counts_mean": {},
             "top_minus_bottom_bps": np.nan, "top_minus_bottom_t": np.nan,
             "top_minus_bottom_t_nw": np.nan, "monotonic_adjacent_violations": None,
             "weekly_table": []}
    if wd.empty:
        return empty
    pivot_ret = wd.pivot(index="date", columns="decile", values="mean_ret").sort_index()
    pivot_n = wd.pivot(index="date", columns="decile", values="count").sort_index()
    means = pivot_ret.mean(skipna=True)
    top = pivot_ret[n_deciles] if n_deciles in pivot_ret else pd.Series(index=pivot_ret.index, dtype=float)
    bottom = pivot_ret[1] if 1 in pivot_ret else pd.Series(index=pivot_ret.index, dtype=float)
    spread = (top - bottom).dropna()
    diffs = means.sort_index().diff().dropna()
    counts = pivot_n.mean(skipna=True)
    cs_counts = wd.groupby("date")["count"].sum()
    weekly_rows = []
    for _, r in wd.iterrows():
        weekly_rows.append({
            "date": str(pd.Timestamp(r["date"]).date()),
            "decile": int(r["decile"]),
            "mean_bps": float(r["mean_ret"] * 1e4),
            "count": int(r["count"]),
        })
    return {
        "n_weeks": int(len(pivot_ret)),
        "decile_mean_bps": {str(int(k)): float(v * 1e4) for k, v in means.items()},
        "decile_counts_mean": {str(int(k)): float(v) for k, v in counts.items()},
        "top_minus_bottom_bps": float(spread.mean() * 1e4) if len(spread) else np.nan,
        "top_minus_bottom_t": (float(spread.mean() / (spread.std() / np.sqrt(len(spread))))
                               if len(spread) > 1 and spread.std() > 0 else np.nan),
        "top_minus_bottom_t_nw": nw_tstat(spread, NW_LAG),
        "monotonic_adjacent_violations": int((diffs < 0).sum()) if len(diffs) else 0,
        "mean_cross_sectional_count": float(cs_counts.mean()),
        "min_cross_sectional_count": int(cs_counts.min()),
        "max_cross_sectional_count": int(cs_counts.max()),
        "cross_sectional_count_by_week": {
            str(pd.Timestamp(d).date()): int(v) for d, v in cs_counts.items()
        },
        "weekly_table": weekly_rows,
    }


def summarize_variant_predictions(pred: pd.DataFrame) -> dict:
    """All R2.1 validation statistics for one strict validation prediction frame."""
    return {
        "rank_ic": ic_stats(pred, LABEL_COL),
        "raw_fwd_ret_deciles": decile_metrics(pred, "fwd_ret"),
        "n_rows": int(len(pred)),
        "feature_date_min": str(pd.to_datetime(pred["date"]).min().date()) if len(pred) else None,
        "feature_date_max": str(pd.to_datetime(pred["date"]).max().date()) if len(pred) else None,
    }


def load_validation_prediction_cache(cfg: dict, cache: Path) -> pd.DataFrame:
    """Strictly validation-masked predictions with labels freshly joined."""
    pred = pd.read_parquet(cache)
    if list(pred.columns) != PREDICTION_CACHE_COLUMNS:
        raise ValueError(f"prediction cache schema violation in {cache}: {list(pred.columns)}")
    pred["date"] = pd.to_datetime(pred["date"]).astype("datetime64[ns]")
    lab = pd.read_parquet(Path(cfg["paths"]["out_dir"]) / cfg["paths"]["labels_5d"])
    lab["date"] = pd.to_datetime(lab["date"]).astype("datetime64[ns]")
    panel = load_or_fetch_panel(cfg)
    trading_days = pd.DatetimeIndex(sorted(panel["Date"].unique()))
    hs = holdout_start_date(lab["date"], cfg["harness"]["holdout_years"])
    mask = preholdout_feat_mask(pred["date"], HORIZON, trading_days, hs)
    pred = pred[mask.to_numpy()].copy()
    return pred.merge(lab, on=["date", "ticker"], how="inner")


def load_validation_baseline(cfg: dict) -> pd.DataFrame:
    """Certified baseline cache rows after the strict pre-holdout mask."""
    return load_validation_prediction_cache(cfg, _cache_path(cfg, HORIZON, LABEL_COL, MODEL))


def load_validation_variant(cfg: dict, name: str) -> pd.DataFrame:
    """Strictly validation-masked rows from one P4.2 prediction-only cache."""
    cache = _cache_path(cfg, HORIZON, LABEL_COL, MODEL,
                        cache_tag="decomp42_" + name.lower())
    return load_validation_prediction_cache(cfg, cache)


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
    """R2.2 reversal-residualized baseline rank IC, single and joint."""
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


def reconstruct_residual_dollar_label(cfg: dict, lab: pd.DataFrame | None = None,
                                      panel: pd.DataFrame | None = None) -> pd.DataFrame:
    """Reconstruct pre-rank residualized dollar labels using labels.py logic.

    ``resid_industry_dollar`` is the exact pre-rank shared-group median residual
    underlying ``label_rank``.  ``resid_industry_beta_dollar`` additionally
    applies the labels.py trailing-120-trading-day market-beta residualization
    using the same feature-date SPY forward window.  Both are retained so the
    sequential industry+beta construction requested by R2.3 is auditable.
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
    df["resid_industry_dollar"] = industry_median_residual(df, "fwd_ret", "group")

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
    df["resid_industry_beta_dollar"] = market_beta_residual(
        df["resid_industry_dollar"], df["beta_mkt"], df["spy_fwd_ret"])
    return df[["date", "ticker", "fwd_ret", "label_rank", "group",
               "resid_industry_dollar", "beta_mkt", "spy_fwd_ret",
               "resid_industry_beta_dollar"]]


def flat_middle_tails_assessment(tables: dict) -> dict:
    """Operational flat-middle/tails assessment for each reconciliation space.

    The spec does not pre-register a numerical cutoff.  We therefore disclose a
    simple descriptive rule: three or more adjacent inversions across the ten
    decile means is evidence of a non-monotone/flat-middle profile rather than
    a smooth ordinal gradient.  Endpoint spread and middle-decile range are
    reported alongside the rule so the reader can inspect the pattern directly.
    """
    out = {}
    for name, tbl in tables.items():
        dm = {int(k): v for k, v in tbl.get("decile_mean_bps", {}).items()}
        middle = [dm.get(i, np.nan) for i in range(2, 10)]
        middle = [x for x in middle if np.isfinite(x)]
        middle_range = max(middle) - min(middle) if middle else np.nan
        violations = tbl.get("monotonic_adjacent_violations")
        present = bool(violations is not None and violations >= 3)
        out[name] = {
            "flat_middle_tails_present_by_nonmonotone_rule": present,
            "rule": ">=3 adjacent inversions across D1..D10 decile means",
            "adjacent_monotonic_violations": violations,
            "middle_d2_d9_range": middle_range,
            "endpoint_d10_minus_d1": tbl.get("top_minus_bottom_bps"),
            "interpretation": (
                "non-monotone/flat-middle-tails pattern present" if present
                else "near-monotone gradient; flat-middle-tails pattern not present by this rule"
            ),
        }
    return out


def decile_reconciliation(cfg: dict, baseline: pd.DataFrame | None = None) -> dict:
    """R2.3 raw/residual-dollar/rank decile economics reconciliation."""
    if baseline is None:
        baseline = load_validation_baseline(cfg)
    dollar = reconstruct_residual_dollar_label(cfg)
    df = baseline[["date", "ticker", "pred"]].merge(dollar, on=["date", "ticker"], how="inner")
    spaces = {
        "raw_fwd_ret": "fwd_ret",
        "residual_industry_beta_dollar": "resid_industry_beta_dollar",
        "residual_industry_only_dollar": "resid_industry_dollar",
        "label_rank": "label_rank",
    }
    tables = {}
    for name, col in spaces.items():
        x = df[["date", "ticker", "pred", col]].rename(columns={col: "outcome"})
        tables[name] = decile_metrics(x, "outcome")
    base_ic = ic_stats(df, LABEL_COL)
    raw_t = tables["raw_fwd_ret"]["top_minus_bottom_t_nw"]
    ratio = (base_ic["t_nw"] / raw_t if raw_t and np.isfinite(raw_t) and raw_t != 0 else np.nan)
    return {
        "spaces": tables,
        "baseline_rank_ic": base_ic,
        "flat_middle_tails_assessment": flat_middle_tails_assessment(tables),
        "rank_transform_inflation": {
            "definition": ("rank-IC Newey-West t divided by raw-dollar top-minus-bottom "
                           "spread Newey-West t; large values indicate ordinal rank signal "
                           "that does not translate into commensurate dollar tail economics"),
            "nw_t_ratio": ratio,
            "rank_ic_mean": base_ic["mean"],
            "rank_ic_t_nw": base_ic["t_nw"],
            "raw_spread_bps": tables["raw_fwd_ret"]["top_minus_bottom_bps"],
            "raw_spread_t_nw": raw_t,
            "residual_industry_beta_spread_bps": tables["residual_industry_beta_dollar"]["top_minus_bottom_bps"],
            "residual_industry_beta_spread_t_nw": tables["residual_industry_beta_dollar"]["top_minus_bottom_t_nw"],
            "label_rank_top_minus_bottom_rank_units": tables["label_rank"]["top_minus_bottom_bps"] / 1e4,
        },
        "methodology_note": (
            "residual_industry_beta_dollar = fwd_ret minus same-date shared-neutralization-"
            "group median, then minus trailing-120d market beta times the same forward "
            "window's SPY return. residual_industry_only_dollar is the exact pre-rank "
            "label_rank dollar residual and is shown as an audit trail."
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


def write_markdown(path: Path, report: dict) -> None:
    """Human-readable R2 report tables."""
    lines = [
        "# P4.2 Alpha Decomposition Diagnostics",
        "",
        "Validation-only measurement phase. Holdout (2025+) remains untouched; all rows are strictly pre-holdout by label exit.",
        "",
        "## R2.1 Proper feature-subset refits",
        "",
        "| variant | nfeat | IC mean | IC t | IC NW t | ICIR | frac + | raw D10-D1 bps/wk | spread NW t | weeks |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in VARIANT_NAMES:
        v = report.get("variants", {}).get(name)
        if not v:
            continue
        ic = v["rank_ic"]
        dm = v["raw_fwd_ret_deciles"]
        lines.append(
            f"| {name} | {v['n_features']} | {_fmt(ic['mean'])} | {_fmt(ic['t'], 1)} | "
            f"{_fmt(ic['t_nw'], 1)} | {_fmt(ic['icir'])} | {_fmt(ic['frac_positive'], 3)} | "
            f"{_fmt(dm['top_minus_bottom_bps'], 1)} | {_fmt(dm['top_minus_bottom_t_nw'], 1)} | {ic['n_weeks']} |")
    lines += ["", "### Per-decile raw fwd_ret means (bps/week)", ""]
    for name in VARIANT_NAMES:
        v = report.get("variants", {}).get(name)
        if not v:
            continue
        dm = v["raw_fwd_ret_deciles"]["decile_mean_bps"]
        vals = " ".join(f"D{k}={_fmt(dm.get(str(k)), 1)}" for k in range(1, 11))
        lines.append(f"- **{name}**: {vals}")

    rr = report.get("reversal_residualized", {})
    lines += [
        "",
        "## R2.2 Reversal-residualized IC",
        "",
        "| regression | IC mean | IC t | IC NW t | delta from baseline |",
        "|---|---:|---:|---:|---:|",
    ]
    if rr:
        b = rr["baseline_rank_ic"]
        lines.append(f"| certified baseline | {_fmt(b['mean'])} | {_fmt(b['t'], 1)} | {_fmt(b['t_nw'], 1)} | 0.0000 |")
        for key, label in [("rev_1w_only", "pred residualized on rev_1w"),
                           ("reversal_complex_joint", "pred residualized on four reversal features")]:
            z = rr[key]["rank_ic"]
            delta = rr[key]["ic_delta_baseline_minus_residualized"]
            lines.append(f"| {label} | {_fmt(z['mean'])} | {_fmt(z['t'], 1)} | {_fmt(z['t_nw'], 1)} | {_fmt(delta)} |")

    rec = report.get("decile_reconciliation", {})
    lines += [
        "",
        "## R2.3 Decile economics reconciliation",
        "",
        "| label space | D10-D1 spread | NW t | monotonic violations | weeks |",
        "|---|---:|---:|---:|---:|",
    ]
    for nm, tbl in rec.get("spaces", {}).items():
        is_rank = nm == "label_rank"
        spread = tbl["top_minus_bottom_bps"] / 1e4 if is_rank else tbl["top_minus_bottom_bps"]
        unit = "rank units" if is_rank else "bps/wk"
        lines.append(f"| {nm} | {_fmt(spread, 4 if is_rank else 2)} {unit} | {_fmt(tbl['top_minus_bottom_t_nw'], 1)} | {tbl['monotonic_adjacent_violations']} | {tbl['n_weeks']} |")
    if rec:
        lines += ["", "### Reconciliation decile means", ""]
        for nm, tbl in rec.get("spaces", {}).items():
            is_rank = nm == "label_rank"
            scale = 1e4 if is_rank else 1.0
            unit = "rank units" if is_rank else "bps/wk"
            dm = tbl["decile_mean_bps"]
            vals = " ".join(f"D{k}={_fmt(dm.get(str(k)) / scale if dm.get(str(k)) is not None else None, 4 if is_rank else 2)}" for k in range(1, 11))
            lines.append(f"- **{nm}** ({unit}): {vals}")
        lines += ["", "### Flat-middle/tails assessment", ""]
        for nm, a in rec.get("flat_middle_tails_assessment", {}).items():
            is_rank = nm == "label_rank"
            mid = a["middle_d2_d9_range"] / 1e4 if is_rank else a["middle_d2_d9_range"]
            unit = "rank units" if is_rank else "bps/wk"
            lines.append(
                f"- **{nm}**: {a['interpretation']} "
                f"({a['adjacent_monotonic_violations']} adjacent inversions; "
                f"D2-D9 range {_fmt(mid, 4 if is_rank else 2)} {unit}).")
        infl = rec.get("rank_transform_inflation", {})
        lines += [
            "",
            f"Rank-transform inflation measure (IC NW t / raw-spread NW t): {_fmt(infl.get('nw_t_ratio'), 2)}.",
            rec.get("methodology_note", ""),
        ]

    lines += [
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
                       progress_json: Path | None = None) -> dict:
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
        stats = summarize_variant_predictions(res["pred"])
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
              f"spread={stats['raw_fwd_ret_deciles']['top_minus_bottom_bps']:.1f}bps", flush=True)
        if progress_json is not None:
            payload = {
                "artifact_schema": "decomp42_report_v1_partial",
                "generated_utc": datetime.now(timezone.utc).isoformat(),
                "status": "partial_refit_progress",
                "completed_variants": sorted(out),
                "variants": out,
                "ablation_defect": defect_disclosure(),
            }
            write_json(progress_json, payload)
    return out


def summarize_variant_cache(cfg: dict, name: str) -> dict:
    """Recompute all consumable metrics fresh from a prediction-only cache."""
    feature_columns = load_certified_feature_columns(cfg)
    subset = feature_subsets(feature_columns)[name]
    pred = load_validation_variant(cfg, name)
    stats = summarize_variant_predictions(pred)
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


def build_report(cfg: dict, run_refits: bool = True,
                 variants: list[str] | None = None,
                 use_cache: bool = True) -> dict:
    out_dir = Path(cfg["paths"]["out_dir"])
    json_path = out_dir / "decomp42_report.json"
    report = {
        "artifact_schema": "decomp42_report_v1",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "validation_window": "feature Fridays 2017-01-06 through strict pre-2025 label exits",
        "holdout_policy": "holdout starts 2025-01-01; no holdout outcomes used",
        "baseline_model": "lgbm horizon-5 label_rank, certified 34-feature prediction-only strict cache",
        "ablation_defect": defect_disclosure(),
    }
    if run_refits:
        report["variants"] = run_variant_refits(
            cfg, variants=variants, use_cache=use_cache, progress_json=json_path)
    else:
        # Metrics are never read from the prediction caches or trusted from a
        # prior report: recompute them from cached prediction scores and fresh labels.
        names = variants or VARIANT_NAMES
        report["variants"] = {}
        for name in names:
            print(f"[p42] recomputing metrics from cache {name}", flush=True)
            report["variants"][name] = summarize_variant_cache(cfg, name)

    print("[p42] loading certified baseline validation rows", flush=True)
    baseline = load_validation_baseline(cfg)
    report["baseline"] = summarize_variant_predictions(baseline)
    print("[p42] reversal residualization", flush=True)
    report["reversal_residualized"] = reversal_residualized_ic(cfg, baseline)
    print("[p42] reconstructing residual dollar labels and reconciliation", flush=True)
    report["decile_reconciliation"] = decile_reconciliation(cfg, baseline)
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
                    help="reuse variants already present in decomp42_report.json")
    ap.add_argument("--no-cache", action="store_true", help="force refit even when strict caches exist")
    ap.add_argument("--variants", nargs="*", choices=VARIANT_NAMES, default=None)
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    return build_report(cfg, run_refits=not args.skip_refits,
                        variants=args.variants, use_cache=not args.no_cache)


if __name__ == "__main__":
    main()
