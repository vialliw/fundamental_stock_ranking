"""issuer_classes governance: curated class map, ADR ratios, fact
bindings, snapshot manifests, and the P3.2-owned dependency-event
channel (P3.2 R8/R8a + producer half of R8b).

Load discipline:
- config/issuer_classes.yaml is the canonical source; the loader assigns
  map_version as a strictly increasing positive integer.
- Every version is a COMPLETE atomic snapshot: all issuer_classes +
  issuer_class_fact_bindings rows for the new version, any new
  adr_ratio_history rows, the governance_snapshots manifest row, and the
  valuation_dependency_events row(s) land in ONE transaction.
- adr_ratio_history is cumulative across versions and outside the
  snapshot manifest/diff domain (covers-only validation).
- Identical content at pipeline start is a no-op — no version churn.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Iterable

import pandas as pd
import yaml

from .canonical import canonical_json, fact_identity_hash, parse_canonical_json

logger = logging.getLogger(__name__)

CONSUMER_NAME = "P3.2 v7"
MANIFEST_SCHEME = "governance-manifest-v1"
DIFF_SCHEME = "governance-diff-v1"

EVENT_ISSUER_CLASS_MAP_CHANGE = "ISSUER_CLASS_MAP_CHANGE"
EVENT_FACT_BINDING_CHANGE = "FACT_BINDING_CHANGE"
EVENT_ADR_RATIO_CHANGE = "ADR_RATIO_CHANGE"
EVENT_FACT_ADJUDICATION_CHANGE = "FACT_ADJUDICATION_CHANGE"
EVENT_TYPES = frozenset(
    {
        EVENT_ISSUER_CLASS_MAP_CHANGE,
        EVENT_FACT_BINDING_CHANGE,
        EVENT_ADR_RATIO_CHANGE,
        EVENT_FACT_ADJUDICATION_CHANGE,
    }
)

VALID_ROLES = frozenset({"ORDINARY", "ADR"})

# fact_adjudications controlled vocabulary (frozen at review):
# EXCLUDE — documentary evidence that the fact is superseded, wrong-
# scoped, or otherwise not a valid valuation constituent; "disagrees
# with another value" is never a reason.
# ROLE_OVERRIDE — keep the fact for audit but remove it from the
# ordinary four-quarter grid; source fy/fp/end_date identity is never
# rewritten — the canonical role is stored separately.
ADJ_ACTION_EXCLUDE = "EXCLUDE"
ADJ_ACTION_ROLE_OVERRIDE = "ROLE_OVERRIDE"
ADJ_ACTIONS = frozenset({ADJ_ACTION_EXCLUDE, ADJ_ACTION_ROLE_OVERRIDE})
ADJ_ROLE_OVERRIDES = frozenset({"TRANSITION", "CARVEOUT"})
ADJ_REASON_CODES = {
    ADJ_ACTION_EXCLUDE: frozenset(
        {
            "SUPERSEDED_BY_AMENDMENT",
            "WRONG_ENTITY_SCOPE",
            "NON_COMPARABLE_PERIOD",
            "INVALID_VALUATION_CONSTITUENT",
        }
    ),
    ADJ_ACTION_ROLE_OVERRIDE: frozenset(
        {"TRANSITION_STUB", "CARVEOUT_SCOPE", "PREDECESSOR_PERIOD"}
    ),
}


class GovernanceError(ValueError):
    """Map integrity / load / verification failure."""


# ---------------------------------------------------------------- model


@dataclass
class ClassEntry:
    issuer_key: str
    ticker: str
    economic_class_id: str
    instrument_role: str
    provenance_ref: str


@dataclass
class RatioEntry:
    issuer_key: str
    adr_ticker: str
    effective_date: date
    revision_seq: int
    ratio: Decimal
    public_at: datetime | None
    public_by_date: date
    provenance_ref: str


@dataclass
class BindingEntry:
    issuer_key: str
    economic_class_id: str
    fact_identity_hash: str
    fact: dict[str, Any]
    provenance_ref: str


@dataclass
class AdjudicationEntry:
    fact: dict[str, Any]
    fact_identity_hash: str
    revision_seq: int
    action: str
    role_override: str | None
    reason_code: str
    public_at: datetime | None
    public_by_date: date
    provenance_ref: str


@dataclass
class MapContent:
    classes: list[ClassEntry] = field(default_factory=list)
    ratios: list[RatioEntry] = field(default_factory=list)
    bindings: list[BindingEntry] = field(default_factory=list)


def _parse_date(v: Any, ctx: str) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except Exception as exc:
        raise GovernanceError(f"{ctx}: invalid date {v!r}") from exc


def parse_issuer_classes_yaml(path: Any) -> MapContent:
    """Parse + validate the curated map file (R8a integrity rules)."""
    import pathlib

    path = pathlib.Path(path)
    if not path.exists():
        raise GovernanceError(f"issuer_classes_path {path} does not exist")
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        raise GovernanceError(f"issuer_classes_path {path} does not parse: {exc}") from exc

    content = MapContent()
    seen_tickers: dict[str, tuple[str, str]] = {}
    seen_class_roles: dict[tuple[str, str], str] = {}

    for issuer in doc.get("issuers") or []:
        issuer_key = str(issuer.get("issuer_key") or "").strip()
        issuer_ref = str(issuer.get("provenance_ref") or "").strip()
        if not issuer_key or not issuer_ref:
            raise GovernanceError(
                "issuer_classes.yaml: every issuer requires issuer_key + provenance_ref"
            )
        for cls in issuer.get("classes") or []:
            class_id = str(cls.get("economic_class_id") or "").strip()
            role = str(cls.get("instrument_role") or "").strip()
            ref = str(cls.get("provenance_ref") or issuer_ref).strip()
            if not class_id or role not in VALID_ROLES:
                raise GovernanceError(
                    f"{issuer_key}: class requires economic_class_id and "
                    f"instrument_role in {sorted(VALID_ROLES)}"
                )
            tickers = [str(t).strip() for t in cls.get("tickers") or []]
            if not tickers:
                raise GovernanceError(f"{issuer_key}/{class_id}: no tickers")
            for t in tickers:
                if t in seen_tickers:
                    raise GovernanceError(
                        f"ticker {t} mapped twice: {seen_tickers[t]} vs "
                        f"({issuer_key}, {class_id})"
                    )
                seen_tickers[t] = (issuer_key, class_id)
                content.classes.append(
                    ClassEntry(issuer_key, t, class_id, role, ref)
                )
            key = (issuer_key, class_id)
            prev_role = seen_class_roles.get(key)
            if prev_role is not None and prev_role != role:
                raise GovernanceError(
                    f"{issuer_key}/{class_id}: mixed instrument roles"
                )
            seen_class_roles[key] = role
            if role == "ORDINARY" and len(tickers) > 1:
                # one listing per economic class — two ORDINARY tickers on
                # one class would double-represent it
                raise GovernanceError(
                    f"{issuer_key}/{class_id}: two ORDINARY listings share "
                    "one economic class"
                )
            for rr in cls.get("adr_ratios") or []:
                content.ratios.append(
                    RatioEntry(
                        issuer_key=issuer_key,
                        adr_ticker=tickers[0],
                        effective_date=_parse_date(
                            rr.get("effective_date"), f"{issuer_key} ratio"
                        ),
                        revision_seq=int(rr.get("revision_seq", 1)),
                        ratio=Decimal(str(rr.get("ratio"))),
                        public_at=(
                            datetime.fromisoformat(str(rr["public_at"]))
                            if rr.get("public_at") is not None
                            else None
                        ),
                        public_by_date=_parse_date(
                            rr.get("public_by_date"), f"{issuer_key} ratio public_by_date"
                        ),
                        provenance_ref=str(rr.get("provenance_ref") or "").strip(),
                    )
                )

    # every ADR class needs at least one ratio row
    adr_tickers = {c.ticker for c in content.classes if c.instrument_role == "ADR"}
    ratio_tickers = {r.adr_ticker for r in content.ratios}
    for t in sorted(adr_tickers - ratio_tickers):
        raise GovernanceError(
            f"issuer_classes.yaml: ADR {t} has no adr_ratio_history coverage"
        )
    for r in content.ratios:
        if not r.provenance_ref:
            raise GovernanceError(
                f"{r.issuer_key}/{r.adr_ticker}: ratio row missing provenance_ref"
            )
        if r.revision_seq < 1:
            raise GovernanceError(f"{r.adr_ticker}: revision_seq must be >= 1")

    for b in doc.get("fact_bindings") or []:
        issuer_key = str(b.get("issuer_key") or "").strip()
        class_id = str(b.get("economic_class_id") or "").strip()
        ref = str(b.get("provenance_ref") or "").strip()
        fact = dict(b.get("fact") or {})
        if not issuer_key or not class_id or not ref or not fact:
            raise GovernanceError(
                "issuer_classes.yaml: every binding requires issuer_key, "
                "economic_class_id, provenance_ref, fact"
            )
        content.bindings.append(
            BindingEntry(
                issuer_key=issuer_key,
                economic_class_id=class_id,
                fact_identity_hash=fact_identity_hash(fact),
                fact=fact,
                provenance_ref=ref,
            )
        )
    return content


def parse_fact_adjudications_yaml(path: Any) -> list[AdjudicationEntry]:
    """Parse + validate the curated adjudication file. The file is
    optional curation — a missing path yields no adjudications."""
    import pathlib

    path = pathlib.Path(path)
    if not path.exists():
        return []
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        raise GovernanceError(
            f"fact_adjudications_path {path} does not parse: {exc}"
        ) from exc
    entries: list[AdjudicationEntry] = []
    for i, a in enumerate(doc.get("adjudications") or []):
        ctx = f"adjudications[{i}]"
        fact = dict(a.get("fact") or {})
        action = str(a.get("action") or "").strip()
        role = a.get("role_override")
        role = str(role).strip() if role is not None else None
        reason = str(a.get("reason_code") or "").strip()
        ref = str(a.get("provenance_ref") or "").strip()
        if not fact or not ref:
            raise GovernanceError(
                f"{ctx}: requires fact + provenance_ref (documentary "
                "evidence is mandatory)"
            )
        if action not in ADJ_ACTIONS:
            raise GovernanceError(
                f"{ctx}: action must be one of {sorted(ADJ_ACTIONS)}"
            )
        if reason not in ADJ_REASON_CODES.get(action, frozenset()):
            raise GovernanceError(
                f"{ctx}: reason_code {reason!r} not in "
                f"{sorted(ADJ_REASON_CODES[action])} for {action} — "
                "'disagrees with another value' is never a reason"
            )
        if action == ADJ_ACTION_ROLE_OVERRIDE:
            if role not in ADJ_ROLE_OVERRIDES:
                raise GovernanceError(
                    f"{ctx}: role_override required and must be in "
                    f"{sorted(ADJ_ROLE_OVERRIDES)}"
                )
        elif role is not None:
            raise GovernanceError(
                f"{ctx}: role_override only allowed with ROLE_OVERRIDE"
            )
        try:
            seq = int(a.get("revision_seq"))
        except Exception as exc:
            raise GovernanceError(f"{ctx}: revision_seq required") from exc
        if seq < 1:
            raise GovernanceError(f"{ctx}: revision_seq must be >= 1")
        entries.append(
            AdjudicationEntry(
                fact=fact,
                fact_identity_hash=fact_identity_hash(fact),
                revision_seq=seq,
                action=action,
                role_override=role,
                reason_code=reason,
                public_at=(
                    datetime.fromisoformat(str(a["public_at"]))
                    if a.get("public_at") is not None
                    else None
                ),
                public_by_date=_parse_date(
                    a.get("public_by_date"), f"{ctx} public_by_date"
                ),
                provenance_ref=ref,
            )
        )
    return entries


# ------------------------------------------------------- row identifiers


def class_row_id(entry: dict[str, Any]) -> list[Any]:
    return [entry["issuer_key"], entry["ticker"], entry["map_version"]]


def binding_row_id(entry: dict[str, Any]) -> list[Any]:
    return [
        entry["issuer_key"],
        entry["economic_class_id"],
        entry["map_version"],
        entry["fact_identity_hash"],
    ]


def ratio_row_id(entry: dict[str, Any]) -> list[Any]:
    return [
        entry["issuer_key"],
        entry["adr_ticker"],
        str(entry["effective_date"])[:10],
        entry["revision_seq"],
        entry["map_version"],
    ]


def adjudication_row_id(entry: dict[str, Any]) -> list[Any]:
    """Complete row identifier — outside the snapshot domain, so
    2 members (never projected into snapshot-diff equality)."""
    return [entry["fact_identity_hash"], entry["revision_seq"]]


def _manifest_hash(classes: list[dict], bindings: list[dict]) -> str:
    payload = {
        "scheme": MANIFEST_SCHEME,
        "issuer_classes": sorted(
            [
                [
                    c["issuer_key"], c["ticker"], c["economic_class_id"],
                    c["instrument_role"], c["provenance_ref"], c["map_version"],
                ]
                for c in classes
            ]
        ),
        "issuer_class_fact_bindings": sorted(
            [
                [
                    b["issuer_key"], b["economic_class_id"], b["map_version"],
                    b["fact_identity_hash"],
                    str(b.get("cik")), str(b.get("ticker")), str(b.get("taxonomy")),
                    str(b.get("concept")), str(b.get("accn")), str(b.get("filed")),
                    str(b.get("form")), str(b.get("fy")), str(b.get("fp")),
                    str(b.get("frame")), str(b.get("start_date")),
                    str(b.get("end_date")), str(b.get("instant_date")),
                    str(b.get("unit")), str(b.get("value")),
                    b["provenance_ref"],
                ]
                for b in bindings
            ]
        ),
    }
    return hashlib.sha256(canonical_json(payload).encode()).hexdigest()


def _diff_hash(inserted: list[list], removed: list[list]) -> str:
    payload = {
        "scheme": DIFF_SCHEME,
        "inserted": sorted(canonical_json(x) for x in inserted),
        "removed": sorted(canonical_json(x) for x in removed),
    }
    return hashlib.sha256(canonical_json(payload).encode()).hexdigest()


# ---------------------------------------------------------------- loader


class GovernanceLoader:
    """Loads the curated map into the canonical tables."""

    def __init__(self, db: Any) -> None:
        self.db = db

    def current_version(self) -> int:
        df = self.db.query_df(
            "SELECT COALESCE(MAX(map_version), 0) AS v FROM governance_snapshots"
        )
        return int(df.iloc[0]["v"])

    def _snapshot_rows(self, version: int) -> tuple[list[dict], list[dict]]:
        classes = self.db.query_df(
            "SELECT * FROM issuer_classes WHERE map_version = ?", [version]
        ).to_dict("records")
        bindings = self.db.query_df(
            "SELECT * FROM issuer_class_fact_bindings WHERE map_version = ?",
            [version],
        ).to_dict("records")
        return classes, bindings

    def load(self, content: MapContent, provenance_ref: str) -> dict[str, Any]:
        """Idempotent load: identical content → no-op; new content → a
        new complete atomic map_version + manifest + events."""
        current = self.current_version()
        if current > 0:
            classes_db, bindings_db = self._snapshot_rows(current)
            new_classes = [
                {
                    "issuer_key": c.issuer_key,
                    "ticker": c.ticker,
                    "economic_class_id": c.economic_class_id,
                    "instrument_role": c.instrument_role,
                    "provenance_ref": c.provenance_ref,
                    "map_version": current,
                }
                for c in content.classes
            ]
            new_bindings = [
                {
                    "issuer_key": b.issuer_key,
                    "economic_class_id": b.economic_class_id,
                    "map_version": current,
                    "fact_identity_hash": b.fact_identity_hash,
                    **{
                        k: b.fact.get(k)
                        for k in (
                            "cik", "ticker", "taxonomy", "concept", "accn",
                            "filed", "form", "fy", "fp", "frame",
                            "start_date", "end_date", "instant_date",
                            "unit", "value",
                        )
                    },
                    "provenance_ref": b.provenance_ref,
                }
                for b in content.bindings
            ]
            if _manifest_hash(new_classes, new_bindings) == _manifest_hash(
                classes_db, bindings_db
            ):
                # snapshot domain unchanged — but a same-version ADR
                # ratio append (revision_seq correction) is still legal:
                # ratios are cumulative outside the snapshot domain and
                # carry their own event.
                new_ratios = self._new_ratio_rows(content.ratios, current)
                if not new_ratios:
                    return {"map_version": current, "changed": False}
                return self._append_ratio_rows(
                    new_ratios, current, provenance_ref
                )

        version = current + 1
        prev_classes, prev_bindings = (
            self._snapshot_rows(current) if current > 0 else ([], [])
        )
        # semantic identities (version-independent): a re-stated identical
        # row under a new version is unchanged, not "inserted"
        prev_class_sem = {
            (r["issuer_key"], r["ticker"], r["economic_class_id"],
             r["instrument_role"], r["provenance_ref"]): class_row_id(r)
            for r in prev_classes
        }
        prev_binding_sem = {
            (r["issuer_key"], r["economic_class_id"], r["fact_identity_hash"],
             r["provenance_ref"]): binding_row_id(r)
            for r in prev_bindings
        }

        class_rows = [
            {
                "issuer_key": c.issuer_key,
                "ticker": c.ticker,
                "economic_class_id": c.economic_class_id,
                "instrument_role": c.instrument_role,
                "provenance_ref": c.provenance_ref,
                "map_version": version,
            }
            for c in content.classes
        ]
        binding_rows = [
            {
                "issuer_key": b.issuer_key,
                "economic_class_id": b.economic_class_id,
                "map_version": version,
                "fact_identity_hash": b.fact_identity_hash,
                **{
                    k: b.fact.get(k)
                    for k in (
                        "cik", "ticker", "taxonomy", "concept", "accn",
                        "filed", "form", "fy", "fp", "frame",
                        "start_date", "end_date", "instant_date",
                        "unit", "value",
                    )
                },
                "provenance_ref": b.provenance_ref,
            }
            for b in content.bindings
        ]

        new_class_sem = {
            (r["issuer_key"], r["ticker"], r["economic_class_id"],
             r["instrument_role"], r["provenance_ref"]): class_row_id(r)
            for r in class_rows
        }
        new_binding_sem = {
            (r["issuer_key"], r["economic_class_id"], r["fact_identity_hash"],
             r["provenance_ref"]): binding_row_id(r)
            for r in binding_rows
        }

        inserted_ids = sorted(
            [new_class_sem[s] for s in new_class_sem.keys() - prev_class_sem.keys()]
            + [new_binding_sem[s] for s in new_binding_sem.keys() - prev_binding_sem.keys()],
            key=canonical_json,
        )
        removed_ids = sorted(
            [prev_class_sem[s] for s in prev_class_sem.keys() - new_class_sem.keys()]
            + [prev_binding_sem[s] for s in prev_binding_sem.keys() - new_binding_sem.keys()],
            key=canonical_json,
        )

        # ratio rows are cumulative — only NEW ratio rows insert at this
        # version (a re-declared identical row is a reaffirmation, kept
        # at its original version)
        ratio_rows = self._new_ratio_rows(content.ratios, version)

        manifest = _manifest_hash(class_rows, binding_rows)
        diff = _diff_hash(inserted_ids, removed_ids)

        # dependency events: union of pre+post issuer closures for every
        # ticker whose mapping/binding changed + per-ratio events
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        events = self._build_events(
            version, prev_classes, prev_bindings, class_rows,
            binding_rows, ratio_rows, inserted_ids, removed_ids,
            now, provenance_ref,
        )
        self._validate_events(events, inserted_ids, removed_ids, ratio_rows)

        con = self.db._con
        con.execute("BEGIN TRANSACTION")
        try:
            for r in class_rows:
                con.execute(
                    "INSERT INTO issuer_classes (issuer_key, ticker, "
                    "economic_class_id, instrument_role, provenance_ref, "
                    "map_version) VALUES (?,?,?,?,?,?)",
                    [r["issuer_key"], r["ticker"], r["economic_class_id"],
                     r["instrument_role"], r["provenance_ref"], r["map_version"]],
                )
            for r in binding_rows:
                con.execute(
                    "INSERT INTO issuer_class_fact_bindings (issuer_key, "
                    "economic_class_id, map_version, fact_identity_hash, "
                    "cik, ticker, taxonomy, concept, accn, filed, form, "
                    "fy, fp, frame, start_date, end_date, instant_date, "
                    "unit, value, provenance_ref) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [r["issuer_key"], r["economic_class_id"], r["map_version"],
                     r["fact_identity_hash"], r["cik"], r["ticker"],
                     r["taxonomy"], r["concept"], r["accn"], r["filed"],
                     r["form"], r["fy"], r["fp"], r["frame"], r["start_date"],
                     r["end_date"], r["instant_date"], r["unit"], r["value"],
                     r["provenance_ref"]],
                )
            for r in ratio_rows:
                con.execute(
                    "INSERT INTO adr_ratio_history (issuer_key, adr_ticker, "
                    "effective_date, revision_seq, ratio, public_at, "
                    "public_by_date, provenance_ref, map_version) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    [r["issuer_key"], r["adr_ticker"], r["effective_date"],
                     r["revision_seq"], r["ratio"], r["public_at"],
                     r["public_by_date"], r["provenance_ref"], r["map_version"]],
                )
            con.execute(
                "INSERT INTO governance_snapshots (map_version, "
                "manifest_hash, diff_hash, emitted_at, provenance_ref) "
                "VALUES (?,?,?,?,?)",
                [version, manifest, diff, now, provenance_ref],
            )
            for ev in events:
                con.execute(
                    "INSERT INTO valuation_dependency_events (event_id, "
                    "event_type, issuer_key, map_version, affected_scope, "
                    "emitted_at, provenance_ref) VALUES (?,?,?,?,?,?,?)",
                    [ev["event_id"], ev["event_type"], ev["issuer_key"],
                     ev["map_version"], ev["affected_scope"], ev["emitted_at"],
                     ev["provenance_ref"]],
                )
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        logger.info(
            "issuer_classes loaded: map_version=%d classes=%d bindings=%d "
            "ratios_new=%d events=%d",
            version, len(class_rows), len(binding_rows), len(ratio_rows),
            len(events),
        )
        return {
            "map_version": version,
            "changed": True,
            "events": len(events),
            "ratios_new": len(ratio_rows),
        }

    def _new_ratio_rows(
        self, ratios: list[RatioEntry], map_version: int
    ) -> list[dict[str, Any]]:
        """Ratio rows in `content` not already present (identity =
        issuer, ticker, effective_date, revision_seq)."""
        existing = self.db.query_df(
            "SELECT issuer_key, adr_ticker, effective_date, revision_seq "
            "FROM adr_ratio_history"
        ).to_dict("records")
        existing_keys = {
            (
                r["issuer_key"], r["adr_ticker"],
                str(r["effective_date"])[:10], int(r["revision_seq"]),
            )
            for r in existing
        }
        out = []
        for r in ratios:
            key = (
                r.issuer_key, r.adr_ticker, str(r.effective_date)[:10],
                r.revision_seq,
            )
            if key in existing_keys:
                continue
            out.append(
                {
                    "issuer_key": r.issuer_key,
                    "adr_ticker": r.adr_ticker,
                    "effective_date": r.effective_date,
                    "revision_seq": r.revision_seq,
                    "ratio": r.ratio,
                    "public_at": r.public_at,
                    "public_by_date": r.public_by_date,
                    "provenance_ref": r.provenance_ref,
                    "map_version": map_version,
                }
            )
        return out

    def _append_ratio_rows(
        self, ratio_rows: list[dict[str, Any]], version: int,
        provenance_ref: str,
    ) -> dict[str, Any]:
        """Same-map_version ADR ratio append: cumulative rows under the
        CURRENT version (no version bump, no new snapshot row — ratios
        are outside the manifest/diff domain), plus ADR_RATIO_CHANGE
        events, in ONE transaction."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        events = []
        for r in ratio_rows:
            scope = {
                "tickers": [r["adr_ticker"]],
                "changed_price_dates": None,
                "covers": [canonical_json(ratio_row_id(r))],
                "removes": [],
            }
            event_id = hashlib.sha256(
                canonical_json(
                    [EVENT_ADR_RATIO_CHANGE, r["issuer_key"], version, scope]
                ).encode()
            ).hexdigest()
            events.append(
                {
                    "event_id": event_id,
                    "event_type": EVENT_ADR_RATIO_CHANGE,
                    "issuer_key": r["issuer_key"],
                    "map_version": version,
                    "affected_scope": canonical_json(scope),
                    "emitted_at": now,
                    "provenance_ref": provenance_ref,
                }
            )
        self._validate_events(events, [], [], ratio_rows)
        con = self.db._con
        con.execute("BEGIN TRANSACTION")
        try:
            for r in ratio_rows:
                con.execute(
                    "INSERT INTO adr_ratio_history (issuer_key, adr_ticker, "
                    "effective_date, revision_seq, ratio, public_at, "
                    "public_by_date, provenance_ref, map_version) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    [r["issuer_key"], r["adr_ticker"], r["effective_date"],
                     r["revision_seq"], r["ratio"], r["public_at"],
                     r["public_by_date"], r["provenance_ref"], r["map_version"]],
                )
            for ev in events:
                con.execute(
                    "INSERT INTO valuation_dependency_events (event_id, "
                    "event_type, issuer_key, map_version, affected_scope, "
                    "emitted_at, provenance_ref) VALUES (?,?,?,?,?,?,?)",
                    [ev["event_id"], ev["event_type"], ev["issuer_key"],
                     ev["map_version"], ev["affected_scope"], ev["emitted_at"],
                     ev["provenance_ref"]],
                )
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        return {
            "map_version": version,
            "changed": True,
            "events": len(events),
            "ratios_new": len(ratio_rows),
        }

    def load_adjudications(
        self, entries: list[AdjudicationEntry], provenance_ref: str
    ) -> dict[str, Any]:
        """Append-only adjudication load (outside the snapshot domain):
        new (fact_identity_hash, revision_seq) rows + one
        FACT_ADJUDICATION_CHANGE event per new row in ONE transaction.
        Corrections must carry a revision_seq above the stored maximum
        for the fact; existing keys are reaffirmations and skip."""
        if not entries:
            return {"changed": False, "inserted": 0}
        existing = self.db.query_df(
            "SELECT fact_identity_hash, MAX(revision_seq) AS max_seq "
            "FROM fact_adjudications GROUP BY fact_identity_hash"
        ).to_dict("records")
        max_seq = {
            r["fact_identity_hash"]: int(r["max_seq"]) for r in existing
        }
        existing_keys = {
            (r["fact_identity_hash"], int(r["revision_seq"]))
            for r in self.db.query_df(
                "SELECT fact_identity_hash, revision_seq FROM "
                "fact_adjudications"
            ).to_dict("records")
        }
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        new_rows: list[dict[str, Any]] = []
        for e in entries:
            key = (e.fact_identity_hash, e.revision_seq)
            if key in existing_keys:
                continue
            if e.revision_seq <= max_seq.get(e.fact_identity_hash, 0):
                raise GovernanceError(
                    f"adjudication for {e.fact_identity_hash[:12]}…: "
                    f"revision_seq {e.revision_seq} does not exceed "
                    f"stored max {max_seq[e.fact_identity_hash]} — "
                    "corrections append higher revisions, never rewrite"
                )
            new_rows.append(
                {
                    "fact_identity_hash": e.fact_identity_hash,
                    "revision_seq": e.revision_seq,
                    "action": e.action,
                    "role_override": e.role_override,
                    "reason_code": e.reason_code,
                    **{
                        k: e.fact.get(k)
                        for k in (
                            "cik", "ticker", "taxonomy", "concept", "accn",
                            "filed", "form", "fy", "fp", "frame",
                            "start_date", "end_date", "instant_date",
                            "unit", "value",
                        )
                    },
                    "public_at": e.public_at,
                    "public_by_date": e.public_by_date,
                    "provenance_ref": e.provenance_ref,
                }
            )
        if not new_rows:
            return {"changed": False, "inserted": 0}
        version = self.current_version()
        events = []
        for r in new_rows:
            scope = {
                "tickers": [str(r["ticker"])] if r.get("ticker") else [],
                "analysis_date_start": None,
                "analysis_date_end": None,
                "covers": [canonical_json(adjudication_row_id(r))],
                "removes": [],
            }
            event_id = hashlib.sha256(
                canonical_json(
                    [
                        EVENT_FACT_ADJUDICATION_CHANGE,
                        str(r["ticker"]),
                        version,
                        scope,
                    ]
                ).encode()
            ).hexdigest()
            events.append(
                {
                    "event_id": event_id,
                    "event_type": EVENT_FACT_ADJUDICATION_CHANGE,
                    "issuer_key": str(r["ticker"]),
                    "map_version": version,
                    "affected_scope": canonical_json(scope),
                    "emitted_at": now,
                    "provenance_ref": provenance_ref,
                }
            )
        legal = {canonical_json(adjudication_row_id(r)) for r in new_rows}
        prior_covers: set[str] = set()
        for ev in self.db.query_df(
            "SELECT affected_scope FROM valuation_dependency_events"
        ).to_dict("records"):
            prior_covers.update(
                parse_canonical_json(ev["affected_scope"]).get("covers")
                or []
            )
        for ev in events:
            for cid in parse_canonical_json(ev["affected_scope"])["covers"]:
                if cid not in legal:
                    raise GovernanceError(
                        f"dangling adjudication covers id {cid!r}"
                    )
                if cid in prior_covers:
                    raise GovernanceError(
                        f"duplicate covers identifier {cid!r}"
                    )
        con = self.db._con
        con.execute("BEGIN TRANSACTION")
        try:
            for r in new_rows:
                con.execute(
                    "INSERT INTO fact_adjudications (fact_identity_hash, "
                    "revision_seq, action, role_override, reason_code, "
                    "cik, ticker, taxonomy, concept, accn, filed, form, "
                    "fy, fp, frame, start_date, end_date, instant_date, "
                    "unit, value, public_at, public_by_date, "
                    "provenance_ref) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [r["fact_identity_hash"], r["revision_seq"], r["action"],
                     r["role_override"], r["reason_code"], r["cik"],
                     r["ticker"], r["taxonomy"], r["concept"], r["accn"],
                     r["filed"], r["form"], r["fy"], r["fp"], r["frame"],
                     r["start_date"], r["end_date"], r["instant_date"],
                     r["unit"], r["value"], r["public_at"],
                     r["public_by_date"], r["provenance_ref"]],
                )
            for ev in events:
                con.execute(
                    "INSERT INTO valuation_dependency_events (event_id, "
                    "event_type, issuer_key, map_version, affected_scope, "
                    "emitted_at, provenance_ref) VALUES (?,?,?,?,?,?,?)",
                    [ev["event_id"], ev["event_type"], ev["issuer_key"],
                     ev["map_version"], ev["affected_scope"], ev["emitted_at"],
                     ev["provenance_ref"]],
                )
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        return {"changed": True, "inserted": len(new_rows)}

    def _validate_events(
        self,
        events: list[dict[str, Any]],
        inserted_ids: list[list],
        removed_ids: list[list],
        ratio_rows: list[dict],
    ) -> None:
        """Load validation (R8a): every covers/removes identifier must
        resolve to a real inserted/removed row; uniqueness is per
        lifecycle role — an identifier appears at most once in covers
        (its insertion version) and at most once in removes (its
        removal version) across ALL events; the same identifier in one
        covers and one removes is the normal lifecycle. Duplicates or
        dangling identifiers fail the load."""
        legal_covers = {canonical_json(x) for x in inserted_ids} | {
            canonical_json(ratio_row_id(r)) for r in ratio_rows
        }
        legal_removes = {canonical_json(x) for x in removed_ids}
        prior_covers: set[str] = set()
        prior_removes: set[str] = set()
        for ev in self.db.query_df(
            "SELECT affected_scope FROM valuation_dependency_events"
        ).to_dict("records"):
            scope = parse_canonical_json(ev["affected_scope"])
            prior_covers.update(scope.get("covers") or [])
            prior_removes.update(scope.get("removes") or [])

        seen_covers: set[str] = set()
        seen_removes: set[str] = set()
        for ev in events:
            scope = parse_canonical_json(ev["affected_scope"])
            for cid in scope.get("covers") or []:
                rid = parse_canonical_json(cid)
                if len(rid) not in (3, 4, 5):
                    raise GovernanceError(
                        f"malformed covers identifier {cid!r} in "
                        f"{ev['event_type']} event"
                    )
                if cid not in legal_covers:
                    raise GovernanceError(
                        f"dangling covers identifier {cid!r} — no "
                        f"inserted row in {ev['event_type']} event"
                    )
                if cid in seen_covers or cid in prior_covers:
                    raise GovernanceError(
                        f"duplicate covers identifier {cid!r} — an "
                        "identifier may appear in covers at most once"
                    )
                seen_covers.add(cid)
            for cid in scope.get("removes") or []:
                rid = parse_canonical_json(cid)
                if len(rid) not in (3, 4):
                    raise GovernanceError(
                        f"malformed removes identifier {cid!r} in "
                        f"{ev['event_type']} event"
                    )
                if cid not in legal_removes:
                    raise GovernanceError(
                        f"dangling removes identifier {cid!r} — no "
                        f"removed row in {ev['event_type']} event"
                    )
                if cid in seen_removes or cid in prior_removes:
                    raise GovernanceError(
                        f"duplicate removes identifier {cid!r} — an "
                        "identifier may appear in removes at most once"
                    )
                seen_removes.add(cid)

    def _issuer_closure(
        self, issuer_rows: list[dict], binding_rows: list[dict], issuer_key: str
    ) -> dict[str, Any]:
        """All tickers + classes reachable from an issuer at a version."""
        tickers = sorted(
            {r["ticker"] for r in issuer_rows if r["issuer_key"] == issuer_key}
        )
        classes = sorted(
            {
                r["economic_class_id"]
                for r in issuer_rows
                if r["issuer_key"] == issuer_key
            }
        )
        bound = sorted(
            {
                r["fact_identity_hash"]
                for r in binding_rows
                if r["issuer_key"] == issuer_key
            }
        )
        return {"tickers": tickers, "economic_class_ids": classes, "bindings": bound}

    def _build_events(
        self,
        version: int,
        prev_classes: list[dict],
        prev_bindings: list[dict],
        class_rows: list[dict],
        binding_rows: list[dict],
        ratio_rows: list[dict],
        inserted_ids: list[list],
        removed_ids: list[list],
        now: datetime,
        provenance_ref: str,
    ) -> list[dict[str, Any]]:
        """One event per (affected issuer, change kind). covers/removes
        carry the complete row identifiers belonging to that issuer;
        scope is the union of pre AND post issuer closures for every
        touched ticker — a move A→B re-derives both issuers."""
        prev_by_ticker = {r["ticker"]: r for r in prev_classes}
        new_by_ticker = {r["ticker"]: r for r in class_rows}

        # tickers whose mapping changed + issuers touched
        moved: dict[str, set[str]] = {}  # issuer -> changed tickers
        for t in set(prev_by_ticker) | set(new_by_ticker):
            a, b = prev_by_ticker.get(t), new_by_ticker.get(t)
            if a is None or b is None or (
                a["issuer_key"], a["economic_class_id"], a["instrument_role"],
                a["provenance_ref"],
            ) != (
                b["issuer_key"], b["economic_class_id"], b["instrument_role"],
                b["provenance_ref"],
            ):
                issuers = {x["issuer_key"] for x in (a, b) if x is not None}
                for i in issuers:
                    moved.setdefault(i, set()).add(t)

        prev_binding_sem = {
            (b["issuer_key"], b["economic_class_id"], b["fact_identity_hash"])
            for b in prev_bindings
        }
        new_binding_sem = {
            (b["issuer_key"], b["economic_class_id"], b["fact_identity_hash"])
            for b in binding_rows
        }
        binding_issuers = {i for i, _, _ in prev_binding_sem ^ new_binding_sem}

        def _closure(issuer_key: str) -> set[str]:
            return {
                r["ticker"]
                for r in prev_classes + class_rows
                if r["issuer_key"] == issuer_key
            }

        def _id_issuer(row_id: list) -> str:
            return str(row_id[0])

        events: list[dict[str, Any]] = []
        all_issuers = sorted(set(moved) | set(binding_issuers))
        for issuer_key in all_issuers:
            # union of pre+post issuer closures for every ticker whose
            # mapping/binding touched THIS issuer — a move A->B includes
            # both issuers' closures in the scope
            touched = set(moved.get(issuer_key, set()))
            scope_tickers: set[str] = set()
            for t in touched:
                for row in (prev_by_ticker.get(t), new_by_ticker.get(t)):
                    if row is not None:
                        scope_tickers |= _closure(row["issuer_key"])
            if issuer_key in binding_issuers or not touched:
                scope_tickers |= _closure(issuer_key)
            scope_tickers |= set(touched)

            covers = sorted(
                canonical_json(x)
                for x in inserted_ids
                if _id_issuer(x) == issuer_key
            )
            removes = sorted(
                canonical_json(x)
                for x in removed_ids
                if _id_issuer(x) == issuer_key
            )
            class_change = issuer_key in moved
            binding_change = issuer_key in binding_issuers
            kinds = []
            if class_change:
                kinds.append(EVENT_ISSUER_CLASS_MAP_CHANGE)
            if binding_change:
                kinds.append(EVENT_FACT_BINDING_CHANGE)
            for event_type in kinds:
                scope = {
                    "tickers": sorted(scope_tickers),
                    "analysis_date_start": None,
                    "analysis_date_end": None,
                    "covers": covers if event_type == EVENT_ISSUER_CLASS_MAP_CHANGE else [
                        c for c in covers
                        if len(parse_canonical_json(c)) == 4  # binding ids
                    ],
                    "removes": removes if event_type == EVENT_ISSUER_CLASS_MAP_CHANGE else [
                        c for c in removes
                        if len(parse_canonical_json(c)) == 4
                    ],
                }
                # ensure each event's covers/removes match its kind:
                # class ids have 3 members, binding ids have 4
                if event_type == EVENT_ISSUER_CLASS_MAP_CHANGE:
                    scope["covers"] = [
                        c for c in covers
                        if len(parse_canonical_json(c)) == 3
                    ]
                    scope["removes"] = [
                        c for c in removes
                        if len(parse_canonical_json(c)) == 3
                    ]
                event_id = hashlib.sha256(
                    canonical_json(
                        [event_type, issuer_key, version, scope]
                    ).encode()
                ).hexdigest()
                events.append(
                    {
                        "event_id": event_id,
                        "event_type": event_type,
                        "issuer_key": issuer_key,
                        "map_version": version,
                        "affected_scope": canonical_json(scope),
                        "emitted_at": now,
                        "provenance_ref": provenance_ref,
                    }
                )

        for r in ratio_rows:
            issuer_key = r["issuer_key"]
            scope = {
                "tickers": [r["adr_ticker"]],
                "changed_price_dates": None,  # consumer computes the diff
                "covers": [canonical_json(ratio_row_id(r))],
                "removes": [],
            }
            event_id = hashlib.sha256(
                canonical_json(
                    [EVENT_ADR_RATIO_CHANGE, issuer_key, version, scope]
                ).encode()
            ).hexdigest()
            events.append(
                {
                    "event_id": event_id,
                    "event_type": EVENT_ADR_RATIO_CHANGE,
                    "issuer_key": issuer_key,
                    "map_version": version,
                    "affected_scope": canonical_json(scope),
                    "emitted_at": now,
                    "provenance_ref": provenance_ref,
                }
            )
        return events


# ------------------------------------------------------------- reads


def current_class_map(db: Any) -> dict[str, dict[str, Any]]:
    """ticker -> mapping at the highest committed map_version."""
    df = db.query_df(
        """
        SELECT c.* FROM issuer_classes c
        JOIN (SELECT MAX(map_version) AS v FROM issuer_classes) m
          ON c.map_version = m.v
        """
    )
    return {
        r["ticker"]: {
            "issuer_key": r["issuer_key"],
            "economic_class_id": r["economic_class_id"],
            "instrument_role": r["instrument_role"],
            "map_version": int(r["map_version"]),
        }
        for r in df.to_dict("records")
    }


def issuer_classes_by_issuer(db: Any) -> dict[str, list[dict[str, Any]]]:
    """issuer_key -> class rows at the current map_version."""
    df = db.query_df(
        """
        SELECT c.* FROM issuer_classes c
        JOIN (SELECT MAX(map_version) AS v FROM issuer_classes) m
          ON c.map_version = m.v
        """
    )
    out: dict[str, list[dict[str, Any]]] = {}
    for r in df.to_dict("records"):
        out.setdefault(r["issuer_key"], []).append(r)
    return out


def current_bindings(db: Any) -> list[dict[str, Any]]:
    df = db.query_df(
        """
        SELECT b.* FROM issuer_class_fact_bindings b
        JOIN (SELECT MAX(map_version) AS v FROM issuer_class_fact_bindings) m
          ON b.map_version = m.v
        """
    )
    return df.to_dict("records")


def adr_ratio_history(db: Any, adr_ticker: str) -> list[dict[str, Any]]:
    return self_rows(db, adr_ticker)


def self_rows(db: Any, adr_ticker: str) -> list[dict[str, Any]]:
    return db.query_df(
        "SELECT * FROM adr_ratio_history WHERE adr_ticker = ? "
        "ORDER BY effective_date, revision_seq, map_version",
        [adr_ticker],
    ).to_dict("records")


def applicable_adr_ratio(
    db: Any,
    adr_ticker: str,
    price_asof_date: date,
    session_close: datetime | None,
) -> dict[str, Any] | None:
    return select_adr_ratio(
        self_rows(db, adr_ticker), price_asof_date, session_close
    )


def select_adr_ratio(
    rows: list[dict[str, Any]],
    price_asof_date: date,
    session_close: datetime | None,
) -> dict[str, Any] | None:
    """Frozen selection over an explicit row set: max effective_date <=
    price_asof_date whose publicity evidence precedes the session close —
    public_at <= close when timestamp evidence exists, else strict
    public_by_date < price_asof_date; same effective_date → highest
    public revision_seq; final tie → greatest map_version."""
    candidates = []
    for r in rows:
        eff = r["effective_date"]
        if isinstance(eff, datetime) or not isinstance(eff, date):
            eff = pd.to_datetime(eff).date()
        if eff > price_asof_date:
            continue
        public_at = r.get("public_at")
        pbd = r.get("public_by_date")
        if isinstance(pbd, datetime) or (pbd is not None and not isinstance(pbd, date)):
            pbd = pd.to_datetime(pbd).date()
        if public_at is not None and not pd.isna(public_at):
            if session_close is None:
                continue  # cannot evaluate timestamp publicity
            try:
                pa = pd.to_datetime(public_at)
                if pa.tzinfo is None:
                    pa = pa.tz_localize("UTC")
                else:
                    pa = pa.tz_convert("UTC")
                sc = session_close
                if sc.tzinfo is None:
                    sc = sc.replace(tzinfo=timezone.utc)
                if pa.to_pydatetime() > sc:
                    continue
            except Exception:
                continue
        elif pbd is not None:
            if not (pbd < price_asof_date):
                continue
        else:
            continue
        candidates.append(r)
    if not candidates:
        return None
    best_eff = max(
        r["effective_date"] for r in candidates
    )
    tier = [r for r in candidates if r["effective_date"] == best_eff]
    best_rev = max(int(r["revision_seq"]) for r in tier)
    tier = [r for r in tier if int(r["revision_seq"]) == best_rev]
    return max(tier, key=lambda r: int(r["map_version"]))


def all_adjudications(db: Any) -> dict[str, list[dict[str, Any]]]:
    """fact_identity_hash -> adjudication rows (all revisions)."""
    df = db.query_df(
        "SELECT * FROM fact_adjudications ORDER BY fact_identity_hash, "
        "revision_seq"
    )
    out: dict[str, list[dict[str, Any]]] = {}
    for r in df.to_dict("records"):
        out.setdefault(r["fact_identity_hash"], []).append(r)
    return out


def applicable_adjudication(
    rows: list[dict[str, Any]] | None,
    price_asof_date: date,
    session_close: datetime | None,
) -> dict[str, Any] | None:
    """PIT adjudication selection: the highest revision_seq whose
    publicity evidence precedes the session close — public_at <=
    session_close when timestamp evidence exists, else strict
    public_by_date < price_asof_date. A later decision never rewrites
    earlier history."""
    if not rows:
        return None
    candidates = []
    for r in rows:
        public_at = r.get("public_at")
        pbd = r.get("public_by_date")
        if pbd is not None and not (type(pbd) is date):
            pbd = pd.to_datetime(pbd).date()
        if public_at is not None and not pd.isna(public_at):
            if session_close is None:
                continue
            try:
                pa = pd.to_datetime(public_at)
                if pa.tzinfo is None:
                    pa = pa.tz_localize("UTC")
                else:
                    pa = pa.tz_convert("UTC")
                sc = session_close
                if sc.tzinfo is None:
                    sc = sc.replace(tzinfo=timezone.utc)
                if pa.to_pydatetime() > sc:
                    continue
            except Exception:
                continue
        elif pbd is not None:
            if not (pbd < price_asof_date):
                continue
        else:
            continue
        candidates.append(r)
    if not candidates:
        return None
    return max(candidates, key=lambda r: int(r["revision_seq"]))
