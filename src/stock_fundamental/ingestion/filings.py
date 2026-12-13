from __future__ import annotations

from typing import Any

# P5-T1 R1: the live SEC submissions payload nests the recent-filings arrays
# under submissions["filings"]["recent"]; older cached payloads may still use
# the legacy top-level submissions["recent"]. Both are supported, with the
# nested form preferred.
_ARRAY_KEYS = (
    "accessionNumber",
    "filingDate",
    "reportDate",
    "acceptanceDateTime",
    "form",
    "fileNumber",
    "primaryDocument",
)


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


def base_form(form: str | None) -> str | None:
    """Base form with any amendment suffix stripped (10-K/A -> 10-K)."""
    if not form:
        return None
    return str(form).split("/", 1)[0] or None


def recent_filings_section(submissions: dict[str, Any]) -> dict[str, Any]:
    """Return the recent-filings array section from a submissions payload."""
    filings = submissions.get("filings")
    if isinstance(filings, dict) and isinstance(filings.get("recent"), dict):
        return filings["recent"]
    recent = submissions.get("recent")
    return recent if isinstance(recent, dict) else {}


def aux_filing_files(submissions: dict[str, Any]) -> list[dict[str, Any]]:
    """Auxiliary submissions files listed under filings.files.

    Each entry: {name, filingCount, filingFrom, filingTo}. Older filings beyond
    `recent` live in these files — without them the registry silently caps at
    ~1,000 filings per company.
    """
    filings = submissions.get("filings")
    if not isinstance(filings, dict):
        return []
    return [f for f in (filings.get("files") or []) if isinstance(f, dict) and f.get("name")]


def expected_filing_count(submissions: dict[str, Any]) -> int:
    """Expected registry rows: len(recent accessions) + sum(files[].filingCount)."""
    recent = recent_filings_section(submissions)
    total = len(recent.get("accessionNumber") or [])
    for f in aux_filing_files(submissions):
        try:
            total += int(f.get("filingCount") or 0)
        except (TypeError, ValueError):
            continue
    return total


def _at(seq: Any, i: int, default: Any = None) -> Any:
    return seq[i] if isinstance(seq, list) and i < len(seq) else default


def _rows_from_recent(cik: str, recent: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    accessions = recent.get("accessionNumber") or []
    for i in range(len(accessions)):
        form = _at(recent.get("form"), i)
        filing_date = _parse_date(_at(recent.get("filingDate"), i))
        report_date = _parse_date(_at(recent.get("reportDate"), i))
        if not filing_date and not report_date:
            continue
        primary = _at(recent.get("primaryDocument"), i)
        file_number = _at(recent.get("fileNumber"), i)

        rows.append(
            {
                "cik": cik,
                "accession_number": accessions[i],
                "form": form,
                "filing_date": filing_date,
                "report_date": report_date,
                "acceptance_datetime": _at(recent.get("acceptanceDateTime"), i),
                "primary_document": primary if primary else None,
                "file_number": str(file_number) if file_number else None,
                "is_amendment": _parse_amendment(form),
            }
        )
    return rows


def parse_recent_filings(cik: str, submissions: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract the `recent` filing list from a SEC submissions object."""
    return _rows_from_recent(cik, recent_filings_section(submissions))


def parse_aux_filings(cik: str, aux_payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse one auxiliary submissions file payload (filings.files[i].name).

    Aux payloads carry the same array-of-values structure as `filings.recent`
    but at the top level; tolerate a nested `recent` section as well.
    """
    if "accessionNumber" in aux_payload:
        return _rows_from_recent(cik, aux_payload)
    return _rows_from_recent(cik, recent_filings_section(aux_payload))


def parse_all_filings(
    cik: str,
    submissions: dict[str, Any],
    aux_payloads: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Union of `recent` + every aux payload, deduplicated on accession.

    On key collision the first occurrence wins after deterministic ordering
    (recent first, aux payloads in listed order); duplicate accessions across
    sections carry identical SEC content.
    """
    rows = parse_recent_filings(cik, submissions)
    for payload in aux_payloads or []:
        rows.extend(parse_aux_filings(cik, payload))
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda r: (str(r["accession_number"]), str(r["filing_date"] or ""))):
        accn = row["accession_number"]
        if accn and accn not in seen:
            seen.add(accn)
            unique.append(row)
    return unique
