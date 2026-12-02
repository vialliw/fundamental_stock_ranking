"""P4.1 R1.2/R1.3 — split-aware market cap under amendment AM7.

mcap(t, D) = adj_close(t, D) x shares_pit(t, D) x u(t, D), where u(t, D) is
the cumulative ratio of all classified round-ratio split events with effective
ordering after D — a pure units conversion (splits are economically
value-neutral; the factor carries no economic information about the firm).

AM7 disclosure, verbatim: mcap uses split-unit information technically
unavailable at D, with zero predictive content, in exchange for eliminating
artifactual k× size-feature discontinuities.

The flight price panel is already split-adjusted, so price-ratio jump detection
is empirically impossible.  Events are therefore detected in the share-count
series and classified as round-ratio splits (unit conversion), extreme data
errors (excluded/audited, with a >5%-of-active-tickers halt), or non-round
capital actions (not splits, no adjustment).  AM7 voids the systematic-round-
error halt; only the data-error-share halt remains.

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


_ROUND_RATIOS = [1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 7.0, 10.0, 20.0]
_SIMPLE_RATIOS = _ROUND_RATIOS + [1.0 / r for r in _ROUND_RATIOS]

ROUND_SPLIT = "round_ratio_split"
DATA_ERROR = "data_error"
CAPITAL_ACTION = "capital_action"


def classify_share_jump(ratio: float, roundness_tol: float = 0.05) -> tuple[str, float]:
    """AM7 three-class jump classification.

    (i) within 5% of a round split ratio {1.5,2,2.5,3,4,5,7,10,20} or inverse
        -> round_ratio_split (adjust by the exact round ratio);
    (ii) ratio > 25x or < 1/25x AND not within tolerance of any round ratio
        -> data_error;
    (iii) everything else -> capital_action (not adjusted).  The ordering is
        deliberate: a genuinely round extreme split such as a 20:1 split is a
        split even though it approaches the data-error magnitude boundary.
    """
    r = float(ratio)
    nearest = min(_SIMPLE_RATIOS, key=lambda q: abs(np.log(r / q)))
    if abs(r / nearest - 1.0) <= roundness_tol:
        return ROUND_SPLIT, float(nearest)
    if r > 25.0 or r < 1.0 / 25.0:
        return DATA_ERROR, r
    return CAPITAL_ACTION, float(nearest)


def detect_share_jumps(shares: pd.DataFrame, threshold: float,
                       roundness_tol: float = 0.05) -> dict:
    """Detect and classify jumps in the PIT share-count series for one ticker.

    shares: (effective_date, value) rows where effective_date is the knowledge
    (filing) date.  Returns {effective_date: event-dict}.  Backward-compatible
    keys are retained (`validated` means exactly the round-ratio-split class),
    plus AM7 `classification` and per-event observed/round ratios.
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


def _data_error_value_runs(shares: pd.DataFrame, jumps: dict) -> list[dict]:
    """Contiguous runs of the erroneous share value introduced by data-error jumps.

    A data-error jump invalidates only the vintage it introduces.  The run ends
    at the first later filing carrying a different value; that correction (even
    when the corrective transition is itself an extreme ratio) governs from its
    own knowledge date and is not invalidated.  Repeated filings of the same
    erroneous value keep the same contiguous run open.
    """
    s = shares.sort_values("effective_date")
    vals = s["value"].to_numpy(dtype=float)
    dates = s["effective_date"].to_numpy()
    runs = []
    active_i = None
    active_value = None
    for i in range(1, len(vals)):
        d = pd.Timestamp(dates[i])
        if active_i is not None and vals[i] != active_value:
            runs.append({"start": pd.Timestamp(dates[active_i]), "end": d,
                         "erroneous_value": float(active_value)})
            active_i = None
            active_value = None
            # This row is the correction/new governing vintage.  Do not treat
            # the inverse extreme transition as introducing a fresh bad run.
            continue
        ev = jumps.get(d)
        if ev is not None and ev["classification"] == DATA_ERROR:
            active_i = i
            active_value = vals[i]
    if active_i is not None:
        runs.append({"start": pd.Timestamp(dates[active_i]), "end": None,
                     "erroneous_value": float(active_value)})
    return runs


def build_share_unit_factors(shares_so: dict[str, pd.DataFrame],
                             index: pd.DatetimeIndex, cfg_mcap: dict) -> tuple[dict, dict, dict]:
    """Per-ticker round-split event ordering plus AM7 audit.

    Only round-ratio split events are unit-conversion events.  Data errors are
    excluded from adjustment, invalidate only their own contiguous erroneous
    value run, and their ticker share is halt-checked; capital actions are
    correct non-splits and neither adjusted nor invalidated.  AM7 voids the
    former systematic-round-error halt entirely.
    """
    thr = cfg_mcap["split_jump_threshold"]
    data_halt = cfg_mcap.get("data_error_ticker_halt_frac", 0.05)
    factors, data_error_events = {}, {}
    event_rows = []
    counts = {ROUND_SPLIT: 0, DATA_ERROR: 0, CAPITAL_ACTION: 0}
    data_error_tickers = set()
    round_errors = []

    for t, sh in shares_so.items():
        ev = detect_share_jumps(sh, thr)
        if not ev:
            continue
        runs = _data_error_value_runs(sh, ev)
        if runs:
            data_error_events[t] = runs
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
            elif cls == DATA_ERROR:
                data_error_tickers.add(t)
        if ratios:
            factors[t] = ratios

    active_tickers = max(len(shares_so), 1)
    data_error_share = len(data_error_tickers) / active_tickers
    mean_round_error = float(np.mean(round_errors)) if round_errors else 0.0
    audit = {
        "method": "AM7 ex-post units reconciliation from classified share-count jumps",
        "disclosure": ("mcap uses split-unit information technically unavailable at D, "
                       "with zero predictive content, in exchange for eliminating "
                       "artifactual k× size-feature discontinuities"),
        "events": event_rows,
        "events_by_class": {cls: [e for e in event_rows if e["classification"] == cls]
                            for cls in (ROUND_SPLIT, DATA_ERROR, CAPITAL_ACTION)},
        "class_counts": counts,
        "round_ratio_events": counts[ROUND_SPLIT],
        "data_error_events": counts[DATA_ERROR],
        "capital_action_events": counts[CAPITAL_ACTION],
        "data_error_tickers": sorted(data_error_tickers),
        "data_error_ticker_share": data_error_share,
        "data_error_value_runs": data_error_events,
        "mean_round_error": mean_round_error,
        "max_round_error": float(np.max(round_errors)) if round_errors else 0.0,
        # compatibility aliases for existing report consumers
        "validated_events": counts[ROUND_SPLIT],
        "unvalidated_events": counts[DATA_ERROR],
        "unvalidated_tickers": sorted(data_error_tickers),
        "unvalidated_frac": (counts[DATA_ERROR] /
                             max(counts[ROUND_SPLIT] + counts[DATA_ERROR] + counts[CAPITAL_ACTION], 1)),
    }
    if data_error_share > data_halt:
        raise RuntimeError(
            f"AM7 share-count data errors in {data_error_share:.2%} of active tickers "
            f"> {data_halt:.2%} — R1.2 halt")
    return factors, data_error_events, audit


def factor_after(factors: list, D) -> float:
    """AM7 u(t,D): product of round-split ratios ordered after valuation date D.

    This is deliberately an ex-post units reconciliation, not a knowledge-date
    causal information variable: split-unit information technically unavailable
    at D is used solely to express historical share counts in current split
    units.  The event boundary itself is not "after D", so u=1 from the event
    ordering date forward.
    """
    D = pd.Timestamp(D)
    out = 1.0
    for d, r in factors:
        if pd.Timestamp(d) > D:
            out *= r
    return out


def unit_factor_matrix(factors: dict[str, list], index: pd.DatetimeIndex,
                       tickers: list[str] | pd.Index) -> pd.DataFrame:
    """date x ticker ex-post unit-conversion factors under AM7."""
    index = pd.DatetimeIndex(index)
    out = pd.DataFrame(1.0, index=index, columns=list(tickers))
    for t in out.columns:
        ev = factors.get(t, [])
        if ev:
            out[t] = [factor_after(ev, D) for D in index]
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


def invalidation_mask(data_error_runs: dict[str, list], filed: pd.DataFrame,
                      index: pd.DatetimeIndex) -> pd.DataFrame:
    """date x ticker bool — True only while the active share vintage is the
    contiguous erroneous value run introduced by a data-error jump.

    AM7(d): a later filing carrying a different value governs from its own
    knowledge date, so the inverse/corrective jump does not invalidate the
    corrected vintage.  Runs are half-open [start, end); an open-ended run is
    invalid until the end of the observed panel.
    """
    mask = pd.DataFrame(False, index=index, columns=filed.columns)
    for t, runs in data_error_runs.items():
        if t not in filed.columns:
            continue
        fd = filed[t]
        bad = pd.Series(False, index=index)
        for run in runs:
            if isinstance(run, dict):
                start, end = run.get("start"), run.get("end")
            elif isinstance(run, (tuple, list)) and len(run) == 2:
                start, end = run
            else:  # backwards-compatible scalar form: open-ended run start
                start, end = run, None
            start = pd.Timestamp(start)
            inrun = (fd >= start).fillna(False)
            if end is not None and not pd.isna(end):
                inrun &= (fd < pd.Timestamp(end)).fillna(False)
            bad |= inrun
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
    returns the share count's own effective (filing) date per cell — AM7 uses it
    for erroneous-value invalidation (the ex-post split-unit factor itself is
    keyed only on valuation date).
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
