"""P5-T1 R5: filings-registry backfill for the company universe.

For every company in the `companies` table, fetches the SEC submissions
payload (filings.recent) plus every auxiliary file listed under
`filings.files`, and inserts the union into `filings` via the
insert-if-absent path (R7 — existing rows preserved, discrepancies to
filings_conflicts).

Then produces a coverage reconciliation: distinct accession numbers in
normalized_facts ∪ raw_facts vs filings rows, with enumerated
expected-unmatched classes, written to
docs/verification/p5_t1_filings_backfill.md + .json.

Usage:
    python scripts/backfill_filings_registry.py [--db data/fundamentals.duckdb]
        [--limit N] [--ciks CIK,...] [--report docs/verification/p5_t1_filings_backfill]
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stock_fundamental.config.loader import load_app_config
from stock_fundamental.ingestion.filings import (
    aux_filing_files,
    expected_filing_count,
    parse_all_filings,
)
from stock_fundamental.sec.client import SECClient
from stock_fundamental.storage.duckdb import DuckDBManager

logger = logging.getLogger("backfill_filings_registry")


def _match_class(row: dict) -> str:
    """Enumerate why a fact accession may have no registry row (R5)."""
    accn = row.get("accn") or ""
    cik = row.get("cik")
    if not accn:
        return "null_accession"
    if not cik:
        return "null_cik"
    if not str(cik).zfill(10) == str(cik).zfill(10):
        return "cik_format"
    return "unmatched_fetch_gap"  # registry coverage after best-effort fetch


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/fundamentals.duckdb")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ciks", default="")
    ap.add_argument("--report", default="docs/verification/p5_t1_filings_backfill")
    ap.add_argument("--sleep", type=float, default=0.0)
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    app = load_app_config()
    client = SECClient(app)
    db = DuckDBManager(args.db)

    if args.ciks:
        companies = db.query_df(
            "SELECT cik, ticker FROM companies WHERE cik IN ("
            + ",".join("?" for _ in args.ciks.split(",")) + ")",
            args.ciks.split(","),
        )
    else:
        companies = db.query_df("SELECT cik, ticker FROM companies ORDER BY cik")
    if args.limit:
        companies = companies.head(args.limit)

    stats = []
    t0 = time.monotonic()
    for i, (_, row) in enumerate(companies.iterrows()):
        cik = str(row["cik"]).zfill(10)
        ticker = row["ticker"]
        try:
            submissions = client.get_submissions(cik)
            aux_payloads = []
            for f in aux_filing_files(submissions):
                try:
                    aux_payloads.append(client.get_submissions_aux(cik, f["name"]))
                except Exception as exc:
                    logger.warning("aux fetch failed %s %s: %s", cik, f.get("name"), exc)
            rows = parse_all_filings(cik, submissions, aux_payloads)
            res = db.insert_filings(cik, rows)
            expected = expected_filing_count(submissions)
            stats.append(
                {
                    "cik": cik,
                    "ticker": ticker,
                    "parsed": len(rows),
                    "expected": expected,
                    "registry_rows": db.filing_count(cik),
                    "inserted": res["inserted"],
                    "conflicts": res["conflicts"],
                    "status": "ok",
                }
            )
        except Exception as exc:
            logger.error("backfill failed %s %s: %s", cik, ticker, exc)
            stats.append({"cik": cik, "ticker": ticker, "status": f"error: {exc}"})
        if args.sleep:
            time.sleep(args.sleep)
        if (i + 1) % 50 == 0:
            logger.info("progress %d/%d (%.0fs)", i + 1, len(companies), time.monotonic() - t0)

    # --- R5 coverage reconciliation -------------------------------------
    coverage = {}
    coverage["filings_rows"] = db.query_df("SELECT COUNT(*) AS n FROM filings").iloc[0]["n"]
    coverage["fact_accns_normalized"] = db.query_df(
        "SELECT COUNT(DISTINCT accn) AS n FROM normalized_facts WHERE accn IS NOT NULL"
    ).iloc[0]["n"]
    coverage["fact_accns_raw"] = db.query_df(
        "SELECT COUNT(DISTINCT accn) AS n FROM raw_facts WHERE accn IS NOT NULL"
    ).iloc[0]["n"]
    coverage["fact_accns_union"] = db.query_df(
        """
        SELECT COUNT(*) AS n FROM (
            SELECT DISTINCT accn FROM normalized_facts WHERE accn IS NOT NULL
            UNION SELECT DISTINCT accn FROM raw_facts WHERE accn IS NOT NULL
        )
        """
    ).iloc[0]["n"]
    coverage["matched"] = db.query_df(
        """
        SELECT COUNT(*) AS n FROM (
            SELECT DISTINCT accn FROM normalized_facts WHERE accn IS NOT NULL
            UNION SELECT DISTINCT accn FROM raw_facts WHERE accn IS NOT NULL
        ) f
        WHERE EXISTS (SELECT 1 FROM filings fl WHERE fl.accession_number = f.accn)
        """
    ).iloc[0]["n"]
    coverage["unmatched"] = int(coverage["fact_accns_union"]) - int(coverage["matched"])
    # Expected-unmatched classes: unmatched accessions bucketed by whether
    # their cik is in the companies universe at all.
    unmatched_detail = db.query_df(
        """
        SELECT u.accn, u.cik,
               CASE WHEN c.cik IS NULL THEN 'cik_not_in_universe' ELSE 'unmatched_fetch_gap' END AS cls
        FROM (
            SELECT accn, MIN(cik) AS cik FROM (
                SELECT DISTINCT accn, cik FROM normalized_facts WHERE accn IS NOT NULL
                UNION SELECT DISTINCT accn, cik FROM raw_facts WHERE accn IS NOT NULL
            )
            GROUP BY accn
        ) u
        LEFT JOIN companies c ON c.cik = u.cik
        WHERE NOT EXISTS (SELECT 1 FROM filings fl WHERE fl.accession_number = u.accn)
        """
    )
    classes = unmatched_detail["cls"].value_counts().to_dict() if not unmatched_detail.empty else {}
    coverage["unmatched_classes"] = {k: int(v) for k, v in classes.items()}
    coverage["conflicts_total"] = db.query_df("SELECT COUNT(*) AS n FROM filings_conflicts").iloc[0]["n"]
    coverage["pct_matched"] = (
        round(100.0 * int(coverage["matched"]) / int(coverage["fact_accns_union"]), 2)
        if coverage["fact_accns_union"]
        else None
    )

    db.close()

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "companies_processed": len(stats),
        "companies_ok": sum(1 for s in stats if s.get("status") == "ok"),
        "companies_error": sum(1 for s in stats if s.get("status") != "ok"),
        "total_inserted": sum(s.get("inserted", 0) for s in stats),
        "total_conflicts": sum(s.get("conflicts", 0) for s in stats),
        "duration_s": round(time.monotonic() - t0, 1),
        "coverage": {k: (int(v) if isinstance(v, (int,)) else v) for k, v in coverage.items()},
        "per_company": stats,
    }
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report + ".json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")

    md = [
        "# P5-T1 filings registry backfill — coverage report",
        "",
        f"- generated: {report['generated_at']}",
        f"- companies processed: {report['companies_processed']} (ok={report['companies_ok']}, err={report['companies_error']})",
        f"- rows inserted (insert-if-absent): {report['total_inserted']}",
        f"- field conflicts recorded: {report['total_conflicts']}",
        "",
        "## Coverage vs fact accessions",
        "",
        f"- filings rows: {coverage['filings_rows']}",
        f"- distinct fact accns (normalized): {coverage['fact_accns_normalized']}",
        f"- distinct fact accns (raw): {coverage['fact_accns_raw']}",
        f"- distinct fact accns (union, denominator): {coverage['fact_accns_union']}",
        f"- matched in registry: {coverage['matched']} ({coverage['pct_matched']}%)",
        f"- unmatched: {coverage['unmatched']}",
        "",
        "### Expected-unmatched classes",
        "",
    ]
    for k, v in coverage["unmatched_classes"].items():
        md.append(f"- {k}: {v}")
    if not coverage["unmatched_classes"]:
        md.append("- none")
    md += [
        "",
        "`cik_not_in_universe` = fact accession belongs to a CIK absent from the",
        "companies table (expected for out-of-universe fact residue).",
        "`unmatched_fetch_gap` = in-universe accession still missing after a",
        "full submissions+aux fetch — requires manual reconciliation.",
    ]
    Path(args.report + ".md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
