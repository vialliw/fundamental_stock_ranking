from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from stock_fundamental.ranking.benchmark import (
    LEVEL_GLOBAL,
    LEVEL_INDUSTRY,
    LEVEL_PEER_GROUP,
    LEVEL_SECTOR,
)
from stock_fundamental.storage.duckdb import DuckDBManager


_RELATIVE_RE = re.compile(r"^(.*)_(median|percentile|rank)$")


@dataclass
class BenchmarkValidationReport:
    """Report on the provenance and integrity of relative benchmark metrics."""

    analysis_date: str = ""
    total_rows: int = 0
    total_metric_instances: int = 0
    level_distribution: dict[str, int] = field(default_factory=dict)
    sample_size_stats: dict[str, dict[str, float | int | None]] = field(default_factory=dict)
    peer_group_valid: int = 0
    peer_group_unknown: int = 0
    industry_valid: int = 0
    industry_unknown: int = 0
    sector_valid: int = 0
    sector_unknown: int = 0
    global_valid: int = 0
    silent_fallbacks: int = 0
    fallback_examples: list[dict[str, Any]] = field(default_factory=list)
    sector_examples: list[dict[str, Any]] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        """No silent benchmark fallbacks are present."""
        return self.silent_fallbacks == 0

    def to_markdown(self) -> str:
        lines = ["## Benchmark integrity report", ""]
        lines.append(f"- analysis date: {self.analysis_date}")
        lines.append(f"- total ranked rows: {self.total_rows}")
        lines.append(f"- total relative metric instances: {self.total_metric_instances}")
        lines.append("")
        lines.append("### Benchmark level distribution")
        for level, count in sorted(self.level_distribution.items()):
            lines.append(f"- {level}: {count}")
        lines.append("")
        lines.append("### Sample-size distribution per level")
        for level, stats in sorted(self.sample_size_stats.items()):
            mean = stats.get("mean")
            median = stats.get("median")
            min_n = stats.get("min")
            max_n = stats.get("max")
            mean_str = f"{mean:.1f}" if mean is not None else "N/A"
            median_str = f"{median:.1f}" if isinstance(median, (int, float, np.floating)) else str(median) if median is not None else "N/A"
            min_str = str(int(min_n)) if min_n is not None else "N/A"
            max_str = str(int(max_n)) if max_n is not None else "N/A"
            lines.append(
                f"- {level}: n={stats.get('count')} instances, "
                f"mean={mean_str}, "
                f"median={median_str}, "
                f"min={min_str}, "
                f"max={max_str}"
            )
        lines.append("")
        lines.append("### Valid vs Unknown group metrics")
        lines.append(f"- PEER_GROUP: {self.peer_group_valid} valid, {self.peer_group_unknown} missing/unknown")
        lines.append(f"- INDUSTRY: {self.industry_valid} valid, {self.industry_unknown} missing/unknown")
        lines.append(f"- SECTOR: {self.sector_valid} valid, {self.sector_unknown} missing/unknown")
        lines.append(f"- GLOBAL: {self.global_valid} valid")
        lines.append("")
        lines.append(f"### Silent fallback count: {self.silent_fallbacks}")
        if self.fallback_examples:
            lines.append("- Examples:")
            for ex in self.fallback_examples[:10]:
                lines.append(f"  * {ex['ticker']} {ex['metric']}={ex['value']:.3f} (level={ex['level']}, expected={ex['expected']})")
        lines.append("")
        lines.append("### Representative companies by sector")
        for ex in self.sector_examples:
            lines.append(f"- {ex['category']}: {ex['ticker']} ({ex['sector']}; {ex['industry']}; {ex['peer_group']})")
        lines.append("")
        lines.append(f"### Result: {'PASS' if self.is_valid else 'FAIL'}")
        return "\n".join(lines)

    def to_text(self) -> str:
        return self.to_markdown()


def _expected_level(col: str) -> str | None:
    """Infer the expected benchmark level from a relative metric column name."""
    m = _RELATIVE_RE.match(col)
    if not m:
        if col == "fundamental_percentile":
            return LEVEL_GLOBAL
        return None
    prefix = m.group(1)
    if prefix.endswith("_peer_group"):
        return LEVEL_PEER_GROUP
    if prefix.endswith("_industry"):
        return LEVEL_INDUSTRY
    if prefix.endswith("_sector"):
        return LEVEL_SECTOR
    if col == "fundamental_percentile":
        return LEVEL_GLOBAL
    return None


def validate_benchmarks(db: DuckDBManager, analysis_date: date | None = None) -> BenchmarkValidationReport:
    report = BenchmarkValidationReport()

    if analysis_date is None:
        latest = db.query_df("SELECT MAX(analysis_date) AS d FROM ranking_results_default").iloc[0]["d"]
        analysis_date = latest if latest and not (hasattr(latest, "isna") and pd.isna(latest)) else date.today()

    report.analysis_date = str(analysis_date)
    df = db.query_df(
        "SELECT * FROM ranking_results_default WHERE analysis_date = ?",
        [str(analysis_date)],
    )
    report.total_rows = len(df)
    if df.empty:
        return report

    # Identify relative-metric value columns by name pattern.
    value_cols = [c for c in df.columns if _expected_level(c) is not None]

    level_records: list[str] = []
    n_records: list[int] = []
    level_for_n: list[str] = []

    for col in value_cols:
        expected = _expected_level(col)
        level_col = f"{col}_level"
        n_col = f"{col}_n"
        if level_col not in df.columns:
            continue

        valid_mask = df[col].notna()
        sub = df.loc[valid_mask, [col, level_col, n_col, "ticker", "peer_group", "industry", "sector"]]
        if sub.empty:
            continue

        report.total_metric_instances += len(sub)
        level_counts = sub[level_col].value_counts().to_dict()
        for level, count in level_counts.items():
            report.level_distribution[level] = report.level_distribution.get(level, 0) + count

        # Sample-size distribution
        if n_col in sub.columns and sub[n_col].notna().any():
            for level, grp in sub.groupby(level_col):
                valid_n = grp[n_col].dropna()
                if level not in report.sample_size_stats:
                    report.sample_size_stats[level] = {
                        "count": 0,
                        "mean": None,
                        "median": None,
                        "min": None,
                        "max": None,
                    }
                report.sample_size_stats[level]["count"] += len(valid_n)
                if not valid_n.empty:
                    report.sample_size_stats[level]["mean"] = (
                        (report.sample_size_stats[level]["mean"] or 0) + valid_n.sum()
                    )  # pre-aggregate for weighted mean later
                    report.sample_size_stats[level]["min"] = min(
                        report.sample_size_stats[level]["min"] if report.sample_size_stats[level]["min"] is not None else np.iinfo(np.int64).max,
                        valid_n.min(),
                    )
                    report.sample_size_stats[level]["max"] = max(
                        report.sample_size_stats[level]["max"] if report.sample_size_stats[level]["max"] is not None else 0,
                        valid_n.max(),
                    )
                    report.sample_size_stats[level]["median"] = valid_n.median()  # simple last-median; recomputed below

        # Valid/unknown counts and silent fallbacks
        for _, row in sub.iterrows():
            level = row[level_col]
            if expected == LEVEL_PEER_GROUP:
                if level == LEVEL_PEER_GROUP:
                    report.peer_group_valid += 1
                else:
                    report.peer_group_unknown += 1
            elif expected == LEVEL_INDUSTRY:
                if level == LEVEL_INDUSTRY:
                    report.industry_valid += 1
                else:
                    report.industry_unknown += 1
            elif expected == LEVEL_SECTOR:
                if level == LEVEL_SECTOR:
                    report.sector_valid += 1
                else:
                    report.sector_unknown += 1
            elif expected == LEVEL_GLOBAL:
                if level == LEVEL_GLOBAL:
                    report.global_valid += 1

            if level != expected and expected is not None:
                report.silent_fallbacks += 1
                report.fallback_examples.append(
                    {
                        "ticker": str(row.get("ticker", "")),
                        "metric": col,
                        "value": float(row[col]),
                        "level": str(level),
                        "expected": expected,
                    }
                )

    # Finalize sample-size statistics (recompute mean/median cleanly)
    for level, stats in report.sample_size_stats.items():
        # Recompute from the actual data rather than the pre-aggregated partial sums above.
        all_n = []
        for col in value_cols:
            n_col = f"{col}_n"
            level_col = f"{col}_level"
            if n_col not in df.columns or level_col not in df.columns:
                continue
            sub = df.loc[df[col].notna() & (df[level_col] == level), [n_col]]
            all_n.extend(sub[n_col].dropna().tolist())
        if all_n:
            s = pd.Series(all_n)
            stats["count"] = len(s)
            stats["mean"] = round(s.mean(), 2)
            stats["median"] = s.median()
            stats["min"] = int(s.min())
            stats["max"] = int(s.max())

    # Representative companies for the requested sectors/categories.
    categories = {
        "Technology": ["Technology"],
        "Healthcare": ["Healthcare"],
        "Financials": ["Financials"],
        "Industrials": ["Industrials"],
        "Energy": ["Energy"],
        "Materials": ["Materials"],
        "Consumer": ["Consumer Discretionary", "Consumer Staples"],
        "Utilities": ["Utilities"],
    }
    for label, sectors in categories.items():
        rows = df[df["sector"].isin(sectors)].head(1)
        if rows.empty:
            continue
        row = rows.iloc[0]
        report.sector_examples.append(
            {
                "category": label,
                "ticker": str(row.get("ticker", "")),
                "sector": str(row.get("sector", "")),
                "industry": str(row.get("industry", "Unknown")),
                "peer_group": str(row.get("peer_group", "Unknown")),
            }
        )

    return report
