from __future__ import annotations

from enum import IntEnum
from typing import TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from ..config.models import BenchmarkReliabilityBandsConfig


class BenchmarkReliability(IntEnum):
    INVALID = 0   # n < invalid_max_n, or n missing (Unknown/missing group)
    LOW = 1       # invalid_max_n <= n < low_max_n
    MODERATE = 2  # low_max_n <= n < moderate_max_n
    GOOD = 3      # moderate_max_n <= n < good_max_n
    STRONG = 4    # n >= good_max_n


def classify_reliability(
    n: int | float | None,
    bands: BenchmarkReliabilityBandsConfig,
) -> BenchmarkReliability:
    """Map group population n to a reliability band. Missing -> INVALID."""
    if n is None or pd.isna(n):
        return BenchmarkReliability.INVALID
    n = int(n)
    if n < bands.invalid_max_n:
        return BenchmarkReliability.INVALID
    if n < bands.low_max_n:
        return BenchmarkReliability.LOW
    if n < bands.moderate_max_n:
        return BenchmarkReliability.MODERATE
    if n < bands.good_max_n:
        return BenchmarkReliability.GOOD
    return BenchmarkReliability.STRONG


def add_benchmark_reliability(
    df: pd.DataFrame,
    col: str,
    out_col: str,
    bands: BenchmarkReliabilityBandsConfig,
) -> None:
    """Attach a benchmark-reliability label column derived from `{col}_rank_n`.

    The source column must already exist (produced by score_universe's
    _add_group_rank). A missing source column is an implementation/schema
    failure and fails fast; missing row values (pd.NA/NaN) map to INVALID.
    """
    n_col = f"{col}_rank_n"
    if n_col not in df.columns:
        raise KeyError(f"Required benchmark population column missing: {n_col}")
    df[out_col] = df[n_col].apply(lambda v: classify_reliability(v, bands).name)
