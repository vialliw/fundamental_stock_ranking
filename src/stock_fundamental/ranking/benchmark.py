from __future__ import annotations

import numpy as np
import pandas as pd


LEVEL_PEER_GROUP = "PEER_GROUP"
LEVEL_INDUSTRY = "INDUSTRY"
LEVEL_SECTOR = "SECTOR"
LEVEL_GLOBAL = "GLOBAL"
LEVEL_NONE = "NONE"


def _is_valid_group(s: pd.Series) -> pd.Series:
    """Return a boolean mask for rows that belong to a real, non-Unknown group."""
    return s.notna() & s.ne("Unknown")


def attach_benchmark_metadata(
    df: pd.DataFrame,
    value_col: str,
    level: str,
    group: pd.Series,
    n: pd.Series | None = None,
) -> pd.DataFrame:
    """Attach explicit _level / _group / _n columns to a relative metric.

    For rows where the group is Unknown/missing, the level is set to NONE and
    the _group label is "Unknown". The _n column uses the nullable integer
    dtype so that missing sample sizes are real SQL NULLs.
    """
    mask = _is_valid_group(group)

    df[f"{value_col}_level"] = np.where(mask, level, LEVEL_NONE)
    df[f"{value_col}_group"] = np.where(mask, group, "Unknown")

    if n is not None:
        n_values = np.where(mask, n, pd.NA)
        df[f"{value_col}_n"] = pd.Series(n_values, index=df.index, dtype="Int64")
    else:
        df[f"{value_col}_n"] = pd.Series(pd.NA, index=df.index, dtype="Int64")

    return df
