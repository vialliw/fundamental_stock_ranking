"""P4.1 R1.2/R1.3 — split-aware market cap under amendment AM1.

mcap(t, D) = PIT_shares(t, D) x panel_price(t, D) x split_unit_factor(t, D).

The flight price panel is already split-adjusted, so price-ratio jump detection
is empirically impossible.  AM1 therefore detects jumps in the PIT share-count
series itself, keyed strictly by knowledge (filing) date.  Events are classified
as round-ratio splits (unit conversion), extreme data errors (excluded/audited,
with a >5%-of-active-tickers halt), or non-round capital actions (not splits,
no adjustment, no validation demanded).  At valuation date D, events knowable
only after D are invisible to the conversion factor.  The v6 25%-discordance
halt is voided; the only round-ratio halt is systematic aggregate implied-vs-
round adjustment error above 5%.

Share-count source (R1.3): prefer shares_outstanding (dei instant); fall back
to diluted_shares flagged tier-2, quantified by the overlap-sample ratio
distribution; rejected entirely if dispersion or bias exceeds config limits.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def detect_split_candidates(ratio: pd.Series, threshold: float) -> pd.Series:
    """ratio = adj/raw close for one ticker. Returns {date: jump_factor} for
    day-over-day ratio changes beyond threshold in either direction.

    NOTE (P4.1 R0 finding): with the flight `daily_close` panel BOTH Close and
    RawClose are split-adjusted identically (verified: AAPL raw ~125 not ~500
    around its 2020 4:1 split; adj/raw constant across the split date), so this
    detector can never see genuine splits — ratio jumps here are special
    dividends or data corrections only. Split detection for the mcap factor
    therefore uses the share-count series (detect_share_jumps) instead. This
    deviation from spec R1.2's price-ratio construction is disclosed in the
    completion report."""
    chg = ratio / ratio.shift(1)
    jumps = chg[(chg >= threshold) | (chg <= 1.0 / threshold)].dropna()
    return jumps


_ROUND_RATIOS = [1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 10.0]
_SIMPLE_RATIOS = _ROUND_RATIOS + [1.0 / r for r in _ROUND_RATIOS]

ROUND_SPLIT = "round_ratio_split"
DATA_ERROR = "data_error"
CAPITAL_ACTION = "capital_action"


def classify_share_jump(ratio: float, roundness_tol: float = 0.03) -> tuple[str, float]:
    """AM1 three-class jump classification.

    (i) within `roundness_tol` of a round split ratio {1.5,2,2.5,3,4,5,10} or
        inverse -> round_ratio_split (adjust by the exact round ratio);
    (ii) ratio > 10x or < 0.1x -> data_error;
    (iii) remaining non-round jumps -> capital_action (not adjusted and not
        validation-demanded).  Moderate [1.4x,3x] issuance/buyback moves are
        the canonical capital-action class; rarer non-round moves outside that
        interval are still not evidence of a split and are conservatively kept
        in the same non-adjusting class unless they cross the explicit 10x/0.1x
        data-error boundary.
    """
    r = float(ratio)
    if r > 10.0 or r < 0.1:
        return DATA_ERROR, r
    nearest = min(_SIMPLE_RATIOS, key=lambda q: abs(np.log(r / q)))
    if abs(r / nearest - 1.0) <= roundness_tol:
        return ROUND_SPLIT, float(nearest)
    return CAPITAL_ACTION, float(nearest)


def detect_share_jumps(shares: pd.DataFrame, threshold: float,
                       roundness_tol: float = 0.03) -> dict:
    """Detect and classify jumps in the PIT share-count series for one ticker.

    shares: (effective_date, value) rows where effective_date is the knowledge
    (filing) date.  Returns {effective_date: event-dict}.  Backward-compatible
    keys are retained (`validated` means exactly the round-ratio-split class),
    plus AM1 `classification` and per-event observed/round ratios.
    """
    s = shares.sort_values("effective_date")
    vals = s["value"].to_numpy(dtype=float)
    dates = s["effective_date"].to_numpy()
    out = {}
    for i in range(1, len(vals)):
        if vals[i - 1] <= 0 or vals[i] <= 0:
            continue
        r = float(vals[i] / vals[i - 1])
        if r >= threshold or r <= 1.0 / threshold:
            cls, nearest = classify_share_jump(r, roundness_tol)
            is_split = cls == ROUND_SPLIT
            out[pd.Timestamp(dates[i])] = {
                "factor": float(nearest) if is_split else float(r),
                "validated": bool(is_split),
                "classification": cls,
                "ratio": r,
                "nearest_simple": float(nearest),
                "round_error": float(abs(r / nearest - 1.0)) if is_split else np.nan,
            }
    return out


def build_share_unit_factors(shares_so: dict[str, pd.DataFrame],
                             index: pd.DatetimeIndex, cfg_mcap: dict) -> tuple[dict, dict, dict]:
    """Per-ticker knowledge-dated round-split events plus AM1 audit.

    Event knowledge date is the filing/effective date of the share-count jump;
    no event may affect a valuation date before that date.  Only round-ratio
    split events are adjustment events.  Data errors are excluded and their
    ticker share is halt-checked; capital actions are correct non-splits and
    neither adjusted nor invalidated.
    """
    thr = cfg_mcap["split_jump_threshold"]
    round_halt = cfg_mcap.get("round_ratio_error_halt_frac", 0.05)
    data_halt = cfg_mcap.get("data_error_ticker_halt_frac", 0.05)
    factors, data_error_events = {}, {}
    event_rows = []
    counts = {ROUND_SPLIT: 0, DATA_ERROR: 0, CAPITAL_ACTION: 0}
    data_error_tickers = set()
    round_errors = []
    round_signed_log_errors = []

    for t, sh in shares_so.items():
        ev = detect_share_jumps(sh, thr)
        if not ev:
            continue
        events = sorted(ev.items())
        ratios = []
        for d, e in events:
            cls = e["classification"]
            counts[cls] += 1
            event_rows.append({"ticker": t, "effective_date": d,
                               "classification": cls, "ratio": e["ratio"],
                               "nearest_simple": e["nearest_simple"],
                               "round_error": e["round_error"]})
            if cls == ROUND_SPLIT:
                ratios.append((d, e["factor"]))
                round_errors.append(float(e["round_error"]))
                round_signed_log_errors.append(float(np.log(e["ratio"] / e["nearest_simple"])))
            elif cls == DATA_ERROR:
                data_error_events.setdefault(t, []).append(d)
                data_error_tickers.add(t)
        if ratios:
            factors[t] = ratios

    active_tickers = max(len(shares_so), 1)
    data_error_share = len(data_error_tickers) / active_tickers
    mean_round_error = float(np.mean(round_errors)) if round_errors else 0.0
    # Aggregate systematic error: independent rounding noise cancels in the
    # cumulative log-ratio, whereas same-direction measurement bias compounds.
    # This is the non-vacuous aggregate form of AM1's implied-vs-round check
    # (individual classified events are bounded by the 3% class tolerance).
    systematic_round_error = (float(abs(np.exp(sum(round_signed_log_errors)) - 1.0))
                              if round_signed_log_errors else 0.0)
    audit = {
        "method": "AM1 knowledge-dated share-count jump classification",
        "events": event_rows,
        "events_by_class": {cls: [e for e in event_rows if e["classification"] == cls]
                            for cls in (ROUND_SPLIT, DATA_ERROR, CAPITAL_ACTION)},
        "class_counts": counts,
        "round_ratio_events": counts[ROUND_SPLIT],
        "data_error_events": counts[DATA_ERROR],
        "capital_action_events": counts[CAPITAL_ACTION],
        "data_error_tickers": sorted(data_error_tickers),
        "data_error_ticker_share": data_error_share,
        "systematic_round_error": systematic_round_error,
        "mean_round_error": mean_round_error,
        # compatibility aliases for existing report consumers
        "validated_events": counts[ROUND_SPLIT],
        "unvalidated_events": counts[DATA_ERROR],
        "unvalidated_tickers": sorted(data_error_tickers),
        "unvalidated_frac": (counts[DATA_ERROR] /
                             max(counts[ROUND_SPLIT] + counts[DATA_ERROR] + counts[CAPITAL_ACTION], 1)),
    }
    if systematic_round_error > round_halt:
        raise RuntimeError(
            f"AM1 round-ratio systematic adjustment error {systematic_round_error:.2%} "
            f"> {round_halt:.2%} — R1.2 halt")
    if data_error_share > data_halt:
        raise RuntimeError(
            f"AM1 share-count data errors in {data_error_share:.2%} of active tickers "
            f"> {data_halt:.2%} — R1.2 halt")
    return factors, data_error_events, audit


def factor_after(factors: list, F, D=None) -> float:
    """Product of round-split ratios knowable in (vintage F, valuation D].

    AM1 PIT rule: with valuation date D supplied, events after D are invisible
    and must not affect the conversion factor.  D=None preserves the legacy
    all-future-events behavior for backwards compatibility of the pure helper,
    but production construction passes D explicitly.
    """
    out = 1.0
    for d, r in factors:
        if pd.isna(F) or d > F:
            if D is None or d <= pd.Timestamp(D):
                out *= r
    return out


def unit_factor_matrix(factors: dict[str, list], filed: pd.DataFrame,
                       index: pd.DatetimeIndex) -> pd.DataFrame:
    """date x ticker conversion factors under strict knowledge-date semantics."""
    out = pd.DataFrame(1.0, index=index, columns=filed.columns)
    for t in filed.columns:
        ev = factors.get(t, [])
        if not ev:
            continue
        vals = []
        for D, F in zip(index, filed[t]):
            vals.append(factor_after(ev, F, D))
        out[t] = vals
    return out


def validate_candidates(jumps: pd.Series, shares: pd.DataFrame,
                        window_days: int, tol: float) -> dict:
    """Ex-post concordance of price-ratio jumps with share-count jumps.

    shares: (effective_date, value) rows for one ticker, one share metric.
    Returns {date: {"factor": k, "validated": bool, "share_ratio": float|None}}.
    """
    out = {}
    if shares.empty:
        return {d: {"factor": k, "validated": False, "share_ratio": None}
                for d, k in jumps.items()}
    s = shares.sort_values("effective_date")
    for d, k in jumps.items():
        lo, hi = d - pd.Timedelta(days=window_days), d + pd.Timedelta(days=window_days)
        w = s[(s["effective_date"] >= lo) & (s["effective_date"] <= hi)]
        best = None
        vals = w["value"].to_numpy()
        for i in range(1, len(vals)):
            if vals[i - 1] > 0:
                r = vals[i] / vals[i - 1]
                if best is None or abs(np.log(r / k)) < abs(np.log(best / k)):
                    best = r
        # same-direction approximate concordance: share ratio within rel tol of k
        ok = best is not None and (abs(best - k) / max(k, 1e-12) <= tol
                                   or abs(best - k) / max(best, 1e-12) <= tol)
        out[d] = {"factor": k, "validated": bool(ok),
                  "share_ratio": float(best) if best is not None else None}
    return out


def invalidation_mask(unvalidated_events: dict[str, list], filed: pd.DataFrame,
                      index: pd.DatetimeIndex) -> pd.DataFrame:
    """date x ticker bool — True where the mcap span [filed_date, D] crosses an
    data-error jump event (share vintage at/pre-event, valuation date post-event)."""
    mask = pd.DataFrame(False, index=index, columns=filed.columns)
    for t, events in unvalidated_events.items():
        if t not in filed.columns:
            continue
        fd = filed[t]
        bad = pd.Series(False, index=index)
        for u in events:
            bad |= (fd <= u) & (pd.Series(index, index=index) >= u)
        mask[t] = bad
    return mask


def share_events(regime: pd.DataFrame, metric: str) -> dict[str, pd.DataFrame]:
    """{ticker: (effective_date, value) frame} for one share metric from the
    regime timeline."""
    out = {}
    if metric not in regime.columns:
        return out
    sub = regime[["ticker", "effective_date", metric]].dropna()
    for t, g in sub.groupby("ticker"):
        out[t] = g[["effective_date", metric]].rename(columns={metric: "value"})
    return out




def preferred_share_events(regime: pd.DataFrame, cfg_mcap: dict,
                           fallback_ok: bool) -> dict[str, pd.DataFrame]:
    """Share-jump input series following the R1.3 evidence hierarchy.

    shares_outstanding is primary per ticker; diluted_shares is used for jump
    detection only when the ticker has no primary series and the fallback is
    accepted.  This mirrors the share series preference used for mcap itself.
    """
    pref = cfg_mcap.get("shares_preference", ["shares_outstanding", "diluted_shares"])
    so = share_events(regime, "shares_outstanding") if "shares_outstanding" in pref else {}
    ds = share_events(regime, "diluted_shares") if "diluted_shares" in pref else {}
    out = dict(so)
    if fallback_ok:
        for t, g in ds.items():
            if t not in out or out[t].empty:
                out[t] = g
    return out

def quantify_fallback(regime: pd.DataFrame, cfg_mcap: dict) -> dict:
    """Overlap-sample ratio distribution of diluted/dei shares (R1.3).

    Per ticker, join the two metrics' event series on nearest effective date
    (within 10d); compute ratio diluted/dei per overlap point. Reports median,
    MAD, bias |median-1|; rejects the fallback if either exceeds config.
    """
    so = share_events(regime, "shares_outstanding")
    ds = share_events(regime, "diluted_shares")
    ratios = []
    for t in sorted(set(so) & set(ds)):
        a = so[t].sort_values("effective_date")
        b = ds[t].sort_values("effective_date")
        if a.empty or b.empty:
            continue
        m = pd.merge_asof(a, b, on="effective_date", direction="nearest",
                          tolerance=pd.Timedelta(days=10), suffixes=("_so", "_ds"))
        m = m.dropna()
        ratios.extend((m["value_ds"] / m["value_so"]).dropna().tolist())
    if not ratios:
        return {"n_overlap": 0, "fallback_rejected": True, "reason": "no overlap"}
    r = pd.Series(ratios)
    med, mad = float(r.median()), float((r - r.median()).abs().median())
    bias = abs(med - 1.0)
    rejected = (mad > cfg_mcap["fallback_mad_reject"]
                or bias > cfg_mcap["fallback_bias_reject"])
    return {"n_overlap": len(ratios), "median_ratio": med, "mad": mad,
            "bias": bias, "fallback_rejected": bool(rejected),
            "ratio_p05": float(r.quantile(0.05)), "ratio_p95": float(r.quantile(0.95))}


def pit_share_series(regime: pd.DataFrame, dates: pd.DatetimeIndex,
                     cfg_mcap: dict, fallback_ok: bool) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(date x ticker) PIT share count and tier flag (1=dei, 2=diluted fallback).

    Shares are the latest-filed value with effective_date <= D. IMPORTANT: also
    returns the share count's own effective (filing) date per cell — the split
    factor normalization and the data-error invalidation are keyed on it.
    """
    pref = cfg_mcap["shares_preference"]
    dates = pd.DatetimeIndex(dates).astype("datetime64[ns]")
    frames, tiers, fdates = {}, {}, {}
    for metric in pref:
        if metric == "diluted_shares" and not fallback_ok:
            continue
        if metric not in regime.columns:
            continue
        sub = regime[["ticker", "effective_date", metric]].dropna()
        for t, g in sub.groupby("ticker"):
            g = g.sort_values("effective_date")
            g = g.assign(effective_date=g["effective_date"].astype("datetime64[ns]"))
            grid = pd.DataFrame({"date": dates})
            m = pd.merge_asof(grid, g[["effective_date", metric]],
                              left_on="date", right_on="effective_date")
            cur = frames.get(t)
            if cur is None:
                frames[t] = m[metric].to_numpy()
                tiers[t] = np.where(np.isfinite(m[metric]), pref.index(metric) + 1, 0)
                fdates[t] = m["effective_date"].to_numpy()
            else:
                fill = np.isnan(frames[t]) & np.isfinite(m[metric])
                frames[t] = np.where(fill, m[metric], frames[t])
                tiers[t] = np.where(fill, pref.index(metric) + 1, tiers[t])
                fdates[t] = np.where(fill, m["effective_date"].to_numpy(), fdates[t])
    tickers = sorted(frames)
    sh = pd.DataFrame({t: frames[t] for t in tickers}, index=dates)
    tier = pd.DataFrame({t: tiers[t] for t in tickers}, index=dates)
    fd = pd.DataFrame({t: pd.to_datetime(fdates[t]) for t in tickers}, index=dates)
    sh.attrs["tier"] = tier
    sh.attrs["filed_date"] = fd
    return sh, tier, fd
