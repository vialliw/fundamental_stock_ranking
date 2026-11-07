"""P3.9 class-binding registry — append-only write machinery +
deterministic as-of resolver (spec v4 R0/R4/R7/R9/R10).

The registry is the sole authority for class→listing economic
equivalence (O3 ruling). ``issuer_class_fact_bindings`` is a
deterministic derived cache carrying registry binding ids + version
provenance — it must never independently authorize equivalence.

Tables (DDL in ``storage/duckdb.py``):
- ``class_bindings`` — immutable evidence rows; NO status column.
- ``binding_events`` — append-only lifecycle stream
  (SUSPENDED / REINSTATED / TERMINATED), each with its own
  ``effective_from`` / ``evidence_known_at`` dual timestamps.
- ``binding_reviews`` — append-only human adjudication
  (APPROVED / REJECTED / REVOKED).
- ``class_inventory`` — per issuer-as-of enumeration of disclosed
  economic ownership units + provenance (R8).

Append-only contract: this module exposes ONLY insert helpers. There is
no code path anywhere that modifies or removes rows from these tables;
corrections arrive exclusively as new rows (superseding bindings, new
events, new reviews, new inventories).

Usability predicate (R0/R4/R9/R10) — a binding row ``b`` is *usable* at
UTC instant ``cutoff`` iff ALL of:

1. ``b.effective_from <= cutoff`` AND ``b.evidence_accepted_at <=
   cutoff`` (dual PIT gate — an SEC acceptance later than the price-
   observation instant never authorizes that valuation, even on the
   same calendar day);
2. among ``binding_reviews`` for ``b`` (subject_type='BINDING') with
   ``review_at <= cutoff`` the latest decision — ordered by
   (review_at, review_id) — is APPROVED. Pending / REJECTED / REVOKED
   latest states fail closed (R3-B2). A REVOKED after the approval, or
   a REJECTED recorded later, both unapprove; an approval at an instant
   after the cutoff is invisible as-of;
3. the visible lifecycle replay ends ACTIVE: over ``binding_events``
   with ``effective_from <= cutoff AND evidence_known_at <= cutoff``,
   sorted by (effective_from, evidence_known_at, event_id), any visible
   TERMINATED is final and irreversible (REINSTATED can never undo it);
   otherwise SUSPENDED marks the binding suspended and REINSTATED
   clears only a prior SUSPENDED. A suspension whose evidence was not
   yet known at the cutoff is invisible — history is never
   retroactively invalidated (R2-B1);
4. no usable row supersedes ``b`` — following ``supersedes`` links from
   every usable row, all usable ancestors are shadowed (the newest
   usable row in a supersession chain wins; cycles are rejected at
   write time so the walk terminates).

Selection (R4): among surviving candidates for (cik, class_label),
rows whose valuation-determining terms — binding_type, target_ticker,
conversion_direction, conversion_ratio, conversion_restrictions —
differ are CONFLICTING and the class resolves NULL (fail closed).
Equivalent nonconflicting rows resolve by deterministic tie-break:
earliest ``evidence_accepted_at``, then lowest ``binding_id``.

``cutoff`` is a UTC instant (the price-observation timestamp, e.g. the
regular-session close), never a bare calendar date — passing a
``datetime.date`` raises ``ValueError``.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import pandas as pd

from ..sec.filing_shares import member_class_letters
from .canonical import canonical_json, parse_canonical_json

BINDING_TYPES = frozenset(
    {
        "LISTED_TICKER",
        "CONVERTIBLE_EQUIVALENT",
        "UNLISTED_EQUIVALENT",
        "UNLISTED_NONBINDING",
        "ADR_RATIO",
    }
)

# Binding types whose resolution can authorize a valuation leg (R9) —
# UNLISTED_NONBINDING is a non-authorizing record: it documents that no
# usable listing exists for the class.
VALUATION_AUTHORIZING_TYPES = frozenset(
    {
        "LISTED_TICKER",
        "CONVERTIBLE_EQUIVALENT",
        "UNLISTED_EQUIVALENT",
        "ADR_RATIO",
    }
)

EVENT_TYPES = frozenset({"SUSPENDED", "REINSTATED", "TERMINATED"})
REVIEW_DECISIONS = frozenset({"APPROVED", "REJECTED", "REVOKED"})
SUBJECT_TYPES = frozenset({"BINDING", "INVENTORY", "VERDICT"})

# Generic class labels in the P3.8 member_class vocabulary that carry
# no letter token but still denote an economic unit.
GENERIC_CLASS_LABELS = frozenset({"COMMON", "ORDINARY"})

DERIVED_CACHE_TABLE = "issuer_class_fact_bindings"


class BindingWriteError(ValueError):
    """Registry write-contract violation — the row is refused."""


# ------------------------------------------------------------ helpers


def _records(db: Any, sql: str, params: list[Any]) -> list[dict[str, Any]]:
    """Run ``sql`` returning a list of dicts; works on a DuckDBManager
    or a raw duckdb connection."""
    if hasattr(db, "query_df"):
        return db.query_df(sql, params).to_dict("records")
    return db.execute(sql, params).fetchdf().to_dict("records")


def _exec(db: Any, sql: str, params: list[Any]) -> None:
    db.execute(sql, params)


def _instant(v: Any, field: str, *, allow_none: bool = False) -> Any:
    """Normalize an instant to a naive-UTC Timestamp.

    Naive inputs are interpreted as UTC (the store convention). Aware
    inputs are converted to UTC then stripped. ``date`` objects are
    refused: the registry reasons over instants, never calendar dates.
    """
    if v is None:
        if allow_none:
            return None
        raise BindingWriteError(f"{field} is required")
    if isinstance(v, date) and not isinstance(v, datetime):
        raise BindingWriteError(
            f"{field} must be an instant (UTC timestamp), not a date"
        )
    try:
        ts = pd.Timestamp(v)
    except Exception as exc:  # noqa: BLE001 - normalize any parse error
        raise BindingWriteError(f"{field} is not a timestamp: {v!r}") from exc
    if pd.isna(ts):
        if allow_none:
            return None
        raise BindingWriteError(f"{field} is required")
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC").tz_localize(None)
    return ts


def _cutoff(cutoff: Any) -> pd.Timestamp:
    """Normalize the information cutoff — must be a UTC instant."""
    if isinstance(cutoff, date) and not isinstance(cutoff, datetime):
        raise ValueError(
            "cutoff must be a UTC instant (e.g. the price-observation "
            "timestamp), not a calendar date"
        )
    ts = pd.Timestamp(cutoff)
    if pd.isna(ts):
        raise ValueError("cutoff must be a UTC instant, got NaT")
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC").tz_localize(None)
    return ts


def _now() -> pd.Timestamp:
    return pd.Timestamp(datetime.now(tz=timezone.utc)).tz_localize(None)


def class_label_valid(label: Any) -> bool:
    """``label`` belongs to the P3.8 member_class vocabulary:
    ``CLASS_<L>`` / ``COMBINED:<L+L+...>`` (non-empty letter set) or a
    generic ``COMMON`` / ``ORDINARY`` label."""
    if not isinstance(label, str) or not label:
        return False
    if label in GENERIC_CLASS_LABELS:
        return True
    return len(member_class_letters(label)) > 0


def _terms_key(row: dict[str, Any]) -> tuple:
    """Valuation-determining terms of a binding — two applicable rows
    with different terms keys are conflicting (R4 fail closed)."""
    ratio = row.get("conversion_ratio")
    return (
        row.get("binding_type"),
        row.get("target_ticker"),
        row.get("conversion_direction"),
        None if ratio is None or pd.isna(ratio) else Decimal(str(ratio)),
        row.get("conversion_restrictions"),
    )


def _json_text(v: Any, field: str) -> str:
    """Canonical JSON text for structured evidence fields."""
    if v is None:
        raise BindingWriteError(f"{field} is required")
    if isinstance(v, str):
        if not v.strip():
            raise BindingWriteError(f"{field} is required")
        return v
    return json.dumps(v, sort_keys=True, separators=(",", ":"))


# ------------------------------------------------------------ inserts


def _supersedes_chain(
    by_id: dict[str, dict[str, Any]], start: str | None
) -> list[str]:
    """Follow ``supersedes`` links from ``start``; visited-set guard so
    pre-existing corruption cannot hang the write check."""
    chain: list[str] = []
    seen: set[str] = set()
    cur = start
    while cur is not None:
        if cur in seen:
            break
        seen.add(cur)
        chain.append(cur)
        row = by_id.get(cur)
        cur = row.get("supersedes") if row else None
    return chain


def insert_class_bindings(
    db: Any, rows: list[dict[str, Any]], *, now: Any = None
) -> int:
    """Append immutable ``class_bindings`` rows.

    Write-time contract (R0/R1/R4):
    - ``class_label`` must be in the P3.8 member_class vocabulary;
    - evidence citation (accn + sha256) and both PIT instants required;
    - valuation-authorizing types require a ``target_ticker``;
    - CONVERTIBLE_EQUIVALENT / ADR_RATIO additionally require documented
      conversion direction + ratio + restrictions + economic rights —
      a bare "converts 1:1" claim is refused at write time (R1);
    - UNLISTED_NONBINDING carries no target or conversion terms;
    - ``supersedes`` may reference a not-yet-written binding id (rows
      can be appended in evidence order), but the new edge must not
      close a supersession cycle — cycles are rejected here.
    """
    if not rows:
        return 0
    stamp = _instant(now, "now", allow_none=True) or _now()
    existing = {
        r["binding_id"]: r
        for r in _records(
            db, "SELECT binding_id, supersedes FROM class_bindings", []
        )
    }
    by_id: dict[str, dict[str, Any]] = dict(existing)
    pending: dict[str, dict[str, Any]] = {}
    normalized: list[dict[str, Any]] = []
    for i, raw in enumerate(rows):
        r = dict(raw)
        bid = r.get("binding_id")
        if not isinstance(bid, str) or not bid:
            raise BindingWriteError(
                f"row {i}: binding_id is required (non-empty string)"
            )
        if bid in existing or bid in pending:
            raise BindingWriteError(
                f"row {i}: binding_id {bid!r} already exists — "
                "registry rows are immutable (append a superseding row)"
            )
        cik = r.get("cik")
        if not isinstance(cik, str) or not cik:
            raise BindingWriteError(f"row {i}: cik is required")
        class_label = r.get("class_label")
        if not class_label_valid(class_label):
            raise BindingWriteError(
                f"row {i}: class_label {class_label!r} is not in the "
                "P3.8 member_class vocabulary (CLASS_<L>, "
                "COMBINED:<L+...>, COMMON, ORDINARY)"
            )
        btype = r.get("binding_type")
        if btype not in BINDING_TYPES:
            raise BindingWriteError(
                f"row {i}: binding_type {btype!r} not in "
                f"{sorted(BINDING_TYPES)}"
            )
        target = r.get("target_ticker")
        if isinstance(target, str) and not target.strip():
            target = None
        if btype == "UNLISTED_NONBINDING":
            if target is not None:
                raise BindingWriteError(
                    f"row {i}: UNLISTED_NONBINDING carries no "
                    "target_ticker"
                )
        elif target is None:
            raise BindingWriteError(
                f"row {i}: {btype} requires a target_ticker naming the "
                "listed class/ADR it binds to"
            )
        direction = r.get("conversion_direction")
        ratio = r.get("conversion_ratio")
        restrictions = r.get("conversion_restrictions")
        rights = r.get("economic_rights")
        if btype in {"CONVERTIBLE_EQUIVALENT", "ADR_RATIO"}:
            missing = [
                f
                for f, v in (
                    ("conversion_direction", direction),
                    ("conversion_ratio", ratio),
                    ("conversion_restrictions", restrictions),
                    ("economic_rights", rights),
                )
                if v is None or (isinstance(v, str) and not v.strip())
            ]
            if missing:
                raise BindingWriteError(
                    f"row {i}: {btype} requires documented "
                    f"{', '.join(missing)} — a bare ratio claim is not "
                    "admissible evidence (R1)"
                )
        supersedes = r.get("supersedes")
        if isinstance(supersedes, str) and not supersedes.strip():
            supersedes = None
        if supersedes is not None:
            if supersedes == bid:
                raise BindingWriteError(
                    f"row {i}: binding cannot supersede itself"
                )
            chain = _supersedes_chain(
                {**by_id, **pending}, supersedes
            )
            if bid in chain:
                raise BindingWriteError(
                    f"row {i}: supersedes {supersedes!r} would close a "
                    f"supersession cycle at {bid!r}"
                )
        for f in ("evidence_accn", "evidence_sha256", "source"):
            if not isinstance(r.get(f), str) or not str(r.get(f)).strip():
                raise BindingWriteError(
                    f"row {i}: {f} is required (evidence citation)"
                )
        ratio_dec = (
            None if ratio is None else Decimal(str(ratio))
        )
        normalized.append(
            {
                "binding_id": bid,
                "cik": cik,
                "class_label": class_label,
                "binding_type": btype,
                "target_ticker": target,
                "conversion_direction": direction,
                "conversion_ratio": ratio_dec,
                "conversion_restrictions": restrictions,
                "economic_rights": rights,
                "evidence_accn": r["evidence_accn"],
                "evidence_section": r.get("evidence_section"),
                "evidence_sha256": r["evidence_sha256"],
                "effective_from": _instant(
                    r.get("effective_from"), "effective_from"
                ),
                "evidence_accepted_at": _instant(
                    r.get("evidence_accepted_at"), "evidence_accepted_at"
                ),
                "supersedes": supersedes,
                "created_at": _instant(
                    r.get("created_at"), "created_at", allow_none=True
                )
                or stamp,
                "source": r["source"],
            }
        )
        pending[bid] = {"binding_id": bid, "supersedes": supersedes}
    cols = list(normalized[0].keys())
    sql = (
        f"INSERT INTO class_bindings ({', '.join(cols)}) "
        f"VALUES ({', '.join(['?'] * len(cols))})"
    )
    for r in normalized:
        _exec(db, sql, [r[c] for c in cols])
    return len(normalized)


def insert_binding_events(
    db: Any, rows: list[dict[str, Any]], *, now: Any = None
) -> int:
    """Append lifecycle events to ``binding_events``. The referenced
    binding must already exist; event types are the R0 vocabulary."""
    if not rows:
        return 0
    stamp = _instant(now, "now", allow_none=True) or _now()
    known = {
        r["binding_id"]
        for r in _records(db, "SELECT binding_id FROM class_bindings", [])
    }
    n = 0
    for i, raw in enumerate(rows):
        r = dict(raw)
        eid = r.get("event_id")
        if not isinstance(eid, str) or not eid:
            raise BindingWriteError(f"row {i}: event_id is required")
        bid = r.get("binding_id")
        if bid not in known:
            raise BindingWriteError(
                f"row {i}: binding_id {bid!r} references no "
                "class_bindings row"
            )
        etype = r.get("event_type")
        if etype not in EVENT_TYPES:
            raise BindingWriteError(
                f"row {i}: event_type {etype!r} not in "
                f"{sorted(EVENT_TYPES)}"
            )
        if not isinstance(r.get("provenance"), str) or not r[
            "provenance"
        ].strip():
            raise BindingWriteError(f"row {i}: provenance is required")
        _exec(
            db,
            "INSERT INTO binding_events (event_id, binding_id, "
            "event_type, effective_from, evidence_known_at, "
            "provenance, created_at) VALUES (?,?,?,?,?,?,?)",
            [
                eid,
                bid,
                etype,
                _instant(r.get("effective_from"), "effective_from"),
                _instant(
                    r.get("evidence_known_at"), "evidence_known_at"
                ),
                r["provenance"],
                _instant(
                    r.get("created_at"), "created_at", allow_none=True
                )
                or stamp,
            ],
        )
        n += 1
    return n


def insert_binding_reviews(
    db: Any, rows: list[dict[str, Any]], *, now: Any = None
) -> int:
    """Append adjudication records to ``binding_reviews`` (R9). For
    ``subject_type='BINDING'`` the referenced binding must exist."""
    if not rows:
        return 0
    stamp = _instant(now, "now", allow_none=True) or _now()
    known = {
        r["binding_id"]
        for r in _records(db, "SELECT binding_id FROM class_bindings", [])
    }
    n = 0
    for i, raw in enumerate(rows):
        r = dict(raw)
        rid = r.get("review_id")
        if not isinstance(rid, str) or not rid:
            raise BindingWriteError(f"row {i}: review_id is required")
        stype = r.get("subject_type", "BINDING")
        if stype not in SUBJECT_TYPES:
            raise BindingWriteError(
                f"row {i}: subject_type {stype!r} not in "
                f"{sorted(SUBJECT_TYPES)}"
            )
        bid = r.get("binding_id")
        if not isinstance(bid, str) or not bid:
            raise BindingWriteError(
                f"row {i}: binding_id (review subject id) is required"
            )
        if stype == "BINDING" and bid not in known:
            raise BindingWriteError(
                f"row {i}: binding_id {bid!r} references no "
                "class_bindings row"
            )
        decision = r.get("decision")
        if decision not in REVIEW_DECISIONS:
            raise BindingWriteError(
                f"row {i}: decision {decision!r} not in "
                f"{sorted(REVIEW_DECISIONS)}"
            )
        if not isinstance(r.get("reviewer"), str) or not r[
            "reviewer"
        ].strip():
            raise BindingWriteError(f"row {i}: reviewer is required")
        _exec(
            db,
            "INSERT INTO binding_reviews (review_id, subject_type, "
            "binding_id, reviewer, evidence_inspected, decision, "
            "rationale, review_at, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            [
                rid,
                stype,
                bid,
                r["reviewer"],
                _json_text(
                    r.get("evidence_inspected"), "evidence_inspected"
                ),
                decision,
                r.get("rationale"),
                _instant(r.get("review_at"), "review_at"),
                _instant(
                    r.get("created_at"), "created_at", allow_none=True
                )
                or stamp,
            ],
        )
        n += 1
    return n


def insert_class_inventory(
    db: Any, rows: list[dict[str, Any]], *, now: Any = None
) -> int:
    """Append issuer-as-of class inventories (R8). ``economic_units``
    and ``incorporated_filings`` are JSON payloads (citations +
    accepted_at + sha256 per class-affecting filing)."""
    if not rows:
        return 0
    stamp = _instant(now, "now", allow_none=True) or _now()
    n = 0
    for i, raw in enumerate(rows):
        r = dict(raw)
        iid = r.get("inventory_id")
        if not isinstance(iid, str) or not iid:
            raise BindingWriteError(
                f"row {i}: inventory_id is required"
            )
        cik = r.get("cik")
        if not isinstance(cik, str) or not cik:
            raise BindingWriteError(f"row {i}: cik is required")
        if not isinstance(r.get("provenance"), str) or not r[
            "provenance"
        ].strip():
            raise BindingWriteError(f"row {i}: provenance is required")
        _exec(
            db,
            "INSERT INTO class_inventory (inventory_id, cik, as_of, "
            "economic_units, incorporated_filings, "
            "latest_filing_accepted_at, provenance, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            [
                iid,
                cik,
                _instant(r.get("as_of"), "as_of"),
                _json_text(r.get("economic_units"), "economic_units"),
                _json_text(
                    r.get("incorporated_filings"),
                    "incorporated_filings",
                ),
                _instant(
                    r.get("latest_filing_accepted_at"),
                    "latest_filing_accepted_at",
                    allow_none=True,
                ),
                r["provenance"],
                _instant(
                    r.get("created_at"), "created_at", allow_none=True
                )
                or stamp,
            ],
        )
        n += 1
    return n


# ---------------------------------------------------------- resolver


def _events_state(
    events: list[dict[str, Any]], cutoff: pd.Timestamp
) -> str:
    """Replay the lifecycle stream visible at ``cutoff``.

    Visible = effective_from <= cutoff AND evidence_known_at <= cutoff;
    ordering (effective_from, evidence_known_at, event_id). Returns
    'TERMINATED' | 'SUSPENDED' | 'ACTIVE'. TERMINATED is final — no
    later REINSTATED revives it."""
    visible = [
        e
        for e in events
        if e["effective_from"] <= cutoff
        and e["evidence_known_at"] <= cutoff
    ]
    visible.sort(
        key=lambda e: (
            e["effective_from"],
            e["evidence_known_at"],
            str(e["event_id"]),
        )
    )
    state = "ACTIVE"
    for e in visible:
        et = e["event_type"]
        if et == "TERMINATED":
            return "TERMINATED"
        if et == "SUSPENDED":
            state = "SUSPENDED"
        elif et == "REINSTATED" and state == "SUSPENDED":
            state = "ACTIVE"
    return state


def _approved_asof(
    reviews: list[dict[str, Any]], cutoff: pd.Timestamp
) -> bool:
    """R9 runtime gate: the latest review decision at-or-before the
    cutoff must be APPROVED. Pending (no review), REJECTED or REVOKED
    latest decisions all fail closed."""
    seen = [r for r in reviews if r["review_at"] <= cutoff]
    if not seen:
        return False
    latest = max(seen, key=lambda r: (r["review_at"], str(r["review_id"])))
    return latest["decision"] == "APPROVED"


def resolve_bindings(
    db: Any, cik: str, cutoff: Any
) -> dict[str, dict[str, Any] | None]:
    """Resolve every class binding for ``cik`` as-of ``cutoff``.

    Returns ``{class_label: row_or_None}``: ``None`` means the class
    has no usable binding (ungated, unreviewed, suspended/terminated,
    superseded, or conflicting rows → fail closed). Row dicts carry
    all class_bindings columns."""
    c = _cutoff(cutoff)
    rows = _records(
        db,
        "SELECT * FROM class_bindings WHERE cik = ? "
        "ORDER BY binding_id",
        [cik],
    )
    if not rows:
        return {}
    bids = [r["binding_id"] for r in rows]
    ph = ", ".join(["?"] * len(bids))
    events = _records(
        db,
        f"SELECT * FROM binding_events WHERE binding_id IN ({ph})",
        bids,
    )
    reviews = [
        r
        for r in _records(
            db,
            f"SELECT * FROM binding_reviews WHERE binding_id IN ({ph})",
            bids,
        )
        if r.get("subject_type", "BINDING") == "BINDING"
    ]
    ev_by: dict[str, list[dict[str, Any]]] = {}
    for e in events:
        ev_by.setdefault(e["binding_id"], []).append(e)
    rv_by: dict[str, list[dict[str, Any]]] = {}
    for r in reviews:
        rv_by.setdefault(r["binding_id"], []).append(r)

    usable: dict[str, dict[str, Any]] = {}
    for r in rows:
        bid = r["binding_id"]
        if not (
            r["effective_from"] <= c and r["evidence_accepted_at"] <= c
        ):
            continue
        if not _approved_asof(rv_by.get(bid, []), c):
            continue
        if _events_state(ev_by.get(bid, []), c) != "ACTIVE":
            continue
        usable[bid] = r

    # Supersession shadowing: a usable row hides every usable ancestor
    # reachable through its supersedes chain (R4 — the newest usable
    # version in a chain wins).
    by_id = {r["binding_id"]: r for r in rows}
    shadowed: set[str] = set()
    for bid, row in usable.items():
        cur = row.get("supersedes")
        seen: set[str] = set()
        while cur is not None and cur not in seen:
            seen.add(cur)
            if cur in usable:
                shadowed.add(cur)
            nxt = by_id.get(cur)
            cur = nxt.get("supersedes") if nxt else None
    candidates = [r for bid, r in usable.items() if bid not in shadowed]

    resolved: dict[str, dict[str, Any] | None] = {}
    by_label: dict[str, list[dict[str, Any]]] = {}
    for r in candidates:
        by_label.setdefault(r["class_label"], []).append(r)
    for label, group in by_label.items():
        terms = {_terms_key(r) for r in group}
        if len(terms) > 1:
            resolved[label] = None  # conflicting terms -> fail closed
            continue
        winner = min(
            group,
            key=lambda r: (r["evidence_accepted_at"], str(r["binding_id"])),
        )
        resolved[label] = winner
    return resolved


def resolve_binding(
    db: Any, cik: str, class_label: str, cutoff: Any
) -> dict[str, Any] | None:
    """Resolve the binding for one (cik, class_label) at ``cutoff`` —
    the usable row, or None (unusable / conflicting → fail closed)."""
    return resolve_bindings(db, cik, cutoff).get(class_label)


def latest_class_inventory(
    db: Any, cik: str, cutoff: Any
) -> dict[str, Any] | None:
    """Newest class_inventory for ``cik`` with ``as_of <= cutoff``.

    Deterministic: max ``as_of``, ties broken by lowest inventory_id.
    R8 completeness/freshness evaluation of the returned inventory is
    the consumer's job (P3.9 engine consumption)."""
    c = _cutoff(cutoff)
    rows = _records(
        db,
        "SELECT * FROM class_inventory WHERE cik = ? AND as_of <= ? "
        "ORDER BY as_of DESC, inventory_id ASC",
        [cik, c],
    )
    return rows[0] if rows else None


# ================================================================
# P3.9 engine consumption — R8 inventory gate + R3 complete-
# capitalization aggregation + R10 exact-instant cutoff.
#
# market_cap for a previously-NULL issuer is computed ONLY when
#   (a) the R8 class inventory is valid as-of the exact UTC
#       price-observation instant — every class-affecting filing with
#       accepted_at <= cutoff incorporated (content-PIT; a persisted
#       inventory row is verified, never trusted blindly), and the
#       disclosed-unit enumeration is unambiguous (combined members
#       decompose into enumerated constituents or are excluded by the
#       stated rule; one member_class fed by >1 distinct XBRL member
#       is a conflation -> invalid), AND
#   (b) every enumerated mutually-exclusive economic unit resolves to
#       a usable binding whose type is valuation-authorizing (C-A2 —
#       a usable UNLISTED_NONBINDING row must never produce a leg)
#       AND has a same-session priced leg.
# Any unresolved unit, unpriced leg, unrolled count, or unpaired
# Up-C stub fails the whole issuer -> NULL + MISSING_DENOMINATOR.
# Partial capitalization is never surfaced.
#
# ``issuer_class_fact_bindings`` remains a deterministic derived cache
# (R7): this consumption path never reads it for authorization and T3
# does not populate it — it authorizes nothing.
# ================================================================


INVENTORY_DYNAMIC_SOURCE = "p39-r8-dynamic"

_UPC_HINT = re.compile(r"(?i)up-?c|\bopco\b|\bllc\b|holdco")
_UPC_PAIRING_DOC = re.compile(
    r"(?i)pair|exchange|redeem|equal number|one-for-one|unit"
)
_DIRECTION_RE = re.compile(r"^\s*([A-Z0-9_:+]+)\s*->\s*([A-Z0-9_:+]+)\s*$")


def _engine() -> Any:
    """Lazy import — engine.py is not editable under P39-T3 scope, but
    its selection/roll helpers are reused verbatim so the registry
    aggregation applies the identical §3.4 fact contracts."""
    from . import engine

    return engine


def class_affecting_filings(db: Any, cik: str) -> dict[str, dict[str, Any]]:
    """accn -> filing record for every class-affecting filing known for
    ``cik``: rows of ``filings`` plus distinct accessions that produced
    ``sec_shares_facts`` rows (the union is the processable class-
    disclosure set)."""
    out: dict[str, dict[str, Any]] = {}
    try:
        for r in _records(
            db,
            "SELECT accession_number, acceptance_datetime, form "
            "FROM filings WHERE cik = ?",
            [cik],
        ):
            out[r["accession_number"]] = {
                "accn": r["accession_number"],
                "accepted_at": r["acceptance_datetime"],
                "form": r.get("form"),
            }
    except Exception:  # filings table absent -> facts-only provenance
        pass
    for r in _records(
        db,
        "SELECT accession_number, MAX(acceptance_datetime) AS "
        "acceptance_datetime, MAX(form) AS form FROM sec_shares_facts "
        "WHERE cik = ? GROUP BY accession_number",
        [cik],
    ):
        if r["accession_number"] in out:
            if _isna_t(out[r["accession_number"]]["accepted_at"]):
                out[r["accession_number"]]["accepted_at"] = r[
                    "acceptance_datetime"
                ]
        else:
            out[r["accession_number"]] = {
                "accn": r["accession_number"],
                "accepted_at": r["acceptance_datetime"],
                "form": r.get("form"),
            }
    return out


def _isna_t(v: Any) -> bool:
    if v is None:
        return True
    try:
        return bool(pd.isna(v))
    except Exception:
        return False


def _utc_aware(v: Any) -> Any:
    """Aware-UTC datetime for session-anchored comparisons."""
    ts = pd.Timestamp(v)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return ts.to_pydatetime()


def _unit_kind(member_class: str) -> str:
    letters = member_class_letters(member_class)
    if len(letters) > 1:
        return "combined"
    if len(letters) == 1:
        return "class"
    return "generic"


def _unit_record(mc: str, members: set, filings: set, status: str) -> dict:
    return {
        "unit": mc,
        "kind": _unit_kind(mc),
        "letters": sorted(member_class_letters(mc)),
        "members": sorted(str(m) for m in members),
        "filings": sorted(filings),
        "status": status,
    }


def build_class_inventory(
    db: Any, cik: str, cutoff: Any
) -> dict[str, Any]:
    """Build the R8 class inventory for ``cik`` as-of ``cutoff``.

    Economic units are enumerated from eligible COMMON-disposition
    ``sec_shares_facts`` rows whose accession's acceptance datetime is
    <= cutoff (R10 — a post-cutoff acceptance discloses nothing).
    Reconciliation rules (R8, stated):
      - a COMBINED:<l+...> member is excluded only when every
        constituent letter is itself enumerated as an individual unit
        (decomposed — summing it would double-count); otherwise the
        inventory is ambiguous -> invalid;
      - any single member_class fed by more than one distinct XBRL
        member qname is a conflation (e.g. voting+nonvoting generic
        members collapsing under COMMON) -> invalid.

    Returns the inventory dict with ``valid``/``invalid_reason``; a
    dynamically built inventory gets a deterministic content-hash id.
    """
    c = _cutoff(cutoff)
    filings = class_affecting_filings(db, cik)
    incorporated = {
        a: f
        for a, f in filings.items()
        if not _isna_t(f["accepted_at"])
        and pd.Timestamp(f["accepted_at"]) <= c
    }
    latest = (
        max(pd.Timestamp(f["accepted_at"]) for f in incorporated.values())
        if incorporated
        else None
    )
    rows = _records(
        db,
        "SELECT member_class, member, accession_number FROM "
        "sec_shares_facts WHERE cik = ? AND eligible AND "
        "member_disposition = 'COMMON' AND member_class IS NOT NULL",
        [cik],
    )
    by_unit: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r["accession_number"] not in incorporated:
            continue  # post-cutoff disclosure -> invisible
        u = by_unit.setdefault(
            r["member_class"], {"members": set(), "filings": set()}
        )
        u["members"].add(str(r["member"]))
        u["filings"].add(r["accession_number"])

    individual_letters = {
        next(iter(member_class_letters(m)))
        for m in by_unit
        if len(member_class_letters(m)) == 1
    }
    invalid: str | None = None
    units: list[dict[str, Any]] = []
    for mc in sorted(by_unit):
        u = by_unit[mc]
        if len(u["members"]) > 1:
            invalid = invalid or f"conflated_member:{mc}"
        status = "enumerated"
        if _unit_kind(mc) == "combined":
            if set(member_class_letters(mc)) <= individual_letters:
                status = "excluded_decomposed"
            else:
                invalid = invalid or f"combined_member_undecomposable:{mc}"
        units.append(_unit_record(mc, u["members"], u["filings"], status))

    identity = canonical_json(
        {
            "cik": cik,
            "as_of": str(c),
            "units": units,
            "incorporated": sorted(incorporated),
        }
    )
    return {
        "inventory_id": "DYN-"
        + hashlib.sha256(identity.encode()).hexdigest()[:20],
        "cik": cik,
        "as_of": c,
        "economic_units": units,
        "incorporated_filings": sorted(incorporated),
        "latest_filing_accepted_at": latest,
        "provenance": INVENTORY_DYNAMIC_SOURCE,
        "valid": invalid is None,
        "invalid_reason": invalid,
    }


def _parse_units(v: Any) -> list[dict[str, Any]] | None:
    if v is None:
        return None
    try:
        obj = v if isinstance(v, list) else parse_canonical_json(v)
    except Exception:
        return None
    return obj if isinstance(obj, list) else None


def _unit_semantics(units: list[dict[str, Any]]) -> dict | None:
    """Semantic identity of a unit list for inventory comparison."""
    if not isinstance(units, list):
        return None
    out = {}
    for u in units:
        if not isinstance(u, dict) or not isinstance(u.get("unit"), str):
            return None
        out[u["unit"]] = {
            "kind": u.get("kind"),
            "letters": sorted(u.get("letters") or []),
            "members": sorted(str(m) for m in (u.get("members") or [])),
            "status": u.get("status"),
        }
    return out


def verify_class_inventory(
    db: Any, row: dict[str, Any], cutoff: Any
) -> str | None:
    """C-A1 content-PIT verification of a persisted class_inventory
    row — never trusted blindly. Returns a fail reason or None.

    Checks: ``as_of <= cutoff``; ``latest_filing_accepted_at <= as_of``
    (an inventory cannot honestly incorporate a filing newer than its
    own as-of); ``incorporated_filings`` covers every class-affecting
    accn with accepted_at <= cutoff; and the recorded economic-unit
    semantics equal a fresh rebuild."""
    c = _cutoff(cutoff)
    as_of = row.get("as_of")
    if _isna_t(as_of) or pd.Timestamp(as_of) > c:
        return "inventory_as_of_after_cutoff"
    latest = row.get("latest_filing_accepted_at")
    if latest is not None and not _isna_t(latest):
        if pd.Timestamp(latest) > pd.Timestamp(as_of):
            return "inventory_incorporates_post_asof_filing"
    rebuilt = build_class_inventory(db, str(row["cik"]), c)
    try:
        inc = set(parse_canonical_json(row["incorporated_filings"]))
    except Exception:
        return "inventory_unparseable_filings"
    missing = set(rebuilt["incorporated_filings"]) - inc
    if missing:
        return "inventory_stale_missing_filings"
    units = _parse_units(row.get("economic_units"))
    if _unit_semantics(units) != _unit_semantics(
        rebuilt["economic_units"]
    ):
        return "inventory_units_diverge"
    return None


def issuer_inventory(
    db: Any, cik: str, cutoff: Any
) -> dict[str, Any]:
    """The effective R8 inventory for ``cik`` at ``cutoff``: the latest
    persisted row verified per C-A1, else the deterministic dynamic
    build. A persisted-but-stale/invalid row fails closed."""
    row = latest_class_inventory(db, cik, cutoff)
    if row is not None:
        reason = verify_class_inventory(db, row, cutoff)
        units = _parse_units(row.get("economic_units")) or []
        try:
            inc = list(parse_canonical_json(row["incorporated_filings"]))
        except Exception:
            inc = []
        return {
            "inventory_id": row["inventory_id"],
            "cik": cik,
            "as_of": row["as_of"],
            "economic_units": units,
            "incorporated_filings": inc,
            "latest_filing_accepted_at": row.get(
                "latest_filing_accepted_at"
            ),
            "provenance": row.get("provenance"),
            "valid": reason is None,
            "invalid_reason": reason,
        }
    return build_class_inventory(db, cik, cutoff)


def _winning_review(
    db: Any, binding_id: str, cutoff: pd.Timestamp
) -> dict[str, Any] | None:
    """The review that authorized ``binding_id`` at ``cutoff`` — latest
    BINDING-subject review with review_at <= cutoff (the resolver gate
    guarantees its decision is APPROVED for any usable binding)."""
    rows = [
        r
        for r in _records(
            db,
            "SELECT review_id, reviewer, decision, review_at, "
            "subject_type FROM binding_reviews WHERE binding_id = ? "
            "AND review_at <= ?",
            [binding_id, cutoff],
        )
        if r.get("subject_type", "BINDING") == "BINDING"
    ]
    if not rows:
        return None
    return max(rows, key=lambda r: (r["review_at"], str(r["review_id"])))


def _fx_rate(
    db: Any, base: str, quote: str, cutoff: pd.Timestamp
) -> Decimal | None:
    """Governed same-session FX lookup (R3(d)). A governed ``fx_rates``
    table (base, quote, asof, rate) is the only admissible source; its
    absence — or no rate at-or-before the cutoff — fails closed."""
    try:
        rows = _records(
            db,
            "SELECT rate FROM fx_rates WHERE base = ? AND quote = ? "
            "AND asof <= ? ORDER BY asof DESC LIMIT 1",
            [base, quote, cutoff],
        )
    except Exception:
        return None
    if not rows or _isna_t(rows[0].get("rate")):
        return None
    return Decimal(str(rows[0]["rate"]))


def _direction_tokens(direction: Any) -> tuple[str, str] | None:
    if not isinstance(direction, str):
        return None
    m = _DIRECTION_RE.match(direction)
    return (m.group(1), m.group(2)) if m else None


def _class_side(tok: str, unit: str) -> bool:
    """``tok`` names the unit's own class in a conversion direction —
    exact label match or the same letter set (CLASS_B == B member)."""
    if tok == unit:
        return True
    t = member_class_letters(tok if ":" in tok or tok.startswith("CLASS_")
                             else f"CLASS_{tok}")
    u = member_class_letters(unit)
    if not u:
        return tok in GENERIC_CLASS_LABELS and tok == unit
    return t == u and len(t) > 0


def issuer_market_cap(
    db: Any,
    cik: str,
    *,
    cutoff: Any,
    price_asof: Any,
    valuation_currency: str | None,
    price_row: Any,
    events_by_ticker: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """R3/R8/R10 complete-capitalization aggregation for one issuer.

    ``cutoff`` is the exact UTC instant of the price observation the
    valuation consumes (the session close — never a bare date);
    ``price_asof`` the session date; ``price_row`` a callable
    ``target_ticker -> market_prices row | None`` evaluated at
    ``price_asof``; ``events_by_ticker`` the CONFIRMED share-event
    stream per ticker for the §3.4 roll-forward.

    Returns ``{market_cap, components, reason, detail, inventory}`` —
    market_cap None + reason MISSING_DENOMINATOR /
    INCOMPATIBLE_CURRENCY whenever any gate fails; partial
    capitalization is never produced."""
    eng = _engine()
    c = _cutoff(cutoff)
    pa = eng._d(price_asof)
    close_ts = c.tz_localize("UTC").to_pydatetime()
    out: dict[str, Any] = {
        "market_cap": None,
        "components": None,
        "reason": "MISSING_DENOMINATOR",
        "detail": None,
        "inventory": None,
    }

    def fail(reason: str, detail: str) -> dict[str, Any]:
        out["reason"] = reason
        out["detail"] = detail
        return out

    if pa is None or valuation_currency is None:
        return fail("MISSING_DENOMINATOR", "no_price_observation")

    inv = issuer_inventory(db, cik, c)
    out["inventory"] = {
        "inventory_id": inv["inventory_id"],
        "as_of": str(inv["as_of"]),
        "provenance": inv.get("provenance"),
        "incorporated_count": len(inv.get("incorporated_filings") or []),
        "latest_filing_accepted_at": (
            None
            if _isna_t(inv.get("latest_filing_accepted_at"))
            else str(inv["latest_filing_accepted_at"])
        ),
    }
    if not inv["valid"]:
        return fail(
            "MISSING_DENOMINATOR",
            f"inventory_invalid:{inv['invalid_reason']}",
        )
    enumerated = [
        u for u in inv["economic_units"] if u.get("status") == "enumerated"
    ]
    if not enumerated:
        return fail("MISSING_DENOMINATOR", "inventory_empty")

    resolved = resolve_bindings(db, cik, c)

    # Session-anchored availability over the issuer's member-class
    # facts — identical §3.4 contract to the engine path.
    sec_rows: list[dict[str, Any]] = []
    for r in _records(
        db,
        "SELECT * FROM sec_shares_facts WHERE cik = ? AND eligible "
        "AND member_disposition = 'COMMON' AND unit = 'shares'",
        [cik],
    ):
        fr = eng._sec_fact_row(r)
        if fr is not None:
            sec_rows.append(fr)
    acceptance = {
        a: _utc_aware(f["accepted_at"])
        for a, f in class_affecting_filings(db, cik).items()
        if not _isna_t(f["accepted_at"])
    }
    winners = eng._sec_class_winners(
        sec_rows, pa, lambda f: eng._fact_available(f, pa, close_ts, acceptance)
    )

    # R3(a) stated-rule exclusions: combined members that decompose
    # into enumerated constituent classes (their aggregate count is
    # excluded — summing it would double-count the constituents).
    excluded_units: set[str] = {
        u["unit"]
        for u in inv["economic_units"]
        if u.get("status") == "excluded_decomposed"
    }
    # R3(b) ADR dedup (stated rule): an ADR_RATIO-bound unit whose
    # underlying class label is itself enumerated is excluded — the
    # underlying leg already counts those shares.
    adr_excluded: set[str] = set()
    unit_labels = {u["unit"] for u in enumerated}
    for u in enumerated:
        b = resolved.get(u["unit"])
        if b is None or b.get("binding_type") != "ADR_RATIO":
            continue
        toks = _direction_tokens(b.get("conversion_direction"))
        if toks and toks[0] in unit_labels:
            adr_excluded.add(u["unit"])

    legs: list[dict[str, Any]] = []
    cap = Decimal("0")
    used_reviews: dict[str, dict[str, Any] | None] = {}
    for u in enumerated:
        mc = u["unit"]
        b = resolved.get(mc)
        if b is None:
            return fail("MISSING_DENOMINATOR", f"unit_unbound:{mc}")
        btype = b["binding_type"]
        if btype not in VALUATION_AUTHORIZING_TYPES:
            # C-A2: a usable NONBINDING row can never produce a leg.
            return fail("MISSING_DENOMINATOR", f"unit_nonbinding:{mc}")
        if mc in adr_excluded:
            excluded_units.add(mc)
            continue
        w = winners.get(mc)
        if w is None:
            return fail("MISSING_DENOMINATOR", f"missing_count:{mc}")
        target = b["target_ticker"]
        rl = eng._roll_shares(
            float(w["value"]),
            eng._d(w["instant_date"]),
            pa,
            (events_by_ticker or {}).get(target, []),
        )
        if rl[0] is None:
            return fail(
                "MISSING_DENOMINATOR", f"share_roll:{mc}:{rl[3]}"
            )
        rolled = Decimal(str(w["value"])) * rl[0]
        prow = price_row(target) if target else None
        if (
            prow is None
            or eng._d(prow.get("price_date")) != pa
            or eng._isna(prow.get("close"))
            or prow.get("reconstruction_status") == "UNAVAILABLE"
        ):
            # C-A3: an unpriced bound target yields NULL — the issuer
            # ticker's own price is never substituted for a missing
            # target-leg price.
            return fail(
                "MISSING_DENOMINATOR", f"unpriced_leg:{mc}:{target}"
            )
        pcur = prow.get("price_currency")
        fx = Decimal("1")
        if _isna_t(pcur) or pcur != valuation_currency:
            fx = _fx_rate(
                db, str(pcur), str(valuation_currency), c
            )
            if fx is None:
                return fail(
                    "INCOMPATIBLE_CURRENCY",
                    f"fx_unavailable:{mc}:{pcur}->{valuation_currency}",
                )
        # ---- equivalent listed-class shares (documented direction) --
        eq = rolled
        conv: dict[str, Any] | None = None
        upc = False
        if btype == "CONVERTIBLE_EQUIVALENT":
            toks = _direction_tokens(b.get("conversion_direction"))
            ratio = b.get("conversion_ratio")
            if toks is None or _isna_t(ratio):
                return fail(
                    "MISSING_DENOMINATOR", f"conversion_terms:{mc}"
                )
            ratio = Decimal(str(ratio))
            if ratio <= 0:
                return fail(
                    "MISSING_DENOMINATOR", f"conversion_ratio:{mc}"
                )
            if _class_side(toks[0], mc):
                eq = rolled * ratio
            elif _class_side(toks[1], mc):
                eq = rolled / ratio
            else:
                return fail(
                    "MISSING_DENOMINATOR",
                    f"conversion_direction:{mc}:{b.get('conversion_direction')}",
                )
            terms = " ".join(
                str(b.get(k) or "")
                for k in ("conversion_restrictions", "economic_rights")
            )
            if _UPC_HINT.search(terms):
                # A-5: an Up-C B-stub may be priced at the A value
                # only when the certified terms document that every
                # B share is paired with an OpCo unit (the
                # share+unit -> listed exchange). Absent that
                # documented pairing the equivalence is unverifiable
                # -> NULL.
                if not _UPC_PAIRING_DOC.search(terms):
                    return fail(
                        "MISSING_DENOMINATOR",
                        f"upc_pairing_unverifiable:{mc}",
                    )
                upc = True
            conv = {
                "conversion_direction": b["conversion_direction"],
                "conversion_ratio": float(ratio),
            }
        elif btype == "ADR_RATIO":
            # The bound unit's own count is denominated in the ADS
            # instrument — it prices directly at the ADR listing; the
            # documented ratio is required evidence (R1) and recorded
            # for provenance. Underlying-vs-ADS double counting is
            # handled by the dedup exclusion above.
            ratio = b.get("conversion_ratio")
            if _direction_tokens(
                b.get("conversion_direction")
            ) is None or _isna_t(ratio):
                return fail("MISSING_DENOMINATOR", f"adr_terms:{mc}")
            ratio = Decimal(str(ratio))
            if ratio <= 0:
                return fail("MISSING_DENOMINATOR", f"adr_ratio:{mc}")
            eq = rolled
            conv = {
                "conversion_direction": b["conversion_direction"],
                "conversion_ratio": float(ratio),
            }
        # LISTED_TICKER / UNLISTED_EQUIVALENT: the class's own count
        # prices at the bound listing (documented identical economics).
        leg_value = eq * Decimal(str(prow["close"])) * fx
        if leg_value < 0:
            return fail("MISSING_DENOMINATOR", f"negative_leg:{mc}")
        bid = str(b["binding_id"])
        if bid not in used_reviews:
            used_reviews[bid] = _winning_review(db, bid, c)
        rv = used_reviews[bid]
        leg: dict[str, Any] = {
            "unit": mc,
            "member_class": mc,
            "members": u["members"],
            "binding_id": bid,
            "binding_type": btype,
            "binding_review": (
                None
                if rv is None
                else {
                    "review_id": rv["review_id"],
                    "reviewer": rv["reviewer"],
                    "decision": rv["decision"],
                    "review_at": str(rv["review_at"]),
                }
            ),
            "evidence_accn": b.get("evidence_accn"),
            "evidence_sha256": b.get("evidence_sha256"),
            "class_ticker": target,
            "price": float(prow["close"]),
            "price_date": str(pa),
            "price_currency": pcur,
            "fx_rate": float(fx),
            "fact_accn": w.get("accn"),
            "fact_member": w.get("member_class"),
            "fact_instant_date": str(eng._d(w["instant_date"])),
            "fact_filed": str(eng._d(w["filed"])),
            "shares": float(w["value"]),
            "share_roll_factor": float(rl[0]),
            "rolled_shares": float(rolled),
            "equivalent_shares": float(eq),
            "leg_value": float(leg_value),
            "inventory_id": inv["inventory_id"],
            "inventory_as_of": str(inv["as_of"]),
        }
        if conv:
            leg.update(conv)
        if upc:
            leg["upc_pairing"] = "documented"
        legs.append(leg)
        cap += leg_value

    if excluded_units:
        for leg in legs:
            leg.setdefault("excluded_units", sorted(excluded_units))
    out["market_cap"] = float(cap)
    out["components"] = legs
    out["reason"] = None
    return out
