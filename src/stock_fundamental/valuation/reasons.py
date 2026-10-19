"""Missing-reason vocabulary and canonical reasons JSON (P3.2 v7).

Frozen vocabulary + precedence:
    MISSING_PRICE > STALE_PRICE > RECONSTRUCTION_UNAVAILABLE >
    INCOMPATIBLE_CURRENCY > MISSING_DENOMINATOR >
    NON_POSITIVE_DENOMINATOR
(INSUFFICIENT_BENCHMARK is reserved for P3.3 — never emitted here.)
"""

from __future__ import annotations

from .canonical import canonical_json, parse_canonical_json

MISSING_PRICE = "MISSING_PRICE"
STALE_PRICE = "STALE_PRICE"
RECONSTRUCTION_UNAVAILABLE = "RECONSTRUCTION_UNAVAILABLE"
INCOMPATIBLE_CURRENCY = "INCOMPATIBLE_CURRENCY"
MISSING_DENOMINATOR = "MISSING_DENOMINATOR"
NON_POSITIVE_DENOMINATOR = "NON_POSITIVE_DENOMINATOR"

VALID_REASONS: frozenset[str] = frozenset(
    {
        MISSING_PRICE,
        STALE_PRICE,
        RECONSTRUCTION_UNAVAILABLE,
        INCOMPATIBLE_CURRENCY,
        MISSING_DENOMINATOR,
        NON_POSITIVE_DENOMINATOR,
    }
)

# Higher index = lower precedence; reason at index 0 wins a merge.
_PRECEDENCE: tuple[str, ...] = (
    MISSING_PRICE,
    STALE_PRICE,
    RECONSTRUCTION_UNAVAILABLE,
    INCOMPATIBLE_CURRENCY,
    MISSING_DENOMINATOR,
    NON_POSITIVE_DENOMINATOR,
)

_RANK = {r: i for i, r in enumerate(_PRECEDENCE)}

METRIC_NAMES: tuple[str, ...] = (
    "market_cap",
    "enterprise_value",
    "pe_ttm",
    "ev_ebitda",
    "ev_sales",
    "p_fcf",
    "fcf_yield",
    "peg",
)


def dominant_reason(reasons: list[str]) -> str | None:
    """Highest-precedence reason in the list (None for empty)."""
    if not reasons:
        return None
    for r in reasons:
        if r not in _RANK:
            raise ValueError(f"unknown missing reason {r!r}")
    return min(reasons, key=lambda r: _RANK[r])


def reasons_payload(reasons: dict[str, str]) -> str:
    """Canonical JSON for valuation_missing_reasons.

    Exact metric-name keys, exact reason values, only NULL metrics
    listed, deterministic order, {} for a clean row.
    """
    for metric, reason in reasons.items():
        if metric not in METRIC_NAMES:
            raise ValueError(f"unknown valuation metric {metric!r}")
        if reason not in VALID_REASONS:
            raise ValueError(f"unknown missing reason {reason!r}")
    ordered = {m: reasons[m] for m in METRIC_NAMES if m in reasons}
    return canonical_json(ordered)


def parse_reasons(text: str) -> dict[str, str]:
    """Duplicate-aware parse + vocabulary validation."""
    obj = parse_canonical_json(text)
    if not isinstance(obj, dict):
        raise ValueError("valuation_missing_reasons must be a JSON object")
    for metric, reason in obj.items():
        if metric not in METRIC_NAMES:
            raise ValueError(f"unknown valuation metric {metric!r}")
        if reason not in VALID_REASONS:
            raise ValueError(f"unknown missing reason {reason!r}")
    return obj
