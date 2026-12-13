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
    filings["rep_d"] = pd.to_datetime(
        filings["report_date"], errors="coerce").dt.date
    amd = filings[filings["form"].astype(str).str.endswith("/A")]

    # fact-set sizes per accession for the scope heuristic (R44) —
    # (concept, metric_name) pairs: a metric is the restated unit.
    fact_counts = db.query_df(
        "SELECT accn, COUNT(DISTINCT concept || '|' || metric_name) AS n "
        "FROM normalized_facts GROUP BY accn"
    )
    n_facts = dict(zip(fact_counts["accn"], fact_counts["n"]))

    rows: list[dict[str, Any]] = []
    for _, a in amd.iterrows():
        cands = filings[
            (filings["cik"] == a["cik"])
            & (filings["form"] == a["base_form"])
            & (filings["rep_d"] == a["rep_d"])
            & (filings["filed_d"] < a["filed_d"])
        ]
        if cands.empty:
            # fallback: same base form, earlier filing, nearest report_date
            cands = filings[
                (filings["cik"] == a["cik"])
                & (filings["form"] == a["base_form"])
                & (filings["filed_d"] < a["filed_d"])
            ]
            rationale = "no report_date match; nearest earlier same-form filing"
            confidence = "low"
        else:
            rationale = "same cik + report_date + base form + later filing"
            confidence = "high" if len(cands) == 1 else "ambiguous"

        n_amd = n_facts.get(a["accession_number"], 0) or 0
        for _, c in cands.iterrows():
            n_orig = n_facts.get(c["accession_number"], 0) or 0
            if not n_orig or not n_amd:
                scope = "unknown"
            elif n_amd / n_orig >= full_threshold:
                scope = "full_restatement"
            else:
                scope = "partial"
            rows.append({
                "cik": a["cik"],
                "amended_accn": c["accession_number"],
                "amendment_accn": a["accession_number"],
                "base_form": a["base_form"],
                "report_date": a["report_date"],
                "confidence": confidence,
                "rationale": rationale,
                "amendment_scope": scope,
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
