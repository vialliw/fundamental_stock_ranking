"""P4.1 R5 — pre-registered experiments A/B/C with operationalized gates.

Gates are evaluated on validation folds only (2017-2024 walk-forward). The
locked holdout (2025-26) is touched at most once per the R5.5 hierarchy.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .verify import weekly_ic, nw_tstat


# ---------- Experiment B: PCA residuals + OU/AR(1) s-scores ----------

def pca_residuals(ret: pd.DataFrame, n_factors: int) -> pd.DataFrame:
    """Eigenportfolio residualization: remove the first n_factors PCs of the
    return correlation structure (rolling, fitted on trailing window).

    ret: date x ticker daily returns. Returns date x ticker residuals.
    Rolling 120d covariance, recomputed every 5 days for tractability.
    """
    W = 120
    out = pd.DataFrame(np.nan, index=ret.index, columns=ret.columns)
    dates = ret.index
    for end in range(W, len(dates), 5):
        win = ret.iloc[end - W:end]
        valid = win.columns[win.notna().sum() >= W * 0.9]
        if len(valid) < n_factors + 10:
            continue
        X = win[valid].fillna(0.0).to_numpy()
        mu = X.mean(axis=0)
        Xc = X - mu
        # rank of the 120d-window covariance is at most W-1 — extract the top
        # eigenvectors from the thin SVD of Xc (T x N) instead of eigh on the
        # N x N covariance: O(T^2 N) instead of O(N^3), ~100x faster here
        U, sv, Vt = np.linalg.svd(Xc, full_matrices=False)
        top = Vt[-n_factors:].T  # N x n_factors principal directions
        # residualize each day in [end, end+5)
        for d in range(end, min(end + 5, len(dates))):
            r = ret.iloc[d][valid].fillna(0.0).to_numpy() - mu
            beta = top.T @ r
            resid = r - top @ beta
            out.iloc[d, out.columns.get_indexer(valid)] = resid
    return out


def ou_sscores(resid: pd.DataFrame, ar1_window: int) -> pd.DataFrame:
    """AR(1) fit on the cumulative residual -> s-score per (date, ticker).

    cum = cumulative sum of residuals over ar1_window; fit x_t = a + b x_{t-1};
    kappa = -log(b) (b in (0,1)); s = (x_t - equilibrium) / sigma_eq where
    equilibrium = a/(1-b), sigma_eq = resid_std / sqrt(1 - b^2).
    Half-life = ln2/kappa reported via the s-score frame attrs.
    """
    cum = resid.rolling(ar1_window, min_periods=ar1_window).sum()
    x = cum
    xl = cum.shift(1)
    rows = {}
    # vectorized per-column rolling AR(1): compute per ticker over the window end
    s_frames = {}
    xy = (x * xl).rolling(ar1_window, min_periods=ar1_window).mean()
    xx = (xl * xl).rolling(ar1_window, min_periods=ar1_window).mean()
    xm = x.rolling(ar1_window, min_periods=ar1_window).mean()
    xlm = xl.rolling(ar1_window, min_periods=ar1_window).mean()
    with np.errstate(invalid="ignore", divide="ignore"):
        b = (xy - xm * xlm) / (xx - xlm ** 2)
        a = xm - b * xlm
    valid = (b > 0) & (b < 1)
    eq = a / (1 - b).where(valid)
    e_resid = x - (a + b * xl)
    sig = e_resid.rolling(ar1_window, min_periods=ar1_window).std()
    sig_eq = sig / np.sqrt((1 - b ** 2).where(valid))
    s = ((x - eq) / sig_eq).where(valid)
    return -s   # negative convention: high positive s = overextended up = short signal


def simulate_ou_trades(fridays: pd.DatetimeIndex, ss_fri: pd.DataFrame,
                       lab5: pd.DataFrame, dv: pd.DataFrame, cost_cfg: dict,
                       entry_thr: float, groups: pd.Series | None = None,
                       entry_dates: pd.DatetimeIndex | None = None,
                       prices: pd.DataFrame | None = None,
                       position_weight: float = 0.01) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Experiment B OU trading simulation with exact week alignment.

    AM19(a): a position opened at formation Friday F first earns the label row
    dated F — the entry week after F — and then earns exactly each subsequent
    entry-week label through the Friday on which the exit decision is made.
    The previous implementation waited one Friday and therefore skipped the
    first holding week while potentially incorporating a post-exit week.

    ``fridays`` is the decision/valuation timeline.  ``entry_dates`` may be a
    subset on which NEW positions may open; exit decisions still occur on the
    full timeline.  This distinction is required by AM18 at the holdout
    boundary: a valid entry dated late-December must be allowed to realize its
    fully pre-holdout exit week even when that exit Friday is itself invalid
    as a new formation date.

    Returns ``(trades, weekly)``.  ``cost_bps`` on a round trip is the sum of
    the entry and exit side costs at that name's own ADV.  The weekly frame is
    the documented equal-notional research approximation used only for the
    R5.5 validation Sharpe comparison, not for the expectancy gate.
    """
    entry_allowed = (set(pd.DatetimeIndex(entry_dates)) if entry_dates is not None
                     else set(pd.DatetimeIndex(fridays)))
    lab_idx = lab5.set_index(["date", "ticker"])["fwd_ret"]
    base = cost_cfg.get("base_bps", 5.0)
    k = cost_cfg.get("k_bps_adv_millions", 50.0)

    def adv_m(d, t, default=10.0) -> float:
        try:
            v = dv.loc[d, t] / 1e6
        except Exception:
            v = np.nan
        return float(v) if np.isfinite(v) and v > 0 else default

    trades = []
    weekly_rows = []
    positions: dict[str, dict] = {}
    next_position_id = 1
    fridays = pd.DatetimeIndex(fridays)
    # AM21 metadata.  The OU research simulator has no certified portfolio
    # weights; ``position_weight`` is the explicit per-name weight assumption
    # (production passes portfolio.name_cap).  Raw price/ADV are resolved
    # causally so the retail repricer can compute exact share counts without
    # rerunning the trading simulation.
    last_adv_known: dict[str, float] = {}
    last_price_known: dict[str, float] = {}

    def _row_or_empty(frame, d):
        if frame is None:
            return pd.Series(dtype=float)
        try:
            return frame.loc[d]
        except Exception:
            return pd.Series(dtype=float)

    def _causal_market_rows(d):
        adv_row = _row_or_empty(dv, d) / 1e6
        adv_pos = adv_row[np.isfinite(adv_row) & (adv_row > 0)]
        for t, v in adv_pos.items():
            last_adv_known[t] = float(v)
        px_row = _row_or_empty(prices, d)
        px_pos = px_row[np.isfinite(px_row) & (px_row > 0)]
        for t, v in px_pos.items():
            last_price_known[t] = float(v)
        return adv_row, adv_pos, px_row

    def _event(d, t, signed_weight):
        adv_row, adv_pos, px_row = _causal_market_rows(d)
        adv_cur = float(adv_row.get(t, np.nan)) if len(adv_row) else np.nan
        if np.isfinite(adv_cur) and adv_cur > 0:
            adv_val, adv_src = adv_cur, "current"
        elif t in last_adv_known:
            adv_val, adv_src = last_adv_known[t], "last_known_own_adv"
        else:
            pos = adv_pos[np.isfinite(adv_pos) & (adv_pos > 0)]
            if len(pos):
                adv_val, adv_src = float(pos.min()), "universe_minimum"
            else:
                adv_val, adv_src = 0.1, "minimum_cost_floor"
        px_cur = float(px_row.get(t, np.nan)) if len(px_row) else np.nan
        if np.isfinite(px_cur) and px_cur > 0:
            px_val, px_src = px_cur, "current"
        elif t in last_price_known:
            px_val, px_src = last_price_known[t], "last_known_own_price"
        else:
            px_val, px_src = np.nan, "unavailable_price_conservative_cap"
        return {"ticker": t, "signed_weight": float(signed_weight),
                "price": float(px_val) if np.isfinite(px_val) else np.nan,
                "price_source": px_src, "adv_millions": float(adv_val),
                "adv_source": adv_src}

    for d in fridays:
        if d not in ss_fri.index:
            continue
        row = ss_fri.loc[d].dropna()
        if groups is not None:
            row = row[[t for t in row.index if (d, t) in groups.index]]
        sig = row[row.abs() > entry_thr]
        # Refresh trailing market-data memory every timeline week, not only on
        # trade events; otherwise a fallback at exit could use stale entry-week
        # data despite newer strictly-trailing observations.
        _causal_market_rows(d)
        wk_cost = 0.0
        wk_events = []
        pos_rets = []

        # First complete the week that has just elapsed for every already-open
        # position.  `ret_date` is the formation date of that completed week;
        # after applying it, the next unfinished week is dated today (d).
        for t in list(positions):
            pos = positions[t]
            rd = pos.get("ret_date", pos["entry_date"])
            r = lab_idx.get((rd, t), np.nan)
            if np.isfinite(r):
                pos["cum"] = (1 + pos["cum"]) * (1 + pos["sign"] * r) - 1
                pos_rets.append(pos["sign"] * r)
            pos["ret_date"] = d

        # Exit decisions use today's trailing s-score after the completed week
        # has been credited, never before it.
        for t in list(positions):
            cur_s = row.get(t, np.nan)
            if not np.isfinite(cur_s) or np.sign(cur_s) != -positions[t]["sign"] or abs(cur_s) < 0.2:
                side_bps = base + k / max(adv_m(d, t), 0.1)
                cost_bps = positions[t].get("entry_side_bps", side_bps) + side_bps
                exit_event = _event(d, t, -positions[t]["sign"] * position_weight)
                entry_event = positions[t].get("entry_event", {})
                exit_event.update({
                    "leg": "exit",
                    "position_id": positions[t].get("position_id"),
                    "entry_price": entry_event.get("price", np.nan),
                    "entry_date": positions[t].get("entry_date"),
                })
                trades.append({"ticker": t, "exit_date": d,
                               "entry_date": positions[t].get("entry_date"),
                               "position_id": positions[t].get("position_id"),
                               "gross_bps": positions[t]["cum"] * 1e4,
                               "net_bps": positions[t]["cum"] * 1e4 - cost_bps,
                               "cost_bps": cost_bps,
                               "entry_signed_weight": entry_event.get("signed_weight"),
                               "exit_signed_weight": exit_event["signed_weight"],
                               "entry_price": entry_event.get("price", np.nan),
                               "exit_price": exit_event["price"],
                               "entry_adv_millions": entry_event.get("adv_millions", np.nan),
                               "exit_adv_millions": exit_event["adv_millions"],
                               "entry_adv_source": entry_event.get("adv_source"),
                               "exit_adv_source": exit_event["adv_source"],
                               "entry_price_source": entry_event.get("price_source"),
                               "exit_price_source": exit_event["price_source"]})
                wk_cost += side_bps / 1e4
                wk_events.append(exit_event)
                del positions[t]

        # New positions are entered after today's close/formation decision;
        # their first return is the label dated today, realized by next Friday.
        for t, s in sig.items():
            if t not in positions and d in entry_allowed:
                side_bps = base + k / max(adv_m(d, t), 0.1)
                wk_cost += side_bps / 1e4
                sign = -np.sign(s)
                entry_event = _event(d, t, sign * position_weight)
                entry_event.update({"leg": "entry", "position_id": next_position_id})
                wk_events.append(entry_event)
                positions[t] = {"sign": sign, "entry_date": d,
                                "ret_date": d, "cum": 0.0,
                                "entry_side_bps": side_bps,
                                "entry_event": entry_event,
                                "position_id": next_position_id}
                next_position_id += 1

        n_open = max(len(positions), 1)
        gross = float(np.mean(pos_rets)) if pos_rets else 0.0
        weekly_rows.append({"date": d, "ret_gross": gross, "cost": wk_cost / n_open,
                            "cost_2x": 2.0 * wk_cost / n_open,
                            "n_open": int(len(positions)),
                            "cost_events": wk_events})

    # Force-close residual positions at the final simulated Friday.  No extra
    # forward week is invented for them.
    if len(fridays) and positions:
        d = fridays[-1]
        n_force = max(len(positions), 1)
        forced_events = []
        forced_cost = 0.0
        for t in list(positions):
            side_bps = base + k / max(adv_m(d, t), 0.1)
            cost_bps = positions[t].get("entry_side_bps", side_bps) + side_bps
            exit_event = _event(d, t, -positions[t]["sign"] * position_weight)
            entry_event = positions[t].get("entry_event", {})
            exit_event.update({
                "leg": "exit",
                "position_id": positions[t].get("position_id"),
                "entry_price": entry_event.get("price", np.nan),
                "entry_date": positions[t].get("entry_date"),
            })
            forced_events.append(exit_event)
            forced_cost += side_bps / 1e4
            trades.append({"ticker": t, "exit_date": d,
                           "entry_date": positions[t].get("entry_date"),
                           "position_id": positions[t].get("position_id"),
                           "gross_bps": positions[t]["cum"] * 1e4,
                           "net_bps": positions[t]["cum"] * 1e4 - cost_bps,
                           "cost_bps": cost_bps,
                           "entry_signed_weight": entry_event.get("signed_weight"),
                           "exit_signed_weight": exit_event["signed_weight"],
                           "entry_price": entry_event.get("price", np.nan),
                           "exit_price": exit_event["price"],
                           "entry_adv_millions": entry_event.get("adv_millions", np.nan),
                           "exit_adv_millions": exit_event["adv_millions"],
                           "entry_adv_source": entry_event.get("adv_source"),
                           "exit_adv_source": exit_event["adv_source"],
                           "entry_price_source": entry_event.get("price_source"),
                           "exit_price_source": exit_event["price_source"]})
        # Terminal liquidations are real trades.  Include them in the final
        # weekly cost approximation as well as in the round-trip tape.
        if weekly_rows:
            weekly_rows[-1]["cost"] = float(weekly_rows[-1].get("cost", 0.0)) + forced_cost / n_force
            weekly_rows[-1]["cost_2x"] = float(weekly_rows[-1].get("cost_2x", 0.0)) + 2.0 * forced_cost / n_force
            weekly_rows[-1].setdefault("cost_events", []).extend(forced_events)
        positions = {}
    return pd.DataFrame(trades), pd.DataFrame(weekly_rows)


ADV_FALLBACK_COUNT_KEYS = (
    "last_known_own_adv",
    "current_tercile_minimum",
    "universe_minimum",
    "minimum_cost_floor",
)

RETAIL_DEFAULTS = {
    "enabled": False,
    "book_size_dollars": 250000.0,
    "spread_s0": 0.5,
    "spread_s1": 17.0,
    # v13.2: IBKR Fixed commission is exchange/clearing inclusive, while SEC
    # and FINRA TAF are sell-side pass-throughs and CAT is a both-side pass-through.
    "sec_fee_rate": 0.0000206,
    "taf_per_share": 0.000166,
    "cat_per_share": 0.000003,
}


def retail_settings(cfg: dict | None = None, overrides: dict | None = None) -> dict:
    """Resolved AM21 retail-cost settings (defaults + config + explicit overrides)."""
    out = dict(RETAIL_DEFAULTS)
    if cfg:
        out.update({k: v for k, v in (cfg.get("retail", {}) or {}).items() if v is not None})
    if overrides:
        out.update({k: v for k, v in overrides.items() if v is not None})
    out["book_size_dollars"] = float(out.get("book_size_dollars", 250000.0))
    out["spread_s0"] = float(out.get("spread_s0", 0.5))
    out["spread_s1"] = float(out.get("spread_s1", 17.0))
    out["sec_fee_rate"] = float(out.get("sec_fee_rate", 0.0000206))
    out["taf_per_share"] = float(out.get("taf_per_share", 0.000166))
    out["cat_per_share"] = float(out.get("cat_per_share", 0.000003))
    return out


def selected_cost_model(cfg: dict | None) -> str:
    """Config cost-model selector: ``retail`` when enabled, otherwise legacy institutional."""
    cm = (cfg or {}).get("cost_model", {}) or {}
    sel = cm.get("model", cm.get("selector", cm.get("type")))
    if sel is not None:
        sel = str(sel).lower()
        if sel not in ("retail", "institutional"):
            raise ValueError(f"unsupported cost model selector {sel!r}")
        return sel
    return "retail" if (cfg or {}).get("retail", {}).get("enabled", False) else "institutional"


def ibkr_fixed_commission(notional_usd: float, price: float) -> tuple[float, float]:
    """Exact IBKR Fixed commission and share count for one trade.

    ``commission_usd = min(max(1.00, 0.005*shares), 0.01*notional)`` with
    ``shares = notional/price``.  Returns ``(commission_usd, shares)``.
    """
    notional = abs(float(notional_usd))
    px = float(price)
    if notional <= 0:
        return 0.0, 0.0
    if not np.isfinite(px) or px <= 0:
        raise ValueError("positive finite price is required for exact share-count commission")
    shares = notional / px
    commission = min(max(1.00, 0.005 * shares), 0.01 * notional)
    return float(commission), float(shares)


def half_spread_bps(adv_millions: float, retail_cfg: dict | None = None) -> float:
    """AM21 liquidity-scaled half-spread proxy, in bps per side."""
    r = retail_settings(overrides=retail_cfg or {})
    adv = float(adv_millions)
    if not np.isfinite(adv) or adv <= 0:
        adv = 0.1
    return float(r["spread_s0"] + r["spread_s1"] / np.sqrt(max(adv, 1e-12)))


def _positive_float(x) -> float:
    try:
        v = float(x)
    except Exception:
        return np.nan
    return v if np.isfinite(v) and v > 0 else np.nan


def _resolve_adv_millions(ticker: str, adv_millions: pd.Series,
                          fallback_adv: float | None,
                          last_known_adv: dict[str, float] | pd.Series | None,
                          counts: dict[str, int]) -> tuple[float, str]:
    """Shared AM19/AM21 missing-ADV hierarchy.

    Order: current own ADV; strictly-trailing last-known own ADV supplied by
    caller; supplied current-tercile minimum; contemporaneous universe minimum;
    finally the conservative 0.1MM floor.  The returned source is ``current``
    or one of ADV_FALLBACK_COUNT_KEYS.
    """
    adv = pd.Series(adv_millions, dtype=float)
    pos = adv[np.isfinite(adv) & (adv > 0)]
    universe_min = float(pos.min()) if len(pos) else np.nan
    if last_known_adv is None:
        last_known_adv = {}
    a = _positive_float(adv.get(ticker, np.nan))
    if np.isfinite(a):
        return a, "current"
    own = _positive_float((last_known_adv.get(ticker, np.nan)
                           if hasattr(last_known_adv, "get") else np.nan))
    if np.isfinite(own):
        counts["last_known_own_adv"] += 1
        return own, "last_known_own_adv"
    fb = _positive_float(fallback_adv if fallback_adv is not None else np.nan)
    if np.isfinite(fb):
        counts["current_tercile_minimum"] += 1
        return fb, "current_tercile_minimum"
    if np.isfinite(universe_min):
        counts["universe_minimum"] += 1
        return universe_min, "universe_minimum"
    counts["minimum_cost_floor"] += 1
    return 0.1, "minimum_cost_floor"


def retail_event_cost_details(signed_weight: float, price: float, adv_millions: float,
                              retail_cfg: dict | None = None,
                              book_size_dollars: float | None = None,
                              shares: float | None = None) -> dict:
    """All-in AM21 retail cost for one signed portfolio-weight trade event.

    Positive signed weight is a buy/cover; negative is a sell/short sale.  SEC
    and TAF apply only to negative (sell-side) events; the CAT pass-through
    applies to both sides.  The 2x sensitivity field doubles commission+spread
    as AM21 specifies and leaves fixed regulatory pass-throughs at 1x.
    ``shares`` may supply an exact inventory count (AM22 OU accounting); when
    omitted it is recomputed as notional/price for ordinary one-off orders.
    """
    r = retail_settings(overrides=retail_cfg or {})
    if book_size_dollars is not None:
        r["book_size_dollars"] = float(book_size_dollars)
    book = float(r["book_size_dollars"])
    signed_weight = float(signed_weight)
    weight_abs = abs(signed_weight)
    notional = weight_abs * book
    if notional <= 0:
        return {"signed_weight": signed_weight, "weight_abs": 0.0, "notional_usd": 0.0,
                "shares": 0.0, "commission_usd": 0.0, "sec_fee_usd": 0.0,
                "taf_usd": 0.0, "cat_fee_usd": 0.0, "spread_usd": 0.0, "total_usd": 0.0,
                "total_2x_usd": 0.0, "commission_bps": 0.0, "spread_bps": 0.0,
                "regulatory_bps": 0.0, "total_bps": 0.0, "total_2x_bps": 0.0,
                "cost_return": 0.0, "cost_2x_return": 0.0, "is_sell": False}
    if shares is None:
        commission, shares = ibkr_fixed_commission(notional, price)
    else:
        shares = abs(float(shares))
        if not np.isfinite(shares) or shares < 0:
            raise ValueError("nonnegative finite inventory share count is required")
        commission = min(max(1.00, 0.005 * shares), 0.01 * notional) if notional > 0 else 0.0
    is_sell = signed_weight < 0
    sec = float(r["sec_fee_rate"]) * notional if is_sell else 0.0
    taf = float(r["taf_per_share"]) * shares if is_sell else 0.0
    cat = float(r["cat_per_share"]) * shares
    sp_bps = half_spread_bps(adv_millions, r)
    spread = notional * sp_bps / 1e4
    total = commission + sec + taf + cat + spread
    total2 = 2.0 * (commission + spread) + sec + taf + cat
    return {"signed_weight": signed_weight, "weight_abs": weight_abs,
            "notional_usd": notional, "shares": shares,
            "commission_usd": commission, "sec_fee_usd": sec, "taf_usd": taf,
            "cat_fee_usd": cat,
            "spread_usd": spread, "total_usd": total, "total_2x_usd": total2,
            "commission_bps": commission / notional * 1e4,
            "regulatory_bps": (sec + taf + cat) / notional * 1e4,
            "spread_bps": sp_bps, "total_bps": total / notional * 1e4,
            "total_2x_bps": total2 / notional * 1e4,
            "cost_return": total / book, "cost_2x_return": total2 / book,
            "is_sell": bool(is_sell)}


def retail_cost_for_trades_detailed(traded_notional: dict[str, float],
                                    price: pd.Series | dict,
                                    adv_millions: pd.Series | dict,
                                    retail_cfg: dict | None = None,
                                    fallback_adv: float | None = None,
                                    last_known_adv: dict[str, float] | pd.Series | None = None,
                                    last_known_price: dict[str, float] | pd.Series | None = None,
                                    positions: dict[str, float] | pd.Series | None = None,
                                    traded_detail: dict[str, dict] | None = None,
                                    book_size_dollars: float | None = None) -> tuple[float, dict]:
    """AM21 exact per-trade retail cost for one rebalance.

    ``traded_notional`` remains the legacy absolute signed-weight-change map.
    ``traded_detail`` may supply ``signed_change``, previous/new weights, and a
    trade-type classification; if signed detail is absent, the ambiguous absolute
    weight fail-closes to sell-side regulatory treatment and is audited.  Cost is
    returned in per-unit-book return terms;
    the audit carries exact dollars, bps, fallback usage, participation, and
    commission decomposition.  Missing prices use strictly-trailing own prices
    when supplied; if no price exists, the commission cap (1% of trade value)
    is charged conservatively and audited rather than silently treating the
    trade as free.
    """
    r = retail_settings(overrides=retail_cfg or {})
    if book_size_dollars is not None:
        r["book_size_dollars"] = float(book_size_dollars)
    book = float(r["book_size_dollars"])
    px_s = pd.Series(price, dtype=float)
    adv_s = pd.Series(adv_millions, dtype=float)
    counts = {key: 0 for key in ADV_FALLBACK_COUNT_KEYS}
    price_counts = {"current": 0, "last_known_own_price": 0,
                    "unavailable_price_conservative_cap": 0}
    commission_by_type: dict[str, float] = {}
    detail_rows = []
    totals = {"commission_usd": 0.0, "sec_fee_usd": 0.0, "taf_usd": 0.0,
              "cat_fee_usd": 0.0, "spread_usd": 0.0, "total_usd": 0.0, "total_2x_usd": 0.0}
    n_missing_adv = 0
    n_ambiguous_sign = 0
    max_participation = 0.0
    max_participation_ticker = None
    for t, traded in (traded_notional or {}).items():
        det = (traded_detail or {}).get(t, {}) if isinstance(traded_detail, dict) else {}
        sign_source = "signed_trade_detail"
        if "signed_change" in det and np.isfinite(float(det.get("signed_change", np.nan))):
            signed = float(det["signed_change"])
        else:
            # Legacy traded_notional is absolute.  Rather than silently treating
            # an unknown side as a buy (which would omit SEC/TAF), fail closed
            # to the conservative sell-side regulatory treatment and audit it.
            signed = -abs(float(traded))
            sign_source = "ambiguous_absolute_weight_conservative_sell"
            n_ambiguous_sign += 1
        adv, adv_source = _resolve_adv_millions(t, adv_s, fallback_adv, last_known_adv, counts)
        if adv_source != "current":
            n_missing_adv += 1
        px = _positive_float(px_s.get(t, np.nan))
        price_source = "current"
        if not np.isfinite(px):
            lp = (last_known_price or {})
            px = _positive_float(lp.get(t, np.nan) if hasattr(lp, "get") else np.nan)
            price_source = "last_known_own_price" if np.isfinite(px) else "unavailable_price_conservative_cap"
        price_counts[price_source] = price_counts.get(price_source, 0) + 1
        notional = abs(signed) * book
        if np.isfinite(px):
            ev = retail_event_cost_details(signed, px, adv, r, book)
        else:
            # Conservative fail-closed price fallback: charge the IBKR 1%-of-
            # value commission cap.  For sell-side TAF, estimate shares at the
            # universe minimum price ($5) rather than understating share count.
            shares = notional / 5.0
            commission = 0.01 * notional
            is_sell = signed < 0
            sec = float(r["sec_fee_rate"]) * notional if is_sell else 0.0
            taf = float(r["taf_per_share"]) * shares if is_sell else 0.0
            cat = float(r["cat_per_share"]) * shares
            sp_bps = half_spread_bps(adv, r)
            spread = notional * sp_bps / 1e4
            total = commission + sec + taf + cat + spread
            total2 = 2.0 * (commission + spread) + sec + taf + cat
            ev = {"signed_weight": signed, "weight_abs": abs(signed),
                  "notional_usd": notional, "shares": shares,
                  "commission_usd": commission, "sec_fee_usd": sec,
                  "taf_usd": taf, "cat_fee_usd": cat,
                  "spread_usd": spread, "total_usd": total,
                  "total_2x_usd": total2,
                  "commission_bps": commission / notional * 1e4 if notional else 0.0,
                  "regulatory_bps": (sec + taf + cat) / notional * 1e4 if notional else 0.0,
                  "spread_bps": sp_bps,
                  "total_bps": total / notional * 1e4 if notional else 0.0,
                  "total_2x_bps": total2 / notional * 1e4 if notional else 0.0,
                  "cost_return": total / book, "cost_2x_return": total2 / book,
                  "is_sell": bool(is_sell)}
        trade_type = det.get("trade_type")
        if not trade_type:
            prev = float(det.get("previous_weight", 0.0) or 0.0)
            target = float(det.get("target_weight", det.get("new_weight", signed)) or 0.0)
            if abs(prev) < 1e-14:
                trade_type = "entry"
            elif abs(target) < 1e-14:
                trade_type = "exit"
            elif np.sign(prev) != np.sign(target):
                trade_type = "reversal"
            else:
                trade_type = "partial_adjustment"
        ev["ticker"] = t
        ev["trade_type"] = trade_type
        ev["sign_source"] = sign_source
        ev["adv_millions"] = adv
        ev["adv_source"] = adv_source
        ev["price"] = px if np.isfinite(px) else np.nan
        ev["price_source"] = price_source
        detail_rows.append(ev)
        commission_by_type[trade_type] = commission_by_type.get(trade_type, 0.0) + ev["commission_usd"]
        for key in totals:
            totals[key] += float(ev.get(key, 0.0))
        # AM21(c): participation is position dollars / daily dollar-volume
        # dollars.  Use the larger of pre/post position when available; absent
        # position state, the traded weight itself is the conservative proxy.
        pos_weight = np.nan
        if positions is not None and hasattr(positions, "get"):
            try:
                pos_val = abs(float(positions.get(t, np.nan)))
                pos_weight = pos_val if np.isfinite(pos_val) and pos_val > 0 else np.nan
            except Exception:
                pos_weight = np.nan
        prev_abs = abs(float(det.get("previous_weight", np.nan)))
        new_abs = abs(float(det.get("new_weight", np.nan)))
        candidates = [x for x in [pos_weight, prev_abs, new_abs, abs(signed)] if np.isfinite(x)]
        pw = max(candidates) if candidates else abs(signed)
        if adv > 0:
            part = (pw * book) / (adv * 1e6)
            if np.isfinite(part) and part > max_participation:
                max_participation = float(part)
                max_participation_ticker = t
    commission_total = totals["commission_usd"]
    partial_comm = commission_by_type.get("partial_adjustment", 0.0)
    entry_exit_comm = sum(v for k, v in commission_by_type.items() if k != "partial_adjustment")
    audit = {
        "n_traded_names": len(traded_notional or {}),
        "book_size_dollars": book,
        **totals,
        "total_cost_return": totals["total_usd"] / book if book else np.nan,
        "total_cost_2x_return": totals["total_2x_usd"] / book if book else np.nan,
        "n_missing_adv": int(n_missing_adv),
        "n_ambiguous_sign_conservative_sell": int(n_ambiguous_sign),
        "fallback_counts": counts,
        "fallback_uses": int(sum(counts.values())),
        "price_fallback_counts": price_counts,
        "max_participation": float(max_participation),
        "max_participation_ticker": max_participation_ticker,
        "participation_pass": bool(len(traded_notional or {}) > 0 and max_participation < 0.01),
        "commission_by_type_usd": commission_by_type,
        "commission_share_partial_adjustment": (partial_comm / commission_total if commission_total else np.nan),
        "commission_share_full_rebalance": (entry_exit_comm / commission_total if commission_total else np.nan),
        "commission_decomposition_definition": (
            "partial_adjustment = nonzero existing position adjusted toward a same-sign nonzero target; "
            "full_rebalance = entries/exits/sign reversals/lifecycle trades in this operational decomposition"),
        "trades": detail_rows,
    }
    return float(totals["total_usd"] / book if book else 0.0), audit


def summarize_retail_cost_audits(audits: list[dict]) -> dict:
    """Aggregate per-week retail-cost audits without retaining every trade row."""
    audits = [a for a in (audits or []) if isinstance(a, dict)]
    out = {
        # Component audits may themselves be summaries (the production A/B/C
        # combined audit is one such re-aggregation).  Counting the list length
        # then collapses weeks of actual costing to the number of components
        # (the AM23 m1 "3 weeks" artifact).  Raw per-week/per-tape audits do
        # not carry n_costed_weeks and therefore count as one observation each;
        # pre-aggregated inputs contribute their underlying observation count.
        "n_costed_weeks": int(sum(int(a.get("n_costed_weeks", 1) or 0) for a in audits)),
        "n_traded_names": int(sum(a.get("n_traded_names", 0) for a in audits)),
        "commission_usd": float(sum(a.get("commission_usd", 0.0) for a in audits)),
        "sec_fee_usd": float(sum(a.get("sec_fee_usd", 0.0) for a in audits)),
        "taf_usd": float(sum(a.get("taf_usd", 0.0) for a in audits)),
        "cat_fee_usd": float(sum(a.get("cat_fee_usd", 0.0) for a in audits)),
        "spread_usd": float(sum(a.get("spread_usd", 0.0) for a in audits)),
        "total_usd": float(sum(a.get("total_usd", 0.0) for a in audits)),
        "fallback_uses": int(sum(a.get("fallback_uses", 0) for a in audits)),
        "n_ambiguous_sign_conservative_sell": int(sum(a.get("n_ambiguous_sign_conservative_sell", 0) for a in audits)),
        "fallback_counts": {key: int(sum((a.get("fallback_counts") or {}).get(key, 0) for a in audits))
                            for key in ADV_FALLBACK_COUNT_KEYS},
        "price_fallback_counts": {},
        "commission_by_type_usd": {},
    }
    for a in audits:
        for k, v in (a.get("price_fallback_counts") or {}).items():
            out["price_fallback_counts"][k] = int(out["price_fallback_counts"].get(k, 0)) + int(v)
        for k, v in (a.get("commission_by_type_usd") or {}).items():
            out["commission_by_type_usd"][k] = float(out["commission_by_type_usd"].get(k, 0.0)) + float(v)
    maxa = max(audits, key=lambda x: x.get("max_participation", 0.0), default={})
    out["max_participation"] = float(maxa.get("max_participation", 0.0))
    out["max_participation_ticker"] = maxa.get("max_participation_ticker")
    out["participation_pass"] = bool(out["n_traded_names"] > 0 and out["max_participation"] < 0.01)
    out["zero_impact_verdict"] = ("ZERO-IMPACT-PARTICIPATION-PASS" if out["participation_pass"]
                                  else "INVALID-IMPACT-UNVERIFIED")
    comm = out["commission_usd"]
    part = out["commission_by_type_usd"].get("partial_adjustment", 0.0)
    out["commission_share_partial_adjustment"] = part / comm if comm else np.nan
    out["commission_share_full_rebalance"] = (comm - part) / comm if comm else np.nan
    out["commission_decomposition_definition"] = (
        "partial_adjustment = nonzero existing position adjusted toward a same-sign nonzero target; "
        "full_rebalance = entries/exits/sign reversals/lifecycle trades in this operational decomposition")
    return out


def apply_book_cost_model(weekly: pd.DataFrame, prices: pd.DataFrame,
                          dollar_volume: pd.DataFrame, cfg: dict,
                          model: str | None = None) -> tuple[pd.DataFrame, dict]:
    """Apply either the legacy flat institutional book cost or AM21 retail cost.

    Positions/trades are cost-independent, so the same ``simulate_sw_with_trades``
    output can be repriced under either model.  Retail uses actual dollar
    notionals (weight x configured book size), raw executable prices, exact
    share counts, sell-side SEC/TAF, both-side CAT, and the ADV half-spread proxy.
    Returns a weekly frame with ``cost``, ``cost_2x`` and updated net ``ret`` plus an
    aggregate audit.
    """
    model = (model or selected_cost_model(cfg)).lower()
    out = weekly.copy()
    if model == "institutional":
        rate = float(cfg.get("portfolio", {}).get("cost_bps_per_side", 0.0)) / 1e4
        out["cost"] = out["turnover"].astype(float) * rate
        out["cost_2x"] = out["cost"] * 2.0
        out["ret"] = out["ret_gross"].astype(float) - out["cost"]
        return out, {"cost_model": "institutional_flat",
                     "cost_bps_per_side": float(cfg.get("portfolio", {}).get("cost_bps_per_side", 0.0))}
    if model != "retail":
        raise ValueError(f"unsupported book cost model {model!r}")
    r = retail_settings(cfg)
    adv_m = dollar_volume / 1e6
    adv_prior = adv_m.ffill().shift(1)
    px_prior = prices.ffill().shift(1)
    audits = []
    costs = []
    costs2 = []
    for _, row in out.iterrows():
        d = pd.Timestamp(row["date"])
        traded = row.get("traded_notional", {})
        if not isinstance(traded, dict):
            traded = {}
        detail = row.get("traded_detail", {})
        if not isinstance(detail, dict):
            detail = {}
        positions = row.get("positions", {})
        if not isinstance(positions, dict):
            positions = {}
        try:
            px_row = prices.loc[d]
            adv_row = adv_m.loc[d]
        except Exception:
            px_row = pd.Series(dtype=float)
            adv_row = pd.Series(dtype=float)
        try:
            lp = px_prior.loc[d].to_dict()
        except Exception:
            lp = {}
        try:
            la = adv_prior.loc[d].to_dict()
        except Exception:
            la = {}
        cost, audit = retail_cost_for_trades_detailed(
            traded, px_row, adv_row, r, last_known_adv=la, last_known_price=lp,
            positions=positions, traded_detail=detail)
        audits.append(audit)
        costs.append(cost)
        costs2.append(audit["total_cost_2x_return"])
    out["cost"] = costs
    out["cost_2x"] = costs2
    out["ret"] = out["ret_gross"].astype(float) - out["cost"]
    audit = summarize_retail_cost_audits(audits)
    audit["cost_model"] = "retail_ibkr_fixed_plus_half_spread"
    audit["book_size_dollars"] = r["book_size_dollars"]
    return out, audit


def reprice_ou_trades_retail(trades: pd.DataFrame, weekly: pd.DataFrame,
                             retail_cfg: dict | None = None,
                             position_weight: float = 0.01,
                             book_size_dollars: float | None = None,
                             ticket_dollars: float | None = None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Reprice Experiment B's cost-independent OU trades under AM22 retail costs.

    AM22(b): entry share inventory is fixed at entry-ticket dollars divided by
    the entry execution price in historical traded units; the exit liquidates
    exactly that inventory even though its dollar market value has moved.
    AM22(c): ``ticket_dollars`` is the retail choice variable.  If omitted,
    ``position_weight x book`` is retained only as the explicitly labelled
    cap-weight LOWER-BOUND comparison, never as a certified gate measurement.
    AM22(d): an exit and opposite-direction re-entry of the same name in the
    same session are one net order, so the nonlinear IBKR commission is charged
    once on the combined share count and allocated back to the two legs in
    proportion to shares.
    """
    r = retail_settings(overrides=retail_cfg or {})
    if book_size_dollars is not None:
        r["book_size_dollars"] = float(book_size_dollars)
    book = float(r["book_size_dollars"])
    cap_weight_ticket = abs(float(position_weight)) * book
    explicit_ticket = ticket_dollars is not None
    ticket = float(ticket_dollars) if explicit_ticket else float(cap_weight_ticket)
    if not np.isfinite(ticket) or ticket <= 0:
        raise ValueError("positive finite OU ticket_dollars is required")

    def _sign(x, default=1.0) -> float:
        try:
            v = float(x)
        except Exception:
            return float(default)
        if not np.isfinite(v) or v == 0.0:
            return float(default)
        return 1.0 if v > 0 else -1.0

    def _fallback_detail(direction: float, adv, notional: float, shares_est: float) -> dict:
        commission = 0.01 * notional
        is_sell = direction < 0
        sec = r["sec_fee_rate"] * notional if is_sell else 0.0
        taf = r["taf_per_share"] * shares_est if is_sell else 0.0
        cat = r["cat_per_share"] * shares_est
        adv_pos = _positive_float(adv)
        sp = half_spread_bps(adv_pos if np.isfinite(adv_pos) else 0.1, r)
        spread = notional * sp / 1e4
        total = commission + sec + taf + cat + spread
        total2 = 2.0 * (commission + spread) + sec + taf + cat
        return {"commission_usd": commission, "sec_fee_usd": sec, "taf_usd": taf,
                "cat_fee_usd": cat, "spread_usd": spread, "total_usd": total,
                "total_2x_usd": total2,
                "total_bps": total / notional * 1e4 if notional else 0.0,
                "total_2x_bps": total2 / notional * 1e4 if notional else 0.0,
                "cost_return": total / book, "cost_2x_return": total2 / book,
                "notional_usd": notional, "shares": shares_est, "is_sell": is_sell,
                "signed_weight": direction * notional / book,
                "weight_abs": notional / book, "spread_bps": sp,
                "commission_bps": commission / notional * 1e4 if notional else 0.0,
                "regulatory_bps": (sec + taf + cat) / notional * 1e4 if notional else 0.0}

    def _inventory_leg_detail(side: str, direction: float, price, adv,
                              entry_price=np.nan, inventory_override=np.nan) -> dict:
        """Cost one entry/exit leg with exact AM22 share inventory."""
        px = _positive_float(price)
        entry_px = _positive_float(entry_price)
        override = _positive_float(inventory_override)
        if side == "entry":
            if np.isfinite(override) and np.isfinite(px):
                # AM22(b): in a same-session reversal the flip carries the
                # existing share inventory through; it is not a fresh fixed-
                # dollar entry sized off the reversal price.
                inv_shares = override
                notional = inv_shares * px
            elif np.isfinite(px):
                notional = ticket
                inv_shares = ticket / px
            else:
                notional = ticket
                inv_shares = ticket / 5.0
        else:
            if np.isfinite(override):
                inv_shares = override
            elif np.isfinite(entry_px):
                inv_shares = ticket / entry_px
            elif np.isfinite(px):
                # Legacy tapes without entry-inventory metadata are degraded to
                # same-price inventory rather than silently inventing zero cost.
                inv_shares = ticket / px
            else:
                inv_shares = ticket / 5.0
            notional = inv_shares * px if np.isfinite(px) else ticket
        if np.isfinite(px):
            det = retail_event_cost_details(direction * notional / book, px,
                                            adv if np.isfinite(_positive_float(adv)) else 0.1,
                                            r, book, shares=inv_shares)
        else:
            det = _fallback_detail(direction, adv, notional, inv_shares)
        det["ticket_dollars"] = ticket
        det["inventory_shares"] = inv_shares
        det["unnetted_commission_usd"] = det["commission_usd"]
        return det

    def _refresh_commission(det: dict, commission: float) -> dict:
        old_total = float(det["total_usd"])
        old_comm = float(det["commission_usd"])
        noncomm = old_total - old_comm
        det["commission_usd"] = float(commission)
        det["total_usd"] = noncomm + float(commission)
        det["total_2x_usd"] = (2.0 * (float(commission) + float(det.get("spread_usd", 0.0)))
                               + float(det.get("sec_fee_usd", 0.0))
                               + float(det.get("taf_usd", 0.0))
                               + float(det.get("cat_fee_usd", 0.0)))
        notional = float(det.get("notional_usd", 0.0))
        det["commission_bps"] = float(commission) / notional * 1e4 if notional else 0.0
        det["total_bps"] = det["total_usd"] / notional * 1e4 if notional else 0.0
        det["total_2x_bps"] = det["total_2x_usd"] / notional * 1e4 if notional else 0.0
        det["cost_return"] = det["total_usd"] / book if book else 0.0
        det["cost_2x_return"] = det["total_2x_usd"] / book if book else 0.0
        return det

    tr = trades.copy()
    audits = []
    leg_details: dict[tuple, dict] = {}
    n_net_orders = 0
    net_savings = 0.0
    if len(tr):
        # First pass: exact entry inventory and inventory-liquidating exits.
        for idx, row in tr.iterrows():
            entry_dir = _sign(row.get("entry_signed_weight", position_weight), 1.0)
            exit_dir = _sign(row.get("exit_signed_weight", -entry_dir * position_weight), -entry_dir)
            en = _inventory_leg_detail(
                "entry", entry_dir, row.get("entry_price", np.nan),
                row.get("entry_adv_millions", np.nan))
            ex = _inventory_leg_detail(
                "exit", exit_dir, row.get("exit_price", np.nan),
                row.get("exit_adv_millions", np.nan),
                entry_price=row.get("entry_price", np.nan))
            en["side"] = "entry"; ex["side"] = "exit"
            en["adv_source"] = row.get("entry_adv_source"); ex["adv_source"] = row.get("exit_adv_source")
            en["price_source"] = row.get("entry_price_source"); ex["price_source"] = row.get("exit_price_source")
            leg_details[(idx, "entry")] = en
            leg_details[(idx, "exit")] = ex

        # AM22(d): pair same-name/same-session reversal exit+entry orders.
        entries: dict[tuple, list] = {}
        for idx, row in tr.iterrows():
            try:
                key = (row.get("ticker"), pd.Timestamp(row.get("entry_date")))
            except Exception:
                continue
            entries.setdefault(key, []).append(idx)
        used_entries = set()
        net_order_id = 0
        for idx, row in tr.iterrows():
            try:
                key = (row.get("ticker"), pd.Timestamp(row.get("exit_date")))
            except Exception:
                continue
            for jdx in entries.get(key, []):
                if jdx in used_entries or jdx == idx:
                    continue
                erow = tr.loc[jdx]
                old_pos_sign = _sign(row.get("entry_signed_weight", position_weight), 1.0)
                new_pos_sign = _sign(erow.get("entry_signed_weight", position_weight), 1.0)
                exit_det = leg_details[(idx, "exit")]
                entry_det = leg_details[(jdx, "entry")]
                order_exit = -1.0 if exit_det.get("is_sell") else 1.0
                order_entry = -1.0 if entry_det.get("is_sell") else 1.0
                if old_pos_sign == new_pos_sign or order_exit != order_entry:
                    continue
                sh1 = float(exit_det.get("inventory_shares", 0.0))
                if not (np.isfinite(sh1) and sh1 > 0):
                    continue
                # Reversal inventory carries through the flip: the re-entry
                # inherits exactly the closed share count, so long X -> short X
                # is one order for 2X shares (AM22(b)/(d)).
                entry_dir = _sign(erow.get("entry_signed_weight", position_weight), 1.0)
                entry_det = _inventory_leg_detail(
                    "entry", entry_dir, erow.get("entry_price", np.nan),
                    erow.get("entry_adv_millions", np.nan), inventory_override=sh1)
                entry_det["side"] = "entry"
                entry_det["adv_source"] = erow.get("entry_adv_source")
                entry_det["price_source"] = erow.get("entry_price_source")
                leg_details[(jdx, "entry")] = entry_det
                # The carried inventory remains the position inventory until
                # that re-entered position itself exits.
                exit_j_dir = _sign(erow.get("exit_signed_weight", -entry_dir * position_weight), -entry_dir)
                exit_j_det = _inventory_leg_detail(
                    "exit", exit_j_dir, erow.get("exit_price", np.nan),
                    erow.get("exit_adv_millions", np.nan), inventory_override=sh1)
                exit_j_det["side"] = "exit"
                exit_j_det["adv_source"] = erow.get("exit_adv_source")
                exit_j_det["price_source"] = erow.get("exit_price_source")
                leg_details[(jdx, "exit")] = exit_j_det
                sh2 = float(entry_det.get("inventory_shares", 0.0))
                combined_shares = sh1 + sh2
                combined_notional = float(exit_det.get("notional_usd", 0.0)) + float(entry_det.get("notional_usd", 0.0))
                combined_commission = min(max(1.00, 0.005 * combined_shares), 0.01 * combined_notional)
                prior_commission = float(exit_det["commission_usd"]) + float(entry_det["commission_usd"])
                c1 = combined_commission * sh1 / combined_shares
                c2 = combined_commission * sh2 / combined_shares
                _refresh_commission(exit_det, c1)
                _refresh_commission(entry_det, c2)
                net_order_id += 1
                n_net_orders += 1
                net_savings += prior_commission - combined_commission
                for det in [exit_det, entry_det]:
                    det["reversal_net_order"] = True
                    det["reversal_net_order_id"] = net_order_id
                    det["reversal_net_shares"] = combined_shares
                    det["reversal_net_notional_usd"] = combined_notional
                used_entries.add(jdx)
                break

        # Second pass: write round-trip economics and per-trade audit rows.
        for idx, row in tr.iterrows():
            side_details = [leg_details[(idx, "entry")], leg_details[(idx, "exit")]]
            # AM23/M1: round-trip cost is a dollar amount divided once by the
            # position's entry capital.  Summing per-leg bps is dimensionally
            # wrong when exit market value differs from entry capital (for
            # example $1+$1 commission on a $2,500 ticket is exactly 8.0bps
            # whether the exit value is $2,750 or $2,250).  Leg-level
            # ``total_bps`` remains a diagnostic normalized by that leg's own
            # market value, but it is never the round-trip aggregation basis.
            entry_capital = float(side_details[0].get("notional_usd", 0.0))
            if not np.isfinite(entry_capital) or entry_capital <= 0:
                entry_capital = float(ticket)
            entry_cost_usd = float(side_details[0]["total_usd"])
            exit_cost_usd = float(side_details[1]["total_usd"])
            cost_bps = (entry_cost_usd + exit_cost_usd) / entry_capital * 1e4
            gross_bps = float(row.get("gross_bps", row.get("net_bps", 0.0) + row.get("cost_bps", 0.0)))
            tr.loc[idx, "cost_bps"] = cost_bps
            tr.loc[idx, "net_bps"] = gross_bps - cost_bps
            tr.loc[idx, "entry_cost_bps"] = entry_cost_usd / entry_capital * 1e4
            tr.loc[idx, "exit_cost_bps"] = exit_cost_usd / entry_capital * 1e4
            tr.loc[idx, "entry_capital_usd"] = entry_capital
            tr.loc[idx, "entry_commission_usd"] = side_details[0]["commission_usd"]
            tr.loc[idx, "exit_commission_usd"] = side_details[1]["commission_usd"]
            tr.loc[idx, "entry_spread_bps"] = side_details[0]["spread_bps"]
            tr.loc[idx, "exit_spread_bps"] = side_details[1]["spread_bps"]
            tr.loc[idx, "ticket_dollars"] = ticket
            tr.loc[idx, "entry_shares"] = side_details[0]["inventory_shares"]
            tr.loc[idx, "exit_shares"] = side_details[1]["inventory_shares"]
            tr.loc[idx, "entry_notional_usd"] = side_details[0]["notional_usd"]
            tr.loc[idx, "exit_notional_usd"] = side_details[1]["notional_usd"]
            tr.loc[idx, "reversal_net_order"] = bool(side_details[0].get("reversal_net_order") or
                                                     side_details[1].get("reversal_net_order"))
            price_keys = ["current", "last_known_own_price", "unavailable_price_conservative_cap"]
            part_vals = []
            for x in side_details:
                av = _positive_float(row.get(f"{x['side']}_adv_millions", np.nan))
                if not np.isfinite(av):
                    av = 0.1
                part_vals.append(float(x["notional_usd"]) / (av * 1e6))
            audits.append({"n_traded_names": 2,
                           "commission_usd": sum(x["commission_usd"] for x in side_details),
                           "sec_fee_usd": sum(x["sec_fee_usd"] for x in side_details),
                           "taf_usd": sum(x["taf_usd"] for x in side_details),
                           "cat_fee_usd": sum(x.get("cat_fee_usd", 0.0) for x in side_details),
                           "spread_usd": sum(x["spread_usd"] for x in side_details),
                           "total_usd": sum(x["total_usd"] for x in side_details),
                           "fallback_counts": {key: int(sum(x.get("adv_source") == key for x in side_details))
                                                for key in ADV_FALLBACK_COUNT_KEYS},
                           "fallback_uses": int(sum(x.get("adv_source") in ADV_FALLBACK_COUNT_KEYS for x in side_details)),
                           "price_fallback_counts": {key: int(sum(x.get("price_source") == key for x in side_details))
                                                      for key in price_keys},
                           "commission_by_type_usd": {"full_rebalance": sum(x["commission_usd"] for x in side_details)},
                           "max_participation": max(part_vals) if part_vals else 0.0,
                           "max_participation_ticker": row.get("ticker")})

    wk = weekly.copy()
    weekly_net_orders = 0
    if len(wk):
        costs = []
        costs2 = []
        inventory_by_position: dict[object, float] = {}
        entry_capital_by_position: dict[object, float] = {}
        for _, row in wk.iterrows():
            n_open = max(int(row.get("n_open", 1) or 1), 1)
            events = []
            for ev in (row.get("cost_events", []) or []):
                side = ev.get("leg") or ("exit" if _sign(ev.get("signed_weight", 1.0)) < 0 else "entry")
                direction = _sign(ev.get("signed_weight", 1.0), 1.0)
                pid = ev.get("position_id")
                carry = inventory_by_position.get(pid, np.nan) if side == "exit" and pid is not None else np.nan
                capital_carry = (entry_capital_by_position.get(pid, np.nan)
                                 if side == "exit" and pid is not None else np.nan)
                det = _inventory_leg_detail(
                    side, direction, ev.get("price", np.nan),
                    ev.get("adv_millions", 0.1),
                    entry_price=ev.get("entry_price", ev.get("price", np.nan)),
                    inventory_override=carry)
                if side == "entry":
                    # Entry capital is the dollar value of the inventory at
                    # formation.  It equals the explicit ticket for a fresh
                    # entry and the carried inventory's market value for a
                    # reversal re-entry.
                    entry_capital = _positive_float(det.get("notional_usd", np.nan))
                    if not np.isfinite(entry_capital):
                        entry_capital = float(ticket)
                    det["entry_capital_usd"] = float(entry_capital)
                else:
                    entry_capital = _positive_float(capital_carry)
                    if not np.isfinite(entry_capital):
                        # Legacy/incomplete tapes lack position-id lineage in
                        # some rows; the explicit ticket is the conservative
                        # fixed-entry-capital fallback, never the exit market value.
                        entry_capital = float(ticket)
                    det["entry_capital_usd"] = float(entry_capital)
                if side == "exit" and pid is not None:
                    inventory_by_position.pop(pid, None)
                    entry_capital_by_position.pop(pid, None)
                elif side == "entry" and pid is not None:
                    inventory_by_position[pid] = float(det.get("inventory_shares", np.nan))
                    entry_capital_by_position[pid] = float(det["entry_capital_usd"])
                det["ticker"] = ev.get("ticker")
                det["leg"] = side
                det["position_id"] = ev.get("position_id")
                det["event_price"] = ev.get("price", np.nan)
                det["event_adv_millions"] = ev.get("adv_millions", 0.1)
                events.append(det)
            # Net one exit/entry pair per name per session.  OU state permits at
            # most one such reversal per ticker per weekly decision session.
            used = set()
            for i, a in enumerate(events):
                if i in used or a.get("leg") != "exit":
                    continue
                for j, b in enumerate(events):
                    if j in used or b.get("leg") != "entry" or a.get("ticker") != b.get("ticker"):
                        continue
                    if bool(a.get("is_sell")) != bool(b.get("is_sell")):
                        continue
                    sh1 = float(a["inventory_shares"])
                    if sh1 <= 0:
                        continue
                    bdir = -1.0 if b.get("is_sell") else 1.0
                    bnew = _inventory_leg_detail(
                        "entry", bdir, b.get("event_price", np.nan),
                        b.get("event_adv_millions", 0.1), inventory_override=sh1)
                    for key in ["ticker", "leg", "position_id", "event_price", "event_adv_millions"]:
                        bnew[key] = b.get(key)
                    # The reversal re-entry's capital basis is the market value
                    # of the carried inventory at the reversal price, not a
                    # fresh fixed-ticket purchase and not the exit leg's basis.
                    bnew["entry_capital_usd"] = float(bnew.get("notional_usd", ticket))
                    events[j] = bnew
                    if bnew.get("position_id") is not None:
                        inventory_by_position[bnew.get("position_id")] = sh1
                        entry_capital_by_position[bnew.get("position_id")] = float(bnew["entry_capital_usd"])
                    b = bnew
                    sh2 = float(b["inventory_shares"])
                    combined_shares = sh1 + sh2
                    combined_notional = float(a["notional_usd"]) + float(b["notional_usd"])
                    combined_commission = min(max(1.00, 0.005 * combined_shares), 0.01 * combined_notional)
                    _refresh_commission(a, combined_commission * sh1 / combined_shares)
                    _refresh_commission(b, combined_commission * sh2 / combined_shares)
                    weekly_net_orders += 1
                    used.add(i); used.add(j)
                    break
            # AM23/M1 weekly basis: charge each leg as dollars divided by the
            # entry capital of the position it belongs to.  Across a round trip
            # the entry and exit dollar costs are therefore divided by that one
            # basis exactly once; they are not independently normalized by the
            # moving entry/exit market values.
            def _position_cost_rate(x: dict, key: str) -> float:
                basis = _positive_float(x.get("entry_capital_usd", np.nan))
                if not np.isfinite(basis):
                    basis = _positive_float(x.get("notional_usd", np.nan))
                if not np.isfinite(basis) or basis <= 0:
                    basis = float(ticket)
                return float(x.get(key, 0.0)) / basis

            rates = [_position_cost_rate(x, "total_usd") for x in events]
            rates2 = [_position_cost_rate(x, "total_2x_usd") for x in events]
            costs.append(float(sum(rates) / n_open))
            costs2.append(float(sum(rates2) / n_open))
        wk["cost"] = costs
        wk["cost_2x"] = costs2

    audit = summarize_retail_cost_audits(audits)
    audit.update({"cost_model": "retail_ibkr_fixed_plus_half_spread",
                  "book_size_dollars": book,
                  "ticket_dollars": ticket,
                  "ticket_is_explicit_choice": bool(explicit_ticket),
                  "position_weight_assumption": float(position_weight),
                  "cap_weight_ticket_dollars": float(cap_weight_ticket),
                  "cap_weight_pricing_status": ("LOWER-BOUND-ONLY-NOT-GATE-MEASUREMENT"
                                                 if not explicit_ticket else "not used"),
                  "same_session_reversal_net_orders": int(max(n_net_orders, weekly_net_orders)),
                  "same_session_reversal_netting_savings_usd": float(net_savings),
                  "inventory_accounting": ("entry shares = ticket dollars / historical-unit entry execution price; "
                                           "exit liquidates exactly that inventory; reversal flips carry the inventory through"),
                  "cost_basis": ("AM23 entry-capital dollar basis: round-trip cost_bps = (entry cost USD + exit cost USD) "
                                 "/ position entry capital x 1e4; weekly aggregation uses the same per-position entry-capital "
                                 "basis. Per-leg own-notional bps are diagnostics only and are never summed as the gate measurement."),
                  "position_sizing_disclosure": (
                      "OU experiment B has no certified portfolio weights; retail cost is evaluated on an explicit "
                      "ticket-size grid. Cap-weight pricing is a LOWER BOUND only and is never the gate measurement. "
                      "The weekly Sharpe remains the pre-existing equal-notional research approximation")})
    return tr, wk, audit

def adv_cost_for_trades_detailed(traded_notional: dict[str, float],
                                 adv_millions: pd.Series, cost_cfg: dict,
                                 fallback_adv: float | None = None,
                                 last_known_adv: dict[str, float] | pd.Series | None = None
                                 ) -> tuple[float, dict]:
    """AM19(b) exact ADV cost plus missing-ADV fallback audit.

    The missing-current-ADV policy is hierarchical and conservative:
    (1) the traded name's last-known own ADV (supplied by the caller and
    therefore trailing/no-lookahead), (2) the current-tercile minimum passed as
    ``fallback_adv``, (3) the contemporaneous universe minimum, and finally
    (4) the model's 0.1MM minimum-ADV floor.  Every use is counted by source.
    """
    base = cost_cfg.get("base_bps", 5.0)
    k = cost_cfg.get("k_bps_adv_millions", 50.0)
    adv = pd.Series(adv_millions, dtype=float)
    counts = {key: 0 for key in ADV_FALLBACK_COUNT_KEYS}
    cost = 0.0
    n_missing = 0
    for t, traded in (traded_notional or {}).items():
        a, source = _resolve_adv_millions(t, adv, fallback_adv, last_known_adv, counts)
        if source != "current":
            n_missing += 1
        cost += abs(float(traded)) * (base + k / max(a, 0.1)) / 1e4
    return float(cost), {"n_traded_names": len(traded_notional or {}),
                         "n_missing_adv": int(n_missing),
                         "fallback_counts": counts,
                         "fallback_uses": int(sum(counts.values()))}


def adv_cost_for_trades(traded_notional: dict[str, float],
                        adv_millions: pd.Series, cost_cfg: dict,
                        fallback_adv: float | None = None) -> float:
    """AM19(b) — exact ADV-scaled cost of one rebalance.

    ``traded_notional`` is {ticker: absolute signed-weight change per unit
    book}; ``adv_millions`` is each ticker ADV in millions of dollars.  Cost is
    sum_i traded_i x (base + k / ADV_i), never turnover x a mean-ADV rate.
    This scalar compatibility wrapper uses the same missing-ADV hierarchy as
    the detailed implementation, without a last-known-own-ADV memory.
    """
    cost, _audit = adv_cost_for_trades_detailed(
        traded_notional, adv_millions, cost_cfg, fallback_adv=fallback_adv)
    return cost


def simulate_sw_with_trades(preds: pd.DataFrame, weekly_ret: pd.DataFrame,
                            groups: pd.Series, vol: pd.Series, beta: pd.Series,
                            cfg: dict, rebalance_every: int = 1) -> tuple[pd.DataFrame, dict]:
    """Score-weighted certified-book simulation plus per-name traded notional.

    This intentionally mirrors ``book.simulate_sw`` position-for-position
    (hysteresis, EMA, partial adjustment, certified QP target) while exposing
    the per-rebalance {ticker: traded notional} needed by AM19(b).  It is kept
    in experiments.py because book.py is outside the T23 registered edit
    scope; the two implementations must be kept synchronized if the certified
    book contract changes.
    """
    from .book import HysteresisState, score_weights

    P = cfg["portfolio"]
    cap = P["name_cap"]
    gross = P["gross"]
    lam = P.get("lambda_adjust", 1.0)
    hl = P.get("ema_half_life_weeks", 0.0)
    ema_reset_gap_weeks = P.get("ema_reset_gap_weeks", 4)
    alpha = 1.0 - 0.5 ** (1.0 / hl) if hl and hl > 0 else 1.0
    hyst = HysteresisState(P.get("entry_pct", 0.10), P.get("exit_pct", 0.35))

    lab = weekly_ret.set_index(["date", "ticker"])["fwd_ret"]
    positions: dict[str, float] = {}
    ema: dict[str, float] = {}
    last_seen: dict[str, pd.Timestamp] = {}
    weekly = []
    n_infeasible = 0
    n_rebalances = 0

    dates = sorted(preds["date"].unique())
    for i, d in enumerate(dates):
        g = preds[preds["date"] == d].set_index("ticker")["pred"]
        for t, s in g.items():
            if not np.isfinite(s):
                continue
            gap_weeks = ((pd.Timestamp(d) - pd.Timestamp(last_seen[t])).days / 7.0
                         if t in last_seen else np.inf)
            if t not in ema or (t in last_seen and gap_weeks > ema_reset_gap_weeks):
                ema[t] = s
            else:
                ema[t] = ema[t] + alpha * (s - ema[t])
            last_seen[t] = pd.Timestamp(d)
        do_rebalance = (i % rebalance_every == 0)
        traded: dict[str, float] = {}
        traded_detail: dict[str, dict] = {}
        turnover = 0.0

        if do_rebalance:
            n_rebalances += 1
            sm = pd.Series({t: ema.get(t, np.nan) for t in g.index}).dropna()
            gm = pd.Series({t: groups.get((d, t), None) for t in sm.index})
            rdf = pd.DataFrame({"s": sm, "g": gm}).dropna()
            ranks = rdf.groupby("g")["s"].rank(pct=True) if len(rdf) else pd.Series(dtype=float)
            signs = hyst.update(ranks)
            elig = [t for t, sg in signs.items() if sg != 0.0 and t in sm.index]
            target = None
            if elig:
                sub = pd.DataFrame({
                    "s": sm.reindex(elig),
                    "g": [groups.get((d, t), None) for t in elig],
                    "v": [vol.get((d, t), np.nan) for t in elig],
                    "b": [beta.get((d, t), np.nan) for t in elig],
                }, index=elig).dropna()
                if len(sub) >= 10:
                    target, log = score_weights(
                        sub["s"], sub["g"], sub["v"], sub["b"], cap, gross,
                        max_iter=P.get("sw_cap_iterations", 25),
                        neut_tol=P.get("sw_neutrality_tol", 1e-6),
                        gross_tol=P.get("sw_gross_tol", 1e-9))
                    if target is None:
                        n_infeasible += 1
                else:
                    n_infeasible += 1
            else:
                n_infeasible += 1

            if target is not None:
                new_pos = dict(positions)
                allt = set(positions) | set(target.index)
                for t in allt:
                    tgt = float(target.get(t, 0.0))
                    cur = positions.get(t, 0.0)
                    newp = cur + lam * (tgt - cur)
                    if abs(newp) < 1e-12:
                        new_pos.pop(t, None)
                    else:
                        new_pos[t] = newp
                traded = {t: abs(new_pos.get(t, 0.0) - positions.get(t, 0.0))
                          for t in allt}
                traded = {t: v for t, v in traded.items() if v > 1e-14}
                traded_detail = {}
                for t in traded:
                    cur = float(positions.get(t, 0.0))
                    newp = float(new_pos.get(t, 0.0))
                    tgt = float(target.get(t, 0.0))
                    if abs(cur) < 1e-14:
                        trade_type = "entry"
                    elif abs(tgt) < 1e-14:
                        # Includes lambda-partial exit legs: economically these
                        # are lifecycle exit flows rather than EMA/size smoothing
                        # of an ongoing target position.
                        trade_type = "exit"
                    elif np.sign(cur) != np.sign(tgt):
                        # Crossing zero is economically a close-plus-reverse
                        # lifecycle rebalance, not small smoothing of an ongoing position.
                        trade_type = "reversal"
                    else:
                        trade_type = "partial_adjustment"
                    traded_detail[t] = {
                        "signed_change": newp - cur,
                        "previous_weight": cur,
                        "new_weight": newp,
                        "target_weight": tgt,
                        "trade_type": trade_type,
                    }
                turnover = float(sum(traded.values()))
                positions = new_pos

        gross_ret = sum(w * lab.get((d, t), 0.0) for t, w in positions.items())
        weekly.append({"date": d, "ret": gross_ret, "ret_gross": gross_ret,
                       "cost": 0.0, "cost_2x": 0.0, "turnover": turnover,
                       "n_positions": len(positions),
                       "traded_notional": traded,
                       "traded_detail": traded_detail,
                       "positions": dict(positions)})

    diag = {"n_infeasible_rebalances": n_infeasible,
            "n_rebalances": n_rebalances,
            "position_contract": "position-identical mirror of book.simulate_sw with traded_notional exposed"}
    return pd.DataFrame(weekly), diag


def per_trade_expectancy(trades: pd.DataFrame, n_boot: int = 500) -> dict:
    """R5.2 gate statistic — ratio of aggregate means (NOT mean of ratios).

    trades: one row per round-trip with net_bps, cost_bps columns.
    """
    if len(trades) < 1:
        return {"n_trades": 0, "gate_pass": False}
    mn = trades["net_bps"].mean()
    mc = trades["cost_bps"].mean()
    ratio = mn / mc if mc > 0 else np.nan
    # block bootstrap CI on the ratio-of-aggregate-means (weekly blocks)
    trades = trades.copy()
    trades["week"] = pd.to_datetime(trades["exit_date"]).dt.to_period("W")
    weeks = trades["week"].unique()
    rng = np.random.default_rng(0)
    boot = []
    for _ in range(int(n_boot)):
        samp = rng.choice(weeks, size=len(weeks), replace=True)
        sub = pd.concat([trades[trades["week"] == w] for w in samp])
        r = sub["net_bps"].mean() / max(sub["cost_bps"].mean(), 1e-12)
        boot.append(r)
    lo, hi = np.nanpercentile(boot, [2.5, 97.5]) if boot else (np.nan, np.nan)
    return {"n_trades": len(trades), "mean_net_bps": mn, "mean_cost_bps": mc,
            "ratio": ratio, "ci95": [lo, hi],
            "gate_pass": bool(ratio >= 3.0 and mn > 0) if np.isfinite(ratio) else False}


# ---------- Gate evaluation helpers ----------

def gate_a(ic_series: pd.Series, net_sharpe_2x: float, min_weeks: int) -> dict:
    """R5.1 gate: mean weekly Spearman IC >= 0.02 at primary horizon AND
    net Sharpe > 0 at 2x costs; min sample 100 weekly observations."""
    n = len(ic_series)
    ic_mean = ic_series.mean() if n else np.nan
    ok = (n >= min_weeks and np.isfinite(ic_mean) and ic_mean >= 0.02
          and np.isfinite(net_sharpe_2x) and net_sharpe_2x > 0)
    return {"ic_mean": ic_mean, "n_weeks": n, "net_sharpe_2x": net_sharpe_2x,
            "ic_tstat_nw": nw_tstat(ic_series, 5) if n > 8 else np.nan,
            "gate_pass": bool(ok)}


def gate_c(tercile_stats: pd.DataFrame, min_weeks: int) -> dict:
    """R5.3 gate: positive net alpha in at least one tercile at 1x ADV cost —
    mean net weekly return > 0 AND NW t-stat > 1.0 over >= 100 weeks."""
    passing = []
    for _, r in tercile_stats.iterrows():
        if (r.get("net_mean", 0) > 0 and r.get("nw_t", 0) > 1.0
                and r.get("n_weeks", 0) >= min_weeks):
            passing.append(int(r["tercile"]))
    return {"passing_terciles": passing, "gate_pass": len(passing) > 0}




# ---------- R5.5/AC10 — holdout discipline helpers ----------

def holdout_start_date(dates, holdout_years: int) -> pd.Timestamp | None:
    """First calendar day of the locked holdout: the last holdout_years
    calendar years present in the data are the locked window."""
    years = sorted(pd.Series(pd.to_datetime(pd.Series(dates))).dt.year.unique())
    if len(years) <= holdout_years:
        return None
    return pd.Timestamp(year=int(years[-holdout_years]), month=1, day=1)


def validation_fold_years(dates, holdout_years: int,
                          train_start: str | pd.Timestamp | None = None) -> list[int]:
    """Outer walk-forward validation test years for experiment gate populations.

    This mirrors ``harness.folds`` after the harness ``train_start`` filter:
    the final ``holdout_years`` calendar years are locked, and the first
    testable year is train-only because it has no prior training year.  For
    2012-2026 labels, train_start=2016 and a two-year holdout this is exactly
    2017-2024.
    """
    from .harness import folds
    ds = pd.DatetimeIndex(pd.to_datetime(pd.Series(dates)).dropna().unique())
    if train_start is not None:
        ds = ds[ds >= pd.Timestamp(train_start)]
    if len(ds) == 0:
        return []
    return [int(f["test_year"]) for f in folds(ds, holdout_years)]


def preholdout_feat_mask(feat_dates: pd.Series, horizon: int,
                         trading_days: pd.DatetimeIndex,
                         holdout_start: pd.Timestamp) -> pd.Series:
    """Validation discipline: a feature date is usable in validation only if
    its label EXIT (entry + horizon - 1 trading days) precedes the holdout.
    Any row whose realized label touches the locked window is excluded."""
    from .harness import label_window
    wins = label_window(pd.Series(pd.unique(pd.Series(feat_dates))), trading_days, horizon)
    wins = wins.set_index("feat_date")["exit"]
    ex = pd.Series(feat_dates).map(wins)
    return (ex < holdout_start).fillna(False)


def validation_sharpe_2x(weekly: pd.DataFrame) -> float:
    """Net Sharpe at 2x cost from a weekly book frame with ret_gross/cost.

    AM21 retail rows carry ``cost_2x`` explicitly because the sensitivity
    doubles commission+spread while fixed regulatory pass-throughs (SEC/TAF/CAT)
    remain 1x.  Legacy rows without that column retain the prior exact 2x-cost
    behavior.
    """
    g = weekly["ret_gross"].astype(float)
    if "cost_2x" in weekly.columns:
        net2 = g - weekly["cost_2x"].astype(float)
    else:
        net2 = g - weekly["cost"].astype(float) * 2.0
    return float(net2.mean() / net2.std() * np.sqrt(52)) if net2.std() > 0 else np.nan


def holdout_selection(gate_a_res: dict, gate_b_res: dict, gate_c_res: dict,
                      sharpe_a_2x: float, sharpe_b_2x: float) -> dict:
    """R5.5 deterministic hierarchy, exact spec ordering.

    Pool = {A, B}; C is diagnostic-only. Both pass -> validation net Sharpe
    @2x, tie -> A (lower turnover). C-only pass -> enriched negative write-up,
    no holdout. None pass -> negative result, no holdout. Non-finite Sharpes
    are treated as -inf so the comparison is total and deterministic (the
    previous NaN comparison made `sharpe_a >= sharpe_b` always False).
    """
    pa = bool(gate_a_res.get("gate_pass", False))
    pb = bool(gate_b_res.get("gate_pass", False))
    if pa and pb:
        sa = sharpe_a_2x if np.isfinite(sharpe_a_2x) else -np.inf
        sb = sharpe_b_2x if np.isfinite(sharpe_b_2x) else -np.inf
        sel = "A" if sa >= sb else "B"   # tie (incl. both -inf) -> A
        return {"selected": sel,
                "reason": f"both pass; validation net Sharpe @2x A={sa:.3f} vs B={sb:.3f}; "
                          f"{'tie -> A (lower turnover)' if sa == sb else 'higher Sharpe wins'}",
                "touch_holdout": True,
                "sharpe_a_2x": sharpe_a_2x, "sharpe_b_2x": sharpe_b_2x}
    if pa:
        return {"selected": "A", "reason": "only A passes", "touch_holdout": True,
                "sharpe_a_2x": sharpe_a_2x, "sharpe_b_2x": sharpe_b_2x}
    if pb:
        return {"selected": "B", "reason": "only B passes", "touch_holdout": True,
                "sharpe_a_2x": sharpe_a_2x, "sharpe_b_2x": sharpe_b_2x}
    c_only = bool(gate_c_res.get("gate_pass", False))
    return {"selected": None, "touch_holdout": False,
            "reason": ("C-only pass — enriched negative result with liquidity findings"
                       if c_only else "no experiment passes — negative result"),
            "c_enrichment": c_only,
            "sharpe_a_2x": sharpe_a_2x, "sharpe_b_2x": sharpe_b_2x}


def artifact_hashes(cfg: dict) -> dict:
    """R5.5(g) — artifact hashes recorded BEFORE the single holdout evaluation:
    config file, feature/label parquet checksums, code git SHA."""
    import hashlib
    import subprocess
    from pathlib import Path

    def sha256_file(p: Path) -> str | None:
        if not p.exists():
            return None
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    out = {}
    cfg_path = cfg.get("_config_path")
    if cfg_path and Path(cfg_path).exists():
        out["config_sha256"] = sha256_file(Path(cfg_path))
        out["config_path"] = str(cfg_path)
    else:
        out["config_sha256"] = hashlib.sha256(
            repr(sorted((str(k), str(v)) for k, v in cfg.items())).encode()).hexdigest()
        out["config_path"] = None
    outdir = Path(cfg["paths"]["out_dir"])
    for key, val in cfg["paths"].items():
        if key in ("out_dir",):
            continue
        if str(val).endswith(".parquet") and (key.startswith("labels") or key == "features"):
            out[f"{key}_sha256"] = sha256_file(outdir / val)
    try:
        out["git_sha"] = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True,
            timeout=20).stdout.strip() or None
    except Exception:
        out["git_sha"] = None
    # AM18: the persistent one-shot key must also change when the evaluation
    # code changes without a commit; a bare git SHA is blind to dirty working
    # trees.  Hash the small set of files implementing validation/holdout
    # accounting into the artifact-hash set.
    code_files = [
        "backtest.py", "diagnostics.py", "experiments.py", "pipeline41.py",
        "book.py", "model.py", "portfolio.py", "report41.py",
    ]
    ch = hashlib.sha256()
    code_dir = Path(__file__).resolve().parent
    for name in code_files:
        p = code_dir / name
        ch.update(name.encode())
        if p.exists():
            ch.update(p.read_bytes())
    out["evaluation_code_sha256"] = ch.hexdigest()
    return out


def holdout_hashset_key(artifact_hashset: dict, selected: str | None) -> str:
    """Canonical key for the persistent one-shot holdout register."""
    import hashlib
    import json
    blob = json.dumps({"artifacts": artifact_hashset, "selected": selected},
                      sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def _read_json_file(path: Path) -> dict:
    import json
    try:
        return json.loads(path.read_text()) if path.exists() else {}
    except Exception:
        return {}


def claim_holdout_once(path: Path, artifact_hashset: dict,
                       selected: str | None) -> dict:
    """AM18 persistent one-shot guard, claimed BEFORE holdout evaluation.

    The register is a run artifact keyed by the canonical artifact-hash set +
    selected experiment.  First use writes status=started before any holdout
    outcome is computed (so a crash cannot be retried silently).  A later
    invocation with the same key never re-evaluates: a completed recorded
    result is reused with explicit disclosure; an incomplete started/refused
    record is refused fail-closed.  A different artifact-hash set is a new key
    per the v12 adjudication.
    """
    import json
    key = holdout_hashset_key(artifact_hashset, selected)
    reg = _read_json_file(path)
    evals = reg.setdefault("evaluations", {})
    now = pd.Timestamp.now("UTC").isoformat()
    if key in evals:
        rec = evals[key]
        rec["repeat_invocations"] = int(rec.get("repeat_invocations", 0)) + 1
        rec["last_repeat_disclosed_at"] = now
        if rec.get("status") == "completed" and "holdout_result" in rec:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(reg, indent=2, default=str))
            return {"action": "reuse", "key": key, "record": rec,
                    "disclosure": "repeat invocation disclosed; recorded first-pass holdout result reused without a new evaluation"}
        rec["last_repeat_disclosed_at"] = now
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(reg, indent=2, default=str))
        return {"action": "refuse", "key": key, "record": rec,
                "disclosure": "repeat invocation within the same artifact-hash set refused (first evaluation did not complete cleanly)"}
    rec = {"status": "started", "selected": selected,
           "artifact_hashset": artifact_hashset,
           "artifact_hashset_key": key,
           "started_at": now, "repeat_invocations": 0}
    evals[key] = rec
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(reg, indent=2, default=str))
    return {"action": "evaluate", "key": key, "record": rec}


def record_holdout_result(path: Path, key: str, result: dict) -> dict:
    """Mark a previously claimed one-shot holdout evaluation completed."""
    import json
    reg = _read_json_file(path)
    rec = reg.setdefault("evaluations", {}).get(key)
    if rec is None:
        raise RuntimeError(f"holdout register missing claimed key {key}")
    # JSON round-trip makes the persisted result exactly reproducible and
    # strips non-JSON scalar types without changing numeric values.
    safe_result = json.loads(json.dumps(result, default=str))
    rec["status"] = "completed"
    rec["completed_at"] = pd.Timestamp.now("UTC").isoformat()
    rec["holdout_result"] = safe_result
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(reg, indent=2, default=str))
    return rec


# ---------- R5.4 verdict computation ----------

def compute_verdict(exp: dict) -> dict:
    """R5.4/R5.5 — verdict COMPUTED from experiment outcomes.

    AM19(c) fail-closed contract: empty, partial, malformed, or internally
    inconsistent payloads are INCOMPLETE.  For both-pass selections this
    verifier intentionally fails closed rather than silently correcting the
    input: the emitted selection must already match the deterministic
    higher-Sharpe/tie-to-A hierarchy, otherwise the payload is not certifiable.
    NEGATIVE-RESULT is reserved for a
    complete set of genuinely measured validation gate failures; it is never
    the default rendering of missing data.  A selected A/B experiment without
    its completed single-holdout record is likewise INCOMPLETE rather than a
    premature CONTINUE-PATH.
    """
    def incomplete(reasons: list[str]) -> dict:
        detail = "; ".join(reasons) if reasons else "missing experiments payload"
        return {"verdict": "INCOMPLETE", "gates_line": "validation gates — incomplete payload",
                "body": ("The experiments payload is absent, partial, malformed, or missing "
                         "a required final evaluation, so no affirmative/negative verdict is "
                         f"computed. Missing or invalid components: {detail}."),
                "selected": None, "holdout_evaluated": False,
                "incomplete_reasons": reasons}

    reasons: list[str] = []
    if not isinstance(exp, dict) or not exp:
        return incomplete(["experiments payload empty or not a mapping"])

    required_gate_keys = {
        "A": {"gate_pass", "ic_mean", "n_weeks", "net_sharpe_2x"},
        "B": {"gate_pass", "n_trades", "ratio"},
        "C": {"gate_pass", "passing_terciles"},
    }
    gates = {}
    for name, req in required_gate_keys.items():
        node = exp.get(name)
        gate = node.get("gate") if isinstance(node, dict) else None
        if not isinstance(gate, dict):
            reasons.append(f"experiment {name} gate missing/not a mapping")
            gate = {}
        else:
            missing = sorted(k for k in req if k not in gate)
            if missing:
                reasons.append(f"experiment {name} gate missing {missing}")
            if not isinstance(gate.get("gate_pass"), (bool, np.bool_)):
                reasons.append(f"experiment {name} gate_pass missing/non-boolean")
            numeric_req = req - {"gate_pass", "passing_terciles"}
            for k in sorted(numeric_req):
                if k in gate and not isinstance(gate.get(k), (int, float, np.number)):
                    reasons.append(f"experiment {name} gate field {k} non-numeric")
            central_measurements = {
                "A": {"ic_mean", "net_sharpe_2x"},
                "B": {"ratio"},
                "C": set(),
            }[name]
            for k in sorted(central_measurements):
                if (k in gate and isinstance(gate.get(k), (int, float, np.number))
                        and not np.isfinite(float(gate.get(k)))):
                    reasons.append(f"experiment {name} central gate measurement {k} non-finite")
            if name == "C" and "passing_terciles" in gate and not isinstance(gate.get("passing_terciles"), list):
                reasons.append("experiment C passing_terciles missing/non-list")
        gates[name] = gate
    ga, gb, gc = gates["A"], gates["B"], gates["C"]

    sel = exp.get("selection")
    if not isinstance(sel, dict) or "selected" not in sel or "touch_holdout" not in sel:
        reasons.append("R5.5 selection missing/malformed")
        sel = {}
    selected = sel.get("selected")
    holdout = exp.get("holdout")
    if selected not in ("A", "B", None):
        reasons.append(f"selection.selected has invalid value {selected!r}")
    if selected in ("A", "B"):
        if not sel.get("touch_holdout"):
            reasons.append("selection selects A/B but touch_holdout is false")
        if not isinstance(holdout, dict) or not holdout:
            reasons.append("selected experiment lacks completed holdout evaluation")
        else:
            hreq = {"A": {"n_test", "ic_mean", "net_sharpe_2x"},
                    "B": {"n_trades"}}[selected]
            hmissing = sorted(k for k in hreq if k not in holdout)
            if hmissing:
                reasons.append(f"holdout evaluation for {selected} missing {hmissing}")
        pa = bool(ga.get("gate_pass", False))
        pb = bool(gb.get("gate_pass", False))
        selected_pass = pa if selected == "A" else pb
        if not selected_pass:
            reasons.append(f"selection selects {selected}, whose validation gate did not pass")
        if pa != pb and selected != ("A" if pa else "B"):
            reasons.append("selection inconsistent with the deterministic single-pass hierarchy")
        if pa and pb:
            sharpe_keys = ["sharpe_a_2x", "sharpe_b_2x"]
            missing_sharpes = [k for k in sharpe_keys if k not in sel]
            if missing_sharpes:
                reasons.append(f"both-pass selection missing {missing_sharpes}")
            else:
                numeric_sharpes = all(
                    isinstance(sel.get(k), (int, float, np.number)) and
                    not isinstance(sel.get(k), (bool, np.bool_))
                    for k in sharpe_keys)
                if not numeric_sharpes:
                    reasons.append("both-pass selection Sharpe fields non-numeric")
                else:
                    sa = float(sel["sharpe_a_2x"])
                    sb = float(sel["sharpe_b_2x"])
                    sa_cmp = sa if np.isfinite(sa) else -np.inf
                    sb_cmp = sb if np.isfinite(sb) else -np.inf
                    expected = "A" if sa_cmp >= sb_cmp else "B"   # tie -> A
                    if selected != expected:
                        reasons.append(
                            "selection inconsistent with the deterministic both-pass "
                            f"Sharpe hierarchy (A={sa_cmp:.3f}, B={sb_cmp:.3f}, "
                            f"expected {expected})")
    elif selected is None:
        if sel.get("touch_holdout"):
            reasons.append("selection selects no experiment but touch_holdout is true")
        if isinstance(holdout, dict) and holdout:
            reasons.append("holdout payload present despite no selected experiment")
        if bool(ga.get("gate_pass", False)) or bool(gb.get("gate_pass", False)):
            reasons.append("selection selects none although an A/B validation gate passed")
    if reasons:
        return incomplete(reasons)

    gates_line = (f"validation gates — A: {'PASS' if ga.get('gate_pass') else 'FAIL'} "
                  f"(IC {ga.get('ic_mean', float('nan')):.4f}, "
                  f"netSharpe@2x {ga.get('net_sharpe_2x', float('nan')):.2f}, "
                  f"n={ga.get('n_weeks', 0)}); "
                  f"B: {'PASS' if gb.get('gate_pass') else 'FAIL'} "
                  f"(ratio {gb.get('ratio', float('nan')):.2f}, trades {gb.get('n_trades', 0)}); "
                  f"C: {'PASS' if gc.get('gate_pass') else 'FAIL'} "
                  f"(passing terciles {gc.get('passing_terciles', [])})")

    if selected in ("A", "B"):
        verdict = "CONTINUE-PATH"
        body = (f"Experiment {selected} selected per the R5.5 deterministic hierarchy "
                f"({sel.get('reason')}). "
                f"Single holdout evaluation (R5.5(g/h), artifact hashes recorded "
                f"pre-evaluation): {holdout.get('summary', 'see machine payload')}. "
                f"Holdout result is reported whatever it shows — including "
                f"holdout-fails-validation.")
    elif sel.get("c_enrichment"):
        verdict = "NEGATIVE-RESULT-ENRICHED-C"
        body = ("No deployable experiment (A/B) passes its validation gate; only the "
                "liquidity/cost study C shows positive net alpha in at least one tercile. "
                "Per R5.5(b) the holdout is NOT evaluated. Enriched negative-result write-up: "
                "C's tercile findings document where the edge does/doesn't survive costs.")
    else:
        verdict = "NEGATIVE-RESULT"
        body = ("No experiment clears its pre-registered validation gate. Per R5.4 this is "
                "a valid completion: the documented negative result — what was measured, "
                "why it fails, what the measured caps imply — with redirect recommendation. "
                "The locked holdout was never evaluated.")
    return {"verdict": verdict, "gates_line": gates_line, "body": body,
            "selected": selected, "holdout_evaluated": bool(holdout)}
