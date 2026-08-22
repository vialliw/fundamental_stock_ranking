from __future__ import annotations

from typing import Any


def validate_submissions(data: Any, cik: str) -> None:
    if not isinstance(data, dict):
        raise ValueError(f"submissions for {cik} is not a JSON object")
    if "cik" not in data:
        raise ValueError(f"submissions for {cik} missing 'cik' field")


def validate_companyfacts(data: Any, cik: str) -> None:
    if not isinstance(data, dict):
        raise ValueError(f"companyfacts for {cik} is not a JSON object")
    if "facts" not in data:
        raise ValueError(f"companyfacts for {cik} missing 'facts'")
