from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from stock_fundamental.storage.duckdb import DuckDBManager


@dataclass
class SecuritiesValidationReport:
    """Audit report for security/ticker identity."""

    # Companies table
    total_companies: int = 0
    unique_cik_companies: int = 0
    unique_ticker_companies: int = 0
    multi_ticker_ciks: list[dict[str, Any]] = field(default_factory=list)
    duplicate_ticker_companies: list[tuple[str, int]] = field(default_factory=list)

    # Ranking output
    ranking_rows: int = 0
    unique_cik_ranking: int = 0
    unique_ticker_ranking: int = 0
    duplicate_ranking_rows: list[tuple[str, str, int]] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        """Valid means no accidental duplicate securities in ranking output
        and the companies table has a unique ticker identity.
        """
        return (
            not self.duplicate_ticker_companies
            and not self.duplicate_ranking_rows
        )

    def to_markdown(self) -> str:
        lines = ["## Securities validation report", ""]
        lines.append("### Companies table")
        lines.append(f"- total companies: {self.total_companies}")
        lines.append(f"- unique cik: {self.unique_cik_companies}")
        lines.append(f"- unique ticker: {self.unique_ticker_companies}")
        lines.append(f"- multi-ticker cik groups: {len(self.multi_ticker_ciks)}")
        for g in self.multi_ticker_ciks:
            lines.append(f"  - {g['cik']}: {', '.join(g['tickers'])} ({g['count']} tickers)")
        if self.duplicate_ticker_companies:
            lines.append("- duplicate tickers in companies (data bug):")
            for t, n in self.duplicate_ticker_companies:
                lines.append(f"  - {t}: {n} rows")

        lines.append("")
        lines.append("### Ranking output")
        lines.append(f"- total rows: {self.ranking_rows}")
        lines.append(f"- unique cik: {self.unique_cik_ranking}")
        lines.append(f"- unique ticker: {self.unique_ticker_ranking}")
        if self.duplicate_ranking_rows:
            lines.append("- duplicate (cik, ticker) rows in ranking:")
            for cik, ticker, n in self.duplicate_ranking_rows:
                lines.append(f"  - {cik} / {ticker}: {n} rows")
        else:
            lines.append("- duplicate (cik, ticker) rows in ranking: none")

        lines.append("")
        lines.append(f"### Result: {'PASS' if self.is_valid else 'FAIL'}")
        return "\n".join(lines)

    def to_text(self) -> str:
        return self.to_markdown()


def validate_securities(db: DuckDBManager, analysis_date: date | None = None) -> SecuritiesValidationReport:
    report = SecuritiesValidationReport()

    # Companies table identity
    row = db.query_df("""
        SELECT COUNT(*) AS total,
               COUNT(DISTINCT cik) AS unique_cik,
               COUNT(DISTINCT ticker) AS unique_ticker
        FROM companies
    """).iloc[0]
    report.total_companies = int(row["total"])
    report.unique_cik_companies = int(row["unique_cik"])
    report.unique_ticker_companies = int(row["unique_ticker"])

    multi = db.query_df("""
        SELECT cik,
               COUNT(*) AS n,
               array_agg(ticker ORDER BY ticker) AS tickers,
               array_agg(DISTINCT company_name) AS names
        FROM companies
        GROUP BY cik
        HAVING COUNT(*) > 1
        ORDER BY n DESC
    """)
    for _, r in multi.iterrows():
        report.multi_ticker_ciks.append({
            "cik": str(r["cik"]),
            "count": int(r["n"]),
            "tickers": list(r["tickers"]),
            "names": list(r["names"]),
        })

    dup_ticker = db.query_df("""
        SELECT ticker, COUNT(*) AS n
        FROM companies
        GROUP BY ticker
        HAVING COUNT(*) > 1
    """)
    for _, r in dup_ticker.iterrows():
        report.duplicate_ticker_companies.append((str(r["ticker"]), int(r["n"])))

    # Ranking output identity
    if analysis_date is None:
        latest = db.query_df("SELECT MAX(analysis_date) AS d FROM ranking_results_default").iloc[0]["d"]
        analysis_date = latest if latest and not (hasattr(latest, "isna") and latest.isna()) else date.today()

    ranking = db.query_df("""
        SELECT COUNT(*) AS total,
               COUNT(DISTINCT cik) AS unique_cik,
               COUNT(DISTINCT ticker) AS unique_ticker
        FROM ranking_results_default
        WHERE analysis_date = ?
    """, [str(analysis_date)]).iloc[0]
    report.ranking_rows = int(ranking["total"])
    report.unique_cik_ranking = int(ranking["unique_cik"])
    report.unique_ticker_ranking = int(ranking["unique_ticker"])

    rank_dups = db.query_df("""
        SELECT cik, ticker, COUNT(*) AS n
        FROM ranking_results_default
        WHERE analysis_date = ?
        GROUP BY cik, ticker
        HAVING COUNT(*) > 1
    """, [str(analysis_date)])
    for _, r in rank_dups.iterrows():
        report.duplicate_ranking_rows.append((str(r["cik"]), str(r["ticker"]), int(r["n"])))

    return report
