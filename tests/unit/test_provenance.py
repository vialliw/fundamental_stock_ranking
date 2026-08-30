"""P0.4 filing/data provenance unit tests (offline).

All tests use hand-built temp DuckDB databases or in-memory DataFrames — no
network access. They verify that:
- annual metrics carry real filing provenance (source_accn/form/filing_date);
- TTM metrics are marked as composite (source_form=TTM, source_accn=NULL);
- the source_accn matches the exact fact whose value was selected by the
  existing "sort by filed, aggfunc=last" rule (R1);
- amendments (10-K/A filed later) supersede the original 10-K (DEC-011);
- validate_provenance passes on a clean fixture and fails on missing accn;
- TTM rows are NOT counted as missing provenance (DEC-010);
- ranking_results primary_source_* is populated for every ticker;
- the rank CLI fails (non-zero) when provenance is invalid.
"""
from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from stock_fundamental.config.loader import load_app_config, load_ranking_config
from stock_fundamental.fundamentals.metrics import MetricsEngine
from stock_fundamental.fundamentals.normalize import normalize_company_facts, normalize_mapped_facts
from stock_fundamental.ranking.scorer import score_universe, store_ranking
from stock_fundamental.validation.provenance import validate_provenance


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _insert_aapl(db, aapl_companyfacts, xbrl_mapping):
    """Insert the sanitized AAPL fixture into a temp DB."""
    db.insert_company(
        "AAPL", "0000320193", "Apple Inc.", "NMS", "3571",
        "Technology / Hardware", "Electronic Computers",
    )
    db.insert_raw_facts(normalize_company_facts("0000320193", "AAPL", aapl_companyfacts))
    db.insert_normalized_facts(
        normalize_mapped_facts("0000320193", "AAPL", aapl_companyfacts, xbrl_mapping)
    )


def _build_hand_facts() -> pd.DataFrame:
    """Hand-built normalized facts for two filings of the same fy/fp.

    A 10-K filed 2025-01-30 (accn=ORIG) and a 10-K/A filed 2025-03-15
    (accn=AMEND) for FY 2024. The amendment is filed later so it must win
    under the "last by filed" rule. Revenue differs between the two so we can
    assert which fact's value (and accn) was selected.
    """
    rows = []
    # Two fiscal years of facts so MetricsEngine has history.
    for fy in (2023, 2024):
        for metric, val in [("revenue", 100.0 + fy), ("gross_profit", 40.0 + fy),
                            ("operating_income", 20.0 + fy), ("net_income", 15.0 + fy),
                            ("eps_diluted", 1.0 + fy * 0.1), ("total_assets", 500.0 + fy),
                            ("equity", 300.0 + fy), ("cash", 50.0 + fy), ("total_debt", 10.0 + fy),
                            ("operating_cash_flow", 25.0 + fy), ("capital_expenditure", -5.0 - fy),
                            ("diluted_shares", 100.0 + fy), ("current_assets", 200.0 + fy),
                            ("current_liabilities", 100.0 + fy), ("income_tax", 3.0 + fy),
                            ("income_before_tax", 18.0 + fy), ("depreciation_amortization", 2.0 + fy)]:
            if fy == 2024:
                # Original 10-K filed 2025-01-30
                rows.append({
                    "cik": "1", "ticker": "TEST", "metric_name": metric,
                    "concept": "x", "unit": "USD", "value": float(val),
                    "start_date": date(fy, 1, 1), "end_date": date(fy, 12, 31),
                    "instant_date": None, "fy": fy, "fp": "FY", "form": "10-K",
                    "filed": date(2025, 1, 30), "frame": None, "accn": "ORIG-2024",
                })
                # Amended 10-K/A filed 2025-03-15 with a different revenue value
                # so we can detect which fact won. Only revenue differs; the
                # rest share the same value (amendment restates revenue).
                amend_val = float(val + 1000.0) if metric == "revenue" else float(val)
                rows.append({
                    "cik": "1", "ticker": "TEST", "metric_name": metric,
                    "concept": "x", "unit": "USD", "value": amend_val,
                    "start_date": date(fy, 1, 1), "end_date": date(fy, 12, 31),
                    "instant_date": None, "fy": fy, "fp": "FY", "form": "10-K/A",
                    "filed": date(2025, 3, 15), "frame": None, "accn": "AMEND-2024",
                })
            else:
                rows.append({
                    "cik": "1", "ticker": "TEST", "metric_name": metric,
                    "concept": "x", "unit": "USD", "value": float(val),
                    "start_date": date(fy, 1, 1), "end_date": date(fy, 12, 31),
                    "instant_date": None, "fy": fy, "fp": "FY", "form": "10-K",
                    "filed": date(2024, 1, 30), "frame": None, "accn": f"ORIG-{fy}",
                })
    return pd.DataFrame(rows)


def _insert_hand_facts(db, facts: pd.DataFrame) -> None:
    """Insert a hand-built facts DataFrame into normalized_facts."""
    rows = facts.to_dict("records")
    db.insert_normalized_facts(rows)


def _insert_filings_for_hand(db) -> None:
    """Insert filings rows matching the hand-built facts (for amendment join)."""
    db._con.execute(
        """
        INSERT INTO filings (cik, accession_number, form, filing_date, report_date, is_amendment) VALUES
        ('1', 'ORIG-2024', '10-K', '2025-01-30', '2024-12-31', FALSE),
        ('1', 'AMEND-2024', '10-K/A', '2025-03-15', '2024-12-31', TRUE),
        ('1', 'ORIG-2023', '10-K', '2024-01-30', '2023-12-31', FALSE)
        """
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_annual_metric_has_source_accn(aapl_companyfacts, xbrl_mapping, temp_duckdb):
    """A 10-K-sourced metric has non-null source_accn, source_form='10-K', and
    a set source_filing_date."""
    _insert_aapl(temp_duckdb, aapl_companyfacts, xbrl_mapping)
    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    engine.store(metrics, analysis_date=date(2026, 8, 22))

    df = temp_duckdb.query_df(
        "SELECT * FROM fundamental_metrics WHERE analysis_date = ? AND metric_name = 'revenue'",
        [date(2026, 8, 22)],
    )
    assert not df.empty
    row = df.iloc[0]
    assert pd.notna(row["source_accn"]), "revenue must have a non-null source_accn"
    assert row["source_form"] == "10-K"
    assert pd.notna(row["source_filing_date"])
    assert row["period_type"] == "annual"


def test_ttm_metric_has_no_accn_but_marked_ttm(aapl_companyfacts, xbrl_mapping, temp_duckdb):
    """A TTM metric has source_accn=NULL, source_form='TTM', period_type='ttm'."""
    _insert_aapl(temp_duckdb, aapl_companyfacts, xbrl_mapping)
    app = load_app_config()
    # Use an analysis date far enough after the latest 10-K filing to trigger TTM.
    # The AAPL fixture's latest 10-K is filed 2025-10-31; analysis_date 2026-08-22
    # is ~10 months later (> 6 months), so TTM should be used for revenue etc.
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    engine.store(metrics, analysis_date=date(2026, 8, 22))

    df = temp_duckdb.query_df(
        "SELECT * FROM fundamental_metrics WHERE analysis_date = ? AND period_type = 'ttm'",
        [date(2026, 8, 22)],
    )
    # If TTM was triggered, every TTM row must have the composite markers.
    if not df.empty:
        assert df["source_accn"].isna().all(), "TTM metrics must have NULL source_accn"
        assert (df["source_form"] == "TTM").all(), "TTM metrics must have source_form=TTM"
        assert (df["period_type"] == "ttm").all()
    else:
        # TTM not triggered for this fixture/date — verify the TTM source marker
        # directly via build_ttm instead.
        from stock_fundamental.fundamentals.periods import build_ttm
        facts = engine.facts
        ttm = build_ttm(facts, "0000320193", "revenue", date(2026, 8, 22))
        if ttm is not None:
            assert ttm["source_accn"] is None
            assert ttm["source_form"] == "TTM"
            assert ttm["period_type"] == "ttm"


def test_pivot_source_matches_value(temp_duckdb):
    """The source_accn for a metric is exactly the accn of the fact whose value
    was selected by the existing 'sort by filed, aggfunc=last' rule (R1).

    Hand-computed: two filings for FY 2024 — an original 10-K (accn=ORIG-2024,
    filed 2025-01-30, revenue=1024) and an amendment 10-K/A (accn=AMEND-2024,
    filed 2025-03-15, revenue=2024). The amendment is filed later, so it wins.
    The stored revenue value must be 2024 AND source_accn must be AMEND-2024.
    """
    facts = _build_hand_facts()
    _insert_hand_facts(temp_duckdb, facts)
    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    engine.store(metrics, analysis_date=date(2026, 8, 22))

    df = temp_duckdb.query_df(
        "SELECT * FROM fundamental_metrics WHERE analysis_date = ? AND metric_name = 'revenue'",
        [date(2026, 8, 22)],
    )
    assert not df.empty
    row = df.iloc[0]
    # The amendment's revenue value must be the selected value. The hand fixture
    # sets FY2024 base revenue = 100 + 2024 = 2124, and the amendment adds 1000
    # → 3124. The original 10-K value is 2124. The amendment (filed later) wins.
    assert row["metric_value"] == pytest.approx(3124.0), (
        f"expected amendment revenue 3124.0, got {row['metric_value']}"
    )
    # The source_accn must be the amendment's accn — the SAME fact whose value
    # was selected, not the original's accn.
    assert row["source_accn"] == "AMEND-2024", (
        f"expected source_accn AMEND-2024, got {row['source_accn']}"
    )
    assert row["source_form"] == "10-K/A"
    assert str(row["source_filing_date"])[:10] == "2025-03-15"


def test_amendment_supersedes_original(temp_duckdb):
    """A 10-K/A filed later than the 10-K is the source; validate_provenance
    counts it as amendment-sourced (DEC-011)."""
    facts = _build_hand_facts()
    _insert_hand_facts(temp_duckdb, facts)
    _insert_filings_for_hand(temp_duckdb)
    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    engine.store(metrics, analysis_date=date(2026, 8, 22))

    # Score and store ranking so primary_source_* is populated.
    cfg = load_ranking_config()
    results = score_universe(metrics, cfg, date(2026, 8, 22))
    store_ranking(temp_duckdb, results, date(2026, 8, 22))

    report = validate_provenance(temp_duckdb, date(2026, 8, 22))
    # The amendment-sourced count must be > 0 (revenue and all other FY2024
    # metrics come from AMEND-2024 which is flagged is_amendment=TRUE).
    assert report.amendment_sourced_count > 0, "expected amendment-sourced metrics"
    # The report must still pass (amendments are auditable, not rejected).
    assert report.is_valid, "amendments must not cause validation failure"

    # Verify the revenue source joins to the amendment filing row.
    df = temp_duckdb.query_df(
        """
        SELECT fm.source_accn, f.form, f.filing_date, f.is_amendment
        FROM fundamental_metrics fm
        JOIN filings f ON fm.source_accn = f.accession_number
        WHERE fm.analysis_date = ? AND fm.metric_name = 'revenue'
        """,
        [date(2026, 8, 22)],
    )
    assert not df.empty
    assert df.iloc[0]["source_accn"] == "AMEND-2024"
    assert df.iloc[0]["is_amendment"] == True  # noqa: E712


def test_validate_provenance_pass(temp_duckdb):
    """A clean fixture with full provenance → is_valid == True."""
    facts = _build_hand_facts()
    _insert_hand_facts(temp_duckdb, facts)
    _insert_filings_for_hand(temp_duckdb)
    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    engine.store(metrics, analysis_date=date(2026, 8, 22))
    cfg = load_ranking_config()
    results = score_universe(metrics, cfg, date(2026, 8, 22))
    store_ranking(temp_duckdb, results, date(2026, 8, 22))

    report = validate_provenance(temp_duckdb, date(2026, 8, 22))
    assert report.is_valid, f"expected valid, got: {report.to_text()}"
    assert report.missing_source_form == 0
    assert report.missing_source_accn_non_ttm == 0
    assert report.missing_source_filing_date == 0
    assert report.missing_period_end == 0
    assert report.missing_period_type == 0
    assert report.tickers_missing_primary_source == 0


def test_validate_provenance_fails_on_missing_accn(temp_duckdb):
    """Inject a non-TTM metric with NULL source_accn → is_valid == False,
    missing_source_accn_non_ttm == 1."""
    facts = _build_hand_facts()
    _insert_hand_facts(temp_duckdb, facts)
    _insert_filings_for_hand(temp_duckdb)
    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    engine.store(metrics, analysis_date=date(2026, 8, 22))
    cfg = load_ranking_config()
    results = score_universe(metrics, cfg, date(2026, 8, 22))
    store_ranking(temp_duckdb, results, date(2026, 8, 22))

    # Inject a bad row: non-TTM metric with NULL source_accn.
    temp_duckdb._con.execute(
        """
        INSERT INTO fundamental_metrics
            (cik, ticker, analysis_date, available_date, period_end, period_type,
             metric_name, metric_value, source_accn, source_form, source_filing_date)
        VALUES ('1', 'TEST', '2026-08-22', '2025-03-15', '2024-12-31', 'annual',
                'bad_metric', 42.0, NULL, '10-K', '2025-03-15')
        """
    )

    report = validate_provenance(temp_duckdb, date(2026, 8, 22))
    assert not report.is_valid
    assert report.missing_source_accn_non_ttm == 1


def test_validate_provenance_ttm_not_counted_as_missing(temp_duckdb):
    """TTM rows with NULL accn do NOT trip the gate (DEC-010)."""
    facts = _build_hand_facts()
    _insert_hand_facts(temp_duckdb, facts)
    _insert_filings_for_hand(temp_duckdb)
    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    engine.store(metrics, analysis_date=date(2026, 8, 22))
    cfg = load_ranking_config()
    results = score_universe(metrics, cfg, date(2026, 8, 22))
    store_ranking(temp_duckdb, results, date(2026, 8, 22))

    # Inject a TTM row with NULL accn — this must NOT count as missing.
    temp_duckdb._con.execute(
        """
        INSERT INTO fundamental_metrics
            (cik, ticker, analysis_date, available_date, period_end, period_type,
             metric_name, metric_value, source_accn, source_form, source_filing_date)
        VALUES ('1', 'TEST', '2026-08-22', '2025-09-30', '2025-09-30', 'ttm',
                'ttm_metric', 99.0, NULL, 'TTM', '2025-09-30')
        """
    )

    report = validate_provenance(temp_duckdb, date(2026, 8, 22))
    assert report.ttm_count >= 1
    # The TTM row's NULL accn must not trip the non-TTM gate.
    assert report.missing_source_accn_non_ttm == 0
    assert report.is_valid, "TTM NULL accn must not cause failure"


def test_primary_source_populated_for_every_ticker(temp_duckdb):
    """ranking_results primary_source_* non-null for all tickers (R4)."""
    facts = _build_hand_facts()
    _insert_hand_facts(temp_duckdb, facts)
    _insert_filings_for_hand(temp_duckdb)
    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    cfg = load_ranking_config()
    results = score_universe(metrics, cfg, date(2026, 8, 22))
    store_ranking(temp_duckdb, results, date(2026, 8, 22))

    report = validate_provenance(temp_duckdb, date(2026, 8, 22))
    assert report.total_ranking_rows > 0
    assert report.tickers_missing_primary_source == 0
    assert report.tickers_with_primary_source == report.total_ranking_rows

    # Direct check: every ranking row has a non-null primary_source_form.
    rr = temp_duckdb.query_df(
        "SELECT ticker, primary_source_form, primary_source_accn FROM ranking_results WHERE analysis_date = ?",
        [date(2026, 8, 22)],
    )
    assert rr["primary_source_form"].notna().all()


def test_rank_fails_when_provenance_invalid(temp_duckdb, monkeypatch):
    """The rank CLI returns non-zero when validate_provenance is invalid."""
    facts = _build_hand_facts()
    _insert_hand_facts(temp_duckdb, facts)
    _insert_filings_for_hand(temp_duckdb)
    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    engine.store(metrics, analysis_date=date(2026, 8, 22))
    cfg = load_ranking_config()
    results = score_universe(metrics, cfg, date(2026, 8, 22))
    store_ranking(temp_duckdb, results, date(2026, 8, 22))

    # Corrupt provenance: null out source_accn on one non-TTM row.
    temp_duckdb._con.execute(
        """
        UPDATE fundamental_metrics
        SET source_accn = NULL
        WHERE cik = '1' AND ticker = 'TEST' AND analysis_date = '2026-08-22'
          AND metric_name = 'revenue'
        """
    )

    from stock_fundamental.cli import _cmd_rank
    import argparse

    args = argparse.Namespace(date="2026-08-22")
    # Monkeypatch the DB path so the CLI opens our temp DB.
    monkeypatch.setattr(
        "stock_fundamental.config.loader.load_app_config",
        lambda: app,
    )
    monkeypatch.setattr(
        "stock_fundamental.cli.DuckDBManager",
        lambda path: temp_duckdb,
    )
    rc = _cmd_rank(args)
    assert rc != 0, "rank must return non-zero when provenance is invalid"
