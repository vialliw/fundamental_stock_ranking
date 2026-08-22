from __future__ import annotations

from datetime import datetime
from typing import Any


def _parse_date(value: Any) -> str | None:
    if not value or value in ("", "null", "None"):
        return None
    try:
        # ISO date strings like 2025-10-31
        return str(value)[:10]
    except Exception:
        return None


def _parse_amendment(form: str | None) -> bool:
    if not form:
        return False
    return "/A" in form


def parse_recent_filings(cik: str, submissions: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract the `recent` filing list from a SEC submissions object."""
    recent = submissions.get("recent", {})
    if not isinstance(recent, dict):
        return []

    keys = [
        "accessionNumber",
        "filingDate",
        "reportDate",
        "acceptanceDateTime",
        "form",
        "fileNumber",
        "primaryDocument",
    ]
    rows: list[dict[str, Any]] = []
    for i in range(len(recent.get("accessionNumber", []))):
        form = recent.get("form", [None] * (i + 1))[i]
        filing_date = _parse_date(recent.get("filingDate", [None] * (i + 1))[i])
        report_date = _parse_date(recent.get("reportDate", [None] * (i + 1))[i])
        if not filing_date and not report_date:
            continue
        primary = recent.get("primaryDocument", [""] * (i + 1))[i]

        rows.append(
            {
                "cik": cik,
                "accession_number": recent.get("accessionNumber", [None] * (i + 1))[i],
                "form": form,
                "filing_date": filing_date,
                "report_date": report_date,
                "acceptance_datetime": recent.get("acceptanceDateTime", [None] * (i + 1))[i],
                "primary_document": primary if primary else None,
                "is_amendment": _parse_amendment(form),
            }
        )
    return rows
