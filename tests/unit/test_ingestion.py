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


def test_latest_filing_date():
    from stock_fundamental.ingestion.pipeline import _latest_filing_date
    submissions = {
        "recent": {
            "form": ["10-Q", "8-K", "10-K"],
            "filingDate": ["2025-07-31", "2025-08-15", "2025-10-31"],
        }
    }
    assert _latest_filing_date(submissions) == "2025-10-31"


def test_latest_filed_companyfacts():
    from stock_fundamental.ingestion.pipeline import _latest_filed_companyfacts
    companyfacts = {
        "facts": {
            "us-gaap": {
                "Revenue": {
                    "units": {
                        "USD": [
                            {"filed": "2025-07-31"},
                            {"filed": "2025-10-31"},
                        ]
                    }
                }
            }
        }
    }
    assert _latest_filed_companyfacts(companyfacts) == "2025-10-31"


def test_should_refresh_companyfacts():
    from stock_fundamental.ingestion.pipeline import _should_refresh_companyfacts

    submissions = {
        "recent": {
            "form": ["10-Q"],
            "filingDate": ["2025-10-31"],
        }
    }
    cached = {
        "facts": {
            "us-gaap": {
                "Revenue": {
                    "units": {
                        "USD": [{"filed": "2025-07-31"}]
                    }
                }
            }
        }
    }
    # Newer filing -> should refresh
    assert _should_refresh_companyfacts(submissions, cached, False) is True
    # Up to date -> should not refresh
    cached["facts"]["us-gaap"]["Revenue"]["units"]["USD"][0]["filed"] = "2025-10-31"
    assert _should_refresh_companyfacts(submissions, cached, False) is False
    # Missing cache -> refresh
    assert _should_refresh_companyfacts(submissions, None, False) is True
    # Force -> refresh
    assert _should_refresh_companyfacts(submissions, cached, True) is True


FIXTURES = Path(__file__).parent.parent / "fixtures"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_parse_recent_filings_nested_real_fixture():
    """P5-T1 R1/AC: real SEC submissions payload (filings.recent nesting)."""
    from stock_fundamental.ingestion.filings import parse_recent_filings

    submissions = _load_fixture("sec_submissions_aapl_real.json")
    filings = parse_recent_filings("0000320193", submissions)
    assert len(filings) == 80
    row = filings[0]
    for key in (
        "accession_number",
        "filing_date",
        "report_date",
        "acceptance_datetime",
        "form",
        "primary_document",
        "file_number",
        "is_amendment",
    ):
        assert key in row
    amendments = [f for f in filings if f["is_amendment"]]
    assert len(amendments) == 2  # 2 /A rows in the first 80 of the real payload
    assert all("/A" in f["form"] for f in amendments)


def test_parse_recent_filings_legacy_fallback():
    """P5-T1 R1: legacy top-level `recent` still parses."""
    from stock_fundamental.ingestion.filings import parse_recent_filings

    submissions = {"recent": {"accessionNumber": ["0000320193-25-000001"], "filingDate": ["2025-01-15"], "form": ["8-K"]}}
    filings = parse_recent_filings("0000320193", submissions)
    assert len(filings) == 1
    assert filings[0]["accession_number"] == "0000320193-25-000001"


def test_aux_filing_files_and_parse():
    """P5-T1 R2: filings.files enumeration + aux payload parsing."""
    from stock_fundamental.ingestion.filings import (
        aux_filing_files,
        expected_filing_count,
        parse_aux_filings,
    )

    submissions = _load_fixture("sec_submissions_aapl_real.json")
    files = aux_filing_files(submissions)
    assert files and files[0]["name"] == "CIK0000320193-submissions-001.json"
    assert expected_filing_count(submissions) == 80 + 1287

    aux = _load_fixture("sec_submissions_aapl_aux_001.json")
    rows = parse_aux_filings("0000320193", aux)
    assert len(rows) == 40
    assert all(r["accession_number"] for r in rows)


def test_parse_all_filings_union_dedupe():
    """P5-T1 R4: recent + aux union deduplicated on accession."""
    from stock_fundamental.ingestion.filings import parse_all_filings

    submissions = _load_fixture("sec_submissions_aapl_real.json")
    aux = _load_fixture("sec_submissions_aapl_aux_001.json")
    # Inject a deliberate overlap
    dup = aux["accessionNumber"][0]
    submissions["filings"]["recent"]["accessionNumber"].append(dup)
    submissions["filings"]["recent"]["filingDate"].append("2020-01-01")
    submissions["filings"]["recent"]["reportDate"].append("2019-12-31")
    submissions["filings"]["recent"]["form"].append("8-K")
    rows = parse_all_filings("0000320193", submissions, [aux])
    accns = [r["accession_number"] for r in rows]
    assert len(accns) == len(set(accns))
    assert len(rows) == 80 + 1 + 40 - 1  # dedupe removed the overlap


def test_latest_filing_date_amendment_aware():
    """P5-T1 R3: /A forms count toward the refresh trigger via base form."""
    from stock_fundamental.ingestion.pipeline import _latest_filing_date

    submissions = {
        "filings": {
            "recent": {
                "form": ["10-K", "10-K/A", "8-K"],
                "filingDate": ["2025-10-31", "2025-12-01", "2025-11-15"],
            }
        }
    }
    assert _latest_filing_date(submissions) == "2025-12-01"


def test_should_refresh_companyfacts_amendment_only():
    """P5-T1 R3/AC: an amendment-only newer filing triggers refresh."""
    from stock_fundamental.ingestion.pipeline import _should_refresh_companyfacts

    submissions = {
        "filings": {
            "recent": {
                "form": ["10-K", "10-K/A"],
                "filingDate": ["2025-10-31", "2025-12-01"],
            }
        }
    }
    cached = {
        "facts": {
            "us-gaap": {
                "Revenue": {"units": {"USD": [{"filed": "2025-10-31"}]}}
            }
        }
    }
    assert _should_refresh_companyfacts(submissions, cached, False) is True


def test_insert_filings_insert_if_absent_and_conflicts(temp_duckdb):
    """P5-T1 R7: insert-if-absent; content disagreements go to filings_conflicts."""
    db = temp_duckdb
    rows = [
        {
            "cik": "0000320193",
            "accession_number": "0000320193-25-000010",
            "form": "10-K",
            "filing_date": "2025-10-31",
            "report_date": "2025-09-27",
            "acceptance_datetime": "2025-10-31T12:00:00.000Z",
            "primary_document": "aapl-20250927.htm",
            "file_number": "001-36743",
            "is_amendment": False,
        }
    ]
    stats = db.insert_filings("0000320193", rows)
    assert stats["inserted"] == 1 and stats["conflicts"] == 0
    assert db.filing_count("0000320193") == 1

    # Identical re-insert: nothing new, no conflicts
    stats = db.insert_filings("0000320193", rows)
    assert stats["inserted"] == 0 and stats["conflicts"] == 0
    assert db.filing_count("0000320193") == 1

    # Conflicting content: existing row preserved, conflict recorded
    changed = dict(rows[0])
    changed["form"] = "10-K/A"
    changed["is_amendment"] = True
    stats = db.insert_filings("0000320193", [changed])
    assert stats["inserted"] == 0
    assert stats["conflicts"] >= 1
    existing = db.query_df(
        "SELECT form FROM filings WHERE cik='0000320193' AND accession_number='0000320193-25-000010'"
    )
    assert existing.iloc[0]["form"] == "10-K"  # original preserved
    conflicts = db.query_df(
        "SELECT field, existing_value, new_value FROM filings_conflicts WHERE accession_number='0000320193-25-000010'"
    )
    assert "form" in set(conflicts["field"])
