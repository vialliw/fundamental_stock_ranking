"""P3.6 — classification coverage audit, governed remediation,
forward-only reclassification, and OD4 telemetry.

Contract (docs/tasks/P3.6_classification_remediation_telemetry.md v3):
Yahoo/yfinance classification (flight DB company_metadata) is a
challenger/evidence source only — never production truth. Remediation
resolves only to existing vocabulary via an explicit equivalence
table; exact-SIC-key additions only; per-dimension eligibility
(usable_n >= 3 AND dominance_share >= 0.90 over ALL issuers carrying
the SIC); effective_from dating makes changes forward-only.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from .sector import SectorClassifier

logger = logging.getLogger(__name__)

FLIGHT_URL = "grpc://localhost:8815"
SOURCE_YF = "yfinance"
MIN_USABLE_OBSERVATIONS = 3          # reviewer-ruled minimum evidence
DOMINANCE_THRESHOLD = 0.90           # reviewer-ruled dominance floor
SIC_TOO_BROAD_MAX_DOMINANCE = 0.50   # below this the SIC is heterogeneous

DIMENSIONS = ("peer_group", "industry", "sector")

DISPOSITIONS = (
    "MECHANICAL_MAP",
    "NEW_TAXONOMY_CANDIDATE",
    "REVIEW_REQUIRED",
    "SIC_TOO_BROAD",
    "IDENTITY_EXCEPTION",
    "NOT_IN_SOURCE",
)

# Yahoo industry -> existing peer_groups vocabulary (explicit,
# curated equivalence; only defensible equivalents are listed).
EQUIVALENCE_PATH = (
    Path(__file__).parent.parent.parent.parent
    / "config" / "yahoo_peer_equivalence.yaml"
)


def load_equivalence(path: Path | None = None) -> dict[str, dict[str, str]]:
    """Load the equivalence table: {yahoo_industry: {peer_group, industry,
    sector?}} — maps a Yahoo label to an EXISTING vocabulary value."""
    p = path or EQUIVALENCE_PATH
    if not p.exists():
        return {}
    with open(p, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data.get("equivalences", data)


def import_observations(
    db,
    observed_at: datetime | None = None,
    flight_url: str = FLIGHT_URL,
    flight_db_path: str | None = r"C:\Intel\parquet\stock_ingestion.duckdb",
) -> dict[str, Any]:
    """Snapshot flight company_metadata EQUITY rows into
    classification_observations. provider_symbol is resolved through
    the reconciled market-price identity (latest row per ticker);
    unresolvable tickers are reported as identity exceptions, not
    silently filled. Append-only: duplicate ticker+batch_id raises."""
    try:
        import pyarrow.flight as fl
        client = fl.FlightClient(flight_url)
        meta = client.do_get(
            fl.Ticket(json.dumps(
                {"sql": "SELECT ticker, company_name, sector, industry, "
                        "quote_type FROM company_metadata"}).encode()
            )).read_all().to_pandas()
        source_detail = "flight:" + flight_url
    except Exception as exc:  # documented R0.7 fallback
        if not flight_db_path:
            raise
        logger.warning("flight unreachable (%s); reading %s directly",
                       exc, flight_db_path)
        import duckdb as _d
        con = _d.connect(flight_db_path, read_only=True)
        meta = con.execute(
            "SELECT ticker, company_name, sector, industry, quote_type "
            "FROM company_metadata").df()
        con.close()
        source_detail = "duckdb:" + flight_db_path

    obs_at = observed_at or datetime.utcnow()
    batch_id = obs_at.strftime("yf-%Y%m%dT%H%M%S")
    meta = meta[meta["quote_type"].eq("EQUITY")].copy()

    # provider identity via market_prices (verified identity, not assumed)
    idmap = db.query_df(
        "SELECT ticker, provider_symbol FROM market_prices "
        "QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY "
        "price_date DESC) = 1")
    idmap = dict(zip(idmap["ticker"], idmap["provider_symbol"]))

    meta["provider_symbol"] = meta["ticker"].map(idmap)
    unresolved = meta[meta["provider_symbol"].isna()]["ticker"].tolist()
    meta["provider_symbol"] = meta["provider_symbol"].fillna(meta["ticker"])
    meta["source"] = SOURCE_YF
    meta["observed_at"] = obs_at
    meta["batch_id"] = batch_id
    meta = meta.drop(columns=["company_name"], errors="ignore")

    inserted = db.store_classification_observations(meta)
    logger.info("imported %d classification observations (batch %s)",
                inserted, batch_id)
    return {
        "batch_id": batch_id,
        "inserted": inserted,
        "identity_unresolved": unresolved,
        "source_detail": source_detail,
    }


def _disposition(usable_n: int, dominance: float, equiv_ok: bool) -> str:
    """Pinned per-dimension disposition (v3 spec R2)."""
    if usable_n < MIN_USABLE_OBSERVATIONS:
        return "REVIEW_REQUIRED"
    if dominance >= DOMINANCE_THRESHOLD:
        return "MECHANICAL_MAP" if equiv_ok else "NEW_TAXONOMY_CANDIDATE"
    if dominance < SIC_TOO_BROAD_MAX_DOMINANCE:
        return "SIC_TOO_BROAD"
    return "REVIEW_REQUIRED"


def build_audit(
    db,
    observations: pd.DataFrame,
    equivalence: dict[str, dict[str, str]],
    analysis_date: str | None = None,
) -> pd.DataFrame:
    """Per-SIC audit over evaluated issuers whose labels are Unknown.

    Per dimension (peer_group/industry/sector): usable_n, dominant
    Yahoo value, dominance_share over ALL issuers carrying the SIC,
    resolved existing-vocabulary equivalent, and disposition.
    """
    if analysis_date is None:
        analysis_date = db.query_df(
            "SELECT MAX(analysis_date) AS d FROM ranking_results"
        ).iloc[0]["d"]
    ev = db.query_df(
        "SELECT ticker FROM ranking_results WHERE analysis_date = ?",
        [str(analysis_date)])
    cos = db.query_df(
        "SELECT ticker, sic, sector, industry, peer_group FROM companies")
    ev_set = set(ev["ticker"])
    cos = cos[cos["ticker"].isin(ev_set) & cos["sic"].notna()
              & cos["sic"].astype(str).str.strip().ne("")]
    yf = observations.set_index("ticker")[
        ["sector", "industry", "provider_symbol"]].rename(
            columns={"sector": "yf_sector", "industry": "yf_industry"})
    j = cos.join(yf, on="ticker")

    # per-SIC dominant values (sector and industry independently)
    def _dom(sub: pd.DataFrame, col: str) -> tuple[int, str | None, float]:
        usable = sub[col].dropna()
        usable = usable[usable.str.strip().ne("")]
        n_u = len(usable)
        if n_u == 0:
            return 0, None, 0.0
        vc = usable.value_counts()
        return n_u, vc.index[0], vc.iloc[0] / len(sub)

    rows: list[dict[str, Any]] = []
    for sic, sub in j.groupby(j["sic"].astype(str).str.zfill(4)):
        row: dict[str, Any] = {"sic": sic, "issuers": len(sub)}
        for dim in DIMENSIONS:
            src_col = "yf_industry" if dim == "peer_group" else "yf_" + dim
            usable_n, dom_val, dom_share = _dom(sub, src_col)
            equiv = equivalence.get(dom_val or "", {})
            existing = equiv.get(dim) if isinstance(equiv, dict) else None
            if usable_n == 0:
                disp = ("NOT_IN_SOURCE"
                        if sub[src_col].isna().all()
                        else "IDENTITY_EXCEPTION")
            else:
                disp = _disposition(usable_n, dom_share, existing is not None)
            row.update({
                f"{dim}_usable_n": usable_n,
                f"{dim}_dominant": dom_val,
                f"{dim}_dominance_share": round(dom_share, 4),
                f"{dim}_resolved": existing,
                f"{dim}_disposition": disp,
            })
        rows.append(row)
    return pd.DataFrame(rows)


def apply_remediation(
    audit: pd.DataFrame,
    yaml_path: Path,
    effective_from: date | str,
) -> dict[str, Any]:
    """Append exact-key effective-dated entries to sic_sectors.yaml —
    MECHANICAL_MAP dimensions only, and only where the SIC currently
    resolves to Unknown for that dimension (a SIC whose label is
    already mapped is never touched — the YAML contract is
    append-only). Entries are inserted textually at the end of each
    mapping section to preserve file comments. ranges: untouched.
    """
    with open(yaml_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    eff = str(effective_from)
    clf = SectorClassifier(yaml_path)
    dim_idx = {"sector": 0, "industry": 1, "peer_group": 2}
    section = {"peer_group": "peer_groups", "industry": "industries",
               "sector": "sector_overrides"}
    added: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    lines: dict[str, list[str]] = {"peer_groups": [], "industries": [],
                                 "sector_overrides": []}
    for _, row in audit.iterrows():
        sic = str(row["sic"]).zfill(4)
        cur = clf.classify(sic)
        for dim in DIMENSIONS:
            if row.get(f"{dim}_disposition") != "MECHANICAL_MAP":
                continue
            if cur[dim_idx[dim]] != "Unknown":
                skipped.append({"sic": sic, "dimension": dim,
                                "reason": "already_mapped",
                                "current": cur[dim_idx[dim]]})
                continue
            key = section[dim]
            if sic in (cfg.get(key) or {}):
                skipped.append({"sic": sic, "dimension": dim,
                                "reason": "key_exists"})
                continue
            entry = (f'  "{sic}": {{name: "{row[f"{dim}_resolved"]}", '
                     f'effective_from: "{eff}"}}')
            lines[key].append(entry)
            added.append({
                "sic": sic, "dimension": dim, "label": row[f"{dim}_resolved"],
                "usable_n": int(row[f"{dim}_usable_n"]),
                "dominance_share": float(row[f"{dim}_dominance_share"]),
                "yahoo_value": row[f"{dim}_dominant"],
                "effective_from": eff,
            })
    if added:
        text = yaml_path.read_text(encoding="utf-8")
        for key, new_lines in lines.items():
            if not new_lines:
                continue
            # Insert before the next top-level key (or EOF) after `key:`.
            import re as _re
            m = _re.search(rf"^{key}:\n", text, _re.M)
            assert m, f"section {key} not found"
            nxt = _re.search(r"^[A-Za-z_]+:", text[m.end():], _re.M)
            end = m.end() + nxt.start() if nxt else len(text)
            block = "".join(l + "\n" for l in new_lines)
            text = text[:end] + block + text[end:]
        yaml_path.write_text(text, encoding="utf-8")
    return {"added": added, "added_count": len(added),
            "skipped": skipped, "effective_from": eff}


def reclassify(db, classifier: SectorClassifier | None = None) -> dict[str, int]:
    """Refresh companies labels to current classify() output (as_of=None
    = latest). Updates only differing rows; returns before/after counts."""
    clf = classifier or SectorClassifier()
    cos = db.query_df(
        "SELECT ticker, sic, sector, industry, peer_group FROM companies")
    changed = {"sector": 0, "industry": 0, "peer_group": 0}
    for _, r in cos.iterrows():
        s, i, p = clf.classify(r["sic"])
        new = {"sector": s, "industry": i, "peer_group": p}
        diff = {k: v for k, v in new.items() if v != r[k]}
        if not diff:
            continue
        sets = ", ".join(f"{k} = ?" for k in diff)
        db._con.execute(
            f"UPDATE companies SET {sets} WHERE ticker = ?",
            [*diff.values(), r["ticker"]])
        for k in diff:
            changed[k] += 1
    logger.info("reclassify: %s", changed)
    return changed


def measure_valuation_gate(db, analysis_date: str | None = None,
                           out_dir: Path | None = None) -> dict[str, Any]:
    """OD4 telemetry (P3.5 R7 pinned semantics) — measure-only.

    (a) valuation_score non-NULL / valuation_evaluated=TRUE >= 70%;
    (b) NULL or literal 'Unknown' peer_group <= 20% of evaluated;
    (c) every sector bucket with >=20 evaluated names has >=50%
        score coverage — including an Unknown/NULL bucket;
    (d) two DISTINCT consecutive production snapshot dates must both
        satisfy (a)-(c) — repeat/ad-hoc reruns never count.
    """
    if analysis_date is None:
        analysis_date = db.query_df(
            "SELECT MAX(analysis_date) AS d FROM ranking_results"
        ).iloc[0]["d"]
    analysis_date = str(analysis_date)[:10]
    r = db.query_df(
        "SELECT COUNT(*) n FROM ranking_results WHERE analysis_date = ? "
        "AND valuation_evaluated", [str(analysis_date)]).iloc[0]
    evaluated = int(r["n"])
    scored = int(db.query_df(
        "SELECT COUNT(*) n FROM ranking_results WHERE analysis_date = ? "
        "AND valuation_evaluated AND valuation_score IS NOT NULL",
        [str(analysis_date)]).iloc[0]["n"])
    nogroup = int(db.query_df(
        "SELECT COUNT(*) n FROM ranking_results WHERE analysis_date = ? "
        "AND valuation_evaluated AND (peer_group IS NULL OR "
        "peer_group = 'Unknown')", [str(analysis_date)]).iloc[0]["n"])
    cov = scored / evaluated if evaluated else 0.0
    ng_share = nogroup / evaluated if evaluated else 0.0

    secs = db.query_df(
        "SELECT COALESCE(sector,'Unknown') AS sector, COUNT(*) n, "
        "SUM(CASE WHEN valuation_score IS NOT NULL THEN 1 ELSE 0 END) s "
        "FROM ranking_results WHERE analysis_date = ? AND "
        "valuation_evaluated GROUP BY sector HAVING COUNT(*) >= 20 "
        "ORDER BY n DESC", [str(analysis_date)])
    sector_rows = [{
        "sector": t.sector, "evaluated": int(t.n), "scored": int(t.s),
        "coverage": round(t.s / t.n, 4), "pass": bool(t.s / t.n >= 0.5),
    } for t in secs.itertuples()]
    sector_fails = [s for s in sector_rows if not s["pass"]]

    dates = [str(d[0]) for d in db.query_df(
        "SELECT DISTINCT analysis_date FROM ranking_results "
        "ORDER BY analysis_date").itertuples()]
    consecutive = len(dates) >= 2 and dates[-1] == str(analysis_date)

    report = {
        "snapshot": str(analysis_date),
        "evaluated": evaluated,
        "valuation_score_nonnull": scored,
        "coverage": round(cov, 4),
        "cond_a_coverage_ge_70": cov >= 0.70,
        "nogroup_share": round(ng_share, 4),
        "cond_b_nogroup_le_20": ng_share <= 0.20,
        "cond_c_sector_floor": len(sector_fails) == 0,
        "sector_buckets": sector_rows,
        "snapshot_dates": dates,
        "cond_d_two_consecutive": consecutive,
        "od4_pass": (cov >= 0.70 and ng_share <= 0.20
                     and not sector_fails and consecutive),
    }
    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = str(analysis_date).replace("-", "")
        (out_dir / f"valuation_gate_{stamp}.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8")
        md = [f"# OD4 valuation gate — {analysis_date}", "",
              f"- evaluated: {evaluated}",
              f"- valuation_score coverage: {scored} = {cov:.1%} "
              f"(need >=70%): {'PASS' if report['cond_a_coverage_ge_70'] else 'FAIL'}",
              f"- NO_GROUP share: {nogroup} = {ng_share:.1%} "
              f"(need <=20%): {'PASS' if report['cond_b_nogroup_le_20'] else 'FAIL'}",
              f"- sector buckets n>=20: {len(sector_rows)}, failing: "
              f"{len(sector_fails)} "
              f"({'PASS' if report['cond_c_sector_floor'] else 'FAIL'})",
              f"- two consecutive production dates: "
              f"{'yes' if consecutive else 'no'} "
              f"({'PASS' if consecutive else 'FAIL'})",
              "", "| sector | n | scored | coverage | pass |",
              "|---|---|---|---|---|"]
        for s in sector_rows:
            md.append(f"| {s['sector']} | {s['evaluated']} | "
                      f"{s['scored']} | {s['coverage']:.0%} | "
                      f"{'PASS' if s['pass'] else 'FAIL'} |")
        md.append(f"\n**OD4: {'PASS' if report['od4_pass'] else 'FAIL'}**")
        (out_dir / f"valuation_gate_{stamp}.md").write_text(
            "\n".join(md), encoding="utf-8")
    return report
