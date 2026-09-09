"""P1.2 — Fundamental momentum, slope, momentum-confidence.

Consumes the P1.1 ``historical_scores`` trajectory (8 snapshots per
ticker) and emits per-ticker momentum fields that are attached to the
current ``ranking_results`` output.

Key design decisions (see ``docs/tasks/P1.2_momentum_slope_quadrant_0908.md``):

- Momentum consumes ``historical_scores`` (NOT ``ranking_results`` diffs).
- Methodology-version isolation (Gate 1a): only the active
  ``methodology_version`` is consumed.
- Analysis-date trajectory isolation (Gate 1b): only the eight canonical
  snapshot dates for the requested ``analysis_date`` are consumed.
- Trajectory-integrity defensive validation (Gate 1c): duplicate
  ``(ticker, snapshot_date, methodology_version)`` rows are detected and
  excluded. This is a defensive check — it does NOT prove trajectory
  identity (the current ``historical_scores`` schema does not store
  ``analysis_date``).
- Momentum formula: ``0.5*1Q + 0.3*(1Y/4) + 0.2*slope`` with
  re-normalization when a component is NaN (Gate 2).
- ``quality_trend = INSUFFICIENT_HISTORY`` does NOT imply
  ``fundamental_momentum = NaN`` (Gate 2a).
- Slope uses actual elapsed time in quarters (Gate 3).
- Momentum confidence is multiplicative (Gate 4).
- ``snapshot_observation_count`` stored value takes precedence (Gate 4a).
"""

from __future__ import annotations

import logging
from datetime import date

import numpy as np
import pandas as pd

from ..config.models import RankingFullConfig
from .historical import snapshot_dates

logger = logging.getLogger(__name__)


def _slope(
    snapshot_dates_list: list[date],
    scores: list[float],
    analysis_date: date,
) -> float:
    """OLS slope of composite_score vs elapsed quarters.

    Uses unrounded ``composite_score`` values; only the final slope is
    rounded by the caller.
    """
    pairs = [
        ((d - analysis_date).days / 91.25, s)
        for d, s in zip(snapshot_dates_list, scores)
        if not pd.isna(s)
    ]
    if len(pairs) < 2:
        return float("nan")
    xs = np.array([p[0] for p in pairs], dtype=float)
    ys = np.array([p[1] for p in pairs], dtype=float)
    if xs.std() == 0:
        return float("nan")  # degenerate: all snapshots at the same date
    slope = np.cov(xs, ys, bias=False)[0, 1] / np.var(xs, ddof=1)
    return float(slope)


def _quality_trend(
    score_change_1q: float,
    threshold_improving: float,
    threshold_deteriorating: float,
) -> str:
    if pd.isna(score_change_1q):
        return "INSUFFICIENT_HISTORY"
    if score_change_1q > threshold_improving:
        return "IMPROVING"
    if score_change_1q < threshold_deteriorating:
        return "DETERIORATING"
    return "STABLE"


def _compute_momentum(
    score_change_1q: float,
    score_change_1y: float,
    slope: float,
    weights: dict[str, float],
) -> float:
    """Weighted sum with re-normalization when a component is NaN."""
    components = {
        "score_change_1q": score_change_1q,
        "score_change_1y": score_change_1y / 4.0 if not pd.isna(score_change_1y) else float("nan"),
        "slope": slope,
    }
    available = {k: v for k, v in components.items() if not pd.isna(v)}
    if not available:
        return float("nan")
    total_weight = sum(weights[k] for k in available)
    if total_weight == 0:
        return float("nan")
    momentum = sum((weights[k] / total_weight) * v for k, v in available.items())
    return round(momentum, 2)


def add_momentum(
    results: pd.DataFrame,
    historical: pd.DataFrame,
    ranking_cfg: RankingFullConfig,
    analysis_date: date,
) -> pd.DataFrame:
    """Attach P1.2 momentum fields to the current ranking results.

    Args:
        results: current ranking_results DataFrame (one row per ticker).
        historical: P1.1 historical_scores DataFrame (one row per
            (ticker, snapshot_date), 8 snapshots per ticker). Must
            contain at least: ticker, snapshot_date, composite_score,
            data_quality_score.
        ranking_cfg: ranking configuration (momentum weights, thresholds).
        analysis_date: current analysis date (the "now" for momentum).

    Returns:
        results with added columns: score_change_1q, score_change_1y,
        quality_trend, fundamental_momentum, slope,
        momentum_observation_count, momentum_history_years,
        momentum_confidence.
    """
    results = results.copy()

    # Initialize all momentum columns with NaN/INSUFFICIENT_HISTORY defaults
    results["score_change_1q"] = float("nan")
    results["score_change_1y"] = float("nan")
    results["quality_trend"] = "INSUFFICIENT_HISTORY"
    results["fundamental_momentum"] = float("nan")
    results["slope"] = float("nan")
    results["momentum_observation_count"] = 0
    results["momentum_history_years"] = float("nan")
    results["momentum_confidence"] = 0.0

    # Graceful degradation: empty or None historical
    if historical is None or historical.empty:
        logger.warning(
            "add_momentum: historical_scores is empty; "
            "all momentum fields set to NaN/INSUFFICIENT_HISTORY."
        )
        return results

    mcfg = ranking_cfg.momentum
    methodology_version = ranking_cfg.methodology_version
    weights = mcfg.momentum_weights

    # Gate 1a: methodology-version isolation
    filtered = historical[
        historical["methodology_version"] == methodology_version
    ].copy()

    # Gate 1b: analysis-date trajectory isolation — eight canonical dates
    expected_dates = snapshot_dates(analysis_date, mcfg.trajectory_anchors)
    expected_dates_set = set(expected_dates)

    # Normalize snapshot_date to date objects for comparison
    if pd.api.types.is_datetime64_any_dtype(filtered["snapshot_date"]):
        filtered["snapshot_date"] = filtered["snapshot_date"].dt.date
    elif filtered["snapshot_date"].dtype == object:
        filtered["snapshot_date"] = pd.to_datetime(
            filtered["snapshot_date"], errors="coerce"
        ).dt.date

    filtered = filtered[filtered["snapshot_date"].isin(expected_dates_set)]

    if filtered.empty:
        logger.warning(
            "add_momentum: no historical_scores rows match methodology_version=%s "
            "and the eight canonical snapshot dates for analysis_date=%s; "
            "all momentum fields set to NaN/INSUFFICIENT_HISTORY.",
            methodology_version,
            analysis_date,
        )
        return results

    # Gate 1c: trajectory-integrity defensive validation — duplicate detection
    dup_keys = (
        filtered.groupby(["ticker", "snapshot_date", "methodology_version"])
        .size()
        .reset_index(name="n")
    )
    ambiguous_tickers = set(dup_keys.loc[dup_keys["n"] > 1, "ticker"])
    if ambiguous_tickers:
        logger.error(
            "Trajectory ambiguity: %d ticker(s) have duplicate "
            "(ticker, snapshot_date, methodology_version) rows in the "
            "selected eight-date trajectory; excluding them from momentum.",
            len(ambiguous_tickers),
        )
        filtered = filtered[~filtered["ticker"].isin(ambiguous_tickers)]

    if filtered.empty:
        return results

    # Map: ticker -> {snapshot_date -> composite_score}
    # Also track snapshot_observation_count if present
    has_stored_obs_count = "snapshot_observation_count" in filtered.columns

    # Build per-ticker trajectory
    tickers_in_results = set(results["ticker"].tolist())
    filtered = filtered[filtered["ticker"].isin(tickers_in_results)]

    for ticker, group in filtered.groupby("ticker"):
        if ticker not in tickers_in_results:
            continue

        # Build date -> score map (unrounded composite_score for regression)
        date_score = {}
        for _, row in group.iterrows():
            d = row["snapshot_date"]
            if isinstance(d, pd.Timestamp):
                d = d.date()
            date_score[d] = row["composite_score"]

        # Current snapshot must be present for a valid trajectory
        if analysis_date not in date_score:
            continue

        # Score changes
        current_score = date_score[analysis_date]

        # 1Q anchor date
        one_q_date = analysis_date
        for i, d in enumerate(expected_dates):
            if i == 1:  # second date is 1Q anchor
                one_q_date = d
                break
        # More robust: use the snapshot_dates helper ordering
        # expected_dates[0] = analysis_date (current)
        # expected_dates[1] = 1Q anchor
        # expected_dates[3] = 1Y anchor (index 3 in [now, 1Q, 2Q, 1Y, ...])
        one_q_date = expected_dates[1]
        one_y_date = expected_dates[3]

        score_change_1q = (
            current_score - date_score[one_q_date]
            if one_q_date in date_score and not pd.isna(date_score[one_q_date])
            else float("nan")
        )
        score_change_1y = (
            current_score - date_score[one_y_date]
            if one_y_date in date_score and not pd.isna(date_score[one_y_date])
            else float("nan")
        )

        # Slope: OLS regression over all available (date, score) pairs
        snap_dates_list = list(date_score.keys())
        scores_list = [date_score[d] for d in snap_dates_list]
        slope = _slope(snap_dates_list, scores_list, analysis_date)

        # Momentum observation count
        non_nan_count = sum(1 for s in scores_list if not pd.isna(s))

        if has_stored_obs_count:
            stored_count = group["snapshot_observation_count"].iloc[0]
            if not pd.isna(stored_count):
                stored_count = int(stored_count)
                if stored_count != non_nan_count:
                    logger.warning(
                        "Ticker %s: stored snapshot_observation_count=%d "
                        "differs from recomputed count=%d; using stored value.",
                        ticker,
                        stored_count,
                        non_nan_count,
                    )
                obs_count = stored_count
            else:
                obs_count = non_nan_count
        else:
            obs_count = non_nan_count

        # Clamp to [0, 8]
        obs_count = max(0, min(8, obs_count))

        # Momentum history years
        valid_dates = [
            d for d, s in date_score.items() if not pd.isna(s)
        ]
        if valid_dates:
            earliest = min(valid_dates)
            if isinstance(earliest, pd.Timestamp):
                earliest = earliest.date()
            history_years = (analysis_date - earliest).days / 365.25
            history_years = min(history_years, mcfg.max_history_years)
            history_years = round(history_years, 2)
        else:
            history_years = float("nan")

        # Fundamental momentum with re-normalization
        fundamental_momentum = _compute_momentum(
            score_change_1q, score_change_1y, slope, weights
        )

        # If fewer than min_history_snapshots non-NaN snapshots, momentum is NaN
        if non_nan_count < mcfg.min_history_snapshots:
            fundamental_momentum = float("nan")

        # Quality trend
        qt = _quality_trend(
            score_change_1q,
            mcfg.threshold_improving,
            mcfg.threshold_deteriorating,
        )

        # Momentum confidence (multiplicative)
        if obs_count < 2:
            momentum_confidence = 0.0
        else:
            observation_factor = min(1.0, obs_count / mcfg.min_required_observations)
            history_factor = (
                min(1.0, history_years / mcfg.max_history_years)
                if not pd.isna(history_years)
                else 0.0
            )
            momentum_confidence = round(observation_factor * history_factor, 2)

        # Round outputs
        score_change_1q = (
            round(score_change_1q, 2) if not pd.isna(score_change_1q) else float("nan")
        )
        score_change_1y = (
            round(score_change_1y, 2) if not pd.isna(score_change_1y) else float("nan")
        )
        slope = round(slope, 2) if not pd.isna(slope) else float("nan")

        # Write to results
        idx = results.index[results["ticker"] == ticker]
        if len(idx) == 0:
            continue
        idx = idx[0]
        results.at[idx, "score_change_1q"] = score_change_1q
        results.at[idx, "score_change_1y"] = score_change_1y
        results.at[idx, "quality_trend"] = qt
        results.at[idx, "fundamental_momentum"] = fundamental_momentum
        results.at[idx, "slope"] = slope
        results.at[idx, "momentum_observation_count"] = obs_count
        results.at[idx, "momentum_history_years"] = history_years
        results.at[idx, "momentum_confidence"] = momentum_confidence

    return results
