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
  ``benchmark_reliability.min_reliability_for_best_in_class``) so the
  screen threshold has a single source of truth.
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
)
from .reliability import BenchmarkReliability


class ScreeningEngine:
    def __init__(self, screens: ScreensConfig, ranking_cfg: RankingFullConfig) -> None:
        self._screens = screens.screens
        self._resolved: dict[str, list[tuple[ScreenCondition, Any]]] = {}
        for name, screen in self._screens.items():
            self._resolved[name] = [
                (c, self._resolve(c, ranking_cfg)) for c in screen.conditions
            ]

    @property
    def screen_names(self) -> list[str]:
        return list(self._screens)

    def screen(self, name: str) -> ScreenConfig:
        return self._screens[name]

    def _resolve(self, cond: ScreenCondition, cfg: RankingFullConfig) -> Any:
        if cond.value_from is None:
            return cond.value
        obj: Any = cfg
        for part in cond.value_from.split("."):
            if not hasattr(obj, part):
                raise ValueError(
                    f"value_from '{cond.value_from}' on '{cond.column}': "
                    f"'{part}' not found in RankingFullConfig"
                )
            obj = getattr(obj, part)
        return obj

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
