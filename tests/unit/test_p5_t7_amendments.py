"""P5-T7: fact status (R42/R45), amendment links (R43/R44),
metric_components (R47), per-cik shares delete + reconcile (R48),
write-once artifacts (R49)."""
from datetime import date

import pandas as pd
import pytest

from stock_fundamental.config.loader import load_app_config
from stock_fundamental.fundamentals.metrics import MetricsEngine
from stock_fundamental.ingestion.amendments import build_amendment_links
from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.valuation.normalize import (
    persist_shares_outstanding, reconcile_shares_coverage,
)


CIK = "0000000001"


@pytest.fixture
def db(tmp_path):
    mgr = DuckDBManager(tmp_path / "t.duckdb")
    yield mgr
    mgr.close()


def _fact(accn, value, *, metric="revenue", cik=CIK, ticker="T"):
    return {
        "cik": cik, "ticker": ticker, "metric_name": metric,
        "concept": "us-gaap:Revenues", "unit": "USD", "value": value,
        "start_date": "2025-01-01", "end_date": "2025-12-31",
        "instant_date": None, "fy": 2025, "fp": "FY", "form": "10-K",
        "filed": "2026-01-10", "frame": None, "accn": accn,
    }


def _ident(db, row_dict):
    df = pd.DataFrame([row_dict])
    slot = df["concept"].fillna("").astype(str) + "|" + df["metric_name"].fillna("").astype(str)
    return DuckDBManager._fact_idents(df, slot).iloc[0]


def test_withdrawn_requires_evidence(db):
    with pytest.raises(ValueError):
        db.record_fact_status("normalized_facts", CIK, "k", "withdrawn")
    with pytest.raises(ValueError):
        db.record_fact_status("normalized_facts", CIK, "k", "withdrawn",
                              evidence="x")  # no reason
    db.record_fact_status("normalized_facts", CIK, "k", "withdrawn",
                          evidence="adjudication:X", reason="SUPERSEDED")
    assert "k" in db.withdrawn_identities("normalized_facts")


def test_latest_status_record_wins(db):
    db.record_fact_status("normalized_facts", CIK, "k", "withdrawn",
                          evidence="e", reason="r")
    db.record_fact_status("normalized_facts", CIK, "k", "restated",
                          recorded_at=pd.Timestamp("2100-01-01"))
    assert "k" not in db.withdrawn_identities("normalized_facts")


def test_load_facts_excludes_withdrawn(db):
    db.insert_company("T", CIK, "T Co", "NMS", "3571", "Tech", "Ind")
    f_wd, f_ok = _fact("a1", 1.0), _fact("a2", 2.0)
    f_ok["filed"] = "2026-01-11"
    db.insert_normalized_facts([f_wd, f_ok])
    db.record_fact_status("normalized_facts", CIK, _ident(db, f_wd),
                          "withdrawn", evidence="adj", reason="restated")
    eng = MetricsEngine(db, app_config=load_app_config(),
                        analysis_date=date(2026, 2, 1))
    facts = eng.facts
    assert set(facts["accn"]) == {"a2"}


def test_amendment_links(db):
    db.insert_filings(CIK, [
        {"accession_number": "o1", "form": "10-K", "filing_date": "2026-03-01",
         "report_date": "2025-12-31", "acceptance_datetime": None,
         "primary_document": "a.htm"},
        {"accession_number": "o2", "form": "10-K", "filing_date": "2026-03-02",
         "report_date": "2025-12-31", "acceptance_datetime": None,
         "primary_document": "b.htm"},
        {"accession_number": "a1", "form": "10-K/A", "filing_date": "2026-05-01",
         "report_date": "2025-12-31", "acceptance_datetime": None,
         "primary_document": "c.htm"},
    ])
    rep = build_amendment_links(db)
    assert rep["amendments"] == 1 and rep["links"] == 2
    rows = db.query_df("SELECT * FROM amendment_links")
    assert set(rows["amended_accn"]) == {"o1", "o2"}
    assert set(rows["confidence"]) == {"ambiguous"}
    # idempotent rerun
    assert build_amendment_links(db)["links"] == 0


def test_amendment_scope_heuristic(db):
    db.insert_filings(CIK, [
        {"accession_number": "o1", "form": "10-K", "filing_date": "2026-03-01",
         "report_date": "2025-12-31", "acceptance_datetime": None,
         "primary_document": "a.htm"},
        {"accession_number": "a1", "form": "10-K/A", "filing_date": "2026-05-01",
         "report_date": "2025-12-31", "acceptance_datetime": None,
         "primary_document": "c.htm"},
    ])
    for i in range(4):  # original: 4 concepts; amendment: 1 -> partial
        db.insert_normalized_facts([_fact("o1", float(i), metric=f"m{i}")])
    db.insert_normalized_facts([_fact("a1", 9.0)])
    build_amendment_links(db)
    scope = db.query_df("SELECT amendment_scope FROM amendment_links").iloc[0, 0]
    assert scope == "partial"


def test_metric_components_persisted(db):
    db.insert_company("T", CIK, "T Co", "NMS", "3571", "Tech", "Ind")
    facts = [
        _fact("a1", 100.0),
        {"cik": CIK, "ticker": "T", "metric_name": "current_assets",
         "concept": "us-gaap:AssetsCurrent", "unit": "USD", "value": 200.0,
         "start_date": None, "end_date": None, "instant_date": "2025-12-31",
         "fy": 2025, "fp": "FY", "form": "10-K", "filed": "2026-01-10",
         "frame": None, "accn": "a1"},
        {"cik": CIK, "ticker": "T", "metric_name": "current_liabilities",
         "concept": "us-gaap:LiabilitiesCurrent", "unit": "USD", "value": 100.0,
         "start_date": None, "end_date": None, "instant_date": "2025-12-31",
         "fy": 2025, "fp": "FY", "form": "10-K", "filed": "2026-01-10",
         "frame": None, "accn": "a1"},
    ]
    db.insert_normalized_facts(facts)
    eng = MetricsEngine(db, app_config=load_app_config(),
                        analysis_date=date(2026, 2, 1))
    metrics = eng.calculate()
    eng.store(metrics, date(2026, 2, 1), run_id="r1")
    comps = db.query_df("SELECT * FROM metric_components WHERE run_id='r1'")
    assert not comps.empty
    cr = comps[comps["metric_name"] == "current_ratio"]
    assert set(cr["component_metric"]) == {"current_assets",
                                           "current_liabilities"}
    assert set(cr["component_accn"]) == {"a1"}


def test_shares_scoped_delete(db):
    db.insert_normalized_facts([
        _fact("a1", 1.0, metric="shares_outstanding", cik="C1"),
        _fact("a2", 2.0, metric="shares_outstanding", cik="C2"),
    ])
    # rebuild only C1 — C2's row must survive
    persist_shares_outstanding(
        db, [{"cik": "C1", "ticker": "T1", "metric_name": "shares_outstanding",
              "concept": "x", "unit": "shares", "value": 5.0,
              "start_date": None, "end_date": None, "instant_date": "2025-12-31",
              "fy": None, "fp": "FY", "form": "10-K", "filed": "2026-01-10",
              "frame": None, "accn": "a9"}],
        processed_ciks={"C1"})
    rows = db.query_df(
        "SELECT cik, value FROM normalized_facts "
        "WHERE metric_name='shares_outstanding' ORDER BY cik")
    assert rows.to_dict("records") == [
        {"cik": "C1", "value": 5.0}, {"cik": "C2", "value": 2.0}]


def test_shares_reconcile_reports_gaps(db):
    db.insert_normalized_facts([
        _fact("a1", 1.0, metric="shares_outstanding", cik="C1")])
    rep = reconcile_shares_coverage(db)
    assert rep["normalized_ciks"] == 1 and rep["covered_by_sec"] == 0
    assert rep["gap_ciks"] == ["C1"]


def test_artifact_write_once(db):
    assert db.register_artifact("id1", "c1", "companyfacts", "cf/c1", "h1")
    assert not db.register_artifact("id2", "c1", "companyfacts", "cf/c1", "h2")
    row = db.query_df("SELECT artifact_id, sha256 FROM raw_artifacts").iloc[0]
    assert row["artifact_id"] == "id1" and row["sha256"] == "h1"


def test_artifact_write_once_db_enforced(db):
    """R49/AC21: storage_key carries a UNIQUE constraint — a concurrent
    registration that races past the existence check is rejected at the
    database level (and register_artifact maps it to False), leaving the
    original artifact row intact."""
    import duckdb as _duckdb
    assert db.register_artifact("id1", "c1", "companyfacts", "cf/c1", "h1")
    # Bypass register_artifact's existence check, as a racing writer would.
    with pytest.raises(_duckdb.ConstraintException):
        db._con.execute(
            "INSERT INTO raw_artifacts (artifact_id, cik, endpoint, "
            "retrieved_at, sha256, storage_key) "
            "VALUES ('id9', 'c1', 'companyfacts', now(), 'h9', 'cf/c1')")
    # Through the API, a losing race returns False (original intact).
    assert not db.register_artifact("id9", "c1", "companyfacts", "cf/c1", "h9")
    rows = db.query_df("SELECT artifact_id, sha256 FROM raw_artifacts")
    assert len(rows) == 1
    assert rows.iloc[0]["artifact_id"] == "id1" and rows.iloc[0]["sha256"] == "h1"
