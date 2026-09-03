import pandas as pd

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.ranking.explain import add_explanation_columns


def test_why_good_and_bad():
    cfg = load_ranking_config()
    df = pd.DataFrame(
        {
            "positive_flags": ["HIGH_GROWTH"],
            "red_flags": ["NEGATIVE_FCF"],
            "growth_score": [85.0],
            "profitability_score": [35.0],
            "cash_generation_score": [55.0],
            "data_quality_score": [45.0],
            "best_in_peer_group": [True],
            "best_in_industry": [False],
            "fundamental_bucket": ["TOP 5%"],
            "risk_status": ["HIGH_RISK"],
            "quality_status": ["AVERAGE"],
        }
    )
    result = add_explanation_columns(df, cfg)
    assert "why_good" in result.columns
    assert "why_bad" in result.columns
    assert "High revenue growth" in result.iloc[0]["why_good"]
    assert "Best in peer group" in result.iloc[0]["why_good"]
    assert "Negative free cash flow" in result.iloc[0]["why_bad"]
    assert "Weak Profitability" in result.iloc[0]["why_bad"] or "profitability" in result.iloc[0]["why_bad"].lower()
    assert "Risk status: HIGH_RISK" in result.iloc[0]["why_bad"]
