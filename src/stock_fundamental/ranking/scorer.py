from __future__ import annotations

import json
import logging
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from ..config.loader import load_ranking_config
from ..config.models import (
    ConfidenceConfig,
    FlagSeverityConfig,
    QualityThresholds,
    RankingFullConfig,
    RiskThresholds,
)
from ..storage.duckdb import DuckDBManager
from .benchmark import (
    LEVEL_GLOBAL,
    LEVEL_INDUSTRY,
    LEVEL_PEER_GROUP,
    LEVEL_SECTOR,
    attach_benchmark_metadata,
)
from .explain import add_explanation_columns
from .flags import add_flag_columns
from .peer import KEY_METRICS, add_peer_metrics
from .reliability import add_benchmark_reliability

logger = logging.getLogger(__name__)


def _winsorize(s: pd.Series, lower: float, upper: float) -> pd.Series:
    """Winsorize a series, coercing any non-real dtype to float64 first."""
    s = pd.to_numeric(s, errors="coerce").astype("float64")
    s = s.replace([np.inf, -np.inf], np.nan)
    q_low = s.quantile(lower, interpolation="lower")
    q_high = s.quantile(upper, interpolation="higher")
    return s.clip(q_low, q_high)


def _percentile(s: pd.Series) -> pd.Series:
    """Rank values 0-100; NaN preserved."""
    return s.rank(pct=True) * 100.0


def percentile_from_reference(reference_values: np.ndarray, x: float) -> float:
    """Map a value to a percentile using a frozen reference distribution.

    Uses /N denominator to match pandas.rank(pct=True, method="average")
    for in-range values. Out-of-range values use deterministic fallback
    (NOT parity-guaranteed).

    Args:
        reference_values: sorted array of current-universe winsorized values
        x: historical factor value (already clipped to frozen bounds)

    Returns:
        Percentile (0-100), or NaN if x is NaN.
    """
    if pd.isna(x):
        return float("nan")
    clean = reference_values[~np.isnan(reference_values)]
    N = len(clean)
    if N == 0:
        return float("nan")
    n_less = int(np.sum(clean < x))
    n_equal = int(np.sum(clean == x))
    average_rank = n_less + (n_equal + 1) / 2
    percentile = average_rank / N * 100
    # Out-of-range deterministic fallback (not parity-guaranteed)
    if x < clean.min():
        percentile = 0.5 / N * 100
    elif x > clean.max():
        percentile = (N + 0.5) / N * 100
    return float(np.clip(percentile, 0, 100))


def compute_frozen_reference(
    df: pd.DataFrame,
    ranking_cfg: RankingFullConfig,
) -> dict[str, dict]:
    """Compute frozen winsorization bounds and reference arrays from current universe.

    Returns:
        {factor_name: {"lower": float, "upper": float, "reference": np.ndarray}}
    """
    all_factors = ranking_cfg.all_factor_names()
    present_factors = [f for f in all_factors if f in df.columns]
    ref: dict[str, dict] = {}
    for f in present_factors:
        if not pd.api.types.is_numeric_dtype(df[f]):
            continue
        values = pd.to_numeric(df[f], errors="coerce")
        clean = values.replace([np.inf, -np.inf], np.nan).dropna()
        if clean.empty:
            continue
        lower = clean.quantile(ranking_cfg.winsorize_percentiles.lower, interpolation="lower")
        upper = clean.quantile(ranking_cfg.winsorize_percentiles.upper, interpolation="higher")
        winsorized = clean.clip(lower, upper)
        ref[f] = {
            "lower": float(lower),
            "upper": float(upper),
            "reference": np.sort(winsorized.values),
        }
    return ref


# DEPRECATED: replaced by _quality_status + _risk_status in P1.3.
# Retained for reference. Do not call — use the new functions above.
def _investment_status(row: pd.Series) -> str:
    dq = row["data_quality_score"]
    if pd.isna(dq) or dq < 40:
        return "INSUFFICIENT_DATA"
    if row.get("red_flag_count", 0) >= 3:
        return "HIGH_RISK"
    if (
        row.get("positive_flag_count", 0) >= 3
        and row["composite_score"] >= 80
        and dq >= 80
    ):
        return "EXCEPTIONAL"
    if (
        row.get("positive_flag_count", 0) >= 2
        and row["composite_score"] >= 70
        and dq >= 70
    ):
        return "GOOD"
    if row["composite_score"] >= 60 and dq >= 60:
        return "WATCH"
    return "WEAK"


def _quality_status(row: pd.Series, cfg: QualityThresholds) -> str:
    dq = row.get("data_quality_score")
    composite = row.get("composite_score")
    if pd.isna(dq) or pd.isna(composite) or float(dq) < cfg.insufficient_data_dq:
        return "INSUFFICIENT_DATA"
    if float(composite) >= cfg.exceptional_composite and float(dq) >= cfg.exceptional_dq:
        return "EXCEPTIONAL"
    if float(composite) >= cfg.excellent_composite and float(dq) >= cfg.excellent_dq:
        return "EXCELLENT"
    if float(composite) >= cfg.good_composite and float(dq) >= cfg.good_dq:
        return "GOOD"
    if float(composite) >= cfg.average_composite and float(dq) >= cfg.average_dq:
        return "AVERAGE"
    if float(composite) >= cfg.weak_composite and float(dq) >= cfg.weak_dq:
        return "WEAK"
    return "POOR"


def _risk_status(row: pd.Series, cfg: RiskThresholds, flag_cfg: FlagSeverityConfig) -> str:
    risk_score = row.get("risk_score", 0)
    if pd.isna(risk_score):
        risk_score = 0
    risk_score = float(risk_score)

    # Check for any CRITICAL flag (per spec §6.4)
    has_critical = False
    details = row.get("red_flag_details", [])
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except (json.JSONDecodeError, TypeError):
            details = []
    for d in details:
        sev = d.get("severity", "")
        if sev == "CRITICAL":
            has_critical = True
            break

    dq = row.get("data_quality_score")
    if pd.isna(dq):
        dq = 0
    dq = float(dq)

    if (cfg.critical_any_critical and has_critical) or risk_score >= cfg.critical_score:
        return "CRITICAL"
    if risk_score >= cfg.high_risk_score:
        return "HIGH_RISK"
    if risk_score >= cfg.caution_score:
        return "CAUTION"
    if dq < cfg.insufficient_data_dq:
        return "INSUFFICIENT_DATA"
    return "NORMAL"


def _investment_status_derived(quality: str, risk: str) -> str:
    if quality == "INSUFFICIENT_DATA":
        return "INSUFFICIENT_DATA"
    if risk in ("HIGH_RISK", "CRITICAL"):
        return "HIGH_RISK"
    if quality in ("EXCEPTIONAL",):
        return "EXCEPTIONAL"
    if quality in ("GOOD", "EXCELLENT"):
        return "GOOD"
    if quality in ("WEAK", "POOR"):
        return "WEAK"
    return "WATCH"


def _fundamental_bucket(percentile: float) -> str:
    if percentile >= 99:
        return "TOP 1%"
    if percentile >= 95:
        return "TOP 5%"
    if percentile >= 90:
        return "TOP 10%"
    if percentile >= 80:
        return "TOP 20%"
    if percentile <= 1:
        return "BOTTOM 1%"
    if percentile <= 5:
        return "BOTTOM 5%"
    if percentile <= 10:
        return "BOTTOM 10%"
    if percentile <= 20:
        return "BOTTOM 20%"
    return "MID"


def _confidence_multiplier(dq: float, cfg: ConfidenceConfig) -> float:
    """Piecewise-linear confidence multiplier (Candidate B).

    - dq <= eligibility_threshold: ineligible (return 0.0, caller sets NaN)
    - dq >= no_penalty_threshold: 1.0 (no penalty)
    - between: linear ramp from ramp_floor to 1.0
    """
    if cfg.model != "piecewise_linear":
        raise NotImplementedError(
            f"confidence model '{cfg.model}' is not implemented; "
            "only 'piecewise_linear' is supported in P1.4"
        )
    if dq <= cfg.eligibility_threshold:
        return 0.0
    if dq >= cfg.no_penalty_threshold:
        return 1.0
    span = cfg.no_penalty_threshold - cfg.eligibility_threshold
    return cfg.ramp_floor + (1.0 - cfg.ramp_floor) * (dq - cfg.eligibility_threshold) / span


def score_universe(
    metrics: pd.DataFrame,
    ranking_cfg: RankingFullConfig,
    analysis_date: date,
) -> pd.DataFrame:
    if metrics.empty:
        return pd.DataFrame()

    df = metrics.copy()
    all_factors = ranking_cfg.all_factor_names()
    present_factors = [f for f in all_factors if f in df.columns]

    # P0.5-fix D2: skip tickers with zero non-null metrics (e.g. CPER, a
    # commodity ETF with no financial data). Such tickers cannot be ranked and
    # must not appear in ranking_results. The filter happens AFTER metrics
    # calculation but BEFORE scoring so it does not affect any other ticker's
    # score — scoring is per-ticker and NaN values do not participate in
    # winsorization (quantile skips NaN) or percentile ranking (rank keeps NaN).
    if present_factors and "ticker" in df.columns:
        has_any_metric = df[present_factors].notna().any(axis=1)
        skipped = df.loc[~has_any_metric, "ticker"].tolist()
        if skipped:
            logger.info(
                "Skipping %d ticker(s) with zero non-null metrics (excluded from ranking): %s",
                len(skipped),
                skipped,
            )
        df = df.loc[has_any_metric]
        if df.empty:
            return pd.DataFrame()

    for f in present_factors:
        if not pd.api.types.is_numeric_dtype(df[f]):
            logger.warning("Skipping non-numeric ranking factor: %s", f)
            continue
        values = pd.to_numeric(df[f], errors="coerce")
        winsorized = _winsorize(
            values,
            ranking_cfg.winsorize_percentiles.lower,
            ranking_cfg.winsorize_percentiles.upper,
        )
        score = _percentile(winsorized)
        if f in ranking_cfg.inverse_factors:
            score = 100.0 - score
        df[f"{f}_score"] = score.fillna(50.0)  # neutral

    # Group scores and coverage
    all_factor_names = ranking_cfg.all_factor_names()
    expected_raw_cols = [f for f in all_factor_names if f in df.columns]

    for group_name, group_cfg in ranking_cfg.groups.items():
        factor_cols = [f"{f.name}_score" for f in group_cfg.factors if f"{f.name}_score" in df.columns]
        if factor_cols:
            df[f"{group_name}_score"] = df[factor_cols].mean(axis=1)
        else:
            df[f"{group_name}_score"] = 50.0

        raw_cols = [f.name for f in group_cfg.factors if f.name in df.columns]
        if raw_cols:
            df[f"{group_name}_coverage"] = (df[raw_cols].notna().mean(axis=1) * 100.0).round(2)
        else:
            df[f"{group_name}_coverage"] = 0.0

    def _missing(row: pd.Series) -> str:
        missing = [f for f in expected_raw_cols if f in row and pd.isna(row[f])]
        return "; ".join(missing)

    df["missing_factors"] = df.apply(_missing, axis=1)

    # Composite
    df["composite_score"] = 0.0
    for group_name, group_cfg in ranking_cfg.groups.items():
        df["composite_score"] += df[f"{group_name}_score"] * group_cfg.weight

    # Rank and derived columns
    df["rank"] = df["composite_score"].rank(method="min", ascending=False).astype(int)
    df["analysis_date"] = pd.to_datetime(analysis_date)
    df["methodology_version"] = ranking_cfg.methodology_version

    n = len(df)
    df["fundamental_percentile"] = ((n - df["rank"]) / max(1, n - 1) * 100.0).round(2)
    global_group = pd.Series(["all_securities"] * n, index=df.index)
    global_n = pd.Series([n] * n, index=df.index, dtype="Int64")
    df = attach_benchmark_metadata(df, "fundamental_percentile", LEVEL_GLOBAL, global_group, global_n)

    df["fundamental_bucket"] = df["fundamental_percentile"].apply(_fundamental_bucket)
    cfg = ranking_cfg.confidence
    df["confidence_multiplier"] = df["data_quality_score"].apply(
        lambda dq: _confidence_multiplier(float(dq) if pd.notna(dq) else 0.0, cfg)
    )
    df["eligible"] = df["data_quality_score"].apply(
        lambda dq: pd.notna(dq) and float(dq) > cfg.eligibility_threshold
    )
    # Legacy formula (retained for one release for comparison)
    df["confidence_adjusted_score_legacy"] = (
        df["composite_score"] * (0.5 + 0.5 * df["data_quality_score"] / 100.0)
    ).round(2)
    # New piecewise formula
    df["confidence_adjusted_score"] = df.apply(
        lambda row: (
            round(float(row["composite_score"]) * row["confidence_multiplier"], 2)
            if row["eligible"]
            else float("nan")
        ),
        axis=1,
    )
    df["data_completeness_score"] = df["data_quality_score"]

    df = add_flag_columns(df, ranking_cfg)
    df["quality_status"] = df.apply(
        lambda row: _quality_status(row, ranking_cfg.quality_thresholds), axis=1
    )
    df["risk_status"] = df.apply(
        lambda row: _risk_status(row, ranking_cfg.flags.risk_thresholds, ranking_cfg.flags),
        axis=1,
    )
    df["investment_status"] = df.apply(
        lambda row: _investment_status_derived(row["quality_status"], row["risk_status"]),
        axis=1,
    )
    df = add_explanation_columns(df, ranking_cfg)

    df = add_peer_metrics(df)

    def _add_group_rank(col: str, level: str) -> None:
        if col not in df.columns:
            return
        mask = df[col].ne("Unknown") & df[col].notna()
        # Use the group label only for mapped rows; Unknown rows stay NaN.
        group = df[col].where(mask)
        df[f"{col}_rank"] = df["composite_score"].groupby(group).rank(ascending=False, method="min").astype("Int64")
        n = df["ticker"].where(mask).groupby(group).transform("count").astype("Int64")
        df[f"{col}_count"] = n
        df[f"{col}_rank_n"] = n
        attach_benchmark_metadata(df, f"{col}_rank", level, df[col], n)
        df[f"{col}_rank_meaningful"] = (n >= ranking_cfg.min_meaningful_group_size).fillna(False)
        df[f"best_in_{col}"] = ((df[f"{col}_rank"] == 1) & df[f"{col}_rank_meaningful"]).fillna(False)

    _add_group_rank("sector", LEVEL_SECTOR)
    _add_group_rank("industry", LEVEL_INDUSTRY)
    _add_group_rank("peer_group", LEVEL_PEER_GROUP)

    _rel_bands = ranking_cfg.benchmark_reliability.bands
    for _col, _out in (
        ("sector", "sector_benchmark_reliability"),
        ("industry", "industry_benchmark_reliability"),
        ("peer_group", "peer_benchmark_reliability"),
    ):
        if _col in df.columns:
            add_benchmark_reliability(df, _col, _out, _rel_bands)

    return df.sort_values("rank")


def _duckdb_type(s: pd.Series) -> str:
    dtype = str(s.dtype)
    if dtype in ("bool", "boolean") or dtype.lower() in ("bool", "boolean"):
        return "BOOLEAN"
    if "int" in dtype.lower():
        return "BIGINT"
    if "float" in dtype.lower():
        return "DOUBLE"
    if "date" in dtype.lower():
        return "DATE"
    return "TEXT"


def store_ranking(
    db: DuckDBManager,
    results: pd.DataFrame,
    analysis_date: date,
    run_id: str | None = None,
) -> None:
    if results.empty:
        return

    # Keep all result columns (including dynamically generated peer metrics)
    df = results.copy()
    # P5-T4b R24: rows are tagged with their producing run.
    df["run_id"] = run_id
    for c in ["analysis_date", "latest_filing_date"]:
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], errors="coerce").dt.date

    # Ensure every column that will be inserted exists in the table
    for col in df.columns:
        sql_type = _duckdb_type(df[col])
        db._con.execute(
            f'ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "{col}" {sql_type}'
        )

    # P5-T4b R20/R23: run-scoped delete — reruns create a new run and never
    # remove a superseded run's rows; same-run residue stays idempotent.
    db._con.execute(
        "DELETE FROM ranking_results WHERE analysis_date = ? "
        "AND methodology_version = ? AND run_id IS NOT DISTINCT FROM ?",
        [str(analysis_date), str(df["methodology_version"].iloc[0]), run_id])
    db._con.register("ranking_df", df)

    cols = [f'"{c}"' for c in df.columns]
    col_list = ", ".join(cols)
    select_list = ", ".join(f'"{c}"' for c in df.columns)
    db._con.execute(
        f"""
        INSERT INTO ranking_results ({col_list})
        SELECT {select_list}
        FROM ranking_df
        """
    )
    db._con.unregister("ranking_df")
