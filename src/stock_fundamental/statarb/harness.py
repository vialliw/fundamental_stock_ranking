"""P4.0 R5 — purged walk-forward harness (spec C3 exact semantics).

Every observation's label window = [entry, exit] (Monday open -> +H sessions,
entry = day 1). Per fold: drop train rows whose label window intersects the
test window's [test_first_entry, test_last_exit]; plus >=H trading-day embargo
between last surviving train feature date and test start. Asserted.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def label_window(feat_dates: pd.Series, trading_days: pd.DatetimeIndex, H: int) -> pd.DataFrame:
    """(feat_date -> entry, exit) per spec day-count (entry session = day 1)."""
    pos = {d: i for i, d in enumerate(trading_days)}
    rows = []
    for d in feat_dates:
        after = [t for t in trading_days if t > d]
        if not after:
            continue
        ei = pos[after[0]]
        xi = ei + H - 1
        rows.append({"feat_date": d, "entry": after[0],
                     "exit": trading_days[xi] if xi < len(trading_days) else pd.NaT})
    return pd.DataFrame(rows)


def folds(dates: pd.DatetimeIndex, holdout_years: int) -> list[dict]:
    """Annual walk-forward: train [start..Y-1], test year Y; last holdout_years
    years reserved as the locked window (never in any test fold)."""
    years = sorted(pd.Series(dates).dt.year.unique())
    testable = years[:-holdout_years]
    out = []
    for y in testable[1:]:
        out.append({"train_years": [yy for yy in testable if yy < y], "test_year": y})
    return out


def purge_train(df: pd.DataFrame, windows: pd.DataFrame, test_window: tuple, H: int,
                trading_days: pd.DatetimeIndex) -> pd.DataFrame:
    """Drop train obs whose label window intersects the test window; enforce
    >=H trading-day embargo. Returns (surviving_train, n_purged)."""
    t0, t1 = test_window
    w = windows.set_index("feat_date").reindex(df["feat_date"])
    overlap = (w["entry"].values <= np.datetime64(t1)) & (w["exit"].values >= np.datetime64(t0))
    # embargo: last train feat date must be >= H trading days before test_first_entry
    days_before = np.searchsorted(trading_days.values, np.datetime64(t0))
    last_ok = trading_days[max(0, days_before - H)]
    ok = ~overlap & (df["feat_date"].values <= np.datetime64(last_ok))
    return df[ok], int((~ok).sum())


def assert_no_overlap(train_windows: pd.DataFrame, test_window: tuple) -> None:
    t0, _ = test_window
    bad = train_windows[train_windows["exit"] >= pd.Timestamp(t0)]
    assert bad.empty, f"purge violation: {len(bad)} train label windows reach into test"
