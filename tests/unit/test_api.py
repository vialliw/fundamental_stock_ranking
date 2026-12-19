from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stock_fundamental.api import create_app
from stock_fundamental.storage.duckdb import DuckDBManager

_COLS = [
    "analysis_date", "rank", "ticker", "company_name",
    "methodology_version",
    "fundamental_percentile", "composite_score", "fundamental_bucket",
    "quality_status",
    "sector", "sector_rank", "sector_rank_n",
    "sector_benchmark_reliability",
    "industry", "industry_rank", "industry_rank_n",
    "industry_benchmark_reliability",
    "peer_group", "peer_group_rank", "peer_group_rank_n",
    "peer_benchmark_reliability",
    "best_in_industry", "best_in_peer_group",
    "growth_score", "profitability_score", "cash_generation_score",
    "balance_sheet_score", "shareholder_quality_score", "stability_score",
    "fundamental_momentum", "quality_trend", "quadrant", "slope",
    "momentum_confidence",
    "data_quality_score", "risk_status",
    "red_flags", "positive_flags", "red_flag_details",
    "why_good", "why_bad",
    "valuation_status", "valuation_score", "valuation_metric_coverage",
    "valuation_metric_count", "market_cap", "enterprise_value",
    "valuation_missing_reasons", "valuation_relative_reasons",
]

_ROW = (
    "2026-12-18", 5, "TEST", "Test Co",
    "P2.0",
    92.5, 78.0, None,
    "GOOD",
    "Technology", 2, 60, "STRONG",
    "Semiconductors", 1, 20, "GOOD",
    "Large-cap semis", 1, 8, "MODERATE",
    False, False,
    85.0, 90.0, 80.0,
    70.0, 75.0, 65.0,
    None, None, None, None,
    None,
    95.0, "NORMAL",
    None, None, None,
    "strong profitability", "weak balance sheet",
    "SCORED", 55.0, 0.67,
    4, 1.0e11, 1.1e11,
    None, None,
)


# Columns the profile contract reads but _ensure_schema does not create —
# they're added at store time by the rank/valuation writers in production.
_EXTRA_COLUMNS = {
    "quality_status": "TEXT",
    "risk_status": "TEXT",
    "red_flag_details": "TEXT",
    "sector_rank_n": "INTEGER",
    "industry_rank_n": "INTEGER",
    "peer_group_rank_n": "INTEGER",
    "sector_benchmark_reliability": "TEXT",
    "industry_benchmark_reliability": "TEXT",
    "peer_benchmark_reliability": "TEXT",
}


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    from stock_fundamental.config.loader import load_screens_config

    db_path = tmp_path / "fundamentals.duckdb"
    db = DuckDBManager(db_path)
    # Screens read arbitrary ranking columns at eval time; add any the
    # config references that the store-time schema would carry.
    needed = {
        c.column
        for s in load_screens_config().screens.values()
        for c in s.conditions
    }
    existing = {
        r[0] for r in db.execute("DESCRIBE ranking_results").fetchall()
    }
    for col in (needed | set(_COLS) | set(_EXTRA_COLUMNS)) - existing:
        typ = _EXTRA_COLUMNS.get(col, "DOUBLE")
        db.execute(
            f"ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS "
            f"{col} {typ}"
        )
    placeholders = ", ".join(["?"] * len(_COLS))
    db.execute(
        f"INSERT INTO ranking_results ({', '.join(_COLS)}) "
        f"VALUES ({placeholders})",
        list(_ROW),
    )
    db.close()
    return TestClient(create_app(database=db_path))


def test_fundamentals_latest(client: TestClient) -> None:
    r = client.get("/api/v1/fundamentals/TEST")
    assert r.status_code == 200
    body = r.json()
    assert body["ticker"] == "TEST"
    assert body["company_name"] == "Test Co"
    assert body["analysis_date"] == "2026-12-18"
    assert body["methodology_version"] == "P2.0"
    assert body["quality"]["overall_percentile"] == 92.5
    assert body["quality"]["sector_percentile"] == pytest.approx(
        100.0 * (60 - 2 + 1) / 60
    )
    assert body["quality"]["sector_rank"] == 2
    assert body["quality"]["sector_rank_n"] == 60
    assert body["factors"]["growth"] == 85.0
    assert body["classification"]["sector"] == "Technology"
    assert (
        body["classification"]["sector_benchmark_reliability"] == "STRONG"
    )
    assert body["valuation"]["score"] == 55.0
    assert set(body["valuation"]["metrics"]) == {
        "pe_ttm", "ev_ebitda", "ev_sales", "p_fcf", "fcf_yield", "peg",
    }
    assert body["explanation"]["why_good"] == "strong profitability"
    assert r.headers["X-Analysis-Date"] == "2026-12-18"


def test_fundamentals_explicit_date(client: TestClient) -> None:
    r = client.get("/api/v1/fundamentals/TEST?date=2026-12-18")
    assert r.status_code == 200
    assert r.json()["analysis_date"] == "2026-12-18"
    r = client.get("/api/v1/fundamentals/TEST?date=2020-01-01")
    assert r.status_code == 404


def test_fundamentals_text_format(client: TestClient) -> None:
    r = client.get("/api/v1/fundamentals/test?format=text")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert "Ticker: TEST" in r.text


def test_unknown_ticker_404(client: TestClient) -> None:
    r = client.get("/api/v1/fundamentals/NOPE")
    assert r.status_code == 404


def test_bad_ticker_422(client: TestClient) -> None:
    r = client.get("/api/v1/fundamentals/not a ticker!")
    assert r.status_code == 422


def test_dates_endpoint(client: TestClient) -> None:
    r = client.get("/api/v1/fundamentals/TEST/dates")
    assert r.status_code == 200
    assert r.json() == {"ticker": "TEST", "dates": ["2026-12-18"]}


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_missing_db_is_503(tmp_path: Path) -> None:
    c = TestClient(create_app(database=tmp_path / "absent.duckdb"))
    r = c.get("/api/v1/fundamentals/TEST")
    assert r.status_code == 503
    assert r.headers.get("Retry-After") == "300"
