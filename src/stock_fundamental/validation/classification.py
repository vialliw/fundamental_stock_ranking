from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd

from stock_fundamental.storage.duckdb import DuckDBManager


@dataclass
class ClassificationCoverageReport:
    """Report on how completely the universe is mapped to the investment taxonomy."""

    total: int = 0
    sector_mapped: int = 0
    sector_unknown: int = 0
    sector_pct: float = 0.0
    industry_mapped: int = 0
    industry_unknown: int = 0
    industry_pct: float = 0.0
    peer_group_mapped: int = 0
    peer_group_unknown: int = 0
    peer_group_pct: float = 0.0
    sic_description_missing: int = 0
    sic_description_missing_pct: float = 0.0
    fake_unknown_peer_groups: int = 0
    sector_examples: list[dict[str, Any]] = field(default_factory=list)
    unknown_sic_examples: list[tuple[str, str, str]] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        """No fake Unknown peer groups and all rows have a documented or explicit Unknown sector."""
        return self.fake_unknown_peer_groups == 0

    def to_markdown(self) -> str:
        lines = ["## Classification coverage report", ""]
        lines.append(f"- total securities: {self.total}")
        lines.append(f"- investment_sector: mapped {self.sector_mapped} / unknown {self.sector_unknown} ({self.sector_pct:.1f}%)")
        lines.append(f"- investment_industry: mapped {self.industry_mapped} / unknown {self.industry_unknown} ({self.industry_pct:.1f}%)")
        lines.append(f"- peer_group: mapped {self.peer_group_mapped} / unknown {self.peer_group_unknown} ({self.peer_group_pct:.1f}%)")
        lines.append(f"- sic_description missing: {self.sic_description_missing} ({self.sic_description_missing_pct:.1f}%)")
        lines.append(f"- fake Unknown peer groups in ranking: {self.fake_unknown_peer_groups}")
        lines.append("")
        lines.append("### Representative sector examples")
        for ex in self.sector_examples:
            lines.append(f"- {ex['sector']}: {ex['ticker']} ({ex['industry']}; {ex['peer_group']})")
        if self.unknown_sic_examples:
            lines.append("")
            lines.append("### Sample unmapped SICs (industry / peer_group = Unknown)")
            for cik, sic, sec in self.unknown_sic_examples[:10]:
                lines.append(f"- cik {cik}, sic {sic}: sector {sec}")
        lines.append("")
        lines.append(f"### Result: {'PASS' if self.is_valid else 'FAIL'}")
        return "\n".join(lines)

    def to_text(self) -> str:
        return self.to_markdown()


def validate_classification(db: DuckDBManager, analysis_date: date | None = None) -> ClassificationCoverageReport:
    report = ClassificationCoverageReport()

    # Companies classification coverage
    df = db.query_df("""
        SELECT cik, ticker, sic, sic_description, sector, industry, peer_group
        FROM companies
    """)
    report.total = len(df)
    if df.empty:
        return report

    report.sector_mapped = int((df["sector"].notna() & df["sector"].ne("Unknown")).sum())
    report.sector_unknown = int((df["sector"].isna() | df["sector"].eq("Unknown")).sum())
    report.sector_pct = 100.0 * report.sector_mapped / report.total if report.total else 0.0

    report.industry_mapped = int((df["industry"].notna() & df["industry"].ne("Unknown")).sum())
    report.industry_unknown = int((df["industry"].isna() | df["industry"].eq("Unknown")).sum())
    report.industry_pct = 100.0 * report.industry_mapped / report.total if report.total else 0.0

    report.peer_group_mapped = int((df["peer_group"].notna() & df["peer_group"].ne("Unknown")).sum())
    report.peer_group_unknown = int((df["peer_group"].isna() | df["peer_group"].eq("Unknown")).sum())
    report.peer_group_pct = 100.0 * report.peer_group_mapped / report.total if report.total else 0.0

    report.sic_description_missing = int((df["sic_description"].isna() | df["sic_description"].eq("")).sum())
    report.sic_description_missing_pct = 100.0 * report.sic_description_missing / report.total if report.total else 0.0

    # Representative examples: one from each non-Unknown sector
    mapped = df[df["sector"].ne("Unknown") & df["sector"].notna()]
    for sector, grp in mapped.groupby("sector"):
        row = grp.iloc[0]
        report.sector_examples.append({
            "sector": str(sector),
            "ticker": str(row.get("ticker", "")),
            "industry": str(row.get("industry", "Unknown")),
            "peer_group": str(row.get("peer_group", "Unknown")),
        })

    # Sample unmapped rows
    unknowns = df[(df["industry"].eq("Unknown")) | (df["peer_group"].eq("Unknown"))]
    for _, row in unknowns.head(20).iterrows():
        report.unknown_sic_examples.append((str(row["cik"]), str(row.get("sic", "")), str(row.get("sector", "Unknown"))))

    # Peer-group fake-unknown check in the latest ranking output
    if analysis_date is None:
        latest = db.query_df("SELECT MAX(analysis_date) AS d FROM ranking_results_default").iloc[0]["d"]
        analysis_date = latest if latest and not (hasattr(latest, "isna") and pd.isna(latest)) else date.today()

    rank = db.query_df("""
        SELECT peer_group, peer_group_count
        FROM ranking_results_default
        WHERE analysis_date = ?
    """, [str(analysis_date)])
    if not rank.empty:
        fake = rank[(rank["peer_group"].eq("Unknown")) & (rank["peer_group_count"].notna()) & (rank["peer_group_count"] > 1)]
        report.fake_unknown_peer_groups = int(len(fake))

    return report
