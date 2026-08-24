from __future__ import annotations

import logging
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from ..config.loader import load_ranking_config
from ..config.models import RankingFullConfig
from ..storage.duckdb import DuckDBManager
from .flags import add_flag_columns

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

    # Group scores
    for group_name, group_cfg in ranking_cfg.groups.items():
        factor_cols = [f"{f.name}_score" for f in group_cfg.factors if f"{f.name}_score" in df.columns]
        if factor_cols:
            df[f"{group_name}_score"] = df[factor_cols].mean(axis=1)
        else:
            df[f"{group_name}_score"] = 50.0

    # Composite
    df["composite_score"] = 0.0
    for group_name, group_cfg in ranking_cfg.groups.items():
        df["composite_score"] += df[f"{group_name}_score"] * group_cfg.weight

    # Rank and derived columns
    df["rank"] = df["composite_score"].rank(method="min", ascending=False).astype(int)
    df["analysis_date"] = pd.to_datetime(analysis_date)

    n = len(df)
    df["fundamental_percentile"] = ((n - df["rank"]) / max(1, n - 1) * 100.0).round(2)
    df["fundamental_bucket"] = df["fundamental_percentile"].apply(_fundamental_bucket)
    df["confidence_adjusted_score"] = (df["composite_score"] * (0.5 + 0.5 * df["data_quality_score"] / 100.0)).round(2)
    df["data_completeness_score"] = df["data_quality_score"]

    df = add_flag_columns(df)
    df["investment_status"] = df.apply(_investment_status, axis=1)

    if "sector" in df.columns:
        df["sector_rank"] = df.groupby("sector")["composite_score"].rank(ascending=False, method="min").astype(int)
        df["sector_count"] = df.groupby("sector")["ticker"].transform("count").astype(int)
    if "industry" in df.columns:
        df["industry_rank"] = df.groupby("industry")["composite_score"].rank(ascending=False, method="min").astype(int)
        df["industry_count"] = df.groupby("industry")["ticker"].transform("count").astype(int)
        df["best_in_industry"] = (df["industry_rank"] == 1)
    if "peer_group" in df.columns:
        df["peer_group_rank"] = df.groupby("peer_group")["composite_score"].rank(ascending=False, method="min").astype(int)
        df["peer_group_count"] = df.groupby("peer_group")["ticker"].transform("count").astype(int)
        df["best_in_peer_group"] = (df["peer_group_rank"] == 1)

    return df.sort_values("rank")


def store_ranking(
    db: DuckDBManager,
    results: pd.DataFrame,
    analysis_date: date,
) -> None:
    if results.empty:
        return

    ranking_cols = [
        "analysis_date",
        "rank",
        "ticker",
        "company_name",
        "cik",
        "sector",
        "industry",
        "composite_score",
        "data_quality_score",
        "growth_score",
        "profitability_score",
        "cash_generation_score",
        "balance_sheet_score",
        "shareholder_quality_score",
        "stability_score",
        "latest_filing_date",
        "latest_fiscal_period",
        "fundamental_percentile",
        "fundamental_bucket",
        "confidence_adjusted_score",
        "data_completeness_score",
        "investment_status",
        "red_flags",
        "positive_flags",
        "red_flag_count",
        "positive_flag_count",
        "sector_rank",
        "industry_rank",
        "peer_group_rank",
        "peer_group_count",
        "best_in_peer_group",
        "sector_count",
        "industry_count",
        "best_in_industry",
    ]

    existing = [c for c in ranking_cols if c in results.columns]
    df = results[existing].copy()
    for c in ["analysis_date", "latest_filing_date"]:
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], errors="coerce").dt.date

    db._con.execute("DELETE FROM ranking_results WHERE analysis_date = ?", [str(analysis_date)])
    db._con.register("ranking_df", df)
    db._con.execute(
        """
        INSERT INTO ranking_results
            (analysis_date, rank, ticker, company_name, cik, sector, industry, peer_group,
             composite_score, data_quality_score, growth_score, profitability_score,
             cash_generation_score, balance_sheet_score, shareholder_quality_score,
             stability_score, latest_filing_date, latest_fiscal_period,
             fundamental_percentile, fundamental_bucket, confidence_adjusted_score,
             data_completeness_score, investment_status, red_flags, positive_flags,
             red_flag_count, positive_flag_count, sector_rank, industry_rank,
             peer_group_rank, peer_group_count, best_in_peer_group,
             sector_count, industry_count, best_in_industry)
        SELECT analysis_date, rank, ticker, company_name, cik, sector, industry, peer_group,
               composite_score, data_quality_score, growth_score, profitability_score,
               cash_generation_score, balance_sheet_score, shareholder_quality_score,
               stability_score, latest_filing_date, latest_fiscal_period,
               fundamental_percentile, fundamental_bucket, confidence_adjusted_score,
               data_completeness_score, investment_status, red_flags, positive_flags,
               red_flag_count, positive_flag_count, sector_rank, industry_rank,
               peer_group_rank, peer_group_count, best_in_peer_group,
               sector_count, industry_count, best_in_industry
        FROM ranking_df
        """
    )
    db._con.unregister("ranking_df")
