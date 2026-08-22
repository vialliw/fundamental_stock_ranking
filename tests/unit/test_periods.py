from datetime import date

import pandas as pd

from stock_fundamental.fundamentals.periods import build_ttm, classify_period, derive_quarter


def test_classify_period():
    assert classify_period("10-K", "FY", None, None) == "annual"
    assert classify_period("10-Q", "Q1", "2024-01-01", "2024-03-30") == "quarterly"
    assert classify_period("10-Q", "Q2", "2024-01-01", "2024-06-30") == "ytd_q2"
    assert classify_period("10-Q", "Q3", "2024-01-01", "2024-09-30") == "ytd_q3"


def test_derive_quarter():
    assert derive_quarter(10.0, None) == 10.0
    assert derive_quarter(15.0, 10.0) == 5.0


def test_build_ttm():
    base = date(2024, 1, 1)
    facts = pd.DataFrame(
        [
            # FY 2024
            {"cik": "1", "ticker": "A", "metric_name": "revenue", "fy": 2024, "fp": "Q1", "form": "10-Q", "start_date": base, "end_date": date(2024, 3, 31), "filed": date(2024, 4, 30), "value": 10.0},
            {"cik": "1", "ticker": "A", "metric_name": "revenue", "fy": 2024, "fp": "Q2", "form": "10-Q", "start_date": base, "end_date": date(2024, 6, 30), "filed": date(2024, 7, 30), "value": 25.0},
            {"cik": "1", "ticker": "A", "metric_name": "revenue", "fy": 2024, "fp": "Q3", "form": "10-Q", "start_date": base, "end_date": date(2024, 9, 30), "filed": date(2024, 10, 30), "value": 40.0},
            {"cik": "1", "ticker": "A", "metric_name": "revenue", "fy": 2024, "fp": "FY", "form": "10-K", "start_date": base, "end_date": date(2024, 12, 31), "filed": date(2025, 1, 30), "value": 60.0},
            # FY 2025
            {"cik": "1", "ticker": "A", "metric_name": "revenue", "fy": 2025, "fp": "Q1", "form": "10-Q", "start_date": base, "end_date": date(2025, 3, 31), "filed": date(2025, 4, 30), "value": 12.0},
            {"cik": "1", "ticker": "A", "metric_name": "revenue", "fy": 2025, "fp": "Q2", "form": "10-Q", "start_date": base, "end_date": date(2025, 6, 30), "filed": date(2025, 7, 30), "value": 30.0},
            {"cik": "1", "ticker": "A", "metric_name": "revenue", "fy": 2025, "fp": "Q3", "form": "10-Q", "start_date": base, "end_date": date(2025, 9, 30), "filed": date(2025, 10, 30), "value": 50.0},
            {"cik": "1", "ticker": "A", "metric_name": "revenue", "fy": 2025, "fp": "FY", "form": "10-K", "start_date": base, "end_date": date(2025, 12, 31), "filed": date(2026, 1, 30), "value": 75.0},
        ]
    )
    # As of 2025-11-15, the FY 2025 10-K is not yet filed, so the TTM
    # uses Q4 2024 + Q1/Q2/Q3 2025.
    ttm = build_ttm(facts, "1", "revenue", date(2025, 11, 15))
    assert ttm is not None
    # Q4 2024 = 60 - 40 = 20
    # Q2 2025 = 30 - 12 = 18
    # Q3 2025 = 50 - 30 = 20
    assert ttm["value"] == 70.0
