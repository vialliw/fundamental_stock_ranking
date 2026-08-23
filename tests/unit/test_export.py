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
