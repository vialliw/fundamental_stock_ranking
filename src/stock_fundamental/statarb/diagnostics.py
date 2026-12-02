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
                          ret_col: str = "fwd_ret",
                          vol: pd.Series | None = None) -> pd.DataFrame:
    """R2.3 — mean forward residual return by predicted decile computed within
    sector and vol-adjusted, then averaged across sectors.

    Residual = forward return demeaned within (date, sector); vol-adjusted =
    residual / trailing idio vol (vol: (date,ticker) series, e.g. features
    idio_vol). Returns a frame with both raw-residual and vol-adjusted means
    per decile so the report can show where IC mass lives.
    """
    df = pred.copy()
    df["sector"] = df["ticker"].map(sector_map).fillna("Unknown")
    df["dec"] = df.groupby(["date", "sector"])["pred"].transform(
        lambda s: pd.qcut(s.rank(method="first"), min(10, max(2, len(s) // 5)),
                          labels=False, duplicates="drop"))
    df["resid"] = df[ret_col] - df.groupby(["date", "sector"])[ret_col].transform("mean")
    if vol is not None:
        key = pd.MultiIndex.from_frame(df[["date", "ticker"]])
        df["vol"] = vol.reindex(key).to_numpy(dtype=float)
        df["resid_va"] = df["resid"] / df["vol"].where(df["vol"] > 0)
    else:
        df["resid_va"] = np.nan
    piv = df.groupby(["sector", "dec"])[["resid", "resid_va"]].mean().unstack("sector")
    out = pd.DataFrame({
        "resid_mean": piv["resid"].mean(axis=1),
        "resid_voladj_mean": piv["resid_va"].mean(axis=1),
    })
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


def _ffill_to_grid(pit_regime: pd.DataFrame, col: str,
                   fridays: pd.DatetimeIndex) -> pd.DataFrame:
    """pit_regime long frame -> friday x ticker ffilled matrix of a column."""
    sub = pit_regime[["ticker", "effective_date", col]].dropna()
    sub["effective_date"] = pd.to_datetime(sub["effective_date"])
    mat = (sub.sort_values("effective_date")
           .drop_duplicates(["effective_date", "ticker"], keep="last")
           .pivot(index="effective_date", columns="ticker", values=col)
           .sort_index())
    return mat.reindex(mat.index.union(fridays)).ffill().reindex(fridays)


def build_inuniverse_factors(panel: pd.DataFrame, members: pd.DataFrame,
                             cls: pd.DataFrame,
                             features: pd.DataFrame | None = None,
                             pit_regime: pd.DataFrame | None = None) -> pd.DataFrame:
    """R2.4 — FF5+MOM+STR factor weekly returns, all legs constructed from the
    same universe (no external data, per spec non-changes).

    Sorts at each Friday within universe members; weekly return = Friday-close
    to Friday-close. Breakpoints: top/bottom 30% (documented approximation of
    the FF 30/70 breakpoints). Legs:
      MKT — equal-weight mean universe return
      SMB — small minus big (size = mcap = equity / book_price, internally
            consistent with the PIT feature construction)
      HML — high minus low book/price
      RMW — robust minus weak profitability (ROE)
      CMA — conservative minus aggressive investment (52-week total-asset growth)
      MOM — high minus low 12-1m momentum (price-based)
      STR — short-term reversal: losers minus winners of the trailing month
            (long past losers, short past winners — the canonical STR factor
            orientation, positive when reversal pays)
    """
    from .prices import pivot
    close = pivot(panel, "Close")
    fridays = pd.DatetimeIndex(sorted(pd.to_datetime(members["date"]).unique()))
    mem = members.copy()
    mem["date"] = pd.to_datetime(mem["date"]).astype("datetime64[ns]")
    memsets = mem.groupby("date")["ticker"].apply(set).to_dict()

    # --- characteristics on the Friday grid ---
    feats = features.copy() if features is not None else pd.DataFrame()
    if len(feats):
        feats["date"] = pd.to_datetime(feats["date"]).astype("datetime64[ns]")
    def fmat(col):
        if not len(feats) or col not in feats.columns:
            return pd.DataFrame(index=fridays)
        return feats.pivot(index="date", columns="ticker", values=col).reindex(fridays)

    bp = fmat("book_price")
    roe = fmat("roe")
    mom_f = fmat("mom_12_1")

    if pit_regime is not None and len(pit_regime):
        equity = _ffill_to_grid(pit_regime, "equity", fridays)
        ta = _ffill_to_grid(pit_regime, "total_assets", fridays)
        ta_growth = ta / ta.shift(52) - 1.0
    else:
        equity = pd.DataFrame(index=fridays)
        ta_growth = pd.DataFrame(index=fridays)
    # size = mcap = equity / book_price (exact inversion of the feature definition)
    with np.errstate(invalid="ignore", divide="ignore"):
        size = equity / bp.where(bp > 0)

    close_f = close.reindex(close.index.union(fridays)).ffill().reindex(fridays)
    strbase = close_f / close_f.shift(4) - 1.0     # ~1 month (4 weekly steps)

    def ls(sort_row: pd.Series, r_now: pd.Series, long_hi: bool = True):
        s = sort_row.reindex(r_now.index).dropna()
        s = s[np.isfinite(s)]
        if len(s) < 40:
            return np.nan
        n = max(5, int(len(s) * 0.3))
        hi = s.nlargest(n).index
        lo = s.nsmallest(n).index
        longs, shorts = (hi, lo) if long_hi else (lo, hi)
        return float(r_now.reindex(longs).mean() - r_now.reindex(shorts).mean())

    out = []
    idx = fridays
    for i in range(1, len(idx)):
        d, dp = idx[i], idx[i - 1]
        tickers = sorted(memsets.get(d, set()) & set(close.columns))
        if len(tickers) < 50:
            continue
        prev = close_f.loc[dp, tickers]
        now = close_f.loc[d, tickers]
        r_now = (now / prev - 1.0).dropna()
        r_now = r_now[np.isfinite(r_now)]
        if len(r_now) < 50:
            continue
        row = {"date": d, "MKT": float(r_now.mean())}
        row["SMB"] = ls(size.loc[d] if len(size) else pd.Series(dtype=float), r_now, long_hi=False)   # long small
        row["HML"] = ls(bp.loc[d] if len(bp) else pd.Series(dtype=float), r_now, long_hi=True)
        row["RMW"] = ls(roe.loc[d] if len(roe) else pd.Series(dtype=float), r_now, long_hi=True)
        row["CMA"] = ls(ta_growth.loc[d] if len(ta_growth) else pd.Series(dtype=float), r_now, long_hi=False)  # long conservative (low asset growth)
        row["MOM"] = ls(mom_f.loc[d] if len(mom_f) else pd.Series(dtype=float), r_now, long_hi=True)
        row["STR"] = ls(strbase.loc[d] if len(strbase) else pd.Series(dtype=float), r_now, long_hi=False)      # long losers
        out.append(row)
    return pd.DataFrame(out).set_index("date")


def liquidity_terciles(pred: pd.DataFrame, dollar_vol: pd.DataFrame,
                       cost_cfg: dict) -> pd.DataFrame:
    """R2.5 — IC and REALIZED net alpha by 20d-dollar-volume tercile at
    ADV-scaled cost: cost_bps = base + k / ADV_millions per name (config params).

    pred must carry (date,ticker,pred,label_rank,fwd_ret). Net alpha per
    tercile: weekly long top-decile / short bottom-decile equal-weight within
    the tercile; turnover is REALIZED week-over-week membership change of the
    two legs; cost charges each traded name at its own ADV-scaled rate.
    """
    df = pred.copy()
    dv = dollar_vol.stack().rename("dv")
    dv.index.names = ["date", "ticker"]
    df = df.merge(dv.reset_index(), on=["date", "ticker"], how="left")
    df["tercile"] = df.groupby("date")["dv"].transform(
        lambda s: pd.qcut(s.rank(method="first"), 3, labels=[1, 2, 3]))
    base = cost_cfg.get("base_bps", 5.0)
    k = cost_cfg.get("k_bps_adv_millions", 50.0)

    rows = []
    for t in [1, 2, 3]:
        sub = df[df["tercile"] == t]
        ic = weekly_ic(sub[["date", "ticker", "pred", "label_rank"]].dropna())
        adv_map = (sub["dv"] / 1e6)
        adv_m = adv_map.mean()
        cost_bps = base + k / max(adv_m, 0.1)

        # realized long/short book within the tercile
        positions: dict[str, float] = {}
        weekly = []
        for d, g in sub.groupby("date"):
            g = g.dropna(subset=["pred", "fwd_ret", "dv"])
            if len(g) < 30:
                continue
            n = max(3, len(g) // 10)
            hi = g.nlargest(n, "pred")
            lo = g.nsmallest(n, "pred")
            target = {}
            for _, r in hi.iterrows():
                target[r["ticker"]] = 1.0 / n
            for _, r in lo.iterrows():
                target[r["ticker"]] = target.get(r["ticker"], 0.0) - 1.0 / n
            gross = sum(w * g.set_index("ticker")["fwd_ret"].get(tk, 0.0)
                        for tk, w in target.items() if tk in positions or True)
            # realized cost: traded notional per name x its own ADV-scaled rate
            allt = set(positions) | set(target)
            cost = 0.0
            turnover = 0.0
            dv_d = g.set_index("ticker")["dv"] / 1e6
            for tk in allt:
                traded = abs(target.get(tk, 0.0) - positions.get(tk, 0.0))
                turnover += traded
                rate = (base + k / max(dv_d.get(tk, adv_m), 0.1)) / 1e4
                cost += traded * rate
            positions = {tk: w for tk, w in target.items() if abs(w) > 1e-12}
            net = gross - cost
            if np.isfinite(net):
                weekly.append({"date": d, "net": net, "gross": gross,
                               "cost": cost, "turnover": turnover})
        if weekly:
            wr = pd.Series([x["net"] for x in weekly],
                           index=pd.DatetimeIndex([x["date"] for x in weekly]))
            rows.append({"tercile": t, "ic": ic.mean(), "n_weeks": len(ic),
                         "adv_millions_mean": adv_m, "adv_cost_bps_side": cost_bps,
                         "net_alpha_mean": float(wr.mean()),
                         "net_alpha_nw_t": float(nw_tstat(wr, 5)) if len(wr) > 8 else np.nan,
                         "net_alpha_n_weeks": int(len(wr)),
                         "gross_alpha_mean": float(np.mean([x["gross"] for x in weekly])),
                         "turnover_wk_mean": float(np.mean([x["turnover"] for x in weekly]))})
        else:
            rows.append({"tercile": t, "ic": ic.mean(), "n_weeks": len(ic),
                         "adv_millions_mean": adv_m, "adv_cost_bps_side": cost_bps})
    return pd.DataFrame(rows)


# ---------- R2.6 — failure modes, turnover distribution, jackknife stability ----------

def turnover_distribution(weekly: pd.DataFrame) -> dict:
    """R2.6 — traded-notional turnover distribution of the weekly book."""
    if weekly is None or not len(weekly) or "turnover" not in weekly:
        return {}
    t = weekly["turnover"].astype(float)
    out = {"mean": float(t.mean()), "p10": float(t.quantile(0.10)),
           "p50": float(t.quantile(0.50)), "p90": float(t.quantile(0.90)),
           "max": float(t.max()), "n_weeks": int(len(t))}
    if "cost" in weekly:
        c = weekly["cost"].astype(float) * 1e4
        out.update({"cost_bps_mean": float(c.mean()), "cost_bps_p90": float(c.quantile(0.90)),
                    "cost_bps_max": float(c.max())})
    return out


def jackknife_ic(pred: pd.DataFrame, label_col: str = "label_rank") -> dict:
    """R2.6 — leave-one-year-out IC stability: recompute mean weekly IC
    dropping one calendar year at a time."""
    df = pred.copy()
    df["year"] = pd.to_datetime(df["date"]).dt.year
    years = sorted(df["year"].unique())
    full = weekly_ic(df.drop(columns=["year"]), label_col=label_col).mean()
    loo = {}
    for y in years:
        sub = df[df["year"] != y]
        loo[int(y)] = float(weekly_ic(sub[["date", "ticker", "pred", label_col]].dropna(),
                                      label_col=label_col).mean())
    vals = pd.Series(loo)
    return {"ic_full": float(full), "leave_one_year_out": loo,
            "loo_min": float(vals.min()) if len(vals) else np.nan,
            "loo_max": float(vals.max()) if len(vals) else np.nan,
            "loo_std": float(vals.std()) if len(vals) > 1 else np.nan,
            "sign_consistent": bool((vals > 0).all() or (vals < 0).all()) if len(vals) else None}


def failure_modes(pred: pd.DataFrame, weekly: pd.DataFrame | None,
                  label_col: str = "label_rank") -> dict:
    """R2.6 — failure-mode enumeration: worst-IC weeks, negative-IC share,
    decile inversion frequency, net-book max drawdown."""
    out = {}
    ic = weekly_ic(pred, label_col=label_col)
    if len(ic):
        out["ic_negative_week_share"] = float((ic < 0).mean())
        worst = ic.nsmallest(5)
        out["worst_ic_weeks"] = {str(d.date()): float(v) for d, v in worst.items()}
        # decile inversion frequency: weeks where bottom decile outperforms top
        inv = 0
        n_dec = 0
        for d, g in pred.groupby("date"):
            gg = g.dropna(subset=["pred", "fwd_ret"])
            if len(gg) < 40:
                continue
            n = max(3, len(gg) // 10)
            hi = gg.nlargest(n, "pred")["fwd_ret"].mean()
            lo = gg.nsmallest(n, "pred")["fwd_ret"].mean()
            if np.isfinite(hi) and np.isfinite(lo):
                n_dec += 1
                inv += int(lo > hi)
        out["decile_inversion_share"] = float(inv / n_dec) if n_dec else np.nan
        out["decile_inversion_n_weeks"] = int(n_dec)
    if weekly is not None and len(weekly) and "ret" in weekly:
        cum = (1 + weekly["ret"].astype(float)).cumprod()
        dd = (cum / cum.cummax() - 1.0).min()
        out["net_book_max_drawdown"] = float(dd)
        out["net_book_worst_week"] = float(weekly["ret"].min())
    return out
