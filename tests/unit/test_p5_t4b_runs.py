"""P5-T4b: run lifecycle, run-scoped writes, default-reader views (R22–R27)."""
from datetime import date

import pandas as pd
import pytest

from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.storage.runs import (
    RunManager, fact_identity_key, fact_keys_digest,
)

D = date(2026, 12, 13)


@pytest.fixture
def db(tmp_path):
    mgr = DuckDBManager(tmp_path / "t.duckdb")
    yield mgr
    mgr.close()


def _metric_row(db, run_id, ticker="A", name="revenue", d=D):
    db._con.execute(
        "INSERT INTO fundamental_metrics (ticker, metric_name, analysis_date, "
        "run_id) VALUES (?, ?, ?, ?)", [ticker, name, d, run_id])


def _rank_row(db, run_id, ticker="A", d=D, ver="P2.0"):
    db._con.execute(
        "INSERT INTO ranking_results (ticker, analysis_date, "
        "methodology_version, run_id) VALUES (?, ?, ?, ?)",
        [ticker, d, ver, run_id])


def test_lifecycle_running_to_completed(db):
    rm = RunManager(db)
    rid = rm.begin(D, "P2.0", source="test")
    _metric_row(db, rid); _rank_row(db, rid)
    rm.complete(rid)
    status = db._con.execute(
        "SELECT status FROM runs WHERE run_id=?", [rid]).fetchone()[0]
    assert status == "completed"
    # completed is terminal for complete()
    with pytest.raises(ValueError):
        rm.complete(rid)


def test_fail_marks_failed_not_published(db):
    rm = RunManager(db)
    rid = rm.begin(D, "P2.0", source="test")
    _rank_row(db, rid)
    rm.fail(rid, "boom")
    row = db._con.execute(
        "SELECT status, error_summary FROM runs WHERE run_id=?", [rid]
    ).fetchone()
    assert row[0] == "failed" and "boom" in row[1]
    assert db.query_df(
        "SELECT * FROM ranking_results_default").empty


def test_complete_requires_outputs(db):
    rm = RunManager(db)
    rid = rm.begin(D, "P2.0", source="test")
    _metric_row(db, rid)  # no ranking rows
    with pytest.raises(RuntimeError):
        rm.complete(rid)  # default requires metrics+ranking
    assert db._con.execute(
        "SELECT status FROM runs WHERE run_id=?", [rid]).fetchone()[0] == "failed"


def test_supersede_atomic_preserves_outputs(db):
    rm = RunManager(db)
    r1 = rm.begin(D, "P2.0", source="test")
    _metric_row(db, r1, name="revenue"); _rank_row(db, r1)
    rm.complete(r1)

    r2 = rm.begin(D, "P2.0", source="test")
    _metric_row(db, r2, name="ebitda"); _rank_row(db, r2)
    rm.complete(r2)

    statuses = {r[0]: r[1] for r in db._con.execute(
        "SELECT run_id, status FROM runs").fetchall()}
    assert statuses[r1] == "superseded" and statuses[r2] == "completed"
    # superseded run's rows are preserved, but hidden from the default view
    assert db._con.execute(
        "SELECT COUNT(*) FROM fundamental_metrics WHERE run_id=?", [r1]
    ).fetchone()[0] == 1
    visible = db.query_df("SELECT metric_name FROM fundamental_metrics_default")
    assert visible["metric_name"].tolist() == ["ebitda"]


def test_default_view_legacy_fallback_per_date(db):
    rm = RunManager(db)
    # completed run on D hides that date's legacy rows
    legacy_d = rm.synthesize_legacy(D, "P1.0")
    _rank_row(db, legacy_d, ticker="OLD", ver="P1.0")
    rid = rm.begin(D, "P2.0", source="test")
    _metric_row(db, rid); _rank_row(db, rid, ticker="NEW")
    rm.complete(rid)
    vis = db.query_df("SELECT ticker FROM ranking_results_default "
                      "WHERE analysis_date=?", [str(D)])
    assert vis["ticker"].tolist() == ["NEW"]
    # legacy-only date remains visible (no completed run covers it)
    d2 = date(2026, 1, 1)
    l2 = rm.synthesize_legacy(d2, "P1.0")
    _rank_row(db, l2, ticker="L2", d=d2, ver="P1.0")
    vis2 = db.query_df("SELECT ticker FROM ranking_results_default "
                       "WHERE analysis_date=?", [str(d2)])
    assert vis2["ticker"].tolist() == ["L2"]


def test_synthesize_legacy_deterministic(db):
    rm = RunManager(db)
    a = rm.synthesize_legacy(D, "P2.0")
    b = rm.synthesize_legacy(D, "P2.0")
    assert a == b
    assert db._con.execute(
        "SELECT status FROM runs WHERE run_id=?", [a]).fetchone()[0] \
        == "legacy_unverified"


def test_manifest_digest_deterministic(db):
    rm = RunManager(db)
    rid = rm.begin(D, "P2.0", source="test")
    _metric_row(db, rid); _rank_row(db, rid)
    out = rm.complete(rid, manifest={"a": 1}, fact_keys=["b", "a"])
    digest = db._con.execute(
        "SELECT digest FROM run_manifest WHERE run_id=?", [rid]).fetchone()[0]
    assert digest == out["digest"]
    # same fact key set -> same digest regardless of order
    assert fact_keys_digest(["a", "b"]) == fact_keys_digest(["b", "a"])
    blob = db._con.execute(
        "SELECT fact_keys_blob FROM run_manifest WHERE run_id=?", [rid]
    ).fetchone()[0]
    assert blob is not None


def test_fact_identity_key_excludes_value():
    row = pd.Series({"cik": "1", "concept": "Revenue", "metric_name": "revenue",
                     "unit": "USD", "accn": "a", "fy": 2025, "fp": "FY",
                     "form": "10-K", "filed": "2026-01-01", "frame": "",
                     "start_date": "2025-01-01", "end_date": "2025-12-31",
                     "instant_date": None, "value": 1.0})
    k1 = fact_identity_key(row)
    row2 = row.copy(); row2["value"] = 2.0
    k3 = fact_identity_key(row2)
    # identity part equal, content digest differs
    assert k1.split("|sha:")[0] == k3.split("|sha:")[0]
    assert k1 != k3


def test_run_scoped_delete_in_store(db, monkeypatch):
    """A run-scoped store() deletes only its own run's rows for that date."""
    from stock_fundamental.fundamentals.metrics import MetricsEngine
    rm = RunManager(db)
    r_old = rm.begin(D, "P2.0", source="test")
    _metric_row(db, r_old, name="stale")
    rm.synthesize_legacy  # noqa
    db._con.execute("UPDATE runs SET status='completed' WHERE run_id=?", [r_old])

    eng = MetricsEngine(db)
    df = pd.DataFrame([{"cik": "0001", "ticker": "B",
                        "available_date": D, "revenue": 1.0, "fy": 2025}])
    r_new = rm.begin(D, "P2.0", source="test")
    monkeypatch.setattr(eng, "_persist_selection_evidence", lambda *a: None)
    eng.store(df, D, run_id=r_new)
    names = sorted(r[0] for r in db._con.execute(
        "SELECT metric_name FROM fundamental_metrics WHERE analysis_date=?",
        [D]).fetchall())
    assert names == ["fy", "revenue", "stale"]  # old run's rows survived


def test_run_universe_and_reference_persisted(db):
    rm = RunManager(db)
    rid = rm.begin(D, "P2.0", source="test")
    _metric_row(db, rid); _rank_row(db, rid)
    rm.complete(
        rid,
        universe=["A", "B"],
        reference=[{"factor": "pe", "lower": 1.0, "upper": 50.0,
                    "reference_blob": "{\"n\":2}"}],
    )
    assert sorted(r[0] for r in db._con.execute(
        "SELECT ticker FROM run_universe WHERE run_id=?", [rid]).fetchall()
    ) == ["A", "B"]
    ref = db.query_df("SELECT factor, lower, upper FROM run_reference "
                      "WHERE run_id=?", [rid])
    assert ref.iloc[0]["factor"] == "pe" and ref.iloc[0]["upper"] == 50.0
