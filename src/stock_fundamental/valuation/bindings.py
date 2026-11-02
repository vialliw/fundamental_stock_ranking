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

import json
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import pandas as pd

from ..sec.filing_shares import member_class_letters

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
