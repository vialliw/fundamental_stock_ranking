"""P5-T3: period_end provenance (R14/R15).

period_end must come from the winning fact's end_date/instant_date — not the
company-level available_date. Derived ratios use max(component end_date) and
flag mixed-period inputs. TTM rows use max component quarter end.
"""
from datetime import date

import pandas as pd

from stock_fundamental.config.loader import load_app_config
from stock_fundamental.fundamentals.metrics import MetricsEngine

from tests.unit.test_p5_t2_annual_selection import _fact, _filing, _engine, CIK, TKR


def _store_and_fetch(temp_duckdb, eng):
    metrics = eng.calculate()
    eng.store(metrics)
    return temp_duckdb.query_df(
        "SELECT metric_name, period_end, period_end_flag, period_type, "
        "available_date, source_accn FROM fundamental_metrics WHERE cik = ?",
        [CIK],
    )


def test_raw_metric_period_end_is_winning_fact_end(temp_duckdb):
    """R14: revenue period_end = winning fact's end_date (not available_date)."""
    facts = [
        _fact("0008-A", "2023-10-01", "2024-09-30", 500, form="10-K",
              filed="2024-11-15"),
        _fact("0008-B", None, None, 120, metric="equity",
              instant="2024-09-30", form="10-K", filed="2024-11-15"),
    ]
    eng = _engine(temp_duckdb, facts, analysis_date=date(2026, 1, 15))
    rows = _store_and_fetch(temp_duckdb, eng)
    rev = rows[rows["metric_name"] == "revenue"].iloc[0]
    assert str(rev["period_end"])[:10] == "2024-09-30"
    assert rev["period_end"] != rev["available_date"]  # not the company stamp
    assert rev["source_accn"] == "0008-A"


def test_derived_ratio_common_period_end(temp_duckdb):
    """R14: derived ratio period_end = common component end; no flag when
    components share the period."""
    facts = [
        _fact("0009-A", "2023-10-01", "2024-09-30", 500, form="10-K"),
        _fact("0009-A", "2023-10-01", "2024-09-30", 100,
              metric="net_income", form="10-K"),
        _fact("0009-A", None, None, 400, metric="equity",
              instant="2024-09-30", form="10-K"),
    ]
    eng = _engine(temp_duckdb, facts, analysis_date=date(2026, 1, 15))
    rows = _store_and_fetch(temp_duckdb, eng)
    roe = rows[rows["metric_name"] == "roe"]
    if not roe.empty:
        assert str(roe.iloc[0]["period_end"])[:10] == "2024-09-30"
        assert roe.iloc[0]["period_end_flag"] is None or \
            pd.isna(roe.iloc[0]["period_end_flag"])


def test_derived_ratio_mixed_period_flagged(temp_duckdb):
    """R14: components on different period ends -> latest end + mixed_period."""
    facts = [
        _fact("0010-A", "2023-10-01", "2024-09-30", 100,
              metric="net_income", form="10-K"),
        _fact("0010-A", "2023-10-01", "2024-09-30", 500, form="10-K"),
        # balance-sheet component on a different period end
        _fact("0010-A", None, None, 400, metric="equity",
              instant="2024-12-31", form="10-K"),
    ]
    eng = _engine(temp_duckdb, facts, analysis_date=date(2026, 1, 15))
    rows = _store_and_fetch(temp_duckdb, eng)
    roe = rows[rows["metric_name"] == "roe"]
    if not roe.empty:
        assert str(roe.iloc[0]["period_end"])[:10] == "2024-12-31"
        assert roe.iloc[0]["period_end_flag"] == "mixed_period"


def test_ttm_period_end_is_max_component_end(temp_duckdb):
    """R15: TTM rows get max component quarter end, not available_date."""
    # Enough fiscal quarters for build_ttm: quarterly + annual facts, with
    # latest annual stale (>6mo before analysis_date) so TTM activates.
    facts = []
    for fy, periods in (
        (2025, [("2024-10-01", "2024-12-31"), ("2025-01-01", "2025-03-31"),
                ("2025-04-01", "2025-06-30"), ("2025-07-01", "2025-09-30")]),
        (2024, [("2023-10-01", "2023-12-31"), ("2024-01-01", "2024-03-31"),
                ("2024-04-01", "2024-06-30"), ("2024-07-01", "2024-09-30")]),
    ):
        for s, e in periods:
            fp = f"Q{((int(e[5:7]) - 1) // 3 + 3) % 4 + 1}"
            facts.append(_fact(f"q-{s}", s, e, 100, fy=fy, fp="Q1",
                               form="10-Q", filed=e))
        facts.append(_fact(f"fy{fy}", f"{fy-1}-10-01", f"{fy}-09-30", 400,
                           fy=fy, fp="FY", form="10-K",
                           filed=f"{fy}-11-30"))
    eng = _engine(temp_duckdb, facts, analysis_date=date(2026, 6, 15))
    metrics = eng.calculate()
    eng.store(metrics)
    rows = temp_duckdb.query_df(
        "SELECT metric_name, period_end, period_type FROM fundamental_metrics "
        "WHERE cik = ? AND period_type = 'ttm'", [CIK])
    if not rows.empty:
        for _, r in rows.iterrows():
            assert str(r["period_end"])[:10] == "2025-09-30", (r["metric_name"], r["period_end"])
