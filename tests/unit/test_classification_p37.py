"""P3.7 tests — consolidated classification adoption (methodology P2.0)."""
import pandas as pd
import pytest

from stock_fundamental.fundamentals.classification import (
    _canon, load_taxonomy, p2_labels)
from stock_fundamental.storage.duckdb import DuckDBManager


@pytest.fixture
def db(tmp_path):
    d = DuckDBManager(tmp_path / "t.duckdb")
    yield d
    d.close()


def _obs(ticker, batch, sector="Technology", industry="Software - Application",
         eligible=True, observed="2026-10-26"):
    return {"ticker": ticker, "provider_symbol": ticker,
            "source": "consolidated", "sector": sector,
            "industry": industry, "quote_type": "EQUITY",
            "observed_at": pd.Timestamp(observed), "batch_id": batch,
            "sector_conflict_disposition": "AGREE",
            "industry_conflict_disposition": "AGREE",
            "sector_winning_source": "both",
            "industry_winning_source": "both",
            "eligible": eligible}


# --- taxonomy contract / alias normalization ---
def test_alias_canonicalization():
    tax = load_taxonomy()
    assert _canon("Financial Services", tax["sector_aliases"]) == "Financial"
    assert _canon("Technology", tax["sector_aliases"]) == "Technology"
    assert _canon(None, tax["sector_aliases"]) is None
    assert "Financial" in tax["sector_vocabulary"]
    assert "Financial Services" not in tax["sector_vocabulary"]


# --- eligibility semantics (round-3 pinned) ---
def test_p2_resolver_eligible_observation(db):
    db.store_classification_observations(pd.DataFrame([
        _obs("AAA", "b1")]))
    lab = p2_labels(db, ["AAA", "NOPE"], "2026-10-26")
    assert lab["AAA"] == ("Technology", "Software - Application")
    assert lab["NOPE"] == ("Unknown", "Unknown")


def test_p2_resolver_ineligible_first_observation(db):
    db.store_classification_observations(pd.DataFrame([
        _obs("AAA", "b1", eligible=False)]))
    lab = p2_labels(db, ["AAA"], "2026-10-26")
    assert lab["AAA"] == ("Unknown", "Unknown")


def test_p2_resolver_eligible_to_ineligible_transition(db):
    db.store_classification_observations(pd.DataFrame([
        _obs("AAA", "b1", observed="2026-10-25")]))
    db.store_classification_observations(pd.DataFrame([
        _obs("AAA", "b2", eligible=False, observed="2026-10-26")]))
    lab = p2_labels(db, ["AAA"], "2026-10-26")
    # latest ≤ D is ineligible → fail closed; no fallback to older eligible
    assert lab["AAA"] == ("Unknown", "Unknown")


def test_p2_resolver_ineligible_then_recovery(db):
    db.store_classification_observations(pd.DataFrame([
        _obs("AAA", "b1", eligible=False, observed="2026-10-25")]))
    db.store_classification_observations(pd.DataFrame([
        _obs("AAA", "b2", observed="2026-10-26")]))
    lab = p2_labels(db, ["AAA"], "2026-10-26")
    assert lab["AAA"] == ("Technology", "Software - Application")


def test_p2_resolver_as_of_before_observation(db):
    db.store_classification_observations(pd.DataFrame([
        _obs("AAA", "b1", observed="2026-10-26")]))
    lab = p2_labels(db, ["AAA"], "2026-10-25")
    assert lab["AAA"] == ("Unknown", "Unknown")


# --- write-path version coexistence ---
def test_ranking_results_version_scoped_delete(db):
    for v in ("P1.0", "P2.0"):
        db._con.register("rr", pd.DataFrame({
            "ticker": ["AAA"], "analysis_date": ["2026-10-26"],
            "methodology_version": [v], "composite_score": [50.0]}))
        db._con.execute(
            "INSERT INTO ranking_results (ticker, analysis_date, "
            "methodology_version, composite_score) SELECT * FROM rr")
    # simulate the P2.0-scoped delete in scorer.store_ranking
    db._con.execute(
        "DELETE FROM ranking_results WHERE analysis_date=? AND "
        "methodology_version=?", ["2026-10-26", "P2.0"])
    left = db.query_df("SELECT methodology_version FROM ranking_results")
    assert left["methodology_version"].tolist() == ["P1.0"]
    # reverse direction: P1.0-scoped delete leaves P2.0 intact
    db._con.execute(
        "INSERT INTO ranking_results (ticker, analysis_date, "
        "methodology_version, composite_score) "
        "VALUES ('AAA','2026-10-26','P2.0',50.0)")
    db._con.execute(
        "DELETE FROM ranking_results WHERE analysis_date=? AND "
        "methodology_version=?", ["2026-10-26", "P1.0"])
    left = db.query_df("SELECT methodology_version FROM ranking_results")
    assert left["methodology_version"].tolist() == ["P2.0"]


def test_historical_scores_version_scoped_delete(db):
    for v in ("P1.0", "P2.0"):
        df = pd.DataFrame({
            "ticker": ["AAA"], "snapshot_date": ["2026-10-26"],
            "methodology_version": [v], "composite_score": [50.0],
            "growth_score": [0.0], "profitability_score": [0.0],
            "cash_generation_score": [0.0], "balance_sheet_score": [0.0],
            "shareholder_quality_score": [0.0], "stability_score": [0.0],
            "data_quality_score": [0.0], "snapshot_observation_count": [1]})
        db._con.register("h", df)
        cols = ", ".join(df.columns)
        db._con.execute(
            "DELETE FROM historical_scores WHERE snapshot_date IN (?) "
            "AND methodology_version = ?", ["2026-10-26", v])
        db._con.execute(
            f"INSERT INTO historical_scores ({cols}) SELECT * FROM h")
    n = db.query_df(
        "SELECT methodology_version, COUNT(*) n FROM historical_scores "
        "GROUP BY 1 ORDER BY 1")
    assert n.set_index("methodology_version")["n"].to_dict() == {
        "P1.0": 1, "P2.0": 1}
