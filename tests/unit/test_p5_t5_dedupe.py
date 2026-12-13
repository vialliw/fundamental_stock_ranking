"""P5-T5: idempotent ingestion + fact identity (R31-R34) and the staged
dedupe migration (R35/R28-R30)."""
import duckdb
import pandas as pd


def _fact(cik="C1", ticker="T", metric="revenue", concept="us-gaap:Rev",
          unit="USD", value=100.0, accn="A1", start="2024-01-01",
          end="2024-12-31", instant=None, fy=2024, fp="FY", form="10-K",
          filed="2025-03-01", frame=None):
    return {"cik": cik, "ticker": ticker, "metric_name": metric,
            "concept": concept, "unit": unit, "value": value,
            "start_date": start, "end_date": end, "instant_date": instant,
            "fy": fy, "fp": fp, "form": form, "filed": filed,
            "frame": frame, "accn": accn}


def test_identical_reingest_inserts_zero(temp_duckdb):
    stats1 = temp_duckdb.insert_normalized_facts([_fact()])
    stats2 = temp_duckdb.insert_normalized_facts([_fact()])
    assert stats1["inserted"] == 1
    assert stats2["inserted"] == 0 and stats2["skipped_identical"] == 1
    assert temp_duckdb.query_df(
        "SELECT COUNT(*) c FROM normalized_facts")["c"].iloc[0] == 1


def test_same_identity_different_value_is_quarantined(temp_duckdb):
    temp_duckdb.insert_normalized_facts([_fact(value=100.0)])
    stats = temp_duckdb.insert_normalized_facts([_fact(value=200.0)])
    assert stats["inserted"] == 0 and stats["conflicts"] == 1
    rows = temp_duckdb.query_df("SELECT value FROM normalized_facts")
    assert rows["value"].tolist() == [100.0]  # original preserved
    conf = temp_duckdb.query_df(
        "SELECT field, existing_value, incoming_value FROM fact_conflicts")
    assert len(conf) == 1
    assert conf.iloc[0]["existing_value"] == "100.0"
    assert conf.iloc[0]["incoming_value"] == "200.0"


def test_ticker_not_in_identity_share_class_collapses(temp_duckdb):
    """R31: ticker is NOT part of fact identity — two share classes of one
    cik emit the same fact; the second is an identical-content skip."""
    temp_duckdb.insert_normalized_facts([_fact(ticker="GOOG")])
    stats = temp_duckdb.insert_normalized_facts([_fact(ticker="GOOGL")])
    assert stats["inserted"] == 0 and stats["skipped_identical"] == 1
    assert temp_duckdb.query_df(
        "SELECT COUNT(*) c FROM normalized_facts")["c"].iloc[0] == 1


def test_different_period_is_different_identity(temp_duckdb):
    temp_duckdb.insert_normalized_facts([_fact(start="2024-01-01", end="2024-12-31")])
    stats = temp_duckdb.insert_normalized_facts([_fact(start="2024-04-01", end="2024-12-31")])
    assert stats["inserted"] == 1
    assert temp_duckdb.query_df(
        "SELECT COUNT(*) c FROM normalized_facts")["c"].iloc[0] == 2


def test_shuffled_batch_same_result(temp_duckdb):
    """AC14-style: batch content, not arrival order, determines the outcome."""
    rows = [_fact(accn="A1", value=1.0), _fact(accn="A2", value=2.0),
            _fact(accn="A3", value=3.0)]
    s1 = temp_duckdb.insert_normalized_facts(rows)
    assert s1["inserted"] == 3
    s2 = temp_duckdb.insert_normalized_facts(list(reversed(rows)))
    assert s2["inserted"] == 0 and s2["skipped_identical"] == 3


def test_dedupe_migration_smoke(tmp_path):
    """R35/R28-R30: staged SELECT DISTINCT swap preserves every distinct
    identity and removes exact duplicates."""
    db_path = str(tmp_path / "dedupe_test.duckdb")
    con = duckdb.connect(db_path)
    con.execute("""
        CREATE TABLE normalized_facts AS SELECT * FROM (
          VALUES
            ('C1','T','revenue','us-gaap:Rev','USD',100.0,
             DATE '2024-01-01',DATE '2024-12-31',NULL::DATE,2024,'FY','10-K',
             DATE '2025-03-01',NULL,'A1'),
            ('C1','T','revenue','us-gaap:Rev','USD',100.0,
             DATE '2024-01-01',DATE '2024-12-31',NULL::DATE,2024,'FY','10-K',
             DATE '2025-03-01',NULL,'A1'),
            ('C1','T','revenue','us-gaap:Rev','USD',100.0,
             DATE '2024-01-01',DATE '2024-12-31',NULL::DATE,2024,'FY','10-K',
             DATE '2025-03-01',NULL,'A1'),
            ('C1','T','revenue','us-gaap:Rev','USD',150.0,
             DATE '2024-01-01',DATE '2024-12-31',NULL::DATE,2024,'FY','10-K/A',
             DATE '2025-05-01',NULL,'A2')
        ) AS t(cik,ticker,metric_name,concept,unit,value,start_date,end_date,
               instant_date,fy,fp,form,filed,frame,accn)
    """)
    con.close()

    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "dedupe_facts",
        Path(__file__).parent.parent.parent / "scripts" / "dedupe_facts.py",
    )
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    con = duckdb.connect(db_path)
    mig.run(con, "normalized_facts", mig.TABLES["normalized_facts"])
    n = con.execute("SELECT COUNT(*) FROM normalized_facts").fetchone()[0]
    distinct = con.execute(
        "SELECT COUNT(*) FROM (SELECT DISTINCT * FROM normalized_facts)"
    ).fetchone()[0]
    con.close()
    assert n == 2 and distinct == 2
