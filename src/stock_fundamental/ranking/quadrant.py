from __future__ import annotations

import pandas as pd

from ..config.models import RankingFullConfig

_QUADRANT_LABELS = {
    (True, True): "HIGH_QUALITY_IMPROVING",
    (True, False): "HIGH_QUALITY_DETERIORATING",
    (False, True): "LOW_QUALITY_IMPROVING",
    (False, False): "LOW_QUALITY_DETERIORATING",
}

_DEFAULT_QUALITY_THRESHOLD = 60.0
_THRESHOLD_MOMENTUM = 0.0


def _is_high_quality(row: pd.Series, threshold: float) -> bool:
    score = row.get("composite_score")
    if pd.isna(score):
        return False
    return float(score) >= threshold


def _is_improving(row: pd.Series) -> bool:
    momentum = row.get("fundamental_momentum")
    if pd.isna(momentum):
        return False
    return float(momentum) > _THRESHOLD_MOMENTUM


def _quadrant(row: pd.Series, threshold: float, min_history_snapshots: int) -> str:
    momentum = row.get("fundamental_momentum")
    obs_count = row.get("momentum_observation_count")
    if pd.isna(momentum):
        return "INSUFFICIENT_HISTORY"
    if not pd.isna(obs_count) and int(obs_count) < min_history_snapshots:
        return "INSUFFICIENT_HISTORY"
    quality = _is_high_quality(row, threshold)
    improving = _is_improving(row)
    return _QUADRANT_LABELS[(quality, improving)]


def _quadrant_intensity(row: pd.Series, threshold: float) -> float:
    """Return a 0-100 score for how strongly the quadrant is expressed.

    Formula: ``quality_dev * 0.5 + momentum_dev * 0.5``, capped at 100.
    """
    quality = row.get("composite_score")
    momentum = row.get("fundamental_momentum")
    if pd.isna(quality) or pd.isna(momentum):
        return 0.0

    quality_dev = abs(float(quality) - threshold)
    momentum_dev = abs(float(momentum) - _THRESHOLD_MOMENTUM)
    return round(min(100.0, quality_dev * 0.5 + momentum_dev * 0.5), 2)


def add_quadrant_columns(
    df: pd.DataFrame,
    ranking_cfg: RankingFullConfig | None = None,
) -> pd.DataFrame:
    df = df.copy()

    if ranking_cfg is not None:
        threshold = ranking_cfg.momentum.quadrant_quality_threshold
        min_history_snapshots = ranking_cfg.momentum.min_history_snapshots
    else:
        threshold = _DEFAULT_QUALITY_THRESHOLD
        min_history_snapshots = 2

    df["quadrant"] = df.apply(
        lambda row: _quadrant(row, threshold, min_history_snapshots), axis=1
    )
    df["quadrant_intensity"] = df.apply(
        lambda row: _quadrant_intensity(row, threshold), axis=1
    )
    return df
