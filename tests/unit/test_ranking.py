from datetime import date
import json

import numpy as np
import pandas as pd
import pytest

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.config.models import ConfidenceConfig
from stock_fundamental.ranking.benchmark import LEVEL_GLOBAL, LEVEL_NONE, LEVEL_PEER_GROUP, LEVEL_SECTOR
from stock_fundamental.ranking.scorer import (
    _confidence_multiplier,
    _investment_status_derived,
    _quality_status,
    _risk_status,
    score_universe,
)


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
        "confidence_multiplier",
        "eligible",
        "confidence_adjusted_score_legacy",
        "data_completeness_score",
        "investment_status",
        "quality_status",
        "risk_status",
        "risk_score",
        "red_flag_details",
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
    # composite=77.5 (< 80) so quality_status=EXCELLENT, not EXCEPTIONAL.
    assert top["quality_status"] == "EXCELLENT"
    assert top["risk_status"] == "NORMAL"
    assert top["investment_status"] == "GOOD"  # EXCELLENT + NORMAL → GOOD (unchanged)
    # Group too small (3 < 5) so best_in_* is False even for rank 1.
    assert top["best_in_peer_group"] == False
    assert top["best_in_industry"] == False
    assert top["fundamental_percentile_level"] == LEVEL_GLOBAL
    assert top["fundamental_percentile_group"] == "all_securities"
    assert top["fundamental_percentile_n"] == 3
    assert top["peer_group_rank_level"] == LEVEL_PEER_GROUP

    low_dq = results[results["ticker"] == "B"].iloc[0]
    # dq=30 is not < insufficient_data_dq (30), so quality_status=POOR (not
    # INSUFFICIENT_DATA). investment_status derived: POOR + NORMAL → WEAK.
    assert low_dq["quality_status"] == "POOR"
    assert low_dq["investment_status"] == "WEAK"  # was INSUFFICIENT_DATA
    assert low_dq["confidence_adjusted_score"] < low_dq["composite_score"]

    # Ticker A (dq=90): no penalty
    top = results[results["ticker"] == "A"].iloc[0]
    assert top["eligible"] == True
    assert top["confidence_multiplier"] == 1.0
    assert top["confidence_adjusted_score"] == top["composite_score"]  # no penalty

    # Ticker B (dq=30): penalized but eligible
    assert low_dq["eligible"] == True
    assert low_dq["confidence_multiplier"] < 1.0
    assert low_dq["confidence_adjusted_score"] < low_dq["composite_score"]
    # Legacy is always computed
    assert "confidence_adjusted_score_legacy" in low_dq.index
    assert low_dq["confidence_adjusted_score_legacy"] < low_dq["composite_score"]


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


def test_quality_status_thresholds():
    """quality_status has 7 levels; DQ is checked first (INSUFFICIENT_DATA)."""
    cfg = load_ranking_config()
    qt = cfg.quality_thresholds
    cases = [
        (85, 85, "EXCEPTIONAL"),
        (75, 75, "EXCELLENT"),
        (65, 65, "GOOD"),
        (55, 55, "AVERAGE"),
        (45, 45, "WEAK"),
        (35, 35, "POOR"),
        (85, 20, "INSUFFICIENT_DATA"),  # DQ checked first
        (85, 55, "AVERAGE"),  # DQ limits quality (55 < good_dq=60 → AVERAGE)
    ]
    for composite, dq, expected in cases:
        row = pd.Series({"composite_score": composite, "data_quality_score": dq})
        assert _quality_status(row, qt) == expected, (
            f"(composite={composite}, dq={dq}) -> expected {expected}"
        )


def test_risk_status_precedence():
    """risk_status has 5 levels; INSUFFICIENT_DATA is the fallback after risk flags."""
    cfg = load_ranking_config()
    rt = cfg.flags.risk_thresholds
    fc = cfg.flags
    crit_details = [{"code": "NEGATIVE_EQUITY", "severity": "CRITICAL"}]
    no_details: list = []

    cases = [
        (8, crit_details, 70, "CRITICAL"),  # has CRITICAL flag
        (8, no_details, 70, "CRITICAL"),  # score >= 8
        (4, no_details, 70, "HIGH_RISK"),
        (2, no_details, 70, "CAUTION"),
        (0, no_details, 20, "INSUFFICIENT_DATA"),  # no flags, poor DQ
        (0, no_details, 70, "NORMAL"),
        (8, crit_details, 20, "CRITICAL"),  # risk visible despite low DQ
    ]
    for score, details, dq, expected in cases:
        row = pd.Series({
            "risk_score": score,
            "red_flag_details": json.dumps(details) if details else "[]",
            "data_quality_score": dq,
        })
        assert _risk_status(row, rt, fc) == expected, (
            f"(score={score}, details={details}, dq={dq}) -> expected {expected}"
        )


def test_investment_status_derived():
    """investment_status is derived from quality_status + risk_status per spec §6.6."""
    cases = [
        ("EXCEPTIONAL", "NORMAL", "EXCEPTIONAL"),
        ("GOOD", "NORMAL", "GOOD"),
        ("EXCELLENT", "NORMAL", "GOOD"),
        ("AVERAGE", "NORMAL", "WATCH"),
        ("EXCEPTIONAL", "HIGH_RISK", "HIGH_RISK"),
        ("GOOD", "CRITICAL", "HIGH_RISK"),
        ("WEAK", "NORMAL", "WEAK"),
        ("POOR", "NORMAL", "WEAK"),
        ("INSUFFICIENT_DATA", "NORMAL", "INSUFFICIENT_DATA"),
        ("INSUFFICIENT_DATA", "CRITICAL", "INSUFFICIENT_DATA"),
    ]
    for quality, risk, expected in cases:
        assert _investment_status_derived(quality, risk) == expected, (
            f"(quality={quality}, risk={risk}) -> expected {expected}"
        )


def test_quality_and_risk_independent():
    """A company can be high-quality AND high-risk (composite>=80, dq=85, NEGATIVE_EQUITY)."""
    # Provide all factors so A reaches composite >= 80 (EXCEPTIONAL threshold).
    # Inverse factors (debt_to_equity, net_debt_to_ebitda, net_debt,
    # share_dilution) get LOW values for A so the inverted score is high.
    df = pd.DataFrame(
        {
            "cik": ["1", "2"],
            "ticker": ["A", "B"],
            "company_name": ["A Co", "B Co"],
            "revenue_growth": [0.30, 0.10],
            "revenue_cagr": [0.25, 0.05],
            "eps_growth": [0.20, 0.05],
            "fcf_growth": [0.20, 0.05],
            "gross_margin": [0.50, 0.30],
            "operating_margin": [0.30, 0.10],
            "net_margin": [0.20, 0.05],
            "roe": [0.25, 0.10],
            "roa": [0.15, 0.05],
            "roic": [0.20, 0.10],
            "fcf_margin": [0.15, 0.05],
            "ocf_to_net_income": [1.2, 0.8],
            "current_ratio": [2.0, 1.0],
            "debt_to_equity": [0.2, 1.5],
            "net_debt_to_ebitda": [0.5, 3.0],
            "net_debt": [0.0, 100.0],
            "share_dilution": [-0.05, 0.10],
            "revenue_growth_consistency": [0.9, 0.5],
            "operating_margin_stability": [0.9, 0.5],
            "fcf_consistency": [0.9, 0.5],
            "equity": [-5e6, 1e6],
            "data_quality_score": [85.0, 85.0],
            "sector": ["Tech", "Tech"],
            "industry": ["Software", "Software"],
            "peer_group": ["Application Software", "Application Software"],
            "latest_filing_date": [date(2025, 10, 31)] * 2,
            "latest_fiscal_period": ["FY2025"] * 2,
        }
    )
    cfg = load_ranking_config()
    results = score_universe(df, cfg, date(2026, 9, 3))
    a = results[results["ticker"] == "A"].iloc[0]
    assert a["composite_score"] >= 80
    assert a["quality_status"] == "EXCEPTIONAL"
    assert a["risk_status"] == "CRITICAL"
    assert a["investment_status"] == "HIGH_RISK"  # risk overrides quality


def _default_confidence_cfg() -> ConfidenceConfig:
    return ConfidenceConfig()


def test_confidence_multiplier_piecewise():
    """R4a: _confidence_multiplier with default config (elig=25, nopenalty=80, floor=0.3)."""
    cfg = _default_confidence_cfg()
    cases = [
        (100, 1.0, True),
        (80, 1.0, True),
        (79.9, 0.999, True),
        (60, 0.745, True),
        (50, 0.618, True),
        (40, 0.491, True),
        (25.1, 0.301, True),
        (25.0, 0.0, False),
        (24.9, 0.0, False),
        (10, 0.0, False),
        (0, 0.0, False),
    ]
    for dq, expected_mult, expected_eligible in cases:
        mult = _confidence_multiplier(float(dq), cfg)
        assert mult == pytest.approx(expected_mult, abs=0.001), (
            f"dq={dq}: multiplier {mult} != {expected_mult}"
        )
        eligible = float(dq) > cfg.eligibility_threshold
        assert eligible == expected_eligible, (
            f"dq={dq}: eligible {eligible} != {expected_eligible}"
        )


def _score_single(composite: float, dq: float, cfg: ConfidenceConfig | None = None) -> pd.Series:
    """Run score_universe on a single-ticker fixture and return the result row."""
    df = pd.DataFrame(
        {
            "cik": ["1"],
            "ticker": ["A"],
            "company_name": ["A Co"],
            "revenue_growth": [0.20],
            "gross_margin": [0.40],
            "data_quality_score": [float(dq)],
            "latest_filing_date": [date(2025, 10, 31)],
            "latest_fiscal_period": ["FY2025"],
        }
    )
    ranking_cfg = load_ranking_config()
    if cfg is not None:
        ranking_cfg = ranking_cfg.model_copy(update={"confidence": cfg})
    # Override composite_score by providing a pre-computed one is not possible
    # via score_universe (it recomputes). Instead, we rely on the produced
    # composite_score and assert relative to it.
    results = score_universe(df, ranking_cfg, date(2026, 1, 1))
    return results.iloc[0]


def test_confidence_adjusted_score_eligible():
    """R4b: composite=80, dq=60 → eligible, multiplier≈0.745, score≈59.6."""
    cfg = _default_confidence_cfg()
    row = _score_single(composite=80, dq=60, cfg=cfg)
    assert row["eligible"] == True
    assert row["confidence_multiplier"] == pytest.approx(0.745, abs=0.001)
    # New score = composite * multiplier (rounded to 2 decimals)
    assert row["confidence_adjusted_score"] == pytest.approx(
        round(float(row["composite_score"]) * float(row["confidence_multiplier"]), 2), abs=0.01
    )
    # Legacy: composite * (0.5 + 0.5 * 60/100) = composite * 0.8
    assert row["confidence_adjusted_score_legacy"] == pytest.approx(
        round(float(row["composite_score"]) * 0.8, 2), abs=0.01
    )
    # composite_score is unchanged (always available)
    assert row["composite_score"] >= 0.0


def test_confidence_adjusted_score_ineligible():
    """R4c: composite=80, dq=20 → ineligible, score NaN, legacy still computed."""
    cfg = _default_confidence_cfg()
    row = _score_single(composite=80, dq=20, cfg=cfg)
    assert row["eligible"] == False
    assert pd.isna(row["confidence_adjusted_score"])
    # Legacy: composite * (0.5 + 0.5 * 20/100) = composite * 0.6
    assert row["confidence_adjusted_score_legacy"] == pytest.approx(
        round(float(row["composite_score"]) * 0.6, 2), abs=0.01
    )
    # composite_score is unchanged — still available for transparency
    assert row["composite_score"] >= 0.0


def test_confidence_no_penalty_high_dq():
    """R4d: composite=90, dq=95 → no penalty, score=90.0, legacy=87.75."""
    cfg = _default_confidence_cfg()
    row = _score_single(composite=90, dq=95, cfg=cfg)
    assert row["eligible"] == True
    assert row["confidence_multiplier"] == 1.0
    assert row["confidence_adjusted_score"] == pytest.approx(
        float(row["composite_score"]), abs=0.01
    )
    # Legacy: composite * (0.5 + 0.5 * 95/100) = composite * 0.975
    assert row["confidence_adjusted_score_legacy"] == pytest.approx(
        round(float(row["composite_score"]) * 0.975, 2), abs=0.01
    )


def test_confidence_boundary_exact():
    """R4e: exact boundary values for eligibility and no-penalty."""
    cfg = _default_confidence_cfg()
    # dq=25.0 → ineligible (not strictly greater than 25)
    row = _score_single(composite=70, dq=25.0, cfg=cfg)
    assert row["eligible"] == False
    assert pd.isna(row["confidence_adjusted_score"])
    assert row["confidence_multiplier"] == 0.0

    # dq=25.0001 → eligible (just above threshold)
    row = _score_single(composite=70, dq=25.0001, cfg=cfg)
    assert row["eligible"] == True
    assert row["confidence_multiplier"] == pytest.approx(0.3, abs=0.01)

    # dq=80.0 → eligible, multiplier=1.0
    row = _score_single(composite=70, dq=80.0, cfg=cfg)
    assert row["eligible"] == True
    assert row["confidence_multiplier"] == 1.0

    # dq=79.9999 → eligible, multiplier≈0.9999
    row = _score_single(composite=70, dq=79.9999, cfg=cfg)
    assert row["eligible"] == True
    assert row["confidence_multiplier"] == pytest.approx(0.9999, abs=0.001)


def test_confidence_configurable():
    """R4f: override thresholds (elig=40, nopenalty=90, floor=0.2)."""
    cfg = ConfidenceConfig(
        model="piecewise_linear",
        eligibility_threshold=40,
        no_penalty_threshold=90,
        ramp_floor=0.2,
    )
    # dq=40 → ineligible (not strictly greater than 40)
    row = _score_single(composite=70, dq=40, cfg=cfg)
    assert row["eligible"] == False
    assert pd.isna(row["confidence_adjusted_score"])

    # dq=41 → eligible, multiplier ≈ 0.2 + 0.8*(41-40)/(90-40) = 0.216
    row = _score_single(composite=70, dq=41, cfg=cfg)
    assert row["eligible"] == True
    assert row["confidence_multiplier"] == pytest.approx(0.216, abs=0.001)

    # dq=90 → multiplier=1.0
    row = _score_single(composite=70, dq=90, cfg=cfg)
    assert row["eligible"] == True
    assert row["confidence_multiplier"] == 1.0


def test_confidence_dimensions_distinct():
    """R4g: the four confidence-related concepts are distinct and present."""
    cfg = _default_confidence_cfg()
    row = _score_single(composite=70, dq=50, cfg=cfg)
    # All four columns exist
    assert "data_quality_score" in row.index
    assert "confidence_adjusted_score" in row.index
    assert "eligible" in row.index
    assert "confidence_multiplier" in row.index
    # data_quality_score is 0-100
    assert 0.0 <= float(row["data_quality_score"]) <= 100.0
    # confidence_multiplier is 0.0-1.0
    assert 0.0 <= float(row["confidence_multiplier"]) <= 1.0
    # eligible is boolean
    assert isinstance(row["eligible"], (bool, np.bool_))
    # confidence_adjusted_score is finite (eligible) and in 0-100 range
    assert pd.notna(row["confidence_adjusted_score"])
    assert 0.0 <= float(row["confidence_adjusted_score"]) <= 100.0
    # The four values are distinct concepts
    assert row["data_quality_score"] == 50.0
    assert row["eligible"] == True
    assert row["confidence_multiplier"] == pytest.approx(0.618, abs=0.001)
    assert row["confidence_adjusted_score"] == pytest.approx(
        round(float(row["composite_score"]) * row["confidence_multiplier"], 2), abs=0.01
    )
