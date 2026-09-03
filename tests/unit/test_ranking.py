from datetime import date

import pandas as pd

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.ranking.benchmark import LEVEL_GLOBAL, LEVEL_NONE, LEVEL_PEER_GROUP, LEVEL_SECTOR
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


def test_score_universe_non_numeric_factor():
    """A factor column with object/Timestamp values should be skipped, not crash."""
    df = pd.DataFrame(
        {
            "cik": ["1", "2"],
            "ticker": ["A", "B"],
            "company_name": ["A Co", "B Co"],
            "revenue_growth": [pd.Timestamp("2025-10-31"), pd.Timestamp("2025-10-31")],
            "gross_margin": [0.40, 0.50],
            "data_quality_score": [80.0, 90.0],
            "latest_filing_date": [date(2025, 10, 31), date(2025, 10, 31)],
            "latest_fiscal_period": ["FY2025", "FY2025"],
        }
    )
    cfg = load_ranking_config()
    results = score_universe(df, cfg, date(2026, 1, 1))
    assert not results.empty
    assert "revenue_growth_score" not in results.columns
    assert "rank" in results.columns


def test_winsorize_with_object_dtype():
    import numpy as np
    from stock_fundamental.ranking.scorer import _winsorize
    s = pd.Series(["a", "b", "c"], dtype=object)
    out = _winsorize(s, 0.05, 0.95)
    assert out.isna().all()


def test_score_universe_derived_columns():
    df = pd.DataFrame(
        {
            "cik": ["1", "2", "3"],
            "ticker": ["A", "B", "C"],
            "company_name": ["A Co", "B Co", "C Co"],
            "revenue_growth": [0.30, 0.20, 0.10],
            "gross_margin": [0.50, 0.40, 0.30],
            "roic": [0.20, 0.15, 0.10],
            "data_quality_score": [90.0, 30.0, 80.0],
            "sector": ["Tech", "Tech", "Health"],
            "industry": ["Software", "Software", "Pharma"],
            "peer_group": ["Application Software", "Application Software", "Pharma"],
            "latest_filing_date": [date(2025, 10, 31)] * 3,
            "latest_fiscal_period": ["FY2025"] * 3,
        }
    )
    cfg = load_ranking_config()
    results = score_universe(df, cfg, date(2026, 1, 1))

    for col in [
        "fundamental_percentile",
        "fundamental_percentile_level",
        "fundamental_percentile_group",
        "fundamental_percentile_n",
        "fundamental_bucket",
        "confidence_adjusted_score",
        "data_completeness_score",
        "investment_status",
        "red_flags",
        "positive_flags",
        "red_flag_count",
        "positive_flag_count",
        "sector_rank",
        "sector_rank_level",
        "industry_rank",
        "industry_rank_level",
        "peer_group_rank",
        "peer_group_rank_level",
        "peer_group_count",
        "best_in_peer_group",
        "best_in_industry",
        "sector_rank_meaningful",
        "industry_rank_meaningful",
        "peer_group_rank_meaningful",
        "roic_industry_median",
        "roic_industry_median_level",
        "roic_industry_percentile",
        "roic_industry_percentile_level",
        "why_good",
        "why_bad",
    ]:
        assert col in results.columns

    top = results.iloc[0]
    assert top["fundamental_percentile"] == 100.0
    assert top["fundamental_bucket"] == "TOP 1%"
    assert top["investment_status"] == "GOOD"
    # Group too small (3 < 5) so best_in_* is False even for rank 1.
    assert top["best_in_peer_group"] == False
    assert top["best_in_industry"] == False
    assert top["fundamental_percentile_level"] == LEVEL_GLOBAL
    assert top["fundamental_percentile_group"] == "all_securities"
    assert top["fundamental_percentile_n"] == 3
    assert top["peer_group_rank_level"] == LEVEL_PEER_GROUP

    low_dq = results[results["ticker"] == "B"].iloc[0]
    assert low_dq["investment_status"] == "INSUFFICIENT_DATA"
    assert low_dq["confidence_adjusted_score"] < low_dq["composite_score"]


def test_score_universe_coverage_and_missing():
    df = pd.DataFrame(
        {
            "cik": ["1", "2"],
            "ticker": ["A", "B"],
            "company_name": ["A Co", "B Co"],
            "revenue_growth": [0.20, None],
            "gross_margin": [0.50, 0.40],
            "data_quality_score": [90.0, 80.0],
            "latest_filing_date": [date(2025, 10, 31)] * 2,
            "latest_fiscal_period": ["FY2025"] * 2,
        }
    )
    cfg = load_ranking_config()
    results = score_universe(df, cfg, date(2026, 1, 1))
    assert any(c.endswith("_coverage") for c in results.columns)
    assert "missing_factors" in results.columns
    # B has missing revenue_growth
    missing_b = results[results["ticker"] == "B"]["missing_factors"].iloc[0]
    assert "revenue_growth" in missing_b


def test_winsorize_with_inf():
    import numpy as np
    from stock_fundamental.ranking.scorer import _winsorize
    s = pd.Series([1.0, 2.0, np.inf, 3.0])
    out = _winsorize(s, 0.05, 0.95)
    assert not out.isna().all()


def test_score_universe_unknown_peer_group_not_ranked():
    df = pd.DataFrame({
        "ticker": ["A", "B", "C"],
        "cik": ["1", "2", "3"],
        "sector": ["Technology", "Technology", "Unknown"],
        "industry": ["Software", "Software", "Unknown"],
        "peer_group": ["Software", "Unknown", "Unknown"],
        "revenue_growth": [0.1, 0.2, 0.3],
    })
    df["composite_score"] = 50.0
    df["data_quality_score"] = 80.0
    df["growth_score"] = 50.0
    df["profitability_score"] = 50.0
    df["cash_generation_score"] = 50.0
    df["balance_sheet_score"] = 50.0
    df["shareholder_quality_score"] = 50.0
    df["stability_score"] = 50.0
    ranking_cfg = load_ranking_config()
    out = score_universe(df, ranking_cfg, date(2026, 8, 29))

    # Unknown peer_group should not be treated as a real group
    assert out["peer_group_count"].isna().sum() == 2
    assert out.loc[1, "peer_group_rank"] is pd.NA or pd.isna(out.loc[1, "peer_group_rank"])
    assert out.loc[2, "peer_group_rank"] is pd.NA or pd.isna(out.loc[2, "peer_group_rank"])
    assert pd.isna(out.loc[1, "best_in_peer_group"]) or not out.loc[1, "best_in_peer_group"]
    assert pd.isna(out.loc[2, "best_in_peer_group"]) or not out.loc[2, "best_in_peer_group"]

    # Unknown peer_group ranks are explicitly NONE, not treated as a real group
    assert out.loc[1, "peer_group_rank_level"] == LEVEL_NONE
    assert out.loc[2, "peer_group_rank_level"] == LEVEL_NONE
    assert out.loc[1, "peer_group_rank_group"] == "Unknown"
    assert out.loc[2, "peer_group_rank_group"] == "Unknown"

    # Known peer_group A is rank 1 in its group
    assert out.loc[0, "peer_group_rank"] == 1
    assert out.loc[0, "peer_group_count"] == 1
    assert out.loc[0, "peer_group_rank_n"] == 1
    assert out.loc[0, "peer_group_rank_level"] == LEVEL_PEER_GROUP
    # Group too small (1 < 5) so best_in_peer_group is False even for rank 1.
    assert out.loc[0, "best_in_peer_group"] == False

    # Sector rank is still calculated for A
    assert out.loc[0, "sector_rank_level"] == LEVEL_SECTOR


def test_zero_metric_ticker_excluded():
    """P0.5-fix D2: a ticker with zero non-null metrics is excluded from
    ranking_results (not scored, no ranking row produced)."""
    df = pd.DataFrame(
        {
            "cik": ["1", "2", "3"],
            "ticker": ["A", "B", "CPER"],
            "company_name": ["A Co", "B Co", "Commodity ETF"],
            "revenue_growth": [0.20, 0.10, None],
            "gross_margin": [0.40, 0.50, None],
            "data_quality_score": [80.0, 90.0, 0.0],
            "latest_filing_date": [date(2025, 10, 31)] * 3,
            "latest_fiscal_period": ["FY2025"] * 3,
        }
    )
    cfg = load_ranking_config()
    results = score_universe(df, cfg, date(2026, 8, 29))
    ranked_tickers = set(results["ticker"].tolist())
    assert "CPER" not in ranked_tickers, "zero-metric ticker must not be ranked"
    assert ranked_tickers == {"A", "B"}
    assert len(results) == 2


def test_zero_metric_ticker_excluded_does_not_change_other_scores():
    """P0.5-fix D2 (no-silent-change): removing a zero-metric ticker does not
    change the composite_score of the remaining tickers. Scoring is per-ticker
    and NaN values do not participate in winsorization or percentile ranking."""
    base = pd.DataFrame(
        {
            "cik": ["1", "2", "3"],
            "ticker": ["A", "B", "CPER"],
            "company_name": ["A Co", "B Co", "Commodity ETF"],
            "revenue_growth": [0.20, 0.10, None],
            "gross_margin": [0.40, 0.50, None],
            "data_quality_score": [80.0, 90.0, 0.0],
            "latest_filing_date": [date(2025, 10, 31)] * 3,
            "latest_fiscal_period": ["FY2025"] * 3,
        }
    )
    without_cper = base[base["ticker"] != "CPER"].reset_index(drop=True)
    cfg = load_ranking_config()
    with_cper = score_universe(base, cfg, date(2026, 8, 29))
    without = score_universe(without_cper, cfg, date(2026, 8, 29))
    # composite_score for A and B must be unchanged.
    for ticker in ("A", "B"):
        s_with = with_cper.loc[with_cper["ticker"] == ticker, "composite_score"].iloc[0]
        s_without = without.loc[without["ticker"] == ticker, "composite_score"].iloc[0]
        assert abs(s_with - s_without) < 1e-9, (
            f"{ticker} composite_score changed: {s_with} vs {s_without}"
        )


def _build_group_df(n: int, sector: str = "Tech") -> pd.DataFrame:
    """Build a minimal DataFrame with `n` tickers all in the same sector.

    Ticker A has the highest revenue_growth so it is clearly rank 1.
    """
    tickers = [chr(ord("A") + i) for i in range(n)]
    growth = [0.30 - i * 0.05 for i in range(n)]
    return pd.DataFrame(
        {
            "cik": [str(i + 1) for i in range(n)],
            "ticker": tickers,
            "company_name": [f"{t} Co" for t in tickers],
            "revenue_growth": growth,
            "gross_margin": [0.40] * n,
            "data_quality_score": [80.0] * n,
            "sector": [sector] * n,
            "industry": ["Software"] * n,
            "peer_group": ["Application Software"] * n,
            "latest_filing_date": [date(2025, 10, 31)] * n,
            "latest_fiscal_period": ["FY2025"] * n,
        }
    )


def test_rank_meaningful_small_group():
    """R4a: a group smaller than min_meaningful_group_size (3 < 5) is not
    meaningful; best_in_sector is False even for the rank-1 ticker."""
    df = _build_group_df(3)
    cfg = load_ranking_config()
    out = score_universe(df, cfg, date(2026, 9, 3))

    assert (out["sector_rank_meaningful"] == False).all()
    assert (out["best_in_sector"] == False).all()
    # rank and count are still computed correctly
    assert out["sector_rank"].min() == 1
    assert (out["sector_count"] == 3).all()


def test_rank_meaningful_large_group():
    """R4b: a group larger than the threshold (6 >= 5) is meaningful;
    best_in_sector is True for the rank-1 ticker only."""
    df = _build_group_df(6)
    cfg = load_ranking_config()
    out = score_universe(df, cfg, date(2026, 9, 3))

    assert (out["sector_rank_meaningful"] == True).all()
    top = out.loc[out["sector_rank"] == 1].iloc[0]
    assert top["best_in_sector"] == True
    others = out.loc[out["sector_rank"] != 1]
    assert (others["best_in_sector"] == False).all()


def test_rank_meaningful_boundary():
    """R4c: exactly 5 is meaningful (5 >= 5); exactly 4 is not (4 < 5)."""
    df5 = _build_group_df(5)
    cfg = load_ranking_config()
    out5 = score_universe(df5, cfg, date(2026, 9, 3))
    assert (out5["sector_rank_meaningful"] == True).all()

    df4 = _build_group_df(4)
    out4 = score_universe(df4, cfg, date(2026, 9, 3))
    assert (out4["sector_rank_meaningful"] == False).all()


def test_rank_meaningful_unknown_group():
    """R4d: Unknown peer_group is not meaningful (consistent with NA
    rank/count behavior for Unknown groups)."""
    df = pd.DataFrame(
        {
            "cik": ["1", "2"],
            "ticker": ["A", "B"],
            "company_name": ["A Co", "B Co"],
            "revenue_growth": [0.30, 0.10],
            "gross_margin": [0.40, 0.40],
            "data_quality_score": [80.0, 80.0],
            "sector": ["Tech", "Tech"],
            "industry": ["Software", "Software"],
            "peer_group": ["Unknown", "Unknown"],
            "latest_filing_date": [date(2025, 10, 31)] * 2,
            "latest_fiscal_period": ["FY2025"] * 2,
        }
    )
    cfg = load_ranking_config()
    out = score_universe(df, cfg, date(2026, 9, 3))
    assert (out["peer_group_rank_meaningful"] == False).all()
    assert (out["best_in_peer_group"] == False).all()


def test_rank_meaningful_configurable():
    """R4f: overriding min_meaningful_group_size to 2 makes a 3-ticker
    group meaningful and best_in_{level} True for rank 1."""
    df = _build_group_df(3)
    cfg = load_ranking_config()
    cfg = cfg.model_copy(update={"min_meaningful_group_size": 2})
    out = score_universe(df, cfg, date(2026, 9, 3))

    assert (out["sector_rank_meaningful"] == True).all()
    top = out.loc[out["sector_rank"] == 1].iloc[0]
    assert top["best_in_sector"] == True


def test_rank_meaningful_all_three_levels():
    """R4g: sector (6, meaningful), industry (3, not meaningful), and
    peer_group (2, not meaningful) tested simultaneously."""
    n = 6
    tickers = [chr(ord("A") + i) for i in range(n)]
    growth = [0.30 - i * 0.05 for i in range(n)]
    df = pd.DataFrame(
        {
            "cik": [str(i + 1) for i in range(n)],
            "ticker": tickers,
            "company_name": [f"{t} Co" for t in tickers],
            "revenue_growth": growth,
            "gross_margin": [0.40] * n,
            "data_quality_score": [80.0] * n,
            "sector": ["Tech"] * n,
            "industry": ["Software"] * 3 + ["Hardware"] * 3,
            "peer_group": ["App Software"] * 2 + ["Systems"] * 2 + ["Devices"] * 2,
            "latest_filing_date": [date(2025, 10, 31)] * n,
            "latest_fiscal_period": ["FY2025"] * n,
        }
    )
    cfg = load_ranking_config()
    out = score_universe(df, cfg, date(2026, 9, 3))

    assert (out["sector_rank_meaningful"] == True).all()
    assert (out["industry_rank_meaningful"] == False).all()
    assert (out["peer_group_rank_meaningful"] == False).all()
