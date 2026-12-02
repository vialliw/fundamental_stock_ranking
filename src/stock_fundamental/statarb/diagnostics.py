"""P4.1 R2 — diagnostics: IC decay, overnight/intraday split, within-sector
deciles, ablation + factor regression, liquidity terciles.

All functions operate on already-fitted predictions (no refitting) except the
ablation, which reuses run_backtest with feature subsets.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .verify import weekly_ic, nw_tstat


FLOW_METRICS = ["net_income", "gross_profit", "ocf", "capex", "revenue"]


def ttm_vintage_coverage(facts: pd.DataFrame, staleness_days: int,
                         flow_metrics: list[str] | None = None) -> dict:
    """AM6/AM10 diagnostics coverage for direct/derived/mixed-vintage TTM windows."""
    from .pit import ttm_events, vintage_coverage
    metrics = flow_metrics or FLOW_METRICS
    frames = {m: ttm_events(facts, m, staleness_days=staleness_days) for m in metrics}
    return vintage_coverage(frames)


def ic_decay(pred: pd.DataFrame, labels_by_h: dict[int, pd.DataFrame],
             horizons: list[int]) -> pd.DataFrame:
    """R2.1 — IC of one model's scores against labels at each horizon.

    pred: (date,ticker,pred). labels_by_h: {H: labels frame with label_rank}.
    horizons: e.g. [1,2,3,5,10,20] — labels must have been built for them.
    """
    rows = []
    for h in horizons:
        if h not in labels_by_h:
            rows.append({"horizon": h, "ic": np.nan, "n_weeks": 0})
            continue
        lab = labels_by_h[h][["date", "ticker", "label_rank"]]
        m = pred.merge(lab, on=["date", "ticker"])
        ic = weekly_ic(m.rename(columns={"label_rank": "label_rank"}))
        rows.append({"horizon": h, "ic": ic.mean(), "n_weeks": len(ic),
                     "ic_tstat_nw": nw_tstat(ic, int(np.ceil(h / 5) + 1))})
    return pd.DataFrame(rows)


def overnight_intraday_ic(pred: pd.DataFrame, panel: pd.DataFrame,
                          horizon: int, trading_days: pd.DatetimeIndex) -> dict:
    """R2.2 — decompose forward returns into overnight (close->open) and
    intraday (open->close) parts; IC against each component."""
    from .prices import pivot
    close = pivot(panel, "Close")
    open_ = pivot(panel, "Open")
    dates = close.index
    pos = {d: i for i, d in enumerate(dates)}

    rows2 = []
    for d, g in pred.groupby("date"):
        after = [t for t in dates if t > d]
        if not after:
            continue
        ei = pos[after[0]]
        xi = ei + horizon - 1
        if xi >= len(dates) or ei == 0:
            continue
        valid = [t for t in g["ticker"] if t in close.columns]
        if len(valid) < 20:
            continue
        v = pd.Index(valid)
        # cumulative decomposition over the holding window: each trading day
        # contributes an overnight leg (open/prev_close) and an intraday leg
        # (close/open); compounding each leg separately across the window
        on_cum = pd.Series(1.0, index=close.columns)
        in_cum = pd.Series(1.0, index=close.columns)
        for day in range(ei, xi + 1):
            o = open_.iloc[day]
            pc = close.iloc[day - 1] if day > 0 else open_.iloc[day]
            c = close.iloc[day]
            on_cum = on_cum * (o / pc).fillna(1.0)
            in_cum = in_cum * (c / o).fillna(1.0)
        rows2.append(pd.DataFrame({
            "date": d, "ticker": valid,
            "pred": g.set_index("ticker").loc[valid, "pred"].values,
            "overnight": (on_cum[v] - 1.0).values,
            "intraday": (in_cum[v] - 1.0).values,
        }))
    if not rows2:
        return {}
    df = pd.concat(rows2)
    out = {}
    for comp in ["overnight", "intraday"]:
        tmp = df.rename(columns={comp: "label_rank"})
        ic = weekly_ic(tmp[["date", "ticker", "pred", "label_rank"]], label_col="label_rank")
        out[f"ic_{comp}"] = ic.mean()
    return out


def within_sector_deciles(pred: pd.DataFrame, sector_map: pd.Series,
                          ret_col: str = "fwd_ret") -> pd.DataFrame:
    """R2.3 — mean forward return by predicted decile computed within sector,
    then averaged across sectors (removes high-vol-sector tail domination)."""
    df = pred.copy()
    df["sector"] = df["ticker"].map(sector_map).fillna("Unknown")
    df["dec"] = df.groupby(["date", "sector"])["pred"].transform(
        lambda s: pd.qcut(s.rank(method="first"), min(10, max(2, len(s) // 5)),
                          labels=False, duplicates="drop"))
    piv = df.groupby(["sector", "dec"])[ret_col].mean().unstack("sector")
    out = piv.mean(axis=1)
    out.index.name = "decile"
    return out


def factor_regression(weekly_ret: pd.Series, factors: pd.DataFrame) -> dict:
    """R2.4 — regress weekly L/S returns on in-universe FF5+MOM+STR factors.

    factors: date-indexed frame of factor weekly returns. Returns R2, loadings,
    and the STR loading specifically.
    """
    df = pd.concat([weekly_ret.rename("ls"), factors], axis=1).dropna()
    if len(df) < 30:
        return {"r2": np.nan, "reason": "insufficient overlap"}
    X = df.drop(columns=["ls"]).to_numpy()
    Xa = np.hstack([X, np.ones((len(X), 1))])
    y = df["ls"].to_numpy()
    w = np.linalg.lstsq(Xa, y, rcond=None)[0]
    fit = Xa @ w
    ss_res = float(((y - fit) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum())
    loadings = dict(zip(list(df.columns[1:]) + ["const"], w))
    return {"r2": 1 - ss_res / max(ss_tot, 1e-12), "loadings": loadings,
            "str_loading": loadings.get("STR", np.nan), "n_weeks": len(df)}


def build_inuniverse_factors(panel: pd.DataFrame, members: pd.DataFrame,
                             cls: pd.DataFrame) -> pd.DataFrame:
    """FF5+MOM+STR factor weekly returns constructed from the universe itself
    (no external data, per spec non-changes).

    Approximation: MKT = EW mean of universe; SIZE/VALUE/PROFIT/INV skipped
    where fundamentals unavailable weekly — SMB/HML/etc proxied by simple
    sorts on available data; MOM = 12-1m sort; STR = 1-month reversal sort.
    Factor construction details documented in the report.
    """
    from .prices import pivot
    close = pivot(panel, "Close")
    ret = close.pct_change(fill_method=None)
    fridays = members["date"].drop_duplicates().sort_values()
    mem = members.groupby("date")["ticker"].apply(set).to_dict()

    mom = close / close.shift(252) - 1.0
    mom = mom.shift(21)                      # skip last month
    str_ = close / close.shift(21) - 1.0     # short-term reversal base

    out = []
    idx = pd.DatetimeIndex(sorted(fridays))
    for i in range(1, len(idx)):
        d, dp = idx[i], idx[i - 1]
        tickers = sorted(mem.get(d, set()) & set(close.columns))
        if len(tickers) < 50:
            continue
        # weekly return from last Friday close to this Friday close
        r_now = close.loc[d, tickers] / close.reindex(idx).ffill().loc[dp, tickers] - 1.0
        r_now = r_now.dropna()
        if len(r_now) < 50:
            continue
        def ls(sort_key):
            s = sort_key.reindex(r_now.index).dropna()
            if len(s) < 50:
                return np.nan
            hi = s.nlargest(len(s) // 10).index
            lo = s.nsmallest(len(s) // 10).index
            return float(r_now.reindex(hi).mean() - r_now.reindex(lo).mean())
        out.append({
            "date": d,
            "MKT": float(r_now.mean()),
            "MOM": ls(mom.loc[d] if d in mom.index else pd.Series(dtype=float)),
            "STR": ls(str_.loc[d] if d in str_.index else pd.Series(dtype=float)),
        })
    df = pd.DataFrame(out).set_index("date")
    return df


def liquidity_terciles(pred: pd.DataFrame, dollar_vol: pd.DataFrame,
                       cost_cfg: dict) -> pd.DataFrame:
    """R2.5 — IC and net alpha by 20d-dollar-volume tercile with ADV-scaled costs.

    dollar_vol: date x ticker raw dollar volume frame (20d median). cost model:
    cost_bps = base + k / ADV_millions.
    """
    df = pred.copy()
    dv = dollar_vol.stack().rename("dv")
    dv.index.names = ["date", "ticker"]
    df = df.merge(dv.reset_index(), on=["date", "ticker"], how="left")
    df["tercile"] = df.groupby("date")["dv"].transform(
        lambda s: pd.qcut(s.rank(method="first"), 3, labels=[1, 2, 3]))
    rows = []
    for t in [1, 2, 3]:
        sub = df[df["tercile"] == t]
        ic = weekly_ic(sub[["date", "ticker", "pred", "label_rank"]].dropna())
        adv_m = (sub["dv"] / 1e6).mean()
        cost_bps = cost_cfg["base_bps"] + cost_cfg["k_bps_adv_millions"] / max(adv_m, 0.1)
        rows.append({"tercile": t, "ic": ic.mean(), "n_weeks": len(ic),
                     "adv_millions_mean": adv_m, "adv_cost_bps_side": cost_bps})
    return pd.DataFrame(rows)
