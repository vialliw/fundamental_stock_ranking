from stock_fundamental.storage.duckdb import DuckDBManager


def test_prune_old_data(temp_duckdb):
    temp_duckdb.insert_raw_facts([
        {"cik": "1", "ticker": "A", "taxonomy": "us-gaap", "concept": "Revenue",
         "unit": "USD", "value": 1.0, "start_date": None, "end_date": "2023-12-31",
         "instant_date": "2023-12-31", "fy": 2023, "fp": "FY", "form": "10-K",
         "filed": "2024-01-30", "frame": None, "accn": "accn1"},
        {"cik": "1", "ticker": "A", "taxonomy": "us-gaap", "concept": "Revenue",
         "unit": "USD", "value": 1.0, "start_date": None, "end_date": "2024-12-31",
         "instant_date": "2024-12-31", "fy": 2024, "fp": "FY", "form": "10-K",
         "filed": "2025-01-30", "frame": None, "accn": "accn2"},
    ])
    temp_duckdb.prune_old_data(min_fy=2024)
    raw = temp_duckdb.query_df("SELECT * FROM raw_facts")
    assert len(raw) == 1
    assert raw.iloc[0]["fy"] == 2024


def test_compact(temp_duckdb, tmp_path):
    temp_duckdb.insert_raw_facts([
        {"cik": "1", "ticker": "A", "taxonomy": "us-gaap", "concept": "Revenue",
         "unit": "USD", "value": 1.0, "start_date": None, "end_date": "2024-12-31",
         "instant_date": "2024-12-31", "fy": 2024, "fp": "FY", "form": "10-K",
         "filed": "2025-01-30", "frame": None, "accn": "accn1"},
    ])
    temp_duckdb.compact()
    assert temp_duckdb.database_path.exists()

    # Re-open compacted database and verify data survives
    new_db = DuckDBManager(temp_duckdb.database_path)
    try:
        raw = new_db.query_df("SELECT * FROM raw_facts")
        assert len(raw) == 1
        assert raw.iloc[0]["cik"] == "1"
    finally:
        new_db.close()
