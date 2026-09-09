"""P1.2 — Quadrant classification tests (new 5-label scheme).

Tests the new HIGH_QUALITY_IMPROVING / HIGH_QUALITY_DETERIORATING /
LOW_QUALITY_IMPROVING / LOW_QUALITY_DETERIORATING / INSUFFICIENT_HISTORY
labels, configurable quality threshold, momentum-zero boundary,
confidence/quadrant independence (Gate 6), and insufficient-history
trigger logic (Gate 5a).
"""

from __future__ import annotations

import math

import pandas as pd

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.config.models import MomentumConfig, RankingFullConfig
from stock_fundamental.ranking.quadrant import add_quadrant_columns


def _make_row(
    composite: float,
    momentum: float,
    obs_count: int = 8,
    confidence: float = 1.0,
) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "composite_score": [composite],
            "fundamental_momentum": [momentum],
            "momentum_observation_count": [obs_count],
            "momentum_confidence": [confidence],
        }
    )


def test_quadrant_high_quality_improving():
    """composite >= 60, momentum > 0 -> HIGH_QUALITY_IMPROVING."""
    result = add_quadrant_columns(_make_row(75.0, 8.0))
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_IMPROVING"


def test_quadrant_high_quality_deteriorating():
    """composite >= 60, momentum <= 0 -> HIGH_QUALITY_DETERIORATING."""
    result = add_quadrant_columns(_make_row(75.0, -2.0))
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_DETERIORATING"


def test_quadrant_low_quality_improving():
    """composite < 60, momentum > 0 -> LOW_QUALITY_IMPROVING."""
    result = add_quadrant_columns(_make_row(45.0, 5.0))
    assert result.iloc[0]["quadrant"] == "LOW_QUALITY_IMPROVING"


def test_quadrant_low_quality_deteriorating():
    """composite < 60, momentum <= 0 -> LOW_QUALITY_DETERIORATING."""
    result = add_quadrant_columns(_make_row(45.0, -3.0))
    assert result.iloc[0]["quadrant"] == "LOW_QUALITY_DETERIORATING"


def test_quadrant_insufficient_history():
    """NaN momentum -> INSUFFICIENT_HISTORY, intensity = 0."""
    df = pd.DataFrame(
        {"composite_score": [80.0], "fundamental_momentum": [None],
         "momentum_observation_count": [0]}
    )
    result = add_quadrant_columns(df)
    assert result.iloc[0]["quadrant"] == "INSUFFICIENT_HISTORY"
    assert result.iloc[0]["quadrant_intensity"] == 0.0


def test_quadrant_intensity_formula():
    """Verify quality_dev * 0.5 + momentum_dev * 0.5, capped at 100."""
    # composite=80, threshold=60 -> quality_dev=20
    # momentum=10, threshold=0 -> momentum_dev=10
    # intensity = 20*0.5 + 10*0.5 = 15.0
    result = add_quadrant_columns(_make_row(80.0, 10.0))
    assert abs(result.iloc[0]["quadrant_intensity"] - 15.0) < 1e-9

    # Cap at 100: composite=200, momentum=200 -> 200*0.5 + 200*0.5 = 200 -> capped 100
    result = add_quadrant_columns(_make_row(200.0, 200.0))
    assert result.iloc[0]["quadrant_intensity"] == 100.0


def test_quadrant_configurable_threshold():
    """Verify a non-default quadrant_quality_threshold (e.g., 50.0)."""
    cfg = load_ranking_config()
    cfg = cfg.model_copy(
        update={"momentum": cfg.momentum.model_copy(update={"quadrant_quality_threshold": 50.0})}
    )
    # composite=55 >= 50 -> high quality
    result = add_quadrant_columns(_make_row(55.0, 5.0), cfg)
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_IMPROVING"

    # composite=45 < 50 -> low quality
    result = add_quadrant_columns(_make_row(45.0, 5.0), cfg)
    assert result.iloc[0]["quadrant"] == "LOW_QUALITY_IMPROVING"


def test_quadrant_momentum_zero_is_deteriorating():
    """momentum = 0 -> DETERIORATING (not IMPROVING)."""
    result = add_quadrant_columns(_make_row(75.0, 0.0))
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_DETERIORATING"


def test_quadrant_low_confidence_strong_momentum():
    """Low momentum_confidence + strong positive momentum -> still
    HIGH_QUALITY_IMPROVING (R6 independence)."""
    result = add_quadrant_columns(_make_row(75.0, 8.0, obs_count=8, confidence=0.2))
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_IMPROVING"
    assert result.iloc[0]["momentum_confidence"] == 0.2


def test_quadrant_momentum_floating_point_around_zero():
    """Verify +0.001 -> IMPROVING, 0.000 -> DETERIORATING, -0.001 ->
    DETERIORATING (R5, AC15)."""
    # +0.001 -> IMPROVING
    result = add_quadrant_columns(_make_row(75.0, 0.001))
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_IMPROVING"

    # 0.000 -> DETERIORATING
    result = add_quadrant_columns(_make_row(75.0, 0.0))
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_DETERIORATING"

    # -0.001 -> DETERIORATING
    result = add_quadrant_columns(_make_row(75.0, -0.001))
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_DETERIORATING"


def test_quadrant_insufficient_history_from_signal_not_confidence():
    """Verify that momentum_confidence = 0.2 with valid non-NaN
    fundamental_momentum and sufficient observations does NOT produce
    INSUFFICIENT_HISTORY; only fundamental_momentum is NaN or
    observation_count < min_history_snapshots triggers it (R5, Gate 5a,
    AC5a)."""
    cfg = load_ranking_config()
    # min_history_snapshots defaults to 2; obs_count=8 >= 2, momentum=+8
    result = add_quadrant_columns(
        _make_row(75.0, 8.0, obs_count=8, confidence=0.2), cfg
    )
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_IMPROVING"
    assert result.iloc[0]["momentum_confidence"] == 0.2

    # Now with obs_count=1 < min_history_snapshots=2 -> INSUFFICIENT_HISTORY
    result = add_quadrant_columns(
        _make_row(75.0, 8.0, obs_count=1, confidence=0.2), cfg
    )
    assert result.iloc[0]["quadrant"] == "INSUFFICIENT_HISTORY"
