from stock_fundamental.storage.duckdb import DuckDBManager


def test_retention_fact_tables_prohibited(temp_duckdb):
    """P5-T4a R18: fact deletion is prohibited while run manifests are absent."""
    import pytest

    temp_duckdb.insert_raw_facts([
        {"cik": "1", "ticker": "A", "taxonomy": "us-gaap", "concept": "Revenue",
         "unit": "USD", "value": 1.0, "start_date": None, "end_date": "2023-12-31",
         "instant_date": "2023-12-31", "fy": 2023, "fp": "FY", "form": "10-K",
         "filed": "2024-01-30", "frame": None, "accn": "accn1"},
    ])
    for table in ("raw_facts", "normalized_facts"):
        with pytest.raises(RuntimeError, match="prohibited"):
            temp_duckdb.execute_retention(table, "fy < 2024", confirm="DELETE")
    raw = temp_duckdb.query_df("SELECT * FROM raw_facts")
    assert len(raw) == 1


def test_retention_requires_confirm_and_logs(temp_duckdb):
    """P5-T4a R18: deletions need confirm='DELETE' and are written to deletion_log."""
    import pytest

    temp_duckdb.insert_normalized_facts([
        {"cik": "1", "ticker": "A", "metric_name": "revenue", "concept": "Revenue",
         "unit": "USD", "value": 1.0, "start_date": None, "end_date": "2023-12-31",
         "instant_date": None, "fy": 2023, "fp": "FY", "form": "10-K",
         "filed": "2024-01-30", "frame": None, "accn": "accn1"},
    ])
    temp_duckdb._con.execute(
        "INSERT INTO ingestion_log (ticker, cik, stage, status, duration_seconds, retrieved_at, error) "
        "VALUES ('A','1','INGESTION','SUCCESS',1.0,'2020-01-01'::TIMESTAMP,NULL)"
    )
    with pytest.raises(PermissionError):
        temp_duckdb.execute_retention("ingestion_log", "retrieved_at < '2021-01-01'")
    n = temp_duckdb.execute_retention(
        "ingestion_log", "retrieved_at < '2021-01-01'::TIMESTAMP",
        confirm="DELETE", note="test retention",
    )
    assert n == 1
    log = temp_duckdb.query_df("SELECT * FROM deletion_log")
    assert len(log) == 1
    assert log.iloc[0]["table_name"] == "ingestion_log"
    assert log.iloc[0]["rows_affected"] == 1


def test_housekeep_preserves_historical_snapshots(temp_duckdb):
    """P5-T4a R17/AC: housekeeping never deletes metrics/rankings/snapshots."""
    temp_duckdb._con.execute(
        "INSERT INTO fundamental_metrics (cik, ticker, analysis_date, metric_name, metric_value) "
        "VALUES ('1','A','2020-01-01','revenue',100.0)"
    )
    temp_duckdb._con.execute(
        "INSERT INTO ranking_results (ticker, analysis_date, composite_score, methodology_version) "
        "VALUES ('A','2020-01-01',50.0,'test')"
    )
    temp_duckdb.housekeep()  # compact() closes the connection
    reopened = DuckDBManager(temp_duckdb.database_path)
    try:
        m = reopened.query_df("SELECT * FROM fundamental_metrics")
        r = reopened.query_df("SELECT * FROM ranking_results")
        assert len(m) == 1 and len(r) == 1  # 2020 rows survive housekeeping
    finally:
        reopened.close()


def test_migration_lock_exclusive(temp_duckdb):
    """P5-T4a R21: a second migration lock while held must fail."""
    import pytest

    with temp_duckdb.migration_lock():
        with pytest.raises(RuntimeError, match="lock already held"):
            with temp_duckdb.migration_lock():
                pass
    # released: a fresh lock succeeds
    with temp_duckdb.migration_lock():
        pass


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
