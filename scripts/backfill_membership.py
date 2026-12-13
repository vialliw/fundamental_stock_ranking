"""P5-T6 R37: backfill company_membership from best available evidence.

Preference order (D3):
  1. historical universe config snapshots — git history of
     config/universe.yaml (each commit's effective tickers at commit time;
     confidence='verified', recorded_at = commit timestamp)
  2. (none available beyond git here)
  3. (no recorded change logs exist)
  4. earliest fact `filed` per ticker — weak proxy only,
     confidence='reconstructed', source='earliest_fact_filed'; used ONLY
     for companies absent from all config snapshots (never labelled
     verified).

Usage: python scripts/backfill_membership.py [db_path]
"""
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import yaml

from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.storage.membership import (
    record_membership_snapshot, VERIFIED, RECONSTRUCTED,
)

DB = sys.argv[1] if len(sys.argv) > 1 else "data/fundamentals.duckdb"
REPO = Path(__file__).resolve().parent.parent


def _universe_snapshots_from_git() -> list[tuple[datetime, set[str], str]]:
    """Each commit that touched config/universe.yaml -> (ts, tickers, sha)."""
    log = subprocess.run(
        ["git", "log", "--format=%H|%aI", "--", "config/universe.yaml"],
        capture_output=True, text=True, cwd=REPO,
    ).stdout.strip().splitlines()
    snaps = []
    for line in log:
        sha, ts = line.split("|")
        content = subprocess.run(
            ["git", "show", f"{sha}:config/universe.yaml"],
            capture_output=True, text=True, cwd=REPO,
        ).stdout
        data = yaml.safe_load(content) or {}
        uni = data.get("universe", data)
        tickers = {
            str(t).strip().upper()
            for t in (uni.get("tickers") or [])
            if t and str(t).strip()
        }
        excluded = {
            str(t).strip().upper()
            for t in (uni.get("exclude") or [])
            if t and str(t).strip()
        }
        snaps.append((datetime.fromisoformat(ts), tickers - excluded, sha[:9]))
    return sorted(snaps)  # oldest first


def main() -> None:
    db = DuckDBManager(DB)
    snaps = _universe_snapshots_from_git()
    print(f"universe.yaml snapshots: {len(snaps)}")
    for ts, tickers, sha in snaps:
        print(f"  {ts.date()} @{sha}: {len(tickers)} tickers")

    for ts, tickers, sha in snaps:
        rep = record_membership_snapshot(
            db, tickers, ts.date(), recorded_at=ts,
            confidence=VERIFIED, source=f"git:universe.yaml@{sha}")
        print(f"  applied @{sha}: +{rep['added']} -{rep['removed']}")

    # Consistency: open intervals should equal HEAD's effective universe
    head_ticks = snaps[-1][1] if snaps else set()
    open_now = {r[0] for r in db._con.execute(
        "SELECT ticker FROM company_membership WHERE valid_to IS NULL"
    ).fetchall()}
    drift = (open_now - head_ticks) | (head_ticks - open_now)
    if drift:
        print(f"  WARNING: open intervals differ from HEAD by {len(drift)}: "
              f"{sorted(drift)[:20]}")

    # Fallback (4): companies never seen in any config snapshot ->
    # reconstructed from earliest fact filed.
    uncovered = db.query_df(
        """
        SELECT c.ticker, MIN(n.filed) AS earliest
        FROM companies c
        JOIN normalized_facts n ON n.cik = c.cik
        WHERE c.ticker NOT IN (SELECT DISTINCT ticker FROM company_membership)
        GROUP BY c.ticker
        """
    )
    for _, row in uncovered.iterrows():
        vf = row["earliest"]
        vf = vf.date() if hasattr(vf, "date") else vf
        db._con.execute(
            "INSERT INTO company_membership "
            "(ticker, valid_from, valid_to, recorded_at, confidence, source) "
            "VALUES (?, ?, NULL, ?, ?, ?)",
            [row["ticker"], vf, datetime.now(), RECONSTRUCTED,
             "earliest_fact_filed"],
        )
    if len(uncovered):
        print(f"reconstructed (earliest fact filed): {len(uncovered)} tickers")

    covered = db._con.execute(
        "SELECT COUNT(DISTINCT ticker) FROM company_membership").fetchone()[0]
    cos = db._con.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    print(f"membership covers {covered} tickers; companies={cos}")
    print(f"open intervals: {db._con.execute('SELECT COUNT(*) FROM company_membership WHERE valid_to IS NULL').fetchone()[0]}")
    db.close()


if __name__ == "__main__":
    main()
