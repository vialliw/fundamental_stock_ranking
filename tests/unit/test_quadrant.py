import pandas as pd

from stock_fundamental.ranking.quadrant import add_quadrant_columns


def _make(composite, momentum):
    return pd.DataFrame({"composite_score": [composite], "fundamental_momentum": [momentum]})


def test_quadrant_star():
    result = add_quadrant_columns(_make(80.0, 10.0))
    assert result.iloc[0]["quadrant"] == "STAR"


def test_quadrant_watch():
    result = add_quadrant_columns(_make(80.0, -5.0))
    assert result.iloc[0]["quadrant"] == "WATCH"


def test_quadrant_turnaround():
    result = add_quadrant_columns(_make(40.0, 5.0))
    assert result.iloc[0]["quadrant"] == "TURNAROUND"


def test_quadrant_avoid():
    result = add_quadrant_columns(_make(40.0, -5.0))
    assert result.iloc[0]["quadrant"] == "AVOID"


def test_quadrant_missing_momentum():
    df = pd.DataFrame({"composite_score": [80.0], "fundamental_momentum": [None]})
    result = add_quadrant_columns(df)
    assert result.iloc[0]["quadrant"] == "WATCH"


def test_quadrant_intensity():
    result = add_quadrant_columns(_make(90.0, 15.0))
    assert 0 <= result.iloc[0]["quadrant_intensity"] <= 100
