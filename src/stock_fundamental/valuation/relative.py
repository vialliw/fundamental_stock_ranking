"""P3.3 relative valuation — cheap percentiles, sufficiency, score.

Computed on the merged ranking frame AFTER add_valuation (the metric
columns do not exist during score_universe/add_peer_metrics). Reuses
the P1/P2 benchmark primitives read-only:

- groupby(group).transform median / rank(pct=True) identical to
  ranking.peer.add_peer_metrics
- ranking.benchmark LEVEL_* labels and the NULL/"Unknown" mask
- ranking.reliability.classify_reliability on the metric-observation
  count (NOT group population — architecture §5.3)

Frozen contracts (spec v2 + review-1 rulings):

- cheap percentile persisted as {m}_{d}_percentile: 0 = most
  expensive, 100 = cheapest orientation (exact formula
  100 - raw for lower_is_cheaper, raw for higher_is_cheaper)
- {m}_{d}_observation_n < min_benchmark_observations -> percentile
  NULL + INSUFFICIENT_BENCHMARK; NULL/Unknown group -> NO_GROUP
  (checked first)
- declared dimension ONLY — no cross-dimension fallback; the
  non-declared family exists in schema and stays NULL
- valuation_score = weighted mean of valid cheap percentiles;
  coverage = valid-percentile weight / configured weight; score NULL
  when coverage < min_coverage; metric_count = non-NULL absolute
  values (architecture §4.2)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..config.models import ValuationMetricConfig
from ..ranking.benchmark import (
    LEVEL_INDUSTRY,
    LEVEL_NONE,
    LEVEL_PEER_GROUP,
)
from ..ranking.reliability import classify_reliability
from . import reasons as R

_RELATIVE_SUFFIXES = (
    "median",
    "percentile",
    "observation_n",
    "reliability",
    "level",
    "group",
)

SCORE_COLUMNS: tuple[str, ...] = (
    "valuation_score",
    "valuation_metric_coverage",
    "valuation_metric_count",
    "valuation_status",
    "valuation_relative_reasons",
)

# Every column the P3.3 step owns — declared AND non-declared
# dimension families for all six metrics, plus the score block.
RELATIVE_COLUMNS: tuple[str, ...] = tuple(
    f"{m}_{d}_{s}"
    for m in R.RELATIVE_METRIC_NAMES
    for d in R.RELATIVE_DIMENSIONS
    for s in _RELATIVE_SUFFIXES
) + SCORE_COLUMNS

_LEVEL_BY_DIM = {
    "peer_group": LEVEL_PEER_GROUP,
    "industry": LEVEL_INDUSTRY,
}


def _empty_relative(df: pd.DataFrame) -> pd.DataFrame:
    """Emit the full P3.3 column set as NULL (skip/legacy path)."""
    out = df.copy()
    for col in RELATIVE_COLUMNS:
        out[col] = None
    return out


def add_valuation_relatives(
    df: pd.DataFrame,
    metrics: dict[str, ValuationMetricConfig],
    bands,
    min_benchmark_observations: int,
    min_coverage: float,
) -> pd.DataFrame:
    """Add P3.3 relative columns to the merged results frame.

    Adds new columns only — every pre-existing column is verified
    value-identical on return (the add_valuation guard discipline,
    extended to this step).
    """
    if set(metrics) != set(R.RELATIVE_METRIC_NAMES):
        raise ValueError(
            "metrics keys must be exactly "
            f"{sorted(R.RELATIVE_METRIC_NAMES)}; got {sorted(metrics)}"
        )
    preserved = df.copy(deep=True)
    out = df.copy()
    out = _empty_relative(out)

    evaluated = (
        out["valuation_evaluated"].eq(True)
        if "valuation_evaluated" in out.columns
        else pd.Series(True, index=out.index)
    )

    weights = {m: float(mc.weight) for m, mc in metrics.items()}
    total_weight = sum(weights.values())
    valid_weight = pd.Series(0.0, index=out.index)
    weighted_sum = pd.Series(0.0, index=out.index)
    metric_count = pd.Series(0, index=out.index)

    # per-row relative reasons, keyed {metric}_{dim}
    reason_entries: dict[int, dict[str, str]] = {}

    for m in R.RELATIVE_METRIC_NAMES:
        mc = metrics[m]
        vals = pd.to_numeric(out[m], errors="coerce")
        metric_count += vals.notna().astype(int)

        for d in R.RELATIVE_DIMENSIONS:
            if d != mc.dimension:
                # schema-superset family stays NULL (already emitted)
                continue
            level = _LEVEL_BY_DIM[d]
            # Absent dimension column (P2-era frames) == every group missing
            # for this dimension -> all-NA labels -> NO_GROUP per row.
            group_label = (
                out[d] if d in out.columns
                else pd.Series(pd.NA, index=out.index)
            )
            mask = group_label.notna() & group_label.ne("Unknown")
            group = group_label.where(mask)

            obs_n = (
                vals.where(mask)
                .groupby(group)
                .transform("count")
                .astype("Int64")
            )
            out[f"{m}_{d}_observation_n"] = obs_n
            out[f"{m}_{d}_median"] = vals.groupby(group).transform("median")

            raw_pct = vals.groupby(group).rank(pct=True) * 100.0
            cheap = 100.0 - raw_pct if mc.direction == "lower_is_cheaper" else raw_pct
            sufficient = obs_n.ge(min_benchmark_observations)
            cheap = cheap.where(sufficient)
            pct_col = f"{m}_{d}_percentile"
            out[pct_col] = cheap

            out[f"{m}_{d}_reliability"] = obs_n.apply(
                lambda v: classify_reliability(v, bands).name
            )
            out[f"{m}_{d}_level"] = np.where(mask, level, LEVEL_NONE)
            out[f"{m}_{d}_group"] = np.where(mask, group_label, "Unknown")

            valid_pct = cheap.notna() & evaluated
            valid_weight += weights[m] * valid_pct.astype(float)
            weighted_sum += weights[m] * cheap.where(valid_pct, 0.0)

            # relative reasons: metric non-NULL but percentile NULL.
            has_value = vals.notna() & evaluated
            no_group = has_value & ~mask
            insufficient = has_value & mask & ~sufficient
            for idx in out.index[no_group]:
                reason_entries.setdefault(idx, {})[
                    f"{m}_{d}"
                ] = R.NO_GROUP
            for idx in out.index[insufficient]:
                reason_entries.setdefault(idx, {})[
                    f"{m}_{d}"
                ] = R.INSUFFICIENT_BENCHMARK

    coverage = (valid_weight / total_weight).where(evaluated)
    score = (weighted_sum / valid_weight.where(valid_weight > 0)).where(
        coverage >= min_coverage
    )
    out["valuation_score"] = score
    out["valuation_metric_coverage"] = coverage
    out["valuation_metric_count"] = metric_count.where(evaluated)
    out["valuation_status"] = np.select(
        [
            ~evaluated,
            coverage.eq(1.0),
            score.notna(),
        ],
        [None, "OK", "PARTIAL"],
        default="UNAVAILABLE",
    )

    reasons = pd.Series(None, index=out.index, dtype=object)
    for idx in out.index[evaluated]:
        entry = reason_entries.get(idx, {})
        reasons.at[idx] = R.relative_reasons_payload(entry)
    out["valuation_relative_reasons"] = reasons

    for col in preserved.columns:
        a = preserved[col].reset_index(drop=True)
        b = out[col].reset_index(drop=True)
        if not b.equals(a):
            raise ValueError(f"relatives step mutated existing column {col!r}")
    return out
