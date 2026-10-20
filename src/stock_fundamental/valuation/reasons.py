"""Missing-reason vocabulary and canonical reasons JSON (P3.2 v7).

Frozen vocabulary + precedence:
    MISSING_PRICE > STALE_PRICE > RECONSTRUCTION_UNAVAILABLE >
    INCOMPATIBLE_CURRENCY > MISSING_DENOMINATOR >
    NON_POSITIVE_DENOMINATOR
(INSUFFICIENT_BENCHMARK is reserved for the P3.3 relative channel —
it is never an absolute missing reason; see the dedicated vocabulary
below.)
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


# ---- P3.3 relative-valuation reasons (dedicated, isolated channel) ----
#
# valuation_relative_reasons documents why a *non-NULL* metric has no
# declared-dimension cheap percentile. It is deliberately a separate
# vocabulary + validator from the P3.2 absolute channel above (review-1
# MF4): reasons here must never validate as absolute missing reasons.

INSUFFICIENT_BENCHMARK = "INSUFFICIENT_BENCHMARK"
NO_GROUP = "NO_GROUP"

VALID_RELATIVE_REASONS: frozenset[str] = frozenset(
    {INSUFFICIENT_BENCHMARK, NO_GROUP}
)

# The frozen P3.3 relative-metric set (review-1 MF1/Q1) and allowed
# dimensions. RELATIVE_METRIC_NAMES is also imported by
# config.models.ValuationConfig to enforce the frozen key set.
RELATIVE_METRIC_NAMES: tuple[str, ...] = (
    "pe_ttm",
    "ev_ebitda",
    "ev_sales",
    "p_fcf",
    "fcf_yield",
    "peg",
)
RELATIVE_DIMENSIONS: tuple[str, ...] = ("peer_group", "industry")


def _parse_relative_key(key: str) -> tuple[str, str]:
    """Split a '{metric}_{dimension}' key; fail fast on malformed."""
    for dim in RELATIVE_DIMENSIONS:
        if key.endswith(f"_{dim}"):
            metric = key[: -len(dim) - 1]
            if metric in RELATIVE_METRIC_NAMES:
                return metric, dim
            raise ValueError(f"unknown relative metric {metric!r}")
    raise ValueError(f"malformed relative reason key {key!r}")


def relative_reasons_payload(reasons: dict[str, str]) -> str:
    """Canonical JSON for valuation_relative_reasons.

    Keys are '{metric}_{dimension}' over the frozen set; values are
    VALID_RELATIVE_REASONS; deterministic metric-then-dimension order;
    {} for a clean evaluated row.
    """
    parsed = {}
    for key, reason in reasons.items():
        metric, dim = _parse_relative_key(key)
        if reason not in VALID_RELATIVE_REASONS:
            raise ValueError(f"unknown relative reason {reason!r}")
        parsed[(RELATIVE_METRIC_NAMES.index(metric),
                RELATIVE_DIMENSIONS.index(dim))] = (key, reason)
    ordered = {
        k: r for _, (k, r) in sorted(parsed.items())
    }
    return canonical_json(ordered)


def parse_relative_reasons(text: str) -> dict[str, str]:
    """Duplicate-aware parse + dedicated vocabulary validation."""
    obj = parse_canonical_json(text)
    if not isinstance(obj, dict):
        raise ValueError("valuation_relative_reasons must be a JSON object")
    for key, reason in obj.items():
        _parse_relative_key(key)
        if reason not in VALID_RELATIVE_REASONS:
            raise ValueError(f"unknown relative reason {reason!r}")
    return obj
