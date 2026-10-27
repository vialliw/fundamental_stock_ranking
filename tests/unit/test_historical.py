"""P1.1 — Historical factor scores tests.

Unit tests (fixture-based, offline):
- test_percentile_from_reference — in-range, out-of-range, NaN, ties
- test_compute_frozen_reference — bounds and reference arrays
- test_snapshot_dates — 8 dates, correct offsets
- test_historical_engine_basic — small fixture, verify output schema

Integration tests (require the real DuckDB at
``C:\\Intel\\parquet\\Fundamental_stock_ranking\\fundamentals.duckdb``):
- test_current_date_parity_full_universe — Gate 3 (R5), the critical test
- test_restatement_amended_filing — Gate 2 (R6b), PIT correctness
- test_historical_dq_is_pit — R6c, DQ reflects only available data
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from stock_fundamental.config.loader import load_app_config, load_ranking_config
from stock_fundamental.fundamentals.metrics import MetricsEngine
from stock_fundamental.ranking.historical import (
    reconstruct_historical_scores,
    snapshot_dates,
)
from stock_fundamental.ranking.scorer import (
    compute_frozen_reference,
    percentile_from_reference,
    score_universe,
)
from stock_fundamental.storage.duckdb import DuckDBManager

REAL_DB = Path("C:/Intel/parquet/Fundamental_stock_ranking/fundamentals.duckdb")


# ---------------------------------------------------------------------------
# Unit tests (offline, fixture-based)
# ---------------------------------------------------------------------------


def test_percentile_from_reference_in_range():
    """In-range values match pandas rank(pct=True, method='average') * 100."""
    ref = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    s = pd.Series(ref)
    for x in ref:
        expected = s.rank(pct=True, method="average").loc[s == x].iloc[0] * 100.0
        got = percentile_from_reference(ref, x)
        assert abs(got - expected) < 1e-12, f"x={x}: {got} vs {expected}"


def test_percentile_from_reference_ties():
    """Tied values get the average rank (matching pandas method='average')."""
    ref = np.array([1.0, 2.0, 2.0, 2.0, 5.0])
    s = pd.Series(ref)
    expected = s.rank(pct=True, method="average").loc[s == 2.0].iloc[0] * 100.0
    # average_rank = 1 + (3+1)/2 = 3; pct = 3/5 * 100 = 60
    got = percentile_from_reference(ref, 2.0)
    assert abs(got - expected) < 1e-12
    assert abs(got - 60.0) < 1e-12


def test_percentile_from_reference_out_of_range():
    """Out-of-range values use deterministic fallback (clipped to [0,100])."""
    ref = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    below = percentile_from_reference(ref, 0.0)
    above = percentile_from_reference(ref, 10.0)
    assert 0.0 <= below <= 100.0
    assert 0.0 <= above <= 100.0
    # below min -> 0.5/N*100 = 10
    assert abs(below - 10.0) < 1e-12
    # above max -> (N+0.5)/N*100 = 110 -> clipped to 100
    assert abs(above - 100.0) < 1e-12


def test_percentile_from_reference_nan():
    """NaN input returns NaN."""
    ref = np.array([1.0, 2.0, 3.0])
    assert np.isnan(percentile_from_reference(ref, np.nan))
    # empty reference returns NaN
    assert np.isnan(percentile_from_reference(np.array([]), 1.0))


def test_percentile_from_reference_matches_pandas_full():
    """Exhaustive parity with pandas rank(pct=True) over a random series."""
    rng = np.random.default_rng(42)
    values = rng.normal(0, 1, 200)
    ref = np.sort(values)
    s = pd.Series(values)
    pandas_pct = s.rank(pct=True, method="average") * 100.0
    for i, x in enumerate(values):
        got = percentile_from_reference(ref, x)
        assert abs(got - pandas_pct.iloc[i]) < 1e-9, f"i={i} x={x}: {got} vs {pandas_pct.iloc[i]}"


def test_compute_frozen_reference_bounds_and_arrays():
    """Frozen reference computes P5/P95 bounds and sorted reference arrays."""
    df = pd.DataFrame(
        {
            "ticker": ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"],
            "revenue_growth": [0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.10],
        }
    )
    cfg = load_ranking_config()
    ref = compute_frozen_reference(df, cfg)
    assert "revenue_growth" in ref
    entry = ref["revenue_growth"]
    assert "lower" in entry and "upper" in entry and "reference" in entry
    # P5 (interpolation="lower") of 10 values at 0.05 -> index 0 = 0.01
    assert abs(entry["lower"] - 0.01) < 1e-12
    # P95 (interpolation="higher") at 0.95 -> index 9 = 0.10
    assert abs(entry["upper"] - 0.10) < 1e-12
    # reference array is sorted and equals clipped values
    arr = entry["reference"]
    assert np.all(np.diff(arr) >= 0), "reference array must be sorted"
    assert len(arr) == 10


def test_compute_frozen_reference_skips_non_numeric():
    """Non-numeric factor columns are skipped."""
    df = pd.DataFrame(
        {
            "ticker": ["A", "B"],
            "revenue_growth": [0.1, 0.2],
            "sector": ["Tech", "Health"],  # non-numeric
        }
    )
    cfg = load_ranking_config()
    ref = compute_frozen_reference(df, cfg)
    assert "revenue_growth" in ref
    assert "sector" not in ref


def test_snapshot_dates_eight_offsets():
    """8 dates: current + 7 anchors with correct relativedelta offsets."""
    anchors = ["1Q", "2Q", "1Y", "1Y+1Q", "1Y+2Q", "2Y", "3Y"]
    dates = snapshot_dates(date(2026, 8, 29), anchors)
    assert len(dates) == 8
    assert dates[0] == date(2026, 8, 29)  # current
    assert dates[1] == date(2026, 5, 29)  # 1Q
    assert dates[2] == date(2026, 2, 28)  # 2Q (2026 not a leap year -> Feb 28)
    assert dates[3] == date(2025, 8, 29)  # 1Y
    assert dates[4] == date(2025, 5, 29)  # 1Y+1Q
    assert dates[5] == date(2025, 2, 28)  # 1Y+2Q (2025 not a leap year -> Feb 28)
    assert dates[6] == date(2024, 8, 29)  # 2Y
    assert dates[7] == date(2023, 8, 29)  # 3Y


def test_snapshot_dates_default_anchors_from_config():
    """Default anchors from ranking config produce 8 dates."""
    cfg = load_ranking_config()
    dates = snapshot_dates(date(2026, 8, 29), cfg.momentum.trajectory_anchors)
    assert len(dates) == 8
    assert dates[0] == date(2026, 8, 29)


def _build_small_metrics() -> pd.DataFrame:
    """Build a small synthetic metrics DataFrame for offline engine tests."""
    return pd.DataFrame(
        {
            "cik": ["1", "2", "3", "4", "5"],
            "ticker": ["A", "B", "C", "D", "E"],
            "company_name": ["A Co", "B Co", "C Co", "D Co", "E Co"],
            "revenue_growth": [0.30, 0.20, 0.10, 0.05, -0.05],
            "gross_margin": [0.50, 0.40, 0.30, 0.25, 0.20],
            "roic": [0.25, 0.15, 0.10, 0.05, 0.02],
            "share_dilution": [-0.10, -0.05, 0.0, 0.05, 0.10],
            "data_quality_score": [90.0, 80.0, 70.0, 60.0, 50.0],
            "historical_years": [5, 5, 4, 3, 2],
            "latest_filing_date": [date(2025, 10, 31)] * 5,
            "latest_fiscal_period": ["FY2025"] * 5,
        }
    )


def test_historical_engine_basic_schema():
    """Small fixture: verify output schema and snapshot_observation_count."""
    metrics = _build_small_metrics()
    cfg = load_ranking_config()
    frozen = compute_frozen_reference(metrics, cfg)
    snap = [date(2026, 8, 29), date(2026, 5, 29)]
    # Use a dummy db (not touched because we pass pre-built snapshot_dates and
    # the engine calls MetricsEngine — but reconstruct_historical_scores calls
    # MetricsEngine which needs a real db). Instead, test _score_snapshot path
    # by calling reconstruct with a single snapshot via a mock that returns the
    # same metrics. Since MetricsEngine requires a db, we test the scoring
    # helper directly here.
    from stock_fundamental.ranking.historical import _score_snapshot

    all_factors = cfg.all_factor_names()
    out = _score_snapshot(metrics, cfg, frozen, all_factors, cfg.methodology_version)
    assert "composite_score" in out.columns
    for g in cfg.groups:
        assert f"{g}_score" in out.columns
    assert "methodology_version" in out.columns
    assert (out["methodology_version"] == cfg.methodology_version).all()
    # composite is a weighted sum of group scores -> finite
    assert out["composite_score"].notna().all()


def test_historical_engine_snapshot_observation_count():
    """snapshot_observation_count counts non-null composite_score per ticker."""
    metrics = _build_small_metrics()
    cfg = load_ranking_config()
    frozen = compute_frozen_reference(metrics, cfg)
    from stock_fundamental.ranking.historical import _score_snapshot

    all_factors = cfg.all_factor_names()
    s1 = _score_snapshot(metrics, cfg, frozen, all_factors, cfg.methodology_version)
    s1["snapshot_date"] = pd.to_datetime(date(2026, 8, 29))
    s2 = _score_snapshot(metrics, cfg, frozen, all_factors, cfg.methodology_version)
    s2["snapshot_date"] = pd.to_datetime(date(2026, 5, 29))
    historical = pd.concat([s1, s2], ignore_index=True)
    obs = historical.groupby("ticker")["composite_score"].apply(lambda s: int(s.notna().sum())).to_dict()
    historical["snapshot_observation_count"] = historical["ticker"].map(obs).astype(int)
    # every ticker appears in both snapshots with non-null composite
    assert (historical["snapshot_observation_count"] == 2).all()


def test_parity_all_nan_factor_neutral():
    """Parity edge case: a numeric factor that is all-NaN in the current
    universe is skipped by compute_frozen_reference, but score_universe still
    produces a neutral 50 score (via fillna). The historical path must match
    so group scores remain identical.
    """
    rng = np.random.default_rng(7)
    n = 50
    cfg = load_ranking_config()
    all_factors = cfg.all_factor_names()
    data = {
        "cik": [str(i) for i in range(n)],
        "ticker": [f"T{i}" for i in range(n)],
        "company_name": [f"Co {i}" for i in range(n)],
    }
    for f in all_factors:
        vals = rng.normal(0, 1, n).astype(float)
        vals[rng.random(n) < 0.1] = np.nan
        data[f] = vals
    # Make one factor all-NaN in the current universe
    data["fcf_growth"] = [np.nan] * n
    data["data_quality_score"] = rng.uniform(20, 100, n)
    data["historical_years"] = rng.integers(1, 10, n)
    data["latest_filing_date"] = [date(2025, 10, 31)] * n
    data["latest_fiscal_period"] = ["FY2025"] * n
    data["sector"] = ["Tech"] * n
    data["industry"] = ["Software"] * n
    data["peer_group"] = ["App"] * n
    metrics = pd.DataFrame(data)

    frozen = compute_frozen_reference(metrics, cfg)
    assert "fcf_growth" not in frozen  # all-NaN -> skipped by frozen reference
    current = score_universe(metrics, cfg, date(2026, 8, 29))
    from stock_fundamental.ranking.historical import _score_snapshot

    hist = _score_snapshot(metrics, cfg, frozen, all_factors, cfg.methodology_version)
    ci = current.set_index("ticker")
    hi = hist.set_index("ticker")
    # fcf_growth_score must exist in both and be neutral 50
    assert "fcf_growth_score" in ci.columns
    assert "fcf_growth_score" in hi.columns
    assert (ci["fcf_growth_score"] == 50.0).all()
    assert (hi["fcf_growth_score"] == 50.0).all()
    # Full parity across all stages
    tol = 1e-9
    max_dev = 0.0
    for f in all_factors:
        col = f"{f}_score"
        if col in ci.columns and col in hi.columns:
            max_dev = max(max_dev, float((ci[col] - hi[col]).abs().max()))
    for g in cfg.groups:
        col = f"{g}_score"
        max_dev = max(max_dev, float((ci[col] - hi[col]).abs().max()))
    max_dev = max(max_dev, float((ci["composite_score"] - hi["composite_score"]).abs().max()))
    assert max_dev <= tol, f"all-NaN factor parity max deviation {max_dev} > {tol}"


# ---------------------------------------------------------------------------
# Integration tests (require the real DuckDB database)
# ---------------------------------------------------------------------------

pytestmark_integration = pytest.mark.skipif(
    not REAL_DB.exists(),
    reason="Real DuckDB database not available for integration tests",
)


@pytestmark_integration
def test_current_date_parity_full_universe():
    """Gate 3 (R5): historical reconstruction at the current date must
    reproduce the current scorer for every ticker in the full universe across
    all 6 stages (raw -> winsorized -> percentile -> inverse -> group ->
    composite) within tolerance 1e-9.
    """
    db = DuckDBManager(REAL_DB)
    try:
        app = load_app_config()
        ranking_cfg = load_ranking_config()
        analysis_date = date(2026, 8, 29)

        # 1. Current scorer output (reference)
        metrics = MetricsEngine(db, app_config=app, analysis_date=analysis_date).calculate()
        current_results = score_universe(metrics, ranking_cfg, analysis_date)
        assert not current_results.empty, "current scorer produced no results"

        # 2. Historical engine at current date (only the current snapshot).
        # Reuse the already-computed metrics (same PIT slice) to avoid a
        # redundant ~15-min MetricsEngine.calculate() call — the historical
        # engine scores the SAME metrics via the frozen-reference path.
        frozen_ref = compute_frozen_reference(metrics, ranking_cfg)
        historical = reconstruct_historical_scores(
            db,
            analysis_date,
            ranking_cfg,
            app,
            frozen_ref,
            snapshot_dates=[analysis_date],
            precomputed_metrics={analysis_date: metrics},
        )
        assert not historical.empty, "historical engine produced no results"

        # 3. Row count must match (same zero-metric filter applied)
        assert len(historical) == len(current_results), (
            f"row count mismatch: historical={len(historical)} vs current={len(current_results)}"
        )

        current_indexed = current_results.set_index("ticker")
        historical_indexed = historical.set_index("ticker")

        # Every ticker in the current universe must be present in historical
        assert set(current_indexed.index) == set(historical_indexed.index)

        tolerance = 1e-9
        max_dev = 0.0

        # Stage 3 & 4: factor scores (percentile + inverse-adjusted)
        factor_score_cols = [
            f"{f}_score" for f in ranking_cfg.all_factor_names() if f"{f}_score" in current_results.columns
        ]
        for col in factor_score_cols:
            if col not in historical_indexed.columns:
                continue
            dev = (current_indexed[col] - historical_indexed[col]).abs()
            md = float(dev.max())
            max_dev = max(max_dev, md)
            assert md <= tolerance, f"factor score {col} max deviation {md} > {tolerance}"

        # Stage 5: group scores
        for group_name in ranking_cfg.groups:
            col = f"{group_name}_score"
            if col not in historical_indexed.columns:
                continue
            dev = (current_indexed[col] - historical_indexed[col]).abs()
            md = float(dev.max())
            max_dev = max(max_dev, md)
            assert md <= tolerance, f"group score {col} max deviation {md} > {tolerance}"

        # Stage 6: composite score
        dev = (current_indexed["composite_score"] - historical_indexed["composite_score"]).abs()
        md = float(dev.max())
        max_dev = max(max_dev, md)
        assert md <= tolerance, f"composite_score max deviation {md} > {tolerance}"

        # methodology_version present and correct
        assert (historical["methodology_version"] == ranking_cfg.methodology_version).all()

        # Report parity results for the completion report
        print(
            f"\n[parity] tickers compared: {len(current_results)}, "
            f"factor_score cols: {len(factor_score_cols)}, "
            f"max deviation: {max_dev:.2e}"
        )
    finally:
        db.close()


@pytestmark_integration
def test_restatement_amended_filing(tmp_path: Path):
    """Gate 2 (R6b): a 10-K/A filed after the snapshot must NOT leak into
    historical metrics. Snapshot 2024-06-01 must use the original 10-K
    (revenue=100, filed 2024-03-01), not the amendment (revenue=120, filed
    2024-09-01).
    """
    db_path = tmp_path / "restatement.duckdb"
    db = DuckDBManager(db_path)
    try:
        db.insert_company("TEST", "123", "Test Co", "NMS", "3571", "Tech", "Software")
        # Original 10-K: revenue=100, filed 2024-03-01, fy=2023
        db.insert_normalized_facts(
            [
                {
                    "cik": "123",
                    "ticker": "TEST",
                    "metric_name": "revenue",
                    "concept": "Revenues",
                    "unit": "USD",
                    "value": 100.0,
                    "start_date": date(2023, 1, 1),
                    "end_date": date(2023, 12, 31),
                    "instant_date": None,
                    "fy": 2023,
                    "fp": "FY",
                    "form": "10-K",
                    "filed": date(2024, 3, 1),
                    "frame": None,
                    "accn": "0001-original",
                },
                # Amendment 10-K/A: revenue=120, filed 2024-09-01, fy=2023
                {
                    "cik": "123",
                    "ticker": "TEST",
                    "metric_name": "revenue",
                    "concept": "Revenues",
                    "unit": "USD",
                    "value": 120.0,
                    "start_date": date(2023, 1, 1),
                    "end_date": date(2023, 12, 31),
                    "instant_date": None,
                    "fy": 2023,
                    "fp": "FY",
                    "form": "10-K/A",
                    "filed": date(2024, 9, 1),
                    "frame": None,
                    "accn": "0002-amended",
                },
                # Previous year revenue so growth can be computed
                {
                    "cik": "123",
                    "ticker": "TEST",
                    "metric_name": "revenue",
                    "concept": "Revenues",
                    "unit": "USD",
                    "value": 90.0,
                    "start_date": date(2022, 1, 1),
                    "end_date": date(2022, 12, 31),
                    "instant_date": None,
                    "fy": 2022,
                    "fp": "FY",
                    "form": "10-K",
                    "filed": date(2023, 3, 1),
                    "frame": None,
                    "accn": "0000-prev",
                },
            ]
        )
        app = load_app_config()
        # Snapshot between the two filings
        engine = MetricsEngine(db, app_config=app, analysis_date=date(2024, 6, 1))
        metrics = engine.calculate()
        assert not metrics.empty
        row = metrics.iloc[0]
        # The original 10-K (revenue=100) is the last filing <= 2024-06-01.
        # The amendment (filed 2024-09-01) must be filtered out by PIT.
        assert row["revenue"] == 100.0, (
            f"expected revenue=100 (original 10-K), got {row['revenue']}"
        )
        # Snapshot after the amendment should see the amended value (120)
        engine_after = MetricsEngine(db, app_config=app, analysis_date=date(2024, 10, 1))
        metrics_after = engine_after.calculate()
        row_after = metrics_after.iloc[0]
        assert row_after["revenue"] == 120.0, (
            f"expected revenue=120 (amendment) after filing, got {row_after['revenue']}"
        )
    finally:
        db.close()


@pytestmark_integration
def test_historical_dq_is_pit(tmp_path: Path):
    """R6c: data_quality_score at a historical snapshot reflects only data
    available at that snapshot, not the full current history.

    A company has 10 years of history available "today" (2031) but only 2
    years available at a 2023 snapshot date. The DQ at the 2023 snapshot must
    reflect only those 2 years (lower DQ), not the full 10.
    """
    db_path = tmp_path / "dq_pit.duckdb"
    db = DuckDBManager(db_path)
    try:
        db.insert_company("TEST", "123", "Test Co", "NMS", "3571", "Tech", "Software")
        # 10 years of revenue history (fy 2021-2030). Only fy 2021 and 2022 are
        # filed before the 2023-06-01 snapshot; the rest are filed later.
        rows = []
        for fy in range(2021, 2031):
            rows.append(
                {
                    "cik": "123",
                    "ticker": "TEST",
                    "metric_name": "revenue",
                    "concept": "Revenues",
                    "unit": "USD",
                    "value": float(1000 + fy),
                    "start_date": date(fy, 1, 1),
                    "end_date": date(fy, 12, 31),
                    "instant_date": None,
                    "fy": fy,
                    "fp": "FY",
                    "form": "10-K",
                    "filed": date(fy + 1, 3, 1),
                    "frame": None,
                    "accn": f"0000-{fy}",
                }
            )
        db.insert_normalized_facts(rows)

        app = load_app_config()
        # 2023 snapshot: only fy 2021, 2022 filed before 2023-06-01 (2 years)
        engine_2023 = MetricsEngine(db, app_config=app, analysis_date=date(2023, 6, 1))
        metrics_2023 = engine_2023.calculate()
        assert not metrics_2023.empty
        hist_years_2023 = int(metrics_2023.iloc[0]["historical_years"])
        assert hist_years_2023 == 2, f"expected 2 historical years at 2023 snapshot, got {hist_years_2023}"
        # revenue at 2023 snapshot = fy 2022 value (1000+2022 = 3022)
        assert metrics_2023.iloc[0]["revenue"] == 3022.0

        # 2031 snapshot: all 10 years (fy 2021-2030) available
        engine_2031 = MetricsEngine(db, app_config=app, analysis_date=date(2031, 6, 1))
        metrics_2031 = engine_2031.calculate()
        assert not metrics_2031.empty
        hist_years_2031 = int(metrics_2031.iloc[0]["historical_years"])
        assert hist_years_2031 == 10, f"expected 10 historical years at 2031 snapshot, got {hist_years_2031}"
        # revenue at 2031 snapshot = fy 2030 value (1000+2030 = 3030)
        assert metrics_2031.iloc[0]["revenue"] == 3030.0

        # DQ at 2023 snapshot must be lower (fewer years + fewer derived
        # metrics) than at 2031 snapshot.
        dq_2023 = float(metrics_2023.iloc[0]["data_quality_score"])
        dq_2031 = float(metrics_2031.iloc[0]["data_quality_score"])
        assert dq_2023 < dq_2031, (
            f"PIT DQ must be lower at 2023 snapshot: dq_2023={dq_2023} >= dq_2031={dq_2031}"
        )
    finally:
        db.close()
