"""P5-T6: bitemporal membership (R36–R38) + score-type separation (R41)."""
from datetime import date, datetime

import pandas as pd
import pytest

from stock_fundamental.config.loader import load_app_config, load_ranking_config
from stock_fundamental.fundamentals.metrics import MetricsEngine
from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.storage.membership import (
    members_at, record_membership_snapshot,
)
from stock_fundamental.ranking.historical import reconstruct_pit_strict


D = date(2026, 1, 15)


@pytest.fixture
def db(tmp_path):
    mgr = DuckDBManager(tmp_path / "t.duckdb")
    yield mgr
    mgr.close()


def test_snapshot_add_remove_reentry(db):
    record_membership_snapshot(db, {"A", "B"}, date(2026, 1, 1),
                               recorded_at=datetime(2026, 1, 1))
    record_membership_snapshot(db, {"A"}, date(2026, 2, 1),
                               recorded_at=datetime(2026, 2, 1))
    # B removed
    assert "B" not in members_at(db, date(2026, 2, 2))
    assert "B" in members_at(db, date(2026, 1, 15))
    # re-entry opens a NEW interval
    record_membership_snapshot(db, {"A", "B"}, date(2026, 3, 1),
                               recorded_at=datetime(2026, 3, 1))
    b_rows = db._con.execute(
        "SELECT valid_from, valid_to FROM company_membership "
        "WHERE ticker='B' ORDER BY valid_from").fetchall()
    assert len(b_rows) == 2 and b_rows[0][1] is not None and b_rows[1][1] is None
    assert members_at(db, date(2026, 3, 2))["B"] == "verified"


def test_members_at_knowledge_time_bound(db):
    # interval recorded AFTER the query date must not resolve
    record_membership_snapshot(db, {"A"}, date(2026, 1, 1),
                               recorded_at=datetime(2026, 6, 1))
    assert "A" not in members_at(db, date(2026, 3, 1))
    assert "A" in members_at(db, date(2026, 7, 1))


def test_overlap_precedence_verified_beats_reconstructed(db):
    db._con.execute(
        "INSERT INTO company_membership VALUES "
        "('A', '2026-01-01', NULL, '2026-01-01', 'reconstructed', 'x'),"
        "('A', '2026-02-01', NULL, '2026-01-02', 'verified', 'y')")
    # overlapping: verified interval wins regardless of valid_from recency
    assert members_at(db, date(2026, 3, 1))["A"] == "verified"


def test_pit_strict_labels_and_membership_filter(db):
    """pit_strict scores only members@T; rows carry score_type + label."""
    cik, tkr = "0000000001", "MEM"
    db.insert_company(tkr, cik, "Member Co", "NMS", "3571", "Tech", "Ind")
    db.insert_company("NON", "0000000002", "Non Co", "NMS", "3571", "Tech", "Ind")
    facts = []
    for c, t in ((cik, tkr), ("0000000002", "NON")):
        facts += [
            {"cik": c, "ticker": t, "metric_name": "revenue",
             "concept": "Revenue", "unit": "USD", "value": 100.0,
             "start_date": "2025-01-01", "end_date": "2025-12-31",
             "instant_date": None, "fy": 2025, "fp": "FY", "form": "10-K",
             "filed": "2026-01-10", "frame": None, "accn": "a1"},
            {"cik": c, "ticker": t, "metric_name": "current_assets",
             "concept": "AssetsCurrent", "unit": "USD", "value": 200.0,
             "start_date": None, "end_date": None, "instant_date": "2025-12-31",
             "fy": 2025, "fp": "FY", "form": "10-K",
             "filed": "2026-01-10", "frame": None, "accn": "a1"},
            {"cik": c, "ticker": t, "metric_name": "current_liabilities",
             "concept": "LiabilitiesCurrent", "unit": "USD", "value": 100.0,
             "start_date": None, "end_date": None, "instant_date": "2025-12-31",
             "fy": 2025, "fp": "FY", "form": "10-K",
             "filed": "2026-01-10", "frame": None, "accn": "a1"},
        ]
    db.insert_normalized_facts(facts)
    record_membership_snapshot(db, {tkr}, date(2026, 1, 1),
                               recorded_at=datetime(2026, 1, 1),
                               confidence="verified")

    cfg = load_ranking_config()
    app = load_app_config()
    out = reconstruct_pit_strict(
        db, date(2026, 3, 1), cfg, app, snapshot_dates=[date(2026, 2, 1)])
    assert not out.empty
    assert set(out["ticker"]) == {tkr}  # NON filtered by membership
    assert set(out["score_type"]) == {"pit_strict"}
    assert set(out["membership_label"]) == {"verified"}


def test_pit_strict_unknown_when_no_membership(db):
    cik, tkr = "0000000001", "UNK"
    db.insert_company(tkr, cik, "U Co", "NMS", "3571", "Tech", "Ind")
    db.insert_normalized_facts([
        {"cik": cik, "ticker": tkr, "metric_name": "revenue",
         "concept": "Revenue", "unit": "USD", "value": 100.0,
         "start_date": "2025-01-01", "end_date": "2025-12-31",
         "instant_date": None, "fy": 2025, "fp": "FY", "form": "10-K",
         "filed": "2026-01-10", "frame": None, "accn": "a1"},
        {"cik": cik, "ticker": tkr, "metric_name": "current_assets",
         "concept": "AssetsCurrent", "unit": "USD", "value": 200.0,
         "start_date": None, "end_date": None, "instant_date": "2025-12-31",
         "fy": 2025, "fp": "FY", "form": "10-K",
         "filed": "2026-01-10", "frame": None, "accn": "a1"},
        {"cik": cik, "ticker": tkr, "metric_name": "current_liabilities",
         "concept": "LiabilitiesCurrent", "unit": "USD", "value": 100.0,
         "start_date": None, "end_date": None, "instant_date": "2025-12-31",
         "fy": 2025, "fp": "FY", "form": "10-K",
         "filed": "2026-01-10", "frame": None, "accn": "a1"},
    ])
    cfg = load_ranking_config(); app = load_app_config()
    out = reconstruct_pit_strict(
        db, date(2026, 3, 1), cfg, app, snapshot_dates=[date(2026, 2, 1)])
    assert not out.empty  # unrestricted fallback
    assert set(out["membership_label"]) == {"unknown"}


def test_score_type_coexistence(db):
    """pit_strict + comparability coexist for same (ticker, snap, mv)."""
    rows = pd.DataFrame([
        {"ticker": "A", "snapshot_date": date(2026, 1, 1),
         "methodology_version": "P2.0", "composite_score": 50.0,
         "score_type": "comparability"},
        {"ticker": "A", "snapshot_date": date(2026, 1, 1),
         "methodology_version": "P2.0", "composite_score": 60.0,
         "score_type": "pit_strict"},
    ])
    db.store_historical_scores(rows)
    got = db.query_df(
        "SELECT score_type, composite_score FROM historical_scores "
        "ORDER BY score_type")
    assert got["score_type"].tolist() == ["comparability", "pit_strict"]
    assert got["composite_score"].tolist() == [50.0, 60.0]


def test_comparability_path_labels(db):
    """store_historical_scores defaults score_type to comparability."""
    rows = pd.DataFrame([{
        "ticker": "A", "snapshot_date": date(2026, 1, 1),
        "methodology_version": "P2.0", "composite_score": 50.0}])
    db.store_historical_scores(rows)
    st = db._con.execute(
        "SELECT score_type FROM historical_scores").fetchone()[0]
    assert st == "comparability"
