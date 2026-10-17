from __future__ import annotations

import logging
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any


def pd_to_date(v) -> date:
    # datetime and pandas.Timestamp -> plain date
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])

from .classify import (
    ClassifiedEvent,
    classify_event,
    EvidenceRegistry,
    event_identity_key,
)
from .provider import ProviderEvent

logger = logging.getLogger(__name__)

EVENT_IDENTITY_METHOD = "stream_set_diff"
EVENT_IDENTITY_VERSION = "v1"

_MATCH_COLS = (
    "ex_date",
    "canonical_event_class",
    "capital_adjustment_factor_decimal",
)


class MarketEventStore:
    """Canonical active corporate-action corpus + immutable tombstone
    history. Stream-set diff supplies cross-fetch correspondence."""

    def __init__(self, db, registry: EvidenceRegistry) -> None:
        self.db = db
        self.registry = registry

    # -- read side ---------------------------------------------------------

    def active_events(self, ticker: str, source: str) -> list[dict[str, Any]]:
        df = self.db.query_df(
            "SELECT * FROM market_corporate_actions "
            "WHERE ticker = ? AND source = ?",
            [ticker, source],
        )
        if df.empty:
            return []
        rows = df.to_dict("records")
        for r in rows:
            r["ex_date"] = pd_to_date(r["ex_date"])
            # DECIMAL(38,18) round-trips with 18 fractional digits; keep
            # it a Decimal (authoritative) — canonical_decimal trims.
            v = r.get("capital_adjustment_factor_decimal")
            if v is not None and not isinstance(v, Decimal):
                r["capital_adjustment_factor_decimal"] = Decimal(str(v))
        return rows

    # -- write side --------------------------------------------------------

    def ingest_stream(
        self,
        ticker: str,
        source: str,
        stream: list[ProviderEvent],
        retrieved_at: datetime,
    ) -> dict[str, Any]:
        """Fail-closed corpus intake + stream-set diff reconciliation.

        Returns a summary dict including any ambiguity that must mark
        dependent ranges UNAVAILABLE.
        """
        classified: list[ClassifiedEvent] = []
        for ev in stream:
            ce = classify_event(ticker, ev, self.registry)
            if ce is not None:
                classified.append(ce)

        changes: list[dict[str, Any]] = []
        existing = self.active_events(ticker, source)
        existing_by_key = {}
        for row in existing:
            dec = row["capital_adjustment_factor_decimal"]
            key = (
                row["ex_date"].isoformat(),
                row["canonical_event_class"],
                str(dec.normalize()) if isinstance(dec, Decimal) else None,
            )
            existing_by_key.setdefault(key, []).append(row)

        now = retrieved_at
        matched_existing: set[str] = set()
        ambiguous = False
        new_events: list[ClassifiedEvent] = []

        for ce in classified:
            key = event_identity_key(ce)
            cands = existing_by_key.get(key, [])
            cands = [r for r in cands if r["event_lineage_id"] not in matched_existing]
            if len(cands) == 1:
                matched_existing.add(cands[0]["event_lineage_id"])
                continue  # unchanged event; nothing to write
            if len(cands) > 1:
                ambiguous = True  # duplicate corroborating keys — no merge
                continue
            # No exact match. Check near-identity (same ex_date) — a
            # correction updates the existing event only when the
            # same-ex_date correspondence is unique on both sides.
            same_date_existing = [
                r
                for r in existing
                if r["ex_date"] == ce.ex_date
                and r["event_lineage_id"] not in matched_existing
            ]
            same_date_stream = [
                c
                for c in classified
                if c.ex_date.isoformat() == ce.ex_date.isoformat()
            ]
            if len(same_date_existing) == 1 and len(same_date_stream) == 1:
                # deterministic single-correspondent correction
                old = same_date_existing[0]
                matched_existing.add(old["event_lineage_id"])
                self._update_event(
                    ticker, source, old["event_lineage_id"], ce, now,
                    action="UPDATED", reason="stream_factor_or_class_change",
                )
                changes.append(
                    {
                        "kind": "updated",
                        "event_lineage_id": old["event_lineage_id"],
                        "ex_dates": [
                            pd_to_date(old["ex_date"]), ce.ex_date
                        ],
                    }
                )
            elif len(same_date_existing) > 0 or len(same_date_stream) > 1:
                ambiguous = True  # ambiguous nearby events — no merge
                new_events.append(ce)
            else:
                new_events.append(ce)

        # Stream events not matched to any existing row => OBSERVED new
        for ce in new_events:
            lineage_id = uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"ca:{ticker}|{source}|{ce.ex_date.isoformat()}|"
                f"{ce.canonical_event_class}|{ce.factor_raw}|{now.isoformat()}",
            ).hex
            self._insert_event(ticker, source, lineage_id, ce, now,
                               action="OBSERVED")
            changes.append(
                {
                    "kind": "added",
                    "event_lineage_id": lineage_id,
                    "ex_dates": [ce.ex_date],
                }
            )

        # Canonical events absent from the new stream => REMOVED
        for row in existing:
            if row["event_lineage_id"] not in matched_existing:
                self._remove_event(ticker, source, row, now)
                changes.append(
                    {
                        "kind": "removed",
                        "event_lineage_id": row["event_lineage_id"],
                        "ex_dates": [pd_to_date(row["ex_date"])],
                    }
                )

        return {
            "ticker": ticker,
            "events_active": len(self.active_events(ticker, source)),
            "ambiguous_correspondence": ambiguous,
            "new": len(new_events),
            "removed": len(existing) - len(matched_existing),
            "changes": changes,
        }

    # -- internals ---------------------------------------------------------

    def _insert_event(self, ticker, source, lineage_id, ce: ClassifiedEvent,
                      now, action):
        row = self._event_row(ticker, source, lineage_id, ce, now)
        self.db.execute(
            """INSERT OR REPLACE INTO market_corporate_actions
               (ticker, source, event_lineage_id, ex_date,
                capital_adjustment_factor_raw,
                capital_adjustment_factor_decimal,
                capital_adjustment_factor, factor_parse_status,
                provider_event_type, canonical_event_class,
                classification_source, classification_method,
                classification_version, classification_evidence_ref,
                classification_status, share_count_factor,
                share_factor_source, share_factor_method,
                share_factor_version, share_factor_evidence_ref,
                share_factor_status, event_identity_method,
                event_identity_version, source_event_id, retrieved_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            row,
        )
        self._append_history(row, action, None, now)

    def _update_event(self, ticker, source, lineage_id, ce, now,
                      action, reason):
        # tombstone the old row, persist the corrected snapshot
        old = self.db.query_df(
            "SELECT * FROM market_corporate_actions WHERE ticker=? AND "
            "source=? AND event_lineage_id=?",
            [ticker, source, lineage_id],
        )
        if not old.empty:
            self._append_history(
                old.iloc[0].to_dict(), action, reason, now
            )
        row = self._event_row(ticker, source, lineage_id, ce, now)
        self.db.execute(
            """INSERT OR REPLACE INTO market_corporate_actions
               (ticker, source, event_lineage_id, ex_date,
                capital_adjustment_factor_raw,
                capital_adjustment_factor_decimal,
                capital_adjustment_factor, factor_parse_status,
                provider_event_type, canonical_event_class,
                classification_source, classification_method,
                classification_version, classification_evidence_ref,
                classification_status, share_count_factor,
                share_factor_source, share_factor_method,
                share_factor_version, share_factor_evidence_ref,
                share_factor_status, event_identity_method,
                event_identity_version, source_event_id, retrieved_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            row,
        )
        self._append_history(row, action, reason, now)

    def _remove_event(self, ticker, source, row, now):
        self.db.execute(
            "DELETE FROM market_corporate_actions WHERE ticker=? AND "
            "source=? AND event_lineage_id=?",
            [ticker, source, row["event_lineage_id"]],
        )
        self._append_history(row, "REMOVED", "absent_from_stream", now)

    def _event_row(self, ticker, source, lineage_id, ce: ClassifiedEvent, now):
        return [
            ticker, source, lineage_id, ce.ex_date,
            ce.factor_raw,
            str(ce.factor_decimal) if ce.factor_decimal is not None else None,
            ce.factor_double,
            ce.factor_parse_status,
            ce.provider_event_type,
            ce.canonical_event_class,
            ce.classification_source,
            ce.classification_method,
            ce.classification_version,
            ce.classification_evidence_ref,
            ce.classification_status,
            str(ce.share_count_factor) if ce.share_count_factor is not None else None,
            ce.share_factor_source,
            ce.share_factor_method,
            ce.share_factor_version,
            ce.share_factor_evidence_ref,
            ce.share_factor_status,
            EVENT_IDENTITY_METHOD,
            EVENT_IDENTITY_VERSION,
            None,  # source_event_id — provider supplies none (R0.10)
            now,
        ]

    def _append_history(self, row, action, reason, now):
        # _event_row returns a list; normalize via column list
        if isinstance(row, list):
            cols = [
                "ticker", "source", "event_lineage_id", "ex_date",
                "capital_adjustment_factor_raw",
                "capital_adjustment_factor_decimal",
                "capital_adjustment_factor", "factor_parse_status",
                "provider_event_type", "canonical_event_class",
                "classification_source", "classification_method",
                "classification_version", "classification_evidence_ref",
                "classification_status", "share_count_factor",
                "share_factor_source", "share_factor_method",
                "share_factor_version", "share_factor_evidence_ref",
                "share_factor_status", "event_identity_method",
                "event_identity_version", "source_event_id", "retrieved_at",
            ]
            vals = dict(zip(cols, row))
        elif isinstance(row, dict):
            vals = row
        else:
            raise ValueError("history snapshot requires row dict or list")
        # DB-read dicts carry NaN/NaT for NULLs — normalize to None
        import pandas as _pd

        def _norm(v):
            try:
                if _pd.isna(v):
                    return None
            except (TypeError, ValueError):
                pass
            return v

        vals = {k: _norm(v) for k, v in vals.items()}
        self.db.execute(
            """INSERT INTO market_corporate_action_history
               (history_action, reason, matching_outcome, recorded_at,
                ticker, source, event_lineage_id, ex_date,
                capital_adjustment_factor_raw,
                capital_adjustment_factor_decimal,
                capital_adjustment_factor, provider_event_type,
                canonical_event_class, classification_source,
                classification_method, classification_version,
                classification_evidence_ref, classification_status,
                share_count_factor, share_factor_source,
                share_factor_method, share_factor_version,
                share_factor_evidence_ref, share_factor_status,
                event_identity_method, event_identity_version,
                source_event_id, factor_parse_status, retrieved_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                action, reason, vals.get("matching_outcome"), now,
                vals.get("ticker"), vals.get("source"),
                vals.get("event_lineage_id"), vals.get("ex_date"),
                vals.get("capital_adjustment_factor_raw"),
                vals.get("capital_adjustment_factor_decimal"),
                vals.get("capital_adjustment_factor"),
                vals.get("provider_event_type"),
                vals.get("canonical_event_class"),
                vals.get("classification_source"),
                vals.get("classification_method"),
                vals.get("classification_version"),
                vals.get("classification_evidence_ref"),
                vals.get("classification_status"),
                vals.get("share_count_factor"),
                vals.get("share_factor_source"),
                vals.get("share_factor_method"),
                vals.get("share_factor_version"),
                vals.get("share_factor_evidence_ref"),
                vals.get("share_factor_status"),
                vals.get("event_identity_method"),
                vals.get("event_identity_version"),
                vals.get("source_event_id"),
                vals.get("factor_parse_status"),
                vals.get("retrieved_at"),
            ],
        )
