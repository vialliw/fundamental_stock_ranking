from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd

from ..config.loader import (
    load_app_config,
    load_ranking_config,
    load_screens_config,
)
from ..config.models import (
    RankingFullConfig,
    ScreensConfig,
    ValuationConfig,
)
from ..ranking.reasons import Reason, build_reasons
from ..ranking.screens import ScreeningEngine
from ..storage.duckdb import DuckDBManager
from .llm_pack import build_llm_packs

logger = logging.getLogger(__name__)

# P2.5 R1a — curated main-CSV whitelist (concise screening/ranking fields).
# `screens` and `reason_codes` are derived at export time, not persisted.
MAIN_CSV_COLUMNS: tuple[str, ...] = (
    "rank",
    "ticker",
    "company_name",
    "cik",
    "sector",
    "industry",
    "peer_group",
    "composite_score",
    "confidence_adjusted_score",
    "fundamental_percentile",
    "fundamental_bucket",
    "growth_score",
    "profitability_score",
    "cash_generation_score",
    "balance_sheet_score",
    "shareholder_quality_score",
    "stability_score",
    "data_quality_score",
    "data_completeness_score",
    "missing_factors",
    "investment_status",
    "quality_status",
    "risk_status",
    "quality_trend",
    "quadrant",
    "quadrant_intensity",
    "risk_score",
    "fundamental_momentum",
    "slope",
    "momentum_confidence",
    "confidence_multiplier",
    "momentum_observation_count",
    "momentum_history_years",
    "historical_years",
    "score_change_1q",
    "score_change_1y",
    "sector_rank",
    "sector_rank_n",
    "sector_rank_meaningful",
    "industry_rank",
    "industry_rank_n",
    "industry_rank_meaningful",
    "peer_group_rank",
    "peer_group_rank_n",
    "peer_group_rank_meaningful",
    "best_in_sector",
    "best_in_industry",
    "best_in_peer_group",
    "red_flag_count",
    "positive_flag_count",
    "red_flags",
    "positive_flags",
    "sector_benchmark_reliability",
    "industry_benchmark_reliability",
    "peer_benchmark_reliability",
    "screens",
    "reason_codes",
    "why_good",
    "why_bad",
    "latest_filing_date",
    "latest_fiscal_period",
    "analysis_date",
    "available_date",
    "methodology_version",
    "eligible",
)

MAX_MAIN_CSV_COLUMNS = 70

# Benchmark dimension -> persisted reliability column (non-uniform naming:
# peer_group's reliability column is peer_benchmark_reliability).
BENCHMARK_DIMENSIONS: dict[str, str] = {
    "sector": "sector_benchmark_reliability",
    "industry": "industry_benchmark_reliability",
    "peer_group": "peer_benchmark_reliability",
}


class RankingExporter:
    def __init__(
        self,
        db: DuckDBManager,
        output_dir: Path,
        screens_config: ScreensConfig | None = None,
        ranking_config: RankingFullConfig | None = None,
        valuation_config: ValuationConfig | None = None,
    ) -> None:
        self.db = db
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.screens_cfg = screens_config or load_screens_config()
        self.ranking_cfg = ranking_config or load_ranking_config()
        self.valuation_config = valuation_config

    def _ranking_df(self, analysis_date: str) -> pd.DataFrame | None:
        sql = """
            SELECT *
            FROM ranking_results_default
            WHERE analysis_date = ?
            ORDER BY rank
        """
        df = self.db.query_df(sql, [analysis_date])
        if df.empty:
            logger.warning("No ranking found for %s", analysis_date)
            return None
        return df

    def _max_analysis_date(self) -> str | None:
        row = self.db.query_df(
            "SELECT MAX(analysis_date) AS latest FROM ranking_results_default"
        ).iloc[0]
        latest = row["latest"]
        if latest is None or (hasattr(latest, "isna") and pd.isna(latest)):
            return None
        if hasattr(latest, "strftime"):
            return latest.strftime("%Y-%m-%d")
        return str(latest)[:10]

    def _derive(
        self,
        persisted_df: pd.DataFrame,
        valuation_cfg: ValuationConfig | None = None,
    ) -> tuple[pd.DataFrame, list[list[Reason]]]:
        """Append derived `screens` / `reason_codes` on a copy.

        Returns the derived frame plus the per-row structured Reason lists
        (kept for the JSON export). Raises on corrupt persisted data —
        the fail-fast contract inherited from screens.py / reasons.py.
        """
        derived = persisted_df.copy()

        engine = ScreeningEngine(
            self.screens_cfg, self.ranking_cfg, valuation_cfg
        )
        matches = engine.apply_all(derived)
        membership: dict[Any, list[str]] = {i: [] for i in derived.index}
        for name in self.screens_cfg.screens:  # screens.yaml declaration order
            matched = matches.get(name)
            if matched is not None:
                for i in matched.index:
                    membership[i].append(name)
        derived["screens"] = [
            "; ".join(membership[i]) for i in derived.index
        ]

        reason_lists = [
            build_reasons(row, self.ranking_cfg)
            for _, row in derived.iterrows()
        ]
        derived["reason_codes"] = [
            "; ".join(r.code for r in rs) for rs in reason_lists
        ]

        return derived, reason_lists

    def _csv_text(self, derived: pd.DataFrame) -> str:
        csv_df = derived[list(MAIN_CSV_COLUMNS)].copy()
        for col in csv_df.columns:
            if csv_df[col].dtype == "object" or str(csv_df[col].dtype) == "object":
                csv_df[col] = csv_df[col].apply(
                    lambda x: json.dumps(x) if isinstance(x, (dict, list)) else x
                )
        return csv_df.to_csv(index=False, date_format="%Y-%m-%d")

    def _benchmarks_df(self, persisted_df: pd.DataFrame) -> pd.DataFrame:
        """Long-format per-group benchmark statistics echoed from persisted
        per-row values. Enforces the NULL-aware constancy contract — nothing
        is recomputed, averaged, or repaired."""
        rows: list[dict[str, Any]] = []
        for dim, rel_col in BENCHMARK_DIMENSIONS.items():
            suffix = f"_{dim}_median"
            metrics = [
                c[: -len(suffix)]
                for c in persisted_df.columns
                if c.endswith(suffix) and c[: -len(suffix)] != ""
            ]
            if not metrics:
                continue
            rank_col = f"{dim}_rank_n"
            for group, sub in persisted_df.groupby(dim, dropna=False):
                group_name = "Unknown" if pd.isna(group) else str(group)
                group_n = self._const(
                    sub[rank_col], dim, group_name, rank_col,
                    allow_all_null=(group_name == "Unknown"),
                )
                reliability = self._const(
                    sub[rel_col], dim, group_name, rel_col,
                    allow_all_null=(group_name == "Unknown"),
                )
                for metric in metrics:
                    median = self._const(
                        sub[f"{metric}{suffix}"],
                        dim,
                        group_name,
                        f"{metric}{suffix}",
                        allow_all_null=True,
                    )
                    rows.append(
                        {
                            "benchmark_type": dim,
                            "group_name": group_name,
                            "metric": metric,
                            "group_median": median,
                            "group_n": group_n,
                            "reliability": reliability,
                        }
                    )
        df = pd.DataFrame(
            rows,
            columns=[
                "benchmark_type",
                "group_name",
                "metric",
                "group_median",
                "group_n",
                "reliability",
            ],
        )
        df["_dim_order"] = df["benchmark_type"].map(
            {"sector": 0, "industry": 1, "peer_group": 2}
        )
        return (
            df.sort_values(["_dim_order", "group_name", "metric"])
            .drop(columns="_dim_order")
            .reset_index(drop=True)
        )

    @staticmethod
    def _const(
        values: pd.Series,
        dim: str,
        group_name: str,
        column: str,
        allow_all_null: bool,
    ) -> Any:
        """Return the constant persisted value for a column within a group.

        NULL-aware: all-NULL is valid only where allowed; a single repeated
        non-NULL value is valid; mixed NULL/non-NULL or multiple distinct
        non-NULL values raise (persisted-data inconsistency).
        """
        non_null = values.dropna()
        n_distinct = non_null.nunique()
        has_null = bool(values.isna().any())
        if n_distinct == 0:
            if allow_all_null:
                return None
            raise ValueError(
                f"benchmarks: {column} is all-NULL within {dim}={group_name!r}"
            )
        if n_distinct > 1 or has_null:
            raise ValueError(
                f"benchmarks: {column} is not constant within "
                f"{dim}={group_name!r} ({n_distinct} distinct values, "
                f"{int(values.isna().sum())} NULL)"
            )
        return non_null.iloc[0]

    def _fundamentals_df(self, analysis_date: str) -> pd.DataFrame:
        # the metrics store now accrues one snapshot per date (daily
        # cadence) — export the rows matching the ranking snapshot
        # date rather than requiring a single global snapshot.
        df = self.db.query_df(
            "SELECT * FROM fundamental_metrics_default WHERE analysis_date = ?",
            [analysis_date],
        )
        if df.empty:
            raise ValueError(
                f"fundamental_metrics has no rows for {analysis_date}; "
                "run `metrics` for that date before export"
            )
        return df

    def _historical_df(self) -> pd.DataFrame:
        return self.db.query_df("SELECT * FROM historical_scores_default")

    def _publish_latest(self, staged: dict[Path, bytes | pd.DataFrame]) -> dict[str, Path]:
        """Stage-then-publish: every temp write must succeed before any
        existing `_latest` file is replaced."""
        temps: dict[Path, Path] = {}
        try:
            for target, payload in staged.items():
                tmp = target.with_name(target.name + ".tmp")
                if isinstance(payload, bytes):
                    tmp.write_bytes(payload)
                else:
                    payload.to_parquet(tmp, index=False)
                temps[target] = tmp
        except Exception:
            for tmp in temps.values():
                tmp.unlink(missing_ok=True)
            raise
        published: dict[str, Path] = {}
        for target, tmp in temps.items():
            tmp.replace(target)
            published[target.stem] = target
        return published

    def latest_to_csv(self, csv_text: str, analysis_date: str) -> Path:
        path = self.output_dir / f"ranking_{analysis_date}.csv"
        path.write_text(csv_text, encoding="utf-8")
        logger.info("Wrote %s", path)
        return path

    def latest_to_parquet(
        self, derived: pd.DataFrame, analysis_date: str
    ) -> Path:
        path = self.output_dir / f"ranking_{analysis_date}.parquet"
        derived.to_parquet(path, index=False)
        logger.info("Wrote %s", path)
        return path

    def latest_to_json(
        self,
        derived: pd.DataFrame,
        reason_lists: list[list[Reason]],
        analysis_date: str,
    ) -> Path:
        path = self.output_dir / f"ranking_{analysis_date}.json"
        records = derived.to_dict(orient="records")
        for rec, reasons in zip(records, reason_lists):
            for k, v in rec.items():
                if isinstance(v, (list, dict)):
                    continue
                if isinstance(v, (pd.Timestamp, pd.Timedelta)) or hasattr(
                    v, "isoformat"
                ):
                    rec[k] = v.isoformat()
                elif pd.isna(v):
                    rec[k] = None
            rec["reasons"] = [r.to_dict() for r in reasons]
        path.write_text(
            json.dumps(records, indent=2, default=str), encoding="utf-8"
        )
        logger.info("Wrote %s", path)
        return path

    def export_all(self, analysis_date: str) -> dict[str, Path]:
        app = load_app_config()
        paths: dict[str, Path] = {}

        persisted = self._ranking_df(analysis_date)
        if persisted is None:
            return paths
        is_latest = analysis_date == self._max_analysis_date()

        # Derivation and validation run before any output is written —
        # corrupt persisted data raises here (fail-fast), and no `_latest`
        # file is ever replaced until staging below succeeds.
        # A snapshot lacking the P2.1–P2.4 persisted inputs (e.g. pre-P2.1
        # rows) cannot carry derived screens/reason_codes; fail with an
        # actionable compatibility error rather than synthesizing fields.
        try:
            derived, reason_lists = self._derive(
                persisted,
                self.valuation_config
                if self.valuation_config is not None
                else app.valuation,
            )
            benchmarks_df = None
            if is_latest:
                benchmarks_df = self._benchmarks_df(persisted)
        except (KeyError, ValueError) as e:
            raise ValueError(
                f"export: snapshot {analysis_date} does not satisfy the "
                f"persisted-input contracts required for P2 output fields "
                f"({e}). Reconstruct the snapshot through the historical "
                f"ranking engine before exporting it."
            ) from e
        fundamentals_df = historical_df = None
        if is_latest:
            fundamentals_df = self._fundamentals_df(analysis_date)
            historical_df = self._historical_df()

        csv_text = self._csv_text(derived)

        for name, fn in [
            ("csv", lambda: self.latest_to_csv(csv_text, analysis_date)),
            ("parquet", lambda: self.latest_to_parquet(derived, analysis_date)),
            (
                "json",
                lambda: self.latest_to_json(
                    derived, reason_lists, analysis_date
                ),
            ),
        ]:
            try:
                paths[name] = fn()
            except Exception:
                logger.exception(
                    "Failed to export %s for %s", name, analysis_date
                )

        try:
            llm_paths = build_llm_packs(
                self.db, analysis_date, self.output_dir, app
            )
            paths.update({f"llm_{k}": v for k, v in llm_paths.items()})
        except Exception:
            logger.exception("Failed to build LLM packs for %s", analysis_date)

        if is_latest:
            staged: dict[Path, bytes | pd.DataFrame] = {
                self.output_dir / "fundamentals_latest.parquet": fundamentals_df,
                self.output_dir / "benchmarks_latest.parquet": benchmarks_df,
                self.output_dir / "historical_scores.parquet": historical_df,
            }
            if "csv" in paths:
                # Byte-identical copy of the single dated-CSV serialization.
                staged[self.output_dir / "ranking_latest.csv"] = paths[
                    "csv"
                ].read_bytes()
            paths.update(self._publish_latest(staged))

        if app.storage.prune_dated_outputs:
            from datetime import date as _date

            from .housekeeping import prune_dated_outputs

            removed = prune_dated_outputs(
                self.output_dir, _date.fromisoformat(analysis_date)
            )
            if removed:
                logger.info(
                    "pruned %d dated output(s) older than %s",
                    removed, analysis_date,
                )

        return paths
