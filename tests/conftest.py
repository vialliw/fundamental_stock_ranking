from __future__ import annotations

import json
from pathlib import Path

import pytest

from stock_fundamental.config.loader import load_xbrl_mapping
from stock_fundamental.storage.duckdb import DuckDBManager

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _load_json(name: str) -> dict:
    with open(FIXTURES_DIR / name, "r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def aapl_submissions() -> dict:
    return _load_json("aapl_submissions.json")


@pytest.fixture
def aapl_companyfacts() -> dict:
    return _load_json("aapl_companyfacts.json")


@pytest.fixture
def xbrl_mapping():
    return load_xbrl_mapping()


@pytest.fixture
def temp_duckdb(tmp_path: Path) -> DuckDBManager:
    db_path = tmp_path / "test.duckdb"
    return DuckDBManager(db_path)
