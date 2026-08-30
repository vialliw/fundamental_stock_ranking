"""P0.5 final data-quality validation unit tests (offline).

All tests use hand-built temp DuckDB databases — no network access. They
verify the R1–R4 checks and the unified DataQualityReport (R5) described in
``docs/tasks/P0.5_data_quality_validation.md``.

Test coverage:
- test_metric_coverage — per-ticker metric count distribution + low-coverage.
- test_data_freshness — stale (18m) / very stale (24m) detection.
- test_value_sanity — implausible values reported; inf/NaN is a hard gate.
- test_universe_completeness — companies / ranking / metrics set mismatch.
- test_data_quality_report_valid — all gates pass → is_valid == True.
- test_data_quality_report_invalid — zero-metric ticker → is_valid == False.
- test_unified_report_aggregates_all — DataQualityReport with 5 sub-reports.
- test_validate_command_runs_all_five — _cmd_validate runs all 5 and returns
  0 iff all pass.
"""
from __future__ import annotations

import argparse
from datetime import date

import pytest

from stock_fundamental.config.loader import load_app_config, load_ranking_config
from stock_fundamental.fundamentals.metrics import MetricsEngine
from stock_fundamental.fundamentals.normalize import normalize_company_facts, normalize_mapped_facts
from stock_fundamental.ranking.scorer import score_universe, store_ranking
from stock_fundamental.validation.benchmarks import BenchmarkValidationReport
from stock_fundamental.validation.classification import ClassificationCoverageReport
from stock_fundamental.validation.data_quality import (
    DataQualityReport,
    DataQualityValidationReport,
    build_data_quality_report,
    validate_data_quality,
)
from stock_fundamental.validation.provenance import ProvenanceValidationReport
from stock_fundamental.validation.securities import SecuritiesValidationReport


# ---------------------------------------------------------------------------
# Helpers — build a clean fixture DB with companies + metrics + ranking
# ---------------------------------------------------------------------------

def _insert_clean_fixture(db, analysis_date="2026-08-29"):
    """Insert 3 companies, metrics for all 3, and ranking rows for all 3.

    This produces a valid universe (all gates pass) for the baseline tests.
    Metric values are realistic ratios so they do not trip the R3 sanity checks.
    """
    # Realistic values per metric (within sanity thresholds).
    metric_values = {
        "revenue": 1000.0,
        "gross_margin": 0.45,
        "roe": 0.25,
        "roa": 0.10,
        "roic": 0.15,
        "debt_to_equity": 0.50,
        "current_ratio": 2.0,
        "net_margin": 0.20,
        "operating_margin": 0.30,
        "fcf_margin": 0.15,
    }
    for ticker, cik in [("AAA", "1"), ("BBB", "2"), ("CCC", "3")]:
        db.insert_company(ticker, cik, f"Company {ticker}", "NMS", "1000",
                          "Technology", "Software", "Application Software")
        # Insert enough metrics to exceed the low-coverage threshold (10//2=5).
        for mname, mval in metric_values.items():
            db._con.execute(
                """
                INSERT INTO fundamental_metrics
                    (cik, ticker, analysis_date, available_date, period_end,
                     period_type, metric_name, metric_value, source_accn,
                     source_form, source_filing_date)
                VALUES (?, ?, ?, ?, '2024-12-31', 'annual', ?, ?, 'ACC-1', '10-K', '2025-10-31')
                """,
                [cik, ticker, analysis_date, "2025-10-31", mname, mval],
            )
        # Insert a ranking row with primary source provenance.
        db._con.execute(
            """
            INSERT INTO ranking_results
                (analysis_date, ticker, cik, company_name, composite_score,
                 primary_source_form, primary_source_accn)
            VALUES (?, ?, ?, ?, ?, '10-K', 'ACC-1')
            """,
            [analysis_date, ticker, cik, f"Company {ticker}", 70.0 + ord(ticker[0])],
        )


def _insert_filings_for_fixture(db):
    """Insert filings rows so the provenance amendment-join path is exercised."""
    db._con.execute(
        """
        INSERT INTO filings (cik, accession_number, form, filing_date, report_date, is_amendment) VALUES
        ('1', 'ACC-1', '10-K', '2025-10-31', '2024-12-31', FALSE),
        ('2', 'ACC-1', '10-K', '2025-10-31', '2024-12-31', FALSE),
        ('3', 'ACC-1', '10-K', '2025-10-31', '2024-12-31', FALSE)
        """
    )


# ---------------------------------------------------------------------------
# R1 — Metric coverage
# ---------------------------------------------------------------------------

def test_metric_coverage(temp_duckdb):
    """Per-ticker non-null metric count distribution and low-coverage detection."""
    _insert_clean_fixture(temp_duckdb)
    # Add a 4th ticker with only 2 metrics (below threshold 5).
    temp_duckdb.insert_company("LOW", "4", "Low Coverage", "NMS", "1000",
                               "Technology", "Software", "Application Software")
    for mname in ["revenue", "gross_margin"]:
        temp_duckdb._con.execute(
            """
            INSERT INTO fundamental_metrics
                (cik, ticker, analysis_date, available_date, period_end,
                 period_type, metric_name, metric_value, source_accn,
                 source_form, source_filing_date)
            VALUES ('4', 'LOW', '2026-08-29', '2025-10-31', '2024-12-31',
                    'annual', ?, 50.0, 'ACC-1', '10-K', '2025-10-31')
            """,
            [mname],
        )
    # Add LOW to ranking so it's part of the universe.
    temp_duckdb._con.execute(
        """
        INSERT INTO ranking_results
            (analysis_date, ticker, cik, company_name, composite_score,
             primary_source_form, primary_source_accn)
        VALUES ('2026-08-29', 'LOW', '4', 'Low Coverage', 10.0, '10-K', 'ACC-1')
        """
    )

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert report.total_tickers_with_metrics == 4
    assert report.coverage_min == 2  # LOW has 2
    assert report.coverage_max == 10  # AAA/BBB/CCC have 10
    assert report.low_coverage_threshold == 5  # 10 // 2
    assert report.low_coverage_ticker_count == 1
    assert "LOW" in report.low_coverage_examples
    # All 4 ranking tickers have >= 1 metric → hard gate passes.
    assert report.tickers_with_zero_metrics == 0
    # Per-metric coverage: revenue has 4/4 = 100%, all others 4/4 or 3/4.
    rev = [m for m in report.per_metric_coverage if m["metric_name"] == "revenue"][0]
    assert rev["count"] == 4
    assert rev["pct"] == pytest.approx(100.0)


def test_metric_coverage_zero_metrics(temp_duckdb):
    """A ranking ticker with zero non-null metrics → hard gate fails."""
    _insert_clean_fixture(temp_duckdb)
    # Add a ticker to ranking but give it NO metrics.
    temp_duckdb.insert_company("ZERO", "9", "Zero Metrics", "NMS", "1000",
                               "Technology", "Software", "Application Software")
    temp_duckdb._con.execute(
        """
        INSERT INTO ranking_results
            (analysis_date, ticker, cik, company_name, composite_score,
             primary_source_form, primary_source_accn)
        VALUES ('2026-08-29', 'ZERO', '9', 'Zero Metrics', 5.0, '10-K', 'ACC-1')
        """
    )

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert report.tickers_with_zero_metrics == 1
    assert not report.is_valid


# ---------------------------------------------------------------------------
# R2 — Data freshness
# ---------------------------------------------------------------------------

def test_data_freshness(temp_duckdb):
    """Stale (> 18 months) and very stale (> 24 months) detection."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)
    # AAA: recent filing (2025-10-31) — not stale.
    # BBB: 20 months old (2025-01-01) — stale (> 18m) but not very stale.
    # CCC: 30 months old (2024-02-01) — very stale (> 24m).
    temp_duckdb._con.execute(
        """
        UPDATE fundamental_metrics SET source_filing_date = '2025-01-01'
        WHERE ticker = 'BBB' AND analysis_date = '2026-08-29'
        """
    )
    temp_duckdb._con.execute(
        """
        UPDATE fundamental_metrics SET source_filing_date = '2024-02-01'
        WHERE ticker = 'CCC' AND analysis_date = '2026-08-29'
        """
    )

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    # analysis_date = 2026-08-29
    # BBB latest = 2025-01-01 → ~20 months old → stale
    # CCC latest = 2024-02-01 → ~30 months old → very stale
    assert "BBB" in report.stale_18m_examples
    assert "CCC" in report.stale_18m_examples
    assert report.stale_18m_count >= 2
    assert "CCC" in report.stale_24m_examples
    assert report.stale_24m_count >= 1
    # No ticker has zero filing dates → hard gate passes.
    assert report.tickers_with_zero_filing_date == 0


def test_data_freshness_zero_filing_date(temp_duckdb):
    """A ticker with metrics but all-null source_filing_date → hard gate fails."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)
    temp_duckdb._con.execute(
        """
        UPDATE fundamental_metrics SET source_filing_date = NULL
        WHERE ticker = 'AAA' AND analysis_date = '2026-08-29'
        """
    )

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert report.tickers_with_zero_filing_date == 1
    assert not report.is_valid


# ---------------------------------------------------------------------------
# R3 — Value sanity
# ---------------------------------------------------------------------------

def test_value_sanity(temp_duckdb):
    """Implausible values are reported; inf/NaN is a hard gate."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)
    # Inject implausible values.
    # Negative revenue for AAA.
    temp_duckdb._con.execute(
        """
        UPDATE fundamental_metrics SET metric_value = -100.0
        WHERE ticker = 'AAA' AND metric_name = 'revenue' AND analysis_date = '2026-08-29'
        """
    )
    # gross_margin > 1 for BBB.
    temp_duckdb._con.execute(
        """
        UPDATE fundamental_metrics SET metric_value = 1.5
        WHERE ticker = 'BBB' AND metric_name = 'gross_margin' AND analysis_date = '2026-08-29'
        """
    )
    # roe > 5 for CCC.
    temp_duckdb._con.execute(
        """
        UPDATE fundamental_metrics SET metric_value = 6.0
        WHERE ticker = 'CCC' AND metric_name = 'roe' AND analysis_date = '2026-08-29'
        """
    )
    # negative debt_to_equity for AAA.
    temp_duckdb._con.execute(
        """
        UPDATE fundamental_metrics SET metric_value = -2.0
        WHERE ticker = 'AAA' AND metric_name = 'debt_to_equity' AND analysis_date = '2026-08-29'
        """
    )
    # negative current_ratio for BBB.
    temp_duckdb._con.execute(
        """
        UPDATE fundamental_metrics SET metric_value = -0.5
        WHERE ticker = 'BBB' AND metric_name = 'current_ratio' AND analysis_date = '2026-08-29'
        """
    )

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert report.negative_revenue_count == 1
    assert "AAA" in report.negative_revenue_examples
    assert report.gross_margin_out_of_range_count == 1
    assert "BBB" in report.gross_margin_out_of_range_examples
    assert report.roe_roa_roic_out_of_range_count == 1
    assert "CCC" in report.roe_roa_roic_out_of_range_examples
    assert report.negative_debt_to_equity_count == 1
    assert "AAA" in report.negative_debt_to_equity_examples
    assert report.negative_current_ratio_count == 1
    assert "BBB" in report.negative_current_ratio_examples
    # No inf/NaN → hard gate passes and report is valid (sanity is not a gate).
    assert report.inf_or_nan_metric_count == 0
    assert report.is_valid, "sanity violations are reported, not hard gates"


def test_value_sanity_inf_is_hard_gate(temp_duckdb):
    """inf in metric_value → inf_or_nan_metric_count > 0 → is_valid == False."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)
    # Inject an inf value.
    temp_duckdb._con.execute(
        """
        INSERT INTO fundamental_metrics
            (cik, ticker, analysis_date, available_date, period_end,
             period_type, metric_name, metric_value, source_accn,
             source_form, source_filing_date)
        VALUES ('1', 'AAA', '2026-08-29', '2025-10-31', '2024-12-31',
                'annual', 'bad_inf', 'inf', 'ACC-1', '10-K', '2025-10-31')
        """
    )

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert report.inf_or_nan_metric_count >= 1
    assert not report.is_valid


# ---------------------------------------------------------------------------
# R4 — Universe completeness
# ---------------------------------------------------------------------------

def test_universe_completeness_refined(temp_duckdb):
    """P0.5-fix D1: a company with zero metrics not in ranking is
    companies_not_ranked_no_metrics (NOT a mismatch); a company WITH metrics
    not in ranking IS a mismatch."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)
    # Add a company with NO metrics and NO ranking row — expected, not a gate.
    temp_duckdb.insert_company("NOMETRIC", "8", "No Metric Co", "NMS", "1000",
                               "Technology", "Software", "Application Software")
    # Add a company WITH metrics but NO ranking row — a real mismatch.
    temp_duckdb.insert_company("HASMETRIC", "7", "Has Metric Co", "NMS", "1000",
                               "Technology", "Software", "Application Software")
    temp_duckdb._con.execute(
        """
        INSERT INTO fundamental_metrics
            (cik, ticker, analysis_date, available_date, period_end,
             period_type, metric_name, metric_value, source_accn,
             source_form, source_filing_date)
        VALUES ('7', 'HASMETRIC', '2026-08-29', '2025-10-31', '2024-12-31',
                'annual', 'revenue', 100.0, 'ACC-1', '10-K', '2025-10-31')
        """
    )

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert report.companies_count == 5  # AAA, BBB, CCC, NOMETRIC, HASMETRIC
    assert report.ranking_count == 3
    # NOMETRIC has no metrics → companies_not_ranked_no_metrics (expected).
    assert report.companies_not_ranked_no_metrics == 1
    assert "NOMETRIC" in report.companies_not_ranked_no_metrics_examples
    # HASMETRIC has metrics but is not ranked → hard gate component. It is
    # counted in both companies_not_ranked_with_metrics AND metrics_not_ranked
    # (it is in companies with metrics and in metrics, but not in ranking).
    assert report.companies_not_ranked_with_metrics == 1
    assert "HASMETRIC" in report.companies_not_ranked_with_metrics_examples
    assert report.metrics_not_ranked == 1
    assert "HASMETRIC" in report.metrics_not_ranked_examples
    # universe_mismatch_count excludes companies_not_ranked_no_metrics.
    assert report.universe_mismatch_count == 2
    assert not report.is_valid


def test_universe_completeness_no_metrics_is_not_mismatch(temp_duckdb):
    """P0.5-fix D1: a company with zero metrics not in ranking does NOT make
    the report invalid (it is expected, not a hard gate)."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)
    temp_duckdb.insert_company("NOMETRIC", "8", "No Metric Co", "NMS", "1000",
                               "Technology", "Software", "Application Software")

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert report.companies_not_ranked_no_metrics == 1
    assert report.companies_not_ranked_with_metrics == 0
    assert report.universe_mismatch_count == 0
    assert report.is_valid, (
        "companies with no metrics are expected; report must be valid"
    )


def test_universe_completeness_orphans(temp_duckdb):
    """P0.5-fix D1: a ranking ticker not in companies is a mismatch (orphan)."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)
    # Insert a ranking row for a ticker NOT in companies.
    temp_duckdb._con.execute(
        """
        INSERT INTO ranking_results
            (analysis_date, ticker, cik, company_name, composite_score,
             primary_source_form, primary_source_accn)
        VALUES ('2026-08-29', 'ORPHAN', '99', 'Orphan Co', 50.0, '10-K', 'ACC-1')
        """
    )

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert report.ranking_orphans == 1
    assert "ORPHAN" in report.ranking_orphans_examples
    assert report.universe_mismatch_count >= 1
    assert not report.is_valid


def test_universe_completeness_metrics_not_ranked(temp_duckdb):
    """P0.5-fix D1: a ticker in fundamental_metrics but not in ranking_results
    is caught (metrics_not_ranked hard gate component)."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)
    # Add a ticker with metrics but no ranking row.
    temp_duckdb.insert_company("EXTRA", "7", "Extra Co", "NMS", "1000",
                               "Technology", "Software", "Application Software")
    temp_duckdb._con.execute(
        """
        INSERT INTO fundamental_metrics
            (cik, ticker, analysis_date, available_date, period_end,
             period_type, metric_name, metric_value, source_accn,
             source_form, source_filing_date)
        VALUES ('7', 'EXTRA', '2026-08-29', '2025-10-31', '2024-12-31',
                'annual', 'revenue', 100.0, 'ACC-1', '10-K', '2025-10-31')
        """
    )

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert report.metrics_not_ranked == 1
    assert "EXTRA" in report.metrics_not_ranked_examples
    assert report.universe_mismatch_count >= 1
    assert not report.is_valid


# ---------------------------------------------------------------------------
# R5 — Unified DataQualityReport
# ---------------------------------------------------------------------------

def test_data_quality_report_valid(temp_duckdb):
    """All gates pass → is_valid == True."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert report.is_valid, f"expected valid, got: {report.to_text()}"
    assert report.tickers_with_zero_metrics == 0
    assert report.tickers_with_zero_filing_date == 0
    assert report.inf_or_nan_metric_count == 0
    assert report.universe_mismatch_count == 0


def test_data_quality_report_invalid(temp_duckdb):
    """Inject a zero-metric ticker → is_valid == False."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)
    temp_duckdb.insert_company("ZERO", "9", "Zero Metrics", "NMS", "1000",
                               "Technology", "Software", "Application Software")
    temp_duckdb._con.execute(
        """
        INSERT INTO ranking_results
            (analysis_date, ticker, cik, company_name, composite_score,
             primary_source_form, primary_source_accn)
        VALUES ('2026-08-29', 'ZERO', '9', 'Zero Metrics', 5.0, '10-K', 'ACC-1')
        """
    )

    report = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)
    assert not report.is_valid
    assert report.tickers_with_zero_metrics == 1


def test_unified_report_aggregates_all(temp_duckdb):
    """DataQualityReport with 5 sub-reports; is_valid is false if any one is false."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)

    # Build a unified report where all 5 sub-reports are valid.
    from stock_fundamental.validation.securities import validate_securities
    from stock_fundamental.validation.classification import validate_classification
    from stock_fundamental.validation.benchmarks import validate_benchmarks
    from stock_fundamental.validation.provenance import validate_provenance

    sec = validate_securities(temp_duckdb, "2026-08-29")
    cls = validate_classification(temp_duckdb, "2026-08-29")
    bench = validate_benchmarks(temp_duckdb, "2026-08-29")
    prov = validate_provenance(temp_duckdb, "2026-08-29")
    dq = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10)

    unified = DataQualityReport(
        securities=sec, classification=cls, benchmarks=bench,
        provenance=prov, data_quality=dq,
    )
    assert unified.is_valid, "all 5 valid → unified must be valid"
    assert "DATA QUALITY: PASS" in unified.summary_line()

    # Now invalidate one sub-report → unified must be invalid.
    bad_dq = DataQualityValidationReport(tickers_with_zero_metrics=1)
    unified2 = DataQualityReport(
        securities=sec, classification=cls, benchmarks=bench,
        provenance=prov, data_quality=bad_dq,
    )
    assert not unified2.is_valid
    assert "DATA QUALITY: FAIL" in unified2.summary_line()
    # to_text must produce a readable unified summary.
    text = unified2.to_text()
    assert "Sub-report summary" in text
    assert "data_quality: FAIL" in text


def test_unified_report_aggregates_none():
    """A DataQualityReport with all-None sub-reports is invalid (nothing passed)."""
    unified = DataQualityReport()
    assert not unified.is_valid
    assert "DATA QUALITY: FAIL" in unified.summary_line()


# ---------------------------------------------------------------------------
# R6 — CLI integration
# ---------------------------------------------------------------------------

def test_validate_command_runs_all_five(temp_duckdb, monkeypatch):
    """_cmd_validate runs all 5 validations and returns 0 iff all pass."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)

    app = load_app_config()
    monkeypatch.setattr(
        "stock_fundamental.config.loader.load_app_config",
        lambda: app,
    )
    monkeypatch.setattr(
        "stock_fundamental.cli.DuckDBManager",
        lambda path: temp_duckdb,
    )
    # Prevent _cmd_validate from closing the shared temp DB so we can call it
    # twice in this test.
    monkeypatch.setattr(temp_duckdb, "close", lambda: None)

    from stock_fundamental.cli import _cmd_validate
    args = argparse.Namespace(date="2026-08-29")
    rc = _cmd_validate(args)
    assert rc == 0, "all 5 validations pass → return 0"

    # Now inject a zero-metric ticker to make data_quality fail.
    temp_duckdb.insert_company("ZERO", "9", "Zero Metrics", "NMS", "1000",
                               "Technology", "Software", "Application Software")
    temp_duckdb._con.execute(
        """
        INSERT INTO ranking_results
            (analysis_date, ticker, cik, company_name, composite_score,
             primary_source_form, primary_source_accn)
        VALUES ('2026-08-29', 'ZERO', '9', 'Zero Metrics', 5.0, '10-K', 'ACC-1')
        """
    )
    rc2 = _cmd_validate(args)
    assert rc2 != 0, "data_quality fails → return non-zero"


def test_lightweight_mode_skips_freshness_sanity(temp_duckdb):
    """lightweight=True skips R2 (freshness) and R3 (sanity) — only R1 + R4."""
    _insert_clean_fixture(temp_duckdb)
    _insert_filings_for_fixture(temp_duckdb)
    # Inject an implausible value that would be caught in full mode.
    temp_duckdb._con.execute(
        """
        UPDATE fundamental_metrics SET metric_value = -100.0
        WHERE ticker = 'AAA' AND metric_name = 'revenue' AND analysis_date = '2026-08-29'
        """
    )

    full = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10, lightweight=False)
    light = validate_data_quality(temp_duckdb, "2026-08-29", factor_count=10, lightweight=True)

    # Full mode catches the negative revenue; lightweight does not.
    assert full.negative_revenue_count == 1
    assert light.negative_revenue_count == 0
    assert light.lightweight is True
    # Both modes still run R1 (coverage) and R4 (completeness).
    assert light.total_tickers_with_metrics == 3
    assert light.universe_mismatch_count == 0
    assert light.is_valid
