from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd

from stock_fundamental.storage.duckdb import DuckDBManager


@dataclass
class ProvenanceValidationReport:
    """Audit report for filing/data provenance of fundamental metrics (P0.4).

    Verifies that every metric row in ``fundamental_metrics`` is traceable to an
    SEC filing (or explicitly marked as a TTM composite). The hard gate is that
    non-TTM metrics must have a non-null ``source_accn``; TTM rows are a known
    composite gap (DEC-010) and are NOT counted as missing provenance.
    """

    analysis_date: str = ""
    total_metric_rows: int = 0
    missing_source_form: int = 0
    missing_source_accn_non_ttm: int = 0
    missing_source_filing_date: int = 0
    missing_period_end: int = 0
    missing_period_type: int = 0
    # P0.4-fix D1: consistency guard — rows where source_form='TTM' but
    # period_type != 'ttm' are internally contradictory metadata.
    ttm_period_type_inconsistency: int = 0
    ttm_count: int = 0
    amendment_sourced_count: int = 0
    # P0.4-fix D3: method used for amendment counting ('filings-join' when the
    # filings table is populated, 'source_form-fallback' when it is empty).
    amendment_count_method: str = ""
    # P0.4-fix D2: fy/fp coverage (reported, not a hard gate — injected test rows
    # and legacy rows may legitimately lack fy/fp).
    missing_fy: int = 0
    missing_fp: int = 0
    total_ranking_rows: int = 0
    tickers_with_primary_source: int = 0
    tickers_missing_primary_source: int = 0
    examples: list[dict[str, Any]] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        """True iff every hard gate passes (TTM gaps are not a failure)."""
        return (
            self.missing_source_form == 0
            and self.missing_source_accn_non_ttm == 0
            and self.missing_source_filing_date == 0
            and self.missing_period_end == 0
            and self.missing_period_type == 0
            and self.ttm_period_type_inconsistency == 0
            and self.tickers_missing_primary_source == 0
        )

    def to_markdown(self) -> str:
        lines = ["## Provenance validation report", ""]
        lines.append(f"- analysis date: {self.analysis_date}")
        lines.append(f"- total metric rows (non-null value): {self.total_metric_rows}")
        lines.append("")
        lines.append("### Missing-provenance gates (must be 0)")
        lines.append(f"- missing source_form: {self.missing_source_form}")
        lines.append(f"- missing source_accn (non-TTM): {self.missing_source_accn_non_ttm}")
        lines.append(f"- missing source_filing_date: {self.missing_source_filing_date}")
        lines.append(f"- missing period_end: {self.missing_period_end}")
        lines.append(f"- missing period_type: {self.missing_period_type}")
        lines.append(f"- TTM period_type inconsistency (D1): {self.ttm_period_type_inconsistency}")
        lines.append("")
        lines.append("### fy/fp coverage (D2; reported, not a hard gate)")
        lines.append(f"- missing fy: {self.missing_fy}")
        lines.append(f"- missing fp: {self.missing_fp}")
        lines.append("")
        lines.append("### Composite / amendment provenance (reported, not a failure)")
        lines.append(f"- TTM metric rows (source_form=TTM): {self.ttm_count}")
        lines.append(f"- amendment-sourced metric rows: {self.amendment_sourced_count}")
        lines.append(f"- amendment count method: {self.amendment_count_method or 'n/a'}")
        lines.append("")
        lines.append("### Per-ticker primary source coverage (ranking_results)")
        lines.append(f"- total ranking rows: {self.total_ranking_rows}")
        lines.append(f"- tickers with primary_source populated: {self.tickers_with_primary_source}")
        lines.append(f"- tickers missing primary_source_form: {self.tickers_missing_primary_source}")
        lines.append("")
        if self.examples:
            lines.append("### Representative examples")
            for ex in self.examples:
                lines.append(
                    f"- {ex['ticker']} {ex['metric_name']}: form={ex['source_form']}, "
                    f"accn={ex['source_accn']}, filing_date={ex['source_filing_date']}, "
                    f"period_type={ex['period_type']}"
                )
            lines.append("")
        lines.append(f"### Result: {'PASS' if self.is_valid else 'FAIL'}")
        return "\n".join(lines)

    def to_text(self) -> str:
        return self.to_markdown()


def validate_provenance(
    db: DuckDBManager,
    analysis_date: date | None = None,
) -> ProvenanceValidationReport:
    """Validate filing/period provenance for the given analysis date.

    Queries ``fundamental_metrics`` for non-null metric rows and checks that:
    - every row has a non-null ``source_form``, ``source_filing_date``,
      ``period_end``, and ``period_type``;
    - every non-TTM row has a non-null ``source_accn`` (TTM rows are a known
      composite gap per DEC-010 and are NOT counted as missing);
    - source_form='TTM' implies period_type='ttm' (D1 consistency guard);
    - ``ranking_results`` has ``primary_source_*`` populated for every ticker.
    Also reports the count of TTM rows, fy/fp coverage (D2), and
    amendment-sourced metrics. Amendment counting prefers a join to
    ``filings.is_amendment`` when the filings table is populated; when it is
    empty, it falls back to counting by ``source_form LIKE '%/A'`` (D3).
    """
    report = ProvenanceValidationReport()

    # Resolve the analysis date to the latest ranking run if not provided.
    if analysis_date is None:
        latest = db.query_df(
            "SELECT MAX(analysis_date) AS d FROM ranking_results"
        ).iloc[0]["d"]
        if latest is None or (hasattr(latest, "isna") and pd.isna(latest)):
            analysis_date = date.today()
        else:
            analysis_date = latest

    # Normalize to a YYYY-MM-DD string for DuckDB parameter binding.
    if hasattr(analysis_date, "strftime") and not pd.isna(analysis_date):
        analysis_date_str = analysis_date.strftime("%Y-%m-%d")
    elif pd.isna(analysis_date):
        analysis_date_str = date.today().strftime("%Y-%m-%d")
    else:
        analysis_date_str = str(analysis_date)[:10]
    report.analysis_date = analysis_date_str

    metrics = db.query_df(
        "SELECT * FROM fundamental_metrics WHERE analysis_date = ? AND metric_value IS NOT NULL",
        [analysis_date_str],
    )
    if metrics.empty:
        # Still check ranking_results primary-source coverage below.
        report.total_metric_rows = 0
    else:
        report.total_metric_rows = len(metrics)
        report.missing_source_form = int(metrics["source_form"].isna().sum())
        # TTM rows are a known composite gap (DEC-010): exclude from the accn gate.
        non_ttm = metrics[metrics["source_form"] != "TTM"]
        report.missing_source_accn_non_ttm = int(non_ttm["source_accn"].isna().sum())
        report.missing_source_filing_date = int(metrics["source_filing_date"].isna().sum())
        report.missing_period_end = int(metrics["period_end"].isna().sum())
        report.missing_period_type = int(metrics["period_type"].isna().sum())
        report.ttm_count = int((metrics["source_form"] == "TTM").sum())
        # P0.4-fix D1: consistency guard — source_form='TTM' must imply
        # period_type='ttm'. Rows that violate this are contradictory metadata.
        report.ttm_period_type_inconsistency = int(
            ((metrics["source_form"] == "TTM") & (metrics["period_type"] != "ttm")).sum()
        )
        # P0.4-fix D2: fy/fp coverage (reported, not a hard gate).
        if "fy" in metrics.columns:
            report.missing_fy = int(metrics["fy"].isna().sum())
        if "fp" in metrics.columns:
            report.missing_fp = int(metrics["fp"].isna().sum())

        # Amendment-sourced metrics (P0.4-fix D3): prefer the filings-join (more
        # authoritative when filings is populated); fall back to counting by
        # source_form LIKE '%/A' (10-K/A, 20-F/A, 40-F/A, 10-Q/A) when the
        # filings table is empty. Do NOT remove the filings-join path.
        filings_count_df = db.query_df("SELECT COUNT(*) AS n FROM filings")
        filings_count = int(filings_count_df.iloc[0]["n"]) if not filings_count_df.empty else 0
        if filings_count > 0:
            amendment_df = db.query_df(
                """
                SELECT COUNT(*) AS n
                FROM fundamental_metrics fm
                JOIN filings f
                  ON fm.source_accn = f.accession_number
                WHERE fm.analysis_date = ?
                  AND fm.metric_value IS NOT NULL
                  AND fm.source_form != 'TTM'
                  AND f.is_amendment = TRUE
                """,
                [analysis_date_str],
            )
            report.amendment_sourced_count = int(amendment_df.iloc[0]["n"]) if not amendment_df.empty else 0
            report.amendment_count_method = "filings-join"
        else:
            # Fallback: count by source_form LIKE '%/A' (D3). This is a
            # lower-bound audit; the filings-join is more authoritative when
            # filings is populated (tracked in docs/DESIGN_DEBT.md).
            amendment_df = db.query_df(
                """
                SELECT COUNT(*) AS n
                FROM fundamental_metrics
                WHERE analysis_date = ?
                  AND metric_value IS NOT NULL
                  AND source_form LIKE '%/A'
                """,
                [analysis_date_str],
            )
            report.amendment_sourced_count = int(amendment_df.iloc[0]["n"]) if not amendment_df.empty else 0
            report.amendment_count_method = "source_form-fallback"

        # Representative examples: one 10-K, one 10-Q, one TTM, one amendment.
        example_queries = [
            ("10-K", "10-K-sourced"),
            ("10-Q", "10-Q-sourced"),
            ("TTM", "TTM composite"),
        ]
        seen_forms: set[str] = set()
        for form_val, label in example_queries:
            sub = metrics[metrics["source_form"] == form_val]
            if sub.empty:
                continue
            row = sub.iloc[0]
            report.examples.append(
                {
                    "ticker": str(row.get("ticker", "")),
                    "metric_name": str(row.get("metric_name", "")),
                    "source_form": str(row.get("source_form", "")),
                    "source_accn": str(row.get("source_accn", "")) if pd.notna(row.get("source_accn")) else None,
                    "source_filing_date": str(row.get("source_filing_date", "")) if pd.notna(row.get("source_filing_date")) else None,
                    "period_type": str(row.get("period_type", "")),
                }
            )
            seen_forms.add(form_val)
        # Amendment example (if any amendment-sourced metrics exist).
        # P0.4-fix D3: use the same method as the count (filings-join or
        # source_form-fallback) so the example is consistent with the count.
        if report.amendment_sourced_count > 0:
            if filings_count > 0:
                amend_example = db.query_df(
                    """
                    SELECT fm.ticker, fm.metric_name, fm.source_form, fm.source_accn,
                           fm.source_filing_date, fm.period_type
                    FROM fundamental_metrics fm
                    JOIN filings f
                      ON fm.source_accn = f.accession_number
                    WHERE fm.analysis_date = ?
                      AND fm.metric_value IS NOT NULL
                      AND fm.source_form != 'TTM'
                      AND f.is_amendment = TRUE
                    LIMIT 1
                    """,
                    [analysis_date_str],
                )
            else:
                amend_example = db.query_df(
                    """
                    SELECT ticker, metric_name, source_form, source_accn,
                           source_filing_date, period_type
                    FROM fundamental_metrics
                    WHERE analysis_date = ?
                      AND metric_value IS NOT NULL
                      AND source_form LIKE '%/A'
                    LIMIT 1
                    """,
                    [analysis_date_str],
                )
            if not amend_example.empty:
                row = amend_example.iloc[0]
                report.examples.append(
                    {
                        "ticker": str(row.get("ticker", "")),
                        "metric_name": str(row.get("metric_name", "")),
                        "source_form": str(row.get("source_form", "")),
                        "source_accn": str(row.get("source_accn", "")) if pd.notna(row.get("source_accn")) else None,
                        "source_filing_date": str(row.get("source_filing_date", "")) if pd.notna(row.get("source_filing_date")) else None,
                        "period_type": str(row.get("period_type", "")),
                    }
                )

    # Per-ticker primary-source coverage from ranking_results.
    ranking = db.query_df(
        "SELECT ticker, primary_source_form FROM ranking_results WHERE analysis_date = ?",
        [analysis_date_str],
    )
    report.total_ranking_rows = len(ranking)
    if not ranking.empty:
        # primary_source_form must be non-null for every ticker.
        if "primary_source_form" in ranking.columns:
            report.tickers_with_primary_source = int(ranking["primary_source_form"].notna().sum())
            report.tickers_missing_primary_source = int(ranking["primary_source_form"].isna().sum())
        else:
            # Column missing entirely → all tickers missing.
            report.tickers_missing_primary_source = len(ranking)

    return report
