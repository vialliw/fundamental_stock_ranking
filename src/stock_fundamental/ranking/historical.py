"""P1.1 — Historical factor scores (historical reconstruction engine).

Reconstructs historical composite scores for each ticker at 7 past snapshot
dates (plus current = 8 total observations) using point-in-time
``normalized_facts`` and a frozen reference distribution from the current
universe.

The frozen reference (winsorization bounds + sorted reference arrays) is
computed ONCE from the current universe via
:func:`stock_fundamental.ranking.scorer.compute_frozen_reference` and reused
for every historical snapshot. Historical factor values are clipped to the
frozen bounds and mapped to percentiles via
:func:`stock_fundamental.ranking.scorer.percentile_from_reference`.

Point-in-time correctness is delegated entirely to ``MetricsEngine`` — one
fresh instance per snapshot date with ``analysis_date=snapshot_date``. No
separate PIT filter is created here.
"""

from __future__ import annotations

import logging
from datetime import date

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta

from ..config.models import AppConfig, RankingFullConfig
from ..fundamentals.metrics import MetricsEngine
from ..storage.duckdb import DuckDBManager
from .scorer import compute_frozen_reference, percentile_from_reference

logger = logging.getLogger(__name__)

# Anchor -> relativedelta offset from analysis_date (negative = past).
_ANCHOR_DELTAS: dict[str, relativedelta] = {
    "1Q": relativedelta(months=-3),
    "2Q": relativedelta(months=-6),
    "1Y": relativedelta(years=-1),
    "1Y+1Q": relativedelta(years=-1, months=-3),
    "1Y+2Q": relativedelta(years=-1, months=-6),
    "2Y": relativedelta(years=-2),
    "3Y": relativedelta(years=-3),
}


def snapshot_dates(analysis_date: date, anchors: list[str]) -> list[date]:
    """Return the list of snapshot dates: current first, then each anchor.

    Uses ``dateutil.relativedelta`` for month/year subtraction so that
    month-end boundaries are handled correctly (e.g. Aug 29 - 3 months =
    May 29).
    """
    dates = [analysis_date]  # current first
    for anchor in anchors:
        dates.append(analysis_date + _ANCHOR_DELTAS[anchor])
    return dates


# Capture a reference to the module-level helper before it is shadowed by the
# ``snapshot_dates`` parameter of ``reconstruct_historical_scores``.
_compute_snapshot_dates = snapshot_dates


def reconstruct_historical_scores(
    db: DuckDBManager,
    analysis_date: date,
    ranking_cfg: RankingFullConfig,
    app_config: AppConfig,
    frozen_reference: dict[str, dict],
    snapshot_dates: list[date] | None = None,
    precomputed_metrics: dict[date, pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """Reconstruct historical composite scores at trajectory anchor dates.

    Args:
        db: DuckDB connection
        analysis_date: current analysis date
        ranking_cfg: ranking configuration
        app_config: app configuration
        frozen_reference: frozen winsorization bounds + reference arrays
            (from :func:`compute_frozen_reference`)
        snapshot_dates: list of snapshot dates (default: current + 7
            anchors from ``ranking_cfg.momentum.trajectory_anchors``)
        precomputed_metrics: optional mapping of ``snapshot_date -> metrics``
            to skip the (slow) ``MetricsEngine.calculate()`` call for snapshots
            whose PIT metrics have already been computed by the caller. When a
            snapshot date is present in this mapping, the precomputed metrics
            are used directly (they are still PIT-filtered by
            ``MetricsEngine`` — the caller must have produced them via
            ``MetricsEngine(..., analysis_date=snapshot_date).calculate()``).
            Snapshots not in the mapping are computed fresh via
            ``MetricsEngine``. This is a pure optimization; the default
            behavior (compute every snapshot via ``MetricsEngine``) is
            unchanged when this is ``None``.

    Returns:
        DataFrame with one row per (ticker, snapshot_date). Columns include
        ``ticker``, ``snapshot_date``, ``methodology_version``,
        ``composite_score``, ``{group}_score`` for each group,
        ``{factor}_score`` for each scored factor, ``data_quality_score``,
        and ``snapshot_observation_count`` (per-ticker count of non-null
        composite_score observations across all snapshots, computed AFTER
        all snapshots are generated).
    """
    if snapshot_dates is None:
        snapshot_dates = _compute_snapshot_dates(
            analysis_date, ranking_cfg.momentum.trajectory_anchors
        )
    if precomputed_metrics is None:
        precomputed_metrics = {}

    all_factors = ranking_cfg.all_factor_names()
    methodology_version = ranking_cfg.methodology_version
    snapshot_frames: list[pd.DataFrame] = []

    for snap_date in snapshot_dates:
        if snap_date in precomputed_metrics:
            metrics = precomputed_metrics[snap_date]
        else:
            engine = MetricsEngine(db, app_config=app_config, analysis_date=snap_date)
            metrics = engine.calculate()
        if metrics is None or metrics.empty:
            logger.warning("No metrics for snapshot %s; skipping", snap_date)
            continue

        snap_df = _score_snapshot(
            metrics, ranking_cfg, frozen_reference, all_factors, methodology_version
        )
        if snap_df.empty:
            continue
        snap_df["snapshot_date"] = pd.to_datetime(snap_date)
        snapshot_frames.append(snap_df)

    if not snapshot_frames:
        return pd.DataFrame()

    historical = pd.concat(snapshot_frames, ignore_index=True)
    # P5-T6 R41: this path is the frozen-reference comparability series —
    # the reference comes from the CURRENT universe by design.
    historical["score_type"] = "comparability"
    historical["membership_label"] = "unknown"

    # snapshot_observation_count: per-ticker count of non-null composite_score
    # observations across ALL generated snapshots (0-8). Computed AFTER all
    # snapshots are generated.
    obs_count = (
        historical.groupby("ticker")["composite_score"]
        .apply(lambda s: int(s.notna().sum()))
        .to_dict()
    )
    historical["snapshot_observation_count"] = historical["ticker"].map(obs_count).astype(int)

    return historical


_HIST_COLS = [
    "ticker", "snapshot_date", "methodology_version", "composite_score",
    "growth_score", "profitability_score", "cash_generation_score",
    "balance_sheet_score", "shareholder_quality_score", "stability_score",
    "data_quality_score", "score_type", "membership_label",
]


def reconstruct_pit_strict(
    db: DuckDBManager,
    analysis_date: date,
    ranking_cfg: RankingFullConfig,
    app_config: AppConfig,
    snapshot_dates: list[date] | None = None,
) -> pd.DataFrame:
    """P5-T6 R39–R41: strict point-in-time reconstruction.

    For each snapshot date T: metrics are PIT-filtered by ``MetricsEngine``
    (filed <= T), the universe is restricted to ``company_membership`` at T
    (R36/R38), and scores use the **as-of cross-sectional** construction —
    the same ``score_universe`` transform applied to the T-eligible
    universe (R40; no imported current-day reference). Methodology/config
    is the fixed recorded version — declared limitation per R40a.

    Membership labelling (R38): each row carries ``membership_label`` =
    the ticker's interval confidence at T; outputs built on
    non-``verified`` membership are therefore marked
    ``reconstructed``/``unknown`` rather than implied-verified.
    """
    from ..storage.membership import members_at
    from .scorer import score_universe

    if snapshot_dates is None:
        snapshot_dates = _compute_snapshot_dates(
            analysis_date, ranking_cfg.momentum.trajectory_anchors
        )
    frames: list[pd.DataFrame] = []
    for snap in snapshot_dates:
        metrics = MetricsEngine(
            db, app_config=app_config, analysis_date=snap
        ).calculate()
        if metrics is None or metrics.empty:
            logger.warning("pit_strict: no metrics at %s; skipping", snap)
            continue
        resolved = members_at(db, snap)
        if resolved:
            metrics = metrics[metrics["ticker"].isin(resolved)]
        else:
            logger.warning(
                "pit_strict: company_membership empty at %s — "
                "unrestricted universe, labelled 'unknown'", snap,
            )
        if metrics.empty:
            continue
        labels = metrics["ticker"].map(
            lambda t: resolved.get(t, "unknown"))
        snap_df = score_universe(metrics, ranking_cfg, snap)
        if snap_df.empty:
            continue
        snap_df["snapshot_date"] = pd.to_datetime(snap)
        snap_df["score_type"] = "pit_strict"
        snap_df["membership_label"] = labels.values
        frames.append(snap_df)

    if not frames:
        return pd.DataFrame()
    historical = pd.concat(frames, ignore_index=True)
    for col in _HIST_COLS:
        if col not in historical.columns:
            historical[col] = np.nan
    obs_count = (
        historical.groupby("ticker")["composite_score"]
        .apply(lambda s: int(s.notna().sum()))
        .to_dict()
    )
    historical["snapshot_observation_count"] = (
        historical["ticker"].map(obs_count).astype(int))
    return historical


def _score_snapshot(
    metrics: pd.DataFrame,
    ranking_cfg: RankingFullConfig,
    frozen_reference: dict[str, dict],
    all_factors: list[str],
    methodology_version: str,
) -> pd.DataFrame:
    """Score a single PIT-filtered metrics snapshot using the frozen reference.

    Mirrors :func:`score_universe`'s factor transformation (winsorize ->
    percentile -> inverse -> group -> composite) but with frozen winsorization
    bounds and frozen-reference percentile mapping instead of cross-sectional
    ranking.
    """
    df = metrics.copy()
    present_factors = [f for f in all_factors if f in df.columns]

    # P0.5-fix D2: skip tickers with zero non-null metrics (same filter as the
    # current scorer) so the historical universe matches the current scorer's
    # universe at the current date (parity, R5).
    if present_factors and "ticker" in df.columns:
        has_any_metric = df[present_factors].notna().any(axis=1)
        skipped = df.loc[~has_any_metric, "ticker"].tolist()
        if skipped:
            logger.info(
                "Skipping %d ticker(s) with zero non-null metrics at snapshot: %s",
                len(skipped),
                skipped[:10],
            )
        df = df.loc[has_any_metric]
        if df.empty:
            return pd.DataFrame()

    # Factor scores via frozen reference (R2/R4)
    for f in present_factors:
        if not pd.api.types.is_numeric_dtype(df[f]):
            logger.warning("Skipping non-numeric ranking factor at snapshot: %s", f)
            continue
        if f not in frozen_reference:
            # Factor is numeric but has no frozen reference (e.g. it was
            # all-NaN in the current universe so compute_frozen_reference
            # skipped it). score_universe would winsorize -> rank -> fillna(50)
            # producing a neutral 50 for every ticker; replicate that here so
            # group scores match (parity, R5) and historical snapshots get a
            # sensible neutral fallback when no reference distribution exists.
            df[f"{f}_score"] = 50.0
            continue
        ref = frozen_reference[f]
        lower = ref["lower"]
        upper = ref["upper"]
        reference = ref["reference"]
        values = pd.to_numeric(df[f], errors="coerce").replace([np.inf, -np.inf], np.nan)
        # Clip to frozen winsorization bounds (NaN preserved)
        clipped = values.clip(lower, upper)
        # Map each value to a percentile via the frozen reference array
        score = clipped.apply(lambda x: percentile_from_reference(reference, x))
        if f in ranking_cfg.inverse_factors:
            score = 100.0 - score
        df[f"{f}_score"] = score.fillna(50.0)  # neutral

    # Group scores (weighted average of available factor scores)
    for group_name, group_cfg in ranking_cfg.groups.items():
        factor_cols = [
            f"{f.name}_score" for f in group_cfg.factors if f"{f.name}_score" in df.columns
        ]
        if factor_cols:
            df[f"{group_name}_score"] = df[factor_cols].mean(axis=1)
        else:
            df[f"{group_name}_score"] = 50.0

    # Composite score (weighted sum of group scores)
    df["composite_score"] = 0.0
    for group_name, group_cfg in ranking_cfg.groups.items():
        df["composite_score"] += df[f"{group_name}_score"] * group_cfg.weight

    df["methodology_version"] = methodology_version
    return df
