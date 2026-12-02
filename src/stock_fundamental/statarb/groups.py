"""P4.1 R1.5 — shared neutralization-group resolution G(t, D).

Single function used verbatim by label ranking (labels.py) and portfolio
neutrality projection (portfolio.py): industry if >= min_n members of that
industry are in-universe on D, else sector if >= min_n, else "global".
No independent fallback chains anywhere else.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def resolve_groups(members: pd.DataFrame, cls: pd.DataFrame, min_n: int) -> pd.Series:
    """G(t, D) for every (date, ticker) in `members`.

    members: DataFrame with columns [date, ticker] — the in-universe membership
    per date. cls: DataFrame indexed by ticker with columns [sector, industry].
    Returns a Series indexed by (date, ticker) with the resolved group label
    (prefixed ind:/sec:/glob: so levels never collide).
    """
    df = members[["date", "ticker"]].copy()
    df["industry"] = df["ticker"].map(cls["industry"]).fillna("Unknown")
    df["sector"] = df["ticker"].map(cls["sector"]).fillna("Unknown")

    out = []
    for d, g in df.groupby("date", sort=True):
        ind_n = g.groupby("industry")["ticker"].transform("size")
        sec_n = g.groupby("sector")["ticker"].transform("size")
        grp = np.where(ind_n >= min_n, "ind:" + g["industry"],
              np.where(sec_n >= min_n, "sec:" + g["sector"], "glob:all"))
        out.append(pd.Series(grp, index=pd.MultiIndex.from_arrays(
            [np.repeat(d, len(g)), g["ticker"].values], names=["date", "ticker"])))
    if not out:
        return pd.Series(dtype=object)
    return pd.concat(out)


def group_frame(members: pd.DataFrame, cls: pd.DataFrame, min_n: int) -> pd.DataFrame:
    """Wide date x ticker frame of group labels (NaN where not a member)."""
    s = resolve_groups(members, cls, min_n)
    return s.unstack("ticker")
