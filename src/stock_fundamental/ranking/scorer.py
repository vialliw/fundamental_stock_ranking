from __future__ import annotations

import logging
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from ..config.loader import load_ranking_config
from ..config.models import RankingFullConfig
from ..storage.duckdb import DuckDBManager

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


def _investment_status(dq: float) -> str:
    if pd.isna(dq):
        return "INSUFFICIENT_DATA"
    if dq >= 80:
        return "NORMAL"
    if dq >= 60:
        return "WARNING"
    if dq >= 40:
        return "LOW_CONFIDENCE"
    return "INSUFFICIENT_DATA"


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
    df["confidence_adjusted_score"] = (df["composite_score"] * (0.5 + 0.5 * df["data_quality_score"] / 100.0)).round(2)
    df["investment_status"] = df["data_quality_score"].apply(_investment_status)

    if "sector" in df.columns:
        df["sector_rank"] = df.groupby("sector")["composite_score"].rank(ascending=False, method="min").astype(int)
        df["sector_count"] = df.groupby("sector")["ticker"].transform("count").astype(int)
    if "industry" in df.columns:
        df["industry_rank"] = df.groupby("industry")["composite_score"].rank(ascending=False, method="min").astype(int)
        df["industry_count"] = df.groupby("industry")["ticker"].transform("count").astype(int)
        df["best_in_industry"] = (df["industry_rank"] == 1)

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
        "confidence_adjusted_score",
        "investment_status",
        "sector_rank",
        "industry_rank",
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
            (analysis_date, rank, ticker, company_name, cik, sector, industry,
             composite_score, data_quality_score, growth_score, profitability_score,
             cash_generation_score, balance_sheet_score, shareholder_quality_score,
             stability_score, latest_filing_date, latest_fiscal_period,
             fundamental_percentile, confidence_adjusted_score, investment_status,
             sector_rank, industry_rank, sector_count, industry_count, best_in_industry)
        SELECT analysis_date, rank, ticker, company_name, cik, sector, industry,
               composite_score, data_quality_score, growth_score, profitability_score,
               cash_generation_score, balance_sheet_score, shareholder_quality_score,
               stability_score, latest_filing_date, latest_fiscal_period,
               fundamental_percentile, confidence_adjusted_score, investment_status,
               sector_rank, industry_rank, sector_count, industry_count, best_in_industry
        FROM ranking_df
        """
    )
    db._con.unregister("ranking_df")
