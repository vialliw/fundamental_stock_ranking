from datetime import date

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.config.models import (
    BenchmarkReliabilityBandsConfig,
    BenchmarkReliabilityConfig,
)
from stock_fundamental.ranking.reliability import (
    BenchmarkReliability,
    add_benchmark_reliability,
    classify_reliability,
)
from stock_fundamental.ranking.scorer import score_universe


@pytest.fixture()
def bands() -> BenchmarkReliabilityBandsConfig:
    return BenchmarkReliabilityBandsConfig()


# R5a — band boundaries
@pytest.mark.parametrize(
    "n,expected",
    [
        (0, BenchmarkReliability.INVALID),
        (1, BenchmarkReliability.INVALID),
        (2, BenchmarkReliability.LOW),
        (4, BenchmarkReliability.LOW),
        (5, BenchmarkReliability.MODERATE),
        (9, BenchmarkReliability.MODERATE),
        (10, BenchmarkReliability.GOOD),
        (19, BenchmarkReliability.GOOD),
        (20, BenchmarkReliability.STRONG),
        (100, BenchmarkReliability.STRONG),
    ],
)
def test_classify_reliability_bands(n, expected, bands):
    assert classify_reliability(n, bands) is expected


# R5b — all missing-value forms map to INVALID without raising
@pytest.mark.parametrize("n", [None, float("nan"), np.nan, pd.NA])
def test_classify_reliability_missing(n, bands):
    assert classify_reliability(n, bands) is BenchmarkReliability.INVALID


# R5c — IntEnum ordinal ordering, not lexical string ordering
def test_reliability_ordinal():
    assert BenchmarkReliability.INVALID < BenchmarkReliability.LOW
    assert BenchmarkReliability.LOW < BenchmarkReliability.MODERATE
    assert BenchmarkReliability.MODERATE < BenchmarkReliability.GOOD
    assert BenchmarkReliability.GOOD < BenchmarkReliability.STRONG
    # "LOW" < "INVALID" lexically, but ordinally LOW > INVALID
    assert BenchmarkReliability.LOW > BenchmarkReliability.INVALID


# R5d — config validation
def test_reliability_config_validation_valid():
    cfg = BenchmarkReliabilityConfig()
    assert cfg.bands.invalid_max_n == 2
    assert cfg.min_reliability_for_best_in_class == "MODERATE"


def test_reliability_config_validation_invalid_partition():
    with pytest.raises(ValidationError):
        BenchmarkReliabilityBandsConfig(low_max_n=10, moderate_max_n=5)


def test_reliability_config_validation_invalid_min_reliability():
    with pytest.raises(ValidationError):
        BenchmarkReliabilityConfig(min_reliability_for_best_in_class="MODERTE")


# R5e — columns populated in score_universe with expected bands
def _fixture_with_groups() -> pd.DataFrame:
    """25 sector tickers (STRONG), 8 industry (MODERATE), 3 peer (LOW),
    1 Unknown peer_group (INVALID)."""
    rows = []
    # 25 tickers sharing sector "Tech"; among them 8 share industry "Software",
    # of which 3 share peer_group "AppSW"; plus 1 ticker with Unknown peer_group.
    for i in range(25):
        rows.append(
            {
                "cik": str(i),
                "ticker": f"T{i:02d}",
                "company_name": f"Co {i}",
                "revenue_growth": 0.10 + i * 0.005,
                "gross_margin": 0.30 + i * 0.005,
                "data_quality_score": 80.0,
                "sector": "Tech",
                "industry": "Software" if i < 8 else f"Ind{i}",
                "peer_group": "AppSW" if i < 3 else ("Unknown" if i == 3 else f"PG{i}"),
                "latest_filing_date": date(2025, 10, 31),
                "latest_fiscal_period": "FY2025",
            }
        )
    return pd.DataFrame(rows)


def test_reliability_columns_in_score_universe():
    df = _fixture_with_groups()
    cfg = load_ranking_config()
    results = score_universe(df, cfg, date(2026, 1, 1))

    for col in [
        "sector_benchmark_reliability",
        "industry_benchmark_reliability",
        "peer_benchmark_reliability",
    ]:
        assert col in results.columns

    # sector: 25 tickers -> STRONG for all
    assert (results["sector_benchmark_reliability"] == "STRONG").all()

    # industry "Software" has 8 tickers -> MODERATE; other industries n=1 -> INVALID
    sw = results[results["industry"] == "Software"]
    assert len(sw) == 8
    assert (sw["industry_benchmark_reliability"] == "MODERATE").all()
    others = results[results["industry"] != "Software"]
    assert (others["industry_benchmark_reliability"] == "INVALID").all()

    # peer_group "AppSW" has 3 -> LOW; Unknown peer -> INVALID
    pg = results[results["peer_group"] == "AppSW"]
    assert len(pg) == 3
    assert (pg["peer_benchmark_reliability"] == "LOW").all()
    unk = results[results["peer_group"] == "Unknown"]
    assert len(unk) == 1
    assert unk.iloc[0]["peer_benchmark_reliability"] == "INVALID"


# R5f — reliability attachment does not mutate pre-existing scoring columns
def test_reliability_does_not_change_scoring():
    df = _fixture_with_groups()
    cfg = load_ranking_config()
    bands_cfg = cfg.benchmark_reliability.bands

    # Build a frame that already has the group-rank columns (as produced by
    # _add_group_rank), snapshot them, then attach reliability.
    ranked = score_universe(df, cfg, date(2026, 1, 1))
    pre_cols = [c for c in ranked.columns if not c.endswith("_benchmark_reliability")]
    before = ranked[pre_cols].copy()

    for col, out in (
        ("sector", "sector_benchmark_reliability"),
        ("industry", "industry_benchmark_reliability"),
        ("peer_group", "peer_benchmark_reliability"),
    ):
        ranked2 = ranked.drop(columns=[c for c in ranked.columns if c.endswith("_benchmark_reliability")])
        add_benchmark_reliability(ranked2, col, out, bands_cfg)
        # pre-existing columns unchanged
        pd.testing.assert_frame_equal(ranked2[pre_cols], before)


# R5g — persisted values are enum names (strings)
def test_reliability_persists_as_name():
    df = _fixture_with_groups()
    cfg = load_ranking_config()
    results = score_universe(df, cfg, date(2026, 1, 1))
    valid = {"INVALID", "LOW", "MODERATE", "GOOD", "STRONG"}
    for col in [
        "sector_benchmark_reliability",
        "industry_benchmark_reliability",
        "peer_benchmark_reliability",
    ]:
        assert pd.api.types.is_string_dtype(results[col])
        assert set(results[col].unique()) <= valid


# R5h — modules import cleanly (no circular dependency)
def test_reliability_config_modules_import_cleanly():
    from stock_fundamental.config.models import BenchmarkReliabilityConfig  # noqa: F401
    from stock_fundamental.ranking.reliability import BenchmarkReliability  # noqa: F401


# R5i — missing required *_rank_n source column fails fast
def test_missing_rank_n_column_fails_fast(bands):
    df = pd.DataFrame({"ticker": ["ABC"]})
    with pytest.raises(KeyError, match="peer_group_rank_n"):
        add_benchmark_reliability(
            df, "peer_group", "peer_benchmark_reliability", bands
        )
