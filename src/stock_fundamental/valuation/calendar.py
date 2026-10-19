"""Exchange-calendar session-close resolution (P3.2 v7).

price_session_close(d) = the exchange's scheduled close instant for
session d, resolved from the configured exchange calendar — honoring
early closes and DST. A lookup failure returns None (the TIMESTAMP
availability branch then cannot be evaluated and the conservative
filed < session_date rule applies instead; never a guessed close).
"""

from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
from typing import Any

import pandas as pd


@lru_cache(maxsize=4)
def _calendar(name: str) -> Any:
    import exchange_calendars as xc

    return xc.get_calendar(name)


def session_close(d: date, calendar_name: str) -> datetime | None:
    """Scheduled close instant for session d, or None if unavailable.

    Returns a timezone-aware UTC datetime. A non-session day or a
    calendar that cannot answer returns None — the caller must fall
    back to the conservative date-level rule.
    """
    try:
        cal = _calendar(calendar_name)
    except Exception:
        return None
    try:
        ts = pd.Timestamp(d)
        sched = cal.schedule  # index: session dates; cols open/close (UTC)
        if ts not in sched.index:
            return None
        close = sched.loc[ts, "close"]
    except Exception:
        return None
    if close is None or pd.isna(close):
        return None
    return close.to_pydatetime()
