"""P3.6 tests — classification audit/remediation/overlay/telemetry."""
from pathlib import Path

import pandas as pd
import pytest
import yaml

from stock_fundamental.fundamentals.classification import (
    _disposition, apply_remediation, load_equivalence,
    measure_valuation_gate, reclassify)
from stock_fundamental.fundamentals.sector import SectorClassifier
from stock_fundamental.storage.duckdb import DuckDBManager


@pytest.fixture
def db(tmp_path):
    d = DuckDBManager(tmp_path / "t.duckdb")
    yield d
    d.close()


# --- disposition boundaries (v3 spec) ---
def test_disposition_min_usable():
    assert _disposition(2, 1.0, True) == "REVIEW_REQUIRED"  # <3 even at 100%
    assert _disposition(3, 1.0, True) == "MECHANICAL_MAP"


def test_disposition_dominance_boundaries():
    assert _disposition(3, 0.9, True) == "MECHANICAL_MAP"
    assert _disposition(3, 0.9, False) == "NEW_TAXONOMY_CANDIDATE"
    assert _disposition(3, 0.49, True) == "SIC_TOO_BROAD"
    assert _disposition(3, 0.7, True) == "REVIEW_REQUIRED"


# --- effective-dated overlay ---
def test_classify_as_of_effective_from(tmp_path):
    p = tmp_path / "sic.yaml"
    p.write_text(yaml.safe_dump({
        "ranges": [{"start": "1000", "end": "1999", "sector": "Materials"}],
        "peer_groups": {
            "7372": "Application Software",
            "1311": {"name": "Exploration & Production",
                      "effective_from": "2026-10-25"},
        }}))
    clf = SectorClassifier(p)
    # legacy entry: always visible
    assert clf.classify("7372", as_of="2020-01-01")[2] == "Application Software"
    # new entry invisible before effective_from
    assert clf.classify("1311", as_of="2026-10-24") == ("Materials", "Unknown", "Unknown")
    # visible from effective_from
    assert clf.classify("1311", as_of="2026-10-25")[2] == "Exploration & Production"
    assert clf.classify("1311", as_of=None)[2] == "Exploration & Production"
    # lookups honour as_of
    assert clf.lookup_peer_group("1311", as_of="2026-10-01") is None


# --- import / observation store ---
def test_store_observations_duplicate_rejected(db):
    df = pd.DataFrame({
        "ticker": ["AAA", "BBB"], "provider_symbol": ["AAA", "BBB"],
        "source": ["yfinance"] * 2, "sector": ["Technology"] * 2,
        "industry": ["Software - Application"] * 2,
        "quote_type": ["EQUITY"] * 2,
        "observed_at": [pd.Timestamp("2026-10-25")] * 2,
        "batch_id": ["b1"] * 2})
    assert db.store_classification_observations(df) == 2
    with pytest.raises(Exception):
        db.store_classification_observations(df)  # same batch
    obs = db.latest_classification_observations()
    assert len(obs) == 2 and set(obs["provider_symbol"]) == {"AAA", "BBB"}


# --- remediation ---
def _audit_row(sic, dim, disp="MECHANICAL_MAP", resolved="Chemicals",
               dominant="Specialty Chemicals", usable=3, share=1.0):
    r = {"sic": sic}
    for d in ("peer_group", "industry", "sector"):
        r[f"{d}_usable_n"] = usable
        r[f"{d}_dominant"] = dominant
        r[f"{d}_dominance_share"] = share
        r[f"{d}_resolved"] = resolved if d == dim else None
        r[f"{d}_disposition"] = disp if d == dim else "REVIEW_REQUIRED"
    return r


def test_remediation_only_mechanical_and_append_only(tmp_path):
    p = tmp_path / "sic.yaml"
    orig = (
        'ranges:\n  - {start: "1000", end: "1999", sector: Materials}\n'
        '# a comment to preserve\n'
        'industries:\n  "2821": Chemicals\n'
        'peer_groups:\n  "2821": Chemicals\n  "7372": Application Software\n')
    p.write_text(orig)
    audit = pd.DataFrame([
        _audit_row("1311", "peer_group", resolved="Exploration & Production",
                   dominant="Oil & Gas E&P"),
        _audit_row("2821", "peer_group"),      # already mapped -> skip
        _audit_row("9999", "peer_group", disp="REVIEW_REQUIRED"),
    ])
    rep = apply_remediation(audit, p, "2026-10-25")
    assert rep["added_count"] == 1
    assert rep["added"][0]["sic"] == "1311"
    text = p.read_text()
    assert "# a comment to preserve" in text        # comments preserved
    assert '"2821": Chemicals' in text               # existing untouched
    assert 'effective_from: "2026-10-25"' in text
    assert rep["skipped"][0]["reason"] == "already_mapped"
    # resulting classify honours effective_from
    clf = SectorClassifier(p)
    assert clf.classify("1311", as_of="2026-10-24")[2] == "Unknown"
    assert clf.classify("1311", as_of="2026-10-26")[2] == "Exploration & Production"


# --- telemetry ---
def test_valuation_gate_synthetic(db):
    rows = []
    # sector A: 25 rows, 20 scored (80%)
    for i in range(25):
        rows.append(("A%02d" % i, "SecA", "G1",
                     50.0 if i < 20 else None))
    # sector B: 22 rows, 0 scored -> sector fail
    for i in range(22):
        rows.append(("B%02d" % i, "SecB", "G1", None))
    # Unknown sector bucket: 21 rows all scored (>=20 tested)
    for i in range(21):
        rows.append(("U%02d" % i, "Unknown", "G1", 50.0))
    df = pd.DataFrame(rows, columns=[
        "ticker", "sector", "peer_group", "valuation_score"])
    df["analysis_date"] = "2026-10-20"
    df["valuation_evaluated"] = True
    df["methodology_version"] = "P2.0"   # telemetry is version-scoped
    db._con.register("rr", df)
    db._con.execute(
        "INSERT INTO ranking_results (ticker, sector, peer_group, "
        "valuation_score, analysis_date, valuation_evaluated, "
        "methodology_version) SELECT * FROM rr")
    rep = measure_valuation_gate(db, "2026-10-20")
    assert rep["evaluated"] == 68
    assert rep["cond_a_coverage_ge_70"] is False       # 41/68 = 60%
    assert rep["cond_c_sector_floor"] is False       # SecB fails
    assert any(s["sector"] == "Unknown" for s in rep["sector_buckets"])
    assert rep["od4_pass"] is False


def test_gate_nogroup_counts_null_and_unknown(db):
    rows = [("A", "Sec", None, 50.0), ("B", "Sec", "Unknown", 50.0),
            ("C", "Sec", "G2", None)]
    for i in range(17):
        rows.append((f"D{i}", "PG", "G2", 50.0))
    df = pd.DataFrame(rows, columns=[
        "ticker", "sector", "peer_group", "valuation_score"])
    df["analysis_date"] = "2026-10-20"
    df["valuation_evaluated"] = True
    df["methodology_version"] = "P2.0"   # telemetry is version-scoped
    db._con.register("rr", df)
    db._con.execute(
        "INSERT INTO ranking_results (ticker, sector, peer_group, "
        "valuation_score, analysis_date, valuation_evaluated, "
        "methodology_version) SELECT * FROM rr")
    rep = measure_valuation_gate(db, "2026-10-20")
    assert rep["nogroup_share"] == pytest.approx(2 / 20, abs=1e-4)


# --- reclassify ---
def test_reclassify_idempotent(db):
    db._con.execute(
        "INSERT INTO companies VALUES (?,?,?,?,?,?,?,?,?,?)",
        ["TST", "1", "T Co", "NYSE", "7372", "Unknown", "Unknown",
         "Unknown", "x", True])
    changed = reclassify(db)
    assert changed["peer_group"] == 1
    again = reclassify(db)
    assert again == {"sector": 0, "industry": 0, "peer_group": 0}
    row = db.query_df(
        "SELECT sector, industry, peer_group FROM companies WHERE ticker='TST'")
    assert row.iloc[0]["peer_group"] == "Application Software"
