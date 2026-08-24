from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from ..storage.duckdb import DuckDBManager


def _closest_previous_ranking(
    db: DuckDBManager, analysis_date: date, target_days: int
) -> pd.DataFrame:
    target = analysis_date - timedelta(days=target_days)
    sql = """
        SELECT analysis_date
        FROM ranking_results
        WHERE analysis_date < ?
        GROUP BY analysis_date
        ORDER BY analysis_date DESC
    """
    dates = db.query_df(sql, [str(analysis_date)])
    if dates.empty:
        return pd.DataFrame()
    dates["analysis_date"] = pd.to_datetime(dates["analysis_date"]).dt.date
    dates["delta"] = (dates["analysis_date"] - target).abs()
    chosen = dates.sort_values("delta").iloc[0]["analysis_date"]
    return db.query_df(
        "SELECT ticker, composite_score FROM ranking_results WHERE analysis_date = ?",
        [str(chosen)],
    )


def add_momentum(
    results: pd.DataFrame, db: DuckDBManager, analysis_date: date
) -> pd.DataFrame:
    results = results.copy()
    for label, days in [("1q", 90), ("1y", 365)]:
        prev = _closest_previous_ranking(db, analysis_date, days)
        if not prev.empty:
            merged = results.merge(
                prev.rename(columns={"composite_score": f"prev_{label}"}),
                on="ticker",
                how="left",
            )
            merged[f"score_change_{label}"] = (
                merged["composite_score"] - merged[f"prev_{label}"]
            )
            results = merged.drop(columns=[f"prev_{label}"])
        else:
            results[f"score_change_{label}"] = None

    def _trend(change: float | None) -> str:
        if pd.isna(change):
            return "UNKNOWN"
        if change > 5:
            return "IMPROVING"
        if change < -5:
            return "DETERIORATING"
        return "STABLE"

    results["quality_trend"] = results["score_change_1q"].apply(_trend)
    results["fundamental_momentum"] = (
        pd.to_numeric(results["score_change_1q"], errors="coerce").round(2)
    )
    return results
