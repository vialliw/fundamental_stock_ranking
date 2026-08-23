import json
from pathlib import Path

from stock_fundamental.ingestion.filings import parse_recent_filings
from stock_fundamental.ingestion.raw_store import RawStore


def test_raw_store_roundtrip(tmp_path: Path):
    store = RawStore(tmp_path)
    assert not store.exists("submissions", "0000320193")
    store.write(
        "submissions",
        "0000320193",
        {"a": 1, "b": [2, 3]},
        url="https://data.sec.gov/submissions/CIK0000320193.json",
        http_status=200,
    )
    assert store.exists("submissions", "0000320193")
    data = store.read("submissions", "0000320193")
    assert data["a"] == 1
    meta = store.read_meta("submissions", "0000320193")
    assert meta["http_status"] == 200
    assert meta["source"] == "sec"


def test_raw_store_delete_and_cleanup(tmp_path: Path):
    store = RawStore(tmp_path)
    store.write("submissions", "0000320193", {"a": 1}, url="u", http_status=200)
    store.write("submissions", "0000000001", {"a": 2}, url="u", http_status=200)
    assert set(store.list_keys("submissions")) == {"0000320193", "0000000001"}

    store.delete("submissions", "0000000001")
    assert not store.exists("submissions", "0000000001")
    assert store.exists("submissions", "0000320193")

    # Re-add a stale key, then cleanup should remove it while preserving the kept key
    store.write("submissions", "0000000001", {"a": 2}, url="u", http_status=200)
    deleted = store.cleanup_stale("submissions", {"0000320193"})
    assert "0000000001" in deleted
    assert not store.exists("submissions", "0000000001")
    assert store.exists("submissions", "0000320193")


def test_parse_recent_filings():
    submissions = {
        "recent": {
            "accessionNumber": ["0000320193-25-000010"],
            "filingDate": ["2025-10-31"],
            "reportDate": ["2025-09-27"],
            "acceptanceDateTime": ["2025-10-31T12:00:00.000Z"],
            "form": ["10-K"],
            "primaryDocument": ["aapl-20250927.htm"],
        }
    }
    filings = parse_recent_filings("0000320193", submissions)
    assert len(filings) == 1
    assert filings[0]["form"] == "10-K"
    assert filings[0]["is_amendment"] is False
