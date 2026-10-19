"""Canonical JSON + fact-identity hashing (P3.2 v7).

Canonical serialization: json.dumps(obj, sort_keys=True,
separators=(",", ":")). Duplicate-aware parsing rejects repeated
object keys — provenance JSON is never silently misread.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any


def _default(value: Any) -> Any:
    try:
        import pandas as _pd

        if _pd.isna(value) and not isinstance(value, (list, dict, bool)):
            return None
    except Exception:
        pass
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    try:
        import numpy as _np

        if isinstance(value, _np.integer):
            return int(value)
        if isinstance(value, _np.floating):
            return float(value)
        if isinstance(value, _np.bool_):
            return bool(value)
    except Exception:
        pass
    raise TypeError(f"cannot canonically serialize {type(value)!r}")


def canonical_json(obj: Any) -> str:
    """Sorted-key, no-whitespace canonical JSON."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_default)


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError(f"duplicate key {key!r} in canonical JSON payload")
        obj[key] = val
    return obj


def parse_canonical_json(text: str) -> Any:
    """Parse JSON rejecting duplicate object keys (fail fast)."""
    return json.loads(text, object_pairs_hook=_reject_duplicates)


# Frozen field order for fact-identity-v1 (R8a): the complete R1 fact
# identity tuple; NULL encodes as JSON null in the canonical string.
FACT_IDENTITY_FIELDS: tuple[str, ...] = (
    "cik",
    "ticker",
    "taxonomy",
    "concept",
    "accn",
    "filed",
    "form",
    "fy",
    "fp",
    "frame",
    "start_date",
    "end_date",
    "instant_date",
    "unit",
    "value",
)


def _na_to_none(value: Any) -> Any:
    try:
        import pandas as _pd

        if _pd.isna(value) and not isinstance(value, (list, dict, bool)):
            return None
    except Exception:
        pass
    return value


def fact_identity(fact: dict[str, Any]) -> dict[str, Any]:
    """Canonical identity dict over the frozen field order. taxonomy is
    derived from a prefixed concept ("dei:X") when not supplied so the
    hash is stable between raw and normalized fact shapes."""
    out = {k: _na_to_none(fact.get(k)) for k in FACT_IDENTITY_FIELDS}
    if out["taxonomy"] is None:
        concept = out.get("concept")
        if isinstance(concept, str) and ":" in concept:
            out["taxonomy"] = concept.split(":", 1)[0]
    # numeric value canonically integral-normalized (100.0 == 100 across
    # pandas/SQL round-trips)
    v = out.get("value")
    if isinstance(v, float) and v.is_integer():
        out["value"] = int(v)
    return out


def fact_identity_hash(fact: dict[str, Any]) -> str:
    """SHA-256 over the canonical serialization of the full identity."""
    return hashlib.sha256(
        canonical_json(fact_identity(fact)).encode("utf-8")
    ).hexdigest()
