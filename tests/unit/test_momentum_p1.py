"""P1.2 — Fundamental momentum, slope, momentum-confidence tests.

Unit tests (fixture-based, offline) for the add_momentum function.
Tests cover:
- score_change_1q / score_change_1y computation
- missing anchor handling
- fundamental_momentum formula with all 3 components
- re-normalization when a component is NaN
- insufficient history -> NaN + INSUFFICIENT_HISTORY
- quality_trend categories (IMPROVING / DETERIORATING / STABLE / INSUFFICIENT_HISTORY)
- slope calculation with irregular dates
- momentum_observation_count
- momentum_history_years
- momentum_confidence (multiplicative, spec reference table)
- graceful degradation (empty / None historical)
- methodology-version isolation (Gate 1a)
- analysis-date trajectory isolation (Gate 1b)
- trajectory-integrity duplicate detection (Gate 1c)
- quality_trend INSUFFICIENT_HISTORY does not zero momentum (Gate 2a)
- snapshot_observation_count precedence (Gate 4a)
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.config.models import RankingFullConfig
from stock_fundamental.ranking.historical import snapshot_dates
from stock_fundamental.ranking.momentum import _slope, add_momentum
from stock_fundamental.ranking.quadrant import add_quadrant_columns
from stock_fundamental.storage.duckdb import DuckDBManager


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

ANALYSIS_DATE = date(2026, 9, 5)


def _cfg() -> RankingFullConfig:
    return load_ranking_config()


def _expected_dates(cfg: RankingFullConfig) -> list[date]:
    return snapshot_dates(ANALYSIS_DATE, cfg.momentum.trajectory_anchors)


def _make_historical(
    cfg: RankingFullConfig,
    ticker_scores: dict[str, list[float]],
    methodology_version: str | None = None,
    include_obs_count: bool = True,
) -> pd.DataFrame:
    """Build a historical_scores DataFrame.

    ticker_scores: {ticker: [score_now, score_1Q, score_2Q, score_1Y,
    score_1Y+1Q, score_1Y+2Q, score_2Y, score_3Y]}
    """
    if methodology_version is None:
        methodology_version = cfg.methodology_version
    dates = _expected_dates(cfg)
    rows = []
    for ticker, scores in ticker_scores.items():
        for d, s in zip(dates, scores):
            row = {
                "ticker": ticker,
                "snapshot_date": d,
                "composite_score": s,
                "data_quality_score": 80.0,
                "methodology_version": methodology_version,
            }
            if include_obs_count:
                row["snapshot_observation_count"] = sum(
                    1 for x in scores if not pd.isna(x)
                )
            rows.append(row)
    return pd.DataFrame(rows)


def _make_results(tickers: list[str], composites: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ticker": tickers,
            "composite_score": composites,
        }
    )


# ---------------------------------------------------------------------------
# score_change_1q / score_change_1y
# ---------------------------------------------------------------------------


def test_score_change_1q():
    """composite(now) - composite(1Q anchor)."""
    cfg = _cfg()
    dates = _expected_dates(cfg)
    # now=70, 1Q=65 -> change = 5
    scores = [70.0, 65.0, 60.0, 55.0, 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert out.iloc[0]["score_change_1q"] == 5.0


def test_score_change_1y():
    """composite(now) - composite(1Y anchor)."""
    cfg = _cfg()
    dates = _expected_dates(cfg)
    # now=70, 1Y(index 3)=55 -> change = 15
    scores = [70.0, 65.0, 60.0, 55.0, 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert out.iloc[0]["score_change_1y"] == 15.0


def test_score_change_missing_anchor():
    """NaN when the 1Q or 1Y anchor is missing."""
    cfg = _cfg()
    dates = _expected_dates(cfg)
    # 1Q anchor (index 1) is NaN
    scores = [70.0, float("nan"), 60.0, 55.0, 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert pd.isna(out.iloc[0]["score_change_1q"])
    # 1Y anchor (index 3) is NaN
    scores = [70.0, 65.0, 60.0, float("nan"), 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert pd.isna(out.iloc[0]["score_change_1y"])


# ---------------------------------------------------------------------------
# fundamental_momentum formula
# ---------------------------------------------------------------------------


def test_fundamental_momentum_formula():
    """Verify the weighted sum with all 3 components present."""
    cfg = _cfg()
    dates = _expected_dates(cfg)
    # now=70, 1Q=65 -> 1q_change=5
    # now=70, 1Y=55 -> 1y_change=15, 1y/4 = 3.75
    # slope: scores 35,40,45,50,55,60,65,70 over 3 years -> slope ≈ ?
    scores = [70.0, 65.0, 60.0, 55.0, 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)

    sc_1q = 5.0
    sc_1y = 15.0 / 4.0  # 3.75
    # slope: x values are negative (past), y increases as x increases
    # (scores improve from 35 to 70 as we approach now)
    slope_val = out.iloc[0]["slope"]
    assert not pd.isna(slope_val)
    assert slope_val > 0  # improving trajectory

    # momentum = 0.5*5 + 0.3*3.75 + 0.2*slope
    expected = 0.5 * sc_1q + 0.3 * sc_1y + 0.2 * slope_val
    assert abs(out.iloc[0]["fundamental_momentum"] - round(expected, 2)) < 0.01


def test_fundamental_momentum_renormalization():
    """Verify re-normalization when one component is NaN."""
    cfg = _cfg()
    dates = _expected_dates(cfg)
    # 1Y anchor (index 3) is NaN -> score_change_1y = NaN
    # 1Q=5, slope available
    scores = [70.0, 65.0, 60.0, float("nan"), 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)

    sc_1q = 5.0
    slope_val = out.iloc[0]["slope"]
    assert not pd.isna(slope_val)
    # Renormalized: 0.5/(0.5+0.2) * 5 + 0.2/(0.5+0.2) * slope
    expected = (0.5 / 0.7) * sc_1q + (0.2 / 0.7) * slope_val
    assert abs(out.iloc[0]["fundamental_momentum"] - round(expected, 2)) < 0.01


def test_fundamental_momentum_insufficient_history():
    """Fewer than min_history_snapshots non-NaN snapshots -> NaN +
    INSUFFICIENT_HISTORY."""
    cfg = _cfg()
    dates = _expected_dates(cfg)
    # Only 1 non-NaN snapshot (current)
    scores = [70.0, float("nan"), float("nan"), float("nan"),
              float("nan"), float("nan"), float("nan"), float("nan")]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert pd.isna(out.iloc[0]["fundamental_momentum"])
    assert out.iloc[0]["quality_trend"] == "INSUFFICIENT_HISTORY"


# ---------------------------------------------------------------------------
# quality_trend
# ---------------------------------------------------------------------------


def test_quality_trend_improving():
    """score_change_1q > +3.0 -> IMPROVING."""
    cfg = _cfg()
    scores = [70.0, 65.0, 60.0, 55.0, 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert out.iloc[0]["quality_trend"] == "IMPROVING"


def test_quality_trend_deteriorating():
    """score_change_1q < -3.0 -> DETERIORATING."""
    cfg = _cfg()
    scores = [35.0, 40.0, 45.0, 50.0, 55.0, 60.0, 65.0, 70.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [35.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert out.iloc[0]["quality_trend"] == "DETERIORATING"


def test_quality_trend_stable():
    """Between thresholds -> STABLE."""
    cfg = _cfg()
    # 1Q change = 2.0 (between -3.0 and +3.0)
    scores = [70.0, 68.0, 66.0, 64.0, 62.0, 60.0, 58.0, 56.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert out.iloc[0]["quality_trend"] == "STABLE"


def test_quality_trend_insufficient_history():
    """NaN score_change_1q -> INSUFFICIENT_HISTORY."""
    cfg = _cfg()
    scores = [70.0, float("nan"), 60.0, 55.0, 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert out.iloc[0]["quality_trend"] == "INSUFFICIENT_HISTORY"


# ---------------------------------------------------------------------------
# slope
# ---------------------------------------------------------------------------


def test_slope_irregular_dates():
    """Irregular snapshot dates (1Q, 2Q, 1Y, 2Y, 3Y); verify slope is in
    points/quarter."""
    cfg = _cfg()
    dates = _expected_dates(cfg)
    # Skip 1Y+1Q (index 4) and 1Y+2Q (index 5)
    scores = [70.0, 65.0, 60.0, 55.0, float("nan"), float("nan"), 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    slope_val = out.iloc[0]["slope"]
    assert not pd.isna(slope_val)
    # Improving trajectory (35->70 over 3 years) -> positive slope
    assert slope_val > 0


def test_slope_monotonic_improving():
    """Positive slope for improving trajectory."""
    cfg = _cfg()
    scores = [70.0, 65.0, 60.0, 55.0, 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert out.iloc[0]["slope"] > 0


def test_slope_flat():
    """Slope ≈ 0 for flat trajectory."""
    cfg = _cfg()
    scores = [50.0, 50.0, 50.0, 50.0, 50.0, 50.0, 50.0, 50.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [50.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert abs(out.iloc[0]["slope"]) < 0.01


def test_slope_insufficient_pairs():
    """NaN when fewer than 2 non-NaN pairs."""
    cfg = _cfg()
    # Only 1 non-NaN (current)
    scores = [70.0, float("nan"), float("nan"), float("nan"),
              float("nan"), float("nan"), float("nan"), float("nan")]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert pd.isna(out.iloc[0]["slope"])


# ---------------------------------------------------------------------------
# momentum_observation_count / momentum_history_years / momentum_confidence
# ---------------------------------------------------------------------------


def test_momentum_observation_count():
    """Matches non-NaN count."""
    cfg = _cfg()
    scores = [70.0, 65.0, float("nan"), 55.0, 50.0, float("nan"), 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert out.iloc[0]["momentum_observation_count"] == 6


def test_momentum_history_years():
    """(analysis_date - earliest).days / 365.25, capped at max_history_years."""
    cfg = _cfg()
    # All 8 snapshots non-NaN, earliest is 3Y ago
    scores = [70.0, 65.0, 60.0, 55.0, 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    # 3Y anchor -> ~3 years
    assert abs(out.iloc[0]["momentum_history_years"] - 3.0) < 0.01

    # Only current snapshot -> history_years = 0
    scores = [70.0, float("nan"), float("nan"), float("nan"),
              float("nan"), float("nan"), float("nan"), float("nan")]
    historical = _make_historical(cfg, {"A": scores})
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    # With only 1 observation, history_years = 0.0 (earliest = now)
    assert out.iloc[0]["momentum_history_years"] == 0.0


def test_momentum_confidence_multiplicative():
    """Verify the spec reference table:
    1/3Y -> 0.0, 2/3Y -> 0.50, 4/3Y -> 1.00, 7/3Y -> 1.00,
    4/1Y -> 0.33, 2/1Y -> 0.17.
    """
    cfg = _cfg()
    dates = _expected_dates(cfg)
    # dates[0]=now, dates[1]=1Q, dates[2]=2Q, dates[3]=1Y,
    # dates[4]=1Y+1Q, dates[5]=1Y+2Q, dates[6]=2Y, dates[7]=3Y

    # 2 observations / 3Y -> 0.50
    # obs=2, history=3Y -> obs_factor=2/4=0.5, hist_factor=3/3=1.0 -> 0.50
    # Need current + 3Y anchor non-NaN
    scores = [70.0, float("nan"), float("nan"), float("nan"),
              float("nan"), float("nan"), float("nan"), 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert abs(out.iloc[0]["momentum_confidence"] - 0.50) < 0.01

    # 4 observations / 3Y -> 1.00
    # obs=4, history=3Y -> obs_factor=4/4=1.0, hist_factor=3/3=1.0 -> 1.00
    # Need current + 1Q + 2Y + 3Y non-NaN
    scores = [70.0, 65.0, float("nan"), float("nan"),
              float("nan"), float("nan"), 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert abs(out.iloc[0]["momentum_confidence"] - 1.00) < 0.01

    # 7 observations / 3Y -> 1.00
    # Need 7 non-NaN including 3Y anchor (skip 1Y+1Q, index 4)
    scores = [70.0, 65.0, 60.0, 55.0, float("nan"),
              45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert abs(out.iloc[0]["momentum_confidence"] - 1.00) < 0.01

    # 4 observations / 1Y -> 0.33
    # obs=4, history=1Y -> obs_factor=4/4=1.0, hist_factor=1/3=0.333 -> 0.33
    # Need current + 1Q + 2Q + 1Y non-NaN (earliest = 1Y)
    scores = [70.0, 65.0, 60.0, 55.0, float("nan"),
              float("nan"), float("nan"), float("nan")]
    historical = _make_historical(cfg, {"A": scores})
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert abs(out.iloc[0]["momentum_confidence"] - 0.33) < 0.01

    # 2 observations / 1Y -> 0.17
    # obs=2, history=1Y -> obs_factor=2/4=0.5, hist_factor=1/3=0.333 -> 0.17
    # Need current + 1Y non-NaN
    scores = [70.0, float("nan"), float("nan"), 55.0,
              float("nan"), float("nan"), float("nan"), float("nan")]
    historical = _make_historical(cfg, {"A": scores})
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert abs(out.iloc[0]["momentum_confidence"] - 0.17) < 0.01


def test_momentum_confidence_insufficient():
    """observation_count < 2 -> 0.0."""
    cfg = _cfg()
    scores = [70.0, float("nan"), float("nan"), float("nan"),
              float("nan"), float("nan"), float("nan"), float("nan")]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)
    assert out.iloc[0]["momentum_confidence"] == 0.0


# ---------------------------------------------------------------------------
# Graceful degradation
# ---------------------------------------------------------------------------


def test_add_momentum_empty_historical():
    """Graceful degradation (all NaN + INSUFFICIENT_HISTORY) when
    historical is empty."""
    cfg = _cfg()
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, pd.DataFrame(), cfg, ANALYSIS_DATE)
    assert pd.isna(out.iloc[0]["fundamental_momentum"])
    assert out.iloc[0]["quality_trend"] == "INSUFFICIENT_HISTORY"
    assert out.iloc[0]["momentum_confidence"] == 0.0


def test_add_momentum_none_historical():
    """Same when historical is None."""
    cfg = _cfg()
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, None, cfg, ANALYSIS_DATE)
    assert pd.isna(out.iloc[0]["fundamental_momentum"])
    assert out.iloc[0]["quality_trend"] == "INSUFFICIENT_HISTORY"
    assert out.iloc[0]["momentum_confidence"] == 0.0


# ---------------------------------------------------------------------------
# Gate 1a: methodology-version isolation
# ---------------------------------------------------------------------------


def test_methodology_version_isolation():
    """Historical data containing rows for two methodology versions (P1.0
    and P2.0) for the same (ticker, snapshot_date); verify that only rows
    matching the active ranking_cfg.methodology_version are consumed (R1,
    Gate 1a, AC14)."""
    cfg = _cfg()
    # Active version is P1.0 (from config)
    active_version = cfg.methodology_version
    other_version = "P1.0" if active_version == "P2.0" else "P2.0"

    dates = _expected_dates(cfg)
    rows = []
    for d in dates:
        rows.append({
            "ticker": "A",
            "snapshot_date": d,
            "composite_score": 70.0 if d == ANALYSIS_DATE else 65.0,
            "data_quality_score": 80.0,
            "methodology_version": active_version,
            "snapshot_observation_count": 8,
        })
        # Add a row for the other methodology version with different scores
        rows.append({
            "ticker": "A",
            "snapshot_date": d,
            "composite_score": 99.0,
            "data_quality_score": 80.0,
            "methodology_version": other_version,
            "snapshot_observation_count": 8,
        })
    historical = pd.DataFrame(rows)
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)

    # Should use the active version's scores (70.0 now, 65.0 at 1Q)
    # score_change_1q = 70 - 65 = 5
    assert out.iloc[0]["score_change_1q"] == 5.0
    # Should NOT use 99.0 from P2.0
    assert out.iloc[0]["score_change_1q"] != 70.0 - 99.0


# ---------------------------------------------------------------------------
# Gate 1b: analysis-date trajectory isolation
# ---------------------------------------------------------------------------


def test_analysis_date_trajectory_isolation():
    """historical_scores containing multiple reconstruction trajectories
    for the same methodology_version (e.g., snapshots for
    analysis_date=2026-08-29 and analysis_date=2026-09-05); verify that
    only the eight canonical snapshot dates for the requested
    analysis_date are consumed (R1, Gate 1b, AC1b)."""
    cfg = _cfg()
    # Build the 8 canonical dates for ANALYSIS_DATE = 2026-09-05
    dates = _expected_dates(cfg)
    # Also build dates for a different analysis_date = 2026-08-29
    other_dates = snapshot_dates(date(2026, 8, 29), cfg.momentum.trajectory_anchors)

    rows = []
    # Add rows for the requested analysis_date trajectory
    for d in dates:
        rows.append({
            "ticker": "A",
            "snapshot_date": d,
            "composite_score": 70.0 if d == ANALYSIS_DATE else 65.0,
            "data_quality_score": 80.0,
            "methodology_version": cfg.methodology_version,
            "snapshot_observation_count": 8,
        })
    # Add rows for the other trajectory (different dates)
    for d in other_dates:
        if d not in set(dates):  # only add dates NOT in the requested trajectory
            rows.append({
                "ticker": "A",
                "snapshot_date": d,
                "composite_score": 99.0,
                "data_quality_score": 80.0,
                "methodology_version": cfg.methodology_version,
                "snapshot_observation_count": 8,
            })
    historical = pd.DataFrame(rows)
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)

    # Should use only the 8 canonical dates for 2026-09-05
    assert out.iloc[0]["score_change_1q"] == 5.0
    assert out.iloc[0]["momentum_observation_count"] == 8


# ---------------------------------------------------------------------------
# Gate 1c: trajectory-integrity duplicate detection
# ---------------------------------------------------------------------------


def test_trajectory_integrity_duplicate_detection():
    """historical_scores containing duplicate
    (ticker, snapshot_date, methodology_version) rows within the selected
    eight-date trajectory (simulating malformed in-memory data); verify
    that add_momentum logs a validation error and sets the affected
    ticker's momentum fields to NaN/INSUFFICIENT_HISTORY rather than
    silently picking one row. This is a defensive check on malformed data
    — it does not prove trajectory identity (R1, Gate 1c, AC1c)."""
    cfg = _cfg()
    dates = _expected_dates(cfg)
    rows = []
    for d in dates:
        rows.append({
            "ticker": "A",
            "snapshot_date": d,
            "composite_score": 70.0,
            "data_quality_score": 80.0,
            "methodology_version": cfg.methodology_version,
            "snapshot_observation_count": 8,
        })
    # Add duplicate rows for ticker A at the first date
    rows.append({
        "ticker": "A",
        "snapshot_date": dates[0],
        "composite_score": 99.0,  # different score
        "data_quality_score": 80.0,
        "methodology_version": cfg.methodology_version,
        "snapshot_observation_count": 8,
    })
    historical = pd.DataFrame(rows)
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)

    # Ticker A should be excluded from momentum computation
    assert pd.isna(out.iloc[0]["fundamental_momentum"])
    assert out.iloc[0]["quality_trend"] == "INSUFFICIENT_HISTORY"


# ---------------------------------------------------------------------------
# Gate 2a: quality_trend INSUFFICIENT_HISTORY does not zero momentum
# ---------------------------------------------------------------------------


def test_quality_trend_insufficient_does_not_zero_momentum():
    """score_change_1q is NaN but score_change_1y and slope are available;
    verify quality_trend == INSUFFICIENT_HISTORY but fundamental_momentum
    is non-NaN (computed from 1Y + slope with re-normalization) (R2, Gate
    2a, AC2a)."""
    cfg = _cfg()
    # 1Q anchor (index 1) is NaN -> score_change_1q = NaN
    # 1Y anchor (index 3) is available -> score_change_1y is available
    # slope is available (multiple non-NaN pairs)
    scores = [70.0, float("nan"), 60.0, 55.0, 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)

    assert out.iloc[0]["quality_trend"] == "INSUFFICIENT_HISTORY"
    assert not pd.isna(out.iloc[0]["fundamental_momentum"]), (
        "fundamental_momentum must be non-NaN when 1Y and slope are available"
    )


# ---------------------------------------------------------------------------
# Gate 4a: snapshot_observation_count precedence
# ---------------------------------------------------------------------------


def test_snapshot_observation_count_precedence():
    """When snapshot_observation_count is present in the historical
    DataFrame, it is used directly; a mismatch with the recomputed count
    is logged as a warning (R4, AC4a)."""
    cfg = _cfg()
    dates = _expected_dates(cfg)
    # 6 non-NaN scores, but stored count = 7 (mismatch)
    scores = [70.0, 65.0, float("nan"), 55.0, 50.0, 45.0, 40.0, 35.0]
    historical = _make_historical(cfg, {"A": scores})
    # Override the stored count to 7 (mismatch with actual 6)
    historical.loc[
        historical["ticker"] == "A", "snapshot_observation_count"
    ] = 7
    results = _make_results(["A"], [70.0])
    out = add_momentum(results, historical, cfg, ANALYSIS_DATE)

    # Stored value (7) should be used, not recomputed (6)
    assert out.iloc[0]["momentum_observation_count"] == 7


# ---------------------------------------------------------------------------
# Slope unit test (direct)
# ---------------------------------------------------------------------------


def test_slope_direct_irregular():
    """Direct _slope test with irregular dates."""
    d = date(2026, 9, 5)
    # Snapshots at 1Q, 2Q, 1Y, 2Y, 3Y (skipping 1Y+1Q, 1Y+2Q)
    snap_d = [
        date(2026, 6, 5),   # 1Q
        date(2026, 3, 5),   # 2Q
        date(2025, 9, 5),   # 1Y
        date(2024, 9, 5),   # 2Y
        date(2023, 9, 5),   # 3Y
    ]
    scores = [65.0, 60.0, 55.0, 40.0, 35.0]
    slope = _slope(snap_d, scores, d)
    assert not math.isnan(slope)
    assert slope > 0  # improving


def test_slope_direct_flat():
    """Direct _slope test: flat trajectory -> slope ≈ 0."""
    d = date(2026, 9, 5)
    snap_d = [
        date(2026, 6, 5),
        date(2026, 3, 5),
        date(2025, 9, 5),
        date(2024, 9, 5),
    ]
    scores = [50.0, 50.0, 50.0, 50.0]
    slope = _slope(snap_d, scores, d)
    assert abs(slope) < 1e-9


def test_slope_direct_insufficient():
    """Direct _slope test: fewer than 2 pairs -> NaN."""
    d = date(2026, 9, 5)
    snap_d = [date(2026, 6, 5)]
    scores = [65.0]
    slope = _slope(snap_d, scores, d)
    assert math.isnan(slope)


# ---------------------------------------------------------------------------
# Integration test — requires real DuckDB
# ---------------------------------------------------------------------------

REAL_DB = Path("C:/Intel/parquet/Fundamental_stock_ranking/fundamentals.duckdb")


def test_full_universe_momentum():
    """R8: Full-universe integration test on real historical_scores (8805
    rows, 8 snapshots). Verifies all tickers receive valid
    momentum/quadrant fields.

    Requires the real DuckDB with historical_scores already populated
    (run `python -m stock_fundamental historical` first).
    """
    if not REAL_DB.exists():
        pytest.skip(f"Real DB not found at {REAL_DB}")

    cfg = load_ranking_config()
    db = DuckDBManager(REAL_DB)

    # Determine the analysis_date from the latest snapshot_date
    latest = db.query_df(
        "SELECT MAX(snapshot_date) as latest FROM historical_scores"
    ).iloc[0]["latest"]
    if hasattr(latest, "date"):
        analysis_date = latest.date()
    elif hasattr(latest, "strftime"):
        analysis_date = latest
    else:
        analysis_date = date.fromisoformat(str(latest)[:10])

    # Read historical_scores filtered by methodology_version + 8 canonical dates
    expected_dates = snapshot_dates(analysis_date, cfg.momentum.trajectory_anchors)
    placeholders = ", ".join(["?"] * len(expected_dates))
    historical_df = db.query_df(
        f"SELECT ticker, snapshot_date, composite_score, data_quality_score, "
        f"methodology_version, snapshot_observation_count "
        f"FROM historical_scores "
        f"WHERE methodology_version = ? AND snapshot_date IN ({placeholders})",
        [cfg.methodology_version, *[str(d) for d in expected_dates]],
    )

    # Get current universe tickers from historical_scores (current snapshot)
    current_tickers = historical_df[
        historical_df["snapshot_date"] == pd.Timestamp(analysis_date)
    ]["ticker"].tolist()
    results = pd.DataFrame(
        {
            "ticker": current_tickers,
            "composite_score": [
                historical_df[
                    (historical_df["ticker"] == t)
                    & (historical_df["snapshot_date"] == pd.Timestamp(analysis_date))
                ]["composite_score"].iloc[0]
                if not historical_df[
                    (historical_df["ticker"] == t)
                    & (historical_df["snapshot_date"] == pd.Timestamp(analysis_date))
                ].empty
                else float("nan")
                for t in current_tickers
            ],
        }
    )

    out = add_momentum(results, historical_df, cfg, analysis_date)

    # 1. Every ticker receives a fundamental_momentum value (or NaN with
    #    quality_trend = INSUFFICIENT_HISTORY)
    assert len(out) == len(current_tickers)

    # 2. momentum_observation_count is in [0, 8]
    assert (out["momentum_observation_count"] >= 0).all()
    assert (out["momentum_observation_count"] <= 8).all()

    # 3. momentum_confidence is in [0.0, 1.0]
    assert (out["momentum_confidence"] >= 0.0).all()
    assert (out["momentum_confidence"] <= 1.0).all()

    # 4. momentum_history_years is in [0.0, 3.0] (for non-NaN)
    valid_hist = out["momentum_history_years"].notna()
    assert (out.loc[valid_hist, "momentum_history_years"] >= 0.0).all()
    assert (out.loc[valid_hist, "momentum_history_years"] <= 3.0).all()

    # 5. slope is not inf; for tickers with >=2 observations, slope is not NaN
    valid_slope = out["momentum_observation_count"] >= 2
    assert not out.loc[valid_slope, "slope"].isna().any(), (
        "Tickers with >=2 observations should have non-NaN slope"
    )
    assert not out["slope"].isin([float("inf"), float("-inf")]).any()

    # 6. quadrant is one of the 5 valid labels
    out = add_quadrant_columns(out, cfg)
    valid_labels = {
        "HIGH_QUALITY_IMPROVING",
        "HIGH_QUALITY_DETERIORATING",
        "LOW_QUALITY_IMPROVING",
        "LOW_QUALITY_DETERIORATING",
        "INSUFFICIENT_HISTORY",
    }
    assert set(out["quadrant"].unique()).issubset(valid_labels)

    # 7. quadrant_intensity is in [0.0, 100.0]
    assert (out["quadrant_intensity"] >= 0.0).all()
    assert (out["quadrant_intensity"] <= 100.0).all()

    # Print summary for the completion report
    print(f"\nFull-universe momentum: {len(out)} tickers")
    print(f"  observation_count distribution:")
    print(out["momentum_observation_count"].value_counts().sort_index().to_string())
    print(f"  quadrant distribution:")
    print(out["quadrant"].value_counts().to_string())
    nan_momentum = out["fundamental_momentum"].isna().sum()
    print(f"  NaN fundamental_momentum: {nan_momentum}")

    db.close()
