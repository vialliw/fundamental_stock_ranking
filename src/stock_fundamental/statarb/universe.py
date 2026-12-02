"""P4.0 R1 — point-in-time weekly universe.

Eligibility on RawClose x Volume (PIT-stable raw traded values, spec R0.10):
a ticker is in-universe at Friday D iff its trailing `median_window_days`
median dollar volume > min_dollar_volume AND RawClose on D > min_price.
RawClose NULL on D -> ineligible on D.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .prices import load_or_fetch_panel, pivot


def friday_grid(dates: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Nominal Friday of each ISO week containing >=1 trading day
    (same convention as flight weekly_close: date_trunc('week',d)+4)."""
    s = pd.Series(dates, index=dates)
    fridays = s.groupby(s.index.to_period("W-SUN")).transform(
        lambda g: g.index.max()).unique()
    return pd.DatetimeIndex(sorted(fridays))


def build_universe(cfg: dict, panel: pd.DataFrame | None = None) -> pd.DataFrame:
    if panel is None:
        panel = load_or_fetch_panel(cfg)
    u = cfg["universe"]
    raw = pivot(panel, "RawClose")
    dollar_vol = raw * pivot(panel, "Volume")
    med_dv = dollar_vol.rolling(u["median_window_days"], min_periods=u["median_window_days"]).median()

    fridays = friday_grid(raw.index)
    med_f = med_dv.reindex(fridays, method="ffill", limit=5)
    raw_f = raw.reindex(fridays, method="ffill", limit=5)

    elig = (med_f > u["min_dollar_volume"]) & (raw_f > u["min_price"]) & raw_f.notna()
    uni = elig.stack().rename("eligible").reset_index()
    uni.columns = ["date", "ticker", "eligible"]
    uni = uni[uni["eligible"]].drop(columns="eligible")

    out = Path(cfg["paths"]["out_dir"]) / cfg["paths"]["universe"]
    uni.to_parquet(out, index=False)
    return uni
