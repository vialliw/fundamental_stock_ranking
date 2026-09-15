from __future__ import annotations

import pandas as pd
import pytest
from pathlib import Path
from datetime import date

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.config.models import (
    ScreenCondition,
    ScreenConfig,
    ScreensConfig,
)
from stock_fundamental.reporting.export import (
    MAIN_CSV_COLUMNS,
    RankingExporter,
)


def _base_row() -> dict:
    """One ranking_results row with every column the exporter consumes.

    All whitelist columns plus all build_reasons required columns are
    present; neutral/NULL values produce empty screens-independent
    reason_codes.
    """
    row = {c: None for c in MAIN_CSV_COLUMNS}
    row.pop("screens", None)
    row.pop("reason_codes", None)
    # build_reasons _REQUIRED_COLUMNS not already in the whitelist
    row.update(
        {
            "peer_group_rank_n": None,
            "industry_rank_n": None,
            "industry": None,
            "red_flag_details": None,
        }
    )
    row.update(
        {
            "ticker": "A",
            "company_name": "A Co",
            "cik": "1",
            "rank": 1,
            "composite_score": 90.0,
            "latest_filing_date": date(2025, 10, 31),
            "analysis_date": "2026-08-23",
            "methodology_version": "P1.0",
        }
    )
    return row


_TRIVIAL_SCREENS = ScreensConfig(
    screens={
        "ALL_ROWS": ScreenConfig(
            description="matches every row",
            logic="all",
            conditions=[
                ScreenCondition(column="rank", op=">=", value=0)
            ],
        )
    }
)


def _exporter(db, tmp_path) -> RankingExporter:
    return RankingExporter(
        db,
        tmp_path,
        screens_config=_TRIVIAL_SCREENS,
        ranking_config=load_ranking_config(),
    )


class _FakeDB:
    """Fake DB: non-latest export (MAX returns a future date, so no
    _latest/fundamentals/historical queries are issued)."""

    def __init__(self, rows: list[dict] | None = None):
        self._rows = rows if rows is not None else [_base_row()]

    def query_df(self, sql: str, params=None) -> pd.DataFrame:
        if "MAX(analysis_date)" in sql:
            return pd.DataFrame({"latest": [date(2099, 1, 1)]})
        return pd.DataFrame(self._rows)


@pytest.fixture
def fake_db():
    return _FakeDB([_base_row(), {**_base_row(), "ticker": "B", "rank": 2, "composite_score": 80.0}])


def test_latest_to_csv_and_json(tmp_path: Path, fake_db, monkeypatch):
    monkeypatch.setattr("stock_fundamental.reporting.export.build_llm_packs", lambda *a, **k: {})
    exporter = _exporter(fake_db, tmp_path)
    paths = exporter.export_all("2026-08-23")

    assert "csv" in paths
    assert "json" in paths
    assert paths["csv"].exists()
    assert paths["json"].exists()

    # Basic content check
    assert paths["csv"].read_text(encoding="utf-8").startswith("rank,ticker")
    assert '"ticker": "A"' in paths["json"].read_text(encoding="utf-8")


def test_export_all_continues_on_csv_failure(tmp_path: Path, fake_db, monkeypatch):
    def _failing_csv(self, csv_text, analysis_date):
        raise RuntimeError("csv failed")

    monkeypatch.setattr(RankingExporter, "latest_to_csv", _failing_csv)
    monkeypatch.setattr("stock_fundamental.reporting.export.build_llm_packs", lambda *a, **k: {})

    exporter = _exporter(fake_db, tmp_path)
    paths = exporter.export_all("2026-08-23")

    assert "csv" not in paths
    assert "json" in paths
    assert paths["json"].exists()


# --- R2: Empty ranking export regression tests ---


class _EmptyDB:
    """Fake DB whose ranking_results query always returns an empty DataFrame."""

    def query_df(self, sql: str, params=None) -> pd.DataFrame:
        if "MAX(analysis_date)" in sql:
            return pd.DataFrame({"latest": [date(2099, 1, 1)]})
        return pd.DataFrame(
            {
                "cik": pd.Series(dtype="object"),
                "ticker": pd.Series(dtype="object"),
                "company_name": pd.Series(dtype="object"),
                "rank": pd.Series(dtype="int64"),
                "composite_score": pd.Series(dtype="float64"),
                "latest_filing_date": pd.Series(dtype="datetime64[ns]"),
                "analysis_date": pd.Series(dtype="object"),
            }
        )


@pytest.fixture
def empty_db():
    return _EmptyDB()


def test_export_empty_ranking_returns_none(tmp_path: Path, empty_db):
    """R2: querying a date with no ranking results yields no ranking frame
    and no output files."""
    exporter = _exporter(empty_db, tmp_path)

    assert exporter._ranking_df("2026-08-23") is None

    written = list(tmp_path.glob("ranking_2026-08-23.*"))
    assert written == [], f"unexpected files written: {written}"


def test_export_all_empty_ranking_no_crash(tmp_path: Path, empty_db, monkeypatch):
    """R2: export_all on an empty date must return an empty dict, no exception."""
    monkeypatch.setattr("stock_fundamental.reporting.export.build_llm_packs", lambda *a, **k: {})

    exporter = _exporter(empty_db, tmp_path)
    paths = exporter.export_all("2026-08-23")

    assert paths == {}, f"expected empty dict, got {paths}"


def test_export_nat_in_date_columns_no_crash(tmp_path: Path, monkeypatch):
    """R2: a non-empty ranking DataFrame containing NaT in date columns must
    not crash when to_csv is called with date_format="%Y-%m-%d".

    Hand-constructed pandas DataFrame (per task spec §KNOWN RISKS) because NaT
    handling depends on the driver and is hard to produce via DuckDB queries.
    """
    row = _base_row()
    row["latest_filing_date"] = pd.NaT
    db = _FakeDB([row])

    monkeypatch.setattr("stock_fundamental.reporting.export.build_llm_packs", lambda *a, **k: {})

    exporter = _exporter(db, tmp_path)
    paths = exporter.export_all("2026-08-23")
    csv_path = paths.get("csv")
    assert csv_path is not None
    assert csv_path.exists()
    text = csv_path.read_text(encoding="utf-8")
    assert text.startswith("rank,ticker")
    # NaT serializes as an empty field (pandas default), not a crash.
    assert "1970" not in text  # NaT must not render as the epoch timestamp
