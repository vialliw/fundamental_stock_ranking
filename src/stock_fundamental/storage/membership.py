"""P5-T6: bitemporal company_membership (R36–R38).

`company_membership(ticker, valid_from, valid_to NULL, recorded_at,
confidence, source)` stores universe-membership intervals with both
validity time (valid_from/valid_to) and knowledge time (recorded_at).

PIT resolution at T (R38): `valid_from <= T < COALESCE(valid_to, ∞)` AND
`recorded_at <= T`. Overlapping intervals resolve deterministically by
confidence precedence verified > reconstructed > unknown, then latest
valid_from (R36 cleanup). Re-entry creates a new interval; removal closes
valid_to — rows are never rewritten destructively.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

CONFIDENCE_ORDER = {"verified": 3, "reconstructed": 2, "unknown": 1}
VERIFIED, RECONSTRUCTED, UNKNOWN = "verified", "reconstructed", "unknown"


def members_at(
    db: Any, as_of: date, *, recorded_before: datetime | None = None
) -> dict[str, str]:
    """Resolve the universe at `as_of` -> {ticker: confidence}.

    `recorded_before` defaults to `as_of` end-of-day (knowledge-time bound:
    only intervals recorded by then count).
    """
    rb = recorded_before or datetime.combine(
        as_of, datetime.max.time())
    rows = db._con.execute(
        """
        SELECT ticker, valid_from, valid_to, confidence
        FROM company_membership
        WHERE valid_from <= ? AND (valid_to IS NULL OR valid_to > ?)
          AND recorded_at <= ?
        """,
        [as_of, as_of, rb],
    ).fetchall()
    best: dict[str, tuple[int, date]] = {}
    for ticker, vf, _vt, conf in rows:
        score = CONFIDENCE_ORDER.get(conf, 0)
        cur = best.get(ticker)
        key = (score, vf if isinstance(vf, date) else vf.date())
        if cur is None or key > cur:
            best[ticker] = key
    # reduce: ticker -> confidence label of the winning interval
    inv = {v: k for k, v in CONFIDENCE_ORDER.items()}
    return {t: inv.get(s, UNKNOWN) for t, (s, _vf) in best.items()}


def membership_label(resolved: dict[str, str], ticker: str) -> str:
    """R38 label for a ticker's membership evidence at resolution time."""
    return resolved.get(ticker, UNKNOWN)


def record_membership_snapshot(
    db: Any,
    tickers: set[str],
    effective_from: date,
    *,
    recorded_at: datetime | None = None,
    confidence: str = VERIFIED,
    source: str = "manual",
) -> dict[str, int]:
    """Apply a dated universe snapshot: open intervals for additions,
    close valid_to for removals. Re-entry produces a new interval."""
    ra = recorded_at or datetime.now()
    tickers = {t.strip().upper() for t in tickers if t and t.strip()}
    open_rows = db._con.execute(
        "SELECT ticker, valid_from FROM company_membership "
        "WHERE valid_to IS NULL"
    ).fetchall()
    open_tickers = {r[0] for r in open_rows}

    added = removed = 0
    # close removals
    gone = open_tickers - tickers
    if gone:
        ph = ", ".join(["?"] * len(gone))
        db._con.execute(
            f"UPDATE company_membership SET valid_to = ? "
            f"WHERE valid_to IS NULL AND ticker IN ({ph})",
            [effective_from, *sorted(gone)],
        )
        removed = len(gone)
    # open additions (re-entry = a new interval; closed rows untouched)
    new = sorted(tickers - open_tickers)
    if new:
        df_rows = [
            (t, effective_from, None, ra, confidence, source) for t in new
        ]
        db._con.executemany(
            "INSERT INTO company_membership "
            "(ticker, valid_from, valid_to, recorded_at, confidence, source) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            df_rows,
        )
        added = len(new)
    return {"added": added, "removed": removed}
