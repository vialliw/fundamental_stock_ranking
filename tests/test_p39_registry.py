"""P3.9 class-binding registry — property tests (spec v4 R0/R4/R9/R10).

These tests assert PROPERTIES of the append-only machinery and the
deterministic as-of resolver — usability windows, dual-timestamp PIT
gates, the R9 approval gate, lifecycle ordering with TERMINATED final,
conflict fail-closed, deterministic tie-breaks, supersession-chain
semantics and write-time cycle rejection. They run on fresh temp
DuckDB files only — the production DB is never touched.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.valuation import bindings as reg
from stock_fundamental.valuation.bindings import (
    BindingWriteError,
    insert_binding_events,
    insert_binding_reviews,
    insert_class_bindings,
    insert_class_inventory,
    latest_class_inventory,
    resolve_binding,
    resolve_bindings,
)

CIK = "0000123456"
# Regular-session close instant for the frozen baseline day (UTC).
CLOSE = "2026-10-30 20:00:00"
POST_CLOSE = "2026-10-30 21:00:00"
T0 = "2026-01-01 00:00:00"
T1 = "2026-02-01 00:00:00"
T2 = "2026-03-01 00:00:00"
T3 = "2026-04-01 00:00:00"


def _binding(
    bid: str,
    *,
    class_label: str = "CLASS_A",
    btype: str = "LISTED_TICKER",
    target: str | None = "TKRA",
    eff: str = T0,
    acc: str = T0,
    supersedes: str | None = None,
    **kw,
) -> dict:
    row = {
        "binding_id": bid,
        "cik": CIK,
        "class_label": class_label,
        "binding_type": btype,
        "target_ticker": target,
        "evidence_accn": "0000000000-26-000001",
        "evidence_section": "10-K Item 1",
        "evidence_sha256": "a" * 64,
        "effective_from": eff,
        "evidence_accepted_at": acc,
        "supersedes": supersedes,
        "source": "p39-seed",
        "created_at": T0,
    }
    row.update(kw)
    return row


def _review(
    rid: str,
    bid: str,
    decision: str,
    *,
    at: str = T1,
    subject_type: str = "BINDING",
) -> dict:
    return {
        "review_id": rid,
        "subject_type": subject_type,
        "binding_id": bid,
        "reviewer": "adjudicator-1",
        "evidence_inspected": [
            {"accn": "0000000000-26-000001", "sha256": "a" * 64}
        ],
        "decision": decision,
        "rationale": f"{decision} per spec",
        "review_at": at,
        "created_at": at,
    }


def _event(
    eid: str, bid: str, etype: str, *, eff: str, known: str
) -> dict:
    return {
        "event_id": eid,
        "binding_id": bid,
        "event_type": etype,
        "effective_from": eff,
        "evidence_known_at": known,
        "provenance": "drift-monitor run 7",
        "created_at": known,
    }


def _usable(db: DuckDBManager, bid: str = "b1", **kw) -> dict:
    """Install one approved, uneventful binding — usable at CLOSE."""
    row = _binding(bid, **kw)
    insert_class_bindings(db, [row])
    insert_binding_reviews(db, [_review(f"rv-{bid}", bid, "APPROVED")])
    return row


@pytest.fixture
def db(tmp_path: Path) -> DuckDBManager:
    manager = DuckDBManager(tmp_path / "p39.duckdb")
    yield manager
    manager.close()


# ------------------------------------------------------- schema shape


def test_registry_tables_carry_spec_columns(db):
    cols = {
        r[0]
        for r in db.execute(
            "SELECT table_name, column_name FROM information_schema."
            "columns WHERE table_name IN ('class_bindings', "
            "'binding_events', 'binding_reviews', 'class_inventory')"
        ).fetchall()
    }
    for tbl, expected in (
        (
            "class_bindings",
            {
                "binding_id", "cik", "class_label", "binding_type",
                "target_ticker", "conversion_direction",
                "conversion_ratio", "conversion_restrictions",
                "economic_rights", "evidence_accn", "evidence_section",
                "evidence_sha256", "effective_from",
                "evidence_accepted_at", "supersedes", "created_at",
                "source",
            },
        ),
        (
            "binding_events",
            {
                "event_id", "binding_id", "event_type",
                "effective_from", "evidence_known_at", "provenance",
                "created_at",
            },
        ),
        (
            "binding_reviews",
            {
                "review_id", "binding_id", "reviewer",
                "evidence_inspected", "decision", "rationale",
                "review_at",
            },
        ),
        (
            "class_inventory",
            {
                "inventory_id", "cik", "as_of", "economic_units",
                "incorporated_filings", "provenance", "created_at",
            },
        ),
    ):
        names = {
            r[0]
            for r in db.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = ?",
                [tbl],
            ).fetchall()
        }
        assert expected <= names
        assert "status" not in names, f"{tbl} must not have a status column"
    assert cols  # sanity: the query above returned rows


def test_append_only_contract_no_mutation_paths():
    """No UPDATE/DELETE code path exists for the four registry tables —
    in the DDL module or the registry machinery."""
    root = Path(__file__).resolve().parents[1]
    pattern = re.compile(
        r"(?i)\b(?:UPDATE|DELETE\s+FROM)\s+"
        r"(?:class_bindings|binding_events|binding_reviews|"
        r"class_inventory)\b"
    )
    for src in (
        root / "src/stock_fundamental/storage/duckdb.py",
        root / "src/stock_fundamental/valuation/bindings.py",
    ):
        assert not pattern.search(
            src.read_text(encoding="utf-8")
        ), f"mutation path found in {src.name}"


def test_derived_cache_documented_not_authoritative():
    doc = reg.__doc__ or ""
    assert "issuer_class_fact_bindings" in doc
    assert reg.DERIVED_CACHE_TABLE == "issuer_class_fact_bindings"
    assert "never independently authorize" in doc


# ------------------------------------------------- usability windows


def test_approved_binding_resolves_at_cutoff(db):
    _usable(db, "b1")
    got = resolve_binding(db, CIK, "CLASS_A", CLOSE)
    assert got is not None
    assert got["binding_id"] == "b1"
    assert got["binding_type"] == "LISTED_TICKER"
    assert got["target_ticker"] == "TKRA"


def test_unreviewed_binding_invisible(db):
    insert_class_bindings(db, [_binding("b1")])
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None


def test_rejected_binding_unusable(db):
    insert_class_bindings(db, [_binding("b1")])
    insert_binding_reviews(db, [_review("r1", "b1", "REJECTED")])
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None


def test_revoked_approval_unusable(db):
    insert_class_bindings(db, [_binding("b1")])
    insert_binding_reviews(
        db,
        [
            _review("r1", "b1", "APPROVED", at=T1),
            _review("r2", "b1", "REVOKED", at=T2),
        ],
    )
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None


def test_rejected_after_approval_unusable(db):
    """The latest decision governs — a REJECTED recorded after an
    APPROVED also fails closed, not only REVOKED."""
    insert_class_bindings(db, [_binding("b1")])
    insert_binding_reviews(
        db,
        [
            _review("r1", "b1", "APPROVED", at=T1),
            _review("r2", "b1", "REJECTED", at=T2),
        ],
    )
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None


def test_revocation_after_cutoff_does_not_rewrite_history(db):
    """A later revocation is invisible at an earlier cutoff — the
    historical as-of still resolves."""
    insert_class_bindings(db, [_binding("b1")])
    insert_binding_reviews(
        db,
        [
            _review("r1", "b1", "APPROVED", at=T1),
            _review("r2", "b1", "REVOKED", at=POST_CLOSE),
        ],
    )
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is not None
    assert resolve_binding(db, CIK, "CLASS_A", "2026-11-01 00:00:00") is None


def test_approval_after_cutoff_invisible_then_usable(db):
    insert_class_bindings(db, [_binding("b1")])
    insert_binding_reviews(
        db, [_review("r1", "b1", "APPROVED", at=POST_CLOSE)]
    )
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None
    assert (
        resolve_binding(db, CIK, "CLASS_A", "2026-11-01 00:00:00")
        is not None
    )


def test_effective_from_future_invisible(db):
    _usable(db, "b1", eff="2026-11-05 00:00:00")
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None
    assert (
        resolve_binding(db, CIK, "CLASS_A", "2026-11-06 00:00:00")
        is not None
    )


def test_same_day_post_close_acceptance_never_authorizes_close(db):
    """R10: a filing accepted after the close instant does not
    authorize that day's valuation even on the same calendar day."""
    _usable(db, "b1", acc="2026-10-30 20:30:00")  # 30 min post-close
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None
    assert resolve_binding(db, CIK, "CLASS_A", POST_CLOSE) is not None


def test_same_day_pre_close_acceptance_usable(db):
    _usable(db, "b1", acc="2026-10-30 15:00:00")
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is not None


def test_cutoff_must_be_an_instant_not_a_date(db):
    _usable(db, "b1")
    with pytest.raises(ValueError):
        resolve_binding(db, CIK, "CLASS_A", date(2026, 10, 30))


# -------------------------------------------------- lifecycle events


def test_suspension_disables_binding_from_known_instant(db):
    _usable(db, "b1")
    insert_binding_events(
        db, [_event("e1", "b1", "SUSPENDED", eff=T2, known=T2)]
    )
    assert resolve_binding(db, CIK, "CLASS_A", T1) is not None
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None


def test_late_known_suspension_never_retroactively_invalidates(db):
    """R2-B1: suspension effective before the cutoff but only KNOWN
    after it leaves the historical as-of intact."""
    _usable(db, "b1")
    insert_binding_events(
        db,
        [_event("e1", "b1", "SUSPENDED", eff=T1, known=POST_CLOSE)],
    )
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is not None
    assert resolve_binding(db, CIK, "CLASS_A", "2026-11-01 00:00:00") is None


def test_reinstate_clears_prior_suspension(db):
    _usable(db, "b1")
    insert_binding_events(
        db,
        [
            _event("e1", "b1", "SUSPENDED", eff=T2, known=T2),
            _event("e2", "b1", "REINSTATED", eff=T3, known=T3),
        ],
    )
    assert resolve_binding(db, CIK, "CLASS_A", T2) is None
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is not None


def test_terminated_is_final_reinstate_cannot_revive(db):
    _usable(db, "b1")
    insert_binding_events(
        db,
        [
            _event("e1", "b1", "TERMINATED", eff=T2, known=T2),
            _event("e2", "b1", "REINSTATED", eff=T3, known=T3),
        ],
    )
    assert resolve_binding(db, CIK, "CLASS_A", T1) is not None
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None
    assert resolve_binding(db, CIK, "CLASS_A", "2030-01-01 00:00:00") is None


def test_event_ordering_breaks_identical_timestamp_ties(db):
    """Simultaneous lifecycle events resolve by
    (effective_from, evidence_known_at, event_id): the lexicographically
    later event decides the visible state."""
    _usable(db, "b1")
    # REINSTATED sorts before SUSPENDED -> ends SUSPENDED -> unusable
    insert_binding_events(
        db,
        [
            _event("e-a", "b1", "REINSTATED", eff=T2, known=T2),
            _event("e-b", "b1", "SUSPENDED", eff=T2, known=T2),
        ],
    )
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None
    # Same pair on a second binding, ids swapped -> ends ACTIVE.
    _usable(db, "b2", class_label="CLASS_B", target="TKRB")
    insert_binding_events(
        db,
        [
            _event("f-a", "b2", "SUSPENDED", eff=T2, known=T2),
            _event("f-b", "b2", "REINSTATED", eff=T2, known=T2),
        ],
    )
    assert resolve_binding(db, CIK, "CLASS_B", CLOSE) is not None


def test_event_future_effective_not_yet_active(db):
    _usable(db, "b1")
    insert_binding_events(
        db,
        [_event("e1", "b1", "SUSPENDED", eff=T3, known=T2)],
    )
    # known_at <= cutoff but effective_from in the future -> not active
    assert resolve_binding(db, CIK, "CLASS_A", T2) is not None
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None


# ------------------------------------------- conflicts and tie-break


def test_conflicting_applicable_bindings_resolve_null(db):
    _usable(db, "b1", target="TKRA")
    _usable(db, "b2", target="DIFFERENT", acc=T1)
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None


def test_conflicting_binding_types_resolve_null(db):
    _usable(db, "b1", btype="LISTED_TICKER", target="TKRA")
    _usable(
        db,
        "b2",
        btype="CONVERTIBLE_EQUIVALENT",
        target="TKRA",
        conversion_direction="CLASS_A_PER_LISTED",
        conversion_ratio="0.5",
        conversion_restrictions="board approval",
        economic_rights="1:2 economic parity",
    )
    assert resolve_binding(db, CIK, "CLASS_A", CLOSE) is None


def test_equivalent_rows_tie_break_earliest_accepted(db):
    _usable(db, "b-late", acc=T2)
    _usable(db, "b-early", acc=T1)
    got = resolve_binding(db, CIK, "CLASS_A", CLOSE)
    assert got is not None and got["binding_id"] == "b-early"


def test_equivalent_rows_tie_break_lowest_binding_id(db):
    _usable(db, "b-zzz", acc=T1)
    _usable(db, "b-aaa", acc=T1)
    got = resolve_binding(db, CIK, "CLASS_A", CLOSE)
    assert got is not None and got["binding_id"] == "b-aaa"


def test_resolution_is_deterministic_across_calls(db):
    _usable(db, "b-zzz", acc=T1)
    _usable(db, "b-aaa", acc=T1)
    first = resolve_bindings(db, CIK, CLOSE)
    second = resolve_bindings(db, CIK, CLOSE)
    assert first["CLASS_A"]["binding_id"] == "b-aaa"
    # NaN/NaT cells never compare equal, so compare semantic identity.
    assert {
        k: (v or {}).get("binding_id") for k, v in first.items()
    } == {k: (v or {}).get("binding_id") for k, v in second.items()}
    assert first.keys() == second.keys() == {"CLASS_A"}


def test_unreviewed_claim_does_not_conflict_approved_binding(db):
    """Pending equivalence claims are invisible to valuation — an
    unreviewed NONBINDING row cannot veto an approved binding."""
    _usable(db, "b1", target="TKRA")
    insert_class_bindings(
        db, [_binding("b2", btype="UNLISTED_NONBINDING", target=None)]
    )
    got = resolve_binding(db, CIK, "CLASS_A", CLOSE)
    assert got is not None and got["binding_id"] == "b1"


def test_nonbinding_row_resolves_as_nonbinding(db):
    _usable(
        db, "b1", btype="UNLISTED_NONBINDING", target=None
    )
    got = resolve_binding(db, CIK, "CLASS_A", CLOSE)
    assert got is not None
    assert got["binding_type"] == "UNLISTED_NONBINDING"


# ----------------------------------------------------- supersession


def test_usable_superseder_shadows_predecessor(db):
    _usable(db, "b1", target="OLD", acc=T1)
    _usable(db, "b2", target="NEW", acc=T2, supersedes="b1")
    got = resolve_binding(db, CIK, "CLASS_A", CLOSE)
    assert got is not None and got["binding_id"] == "b2"


def test_unusable_superseder_leaves_predecessor_usable(db):
    """A superseding row that fails the gates does not retire the
    predecessor — the older approved binding still resolves."""
    _usable(db, "b1", target="TKRA", acc=T1)
    insert_class_bindings(
        db, [_binding("b2", target="TKRB", acc=T2, supersedes="b1")]
    )  # pending review -> not usable
    got = resolve_binding(db, CIK, "CLASS_A", CLOSE)
    assert got is not None and got["binding_id"] == "b1"


def test_newest_usable_row_in_chain_wins(db):
    """Chain b1 <- b2(unusable) <- b3(usable): the newest usable row
    resolves; intermediate pending rows do not resurrect b1."""
    _usable(db, "b1", target="TKRA", acc=T1)
    insert_class_bindings(
        db, [_binding("b2", target="TKRB", acc=T2, supersedes="b1")]
    )
    _usable(db, "b3", target="TKRC", acc=T3, supersedes="b2")
    got = resolve_binding(db, CIK, "CLASS_A", CLOSE)
    assert got is not None and got["binding_id"] == "b3"


def test_supersession_cycle_rejected_at_write_time(db):
    """A forward-referencing supersedes edge is allowed while dangling,
    but closing the loop is refused."""
    insert_class_bindings(db, [_binding("b1", supersedes="b2")])
    with pytest.raises(BindingWriteError):
        insert_class_bindings(db, [_binding("b2", supersedes="b1")])


def test_self_supersede_rejected(db):
    with pytest.raises(BindingWriteError):
        insert_class_bindings(db, [_binding("b1", supersedes="b1")])


def test_batch_internal_cycle_rejected(db):
    with pytest.raises(BindingWriteError):
        insert_class_bindings(
            db,
            [
                _binding("b1", supersedes="b2"),
                _binding("b2", supersedes="b1"),
            ],
        )


# ------------------------------------------------ write-time contract


def test_duplicate_binding_id_refused(db):
    insert_class_bindings(db, [_binding("b1")])
    with pytest.raises(BindingWriteError):
        insert_class_bindings(db, [_binding("b1")])


def test_bare_convertible_claim_rejected(db):
    """R1: CONVERTIBLE_EQUIVALENT without documented restrictions +
    economic rights is refused — a bare '1:1' is not admissible."""
    with pytest.raises(BindingWriteError):
        insert_class_bindings(
            db,
            [
                _binding(
                    "b1",
                    btype="CONVERTIBLE_EQUIVALENT",
                    conversion_direction="CLASS_A_PER_LISTED",
                    conversion_ratio="1",
                )
            ],
        )


def test_authorizing_type_requires_target_ticker(db):
    with pytest.raises(BindingWriteError):
        insert_class_bindings(
            db, [_binding("b1", btype="LISTED_TICKER", target=None)]
        )


def test_nonbinding_rejects_target_and_unknown_type_rejected(db):
    with pytest.raises(BindingWriteError):
        insert_class_bindings(
            db,
            [_binding("b1", btype="UNLISTED_NONBINDING", target="TKRA")],
        )
    with pytest.raises(BindingWriteError):
        insert_class_bindings(db, [_binding("b1", btype="GUESSED")])


def test_class_label_must_be_member_class_vocabulary(db):
    with pytest.raises(BindingWriteError):
        insert_class_bindings(db, [_binding("b1", class_label="WARRANT_X")])
    for ok in ("CLASS_B", "COMBINED:B1+B2", "COMMON", "ORDINARY"):
        insert_class_bindings(
            db,
            [_binding(f"ok-{ok}", class_label=ok, supersedes=None)],
        )
    assert db.execute("SELECT COUNT(*) FROM class_bindings").fetchone()[0] == 4


def test_events_reject_unknown_type_and_missing_binding(db):
    _usable(db, "b1")
    with pytest.raises(BindingWriteError):
        insert_binding_events(
            db, [_event("e1", "b1", "PAUSED", eff=T1, known=T1)]
        )
    with pytest.raises(BindingWriteError):
        insert_binding_events(
            db, [_event("e2", "ghost", "SUSPENDED", eff=T1, known=T1)]
        )


def test_reviews_reject_unknown_decision_and_missing_binding(db):
    _usable(db, "b1")
    with pytest.raises(BindingWriteError):
        insert_binding_reviews(db, [_review("r1", "b1", "MAYBE")])
    with pytest.raises(BindingWriteError):
        insert_binding_reviews(db, [_review("r2", "ghost", "APPROVED")])


# -------------------------------------------------------- inventory


def test_latest_class_inventory_is_deterministic_asof(db):
    rows = [
        {
            "inventory_id": "inv-old",
            "cik": CIK,
            "as_of": T1,
            "economic_units": ["CLASS_A"],
            "incorporated_filings": [
                {"accn": "a1", "accepted_at": T1, "sha256": "b" * 64}
            ],
            "latest_filing_accepted_at": T1,
            "provenance": "inventory run 1",
        },
        {
            "inventory_id": "inv-new",
            "cik": CIK,
            "as_of": T3,
            "economic_units": ["CLASS_A", "CLASS_B"],
            "incorporated_filings": [
                {"accn": "a2", "accepted_at": T3, "sha256": "c" * 64}
            ],
            "latest_filing_accepted_at": T3,
            "provenance": "inventory run 2",
        },
        {
            "inventory_id": "inv-future",
            "cik": CIK,
            "as_of": "2027-01-01 00:00:00",
            "economic_units": ["CLASS_A"],
            "incorporated_filings": [],
            "latest_filing_accepted_at": "2027-01-01 00:00:00",
            "provenance": "inventory run 3",
        },
    ]
    insert_class_inventory(db, rows)
    got = latest_class_inventory(db, CIK, CLOSE)
    assert got is not None and got["inventory_id"] == "inv-new"
    assert (
        latest_class_inventory(db, CIK, T2)["inventory_id"] == "inv-old"
    )
    assert latest_class_inventory(db, CIK, T0) is None
