"""P0.5 final data-quality validation across the universe.

This module implements the capstone validation layer (REQ-010) that checks
metric coverage, data freshness, value sanity, and universe completeness
across the full universe. It also provides the unified ``DataQualityReport``
that rolls up all 5 validation sub-reports (securities + classification +
benchmarks + provenance + data-quality) into a single PASS/FAIL sign-off for
the P0 milestone.

This layer is validation-only — it adds checks and reports; it does NOT change
any scoring, weights, percentile, factor definitions, benchmark populations, or
investment-status logic (no-silent-change rule, REQ-C03).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.validation.benchmarks import BenchmarkValidationReport, validate_benchmarks
from stock_fundamental.validation.classification import (
    ClassificationCoverageReport,
    validate_classification,
)
from stock_fundamental.validation.provenance import ProvenanceValidationReport, validate_provenance
from stock_fundamental.validation.securities import SecuritiesValidationReport, validate_securities


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _resolve_analysis_date(db: DuckDBManager, analysis_date: date | None) -> str:
    """Resolve the analysis date to a YYYY-MM-DD string (latest ranking run if
    not provided), matching the pattern used by the other validation modules."""
    if analysis_date is None:
        latest = db.query_df(
            "SELECT MAX(analysis_date) AS d FROM ranking_results_default"
        ).iloc[0]["d"]
        if latest is None or (hasattr(latest, "isna") and pd.isna(latest)):
            analysis_date = date.today()
        else:
            analysis_date = latest

    if hasattr(analysis_date, "strftime") and not pd.isna(analysis_date):
        return analysis_date.strftime("%Y-%m-%d")
    if pd.isna(analysis_date):
        return date.today().strftime("%Y-%m-%d")
    return str(analysis_date)[:10]


def _default_factor_count() -> int:
    """Return the total number of factor entries in ``ranking.yaml``.

    Used for the low-coverage threshold (R1: N = factor_count // 2). Loaded
    lazily to avoid a hard config dependency at import time.
    """
    from stock_fundamental.config.loader import load_ranking_config

    cfg = load_ranking_config()
    return len(cfg.all_factor_names())


def _percentile(s: pd.Series, q: float) -> float:
    """Linear-interpolation percentile (matches numpy/pandas default)."""
    if s.empty:
        return 0.0
    return float(s.quantile(q))


# ---------------------------------------------------------------------------
# R1–R4: DataQualityValidationReport
# ---------------------------------------------------------------------------

@dataclass
class DataQualityValidationReport:
    """Cross-cutting data-quality audit report (P0.5, REQ-010).

    Checks metric coverage (R1), data freshness (R2), value sanity (R3), and
    universe completeness (R4). Hard gates (must be 0 for ``is_valid``):

    - ``tickers_with_zero_metrics`` (R1): every ticker in ``ranking_results``
      must have at least one non-null metric in ``fundamental_metrics``.
    - ``tickers_with_zero_filing_date`` (R2): every ticker with metrics must
      have at least one non-null ``source_filing_date``.
    - ``inf_or_nan_metric_count`` (R3): no metric row may have inf/NaN value.
    - ``universe_mismatch_count`` (R4): companies-with-metrics-not-ranked +
      ranking orphans + metrics-not-ranked. Companies with NO metrics that are
      not ranked are expected (``companies_not_ranked_no_metrics``) and are NOT
      counted as a mismatch.

    All other findings (low coverage, stale data, implausible values) are
    reported for manual review but are NOT hard gates — they may be legitimate
    edge cases (KNOWN RISKS in the task spec).
    """

    analysis_date: str = ""

    # R1 — metric coverage
    total_tickers_with_metrics: int = 0
    coverage_min: int = 0
    coverage_p25: float = 0.0
    coverage_median: float = 0.0
    coverage_p75: float = 0.0
    coverage_max: int = 0
    low_coverage_threshold: int = 0
    low_coverage_ticker_count: int = 0
    low_coverage_examples: list[str] = field(default_factory=list)
    per_metric_coverage: list[dict[str, Any]] = field(default_factory=list)
    low_coverage_metrics: list[dict[str, Any]] = field(default_factory=list)
    ranking_ticker_count: int = 0
    tickers_with_zero_metrics: int = 0  # HARD GATE

    # R2 — data freshness
    filing_date_min: str = ""
    filing_date_median: str = ""
    filing_date_max: str = ""
    stale_18m_count: int = 0
    stale_18m_examples: list[str] = field(default_factory=list)
    stale_24m_count: int = 0
    stale_24m_examples: list[str] = field(default_factory=list)
    tickers_with_zero_filing_date: int = 0  # HARD GATE

    # R3 — value sanity
    negative_revenue_count: int = 0
    negative_revenue_examples: list[str] = field(default_factory=list)
    gross_margin_out_of_range_count: int = 0
    gross_margin_out_of_range_examples: list[str] = field(default_factory=list)
    roe_roa_roic_out_of_range_count: int = 0
    roe_roa_roic_out_of_range_examples: list[str] = field(default_factory=list)
    negative_debt_to_equity_count: int = 0
    negative_debt_to_equity_examples: list[str] = field(default_factory=list)
    negative_current_ratio_count: int = 0
    negative_current_ratio_examples: list[str] = field(default_factory=list)
    inf_or_nan_metric_count: int = 0  # HARD GATE

    # R4 — universe completeness
    companies_count: int = 0
    ranking_count: int = 0
    metrics_ticker_count: int = 0
    companies_not_ranked_with_metrics: int = 0  # HARD GATE component
    companies_not_ranked_with_metrics_examples: list[str] = field(default_factory=list)
    companies_not_ranked_no_metrics: int = 0  # reported, NOT a hard gate (expected)
    companies_not_ranked_no_metrics_examples: list[str] = field(default_factory=list)
    ranking_orphans: int = 0  # HARD GATE component
    ranking_orphans_examples: list[str] = field(default_factory=list)
    metrics_not_ranked: int = 0  # HARD GATE component
    metrics_not_ranked_examples: list[str] = field(default_factory=list)
    universe_mismatch_count: int = 0  # HARD GATE
    # Legacy aliases kept for backward compatibility with existing tests/readers.
    companies_not_in_ranking: int = 0
    companies_not_in_ranking_examples: list[str] = field(default_factory=list)
    ranking_not_in_companies: int = 0
    ranking_not_in_companies_examples: list[str] = field(default_factory=list)
    metrics_not_in_ranking: int = 0
    metrics_not_in_ranking_examples: list[str] = field(default_factory=list)

    # Lightweight mode flag (coverage + completeness only; skips freshness/sanity)
    lightweight: bool = False

    @property
    def is_valid(self) -> bool:
        """True iff every hard gate passes (all counts == 0)."""
        return (
            self.tickers_with_zero_metrics == 0
            and self.tickers_with_zero_filing_date == 0
            and self.inf_or_nan_metric_count == 0
            and self.universe_mismatch_count == 0
        )

    def to_markdown(self) -> str:
        lines = ["## Data-quality validation report", ""]
        lines.append(f"- analysis date: {self.analysis_date}")
        lines.append(f"- mode: {'lightweight (coverage + completeness)' if self.lightweight else 'full'}")
        lines.append("")

        # R1 — metric coverage
        lines.append("### R1 — Metric coverage")
        lines.append(f"- tickers with >= 1 non-null metric: {self.total_tickers_with_metrics}")
        lines.append(f"- ranking tickers: {self.ranking_ticker_count}")
        lines.append(
            f"- per-ticker non-null metric count: "
            f"min={self.coverage_min}, p25={self.coverage_p25:.1f}, "
            f"median={self.coverage_median:.1f}, p75={self.coverage_p75:.1f}, "
            f"max={self.coverage_max}"
        )
        lines.append(f"- low-coverage threshold (factors/2): {self.low_coverage_threshold}")
        lines.append(f"- low-coverage tickers (< {self.low_coverage_threshold} metrics): {self.low_coverage_ticker_count}")
        if self.low_coverage_examples:
            lines.append(f"  examples: {', '.join(self.low_coverage_examples[:20])}")
        lines.append(f"- per-metric coverage (< 50% flagged): {len(self.low_coverage_metrics)} metrics below 50%")
        for m in self.low_coverage_metrics[:20]:
            lines.append(f"  - {m['metric_name']}: {m['count']}/{m['total']} ({m['pct']:.1f}%)")
        lines.append(f"- HARD GATE tickers_with_zero_metrics: {self.tickers_with_zero_metrics}")
        lines.append("")

        # R2 — data freshness (skipped in lightweight mode)
        if not self.lightweight:
            lines.append("### R2 — Data freshness")
            lines.append(f"- source_filing_date distribution: min={self.filing_date_min}, median={self.filing_date_median}, max={self.filing_date_max}")
            lines.append(f"- stale (> 18 months): {self.stale_18m_count} tickers")
            if self.stale_18m_examples:
                lines.append(f"  examples: {', '.join(self.stale_18m_examples[:20])}")
            lines.append(f"- very stale (> 24 months): {self.stale_24m_count} tickers")
            if self.stale_24m_examples:
                lines.append(f"  examples: {', '.join(self.stale_24m_examples[:20])}")
            lines.append(f"- HARD GATE tickers_with_zero_filing_date: {self.tickers_with_zero_filing_date}")
            lines.append("")

            # R3 — value sanity
            lines.append("### R3 — Value sanity (reported, not hard gates except inf/NaN)")
            lines.append(f"- negative revenue (< 0): {self.negative_revenue_count}")
            if self.negative_revenue_examples:
                lines.append(f"  examples: {', '.join(self.negative_revenue_examples[:10])}")
            lines.append(f"- gross_margin outside [-1, 1]: {self.gross_margin_out_of_range_count}")
            if self.gross_margin_out_of_range_examples:
                lines.append(f"  examples: {', '.join(self.gross_margin_out_of_range_examples[:10])}")
            lines.append(f"- roe/roa/roic outside [-5, 5]: {self.roe_roa_roic_out_of_range_count}")
            if self.roe_roa_roic_out_of_range_examples:
                lines.append(f"  examples: {', '.join(self.roe_roa_roic_out_of_range_examples[:10])}")
            lines.append(f"- negative debt_to_equity (< 0): {self.negative_debt_to_equity_count}")
            if self.negative_debt_to_equity_examples:
                lines.append(f"  examples: {', '.join(self.negative_debt_to_equity_examples[:10])}")
            lines.append(f"- negative current_ratio (< 0): {self.negative_current_ratio_count}")
            if self.negative_current_ratio_examples:
                lines.append(f"  examples: {', '.join(self.negative_current_ratio_examples[:10])}")
            lines.append(f"- HARD GATE inf_or_nan_metric_count: {self.inf_or_nan_metric_count}")
            lines.append("")

        # R4 — universe completeness
        lines.append("### R4 — Universe completeness")
        lines.append(f"- companies: {self.companies_count}")
        lines.append(f"- ranking_results: {self.ranking_count}")
        lines.append(f"- fundamental_metrics tickers: {self.metrics_ticker_count}")
        lines.append(
            f"- companies not ranked WITH metrics (hard gate): "
            f"{self.companies_not_ranked_with_metrics}"
        )
        if self.companies_not_ranked_with_metrics_examples:
            lines.append(f"  examples: {', '.join(self.companies_not_ranked_with_metrics_examples[:20])}")
        lines.append(
            f"- companies not ranked NO metrics (expected, not a gate): "
            f"{self.companies_not_ranked_no_metrics}"
        )
        if self.companies_not_ranked_no_metrics_examples:
            lines.append(f"  examples: {', '.join(self.companies_not_ranked_no_metrics_examples[:20])}")
        lines.append(f"- ranking orphans (not in companies, hard gate): {self.ranking_orphans}")
        if self.ranking_orphans_examples:
            lines.append(f"  examples: {', '.join(self.ranking_orphans_examples[:20])}")
        lines.append(f"- metrics not in ranking (hard gate): {self.metrics_not_ranked}")
        if self.metrics_not_ranked_examples:
            lines.append(f"  examples: {', '.join(self.metrics_not_ranked_examples[:20])}")
        lines.append(f"- HARD GATE universe_mismatch_count: {self.universe_mismatch_count}")
        lines.append("")

        lines.append(f"### Result: {'PASS' if self.is_valid else 'FAIL'}")
        return "\n".join(lines)

    def to_text(self) -> str:
        return self.to_markdown()


def validate_data_quality(
    db: DuckDBManager,
    analysis_date: date | None = None,
    factor_count: int | None = None,
    lightweight: bool = False,
) -> DataQualityValidationReport:
    """Validate cross-cutting data quality for the given analysis date.

    Runs the R1–R4 checks described in ``docs/tasks/P0.5_data_quality_validation.md``.
    In ``lightweight`` mode (used by ``_cmd_rank``) only coverage (R1) and
    completeness (R4) are evaluated; freshness (R2) and sanity (R3) are skipped.

    Parameters
    ----------
    db:
        DuckDB manager pointing at the fundamentals database.
    analysis_date:
        Analysis date to validate. If ``None``, the latest ranking run is used.
    factor_count:
        Total number of factor entries in ``ranking.yaml`` (for the low-coverage
        threshold N = factor_count // 2). If ``None``, loaded from config.
    lightweight:
        If True, skip freshness and sanity checks (coverage + completeness only).
    """
    report = DataQualityValidationReport(lightweight=lightweight)
    report.analysis_date = _resolve_analysis_date(db, analysis_date)
    ad = report.analysis_date

    if factor_count is None:
        factor_count = _default_factor_count()
    report.low_coverage_threshold = factor_count // 2

    # ------------------------------------------------------------------
    # R1 — Metric coverage
    # ------------------------------------------------------------------
    per_ticker = db.query_df(
        """
        SELECT ticker, COUNT(*) AS n
        FROM fundamental_metrics_default
        WHERE analysis_date = ? AND metric_value IS NOT NULL
        GROUP BY ticker
        """,
        [ad],
    )
    report.total_tickers_with_metrics = len(per_ticker)
    if not per_ticker.empty:
        counts = per_ticker["n"].astype(int)
        report.coverage_min = int(counts.min())
        report.coverage_p25 = _percentile(counts, 0.25)
        report.coverage_median = _percentile(counts, 0.50)
        report.coverage_p75 = _percentile(counts, 0.75)
        report.coverage_max = int(counts.max())

        low = per_ticker[per_ticker["n"] < report.low_coverage_threshold]
        report.low_coverage_ticker_count = len(low)
        report.low_coverage_examples = sorted(low["ticker"].tolist())[:20]

    # Ranking tickers
    ranking = db.query_df(
        "SELECT DISTINCT ticker FROM ranking_results_default WHERE analysis_date = ?",
        [ad],
    )
    report.ranking_ticker_count = len(ranking)
    ranking_tickers = set(ranking["ticker"].tolist()) if not ranking.empty else set()
    metric_tickers = set(per_ticker["ticker"].tolist()) if not per_ticker.empty else set()

    # HARD GATE: every ranking ticker must have >= 1 non-null metric.
    report.tickers_with_zero_metrics = len(ranking_tickers - metric_tickers)

    # Per-metric coverage
    if metric_tickers:
        total_tickers = len(metric_tickers)
        per_metric = db.query_df(
            """
            SELECT metric_name, COUNT(*) AS n
            FROM fundamental_metrics_default
            WHERE analysis_date = ? AND metric_value IS NOT NULL
            GROUP BY metric_name
            ORDER BY metric_name
            """,
            [ad],
        )
        for _, r in per_metric.iterrows():
            cnt = int(r["n"])
            pct = 100.0 * cnt / total_tickers if total_tickers else 0.0
            entry = {"metric_name": str(r["metric_name"]), "count": cnt, "total": total_tickers, "pct": pct}
            report.per_metric_coverage.append(entry)
            if pct < 50.0:
                report.low_coverage_metrics.append(entry)

    # ------------------------------------------------------------------
    # R2 — Data freshness (skipped in lightweight mode)
    # ------------------------------------------------------------------
    if not lightweight:
        filing = db.query_df(
            """
            SELECT ticker, MAX(source_filing_date) AS latest
            FROM fundamental_metrics_default
            WHERE analysis_date = ? AND metric_value IS NOT NULL
            GROUP BY ticker
            """,
            [ad],
        )
        if not filing.empty:
            valid_dates = filing["latest"].dropna()
            if not valid_dates.empty:
                dmin = valid_dates.min()
                dmed = valid_dates.median()
                dmax = valid_dates.max()
                report.filing_date_min = str(dmin)[:10]
                report.filing_date_median = str(dmed)[:10]
                report.filing_date_max = str(dmax)[:10]

            # HARD GATE: tickers with metrics but no non-null source_filing_date.
            zero_filing = filing[filing["latest"].isna()]
            report.tickers_with_zero_filing_date = len(zero_filing)

            # Stale analysis: compare latest filing date to the analysis date.
            if valid_dates.empty:
                # All tickers have null filing dates — already counted above.
                pass
            else:
                ad_date = pd.to_datetime(ad).date()
                months_18 = pd.Timedelta(days=548)  # ~18 months
                months_24 = pd.Timedelta(days=731)  # ~24 months
                filing_dt = pd.to_datetime(filing["latest"], errors="coerce")
                ad_ts = pd.Timestamp(ad_date)
                stale_18 = filing[filing_dt < (ad_ts - months_18)]
                stale_24 = filing[filing_dt < (ad_ts - months_24)]
                report.stale_18m_count = len(stale_18)
                report.stale_18m_examples = sorted(stale_18["ticker"].tolist())[:20]
                report.stale_24m_count = len(stale_24)
                report.stale_24m_examples = sorted(stale_24["ticker"].tolist())[:20]

        # ------------------------------------------------------------------
        # R3 — Value sanity (skipped in lightweight mode)
        # ------------------------------------------------------------------
        # inf / NaN hard gate
        inf_df = db.query_df(
            """
            SELECT COUNT(*) AS n
            FROM fundamental_metrics_default
            WHERE analysis_date = ? AND metric_value IS NOT NULL
              AND (isinf(metric_value) OR isnan(metric_value))
            """,
            [ad],
        )
        report.inf_or_nan_metric_count = int(inf_df.iloc[0]["n"]) if not inf_df.empty else 0

        # Negative revenue
        neg_rev = db.query_df(
            """
            SELECT DISTINCT ticker FROM fundamental_metrics_default
            WHERE analysis_date = ? AND metric_name = 'revenue'
              AND metric_value IS NOT NULL AND metric_value < 0
            ORDER BY ticker
            """,
            [ad],
        )
        report.negative_revenue_count = len(neg_rev)
        report.negative_revenue_examples = neg_rev["ticker"].tolist()[:10]

        # gross_margin outside [-1, 1]
        gm = db.query_df(
            """
            SELECT DISTINCT ticker FROM fundamental_metrics_default
            WHERE analysis_date = ? AND metric_name = 'gross_margin'
              AND metric_value IS NOT NULL
              AND (metric_value < -1 OR metric_value > 1)
            ORDER BY ticker
            """,
            [ad],
        )
        report.gross_margin_out_of_range_count = len(gm)
        report.gross_margin_out_of_range_examples = gm["ticker"].tolist()[:10]

        # roe / roa / roic outside [-5, 5]
        roe = db.query_df(
            """
            SELECT DISTINCT ticker FROM fundamental_metrics_default
            WHERE analysis_date = ? AND metric_name IN ('roe', 'roa', 'roic')
              AND metric_value IS NOT NULL
              AND (metric_value < -5 OR metric_value > 5)
            ORDER BY ticker
            """,
            [ad],
        )
        report.roe_roa_roic_out_of_range_count = len(roe)
        report.roe_roa_roic_out_of_range_examples = roe["ticker"].tolist()[:10]

        # negative debt_to_equity
        nde = db.query_df(
            """
            SELECT DISTINCT ticker FROM fundamental_metrics_default
            WHERE analysis_date = ? AND metric_name = 'debt_to_equity'
              AND metric_value IS NOT NULL AND metric_value < 0
            ORDER BY ticker
            """,
            [ad],
        )
        report.negative_debt_to_equity_count = len(nde)
        report.negative_debt_to_equity_examples = nde["ticker"].tolist()[:10]

        # negative current_ratio
        ncr = db.query_df(
            """
            SELECT DISTINCT ticker FROM fundamental_metrics_default
            WHERE analysis_date = ? AND metric_name = 'current_ratio'
              AND metric_value IS NOT NULL AND metric_value < 0
            ORDER BY ticker
            """,
            [ad],
        )
        report.negative_current_ratio_count = len(ncr)
        report.negative_current_ratio_examples = ncr["ticker"].tolist()[:10]

    # ------------------------------------------------------------------
    # R4 — Universe completeness
    # ------------------------------------------------------------------
    # Refined gate (P0.5-fix D1): distinguish companies-with-no-metrics
    # (expected — cannot rank without data) from companies-with-metrics-not-
    # ranked (bug). Only the latter plus ranking orphans and metrics-not-ranked
    # count toward universe_mismatch_count.
    companies = db.query_df("SELECT ticker FROM companies")
    report.companies_count = len(companies)
    report.ranking_count = len(ranking_tickers)
    report.metrics_ticker_count = len(metric_tickers)

    company_tickers = set(companies["ticker"].tolist()) if not companies.empty else set()

    # companies not in ranking, split by whether they have metrics.
    c_not_r = company_tickers - ranking_tickers
    c_not_r_with_metrics = c_not_r & metric_tickers
    c_not_r_no_metrics = c_not_r - metric_tickers
    report.companies_not_ranked_with_metrics = len(c_not_r_with_metrics)
    report.companies_not_ranked_with_metrics_examples = sorted(c_not_r_with_metrics)[:20]
    report.companies_not_ranked_no_metrics = len(c_not_r_no_metrics)
    report.companies_not_ranked_no_metrics_examples = sorted(c_not_r_no_metrics)[:20]

    # ranking not in companies (orphans)
    r_not_c = ranking_tickers - company_tickers
    report.ranking_orphans = len(r_not_c)
    report.ranking_orphans_examples = sorted(r_not_c)[:20]

    # metrics not in ranking
    m_not_r = metric_tickers - ranking_tickers
    report.metrics_not_ranked = len(m_not_r)
    report.metrics_not_ranked_examples = sorted(m_not_r)[:20]

    # Legacy aliases (kept for backward compatibility with existing readers).
    report.companies_not_in_ranking = len(c_not_r)
    report.companies_not_in_ranking_examples = sorted(c_not_r)[:20]
    report.ranking_not_in_companies = len(r_not_c)
    report.ranking_not_in_companies_examples = sorted(r_not_c)[:20]
    report.metrics_not_in_ranking = len(m_not_r)
    report.metrics_not_in_ranking_examples = sorted(m_not_r)[:20]

    # universe_mismatch_count EXCLUDES companies_not_ranked_no_metrics (expected).
    report.universe_mismatch_count = (
        report.companies_not_ranked_with_metrics
        + report.ranking_orphans
        + report.metrics_not_ranked
    )

    return report


# ---------------------------------------------------------------------------
# R5 — Unified DataQualityReport
# ---------------------------------------------------------------------------

@dataclass
class DataQualityReport:
    """Unified sign-off report aggregating all 5 P0 validation sub-reports.

    Holds the securities, classification, benchmarks, provenance, and
    data-quality sub-reports. ``is_valid`` is True iff ALL 5 sub-reports are
    valid. ``summary_line()`` returns a single-line sign-off for the P0
    milestone.
    """

    securities: SecuritiesValidationReport | None = None
    classification: ClassificationCoverageReport | None = None
    benchmarks: BenchmarkValidationReport | None = None
    provenance: ProvenanceValidationReport | None = None
    data_quality: DataQualityValidationReport | None = None

    @property
    def is_valid(self) -> bool:
        """True iff all 5 sub-reports are valid."""
        return all(
            r is not None and r.is_valid
            for r in (self.securities, self.classification, self.benchmarks, self.provenance, self.data_quality)
        )

    @property
    def _sub_reports(self) -> list[tuple[str, Any]]:
        return [
            ("securities", self.securities),
            ("classification", self.classification),
            ("benchmarks", self.benchmarks),
            ("provenance", self.provenance),
            ("data_quality", self.data_quality),
        ]

    def summary_line(self) -> str:
        """Single-line sign-off, e.g. ``DATA QUALITY: PASS | 1126 tickers | ...``."""
        status = "PASS" if self.is_valid else "FAIL"
        tickers = 0
        if self.data_quality is not None:
            tickers = self.data_quality.ranking_ticker_count
        elif self.securities is not None:
            tickers = self.securities.ranking_rows
        # Count "tests" as the number of sub-reports evaluated.
        tests = sum(1 for _, r in self._sub_reports if r is not None)
        # Defects = number of sub-reports that failed.
        defects = sum(1 for _, r in self._sub_reports if r is not None and not r.is_valid)
        # Hard gates: sum the hard-gate counts from the data-quality sub-report.
        gates = 0
        if self.data_quality is not None:
            dq = self.data_quality
            gates = (
                dq.tickers_with_zero_metrics
                + dq.tickers_with_zero_filing_date
                + dq.inf_or_nan_metric_count
                + dq.universe_mismatch_count
            )
        return f"DATA QUALITY: {status} | {tickers} tickers | {tests} tests | {defects} defects | all gates {gates}"

    def to_markdown(self) -> str:
        lines = ["# Data quality report (unified P0 sign-off)", ""]
        lines.append(self.summary_line())
        lines.append("")
        lines.append("## Sub-report summary")
        for name, r in self._sub_reports:
            if r is None:
                lines.append(f"- {name}: (not run)")
            else:
                status = "PASS" if r.is_valid else "FAIL"
                lines.append(f"- {name}: {status}")
        lines.append("")
        lines.append("## Detailed sub-reports")
        for name, r in self._sub_reports:
            if r is None:
                continue
            lines.append("")
            lines.append(r.to_markdown())
        lines.append("")
        lines.append(f"## Overall: {'PASS' if self.is_valid else 'FAIL'}")
        return "\n".join(lines)

    def to_text(self) -> str:
        return self.to_markdown()


def build_data_quality_report(
    db: DuckDBManager,
    analysis_date: date | None = None,
    lightweight: bool = False,
) -> DataQualityReport:
    """Run all 5 validations and return the unified ``DataQualityReport``."""
    return DataQualityReport(
        securities=validate_securities(db, analysis_date),
        classification=validate_classification(db, analysis_date),
        benchmarks=validate_benchmarks(db, analysis_date),
        provenance=validate_provenance(db, analysis_date),
        data_quality=validate_data_quality(db, analysis_date, lightweight=lightweight),
    )
