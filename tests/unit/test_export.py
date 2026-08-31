from __future__ import annotations

import pandas as pd
import pytest
from pathlib import Path
from datetime import date

from stock_fundamental.reporting.export import RankingExporter


class _FakeDB:
    def query_df(self, sql: str, params=None) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "cik": ["1", "2"],
                "ticker": ["A", "B"],
                "company_name": ["A Co", "B Co"],
                "rank": [1, 2],
                "composite_score": [90.0, 80.0],
                "latest_filing_date": [date(2025, 10, 31), date(2025, 10, 31)],
                "analysis_date": ["2026-08-23", "2026-08-23"],
            }
        )


@pytest.fixture
def fake_db():
    return _FakeDB()


def test_latest_to_csv_and_json(tmp_path: Path, fake_db, monkeypatch):
    monkeypatch.setattr("stock_fundamental.reporting.export.build_llm_packs", lambda *a, **k: {})
    exporter = RankingExporter(fake_db, tmp_path)
    paths = exporter.export_all("2026-08-23")

    assert "csv" in paths
    assert "json" in paths
    assert paths["csv"].exists()
    assert paths["json"].exists()

    # Basic content check
    assert paths["csv"].read_text(encoding="utf-8").startswith("cik,ticker")
    assert '"ticker": "A"' in paths["json"].read_text(encoding="utf-8")


def test_export_all_continues_on_csv_failure(tmp_path: Path, fake_db, monkeypatch):
    def _failing_csv(self, analysis_date):
        raise RuntimeError("csv failed")

    monkeypatch.setattr(RankingExporter, "latest_to_csv", _failing_csv)
    monkeypatch.setattr("stock_fundamental.reporting.export.build_llm_packs", lambda *a, **k: {})

    exporter = RankingExporter(fake_db, tmp_path)
    paths = exporter.export_all("2026-08-23")

    assert "csv" not in paths
    assert "json" in paths
    assert paths["json"].exists()


# --- R2: Empty ranking export regression tests ---


class _EmptyDB:
    """Fake DB whose ranking_results query always returns an empty DataFrame."""

    def query_df(self, sql: str, params=None) -> pd.DataFrame:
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
    """R2: querying a date with no ranking results must return None from all
    single-format exporters (no crash, no file written)."""
    exporter = RankingExporter(empty_db, tmp_path)

    assert exporter.latest_to_csv("2026-08-23") is None
    assert exporter.latest_to_parquet("2026-08-23") is None
    assert exporter.latest_to_json("2026-08-23") is None

    # No output files should have been written for that date.
    written = list(tmp_path.glob("ranking_2026-08-23.*"))
    assert written == [], f"unexpected files written: {written}"


def test_export_all_empty_ranking_no_crash(tmp_path: Path, empty_db, monkeypatch):
    """R2: export_all on an empty date must return an empty dict, no exception."""
    monkeypatch.setattr("stock_fundamental.reporting.export.build_llm_packs", lambda *a, **k: {})

    exporter = RankingExporter(empty_db, tmp_path)
    paths = exporter.export_all("2026-08-23")

    assert paths == {}, f"expected empty dict, got {paths}"


def test_export_nat_in_date_columns_no_crash(tmp_path: Path, monkeypatch):
    """R2: a non-empty ranking DataFrame containing NaT in date columns must
    not crash when to_csv is called with date_format="%Y-%m-%d".

    Hand-constructed pandas DataFrame (per task spec §KNOWN RISKS) because NaT
    handling depends on the driver and is hard to produce via DuckDB queries.
    """

    class _NaTDB:
        def query_df(self, sql: str, params=None) -> pd.DataFrame:
            return pd.DataFrame(
                {
                    "cik": ["1"],
                    "ticker": ["A"],
                    "company_name": ["A Co"],
                    "rank": [1],
                    "composite_score": [90.0],
                    "latest_filing_date": [pd.NaT],
                    "analysis_date": ["2026-08-23"],
                }
            )

    monkeypatch.setattr("stock_fundamental.reporting.export.build_llm_packs", lambda *a, **k: {})

    exporter = RankingExporter(_NaTDB(), tmp_path)
    # Should not raise even though latest_filing_date contains NaT.
    csv_path = exporter.latest_to_csv("2026-08-23")
    assert csv_path is not None
    assert csv_path.exists()
    text = csv_path.read_text(encoding="utf-8")
    assert text.startswith("cik,ticker")
    # NaT serializes as an empty field (pandas default), not a crash.
    assert "1970" not in text  # NaT must not render as the epoch timestamp
