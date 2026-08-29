from __future__ import annotations

import pandas as pd

from .benchmark import (
    LEVEL_INDUSTRY,
    LEVEL_PEER_GROUP,
    attach_benchmark_metadata,
)

KEY_METRICS = [
    "revenue_growth",
    "gross_margin",
    "operating_margin",
    "net_margin",
    "fcf",
    "fcf_margin",
    "roic",
    "roa",
    "roe",
    "debt_to_equity",
    "net_debt_to_ebitda",
    "share_dilution",
]


def _safe_numeric(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def add_peer_metrics(df: pd.DataFrame, key_metrics: list[str] | None = None) -> pd.DataFrame:
    df = df.copy()
    metrics = key_metrics or KEY_METRICS
    for metric in metrics:
        if metric not in df.columns:
            continue

        vals = _safe_numeric(df[metric])
        if vals.isna().all():
            continue

        df[metric] = vals

        for group_col, level in (("industry", LEVEL_INDUSTRY), ("peer_group", LEVEL_PEER_GROUP)):
            if group_col not in df.columns:
                continue

            # Do not treat "Unknown" as a real comparison group.
            mask = df[group_col].notna() & df[group_col].ne("Unknown")
            group = df[group_col].where(mask)

            # Sample size = number of non-NaN metric values in the group.
            sample_size = (
                df[metric]
                .where(mask)
                .groupby(group)
                .transform("count")
                .astype("Int64")
            )

            median = df[metric].groupby(group).transform("median")
            median_col = f"{metric}_{group_col}_median"
            df[median_col] = median
            df = attach_benchmark_metadata(df, median_col, level, df[group_col], sample_size)

            # Percentile within the group, 0-100; NaN stays NaN
            percentile_col = f"{metric}_{group_col}_percentile"
            df[percentile_col] = df[metric].groupby(group).rank(pct=True) * 100.0
            df = attach_benchmark_metadata(df, percentile_col, level, df[group_col], sample_size)

    return df
