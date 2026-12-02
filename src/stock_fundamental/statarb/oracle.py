"""P4.1 R4.1 — PIT oracle test, two layers.

(a) deterministic synthetic fixtures covering the contract's hard cases —
    implemented as unit tests in tests/unit/test_statarb_oracle.py.
(b) real-data oracle: N uniform-random + N targeted (restatement-rich)
    (ticker, date) pairs; recompute every fundamental feature by brute-force
    per-(metric, period) "max-filed fact with filed <= D" scan over raw facts;
    assert exact equality with regime-map outputs. Any mismatch halts the
    milestone as a correctness defect.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .pit import (_bucket, discrete_quarters, instant_events, load_facts,
                  metrics_asof)

FLOWS = ["net_income", "gross_profit", "ocf", "capex", "revenue"]
INSTANTS = ["equity", "total_assets", "total_debt", "diluted_shares",
            "shares_outstanding"]


def brute_force_ttm(facts: pd.DataFrame, ticker: str, metric: str,
                    D: pd.Timestamp) -> float:
    """Reference TTM implementation: independent re-derivation per the spec
    contract, deliberately written differently from pit.py (per-period scan,
    not vectorized joins) so a shared bug can't cancel out."""
    f = facts[(facts["ticker"] == ticker) & (facts["metric"] == metric)
              & facts["start_date"].notna()].copy()
    if f.empty:
        return np.nan
    f["bucket"] = f["dur"].map(_bucket)
    f = f[f["bucket"].notna() & (f["filed"] <= D)]

    # per-period winning value: latest filed <= D wins
    periods = {}
    for _, r in f.iterrows():
        key = (r["start_date"], r["end_date"])
        if key not in periods or r["filed"] >= periods[key]["filed"]:
            periods[key] = {"filed": r["filed"], "value": r["value"],
                            "bucket": r["bucket"]}
    qs, ytd6, ytd9, fy = {}, {}, {}, {}
    for (sd, ed), p in periods.items():
        # known_date = earliest filed carrying the winning value
        winner_facts = f[(f["start_date"] == sd) & (f["end_date"] == ed)
                         & (f["value"] == p["value"])]
        kd = winner_facts["filed"].min()
        rec = {"value": p["value"], "known": kd, "start": sd}
        if p["bucket"] == "q":
            qs[ed] = rec
        elif p["bucket"] == "ytd6":
            ytd6[(sd, ed)] = rec
        elif p["bucket"] == "ytd9":
            ytd9[(sd, ed)] = rec
        elif p["bucket"] == "fy":
            fy[(sd, ed)] = rec

    # discrete quarters: direct, else YTD differencing
    quarters = dict(qs)
    for (sd, ed), b in list(ytd9.items()):
        a = next((v for (s2, e2), v in ytd6.items() if s2 == sd), None)
        if a is not None and ed not in quarters:
            quarters[ed] = {"value": b["value"] - a["value"],
                            "known": max(b["known"], a["known"]), "start": sd,
                            "derived": True}
    for (sd, ed), b in list(fy.items()):
        a = next((v for (s2, e2), v in ytd9.items() if s2 == sd), None)
        if a is not None and ed not in quarters:
            quarters[ed] = {"value": b["value"] - a["value"],
                            "known": max(b["known"], a["known"]), "start": sd,
                            "derived": True}
    for (sd, ed), b in list(ytd6.items()):
        q1c = [r for e, r in qs.items() if r["start"] == sd]
        if q1c:
            q1 = min(q1c, key=lambda r: r.get("end", sd))
        # match pit.py: Q1 = earliest quarter_end within same fiscal-year start
        cand = sorted(e for e, r in qs.items() if r["start"] == sd)
        if cand:
            q1e = cand[0]
            if 60 <= (ed - q1e).days <= 120:
                a = qs[q1e]
                quarters.setdefault(ed, {"value": b["value"] - a["value"],
                                         "known": max(b["known"], a["known"]),
                                         "start": sd, "derived": True})

    # drop quarters not knowable at D
    quarters = {e: r for e, r in quarters.items() if r["known"] <= D}
    if len(quarters) < 4:
        return np.nan
    ends = sorted(quarters)
    # TTM at last 4 adjacent quarter-ends, all knowable by their own dates
    for i in range(len(ends) - 1, 2, -1):
        window = ends[i - 3:i + 1]
        gaps = [(window[j + 1] - window[j]).days for j in range(3)]
        if all(60 <= g <= 130 for g in gaps):
            if max(quarters[e]["known"] for e in window) <= D:
                return sum(quarters[e]["value"] for e in window)
            return np.nan
    return np.nan


def brute_force_instant(facts: pd.DataFrame, ticker: str, metric: str,
                        D: pd.Timestamp) -> float:
    """Reference instant-metric state: value at latest period-end among facts
    filed <= D (comparative re-disclosures do NOT reset state)."""
    f = facts[(facts["ticker"] == ticker) & (facts["metric"] == metric)
              & (facts["filed"] <= D)].copy()
    if f.empty:
        return np.nan
    f["asof"] = f["instant_date"].fillna(f["end_date"])
    f = f.dropna(subset=["asof"])
    if f.empty:
        return np.nan
    # winning value per period = latest-filed among filed <= D
    best_end = f["asof"].max()
    cand = f[f["asof"] == best_end].sort_values("filed")
    return float(cand.iloc[-1]["value"])


def targeted_restatement_tickers(facts: pd.DataFrame, n: int) -> list[str]:
    """Tickers with the highest count of distinct filings per fiscal period —
    the restatement/amendment-rich segment."""
    f = facts.dropna(subset=["start_date", "end_date"])
    cnt = (f.groupby(["ticker", "start_date", "end_date"])["filed"]
           .nunique().reset_index(name="n_filings"))
    score = cnt[cnt["n_filings"] > 1].groupby("ticker")["n_filings"].sum()
    return score.nlargest(n).index.tolist()


def oracle_check(facts: pd.DataFrame, regime: pd.DataFrame,
                 dates: pd.DatetimeIndex, n_random: int, n_targeted: int,
                 seed: int = 0) -> dict:
    """Run the real-data oracle. Returns mismatch report; mismatches > 0 must
    halt the milestone."""
    rng = np.random.default_rng(seed)
    pit = metrics_asof(regime, dates).set_index(["date", "ticker"])

    tickers = sorted(facts["ticker"].unique())
    pick_r = rng.choice(tickers, size=min(n_random, len(tickers)), replace=False).tolist()
    pick_t = targeted_restatement_tickers(facts, n_targeted)
    picks = sorted(set(pick_r) | set(pick_t))

    rows = []
    for t in picks:
        valid_dates = dates[rng.integers(0, len(dates), size=min(4, len(dates)))]
        for D in sorted(valid_dates):
            rows.append({"ticker": t, "date": D,
                         "targeted": t in pick_t})

    # pre-group facts per ticker once — filtering the 4.5M-row frame per
    # check dominates the runtime otherwise
    by_ticker = {t: g for t, g in facts.groupby("ticker")}

    mismatches = []
    n_checks = 0
    for r in rows:
        t, D = r["ticker"], r["date"]
        key = (D, t)
        if key not in pit.index:
            continue
        regime_row = pit.loc[key]
        ft = by_ticker.get(t, facts.iloc[:0])
        for m in FLOWS:
            col = f"{m}_ttm"
            ref = brute_force_ttm(ft, t, m, D)
            got = regime_row.get(col, np.nan)
            got = got[col] if isinstance(got, pd.Series) else got
            n_checks += 1
            if not _eq(ref, got):
                mismatches.append({"ticker": t, "date": str(D.date()), "metric": col,
                                   "oracle": ref, "regime": _f(got),
                                   "targeted": r["targeted"]})
        for m in INSTANTS:
            ref = brute_force_instant(ft, t, m, D)
            got = regime_row.get(m, np.nan)
            got = got[m] if isinstance(got, pd.Series) else got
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
    if np.isnan(fa) != np.isnan(fb):
        return False
    if fa == 0 and fb == 0:
        return True
    return abs(fa - fb) <= 1e-6 * max(abs(fa), abs(fb), 1.0)
