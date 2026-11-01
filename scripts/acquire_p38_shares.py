"""P38-I2 driver: filing-level iXBRL shares acquisition for the 97-ticker
bucket-(a) population (ledger docs/tasks/P3.8_r0_ledger.md §4).

Per ticker: submissions API -> latest eligible 10-K/10-Q/20-F (8-K/6-K/
S-1/F-1/424B fallback ladder) -> primary iXBRL doc -> extract dei:ECS +
us-gaap:CSSO facts with member-dimension decode -> persist into
sec_shares_facts (append-only, fact_id-idempotent) + per-ticker outcome
into sec_shares_acquisition_runs. Emits the spec-R4 manifest-C and an
acquisition report (member->class map coverage, unresolved reasons).

Sequential requests via SECClient (config rate limit <=5 rps, UA
"StockFundamentalAnalyzer vialliw@yahoo.com"). ~2 requests/ticker.

Do NOT wire into the valuation engine — this task ends at
acquired+persisted facts (engine consumption is P38-I3).

Usage:
    python scripts/acquire_p38_shares.py [--db data/fundamentals.duckdb]
        [--cutoff 2026-10-30] [--tickers META,V,...] [--limit N]
        [--dry-run] [--max-filings 6]
        [--manifest data/output/p38_manifest_c.json]
        [--report data/output/p38_shares_acquisition_report.json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stock_fundamental.config.loader import load_app_config
from stock_fundamental.sec.client import SECClient
from stock_fundamental.sec.filing_shares import (
    _is_aggregate_member,
    acquire_issuer,
    candidate_filings,
    decode_member,
    fact_id_for,
)
from stock_fundamental.storage.duckdb import DuckDBManager

logger = logging.getLogger("acquire_p38_shares")

# The 97 bucket-(a) tickers — ledger docs/tasks/P3.8_r0_ledger.md §4 /
# Appendix A (primary_cause = A_SHARES_FACT_ABSENT).
BUCKET_A_TICKERS = (
    "ABLV ABNB ACN AOS AZN BAM BATRA BELFB BIO BRK-B BSY CARG CENT CENTA "
    "CMCSA CME COKE CRWV CWST DASH DBX DDS DKNG DKS EL ERIE F FCNCA FIG "
    "FIGR FLOC FLWS FWONK GHC GLIBA GRAB GRDN H HRL HVT IIIV IMKTA JBSS "
    "JD LAMR LBRT LEN LGN MA META MKC MOV MSGE MSTR NET NKE NTSK NU NWS "
    "NWSA NYT OKTA OSCR RBRK REGN RL RNGR S SAM SEI SENEA SHOP SPG SPHR "
    "STRC STZ TAP TEAM TEM TKO TPG TSN UHS UNF UPS V VIRT WBI WK WOOF "
    "WSO WTS XYZ YMM Z ZG ZM"
).split()


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _retag_facts(facts: list[dict], ticker: str) -> list[dict]:
    """Re-tag extracted fact rows to a sibling ticker (same filing,
    same content) and recompute the content-derived fact_id."""
    out = []
    for r in facts:
        r2 = dict(r)
        r2["ticker"] = ticker
        r2["fact_id"] = fact_id_for(r2)
        out.append(r2)
    return out


def _filing_row(f: dict) -> dict:
    return {
        "accession_number": f.get("accession_number"),
        "form": f.get("form"),
        "filing_date": f.get("filing_date"),
        "report_date": f.get("report_date"),
        "acceptance_datetime": f.get("acceptance_datetime"),
        "primary_document": f.get("primary_document"),
        "is_amendment": "/A" in (f.get("form") or ""),
    }


def repair_filings(
    client: SECClient, db: DuckDBManager, cutoff: str
) -> dict:
    """F1 repair: re-upsert filings provenance for every accession
    already consumed into sec_shares_facts.

    The first batch wrote hollow rows (accn/form/filing_date only)
    because filings_tried dropped the parsed submissions fields. The
    submissions payload alone carries acceptance_datetime/report_date/
    primary_document, so submissions re-fetches suffice — no document
    re-downloads and no fact/run/manifest writes. INSERT OR REPLACE on
    (cik, accession_number) repairs rows in place (idempotent).
    """
    pairs = db.query_df(
        "SELECT DISTINCT cik, accession_number FROM sec_shares_facts"
    )
    wanted: dict[str, set[str]] = {}
    for cik, accn in pairs.itertuples(index=False):
        wanted.setdefault(str(cik), set()).add(accn)

    repaired = 0
    missing: list[dict] = []
    for cik, accns in sorted(wanted.items()):
        sub_url = client._cik_url(cik, "submissions")
        try:
            submissions = json.loads(client.get_bytes(sub_url))
        except Exception as exc:  # noqa: BLE001 — recorded, continues
            for accn in sorted(accns):
                missing.append(
                    {
                        "cik": cik,
                        "accession_number": accn,
                        "reason": f"submissions_fetch:{type(exc).__name__}",
                    }
                )
            continue
        pre, post = candidate_filings(submissions, cik, cutoff)
        by_accn = {f["accession_number"]: f for f in pre + post}
        rows = [
            _filing_row(by_accn[a]) for a in sorted(accns) if a in by_accn
        ]
        db.insert_filings(cik, rows)
        repaired += len(rows)
        for a in sorted(accns - set(by_accn)):
            missing.append(
                {
                    "cik": cik,
                    "accession_number": a,
                    "reason": "accn_not_in_recent_submissions",
                }
            )
        logger.info(
            "%s: re-upserted %d/%d filings rows", cik, len(rows), len(accns)
        )
    return {"repaired": repaired, "missing": missing}


def run_acquisition(
    client: SECClient,
    db: DuckDBManager,
    tickers: list[str],
    cik_map: dict[str, str],
    cutoff: str,
    batch_id: str,
    *,
    max_filings: int,
    dry_run: bool,
) -> dict:
    """Acquire for all tickers; returns manifest + report payloads."""
    acquired_at = _utcnow()
    # group tickers by cik so sibling listings share one fetch pass
    groups: dict[str, list[str]] = {}
    for t in tickers:
        cik = cik_map.get(t)
        if cik is None:
            groups.setdefault(t, []).append(t)  # no-cik sentinel
        else:
            groups.setdefault(cik, []).append(t)

    run_rows: list[dict] = []
    manifest_inputs: list[dict] = []
    unresolved: list[dict] = []
    per_ticker: list[dict] = []
    member_decode: dict[str, dict] = {}
    submissions_meta: list[dict] = []

    for cik, members in sorted(groups.items()):
        rep = members[0]
        if cik == rep and cik_map.get(rep) is None:
            unresolved.append(
                {"ticker": rep, "cik": None, "reason": "no_cik_in_companies"}
            )
            per_ticker.append(
                {
                    "ticker": rep,
                    "cik": None,
                    "outcome": "UNRESOLVED",
                    "reason": "no_cik_in_companies",
                    "filings_tried": [],
                    "facts_extracted": 0,
                    "facts_eligible": 0,
                }
            )
            continue

        sub_url = client._cik_url(cik, "submissions")
        try:
            sub_bytes = client.get_bytes(sub_url)
            submissions = json.loads(sub_bytes)
            sub_sha = hashlib.sha256(sub_bytes).hexdigest()
        except Exception as exc:  # noqa: BLE001 — per-issuer, ladder stops
            for t in members:
                unresolved.append(
                    {
                        "ticker": t,
                        "cik": cik,
                        "reason": f"submissions_fetch:{type(exc).__name__}",
                    }
                )
                per_ticker.append(
                    {
                        "ticker": t,
                        "cik": cik,
                        "outcome": "UNRESOLVED",
                        "reason": f"submissions_fetch:{type(exc).__name__}",
                        "filings_tried": [],
                        "facts_extracted": 0,
                        "facts_eligible": 0,
                    }
                )
            continue
        submissions_meta.append(
            {
                "cik": cik,
                "tickers": members,
                "url": sub_url,
                "sha256": sub_sha,
                "fetched_at": acquired_at,
            }
        )

        result = acquire_issuer(
            client,
            ticker=rep,
            cik=cik,
            submissions=submissions,
            cutoff=cutoff,
            batch_id=batch_id,
            acquired_at=acquired_at,
            max_filings=max_filings,
        )

        # member->class decode coverage (per issuer, distinct members).
        # class-axis members get the class decode; extra-dim members are
        # labelled by scope (aggregate vs non-class dims), never UNKNOWN.
        for r in result["facts"]:
            for d in json.loads(r["extra_dims"]):
                key = f'{d.get("axis")}|{d.get("member")}'
                member_decode.setdefault(
                    key,
                    {
                        "member": d.get("member"),
                        "disposition": (
                            "AGGREGATE_DIM"
                            if _is_aggregate_member(d.get("member"))
                            else "NON_CLASS_DIM"
                        ),
                        "class_id": None,
                    },
                )
            if r["member"]:
                key = f'{r["axis"]}|{r["member"]}'
                member_decode.setdefault(key, decode_member(r["member"]))

        fetched_accns = {
            m["accession_number"]
            for m in result["manifest_rows"]
            if m.get("source_sha256")
        }
        if not dry_run:
            # provenance: filings actually consumed (acceptance_datetime
            # feeds the engine TIMESTAMP branch downstream)
            filing_rows = [
                _filing_row(f)
                for f in result["filings_tried"]
                if f["accession_number"] in fetched_accns
            ]
            db.insert_filings(cik, filing_rows)

        for t in members:
            facts_t = (
                result["facts"] if t == rep else _retag_facts(result["facts"], t)
            )
            for m in result["manifest_rows"]:
                m2 = dict(m)
                m2["ticker"] = t
                m2["submissions_url"] = sub_url
                m2["submissions_sha256"] = sub_sha
                manifest_inputs.append(m2)

            elig = [r for r in facts_t if r["eligible"]]
            win = result["winning_filing"] or {}
            win_instants = [
                r["instant_date"] for r in elig if r.get("instant_date")
            ]
            run_rows.append(
                {
                    "batch_id": batch_id,
                    "ticker": t,
                    "cik": cik,
                    "outcome": result["outcome"],
                    "reason": result["reason"],
                    "filings_considered": len(result["filings_tried"]),
                    "filings_fetched": len(fetched_accns),
                    "facts_extracted": len(facts_t),
                    "facts_eligible": len(elig),
                    "winning_accn": win.get("accession_number"),
                    "winning_form": win.get("form"),
                    "winning_filed": win.get("filing_date"),
                    "winning_instant": max(win_instants) if win_instants else None,
                    "ran_at": acquired_at,
                    "cutoff_date": cutoff,
                }
            )
            members_seen = sorted(
                {r["member"] for r in facts_t if r["member"]}
            )
            excluded = sorted(
                {
                    r["member"] or r["member_disposition"] or "unknown"
                    for r in facts_t
                    if not r["eligible"]
                }
            )
            per_ticker.append(
                {
                    "ticker": t,
                    "cik": cik,
                    "outcome": result["outcome"],
                    "reason": result["reason"],
                    "filings_tried": result["filings_tried"],
                    "facts_extracted": len(facts_t),
                    "facts_eligible": len(elig),
                    "winning_filing": win or None,
                    "members_seen": members_seen,
                    "classes_decoded": sorted(
                        {r["member_class"] for r in elig if r["member_class"]}
                    ),
                    "excluded_members": excluded,
                }
            )
            if result["outcome"] != "ACQUIRED":
                unresolved.append(
                    {"ticker": t, "cik": cik, "reason": result["reason"]}
                )
        # flush per issuer-group: append-only + fact_id dedupe make the
        # whole run restartable without partial-write corruption
        if not dry_run:
            group_facts = [
                r
                for t in members
                for r in (
                    result["facts"]
                    if t == rep
                    else _retag_facts(result["facts"], t)
                )
            ]
            db.insert_sec_shares_facts(group_facts)
            db.upsert_sec_shares_runs(run_rows[-len(members):])
        logger.info(
            "%s (%s): %s — %d facts, %d eligible",
            "/".join(members),
            cik,
            result["outcome"],
            len(result["facts"]),
            sum(1 for r in result["facts"] if r["eligible"]),
        )

    acquired = [p for p in per_ticker if p["outcome"] == "ACQUIRED"]
    decode_counts = {}
    for v in member_decode.values():
        decode_counts[v["disposition"]] = decode_counts.get(v["disposition"], 0) + 1
    unknown_members = sorted(
        k for k, v in member_decode.items() if v["disposition"] == "UNKNOWN"
    )

    manifest = {
        "manifest": "p38-manifest-c",
        "scheme": "p38-manifest-v1",
        "batch_id": batch_id,
        "generated_at": acquired_at,
        "cutoff_date": cutoff,
        "analysis_date": cutoff,
        "input_count": len(manifest_inputs),
        "inputs": manifest_inputs,
        "unresolved": unresolved,
        "submissions": submissions_meta,
    }
    canon = json.dumps(
        manifest_inputs, sort_keys=True, separators=(",", ":"), default=str
    )
    manifest["inputs_hash"] = hashlib.sha256(canon.encode("utf-8")).hexdigest()

    report = {
        "meta": {
            "task": "P38-I2",
            "batch_id": batch_id,
            "cutoff_date": cutoff,
            "generated_at": acquired_at,
            "dry_run": dry_run,
        },
        "summary": {
            "tickers": len(per_ticker),
            "acquired": len(acquired),
            "unresolved": len(unresolved),
            "facts_extracted": sum(p["facts_extracted"] for p in per_ticker),
            "facts_eligible": sum(p["facts_eligible"] for p in per_ticker),
        },
        "member_map_coverage": {
            "distinct_axis_members": len(member_decode),
            "by_disposition": decode_counts,
            "unknown_members": unknown_members,
            "decode": {
                k: {"disposition": v["disposition"], "class_id": v["class_id"]}
                for k, v in sorted(member_decode.items())
            },
        },
        "per_ticker": per_ticker,
    }
    return {"manifest": manifest, "report": report}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=None, help="DuckDB path (default: config)")
    ap.add_argument("--config", default="config/config.yaml")
    ap.add_argument("--cutoff", default="2026-10-30")
    ap.add_argument("--tickers", default=None, help="comma list (default: 97)")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--max-filings", type=int, default=6)
    ap.add_argument("--batch-id", default=None)
    ap.add_argument("--manifest", default="data/output/p38_manifest_c.json")
    ap.add_argument(
        "--report", default="data/output/p38_shares_acquisition_report.json"
    )
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument(
        "--repair-filings",
        action="store_true",
        help="only re-upsert filings provenance for accns already in "
        "sec_shares_facts (submissions fetches only; no doc fetches, "
        "no fact/run/manifest writes)",
    )
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    app = load_app_config(args.config)
    db_path = Path(args.db) if args.db else Path(app.storage.database)
    tickers = (
        [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
        if args.tickers
        else list(BUCKET_A_TICKERS)
    )
    if args.limit:
        tickers = tickers[: args.limit]
    batch_id = args.batch_id or (
        "p38i2-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )

    client = SECClient(app)
    db = DuckDBManager(db_path)
    try:
        if args.repair_filings:
            res = repair_filings(client, db, args.cutoff)
            print(
                f"filings repaired: {res['repaired']} rows upserted; "
                f"missing: {len(res['missing'])}"
            )
            if res["missing"]:
                print(json.dumps(res["missing"], indent=2))
            return 1 if res["missing"] else 0
        comp = db.query_df("SELECT ticker, cik FROM companies")
        cik_map = dict(zip(comp["ticker"], comp["cik"]))
        payload = run_acquisition(
            client,
            db,
            tickers,
            cik_map,
            args.cutoff,
            batch_id,
            max_filings=args.max_filings,
            dry_run=args.dry_run,
        )
    finally:
        db.close()

    manifest_path = Path(args.manifest)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(payload["manifest"], indent=2, default=str), encoding="utf-8"
    )
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(payload["report"], indent=2, default=str), encoding="utf-8"
    )

    s = payload["report"]["summary"]
    print(
        f"ACQUIRED {s['acquired']}/{s['tickers']} "
        f"UNRESOLVED {s['unresolved']} — facts "
        f"{s['facts_eligible']}/{s['facts_extracted']} eligible/extracted "
        f"(batch {batch_id}, dry_run={args.dry_run})"
    )
    print(f"manifest: {manifest_path}")
    print(f"report:   {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
