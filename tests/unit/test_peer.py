from __future__ import annotations

import pandas as pd
import pytest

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

    # App group = A, B. Median = 0.15.
    app_median = result[result["ticker"] == "A"]["roic_peer_group_median"].iloc[0]
    assert app_median == pytest.approx(0.15)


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
