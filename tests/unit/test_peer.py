from __future__ import annotations

import pandas as pd
import pytest

from stock_fundamental.ranking.benchmark import LEVEL_INDUSTRY, LEVEL_NONE, LEVEL_PEER_GROUP
from stock_fundamental.ranking.peer import KEY_METRICS, add_peer_metrics


def test_peer_metrics_basic():
    df = pd.DataFrame(
        {
            "ticker": ["A", "B", "C", "D"],
            "industry": ["Tech", "Tech", "Tech", "Health"],
            "peer_group": ["App", "App", "Sys", "Health"],
            "roic": [0.20, 0.10, 0.15, 0.05],
        }
    )
    result = add_peer_metrics(df, key_metrics=["roic"])
    assert "roic_industry_median" in result.columns
    assert "roic_industry_percentile" in result.columns
    assert "roic_peer_group_median" in result.columns
    assert "roic_peer_group_percentile" in result.columns
    assert "roic_industry_median_level" in result.columns
    assert "roic_peer_group_median_level" in result.columns
    assert "roic_industry_median_n" in result.columns
    assert "roic_peer_group_median_n" in result.columns

    # App group = A, B. Median = 0.15.
    app_median = result[result["ticker"] == "A"]["roic_peer_group_median"].iloc[0]
    assert app_median == pytest.approx(0.15)

    # Benchmark metadata should be explicit.
    a_row = result[result["ticker"] == "A"].iloc[0]
    assert a_row["roic_peer_group_median_level"] == LEVEL_PEER_GROUP
    assert a_row["roic_peer_group_median_group"] == "App"
    assert a_row["roic_peer_group_median_n"] == 2
    assert a_row["roic_industry_median_level"] == LEVEL_INDUSTRY
    assert a_row["roic_industry_median_n"] == 3


def test_peer_metrics_unknown_group():
    df = pd.DataFrame(
        {
            "ticker": ["A", "B"],
            "industry": ["Tech", "Unknown"],
            "peer_group": ["App", "Unknown"],
            "roic": [0.20, 0.10],
        }
    )
    result = add_peer_metrics(df, key_metrics=["roic"])
    unknown = result[result["ticker"] == "B"].iloc[0]
    assert pd.isna(unknown["roic_peer_group_median"])
    assert pd.isna(unknown["roic_peer_group_percentile"])
    assert unknown["roic_peer_group_median_level"] == LEVEL_NONE
    assert unknown["roic_peer_group_median_group"] == "Unknown"
    assert pd.isna(unknown["roic_peer_group_median_n"])
    assert unknown["roic_industry_median_level"] == LEVEL_NONE


def test_peer_metrics_missing_group():
    df = pd.DataFrame({"ticker": ["A"], "roic": [0.1]})
    result = add_peer_metrics(df, key_metrics=["roic"])
    assert "roic_industry_median" not in result.columns
    assert "roic_peer_group_median" not in result.columns


def test_peer_metrics_missing_metric():
    df = pd.DataFrame({"ticker": ["A"], "industry": ["Tech"]})
    result = add_peer_metrics(df, key_metrics=["roic"])
    assert "roic_industry_median" not in result.columns


def test_peer_metrics_non_numeric():
    df = pd.DataFrame(
        {
            "ticker": ["A", "B"],
            "industry": ["Tech", "Tech"],
            "roic": ["bad", 0.1],
        }
    )
    result = add_peer_metrics(df, key_metrics=["roic"])
    # One non-numeric value should not break the computation for others
    assert "roic_industry_median" in result.columns
    assert result["roic_industry_median"].notna().all()


def test_peer_metrics_small_group():
    df = pd.DataFrame(
        {
            "ticker": ["A", "B"],
            "industry": ["Tech", "Tech"],
            "peer_group": ["Solo", "Solo"],
            "roic": [0.20, 0.10],
        }
    )
    result = add_peer_metrics(df, key_metrics=["roic"])
    a = result[result["ticker"] == "A"].iloc[0]
    assert a["roic_peer_group_median_n"] == 2
    assert a["roic_peer_group_median"] == pytest.approx(0.15)
    # Percentile within a 2-member group: rank 1 = 100, rank 2 = 50 for min method
    assert a["roic_peer_group_percentile"] == pytest.approx(100.0)
