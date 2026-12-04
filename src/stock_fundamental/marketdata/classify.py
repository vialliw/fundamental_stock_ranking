from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

from .canonical import canonical_decimal
from .provider import ProviderEvent

logger = logging.getLogger(__name__)

# Frozen canonical vocabulary (arch §3.6.3)
EVENT_CLASSES = frozenset(
    {
        "FORWARD_SPLIT",
        "REVERSE_SPLIT",
        "STOCK_DISTRIBUTION",
        "SPINOFF_DISTRIBUTION",
        "OTHER",
        "UNKNOWN",
    }
)

CLASSIFICATION_METHOD = "external_evidence"
CLASSIFICATION_VERSION = "ev1"
CLASSIFICATION_SOURCE = "curated_evidence_registry"

# DECIMAL(38,18): 20 integer digits + 18 fractional
_MAX_INT_DIGITS = 38 - 18
_MAX_FRAC_DIGITS = 18


@dataclass(frozen=True)
class ClassifiedEvent:
    """A provider event after corpus intake + classification."""

    ex_date: date
    factor_raw: str
    factor_decimal: Decimal | None     # None iff UNREPRESENTABLE
    factor_double: float | None        # float(decimal), NULL iff UNREPRESENTABLE
    factor_parse_status: str           # 'OK' | 'UNREPRESENTABLE'
    provider_event_type: str
    canonical_event_class: str         # frozen vocabulary
    classification_source: str | None
    classification_method: str
    classification_version: str
    classification_evidence_ref: str | None
    classification_status: str         # 'CONFIRMED' | 'UNVERIFIED'
    share_count_factor: Decimal | None
    share_factor_source: str | None
    share_factor_method: str | None
    share_factor_version: str | None
    share_factor_evidence_ref: str | None
    share_factor_status: str | None    # 'CONFIRMED' | 'UNVERIFIED' | None


def parse_factor(raw: str) -> tuple[Decimal | None, float | None, str]:
    """Provider-exact raw text -> canonical DECIMAL(38,18) + DOUBLE.

    Unrepresentable factors quarantine: (None, None, 'UNREPRESENTABLE').
    The DOUBLE is deterministically derived: exactly float(decimal).
    """
    try:
        dec = Decimal(raw)
    except InvalidOperation:
        return None, None, "UNREPRESENTABLE"
    if dec.is_nan() or dec.is_infinite():
        return None, None, "UNREPRESENTABLE"
    tup = dec.as_tuple()
    frac = -tup.exponent if tup.exponent < 0 else 0
    int_digits = len(tup.digits) - frac
    if int_digits > _MAX_INT_DIGITS or frac > _MAX_FRAC_DIGITS:
        return None, None, "UNREPRESENTABLE"
    # Normalize trailing zeros away for canonical identity, keeping the
    # parsed DECIMAL as the authoritative representation.
    dec = dec.normalize()
    return dec, float(dec), "OK"


def _registry_key(ticker: str, ex_date, factor: str) -> str:
    """Registry lookup key: ticker|ISO ex_date|canonical factor string.

    `factor` must already be in canonical decimal form
    (canonical_decimal output). ex_date may be a date or an ISO string —
    f-string rendering is identical for both.
    """
    return f"{ticker}|{ex_date}|{factor}"


def _canonical_factor(value) -> str:
    """Canonical factor string for registry keys — accepts yaml
    literals (str/int/float) and Decimals alike."""
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return canonical_decimal(dec)


class EvidenceRegistry:
    """Curated authoritative classification evidence.

    An event is CONFIRMED only when the registry carries an entry keyed
    by (ticker, ex_date, factor) supplying its canonical class plus an
    external evidence reference (SEC filing, exchange notice, etc.).
    Records absent from the registry are UNKNOWN/UNVERIFIED — never
    magnitude-derived.
    """

    def __init__(self, entries: dict[str, dict[str, str]] | None = None) -> None:
        self._entries = entries or {}

    @classmethod
    def empty(cls) -> "EvidenceRegistry":
        return cls({})

    @classmethod
    def from_yaml(cls, path: str | Path | None) -> "EvidenceRegistry":
        if path is None:
            return cls.empty()
        p = Path(path)
        if not p.exists():
            return cls.empty()
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        entries: dict[str, dict[str, str]] = {}
        for item in data.get("events", []) or []:
            key = _registry_key(
                item["ticker"], item["ex_date"],
                _canonical_factor(item["factor"]),
            )
            entries[key] = {
                "canonical_event_class": item["canonical_event_class"],
                "evidence_ref": item.get("evidence_ref", ""),
            }
        return cls(entries)

    def lookup(
        self, ticker: str, ex_date: date, factor_decimal: Decimal | None
    ) -> dict[str, str] | None:
        if factor_decimal is None:
            return None
        return self._entries.get(
            _registry_key(ticker, ex_date, canonical_decimal(factor_decimal))
        )


def classify_event(
    ticker: str, event: ProviderEvent, registry: EvidenceRegistry
) -> ClassifiedEvent | None:
    """Classify one provider event. Returns None for a proven
    non-transforming record (ordinary cash dividend — R0.3(b) proof),
    which is excluded at ingest and never stored.
    """
    factor_dec, factor_dbl, parse_status = parse_factor(event.factor_raw)

    if event.provider_event_type == "Dividends":
        # Ordinary cash dividends were proven non-transforming of the
        # normalized Close basis (R0.3(b) basis-equality proof): excluded
        # at ingest, never stored.
        return None

    entry = registry.lookup(ticker, event.ex_date, factor_dec)
    if entry is not None:
        cls = entry["canonical_event_class"]
        if cls not in EVENT_CLASSES:
            raise ValueError(
                f"evidence registry assigns unknown class {cls} to "
                f"{ticker} {event.ex_date}"
            )
        status = "CONFIRMED" if cls != "UNKNOWN" else "UNVERIFIED"
        if cls == "UNKNOWN":
            status = "UNVERIFIED"
        if cls == "OTHER":
            status = "CONFIRMED"
        evidence_ref = entry.get("evidence_ref")
        source = CLASSIFICATION_SOURCE
    else:
        cls = "UNKNOWN"
        status = "UNVERIFIED"
        evidence_ref = None
        source = None

    # Invariants: UNKNOWN => UNVERIFIED; OTHER => CONFIRMED.
    if cls == "UNKNOWN" and status != "UNVERIFIED":
        status = "UNVERIFIED"
    if cls == "OTHER":
        status = "CONFIRMED"

    # share_count_factor is definitional for split classes; NULL otherwise.
    share_count_factor = None
    share_status = None
    share_source = share_method = share_version = share_ref = None
    if cls in ("FORWARD_SPLIT", "REVERSE_SPLIT") and factor_dec is not None:
        share_count_factor = factor_dec
        share_status = "CONFIRMED"
        share_source = source
        share_method = CLASSIFICATION_METHOD
        share_version = CLASSIFICATION_VERSION
        share_ref = evidence_ref

    return ClassifiedEvent(
        ex_date=event.ex_date,
        factor_raw=event.factor_raw,
        factor_decimal=factor_dec,
        factor_double=factor_dbl,
        factor_parse_status=parse_status,
        provider_event_type=event.provider_event_type,
        canonical_event_class=cls,
        classification_source=source,
        classification_method=CLASSIFICATION_METHOD,
        classification_version=CLASSIFICATION_VERSION,
        classification_evidence_ref=evidence_ref,
        classification_status=status,
        share_count_factor=share_count_factor,
        share_factor_source=share_source,
        share_factor_method=share_method,
        share_factor_version=share_version,
        share_factor_evidence_ref=share_ref,
        share_factor_status=share_status,
    )


def event_identity_key(ev: ClassifiedEvent) -> tuple:
    """Deterministic corroborating evidence for cross-fetch matching
    (stream-set diff): ex_date + canonical class + canonical factor."""
    return (
        ev.ex_date.isoformat(),
        ev.canonical_event_class,
        str(ev.factor_decimal.normalize()) if ev.factor_decimal is not None else None,
    )
