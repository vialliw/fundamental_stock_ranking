"""P5-T7 R46: seed company_metadata_history from current companies.sic.

No historical SIC assignment record exists — seed each ticker's current
sic with valid_from = earliest fact filed (weak proxy,
confidence='reconstructed', source='earliest_fact_filed'), recorded now.
Idempotent: skips (ticker, field) pairs already seeded.
"""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from stock_fundamental.storage.duckdb import DuckDBManager

DB = sys.argv[1] if len(sys.argv) > 1 else "data/fundamentals.duckdb"


def main() -> None:
    db = DuckDBManager(DB)
    rows = db.query_df(
        """
        SELECT c.ticker, c.sic, MIN(n.filed) AS earliest
        FROM companies c
        LEFT JOIN normalized_facts n ON n.cik = c.cik
        GROUP BY c.ticker, c.sic
        """
    )
    existing = {
        r[0] for r in db._con.execute(
            "SELECT DISTINCT ticker FROM company_metadata_history "
            "WHERE field = 'sic'").fetchall()
    }
    n = 0
    now = datetime.now()
    for _, r in rows.iterrows():
        if r["ticker"] in existing:
            continue
        vf = r["earliest"]
        vf = vf.date() if hasattr(vf, "date") else vf
        db._con.execute(
            "INSERT INTO company_metadata_history "
            "(ticker, field, value, valid_from, recorded_at, confidence, "
            "source) VALUES (?, 'sic', ?, ?, ?, 'reconstructed', "
            "'earliest_fact_filed')",
            [r["ticker"], None if r["sic"] is None else str(r["sic"]),
             vf, now],
        )
        n += 1
    print(f"seeded sic history for {n} tickers")
    db.close()


if __name__ == "__main__":
    main()
