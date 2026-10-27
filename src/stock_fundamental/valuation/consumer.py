"""P3.2 invalidation consumer + governance detection fallbacks
(P3.2 R8b / R8a validation).

Consumes both channels:
- P3.1 `valuation_invalidation_events` (price/data dependency
  corrections), acked via `valuation_invalidation_acks`
- P3.2 `valuation_dependency_events` (issuer map / binding / ADR ratio
  changes), acked via `valuation_dependency_acks`

Discipline:
- events are consumed in (emitted_at, event_id) order
- scope is conservative (never narrower)
- a row is acked ONLY after its re-derived ranking_results payload is
  committed in the same transaction; a failed derivation leaves the ack
  absent and the row untouched (the event is retried)
- detection fallbacks run before each consume: uncovered rows and
  version/diff mismatches emit catch-up events rather than trusting
  unverified state
"""

from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, timezone
from typing import Any

import pandas as pd

from .canonical import canonical_json, parse_canonical_json
from .governance import (
    CONSUMER_NAME,
    DIFF_SCHEME,
    EVENT_ADR_RATIO_CHANGE,
    EVENT_FACT_ADJUDICATION_CHANGE,
    EVENT_FACT_BINDING_CHANGE,
    EVENT_ISSUER_CLASS_MAP_CHANGE,
    MANIFEST_SCHEME,
    adjudication_row_id,
    applicable_adr_ratio,
    binding_row_id,
    class_row_id,
    ratio_row_id,
)
from .calendar import session_close

logger = logging.getLogger(__name__)

SNAPSHOT_TABLE_ID_LEN = {3: "issuer_classes", 4: "issuer_class_fact_bindings"}
_RATIO_ID_LEN = 5


class GovernanceVerificationError(RuntimeError):
    """Manifest/diff verification failure — fail closed."""


# ------------------------------------------------------- verification


def _snapshot_rows(db: Any, version: int) -> tuple[list[dict], list[dict]]:
    classes = db.query_df(
        "SELECT * FROM issuer_classes WHERE map_version = ?", [version]
    ).to_dict("records")
    bindings = db.query_df(
        "SELECT * FROM issuer_class_fact_bindings WHERE map_version = ?",
        [version],
    ).to_dict("records")
    return classes, bindings


def _semantic_class_key(r: dict[str, Any]) -> tuple:
    return (
        r["issuer_key"], r["ticker"], r["economic_class_id"],
        r["instrument_role"], r["provenance_ref"],
    )


def _semantic_binding_key(r: dict[str, Any]) -> tuple:
    return (
        r["issuer_key"], r["economic_class_id"], r["fact_identity_hash"],
        r["provenance_ref"],
    )


def _version_diff(
    db: Any, version: int
) -> tuple[dict[tuple, list], dict[tuple, list]]:
    """Reconstruct the recorded predecessor→current semantic diff for a
    committed version from the retained versioned rows. Returns
    (prev_sem, new_sem) maps: semantic key -> canonical row id."""
    classes, bindings = _snapshot_rows(db, version)
    prev_classes, prev_bindings = (
        _snapshot_rows(db, version - 1) if version > 1 else ([], [])
    )
    prev_sem = {
        **{_semantic_class_key(r): class_row_id(r) for r in prev_classes},
        **{_semantic_binding_key(r): binding_row_id(r) for r in prev_bindings},
    }
    new_sem = {
        **{_semantic_class_key(r): class_row_id(r) for r in classes},
        **{_semantic_binding_key(r): binding_row_id(r) for r in bindings},
    }
    return prev_sem, new_sem


def _recorded_diff(
    db: Any, version: int
) -> tuple[set[str], set[str]]:
    """(inserted, removed) canonical-json row ids recorded by `version`'s
    snapshot diff — restricted to the two snapshot tables."""
    prev_sem, new_sem = _version_diff(db, int(version))
    inserted = {
        canonical_json(new_sem[k]) for k in new_sem.keys() - prev_sem.keys()
    }
    removed = {
        canonical_json(prev_sem[k]) for k in prev_sem.keys() - new_sem.keys()
    }
    return inserted, removed


def _evented_ids(db: Any, version: int | None = None) -> set[str]:
    """Canonical-json ids appearing in covers/removes members of events,
    optionally restricted to one map_version."""
    sql = "SELECT affected_scope FROM valuation_dependency_events"
    params: list[Any] = []
    if version is not None:
        sql += " WHERE map_version = ?"
        params.append(version)
    covered: set[str] = set()
    for ev in db.query_df(sql, params).to_dict("records"):
        scope = parse_canonical_json(ev["affected_scope"])
        for cid in (scope.get("covers") or []) + (scope.get("removes") or []):
            covered.add(cid)
    return covered


def verify_snapshot_manifests(db: Any) -> None:
    """Recompute manifest + diff hashes for every committed version and
    compare to recorded; a mismatch is a fail-closed error."""
    versions = db.query_df(
        "SELECT map_version, manifest_hash, diff_hash FROM "
        "governance_snapshots ORDER BY map_version"
    ).to_dict("records")
    from .governance import _manifest_hash, _diff_hash

    for v in versions:
        n = int(v["map_version"])
        classes, bindings = _snapshot_rows(db, n)
        if _manifest_hash(classes, bindings) != v["manifest_hash"]:
            raise GovernanceVerificationError(
                f"governance_snapshots v{n}: manifest_hash mismatch — "
                "versioned rows diverge from the recorded manifest"
            )
        inserted, removed = _recorded_diff(db, n)
        if _diff_hash(
            sorted((parse_canonical_json(x) for x in inserted), key=canonical_json),
            sorted((parse_canonical_json(x) for x in removed), key=canonical_json),
        ) != v["diff_hash"]:
            raise GovernanceVerificationError(
                f"governance_snapshots v{n}: diff_hash mismatch — "
                "recorded diff diverges from retained versioned rows"
            )


def verify_diff_completeness(db: Any, version: int) -> None:
    """The union of covers ∪ removes restricted to snapshot-table ids
    across all events of `version` must equal the recorded diff."""
    covered = {
        cid
        for cid in _evented_ids(db, int(version))
        if len(parse_canonical_json(cid)) in SNAPSHOT_TABLE_ID_LEN
    }
    inserted, removed = _recorded_diff(db, int(version))
    recorded = inserted | removed
    if covered != recorded:
        raise GovernanceVerificationError(
            f"governance diff v{version}: events cover {len(covered)} ids vs "
            f"recorded diff {len(recorded)} — un-evented snapshot change"
        )


def _committed_versions(db: Any) -> list[int]:
    return [
        int(r["map_version"])
        for r in db.query_df(
            "SELECT map_version FROM governance_snapshots ORDER BY map_version"
        ).to_dict("records")
    ]


def _issuer_tickers_at(db: Any, issuer_key: str, versions: set[int]) -> set[str]:
    """Tickers under an issuer across the given map_versions."""
    out: set[str] = set()
    for v in versions:
        out |= {
            r["ticker"]
            for r in db.query_df(
                "SELECT ticker FROM issuer_classes WHERE issuer_key = ? "
                "AND map_version = ?",
                [issuer_key, v],
            ).to_dict("records")
        }
    return out


def detect_diff_gaps(db: Any) -> list[dict[str, Any]]:
    """Version/diff-level fallback: for every committed map_version, the
    evented covers ∪ removes (snapshot-table ids only) must equal the
    recorded diff. Returns synthesized catch-up events covering exactly
    the un-evented diff elements — tagged at the diff's own version,
    with ids placed in covers/removes according to their diff role —
    and a scope spanning the touched issuers' closures across old AND
    new versions."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    events: list[dict[str, Any]] = []
    for n in _committed_versions(db):
        inserted, removed = _recorded_diff(db, n)
        evented = {
            cid
            for cid in _evented_ids(db, n)
            if len(parse_canonical_json(cid)) in SNAPSHOT_TABLE_ID_LEN
        }
        gap_ins = sorted(inserted - evented)
        gap_rem = sorted(removed - evented)
        if not gap_ins and not gap_rem:
            continue
        # group gap ids by issuer, then by kind (class ids len 3,
        # binding ids len 4) — one catch-up event per (version, issuer,
        # kind)
        groups: dict[tuple[str, str], dict[str, list[str]]] = {}
        for cid in gap_ins:
            rid = parse_canonical_json(cid)
            issuer = str(rid[0])
            kind = (
                EVENT_ISSUER_CLASS_MAP_CHANGE
                if len(rid) == 3
                else EVENT_FACT_BINDING_CHANGE
            )
            groups.setdefault((issuer, kind), {"covers": [], "removes": []})
            groups[(issuer, kind)]["covers"].append(cid)
        for cid in gap_rem:
            rid = parse_canonical_json(cid)
            issuer = str(rid[0])
            kind = (
                EVENT_ISSUER_CLASS_MAP_CHANGE
                if len(rid) == 3
                else EVENT_FACT_BINDING_CHANGE
            )
            groups.setdefault((issuer, kind), {"covers": [], "removes": []})
            groups[(issuer, kind)]["removes"].append(cid)
        for (issuer, kind), g in sorted(groups.items()):
            # scope = the issuer's closure across old AND new versions
            tickers = sorted(_issuer_tickers_at(db, issuer, {n - 1, n}))
            scope = {
                "tickers": tickers,
                "analysis_date_start": None,
                "analysis_date_end": None,
                "covers": sorted(g["covers"]),
                "removes": sorted(g["removes"]),
            }
            event_id = hashlib.sha256(
                canonical_json(["CATCH_UP", kind, issuer, n, scope]).encode()
            ).hexdigest()
            events.append(
                {
                    "event_id": event_id,
                    "event_type": kind,
                    "issuer_key": issuer,
                    "map_version": n,
                    "affected_scope": canonical_json(scope),
                    "emitted_at": now,
                    "provenance_ref": "catch-up-fallback",
                }
            )
    return events


def detect_uncovered_rows(db: Any) -> list[dict[str, Any]]:
    """Row-level fallback: rows whose complete identifiers appear in NO
    event's covers/removes member AND in no committed version's recorded
    diff — EXCLUDING restatements (a snapshot row whose semantic identity
    is unchanged from its predecessor version is legitimately not a diff
    element). The version-level fallback handles recorded-diff elements;
    this level catches ratio rows (outside the diff domain) and true
    orphan snapshot rows. Returns synthesized catch-up events."""
    covered = _evented_ids(db)
    recorded_all: set[str] = set()
    for n in _committed_versions(db):
        ins, rem = _recorded_diff(db, n)
        recorded_all |= ins | rem

    # semantic keys present at each version — a row whose semantic key
    # exists at (its version - 1) is a reaffirmation, not an orphan
    sem_at_version: dict[int, set[tuple]] = {}
    for n in _committed_versions(db):
        classes_v, bindings_v = _snapshot_rows(db, n)
        sem_at_version[n] = {
            _semantic_class_key(r) for r in classes_v
        } | {
            _semantic_binding_key(r) for r in bindings_v
        }

    def _restatement(row: dict[str, Any], kind: str) -> bool:
        v = int(row["map_version"])
        key = (
            _semantic_class_key(row)
            if kind == "class"
            else _semantic_binding_key(row)
        )
        return v > 1 and key in sem_at_version.get(v - 1, set())

    uncovered_classes = db.query_df(
        "SELECT * FROM issuer_classes"
    ).to_dict("records")
    uncovered_bindings = db.query_df(
        "SELECT * FROM issuer_class_fact_bindings"
    ).to_dict("records")
    uncovered_ratios = db.query_df(
        "SELECT * FROM adr_ratio_history"
    ).to_dict("records")
    uncovered_adjs = db.query_df(
        "SELECT * FROM fact_adjudications"
    ).to_dict("records")

    uncovered: dict[str, dict[str, Any]] = {}
    for r in uncovered_classes:
        cid = canonical_json(class_row_id(r))
        if cid not in covered and cid not in recorded_all and not _restatement(r, "class"):
            uncovered.setdefault(r["issuer_key"], {"classes": [], "bindings": [], "ratios": [], "adjudications": []})
            uncovered[r["issuer_key"]]["classes"].append(r)
    for r in uncovered_bindings:
        cid = canonical_json(binding_row_id(r))
        if cid not in covered and cid not in recorded_all and not _restatement(r, "binding"):
            uncovered.setdefault(r["issuer_key"], {"classes": [], "bindings": [], "ratios": [], "adjudications": []})
            uncovered[r["issuer_key"]]["bindings"].append(r)
    for r in uncovered_ratios:
        cid = canonical_json(ratio_row_id(r))
        if cid not in covered:
            uncovered.setdefault(r["issuer_key"], {"classes": [], "bindings": [], "ratios": [], "adjudications": []})
            uncovered[r["issuer_key"]]["ratios"].append(r)
    for r in uncovered_adjs:
        cid = canonical_json(adjudication_row_id(r))
        if cid not in covered:
            key = str(r.get("ticker") or r["fact_identity_hash"][:12])
            uncovered.setdefault(key, {"classes": [], "bindings": [], "ratios": [], "adjudications": []})
            uncovered[key]["adjudications"].append(r)

    if not uncovered:
        return []
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    events = []
    for issuer_key, groups in sorted(uncovered.items()):
        tickers = sorted(
            {r["ticker"] for r in groups["classes"]}
            | {r["adr_ticker"] for r in groups["ratios"]}
            | {str(r["ticker"]) for r in groups["adjudications"] if r.get("ticker")}
            | {
                r["ticker"]
                for r in db.query_df(
                    "SELECT ticker FROM issuer_classes WHERE issuer_key = ?",
                    [issuer_key],
                ).to_dict("records")
            }
        )
        covers = [
            canonical_json(class_row_id(r)) for r in groups["classes"]
        ] + [
            canonical_json(binding_row_id(r)) for r in groups["bindings"]
        ] + [
            canonical_json(ratio_row_id(r)) for r in groups["ratios"]
        ] + [
            canonical_json(adjudication_row_id(r)) for r in groups["adjudications"]
        ]
        version = max(
            [int(r["map_version"]) for r in groups["classes"] + groups["bindings"] + groups["ratios"]]
            + _committed_versions(db)
            + [0]
        )
        etype = (
            EVENT_FACT_ADJUDICATION_CHANGE
            if groups["adjudications"]
            and not (groups["classes"] or groups["bindings"] or groups["ratios"])
            else EVENT_ADR_RATIO_CHANGE
            if groups["ratios"]
            and not (groups["classes"] or groups["bindings"] or groups["adjudications"])
            else EVENT_ISSUER_CLASS_MAP_CHANGE
        )
        scope = {
            "tickers": tickers,
            "analysis_date_start": None,
            "analysis_date_end": None,
            "covers": sorted(covers),
            "removes": [],
        }
        event_id = hashlib.sha256(
            canonical_json(["CATCH_UP", etype, issuer_key, version, scope]).encode()
        ).hexdigest()
        events.append(
            {
                "event_id": event_id,
                "event_type": etype,
                "issuer_key": issuer_key,
                "map_version": version,
                "affected_scope": canonical_json(scope),
                "emitted_at": now,
                "provenance_ref": "catch-up-fallback",
            }
        )
    return events


def emit_catch_up_events(db: Any) -> int:
    """Emit catch-up dependency events at both detection levels —
    version/diff gaps first, then row-level uncovered rows — deduplicated
    by event_id; returns the number emitted."""
    events = detect_diff_gaps(db) + detect_uncovered_rows(db)
    existing = {
        r["event_id"]
        for r in db.query_df(
            "SELECT event_id FROM valuation_dependency_events"
        ).to_dict("records")
    }
    emitted = 0
    for ev in events:
        if ev["event_id"] in existing:
            continue
        db.execute(
            "INSERT INTO valuation_dependency_events (event_id, "
            "event_type, issuer_key, map_version, affected_scope, "
            "emitted_at, provenance_ref) VALUES (?,?,?,?,?,?,?)",
            [ev["event_id"], ev["event_type"], ev["issuer_key"],
             ev["map_version"], ev["affected_scope"], ev["emitted_at"],
             ev["provenance_ref"]],
        )
        emitted += 1
    return emitted


# ------------------------------------------------------------- consumer


class InvalidationConsumer:
    """Consumes both invalidation channels in (emitted, id) order."""

    def __init__(
        self,
        db: Any,
        price_source: str,
        *,
        max_price_lag_days: int = 7,
        exchange_calendar: str = "XNYS",
        engine_kwargs: dict[str, Any] | None = None,
    ) -> None:
        self.db = db
        self.price_source = price_source
        self.max_price_lag_days = max_price_lag_days
        self.exchange_calendar = exchange_calendar
        self.engine_kwargs = engine_kwargs or {}

    # ------------------------- rederivation write --------------------

    def _payload_update(
        self, valuation_df: pd.DataFrame, analysis_date: date
    ) -> None:
        """UPDATE ranking_results P3.2 columns for the given analysis
        date from a valuation frame; never writes skipped markers."""
        from .engine import PAYLOAD_COLUMNS
        from ..config.loader import load_ranking_config

        df = valuation_df[valuation_df["valuation_evaluated"] == True]
        if df.empty:
            return
        # P3.7: the frame is computed under the active methodology
        # version; scope the write so coexisting same-date rows of
        # other versions are never overwritten.
        active_version = str(
            getattr(load_ranking_config(), "methodology_version", "P1.0"))
        cols = [c for c in PAYLOAD_COLUMNS if c != "valuation_evaluated"]
        sets = ", ".join(f"{c} = ?" for c in ["valuation_evaluated"] + cols)
        con = self.db._con
        for _, r in df.iterrows():
            params = [bool(r["valuation_evaluated"])]
            for c in cols:
                v = r[c]
                if isinstance(v, float) and v != v:
                    v = None
                if isinstance(v, pd.Timestamp):
                    v = v.to_pydatetime()
                if isinstance(v, date) and not isinstance(v, datetime):
                    v = v
                params.append(v)
            con.execute(
                f"UPDATE ranking_results SET {sets} "
                "WHERE ticker = ? AND analysis_date = ? "
                "AND methodology_version = ?",
                params + [r["ticker"], analysis_date, active_version],
            )

    def _recompute(
        self, tickers: list[str], analysis_date: date
    ) -> pd.DataFrame:
        from .engine import compute_valuation

        return compute_valuation(
            self.db,
            analysis_date,
            self.price_source,
            max_price_lag_days=self.max_price_lag_days,
            exchange_calendar=self.exchange_calendar,
            tickers=tickers,
            **self.engine_kwargs,
        )

    # ------------------------- event consumption ---------------------

    def _target_dates(
        self, ticker: str, price_start: date | None, price_end: date | None
    ) -> list[date]:
        """Persisted (ticker, analysis_date) rows whose persisted
        price_asof_date falls in the event's affected price-date
        window (NOT merely analysis_date)."""
        if price_start is None and price_end is None:
            df = self.db.query_df(
                "SELECT DISTINCT analysis_date FROM ranking_results "
                "WHERE ticker = ? AND valuation_evaluated = TRUE",
                [ticker],
            )
        else:
            df = self.db.query_df(
                "SELECT DISTINCT analysis_date FROM ranking_results "
                "WHERE ticker = ? AND valuation_evaluated = TRUE "
                "AND price_asof_date >= ? AND price_asof_date <= ?",
                [ticker, price_start, price_end],
            )
        return sorted(_d(r["analysis_date"]) for r in df.to_dict("records"))

    def consume_p31_events(self) -> dict[str, int]:
        """Consume un-acked P3.1 invalidation events."""
        pending = self.db.query_df(
            """
            SELECT e.* FROM valuation_invalidation_events e
            LEFT JOIN valuation_invalidation_acks a
              ON a.invalidation_id = e.invalidation_id
             AND a.consumer = ?
            WHERE a.invalidation_id IS NULL
            ORDER BY e.recorded_at, e.invalidation_id
            """,
            [CONSUMER_NAME],
        ).to_dict("records")
        consumed = 0
        for ev in pending:
            ticker = ev["ticker"]
            dates = self._target_dates(
                ticker,
                _d(ev["affected_price_date_start"]),
                _d(ev["affected_price_date_end"]),
            )
            processed: list[str] = []
            con = self.db._con
            con.execute("BEGIN TRANSACTION")
            try:
                for d in dates:
                    df = self._recompute([ticker], d)
                    self._payload_update(df, d)
                    processed.append(str(d))
                scope = canonical_json(
                    {
                        "ticker": ticker,
                        "analysis_dates": processed,
                        "dependency_change": ev["dependency_change"],
                        "dependency_ref": ev["dependency_ref"],
                    }
                )
                ack_id = hashlib.sha256(
                    canonical_json([ev["invalidation_id"], CONSUMER_NAME]).encode()
                ).hexdigest()
                con.execute(
                    "INSERT INTO valuation_invalidation_acks (ack_id, "
                    "invalidation_id, consumer, consumed_scope, "
                    "acknowledged_at) VALUES (?,?,?,?,?)",
                    [ack_id, ev["invalidation_id"], CONSUMER_NAME, scope,
                     datetime.now(timezone.utc).replace(tzinfo=None)],
                )
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
            consumed += 1
        return {"p31_events_consumed": consumed}

    def _adr_changed_dates(
        self, adr_ticker: str, covered_ids: set[str]
    ) -> list[date] | None:
        """Exact `changed_price_dates`: persisted price_asof_dates whose
        applicable-ratio selection differs between pre-change history
        (all rows minus the event's covered rows) and post-change
        history, replayed under the frozen selection rule. Returns None
        when the diff is not computable (widen to full closure)."""
        from decimal import Decimal

        from .governance import select_adr_ratio, self_rows

        rows_full = self_rows(self.db, adr_ticker)
        rows_pre = [
            r
            for r in rows_full
            if canonical_json(ratio_row_id(r)) not in covered_ids
        ]
        if len(rows_pre) == len(rows_full):
            return None  # covered ids don't resolve — widen
        persisted = self.db.query_df(
            "SELECT DISTINCT price_asof_date FROM ranking_results "
            "WHERE ticker = ? AND valuation_evaluated = TRUE "
            "AND price_asof_date IS NOT NULL",
            [adr_ticker],
        ).to_dict("records")
        changed: list[date] = []
        for r in persisted:
            d = _d(r["price_asof_date"])
            if d is None:
                continue
            close = session_close(d, self.exchange_calendar)
            post = select_adr_ratio(rows_full, d, close)
            pre = select_adr_ratio(rows_pre, d, close)
            same = (post is None and pre is None) or (
                post is not None
                and pre is not None
                and Decimal(str(post["ratio"])) == Decimal(str(pre["ratio"]))
            )
            if not same:
                changed.append(d)
        return changed

    def consume_p32_events(self) -> dict[str, int]:
        """Consume un-acked P3.2 dependency events."""
        pending = self.db.query_df(
            """
            SELECT e.* FROM valuation_dependency_events e
            LEFT JOIN valuation_dependency_acks a
              ON a.event_id = e.event_id AND a.consumer = ?
            WHERE a.event_id IS NULL
            ORDER BY e.emitted_at, e.event_id
            """,
            [CONSUMER_NAME],
        ).to_dict("records")
        consumed = 0
        for ev in pending:
            scope = parse_canonical_json(ev["affected_scope"])
            tickers = sorted(set(scope.get("tickers") or []))
            # conservative expansion: full issuer closure at the
            # current map version for every scope ticker
            for t in list(tickers):
                issuers = self.db.query_df(
                    "SELECT DISTINCT issuer_key FROM issuer_classes "
                    "WHERE ticker = ?",
                    [t],
                )["issuer_key"].tolist()
                for ik in issuers:
                    tickers += self.db.query_df(
                        "SELECT ticker FROM issuer_classes WHERE issuer_key = ?",
                        [ik],
                    )["ticker"].tolist()
            tickers = sorted(set(tickers))

            d0 = _d(scope.get("analysis_date_start"))
            d1 = _d(scope.get("analysis_date_end"))
            processed: list[str] = []
            con = self.db._con
            con.execute("BEGIN TRANSACTION")
            try:
                if ev["event_type"] == EVENT_ADR_RATIO_CHANGE:
                    # scope by affected price_asof_date — includes stale/
                    # weekend rows whose analysis date differs. Exact
                    # changed_price_dates when computable; widen to the
                    # full issuer closure otherwise.
                    covered_ids = set(scope.get("covers") or [])
                    adr_t = (
                        parse_canonical_json(next(iter(covered_ids)))[1]
                        if covered_ids
                        else (tickers[0] if tickers else None)
                    )
                    changed = (
                        self._adr_changed_dates(adr_t, covered_ids)
                        if adr_t
                        else None
                    )
                    if changed is None:
                        dates = sorted(
                            {
                                _d(r["analysis_date"])
                                for t in tickers
                                for r in self.db.query_df(
                                    "SELECT DISTINCT analysis_date FROM "
                                    "ranking_results WHERE ticker = ? AND "
                                    "valuation_evaluated = TRUE",
                                    [t],
                                ).to_dict("records")
                            }
                        )
                    elif not changed:
                        dates = []  # no dependent rows affected — ack only
                    else:
                        dates = sorted(
                            {
                                _d(r["analysis_date"])
                                for t in tickers
                                for r in self.db.query_df(
                                    "SELECT DISTINCT analysis_date FROM "
                                    "ranking_results WHERE ticker = ? AND "
                                    "valuation_evaluated = TRUE AND "
                                    "price_asof_date IN ("
                                    + ",".join("?" * len(changed)) + ")",
                                    [t] + changed,
                                ).to_dict("records")
                            }
                        )
                else:
                    if d0 is None and d1 is None:
                        dates = sorted(
                            {
                                _d(r["analysis_date"])
                                for t in tickers
                                for r in self.db.query_df(
                                    "SELECT DISTINCT analysis_date FROM "
                                    "ranking_results WHERE ticker = ? AND "
                                    "valuation_evaluated = TRUE",
                                    [t],
                                ).to_dict("records")
                            }
                        )
                    else:
                        dates = sorted(
                            {
                                _d(r["analysis_date"])
                                for t in tickers
                                for r in self.db.query_df(
                                    "SELECT DISTINCT analysis_date FROM "
                                    "ranking_results WHERE ticker = ? AND "
                                    "valuation_evaluated = TRUE AND "
                                    "analysis_date >= ? AND analysis_date <= ?",
                                    [t, d0, d1],
                                ).to_dict("records")
                            }
                        )
                for d in dates:
                    df = self._recompute(tickers, d)
                    self._payload_update(df, d)
                    processed.append(str(d))
                consumed_scope = canonical_json(
                    {
                        "tickers": tickers,
                        "analysis_dates": processed,
                        "event_type": ev["event_type"],
                        "map_version": ev["map_version"],
                    }
                )
                con.execute(
                    "INSERT INTO valuation_dependency_acks (event_id, "
                    "consumer, consumed_at, consumed_scope) "
                    "VALUES (?,?,?,?)",
                    [ev["event_id"], CONSUMER_NAME,
                     datetime.now(timezone.utc).replace(tzinfo=None),
                     consumed_scope],
                )
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
            consumed += 1
        return {"p32_events_consumed": consumed}

    def consume(self) -> dict[str, int]:
        """Detection fallbacks, then both channels in order."""
        verify_snapshot_manifests(self.db)
        emitted = emit_catch_up_events(self.db)
        versions = [
            int(r["map_version"])
            for r in self.db.query_df(
                "SELECT DISTINCT map_version FROM governance_snapshots"
            ).to_dict("records")
        ]
        for v in versions:
            verify_diff_completeness(self.db, v)
        out = {"catch_up_events_emitted": emitted}
        out.update(self.consume_p31_events())
        out.update(self.consume_p32_events())
        return out


def _d(v: Any) -> date | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return pd.to_datetime(v).date()
    except Exception:
        return None
