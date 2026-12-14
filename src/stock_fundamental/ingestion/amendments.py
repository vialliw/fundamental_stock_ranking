"""P5-T7 R43/R44: amendment link candidates + descriptive scope.

Candidate link rule (D4): same cik + same report_date + same base form +
later filing. Each link stores confidence + rationale; multiple candidates
are preserved; an ambiguous link never drives destructive replacement —
these are evidence rows, not proof.

Scope (R44) is descriptive-only: `amendment_scope` =
{partial, full_restatement, unknown} from a concept-coverage heuristic
(share of the amended filing's concepts restated by the amendment),
threshold from config (`app.analysis.amendment_full_threshold`).
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)


def base_form(form: str | None) -> str | None:
    if not form:
        return None
    return form[:-2] if form.endswith("/A") else form


def build_amendment_links(db: Any, full_threshold: float = 0.8) -> dict[str, int]:
    """Scan the filings registry for /A rows and emit link candidates into
    amendment_links (idempotent: exact-duplicate links skipped)."""
    import pandas as pd
    filings = db.query_df(
        "SELECT cik, accession_number, form, filing_date, report_date "
        "FROM filings"
    )
    if filings.empty:
        return {"amendments": 0, "links": 0, "ambiguous": 0}
    filings["base_form"] = filings["form"].map(base_form)
    filings["filed_d"] = pd.to_datetime(
        filings["filing_date"], errors="coerce").dt.date
    filings["filed_ts"] = pd.to_datetime(
        filings["filing_date"], errors="coerce")
    filings["rep_d"] = pd.to_datetime(
        filings["report_date"], errors="coerce").dt.date
    amd = filings[filings["form"].astype(str).str.endswith("/A")]
    orig = filings[~filings.index.isin(amd.index)].copy()

    # fact-set sizes per accession for the scope heuristic (R44) —
    # (concept, metric_name) pairs: a metric is the restated unit.
    fact_counts = db.query_df(
        "SELECT accn, COUNT(DISTINCT concept || '|' || metric_name) AS n "
        "FROM normalized_facts GROUP BY accn"
    )
    n_facts = dict(zip(fact_counts["accn"], fact_counts["n"]))

    # exact candidates: same cik + report_date + base form + earlier filing.
    # pandas merge matches NaN keys — drop undated amendments so they fall
    # through to the fallback path instead of a NaN-key cartesian product.
    amd_dated = amd.dropna(subset=["rep_d"])
    exact = amd_dated.merge(
        orig.dropna(subset=["rep_d"]),
        left_on=["cik", "base_form", "rep_d"],
        right_on=["cik", "form", "rep_d"], suffixes=("_a", "_o"),
    )
    exact = exact[exact["filed_d_o"] < exact["filed_d_a"]]
    matched_amd = set(exact["accession_number_a"])

    # fallback for unmatched amendments: nearest earlier same-base-form filing
    missing = amd[~amd["accession_number"].isin(matched_amd)].copy()
    fallback = pd.DataFrame()
    if not missing.empty:
        o = orig[["cik", "base_form", "filed_ts", "accession_number",
                  "report_date"]].sort_values("filed_ts")
        mm = missing[["cik", "base_form", "filed_ts", "accession_number",
                      "report_date"]].sort_values("filed_ts")
        fallback = pd.merge_asof(
            mm, o, on="filed_ts", by=["cik", "base_form"],
            direction="backward", suffixes=("_a", "_o"),
        ).dropna(subset=["accession_number_o"])

    def _scope(amd_accn: str, orig_accn: str) -> str:
        n_amd = n_facts.get(amd_accn, 0) or 0
        n_orig = n_facts.get(orig_accn, 0) or 0
        if not n_orig or not n_amd:
            return "unknown"
        return ("full_restatement"
                if n_amd / n_orig >= full_threshold else "partial")

    rows: list[dict[str, Any]] = []
    if not exact.empty:
        for amd_accn, grp in exact.groupby("accession_number_a"):
            a = grp.iloc[0]
            confidence = "high" if len(grp) == 1 else "ambiguous"
            rationale = ("same cik + report_date + base form + later filing")
            for _, c in grp.iterrows():
                rows.append({
                    "cik": a["cik"],
                    "amended_accn": c["accession_number_o"],
                    "amendment_accn": amd_accn,
                    "base_form": a["base_form_a"],
                    "report_date": a["report_date_a"],
                    "confidence": confidence,
                    "rationale": rationale,
                    "amendment_scope": _scope(
                        amd_accn, c["accession_number_o"]),
                    "recorded_at": datetime.now(),
                })
    for _, r in fallback.iterrows():
        rows.append({
            "cik": r["cik"],
            "amended_accn": r["accession_number_o"],
            "amendment_accn": r["accession_number_a"],
            "base_form": r["base_form"],
            "report_date": r["report_date_a"],
            "confidence": "low",
            "rationale": ("no report_date match; nearest earlier "
                          "same-form filing"),
            "amendment_scope": _scope(
                r["accession_number_a"], r["accession_number_o"]),
            "recorded_at": datetime.now(),
        })

    # idempotent: skip links already recorded
    existing = db.query_df(
        "SELECT amended_accn, amendment_accn FROM amendment_links"
    )
    seen = set(zip(existing["amended_accn"], existing["amendment_accn"])) \
        if not existing.empty else set()
    new = [r for r in rows
           if (r["amended_accn"], r["amendment_accn"]) not in seen]
    if new:
        import pandas as pd
        db._con.register("amend_df", pd.DataFrame(new))
        db._con.execute(
            "INSERT INTO amendment_links SELECT * FROM amend_df")
        db._con.unregister("amend_df")
    n_amb = sum(1 for r in new if r["confidence"] == "ambiguous")
    return {"amendments": len(amd), "links": len(new), "ambiguous": n_amb}
