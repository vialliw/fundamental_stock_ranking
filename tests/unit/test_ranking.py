from datetime import date

import pandas as pd

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.ranking.scorer import score_universe


def test_score_universe_basic():
    df = pd.DataFrame(
        {
            "cik": ["1", "2"],
            "ticker": ["A", "B"],
            "company_name": ["A Co", "B Co"],
            "revenue_growth": [0.20, 0.10],
            "gross_margin": [0.40, 0.50],
            "data_quality_score": [80.0, 90.0],
            "latest_filing_date": [date(2025, 10, 31), date(2025, 10, 31)],
            "latest_fiscal_period": ["FY2025", "FY2025"],
        }
    )
    cfg = load_ranking_config()
    results = score_universe(df, cfg, date(2026, 1, 1))
    assert not results.empty
    assert "rank" in results.columns
    assert "composite_score" in results.columns
    assert results.iloc[0]["rank"] == 1


def test_score_universe_missing_factor_is_neutral():
    df = pd.DataFrame(
        {
            "cik": ["1"],
            "ticker": ["A"],
            "company_name": ["A Co"],
            "revenue_growth": [0.15],
            "gross_margin": [None],
            "data_quality_score": [50.0],
            "latest_filing_date": [date(2025, 10, 31)],
            "latest_fiscal_period": ["FY2025"],
        }
    )
    cfg = load_ranking_config()
    results = score_universe(df, cfg, date(2026, 1, 1))
    assert not results.empty
    assert results.iloc[0]["composite_score"] >= 0.0
