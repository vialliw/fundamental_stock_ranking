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
from ..config.loader import load_ranking_config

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
            "SELECT MAX(analysis_date) AS d FROM ranking_results_default"
        ).iloc[0]["d"]
    ev = db.query_df(
        "SELECT ticker FROM ranking_results_default WHERE analysis_date = ?",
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
    # P3.7: telemetry is version-scoped — computes under the active
    # methodology_version basis only (P2.0 after activation).
    mv = load_ranking_config().methodology_version
    if analysis_date is None:
        analysis_date = db.query_df(
            "SELECT MAX(analysis_date) AS d FROM ranking_results_default "
            "WHERE methodology_version = ?", [mv]).iloc[0]["d"]
    analysis_date = str(analysis_date)[:10]
    r = db.query_df(
        "SELECT COUNT(*) n FROM ranking_results_default WHERE analysis_date = ? "
        "AND methodology_version = ? AND valuation_evaluated",
        [str(analysis_date), mv]).iloc[0]
    evaluated = int(r["n"])
    scored = int(db.query_df(
        "SELECT COUNT(*) n FROM ranking_results_default WHERE analysis_date = ? "
        "AND methodology_version = ? AND valuation_evaluated AND "
        "valuation_score IS NOT NULL",
        [str(analysis_date), mv]).iloc[0]["n"])
    nogroup = int(db.query_df(
        "SELECT COUNT(*) n FROM ranking_results_default WHERE analysis_date = ? "
        "AND methodology_version = ? AND valuation_evaluated AND "
        "(peer_group IS NULL OR peer_group = 'Unknown')",
        [str(analysis_date), mv]).iloc[0]["n"])
    cov = scored / evaluated if evaluated else 0.0
    ng_share = nogroup / evaluated if evaluated else 0.0

    secs = db.query_df(
        "SELECT COALESCE(sector,'Unknown') AS sector, COUNT(*) n, "
        "SUM(CASE WHEN valuation_score IS NOT NULL THEN 1 ELSE 0 END) s "
        "FROM ranking_results_default WHERE analysis_date = ? AND "
        "methodology_version = ? AND "
        "valuation_evaluated GROUP BY sector HAVING COUNT(*) >= 20 "
        "ORDER BY n DESC", [str(analysis_date), mv])
    sector_rows = [{
        "sector": t.sector, "evaluated": int(t.n), "scored": int(t.s),
        "coverage": round(t.s / t.n, 4), "pass": bool(t.s / t.n >= 0.5),
    } for t in secs.itertuples()]
    sector_fails = [s for s in sector_rows if not s["pass"]]

    dates = [str(d[0])[:10] for d in db.query_df(
        "SELECT DISTINCT analysis_date FROM ranking_results_default "
        "WHERE methodology_version = ? ORDER BY analysis_date",
        [mv]).itertuples()]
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


# ----------------------------------------------------------------------
# P3.7 — consolidated classification (methodology P2.0)

TAXONOMY_PATH = (
    Path(__file__).parent.parent.parent.parent
    / "config" / "canonical_taxonomy.yaml"
)
FINVIZ_CSV_GLOB = r"C:\Intel\parquet\finviz_sector_industry_*.csv"


def load_taxonomy(path: Path | None = None) -> dict[str, Any]:
    with open(path or TAXONOMY_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _canon(value: str | None, aliases: dict[str, str]) -> str | None:
    if value is None or (isinstance(value, float) and value != value):
        return None
    v = str(value).strip()
    if not v or v.lower() == "nan":
        return None
    return aliases.get(v, v)


def reconcile_import(
    db,
    observed_at: datetime | None = None,
    delay_s: float = 0.25,
    limit: int | None = None,
    progress=None,
) -> dict[str, Any]:
    """P3.7 production-eligible reconciliation import (v5 R2/R2b).

    Freezes per observation: canonical (company_metadata), raw_finviz_*
    (latest quarterly CSV), raw_yahoo_* (fresh yf.info fetch at
    observation time — never backdates an earlier batch), per-dimension
    winning_source + conflict_disposition, source_finviz_snapshot, and
    the production-eligibility flag. Precedence: FINVIZ wins where it
    classified; canonical must reconcile to the winner's normalized
    value else CONFLICT_UNRESOLVED (ineligible).
    """
    import glob as _glob
    import json as _json
    import pyarrow.flight as fl
    import yfinance as yf

    tax = load_taxonomy()
    sec_alias = tax.get("sector_aliases", {}) or {}
    ind_alias = tax.get("industry_aliases", {}) or {}
    csv_path = sorted(_glob.glob(FINVIZ_CSV_GLOB))[-1]
    fv = pd.read_csv(csv_path)[["ticker", "sector", "industry"]].rename(
        columns={"sector": "fv_sector", "industry": "fv_industry"})

    client = fl.FlightClient(FLIGHT_URL)
    meta = client.do_get(fl.Ticket(_json.dumps(
        {"sql": "SELECT ticker, company_name, sector, industry, "
                "quote_type FROM company_metadata"}).encode()
        )).read_all().to_pandas()
    meta = meta[meta["quote_type"].eq("EQUITY")].copy()
    if limit:
        meta = meta.head(limit)

    obs_at = observed_at or datetime.utcnow()
    batch_id = obs_at.strftime("recon-%Y%m%dT%H%M%S")

    # provider identity via market_prices (verified, not assumed)
    idmap = db.query_df(
        "SELECT ticker, provider_symbol FROM market_prices "
        "QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY "
        "price_date DESC) = 1")
    idmap = dict(zip(idmap["ticker"], idmap["provider_symbol"]))
    meta["provider_symbol"] = meta["ticker"].map(idmap)
    meta["provider_symbol"] = meta["provider_symbol"].fillna(meta["ticker"])

    # fresh raw yahoo per ticker (frozen at observation time)
    y_sec, y_ind = [], []
    for i, t in enumerate(meta["ticker"]):
        try:
            info = yf.Ticker(t).info or {}
            y_sec.append(info.get("sector"))
            y_ind.append(info.get("industry"))
        except Exception:
            y_sec.append(None); y_ind.append(None)
        if progress and (i + 1) % 100 == 0:
            progress(i + 1, len(meta))
        if delay_s:
            import time as _t
            _t.sleep(delay_s)
    meta["raw_yahoo_sector"] = y_sec
    meta["raw_yahoo_industry"] = y_ind

    meta = meta.merge(fv, on="ticker", how="left")
    meta["raw_finviz_sector"] = meta["fv_sector"]
    meta["raw_finviz_industry"] = meta["fv_industry"]

    def _disp(raw_fv, raw_yh, canon_val, alias):
        fv_c = _canon(raw_fv, alias)
        yh_c = _canon(raw_yh, alias)
        cn = _canon(canon_val, alias)
        if fv_c is None and yh_c is None:
            return "SINGLE_SOURCE", "none", False
        if fv_c is None:
            return ("SINGLE_SOURCE", "yahoo",
                    cn == yh_c or cn is None and yh_c is None)
        if yh_c is None:
            return ("SINGLE_SOURCE", "finviz",
                    cn == fv_c or cn is None and fv_c is None)
        if fv_c == yh_c:
            return "AGREE", "both", cn == fv_c
        return "FINVIZ_WIN", "finviz", cn == fv_c

    sec_res = [_disp(fv, yh, cn, sec_alias) for fv, yh, cn in
               zip(meta["raw_finviz_sector"], meta["raw_yahoo_sector"],
                   meta["sector"])]
    ind_res = [_disp(fv, yh, cn, ind_alias) for fv, yh, cn in
               zip(meta["raw_finviz_industry"], meta["raw_yahoo_industry"],
                   meta["industry"])]
    meta["sector_conflict_disposition"] = [r[0] for r in sec_res]
    meta["sector_winning_source"] = [r[1] for r in sec_res]
    meta["industry_conflict_disposition"] = [r[0] for r in ind_res]
    meta["industry_winning_source"] = [r[1] for r in ind_res]
    meta["eligible"] = [
        bool(s[2]) and bool(i[2])
        and s[0] != "CONFLICT_UNRESOLVED"
        and i[0] != "CONFLICT_UNRESOLVED"
        for s, i in zip(sec_res, ind_res)]
    # A reconciled canonical that does NOT equal the winner's value is a
    # contradiction — mark CONFLICT_UNRESOLVED and ineligible.
    for dim, res in (("sector", sec_res), ("industry", ind_res)):
        bad = [t for t, r, cn in
               zip(meta["ticker"], res, meta[dim]) if not r[2]]
        if bad:
            col = f"{dim}_conflict_disposition"
            meta.loc[meta["ticker"].isin(bad), col] = "CONFLICT_UNRESOLVED"
            meta.loc[meta["ticker"].isin(bad), "eligible"] = False

    meta["source"] = "consolidated"
    meta["observed_at"] = obs_at
    meta["batch_id"] = batch_id
    meta["source_finviz_snapshot"] = csv_path
    meta = meta.drop(columns=["fv_sector", "fv_industry", "company_name"],
                     errors="ignore")

    inserted = db.store_classification_observations(meta)
    return {
        "batch_id": batch_id,
        "inserted": inserted,
        "eligible": int(meta["eligible"].sum()),
        "finviz_snapshot": csv_path,
        "sector_dispositions": meta["sector_conflict_disposition"]
        .value_counts().to_dict(),
        "industry_dispositions": meta["industry_conflict_disposition"]
        .value_counts().to_dict(),
    }


def sync_consolidated(
    db,
    observed_at: datetime | None = None,
    flight_url: str = FLIGHT_URL,
    flight_db_path: str | None = r"C:\Intel\parquet\stock_ingestion.duckdb",
) -> dict[str, Any]:
    """Light daily sync: snapshot canonical company_metadata labels as
    production-eligible observations (user-directed; the upstream
    Finviz+Yahoo consolidation is the evidenced basis, no per-ticker
    provider reconciliation). The provenance-rich recon-* epoch remains
    the first eligible batch; sync batches are canonical refreshes."""
    try:
        import pyarrow.flight as fl
        import json as _json
        client = fl.FlightClient(flight_url)
        meta = client.do_get(
            fl.Ticket(_json.dumps(
                {"sql": "SELECT ticker, company_name, sector, industry, "
                        "quote_type FROM company_metadata"}).encode()
            )).read_all().to_pandas()
        source_detail = "flight:" + flight_url
    except Exception as exc:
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
    batch_id = obs_at.strftime("sync-%Y%m%dT%H%M%S")
    meta = meta[meta["quote_type"].eq("EQUITY")].copy()

    idmap = db.query_df(
        "SELECT ticker, provider_symbol FROM market_prices "
        "QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY "
        "price_date DESC) = 1")
    idmap = dict(zip(idmap["ticker"], idmap["provider_symbol"]))
    meta["provider_symbol"] = meta["ticker"].map(idmap)
    unresolved = meta[meta["provider_symbol"].isna()]["ticker"].tolist()
    meta["provider_symbol"] = meta["provider_symbol"].fillna(meta["ticker"])

    # canonical taxonomy validation (binding condition): aliases
    # normalize; unrecognized sector labels fail closed (ineligible)
    tax = load_taxonomy()
    sec_alias = tax.get("sector_aliases", {}) or {}
    ind_alias = tax.get("industry_aliases", {}) or {}
    sec_vocab = set(tax.get("sector_vocabulary", []) or [])
    meta["sector"] = meta["sector"].map(lambda v: _canon(v, sec_alias))
    meta["industry"] = meta["industry"].map(lambda v: _canon(v, ind_alias))
    meta["eligible"] = meta["sector"].isin(sec_vocab) & meta[
        "industry"].notna()
    unrecognized = meta.loc[~meta["eligible"], "ticker"].tolist()

    # user-directed light sync: provenance = upstream consolidation
    # (ruling: explicit source, no manufactured per-provider raws)
    meta["raw_finviz_sector"] = None
    meta["raw_finviz_industry"] = None
    meta["raw_yahoo_sector"] = None
    meta["raw_yahoo_industry"] = None
    meta["sector_winning_source"] = "upstream_consolidated"
    meta["industry_winning_source"] = "upstream_consolidated"
    meta["sector_conflict_disposition"] = "UPSTREAM_CONSOLIDATED"
    meta["industry_conflict_disposition"] = "UPSTREAM_CONSOLIDATED"
    # upstream snapshot identifier + deterministic content hash
    import hashlib
    content_h = hashlib.sha256(
        meta[["ticker", "sector", "industry"]].to_csv(
            index=False).encode()).hexdigest()[:16]
    meta["source_finviz_snapshot"] = (
        f"company_metadata@{source_detail} sha256:{content_h}")
    meta["source"] = "upstream_consolidated"
    meta["observed_at"] = obs_at
    meta["batch_id"] = batch_id
    meta = meta.drop(columns=["company_name"], errors="ignore")

    inserted = db.store_classification_observations(meta)
    return {
        "batch_id": batch_id,
        "inserted": inserted,
        "eligible": int(meta["eligible"].sum()),
        "ineligible": unrecognized,
        "content_hash": content_h,
        "identity_unresolved": unresolved,
        "source_detail": source_detail,
    }


def p2_labels(db, tickers: list[str], as_of) -> pd.Series:
    """P2.0 resolver: latest observation ≤ as_of per ticker; ineligible
    latest fails closed to Unknown (never falls back to an older
    eligible value). Returns {ticker: (sector, industry)}."""
    as_of = str(as_of)[:10]
    obs = db.query_df(
        "SELECT ticker, sector, industry, eligible, observed_at "
        "FROM classification_observations "
        "WHERE CAST(observed_at AS DATE) <= CAST(? AS DATE) "
        "QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY "
        "observed_at DESC) = 1", [as_of])
    m = obs.set_index("ticker").to_dict("index")
    out = {}
    for t in tickers:
        r = m.get(t)
        if r is None or not r["eligible"]:
            out[t] = ("Unknown", "Unknown")
        else:
            out[t] = (r["sector"] or "Unknown", r["industry"] or "Unknown")
    return out
