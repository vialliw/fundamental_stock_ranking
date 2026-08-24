from __future__ import annotations

import pandas as pd


_QUADRANT_LABELS = {
    (True, True): "STAR",
    (True, False): "WATCH",
    (False, True): "TURNAROUND",
    (False, False): "AVOID",
}

_THRESHOLD_QUALITY = 60.0
_THRESHOLD_MOMENTUM = 0.0


def _is_high_quality(row: pd.Series) -> bool:
    score = row.get("composite_score")
    if pd.isna(score):
        return False
    return float(score) >= _THRESHOLD_QUALITY


def _is_improving(row: pd.Series) -> bool:
    momentum = row.get("fundamental_momentum")
    if pd.isna(momentum):
        return False
    return float(momentum) >= _THRESHOLD_MOMENTUM


def _quadrant(row: pd.Series) -> str:
    quality = _is_high_quality(row)
    improving = _is_improving(row)
    return _QUADRANT_LABELS[(quality, improving)]


def _quadrant_intensity(row: pd.Series) -> float:
    """Return a 0-100 score for how strongly the quadrant is expressed."""
    quality = row.get("composite_score")
    momentum = row.get("fundamental_momentum")
    if pd.isna(quality) or pd.isna(momentum):
        return 0.0

    quality_dev = max(0.0, abs(float(quality) - _THRESHOLD_QUALITY))
    momentum_dev = max(0.0, abs(float(momentum) - _THRESHOLD_MOMENTUM))
    return round(min(100.0, quality_dev * 0.8 + momentum_dev * 1.2), 2)


def add_quadrant_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["quadrant"] = df.apply(_quadrant, axis=1)
    df["quadrant_intensity"] = df.apply(_quadrant_intensity, axis=1)
    return df
