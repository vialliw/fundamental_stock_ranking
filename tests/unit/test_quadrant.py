import pandas as pd

from stock_fundamental.ranking.quadrant import add_quadrant_columns


def _make(composite, momentum):
    return pd.DataFrame({"composite_score": [composite], "fundamental_momentum": [momentum]})


def test_quadrant_star():
    """Old STAR -> HIGH_QUALITY_IMPROVING (composite >= 60, momentum > 0)."""
    result = add_quadrant_columns(_make(80.0, 10.0))
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_IMPROVING"


def test_quadrant_watch():
    """Old WATCH -> HIGH_QUALITY_DETERIORATING (composite >= 60, momentum <= 0)."""
    result = add_quadrant_columns(_make(80.0, -5.0))
    assert result.iloc[0]["quadrant"] == "HIGH_QUALITY_DETERIORATING"


def test_quadrant_turnaround():
    """Old TURNAROUND -> LOW_QUALITY_IMPROVING (composite < 60, momentum > 0)."""
    result = add_quadrant_columns(_make(40.0, 5.0))
    assert result.iloc[0]["quadrant"] == "LOW_QUALITY_IMPROVING"


def test_quadrant_avoid():
    """Old AVOID -> LOW_QUALITY_DETERIORATING (composite < 60, momentum <= 0)."""
    result = add_quadrant_columns(_make(40.0, -5.0))
    assert result.iloc[0]["quadrant"] == "LOW_QUALITY_DETERIORATING"


def test_quadrant_missing_momentum():
    """NaN momentum -> INSUFFICIENT_HISTORY (was WATCH in old scheme)."""
    df = pd.DataFrame({"composite_score": [80.0], "fundamental_momentum": [None]})
    result = add_quadrant_columns(df)
    assert result.iloc[0]["quadrant"] == "INSUFFICIENT_HISTORY"


def test_quadrant_intensity():
    result = add_quadrant_columns(_make(90.0, 15.0))
    assert 0 <= result.iloc[0]["quadrant_intensity"] <= 100
