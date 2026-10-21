"""P2.2 — Config-driven screening engine.

Applies the screen definitions in ``config/screens.yaml`` to a persisted
``ranking_results`` snapshot. Screens are independent and overlapping;
they never modify the snapshot and never feed back into scoring.

Contracts (task spec ``docs/tasks/P2.2_screening_engine.md``):

- Every condition mask is ``series.notna() & comparison`` — missing
  values never satisfy any predicate, including ``NOT IN`` and ``!=``
  (bare ``~isin``/``!=`` would wrongly match them).
- Ordering ops on ``*_benchmark_reliability`` columns convert stored
  enum names to ``BenchmarkReliability`` members and compare ordinals —
  never lexical string comparison.
- ``value_from`` resolves a dotted attribute path on
  ``RankingFullConfig`` (e.g.
  ``benchmark_reliability.min_reliability_for_best_in_class``) or —
  P3.4, first-segment ``valuation`` — on ``ValuationConfig`` (e.g.
  ``valuation.min_reliability_for_value_trap``), so each screen
  threshold has a single source of truth.
- P3.4 construction-time guards: resolved ordering thresholds on
  ``*_benchmark_reliability`` columns must be ``BenchmarkReliability``
  member names, and ``{metric}_{dimension}_{suffix}`` condition
  columns must match ``valuation_cfg.metrics[metric].dimension`` —
  a config dimension change can never silently zero a screen.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from ..config.models import (
    RELIABILITY_COLUMN_SUFFIX,
    RankingFullConfig,
    ScreenCondition,
    ScreenConfig,
    ScreensConfig,
    ValuationConfig,
)
from ..valuation.reasons import RELATIVE_DIMENSIONS, RELATIVE_METRIC_NAMES
from .reliability import BenchmarkReliability

# P3.3 relative-column family suffixes (mirrors valuation/relative.py
# _RELATIVE_SUFFIXES — kept local so a schema-surface rename elsewhere
# cannot silently alter this guard).
_RELATIVE_COL_SUFFIXES = frozenset(
    {"median", "percentile", "observation_n", "reliability", "level", "group"}
)
_ORDERING_OPS = frozenset({">=", ">", "<=", "<"})


def _relative_column_ref(column: str) -> tuple[str, str] | None:
    """Parse '{metric}_{dimension}_{suffix}' → (metric, dimension)."""
    for dim in RELATIVE_DIMENSIONS:
        for suffix in _RELATIVE_COL_SUFFIXES:
            tail = f"_{dim}_{suffix}"
            if column.endswith(tail):
                metric = column[: -len(tail)]
                if metric in RELATIVE_METRIC_NAMES:
                    return metric, dim
    return None


class ScreeningEngine:
    def __init__(
        self,
        screens: ScreensConfig,
        ranking_cfg: RankingFullConfig,
        valuation_cfg: ValuationConfig | None = None,
    ) -> None:
        self._screens = screens.screens
        self._resolved: dict[str, list[tuple[ScreenCondition, Any]]] = {}
        for name, screen in self._screens.items():
            self._resolved[name] = [
                (c, self._resolve(c, ranking_cfg, valuation_cfg))
                for c in screen.conditions
            ]
            for cond, resolved in self._resolved[name]:
                self._check_condition_contract(cond, resolved, valuation_cfg)

    @property
    def screen_names(self) -> list[str]:
        return list(self._screens)

    def screen(self, name: str) -> ScreenConfig:
        return self._screens[name]

    def _resolve(
        self,
        cond: ScreenCondition,
        cfg: RankingFullConfig,
        valuation_cfg: ValuationConfig | None,
    ) -> Any:
        if cond.value_from is None:
            return cond.value
        parts = cond.value_from.split(".")
        if parts[0] == "valuation":
            if valuation_cfg is None:
                raise ValueError(
                    f"value_from '{cond.value_from}' on '{cond.column}': "
                    "requires a valuation config that is not configured"
                )
            obj: Any = valuation_cfg
            parts = parts[1:]
        else:
            obj = cfg
        for part in parts:
            if not hasattr(obj, part):
                raise ValueError(
                    f"value_from '{cond.value_from}' on '{cond.column}': "
                    f"'{part}' not found in config"
                )
            obj = getattr(obj, part)
        return obj

    @staticmethod
    def _check_condition_contract(
        cond: ScreenCondition,
        resolved: Any,
        valuation_cfg: ValuationConfig | None,
    ) -> None:
        if (
            cond.column.endswith(RELIABILITY_COLUMN_SUFFIX)
            and cond.op in _ORDERING_OPS
            and not (
                isinstance(resolved, BenchmarkReliability)
                or (
                    isinstance(resolved, str)
                    and resolved in BenchmarkReliability.__members__
                )
            )
        ):
            raise ValueError(
                f"condition on '{cond.column}' resolved to {resolved!r}, "
                "which is not a BenchmarkReliability member name"
            )
        ref = _relative_column_ref(cond.column)
        if ref is not None:
            metric, dim = ref
            if valuation_cfg is None:
                raise ValueError(
                    f"condition on '{cond.column}' requires a valuation "
                    "config to verify the declared dimension"
                )
            declared = getattr(valuation_cfg.metrics[metric], "dimension", None)
            if declared != dim:
                raise ValueError(
                    f"condition on '{cond.column}' uses dimension '{dim}' "
                    f"but valuation.metrics.{metric}.dimension is "
                    f"'{declared}'"
                )

    def apply_screen(self, df: pd.DataFrame, name: str) -> pd.DataFrame:
        if name not in self._screens:
            raise KeyError(
                f"unknown screen '{name}'; valid: {sorted(self._screens)}"
            )
        screen = self._screens[name]
        masks = [
            self._condition_mask(df, cond, val)
            for cond, val in self._resolved[name]
        ]
        combined = masks[0]
        for m in masks[1:]:
            combined = combined & m if screen.logic == "all" else combined | m
        return df[combined]

    def apply_all(self, df: pd.DataFrame) -> dict[str, pd.DataFrame]:
        return {name: self.apply_screen(df, name) for name in self._screens}

    def screen_summary(
        self, results: dict[str, pd.DataFrame], universe_size: int
    ) -> pd.DataFrame:
        rows = [
            {
                "screen": name,
                "count": len(df),
                "pct_of_universe": (
                    round(100.0 * len(df) / universe_size, 2)
                    if universe_size
                    else 0.0
                ),
            }
            for name, df in results.items()
        ]
        return pd.DataFrame(rows, columns=["screen", "count", "pct_of_universe"])

    def _condition_mask(
        self, df: pd.DataFrame, cond: ScreenCondition, value: Any
    ) -> pd.Series:
        if cond.column not in df.columns:
            raise KeyError(f"screen condition column missing: {cond.column}")
        series = df[cond.column]
        valid = series.notna()

        if cond.column.endswith(RELIABILITY_COLUMN_SUFFIX):
            comp = self._reliability_comparison(series, cond, value)
        elif cond.op == "IN":
            comp = series.isin(value)
        elif cond.op == "NOT IN":
            comp = ~series.isin(value)
        elif cond.op == "==":
            comp = series == value
        elif cond.op == "!=":
            comp = series != value
        elif cond.op == ">=":
            comp = series >= value
        elif cond.op == ">":
            comp = series > value
        elif cond.op == "<=":
            comp = series <= value
        else:  # "<"
            comp = series < value
        return valid & comp.fillna(False)

    def _reliability_comparison(
        self, series: pd.Series, cond: ScreenCondition, value: Any
    ) -> pd.Series:
        if cond.op in {"IN", "NOT IN", "==", "!="}:
            if cond.op == "IN":
                return series.isin(value)
            if cond.op == "NOT IN":
                return ~series.isin(value)
            if cond.op == "==":
                return series == value
            return series != value
        # Ordering ops: ordinal comparison via the IntEnum, never lexical.
        threshold = BenchmarkReliability[value]
        ords = series.map(
            lambda v: (
                int(BenchmarkReliability[v])
                if isinstance(v, str) and v in BenchmarkReliability.__members__
                else pd.NA
            )
        ).astype("Int64")
        if cond.op == ">=":
            return ords >= int(threshold)
        if cond.op == ">":
            return ords > int(threshold)
        if cond.op == "<=":
            return ords <= int(threshold)
        return ords < int(threshold)
