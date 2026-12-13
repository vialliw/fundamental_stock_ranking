"""P5-T7 R42/R45: import config/fact_adjudications.yaml into fact_status.

EXCLUDE actions map to 'superseded' (per R42 latest-filed rules they remain
selectable but documented); an entry carrying `withdrawn: true` becomes
'withdrawn' — R45 satisfied because the adjudication entry IS the recorded
explicit evidence (reason = provenance_ref + reason_code).

Identity keys are resolved against normalized_facts by matching the
adjudication's complete fact tuple — the stored R31 identity is reused so
withdrawn rows are excluded by _load_facts.
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import pandas as pd
import yaml

from stock_fundamental.storage.duckdb import DuckDBManager

DB = sys.argv[1] if len(sys.argv) > 1 else "data/fundamentals.duckdb"
YAML = Path(__file__).resolve().parent.parent / "config" / "fact_adjudications.yaml"


def _fact_identity_key(db: DuckDBManager, fact: dict) -> str | None:
    """Resolve the stored identity key for an adjudication fact tuple."""
    row = db.query_df(
        """
        SELECT cik, metric_name, concept, unit, accn, fy, fp, form, filed,
               frame, start_date, end_date, instant_date
        FROM normalized_facts
        WHERE cik = ? AND accn = ? AND concept = ?
        """,
        [fact["cik"], fact["accn"], fact["concept"]],
    )
    if row.empty:
        return None
    # filter on remaining tuple fields (adjudication's identity is complete)
    for col in ("fy", "fp", "form", "unit"):
        v = fact.get(col)
        if v is not None:
            row = row[row[col].astype(str) == str(v)]
    for col in ("filed", "start_date", "end_date"):
        v = fact.get(col)
        if v is not None:
            row = row[
                pd.to_datetime(row[col], errors="coerce").dt.strftime("%Y-%m-%d")
                == str(v)[:10]
            ]
    if row.empty:
        return None
    slot = row["concept"].fillna("").astype(str) + "|" + row["metric_name"].fillna("").astype(str)
    return DuckDBManager._fact_idents(row, slot).iloc[0]


def main() -> None:
    data = yaml.safe_load(YAML.read_text())
    db = DuckDBManager(DB)
    n_ok = n_skip = n_unmatched = 0
    for entry in data.get("adjudications", []):
        fact, action = entry.get("fact", {}), entry.get("action")
        if action != "EXCLUDE":
            continue
        ident = _fact_identity_key(db, fact)
        if ident is None:
            n_unmatched += 1
            print(f"  unmatched: {fact.get('cik')} {fact.get('concept')} "
                  f"{fact.get('accn')}")
            continue
        status = "withdrawn" if entry.get("withdrawn") else "superseded"
        try:
            db.record_fact_status(
                "normalized_facts", fact["cik"], ident, status,
                evidence=f"adjudication:{entry.get('reason_code')}"
                         f":{entry.get('provenance_ref', '')[:400]}",
                reason=entry.get("reason_code"),
            )
            n_ok += 1
        except ValueError as e:
            print(f"  skipped ({e})")
            n_skip += 1
    print(f"recorded={n_ok} skipped={n_skip} unmatched={n_unmatched}")
    db.close()


if __name__ == "__main__":
    main()
