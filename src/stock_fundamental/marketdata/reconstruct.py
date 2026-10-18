from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

from . import canonical

logger = logging.getLogger(__name__)

# Frozen failure-stage order (review-16): earliest stage with any failure
# wins; reasons are the deduplicated lexicographically-sorted set across
# all stages.
STAGE_ORDER = [
    "FACTOR_SET_CONSTRUCTION",
    "ELIGIBILITY",
    "QUALIFICATION",
    "ARITHMETIC",
]

REASON_STAGE = {
    "PAYLOAD_SERIALIZATION": "FACTOR_SET_CONSTRUCTION",
    "UNREPRESENTABLE_FACTOR": "ELIGIBILITY",
    "UNVERIFIED_EVENT": "ELIGIBILITY",
    "UNQUALIFIED_CLASS": "ELIGIBILITY",
    "QUALIFICATION_FAIL": "QUALIFICATION",
    "ARITHMETIC_INCONSISTENT": "ARITHMETIC",
}


@dataclass
class ReconstructionOutcome:
    """Result of one (ticker, price_date) reconstruction computation."""

    ticker: str
    price_date: date
    source: str
    provider_version: str
    reconstruction_version: str
    factor_set_hash: str | None
    factor_set_payload: bytes | None
    reconstruction_policy_hash: str | None
    reconstruction_policy_version: str | None
    normalized_close: float
    reconstruction_factor: float | None
    factor_event_count: int | None
    computed_close: float | None
    normalization_cutoff: date
    validation_result: str          # 'PASS' | 'FAIL'
    # Pair-level eligibility for the (factor_set, policy) pair —
    # identical to validation_result except that row-level inputs
    # outside the payload (stored_close / normalized_close, i.e.
    # ARITHMETIC_INCONSISTENT) do not demote it. The immutable
    # qualification pair must be a pure function of hash inputs.
    qualification_result: str       # 'PASS' | 'FAIL'
    failure_stage: str | None
    failure_reason: str | None
    validation_evidence_ref: str
    # window events that were payload-admissible (for factor-set insert)
    admitted_events: list[dict[str, Any]]
    # all events found in (D, V], including quarantined (audit)
    window_events: list[dict[str, Any]]


class ReconstructionEngine:
    """(D, V] bounded reconstruction inside the adapter boundary.

    Eligibility is fail-closed: every capital event in the window is
    either fully eligible or makes the dependent row UNAVAILABLE.
    """

    def __init__(
        self,
        *,
        provider: str,
        provider_version: str,
        reconstruction_version: str,
        policy_payload: dict[str, Any],
        policy_hash: str,
        qualified_classes: set[str],
        eligibility_rule_version: str,
    ) -> None:
        self.provider = provider
        self.provider_version = provider_version
        self.reconstruction_version = reconstruction_version
        self.policy_payload = policy_payload
        self.policy_hash = policy_hash
        self.policy_version = policy_payload["schema_version"]
        self.qualified_classes = qualified_classes
        self.eligibility_rule_version = eligibility_rule_version

    # -- window + eligibility ---------------------------------------------

    def window_events(
        self, events: list[dict[str, Any]], price_date: date, cutoff: date
    ) -> list[dict[str, Any]]:
        """Events E with D < E.ex_date <= V (strict ex_date > D)."""
        return [
            e
            for e in events
            if e["ex_date"] > price_date and e["ex_date"] <= cutoff
        ]

    def _event_failures(self, ev: dict[str, Any]) -> list[str]:
        reasons: list[str] = []
        if ev.get("factor_parse_status") != "OK":
            reasons.append("UNREPRESENTABLE_FACTOR")
        if ev.get("classification_status") != "CONFIRMED":
            reasons.append("UNVERIFIED_EVENT")
        elif ev.get("canonical_event_class") not in self.qualified_classes:
            reasons.append("UNQUALIFIED_CLASS")
        # complete provenance is part of CONFIRMED classification —
        # an entry reached CONFIRMED only with full five-field
        # provenance, so no separate check is needed here.
        return reasons

    def compute(
        self,
        *,
        ticker: str,
        price_date: date,
        source: str,
        normalized_close: float,
        events: list[dict[str, Any]],
        cutoff: date,
        stored_close: float | None = None,
    ) -> ReconstructionOutcome:
        """Compute one row's canonical close.

        `stored_close` is the persisted close when recomputing an
        existing row (price-correction path); arithmetic consistency is
        then enforced bit-exactly.
        """
        window = self.window_events(events, price_date, cutoff)
        reasons: set[str] = set()
        stage: str | None = None

        # Stage 1: factor-set construction — payload-admissible events
        # are all parseable events (quarantined never admitted).
        admissible = [
            e for e in window if e.get("factor_parse_status") == "OK"
        ]
        payload = None
        fsh = None
        try:
            payload = canonical.factor_set_payload(
                ticker=ticker,
                provider=self.provider,
                provider_version=self.provider_version,
                reconstruction_version=self.reconstruction_version,
                normalization_cutoff=cutoff,
                events=admissible,
            )
            fsh, payload_bytes = canonical.factor_set_hash(payload)
        except Exception:
            reasons.add("PAYLOAD_SERIALIZATION")
            payload_bytes = None

        # Stage 2: eligibility over the FULL window (quarantined too).
        for e in window:
            reasons.update(self._event_failures(e))

        # Stage 3: qualification is recorded separately per
        # (factor_set_hash, policy_hash) pair — at compute time the row
        # passes this stage when eligibility produced no reasons.
        # Stage 4: arithmetic — deterministic operand order per the
        # frozen rule: event DOUBLEs ascending (ex_date, dup_ord),
        # then x normalized_close.
        computed_close: float | None = None
        factor: float | None = None
        if not reasons and fsh is not None:
            # Frozen operand order = the canonical payload sort
            # (ex_date, class, factor, status, version); float mul in
            # that order is the single bit-exact rule.
            ordered = sorted(
                admissible,
                key=lambda e: (
                    e["ex_date"],
                    e["canonical_event_class"],
                    str(e.get("capital_adjustment_factor_decimal")),
                    e["classification_status"],
                    e["classification_version"],
                ),
            )
            factor = 1.0
            for e in ordered:
                factor = factor * float(e["capital_adjustment_factor"])
            computed_close = normalized_close * factor
            if stored_close is not None and computed_close != stored_close:
                reasons.add("ARITHMETIC_INCONSISTENT")

        if reasons:
            stage = min(
                (REASON_STAGE[r] for r in reasons),
                key=STAGE_ORDER.index,
            )
            validation_result = "FAIL"
            # Failed rows never publish a computed close or factor
            computed_close = None
            factor = None
        else:
            validation_result = "PASS"

        qualification_result = (
            "FAIL"
            if reasons - {"ARITHMETIC_INCONSISTENT"}
            else "PASS"
        )

        return ReconstructionOutcome(
            ticker=ticker,
            price_date=price_date,
            source=source,
            provider_version=self.provider_version,
            reconstruction_version=self.reconstruction_version,
            factor_set_hash=fsh,
            factor_set_payload=payload_bytes,
            reconstruction_policy_hash=(
                self.policy_hash if fsh is not None else None
            ),
            reconstruction_policy_version=(
                self.policy_version if fsh is not None else None
            ),
            normalized_close=normalized_close,
            reconstruction_factor=factor,
            factor_event_count=len(admissible) if fsh is not None else None,
            computed_close=computed_close,
            normalization_cutoff=cutoff,
            validation_result=validation_result,
            qualification_result=qualification_result,
            failure_stage=stage,
            failure_reason=(
                ",".join(sorted(reasons)) if reasons else None
            ),
            validation_evidence_ref="reconstruction-engine-v1",
            admitted_events=admissible,
            window_events=window,
        )
