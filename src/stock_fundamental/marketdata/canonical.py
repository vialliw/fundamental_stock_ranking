from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Any

FACTOR_SET_SCHEMA_VERSION = "factor-set-v1"
POLICY_SCHEMA_VERSION = "reconstruction-policy-v1"


def canonical_decimal(value: Decimal) -> str:
    """Canonical decimal string: no exponent, leading zeros stripped
    (one '0' kept), trailing fractional zeros trimmed, bare '.' dropped.

    "4"/"4.0"/"4.000" -> "4"; "0.125" -> "0.125".
    """
    if not isinstance(value, Decimal):
        raise TypeError("canonical_decimal requires Decimal")
    if value.is_nan() or value.is_infinite():
        raise ValueError("non-finite Decimal cannot be canonicalized")
    # format 'f' removes exponent notation
    s = format(value, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s in ("", "-"):
        s = "0"
    if s.startswith("-0") and Decimal(s) == 0:
        s = "0"
    return s


def _json_value(v: Any) -> Any:
    if isinstance(v, Decimal):
        return canonical_decimal(v)
    if isinstance(v, (date,)):
        return v.isoformat()
    return v


def canonical_json(payload: dict[str, Any]) -> bytes:
    """Serialize a closed payload: UTF-8 no BOM, compact separators,
    keys exactly in insertion order, null/[]/{} literal encodings."""
    def convert(o: Any) -> Any:
        if isinstance(o, dict):
            return {k: convert(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [convert(v) for v in o]
        return _json_value(o)

    return json.dumps(
        convert(payload), separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256_hex(payload_bytes: bytes) -> str:
    return hashlib.sha256(payload_bytes).hexdigest()


def factor_set_payload(
    *,
    ticker: str,
    provider: str,
    provider_version: str,
    reconstruction_version: str,
    normalization_cutoff: date,
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Closed factor-set-v1 payload.

    `events` are payload-admitted events only (quarantined /
    UNREPRESENTABLE events are never admitted — arch §3.6.4). Each
    event carries the frozen field set; `dup_ord` is the 0-based
    ordinal inside the group sharing an identical sort key.

    Sort: (ex_date, canonical_event_class, capital_adjustment_factor_
    decimal, classification_status, classification_version) ascending.
    """
    sortable = []
    for e in events:
        sortable.append(
            {
                "ex_date": e["ex_date"],
                "canonical_event_class": e["canonical_event_class"],
                "capital_adjustment_factor": e[
                    "capital_adjustment_factor_decimal"
                ],
                "classification_status": e["classification_status"],
                "classification_version": e["classification_version"],
            }
        )
    sortable.sort(
        key=lambda e: (
            e["ex_date"],
            e["canonical_event_class"],
            e["capital_adjustment_factor"],
            e["classification_status"],
            e["classification_version"],
        )
    )
    out_events: list[dict[str, Any]] = []
    prev_key = None
    dup_ord = 0
    for e in sortable:
        key = (
            e["ex_date"],
            e["canonical_event_class"],
            e["capital_adjustment_factor"],
            e["classification_status"],
            e["classification_version"],
        )
        if key == prev_key:
            dup_ord += 1
        else:
            dup_ord = 0
            prev_key = key
        out_events.append(
            {
                "ex_date": e["ex_date"],
                "canonical_event_class": e["canonical_event_class"],
                "capital_adjustment_factor": e["capital_adjustment_factor"],
                "classification_status": e["classification_status"],
                "classification_version": e["classification_version"],
                "dup_ord": dup_ord,
            }
        )
    return {
        "schema_version": FACTOR_SET_SCHEMA_VERSION,
        "ticker": ticker,
        "provider": provider,
        "provider_version": provider_version,
        "reconstruction_version": reconstruction_version,
        "normalization_cutoff": normalization_cutoff,
        "events": out_events,
    }


def factor_set_hash(payload: dict[str, Any]) -> tuple[str, bytes]:
    data = canonical_json(payload)
    return sha256_hex(data), data


def policy_payload(
    *,
    provider: str,
    provider_version: str,
    reconstruction_version: str,
    qualified_classes: list[str],
    classes: dict[str, dict[str, Any]],
    eligibility_rule_version: str,
) -> dict[str, Any]:
    """Closed reconstruction-policy-v1 payload.

    Envelope order frozen: schema_version, provider, provider_version,
    reconstruction_version, qualified_classes, classes,
    eligibility_rule_version. `qualified_classes` sorted
    lexicographically; `classes` contains exactly the qualified_classes
    members with keys sorted lexicographically; inner class-object key
    order frozen: tolerance_abs, tolerance_rel, calibration_version,
    boundary_rule.
    """
    qc = sorted(qualified_classes)
    cls: dict[str, Any] = {}
    for name in sorted(classes.keys()):
        if name not in qc:
            continue
        c = classes[name]
        cls[name] = {
            "tolerance_abs": c.get("tolerance_abs"),
            "tolerance_rel": c.get("tolerance_rel"),
            "calibration_version": c.get("calibration_version"),
            "boundary_rule": c.get("boundary_rule"),
        }
    return {
        "schema_version": POLICY_SCHEMA_VERSION,
        "provider": provider,
        "provider_version": provider_version,
        "reconstruction_version": reconstruction_version,
        "qualified_classes": qc,
        "classes": cls,
        "eligibility_rule_version": eligibility_rule_version,
    }


def policy_hash(payload: dict[str, Any]) -> tuple[str, bytes]:
    data = canonical_json(payload)
    return sha256_hex(data), data
