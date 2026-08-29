from __future__ import annotations

import pandas as pd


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

        for group_col in ("industry", "peer_group"):
            if group_col not in df.columns:
                continue

            # Do not treat "Unknown" as a real comparison group.
            group = df[group_col].where(df[group_col].ne("Unknown"))

            median = df[metric].groupby(group).transform("median")
            df[f"{metric}_{group_col}_median"] = median

            # Percentile within the group, 0-100; NaN stays NaN
            df[f"{metric}_{group_col}_percentile"] = (
                df[metric].groupby(group).rank(pct=True) * 100.0
            )

    return df
