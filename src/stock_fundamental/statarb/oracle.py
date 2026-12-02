"""P4.1 R4.1 — independent PIT oracle.

This module deliberately does NOT import pit.py.  It re-derives the spec
contract directly from raw facts with a different code structure (event slicing
and explicit record objects rather than the engine's incremental winner scan),
so implementation defects cannot cancel between engine and oracle.  AM4 sets
the floating-point comparison tolerance to relative 1e-9.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FLOWS = ["net_income", "gross_profit", "ocf", "capex", "revenue"]
INSTANTS = ["equity", "total_assets", "total_debt", "diluted_shares",
            "shares_outstanding"]


def _duration_class(days: float) -> str | None:
    """Independent duration classifier written from the spec's duration bands."""
    if pd.isna(days):
        return None
    if 80 <= days <= 110:
        return "quarter"
    if 160 <= days <= 200:
        return "half_year"
    if 250 <= days <= 290:
        return "nine_month"
    if 330 <= days <= 400:
        return "annual"
    return None


def _winner_records(frame: pd.DataFrame, D: pd.Timestamp) -> dict:
    """Latest-filed record per exact fiscal period and duration class at D."""
    visible = frame[frame["filed"] <= D].sort_values(["filed"])
    winners = {}
    for row in visible.itertuples(index=False):
        cls = _duration_class(getattr(row, "dur"))
        if cls is None:
            continue
        key = (pd.Timestamp(row.start_date), pd.Timestamp(row.end_date), cls)
        winners[key] = (float(row.value), pd.Timestamp(row.filed))
    return winners


def _derive_quarter_values(winners: dict) -> dict:
    """Discrete quarter-end -> value, using direct facts before YTD arithmetic."""
    quarters = {}
    halves = {}
    nines = {}
    annuals = {}
    for (start, end, cls), rec in winners.items():
        if cls == "quarter":
            quarters[end] = rec[0]
        elif cls == "half_year":
            halves[(start, end)] = rec
        elif cls == "nine_month":
            nines[(start, end)] = rec
        elif cls == "annual":
            annuals[(start, end)] = rec

    # Q3 = 9M YTD - H1 YTD within the same fiscal-year start.
    for (start, end), upper in nines.items():
        lower = None
        for (start2, end2), rec in halves.items():
            if start2 == start:
                lower = rec
                break
        if lower is not None and end not in quarters:
            quarters[end] = upper[0] - lower[0]

    # Q4 = FY - 9M YTD.
    for (start, end), annual in annuals.items():
        lower = None
        for (start2, end2), rec in nines.items():
            if start2 == start:
                lower = rec
                break
        if lower is not None and end not in quarters:
            quarters[end] = annual[0] - lower[0]

    # Q2 = H1 YTD - Q1, where Q1 is the earliest direct quarter in that fiscal year.
    for (start, end), half in halves.items():
        q1_ends = []
        for (start2, end2, cls), rec in winners.items():
            if cls == "quarter" and start2 == start:
                q1_ends.append(end2)
        if not q1_ends:
            continue
        q1_end = sorted(q1_ends)[0]
        separation = (end - q1_end).days
        if 60 <= separation <= 120 and end not in quarters:
            q1_value = winners[(start, q1_end, "quarter")][0]
            quarters[end] = half[0] - q1_value
    return quarters


def brute_force_ttm(facts: pd.DataFrame, ticker: str, metric: str,
                    D: pd.Timestamp, staleness_days: int) -> float:
    """Reference TTM implementation independently re-derived from raw facts.

    Contract: latest-filed visible fact wins per fiscal period; direct quarters
    are preferred, missing quarters are derived by YTD differencing; the most
    recent four quarter-ends must be adjacent; and AM3/AM8 invalidates the value
    when that window end is more than `staleness_days` before D.  The horizon is
    an explicit parameter supplied from configuration by production callers.
    """
    D = pd.Timestamp(D)
    scope = facts[(facts["ticker"] == ticker) & (facts["metric"] == metric)
                  & facts["start_date"].notna() & facts["end_date"].notna()]
    if scope.empty:
        return np.nan
    winners = _winner_records(scope, D)
    quarters = _derive_quarter_values(winners)
    if len(quarters) < 4:
        return np.nan

    ends = sorted(quarters)
    for pos in range(len(ends) - 1, 2, -1):
        window = ends[pos - 3:pos + 1]
        adjacent = True
        for j in range(3):
            gap = (window[j + 1] - window[j]).days
            if gap < 60 or gap > 130:
                adjacent = False
                break
        if adjacent:
            window_end = pd.Timestamp(window[-1])
            if (D - window_end).days > int(staleness_days):
                return np.nan
            return float(sum(quarters[e] for e in window))
    return np.nan


def brute_force_instant(facts: pd.DataFrame, ticker: str, metric: str,
                        D: pd.Timestamp) -> float:
    """Reference instant-metric state at latest period-end knowable at D."""
    D = pd.Timestamp(D)
    scope = facts[(facts["ticker"] == ticker) & (facts["metric"] == metric)
                  & (facts["filed"] <= D)].copy()
    if scope.empty:
        return np.nan
    scope["asof"] = scope["instant_date"].fillna(scope["end_date"])
    scope = scope.dropna(subset=["asof"])
    if scope.empty:
        return np.nan
    latest_end = scope["asof"].max()
    candidates = scope[scope["asof"] == latest_end].sort_values("filed")
    return float(candidates.iloc[-1]["value"])


def targeted_restatement_tickers(facts: pd.DataFrame, n: int) -> list[str]:
    """Tickers with the highest count of distinct filings per fiscal period."""
    f = facts.dropna(subset=["start_date", "end_date"])
    cnt = (f.groupby(["ticker", "start_date", "end_date"])["filed"]
           .nunique().reset_index(name="n_filings"))
    score = cnt[cnt["n_filings"] > 1].groupby("ticker")["n_filings"].sum()
    return score.nlargest(n).index.tolist()


def _regime_lookup(group: pd.DataFrame, column: str, D: pd.Timestamp):
    """Independent wide-regime asof lookup (does not use pit.metrics_asof)."""
    if group is None or group.empty or column not in group.columns:
        return np.nan
    times = group["effective_date"].to_numpy(dtype="datetime64[ns]")
    pos = np.searchsorted(times, np.datetime64(pd.Timestamp(D)), side="right") - 1
    if pos < 0:
        return np.nan
    return group.iloc[int(pos)].get(column, np.nan)


def oracle_check(facts: pd.DataFrame, regime: pd.DataFrame,
                 dates: pd.DatetimeIndex, n_random: int, n_targeted: int,
                 staleness_days: int, seed: int = 0) -> dict:
    """Run the real-data oracle. Any mismatch halts the milestone.

    `staleness_days` is explicit configuration input; the oracle has no hidden
    production default that can diverge from the engine.
    """
    rng = np.random.default_rng(seed)
    regime = regime.copy()
    regime["effective_date"] = pd.to_datetime(regime["effective_date"])
    regime_groups = {}
    for ticker, group in regime.groupby("ticker"):
        regime_groups[ticker] = group.sort_values("effective_date").reset_index(drop=True)

    tickers = sorted(facts["ticker"].unique())
    pick_r = rng.choice(tickers, size=min(n_random, len(tickers)), replace=False).tolist()
    pick_t = targeted_restatement_tickers(facts, n_targeted)
    picks = sorted(set(pick_r) | set(pick_t))

    rows = []
    for t in picks:
        valid_dates = dates[rng.integers(0, len(dates), size=min(4, len(dates)))]
        for D in sorted(valid_dates):
            rows.append({"ticker": t, "date": pd.Timestamp(D),
                         "targeted": t in pick_t})

    by_ticker = {t: g for t, g in facts.groupby("ticker")}

    mismatches = []
    n_checks = 0
    for r in rows:
        t, D = r["ticker"], r["date"]
        ft = by_ticker.get(t, facts.iloc[:0])
        group = regime_groups.get(t)
        for m in FLOWS:
            col = f"{m}_ttm"
            ref = brute_force_ttm(ft, t, m, D, staleness_days)
            got = _regime_lookup(group, col, D)
            n_checks += 1
            if not _eq(ref, got):
                mismatches.append({"ticker": t, "date": str(D.date()), "metric": col,
                                   "oracle": ref, "regime": _f(got),
                                   "targeted": r["targeted"]})
        for m in INSTANTS:
            ref = brute_force_instant(ft, t, m, D)
            got = _regime_lookup(group, m, D)
            n_checks += 1
            if not _eq(ref, got):
                mismatches.append({"ticker": t, "date": str(D.date()), "metric": m,
                                   "oracle": ref, "regime": _f(got),
                                   "targeted": r["targeted"]})

    return {"n_pairs": len(rows), "n_checks": n_checks,
            "n_mismatches": len(mismatches),
            "mismatch_rate": len(mismatches) / max(n_checks, 1),
            "mismatches": mismatches[:50],
            "halt": len(mismatches) > 0}


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return np.nan


def _eq(a, b) -> bool:
    fa, fb = _f(a), _f(b)
    if np.isnan(fa) and np.isnan(fb):
        return True
    if np.isnan(fa) or np.isnan(fb):
        return False
    if fa == 0.0 or fb == 0.0:
        return fa == fb
    return abs(fa - fb) <= 1e-9 * max(abs(fa), abs(fb))
