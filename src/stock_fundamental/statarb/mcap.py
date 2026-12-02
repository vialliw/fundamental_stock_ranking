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


# AM13(a): round-ratio candidacy tightened.  5% bands of consecutive integers
# overlap above 9.5x, so the AM11 dense-integer rule was non-discriminative and
# serial-dilution jumps (QXO 77.02x, CIFR 11.47x) masqueraded as splits.  The
# candidate stage is now within 3% of an integer in [2,50] (integers above 50
# excluded entirely — genuine forward splits larger than 50:1 do not occur in
# practice) or a half-integer n/2 for odd n in [3,15], or the inverse of either.
# Candidacy alone is necessary but not sufficient: detect_share_jumps applies
# the post-event stability validation stage on top.
_ROUND_BASE_RATIOS = sorted(set(
    [float(k) for k in range(2, 51)]
    + [n / 2.0 for n in range(3, 16, 2)]
))
_SIMPLE_RATIOS = _ROUND_BASE_RATIOS + [1.0 / r for r in _ROUND_BASE_RATIOS]

ROUND_SPLIT = "round_ratio_split"
DATA_ERROR = "data_error"
CAPITAL_ACTION = "capital_action"


def classify_share_jump(ratio: float, roundness_tol: float = 0.03) -> tuple[str, float]:
    """AM13(a) three-class jump classification (candidate stage).

    (i) r (or 1/r) within 3% of a positive integer in [2,50], or within 3%
        of a half-integer n/2 for odd n in [3,15], -> round_ratio_split
        candidate (adjust by the exact round ratio in the observed direction),
        SUBJECT to the post-event stability validation in detect_share_jumps;
    (ii) ratio > 25x or < 1/25x AND not round under (i) -> data_error;
    (iii) everything else -> capital_action (not adjusted).  The ordering is
        deliberate: a genuinely round extreme split such as CMG's 50:1 is a
        split even though it exceeds the data-error magnitude boundary.
    """
    r = float(ratio)
    nearest = min(_SIMPLE_RATIOS, key=lambda q: abs(np.log(r / q)))
    if abs(r / nearest - 1.0) <= roundness_tol + 1e-12:
        return ROUND_SPLIT, float(nearest)
    if r > 25.0 or r < 1.0 / 25.0:
        return DATA_ERROR, r
    return CAPITAL_ACTION, float(nearest)


def detect_share_jumps(shares: pd.DataFrame, threshold: float,
                       roundness_tol: float = 0.03,
                       stability_drift: float = 0.25,
                       stability_filings: int = 3) -> dict:
    """Detect and classify jumps in the PIT share-count series for one ticker.

    shares: (effective_date, value) rows where effective_date is the knowledge
    (filing) date.  Returns {effective_date: event-dict}.  Backward-compatible
    keys are retained (`validated` means exactly the round-ratio-split class),
    plus AM7 `classification` and per-event observed/round ratios.

    AM13(a) stage (ii): round-ratio candidacy is necessary but not sufficient.
    A candidate is validated only when the share count remains within
    +/- ``stability_drift`` cumulative drift of the immediate post-jump value
    over the up-to-``stability_filings`` filings following the jump.  Serial
    dilution keeps compounding after the jump, fails validation, and is
    reclassified capital_action with the stability evidence retained on the
    event.  Filings belonging to a reversion-proven erroneous run (AM11(b))
    are excluded from the stability evidence — an erroneous old-scale print
    cannot destroy a genuine split's validation (AM14).  When no post-jump
    filings exist there is no contradicting evidence and the candidate
    validates with ``n_filings == 0`` recorded.
    """
    s = shares.sort_values("effective_date")
    vals = s["value"].to_numpy(dtype=float)
    dates = s["effective_date"].to_numpy()
    n = len(vals)
    # Reversion-proven erroneous rows are not genuine share-count evidence.
    bad_rows: set[int] = set()
    if n >= 3:
        for run in _data_error_value_runs(s, jump_threshold=threshold):
            start = pd.Timestamp(run["start"])
            end = run.get("end")
            end = pd.Timestamp(end) if end is not None and not pd.isna(end) else None
            for j in range(n):
                dj = pd.Timestamp(dates[j])
                if dj >= start and (end is None or dj < end):
                    bad_rows.add(j)
    out = {}
    for i in range(1, n):
        if vals[i - 1] <= 0 or vals[i] <= 0:
            continue
        r = float(vals[i] / vals[i - 1])
        if r >= threshold or r <= 1.0 / threshold:
            cls, nearest = classify_share_jump(r, roundness_tol)
            is_split = cls == ROUND_SPLIT
            stability = None
            if is_split:
                post = vals[i]
                checked = 0
                max_drift = 0.0
                passed = True
                for j in range(i + 1, n):
                    if checked >= stability_filings:
                        break
                    if j in bad_rows or vals[j] <= 0:
                        continue
                    drift = abs(float(vals[j] / post) - 1.0)
                    max_drift = max(max_drift, drift)
                    checked += 1
                    if drift > stability_drift:
                        passed = False
                stability = {
                    "n_filings": int(checked),
                    "max_cumulative_drift": float(max_drift),
                    "tolerance": float(stability_drift),
                    "passed": bool(passed),
                }
                if not passed:
                    # Serial dilution masquerading as a split: real capital
                    # action, no unit-conversion factor.
                    cls = CAPITAL_ACTION
                    is_split = False
            out[pd.Timestamp(dates[i])] = {
                "factor": float(nearest) if is_split else float(r),
                "validated": bool(is_split),
                "classification": cls,
                "ratio": r,
                "nearest_simple": float(nearest),
                "round_error": float(abs(r / nearest - 1.0)) if is_split else np.nan,
                "stability": stability,
            }
    return out


def _data_error_value_runs(shares: pd.DataFrame, jumps: dict | None = None,
                           jump_threshold: float = 1.4,
                           reversion_scale: float = 5.0,
                           lookahead_filings: int = 3) -> list[dict]:
    """AM11(b) reversion-only erroneous-run attribution.

    An extreme jump is not, by itself, proof that either side is erroneous.
    The post-jump excursion is invalidated only when the series returns to the
    pre-jump magnitude scale (within ``reversion_scale`` x of the pre-jump
    value) within the next ``lookahead_filings`` filings.  Without that
    reversion the jump is accepted as real and no run is invalidated.

    Interpretive detail: mere entry into the 5x magnitude band is not treated
    as the terminal correction if the very next filing is another jump-class
    transition.  In an oscillation such as 100 -> 1 -> 50 -> 100, the 50 print
    is still part of the excursion; the excursion ends at the stable 100
    resumption, so both transient prints are invalidated.  A correction that
    is the last observed filing, repeats, or drifts normally (sub-threshold)
    is terminal — the CMG 2022 correction therefore remains valid.
    """
    del jumps  # classification is intentionally irrelevant to reversion evidence
    s = shares.sort_values("effective_date")
    vals = s["value"].to_numpy(dtype=float)
    dates = s["effective_date"].to_numpy()
    n = len(vals)
    if n < 3:
        return []

    invalid_rows = np.zeros(n, dtype=bool)
    for i in range(1, n):
        if vals[i - 1] <= 0 or vals[i] <= 0:
            continue
        r = float(vals[i] / vals[i - 1])
        # Reversion evidence is examined for every extreme transition, even
        # when the one-sided ratio is near a round integer (100 -> 1 is a
        # round 1/100 ratio but is an erroneous oscillation if it reverts).
        if not (r > 25.0 or r < 1.0 / 25.0):
            continue
        pre = float(vals[i - 1])
        lo, hi = pre / reversion_scale, pre * reversion_scale
        scan_end = min(n, i + 1 + lookahead_filings)
        within = []
        terminal = None
        for k in range(i + 1, scan_end):
            if vals[k] <= 0 or not (lo <= vals[k] <= hi):
                continue
            within.append(k)
            if k == n - 1:
                terminal = k
                break
            step = float(vals[k + 1] / vals[k]) if vals[k] > 0 else np.inf
            stable_next = (1.0 / jump_threshold) < step < jump_threshold
            if stable_next:
                terminal = k
                break
            # AM14: if the series instead jumps back to the POST-JUMP magnitude
            # scale, the within-scale print is itself the erroneous transient
            # and the post-jump reading is the stability-validated one — the
            # reversion hypothesis collapses and this jump invalidates nothing.
            # (Genuine-split probe 100 -> 5000 -> 5005 -> 100 -> 5000 -> 5001:
            # the old-scale print must invalidate alone; the validated 50x
            # factor and correct post-split vintages survive.)  The erroneous
            # within-scale print is attributed by its own extreme-transition
            # scan, which does find a stable terminal at the post-jump scale.
            if (vals[k + 1] > 0
                    and abs(np.log(float(vals[k + 1]) / float(vals[i]))) <= np.log(reversion_scale)):
                within = []
                terminal = None
                break
            # Otherwise the within-scale print is itself jumping away again;
            # keep scanning for the stable resumption of the natural scale.
        if terminal is None and within:
            # The literal magnitude reversion occurred but the scan ended
            # before a stable boundary could be proven.  Use the last within-
            # scale filing in the statutory three-filing window as the boundary
            # rather than inventing an open-ended invalidation.
            terminal = within[-1]
        if terminal is not None:
            invalid_rows[i:terminal] = True

    runs = []
    i = 0
    while i < n:
        if not invalid_rows[i]:
            i += 1
            continue
        j = i + 1
        while j < n and invalid_rows[j]:
            j += 1
        vals_run = [float(x) for x in vals[i:j]]
        uniq = sorted(set(vals_run))
        end = pd.Timestamp(dates[j]) if j < n else None
        runs.append({
            "start": pd.Timestamp(dates[i]),
            "end": end,
            "erroneous_value": float(uniq[0]) if len(uniq) == 1 else np.nan,
            "erroneous_values": uniq,
            "n_filings": int(j - i),
            # Every transition at an invalid-row filing is into an erroneous
            # print; the end date is the transition out of the excursion.
            "suppressed_transition_dates": (
                [pd.Timestamp(x) for x in dates[i:j]]
                + ([end] if end is not None else [])
            ),
        })
        i = j
    return runs


def build_share_unit_factors(shares_so: dict[str, pd.DataFrame],
                             index: pd.DatetimeIndex, cfg_mcap: dict,
                             active_universe_tickers=None) -> tuple[dict, dict, dict]:
    """Per-ticker round-split event ordering plus AM11 audit.

    Only round-ratio split events are unit-conversion events, and transitions
    into or out of an AM11(b) invalidated erroneous excursion never generate
    conversion factors.  Data-error classification remains ratio-based; the
    erroneous-vintage invalidation itself is strictly reversion-proven.
    ``active_universe_tickers`` may be an iterable of distinct active universe
    tickers or an integer count; AM11(c) makes that active-universe count the
    data-error-share denominator.  If omitted, the backwards-compatible
    share-series count is used (unit tests and small direct probes only).
    """
    thr = cfg_mcap["split_jump_threshold"]
    data_halt = cfg_mcap.get("data_error_ticker_halt_frac", 0.05)
    factors, data_error_events = {}, {}
    event_rows = []
    counts = {ROUND_SPLIT: 0, DATA_ERROR: 0, CAPITAL_ACTION: 0}
    data_error_tickers = set()
    round_errors = []
    suppressed_round_events = 0
    stability_rejected = []

    for t, sh in shares_so.items():
        ev = detect_share_jumps(sh, thr)
        if not ev:
            continue
        runs = _data_error_value_runs(sh, ev, jump_threshold=thr)
        if runs:
            data_error_events[t] = runs
        suppressed_dates = {
            pd.Timestamp(x) for run in runs
            for x in run.get("suppressed_transition_dates", [])
        }
        events = sorted(ev.items())
        ratios = []
        for d, e in events:
            cls = e["classification"]
            counts[cls] += 1
            invalidation_boundary = pd.Timestamp(d) in suppressed_dates
            stab = e.get("stability")
            row = {"ticker": t, "effective_date": d,
                   "classification": cls, "ratio": e["ratio"],
                   "nearest_simple": e["nearest_simple"],
                   "round_error": e["round_error"],
                   "invalidation_boundary": bool(invalidation_boundary),
                   "factor_suppressed": bool(cls == ROUND_SPLIT and invalidation_boundary)}
            if stab is not None:
                row["stability"] = stab
                if not stab["passed"]:
                    row["stability_rejected"] = True
                    stability_rejected.append(row)
            event_rows.append(row)
            if cls == ROUND_SPLIT:
                round_errors.append(float(e["round_error"]))
                if invalidation_boundary:
                    suppressed_round_events += 1
                else:
                    ratios.append((d, e["factor"]))
            elif cls == DATA_ERROR:
                data_error_tickers.add(t)
        if ratios:
            factors[t] = ratios

    if active_universe_tickers is None:
        active_tickers = max(len(shares_so), 1)
        denominator_source = "share_series_count_fallback"
    elif isinstance(active_universe_tickers, (int, np.integer)):
        active_tickers = max(int(active_universe_tickers), 1)
        denominator_source = "active_universe_ticker_count"
    else:
        active_tickers = max(len(set(active_universe_tickers)), 1)
        denominator_source = "active_universe_ticker_count"
    data_error_share = len(data_error_tickers) / active_tickers
    mean_round_error = float(np.mean(round_errors)) if round_errors else 0.0
    audit = {
        "method": "AM11 ex-post units reconciliation from classified share-count jumps with reversion-only error invalidation",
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
        "data_error_ticker_share_denominator": int(active_tickers),
        "data_error_ticker_share_denominator_source": denominator_source,
        "share_series_ticker_count": int(len(shares_so)),
        "suppressed_round_transition_events": int(suppressed_round_events),
        # AM13(b) canonical-ratio sanity evidence: integer distribution of the
        # validated (stability-passed, non-suppressed) split events.  Real
        # world splits cluster at 2/3/4/5/10/20/50; inverse factors are
        # reverse splits.
        "validated_split_integer_distribution": _split_factor_distribution(factors),
        # AM13(a) serial-dilution masquerade evidence: round candidates that
        # failed post-event stability validation and were reclassified
        # capital_action, enumerated with their drift evidence.
        "stability_rejected_candidates": stability_rejected,
        "stability_rejected_count": int(len(stability_rejected)),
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


def _split_factor_distribution(factors: dict[str, list]) -> dict:
    """{factor-label: count} over the validated split events that actually
    enter the per-ticker factor series (stability-passed and not suppressed
    by erroneous-excursion attribution)."""
    dist: dict[str, int] = {}
    for t in sorted(factors):
        for d, f in factors[t]:
            label = ("%g" % float(f))
            dist[label] = dist.get(label, 0) + 1
    return dict(sorted(dist.items(), key=lambda kv: -kv[1]))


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
        vds = pd.to_numeric(m["value_ds"], errors="coerce")
        vso = pd.to_numeric(m["value_so"], errors="coerce")
        valid = np.isfinite(vds) & np.isfinite(vso) & (vso > 0)
        ratios.extend((vds[valid] / vso[valid]).dropna().tolist())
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
