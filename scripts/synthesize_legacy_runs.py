"""P5-T4b R24: assign run_id to all pre-run-schema rows via synthesized
legacy_unverified runs.

- fundamental_metrics / ranking_results: one legacy run per analysis_date
  (methodology_version taken from the ranking row, else 'legacy').
- historical_scores: one legacy run per methodology_version (reconstruction
  runs span snapshot dates; analysis_date left NULL).

Idempotent: NULL-run_id rows only; synthesized run ids are deterministic.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.storage.runs import RunManager, LEGACY

DB = sys.argv[1] if len(sys.argv) > 1 else "data/fundamentals.duckdb"

_db = DuckDBManager(DB)  # _init applies the run-schema DDL first
con = _db._con
rm = RunManager(_db)

dates = [r[0] for r in con.execute(
    "SELECT DISTINCT analysis_date FROM ("
    "  SELECT analysis_date FROM fundamental_metrics WHERE run_id IS NULL "
    "  UNION SELECT analysis_date FROM ranking_results WHERE run_id IS NULL"
    ") ORDER BY 1").fetchall()]
print(f"legacy metric snapshots: {len(dates)}")
for d in dates:
    ver = con.execute(
        "SELECT methodology_version FROM ranking_results "
        "WHERE analysis_date = ? AND run_id IS NULL LIMIT 1", [d]).fetchone()
    mv = ver[0] if ver and ver[0] else "legacy"
    rid = rm.synthesize_legacy(d, mv)
    con.execute("UPDATE fundamental_metrics SET run_id=? "
                "WHERE analysis_date=? AND run_id IS NULL", [rid, d])
    con.execute("UPDATE ranking_results SET run_id=? "
                "WHERE analysis_date=? AND run_id IS NULL", [rid, d])
    print(f"  {d} -> {rid}")

mvs = [r[0] for r in con.execute(
    "SELECT DISTINCT methodology_version FROM historical_scores "
    "WHERE run_id IS NULL").fetchall()]
for mv in mvs:
    rid = f"legacy-hist-{mv or 'legacy'}"
    existing = con.execute("SELECT 1 FROM runs WHERE run_id=?", [rid]).fetchone()
    if not existing:
        from datetime import datetime
        con.execute(
            "INSERT INTO runs (run_id, analysis_date, methodology_version, "
            "status, started_at, completed_at, source) "
            "VALUES (?, NULL, ?, ?, ?, ?, ?)",
            [rid, mv, LEGACY, datetime.now(), datetime.now(), "legacy_synthesis"])
    con.execute("UPDATE historical_scores SET run_id=? "
                "WHERE methodology_version IS NOT DISTINCT FROM ? "
                "AND run_id IS NULL", [rid, mv])
    print(f"historical_scores {mv} -> {rid}")

left = con.execute(
    "SELECT (SELECT COUNT(*) FROM fundamental_metrics WHERE run_id IS NULL),"
    "       (SELECT COUNT(*) FROM ranking_results WHERE run_id IS NULL),"
    "       (SELECT COUNT(*) FROM historical_scores WHERE run_id IS NULL)"
).fetchone()
print(f"remaining NULL run_id: metrics={left[0]} ranking={left[1]} hist={left[2]}")
con.execute("CHECKPOINT")
con.close()
