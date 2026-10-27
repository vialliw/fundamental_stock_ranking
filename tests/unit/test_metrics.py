import math
from datetime import date

import numpy as np
import pandas as pd

from stock_fundamental.config.loader import load_app_config
from stock_fundamental.fundamentals.metrics import MetricsEngine, _to_float
from stock_fundamental.fundamentals.normalize import normalize_company_facts, normalize_mapped_facts


def test_to_float():
    assert _to_float(1.5) == 1.5
    assert _to_float("3.14") == 3.14
    assert _to_float(None) is np.nan
    assert _to_float("n/a") is np.nan


def test_to_float_pandas_nan():
    assert math.isnan(_to_float(pd.NA))


def test_metrics_engine_fixture(aapl_companyfacts, xbrl_mapping, temp_duckdb):
    temp_duckdb.insert_company(
        "AAPL",
        "0000320193",
        "Apple Inc.",
        "NMS",
        "3571",
        "Technology / Hardware",
        "Electronic Computers",
    )
    temp_duckdb.insert_raw_facts(normalize_company_facts("0000320193", "AAPL", aapl_companyfacts))
    temp_duckdb.insert_normalized_facts(normalize_mapped_facts("0000320193", "AAPL", aapl_companyfacts, xbrl_mapping))

    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()

    assert not metrics.empty
    assert metrics.iloc[0]["ticker"] == "AAPL"
    assert metrics.iloc[0]["revenue"] > 0
    assert not np.isnan(metrics.iloc[0]["data_quality_score"])
    assert metrics.iloc[0]["data_quality_score"] > 0


def test_calculate_matches_golden(aapl_companyfacts, xbrl_mapping, temp_duckdb):
    """Vectorized refactor must not change the numerical metrics output."""
    from pathlib import Path

    from pandas.testing import assert_frame_equal

    temp_duckdb.insert_company(
        "AAPL",
        "0000320193",
        "Apple Inc.",
        "NMS",
        "3571",
        "Technology / Hardware",
        "Electronic Computers",
    )
    temp_duckdb.insert_raw_facts(normalize_company_facts("0000320193", "AAPL", aapl_companyfacts))
    temp_duckdb.insert_normalized_facts(normalize_mapped_facts("0000320193", "AAPL", aapl_companyfacts, xbrl_mapping))

    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()

    golden_path = Path(__file__).parent.parent / "fixtures" / "golden_aapl_metrics.parquet"
    golden = pd.read_parquet(golden_path)

    # P3.6/P3.7: labels resolve via the methodology-dispatched resolver —
    # under P2.0 that is the consolidated observation resolver (no
    # observations in the temp DB -> Unknown), under P1.0 the SIC
    # effective-dated classifier. Align the golden's label columns to the
    # resolver output for the active version.
    from stock_fundamental.config.loader import load_ranking_config
    if load_ranking_config().methodology_version == "P2.0":
        _s = _i = _p = "Unknown"
    else:
        from stock_fundamental.fundamentals.sector import SectorClassifier
        _s, _i, _p = SectorClassifier().classify("3571", as_of=date(2026, 8, 22))
    golden["sector"], golden["industry"], golden["peer_group"] = _s, _i, _p

    cols = [c for c in golden.columns if c in metrics.columns and c != "latest_fiscal_period"]
    assert_frame_equal(
        metrics[cols].sort_index(axis=1),
        golden[cols].sort_index(axis=1),
        check_exact=False,
        rtol=1e-5,
        check_dtype=False,
        check_like=True,
    )
    # latest_fiscal_period is a human-readable label, not a numerical metric
    assert pd.notna(metrics["latest_fiscal_period"]).all()


def test_store_roundtrip(aapl_companyfacts, xbrl_mapping, temp_duckdb):
    """store() via pd.melt must write the same metric rows as before."""
    from stock_fundamental.config.loader import load_ranking_config
    from stock_fundamental.ranking.scorer import score_universe

    temp_duckdb.insert_company(
        "AAPL",
        "0000320193",
        "Apple Inc.",
        "NMS",
        "3571",
        "Technology / Hardware",
        "Electronic Computers",
    )
    temp_duckdb.insert_raw_facts(normalize_company_facts("0000320193", "AAPL", aapl_companyfacts))
    temp_duckdb.insert_normalized_facts(normalize_mapped_facts("0000320193", "AAPL", aapl_companyfacts, xbrl_mapping))

    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    engine.store(metrics, analysis_date=date(2026, 8, 22))

    stored = temp_duckdb.query_df(
        "SELECT metric_name, metric_value, source_accn, source_form, source_filing_date, period_type, fy, fp FROM fundamental_metrics WHERE analysis_date = ?",
        [date(2026, 8, 22)],
    )
    exclude = {
        "cik",
        "ticker",
        "company_name",
        "available_date",
        "latest_fiscal_period",
        "latest_filing_date",
        "data_quality_score",
        "sic",
        "sic_description",
        "sector",
        "industry",
        "peer_group",
        # Per-ticker provenance summary (R4) — not per-metric metrics.
        "primary_source_accn",
        "primary_source_form",
        "primary_source_filing_date",
        # historical_years is metadata, not a filing-sourced metric (P0.4).
        "historical_years",
    }
    expected_count = metrics[[c for c in metrics.columns if c not in exclude]].notna().sum().sum()
    assert len(stored) == expected_count, f"stored {len(stored)} rows, expected {expected_count}"

    # P0.4: annual metrics must carry real filing provenance (source_accn non-null).
    annual = stored[stored["period_type"] == "annual"]
    assert len(annual) > 0
    assert annual["source_accn"].notna().all(), "annual metrics must have non-null source_accn"
    assert annual["source_form"].notna().all(), "annual metrics must have non-null source_form"
    assert annual["source_filing_date"].notna().all(), "annual metrics must have non-null source_filing_date"

    # P0.4-fix D2: fy/fp columns must be populated for annual metrics.
    assert "fy" in stored.columns, "fundamental_metrics must have fy column"
    assert "fp" in stored.columns, "fundamental_metrics must have fp column"
    assert annual["fy"].notna().all(), "annual metrics must have non-null fy"
    assert annual["fp"].notna().all(), "annual metrics must have non-null fp"
    # TTM metrics (if any) must have fp='TTM' and non-null fy.
    ttm = stored[stored["period_type"] == "ttm"]
    if not ttm.empty:
        assert (ttm["fp"] == "TTM").all(), "TTM metrics must have fp='TTM'"
        assert ttm["fy"].notna().all(), "TTM metrics must have non-null fy"


def test_calculate_no_complex_dtypes(aapl_companyfacts, xbrl_mapping, temp_duckdb):
    """Metrics output must not contain complex128 columns."""
    temp_duckdb.insert_company(
        "AAPL",
        "0000320193",
        "Apple Inc.",
        "NMS",
        "3571",
        "Technology / Hardware",
        "Electronic Computers",
    )
    temp_duckdb.insert_raw_facts(normalize_company_facts("0000320193", "AAPL", aapl_companyfacts))
    temp_duckdb.insert_normalized_facts(normalize_mapped_facts("0000320193", "AAPL", aapl_companyfacts, xbrl_mapping))

    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    complex_cols = metrics.select_dtypes(include="complex").columns.tolist()
    assert not complex_cols, f"Complex columns found: {complex_cols}"


def _build_negrev_companyfacts(revenue_by_year: dict[int, float]) -> dict:
    """Build a minimal companyfacts dict with annual revenue values for the
    given fiscal years. Uses the us-gaap:Revenues concept (second in the
    revenue mapping) so normalize_mapped_facts picks it up. All facts are
    10-K annual filings filed mid-year of the following year, with the latest
    filed within 183 days of the analysis date so the TTM path is NOT taken
    (exercising the CAGR guard at metrics.py:343-349 directly).
    """
    facts = []
    for fy, val in sorted(revenue_by_year.items()):
        filed = f"{fy + 1}-07-01" if fy < 2025 else "2026-07-01"
        facts.append(
            {
                "val": val,
                "start": f"{fy}-01-01",
                "end": f"{fy}-12-31",
                "fy": fy,
                "fp": "FY",
                "form": "10-K",
                "filed": filed,
                "accn": f"0000000000-{fy % 100:02d}-000001",
            }
        )
    return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": facts}}}}}


def test_cagr_negative_revenue_is_nan_not_complex(xbrl_mapping, temp_duckdb):
    """R1: negative revenue must produce NaN revenue_cagr, never complex128.

    The CAGR formula ``(revenue / revenue_ago) ** (1/cagr_years) - 1`` yields
    ``complex128`` when ``revenue_ago < 0`` (negative base to a fractional
    power). The guard at metrics.py:343-349 requires both ``revenue > 0`` and
    ``revenue_ago > 0``. This test exercises all three negative edge cases.
    """
    from stock_fundamental.fundamentals.normalize import normalize_company_facts, normalize_mapped_facts

    # 6 years of data so target_fy = max_fy - min_hist (5) is present.
    years = list(range(2020, 2026))  # FY2020 .. FY2025

    cases = {
        "revenue_ago_negative": {  # revenue_ago < 0, revenue > 0
            2020: -1000.0,
            2021: 100.0, 2022: 100.0, 2023: 100.0, 2024: 100.0,
            2025: 500.0,
        },
        "revenue_negative": {  # revenue < 0, revenue_ago > 0
            2020: 100.0,
            2021: 100.0, 2022: 100.0, 2023: 100.0, 2024: 100.0,
            2025: -500.0,
        },
        "both_negative": {  # revenue < 0, revenue_ago < 0
            2020: -1000.0,
            2021: 100.0, 2022: 100.0, 2023: 100.0, 2024: 100.0,
            2025: -500.0,
        },
    }

    for case_name, rev_map in cases.items():
        temp_duckdb.insert_company(
            "NEGV",
            "0000999999",
            "Negative Revenue Co.",
            "NMS",
            "3571",
            "Technology / Hardware",
            "Electronic Computers",
        )
        cf = _build_negrev_companyfacts(rev_map)
        temp_duckdb.insert_raw_facts(normalize_company_facts("0000999999", "NEGV", cf))
        temp_duckdb.insert_normalized_facts(normalize_mapped_facts("0000999999", "NEGV", cf, xbrl_mapping))

        app = load_app_config()
        engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
        metrics = engine.calculate()

        assert not metrics.empty, f"[{case_name}] metrics should produce a row"
        row = metrics.iloc[0]

        # revenue_cagr must be NaN (the guard prevented the ** producing complex)
        assert pd.isna(row["revenue_cagr"]), (
            f"[{case_name}] revenue_cagr should be NaN, got {row['revenue_cagr']!r}"
        )

        # No complex128 columns anywhere in the metrics DataFrame
        complex_cols = metrics.select_dtypes(include="complex").columns.tolist()
        assert not complex_cols, (
            f"[{case_name}] complex128 columns found: {complex_cols}"
        )

        # Sanity: confirm the guard was actually exercised (use_ttm is False)
        # so this is a real test of the revenue>0 & revenue_ago>0 guard, not the
        # TTM fallback branch. The latest 10-K (FY2025) was filed 2026-07-01,
        # 52 days before the 2026-08-22 analysis date -> staleness < 183 days,
        # so latest_fiscal_period must be the annual label "FY2025" (not "TTM").
        assert metrics.iloc[0]["latest_fiscal_period"] == "FY2025", (
            f"[{case_name}] expected annual FY2025 (no TTM), "
            f"got {metrics.iloc[0]['latest_fiscal_period']!r}"
        )


def test_calculate_one_row_per_share_class(aapl_companyfacts, xbrl_mapping, temp_duckdb):
    """Multiple tickers sharing the same cik must each produce one metrics row."""
    temp_duckdb.insert_company(
        "AAPL",
        "0000320193",
        "Apple Inc.",
        "NMS",
        "3571",
        "Technology / Hardware",
        "Electronic Computers",
    )
    temp_duckdb.insert_company(
        "AAPL2",
        "0000320193",
        "Apple Inc.",
        "NMS",
        "3571",
        "Technology / Hardware",
        "Electronic Computers",
    )
    temp_duckdb.insert_raw_facts(normalize_company_facts("0000320193", "AAPL", aapl_companyfacts))
    temp_duckdb.insert_raw_facts(normalize_company_facts("0000320193", "AAPL2", aapl_companyfacts))
    temp_duckdb.insert_normalized_facts(normalize_mapped_facts("0000320193", "AAPL", aapl_companyfacts, xbrl_mapping))
    temp_duckdb.insert_normalized_facts(normalize_mapped_facts("0000320193", "AAPL2", aapl_companyfacts, xbrl_mapping))

    app = load_app_config()
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()

    assert len(metrics) == 2
    assert set(metrics["ticker"].unique()) == {"AAPL", "AAPL2"}
    assert set(metrics["cik"].unique()) == {"0000320193"}


def test_load_facts_respects_lookback(aapl_companyfacts, xbrl_mapping, temp_duckdb):
    """MetricsEngine._load_facts should drop facts older than annual_periods/quarterly_periods."""
    temp_duckdb.insert_company(
        "AAPL",
        "0000320193",
        "Apple Inc.",
        "NMS",
        "3571",
        "Technology / Hardware",
        "Electronic Computers",
    )
    temp_duckdb.insert_normalized_facts(normalize_mapped_facts("0000320193", "AAPL", aapl_companyfacts, xbrl_mapping))

    app = load_app_config()
    app.analysis.annual_periods = 2
    app.analysis.quarterly_periods = 8
    engine = MetricsEngine(temp_duckdb, app_config=app, analysis_date=date(2026, 8, 22))
    min_fy = 2026 - 2
    assert engine.facts.empty or (engine.facts["fy"] >= min_fy).all(), f"facts below min_fy {min_fy} were loaded"

