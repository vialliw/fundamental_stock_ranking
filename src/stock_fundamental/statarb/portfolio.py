"""P4.0 R7 — portfolio sim under the spec's exact execution contract
(v7): per-sector capacity matching, water-filling, aggregate 1% cap,
paired adjustments, fixed-at-formation cohorts, costs on actual trades.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

EPS = 1e-9


def build_book(pred: pd.Series, sector: pd.Series, cfg: dict,
               existing: dict[str, float] | None = None) -> dict[str, float]:
    """Aggregate target weights {ticker: signed w} for one rebalance.

    pred: predicted score per ticker (higher = better) for one date.
    sector: ticker -> sector. existing: {ticker: weight} already held in
    other cohorts (consumed cap). Implements spec order (a)-(e).
    """
    P = cfg["portfolio"]
    cap = P["name_cap"]
    gross_side = P["gross"] / 2
    existing = existing or {}

    df = pd.DataFrame({"pred": pred, "sector": sector}).dropna()
    dec = P["decile"]
    hi = df.groupby("sector")["pred"].quantile(1 - dec)
    lo = df.groupby("sector")["pred"].quantile(dec)

    # (a) candidates: top/bottom decile within sector
    cands = {}
    for s, g in df.groupby("sector"):
        longs = g[g["pred"] >= hi[s]].index.tolist()
        shorts = g[g["pred"] <= lo[s]].index.tolist()
        if longs and shorts:                      # eligible: both sides present
            cands[s] = {"long": longs, "short": shorts}

    # (b) cap_rem per name; per-sector capacity = min(side sums)
    cap_rem = {t: max(0.0, cap - abs(existing.get(t, 0.0))) for t in df.index}
    cap_s = {
        s: min(sum(cap_rem.get(t, 0) for t in c["long"]),
               sum(cap_rem.get(t, 0) for t in c["short"]))
        for s, c in cands.items()
    }

    # (c) water-filling: equal share across sectors capped at capacity_s
    alloc = {s: 0.0 for s in cands}
    budget = gross_side
    open_sectors = {s for s, v in cap_s.items() if v > EPS}
    while budget > EPS and open_sectors:
        share = budget / len(open_sectors)
        filled = set()
        for s in sorted(open_sectors):
            take = min(share, cap_s[s] - alloc[s])
            alloc[s] += take
            budget -= take
            if cap_s[s] - alloc[s] <= EPS:
                filled.add(s)
        if not filled:
            break
        open_sectors -= filled

    # (d) per-name equal-weight within sector+side, cap via in-sector redistribute
    weights: dict[str, float] = {}
    for s, c in cands.items():
        for side, key in (("long", +1.0), ("short", -1.0)):
            names = c[side]
            rem = {t: min(alloc[s] / len(names), cap_rem.get(t, 0.0)) for t in names}
            # redistribute freed budget within sector+side (C20)
            for _ in range(len(names)):
                used = sum(rem.values())
                slack = alloc[s] - used
                if slack <= EPS:
                    break
                room = {t: cap_rem.get(t, 0.0) - rem[t] for t in names}
                room = {t: v for t, v in room.items() if v > EPS}
                if not room:
                    break
                tot = sum(room.values())
                for t, v in room.items():
                    rem[t] += slack * v / tot
            for t, w in rem.items():
                weights[t] = weights.get(t, 0.0) + key * w

    # (e) infeasibility: sides already symmetric by capacity matching; asserts
    wl = sum(w for w in weights.values() if w > 0)
    ws = -sum(w for w in weights.values() if w < 0)
    scale = min(1.0, wl, ws) / max(wl, ws, EPS)
    weights = {t: w * scale for t, w in weights.items()}
    for s, c in cands.items():
        l_s = sum(weights.get(t, 0) for t in c["long"] if weights.get(t, 0) > 0)
        s_s = -sum(weights.get(t, 0) for t in c["short"] if weights.get(t, 0) < 0)
        assert abs(l_s - s_s) < 1e-6, f"sector imbalance {s}: {l_s} vs {s_s}"
    assert all(abs(v) <= cap + EPS for v in weights.values()), "cap violation"
    return weights


def simulate(horizon: int, preds: pd.DataFrame, labels: pd.DataFrame,
             sector_map: pd.Series, cfg: dict) -> pd.DataFrame:
    """Cohort simulation. preds: (date,ticker,pred). labels carry fwd_ret for
    the horizon's window. Returns weekly (date -> ret, turnover, cost)."""
    P = cfg["portfolio"]
    n_coh = 1 if horizon == 5 else P["cohorts_20d"]
    rate = P["cost_bps_per_side"] / 1e4

    lab = labels.set_index(["date", "ticker"])["fwd_ret"]
    sec = sector_map
    cohorts: list[dict] = []   # {form_date, weights, ret}
    weekly = []

    for d, g in preds.groupby("date"):
        g = g.set_index("ticker")["pred"]
        # existing exposure across active cohorts
        existing = {}
        for c in cohorts:
            for t, w in c["weights"].items():
                existing[t] = existing.get(t, 0.0) + w / n_coh

        target = build_book(g, sec, cfg, existing)
        cohorts.append({"form_date": d, "weights": target})

        # cohort expiry: oldest when len > n_coh (5d: weekly; 20d: 4-wk rotation)
        if len(cohorts) > n_coh:
            exp = cohorts.pop(0)
            r = sum(w * lab.get((d, t), np.nan) for t, w in exp["weights"].items())
            # P4.1 R1.1: cost = rate x (expiring notional + newly formed notional),
            # each scaled by 1/n_coh. Turnover = traded notional per unit book.
            # (Pre-fix code divided by n_coh twice — H20 costs under-charged ~4x.)
            close_notional = sum(abs(v) for v in exp["weights"].values()) / n_coh
            open_notional = sum(abs(v) for v in target.values()) / n_coh
            turnover = close_notional + open_notional
            cost = turnover * rate
            gross = r / n_coh
            weekly.append({"date": d, "ret": gross - cost, "ret_gross": gross,
                           "cost": cost, "turnover": turnover})
    return pd.DataFrame(weekly)
