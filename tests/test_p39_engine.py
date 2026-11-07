"""P3.9 engine consumption — property tests (spec v4 R3/R8/R10).

These tests assert PROPERTIES of the certified-registry consumption
overlay (``consumer.apply_registry_market_cap`` /
``consumer.compute_valuation_with_registry`` +
``bindings.issuer_market_cap``): the R10 exact-instant cutoff
(same-day pre/post-close), the R8 inventory completeness/content-PIT
gate, complete-capitalization semantics (partial -> NULL +
MISSING_DENOMINATOR, combined-member decomposition, ADR dedup, Up-C
pairing, conversion direction, same-session pricing, FX fail-closed),
the R9 approval gate (pending/inventory-subject reviews never
authorize), lifecycle irreversibility, and zero regression on
previously-valid rows. All fixtures run on fresh temp DuckDB files —
the production DB is never touched.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.valuation import bindings as reg
from stock_fundamental.valuation.bindings import (
    insert_binding_events,
    insert_binding_reviews,
    insert_class_bindings,
    insert_class_inventory,
)
from stock_fundamental.valuation.consumer import (
    apply_registry_market_cap,
)

CIK = "0000000042"
D = date(2026, 10, 30)  # Friday — XNYS close 20:00Z
CLOSE = "2026-10-30 20:00:00"  # the exact R10 cutoff instant
PRE = "2026-10-29 00:00:00"
POST = "2026-10-30 21:00:00"  # same calendar day, post-close


# ------------------------------------------------------------- fixtures


def _exec(db, sql, params=None):
    db._con.execute(sql, params or []).fetchall()


def _company(db, ticker="AAA", cik=CIK):
    _exec(db,
        "INSERT INTO companies (ticker, cik, company_name, active) "
        "VALUES (?,?,?,TRUE)",
        [ticker, cik, f"{ticker} Inc"],
    )


def _price(db, ticker, d="2026-10-30", close=100.0, ccy="USD",
           source="test", rs="NOT_REQUIRED", cb="RAW"):
    _exec(db,
        "INSERT INTO market_prices (ticker, price_date, close, "
        "price_currency, close_basis, reconstruction_status, "
        "price_status, source, provider_version, retrieved_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        [ticker, d, close, ccy, cb, rs, "OK", source, "v1",
         "2026-10-30 20:00:00"],
    )


def _filing(db, accn, accepted, form="10-Q", cik=CIK):
    _exec(db,
        "INSERT INTO filings (cik, accession_number, form, filing_date, "
        "report_date, acceptance_datetime, primary_document, "
        "is_amendment) VALUES (?,?,?,?,?,?,?,FALSE)",
        [cik, accn, form, "2026-10-28", "2026-09-30", accepted, "doc.htm"],
    )


def _sec_fact(db, accn, member_class, value, member="us-gaap:X",
              instant="2026-10-28", accepted=PRE, ticker="AAA", cik=CIK,
              fid=None, disp="COMMON"):
    db.insert_sec_shares_facts(
        [
            {
                "fact_id": fid or f"f-{accn}-{member}-{member_class}-{value}",
                "ticker": ticker,
                "cik": cik,
                "accession_number": accn,
                "form": "10-Q",
                "filing_date": "2026-10-28",
                "report_date": "2026-09-30",
                "acceptance_datetime": accepted,
                "primary_document": "doc.htm",
                "concept": "dei:EntityCommonStockSharesOutstanding",
                "unit": "shares",
                "value": value,
                "instant_date": instant,
                "start_date": None,
                "end_date": None,
                "member": member,
                "member_class": member_class,
                "member_disposition": disp,
                "eligible": True,
                "batch_id": "test-batch",
                "acquired_at": "2026-11-01 00:00:00",
                "pit_eligible": True,
                "cutoff_date": "2026-10-30",
            }
        ]
    )
    # insert_sec_shares_facts leaves its INSERT result pending on the
    # shared connection — drain so subsequent statements can run.
    db._con.fetchall()


def _binding(bid, class_label, btype="LISTED_TICKER", target="AAA",
             eff=PRE, acc=PRE, cik=CIK, **kw):
    row = {
        "binding_id": bid,
        "cik": cik,
        "class_label": class_label,
        "binding_type": btype,
        "target_ticker": target,
        "evidence_accn": "0000000042-26-000001",
        "evidence_sha256": "a" * 64,
        "effective_from": eff,
        "evidence_accepted_at": acc,
        "source": "test",
        "created_at": PRE,
    }
    row.update(kw)
    return row


def _review(rid, bid, decision="APPROVED", at=PRE, subject_type="BINDING"):
    return {
        "review_id": rid,
        "subject_type": subject_type,
        "binding_id": bid,
        "reviewer": "cert",
        "evidence_inspected": [{"accn": "a"}],
        "decision": decision,
        "rationale": "r",
        "review_at": at,
        "created_at": at,
    }


def _conv_terms(direction="CLASS_B->CLASS_A", ratio=2,
                restrictions="holder conversion right", rights="equal economics"):
    return {
        "conversion_direction": direction,
        "conversion_ratio": ratio,
        "conversion_restrictions": restrictions,
        "economic_rights": rights,
    }


def _frame(**over):
    """Minimal valuation frame: one evaluated row, NULL market_cap."""
    rec = {
        "ticker": "AAA",
        "valuation_evaluated": True,
        "price_status": "OK",
        "price_asof_date": D,
        "price_currency": "USD",
        "valuation_currency": "USD",
        "raw_close_asof": 100.0,
        "market_cap": None,
        "market_cap_currency": None,
        "market_cap_components": None,
        "cash_asof": 10.0,
        "total_debt_asof": 30.0,
        "revenue_ttm": 1000.0,
        "net_income_ttm": 500.0,
        "ebitda_ttm": 700.0,
        "fcf_ttm": 400.0,
        "diluted_eps_ttm_current": 5.0,
        "diluted_eps_ttm_prior": 4.0,
        "eps_growth_ttm_pct": 25.0,
        "enterprise_value": None,
        "pe_ttm": None,
        "ev_ebitda": None,
        "ev_sales": None,
        "p_fcf": None,
        "fcf_yield": None,
        "peg": None,
        "valuation_missing_reasons": json.dumps(
            {"market_cap": "MISSING_DENOMINATOR",
             "enterprise_value": "MISSING_DENOMINATOR",
             "pe_ttm": "MISSING_DENOMINATOR",
             "ev_ebitda": "MISSING_DENOMINATOR",
             "ev_sales": "MISSING_DENOMINATOR",
             "p_fcf": "MISSING_DENOMINATOR",
             "fcf_yield": "MISSING_DENOMINATOR",
             "peg": "MISSING_DENOMINATOR"}
        ),
    }
    rec.update(over)
    return pd.DataFrame([rec])


@pytest.fixture
def db(tmp_path: Path):
    m = DuckDBManager(tmp_path / "p39e.duckdb")
    yield m
    m.close()


def _overlay(db, frame=None):
    return apply_registry_market_cap(
        db, frame if frame is not None else _frame(), D, "test"
    )


def _two_class_setup(db, b_shares=50.0, a_shares=100.0):
    """Issuer AAA: CLASS_A (listed) + CLASS_B (2:1 convertible into A).
    Units and counts live in accn-1 (accepted pre-close)."""
    _company(db)
    _price(db, "AAA", close=100.0)
    _filing(db, "accn-1", PRE)
    _sec_fact(db, "accn-1", "CLASS_A", a_shares, member="us-gaap:ClassAMember")
    _sec_fact(db, "accn-1", "CLASS_B", b_shares, member="us-gaap:ClassBMember",
              fid="f-b1")
    insert_class_bindings(
        db,
        [
            _binding("bA", "CLASS_A"),
            _binding(
                "bB", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "AAA",
                **_conv_terms(),
            ),
        ],
    )
    insert_binding_reviews(
        db, [_review("rA", "bA"), _review("rB", "bB")]
    )


# ---------------------------------------------------------------- tests


def test_complete_capitalization_computes_with_provenance(db):
    _two_class_setup(db)
    out = _overlay(db)
    r = out.iloc[0]
    # (100 A shares + 50 B shares x2 equivalent) * $100 = 20_000
    assert r["market_cap"] == pytest.approx(20000.0)
    assert r["market_cap_currency"] == "USD"
    comps = json.loads(r["market_cap_components"])
    assert {c["unit"] for c in comps} == {"CLASS_A", "CLASS_B"}
    b_leg = next(c for c in comps if c["unit"] == "CLASS_B")
    assert b_leg["binding_id"] == "bB"
    assert b_leg["binding_review"]["review_id"] == "rB"
    assert b_leg["binding_review"]["decision"] == "APPROVED"
    assert b_leg["equivalent_shares"] == pytest.approx(100.0)
    assert b_leg["conversion_direction"] == "CLASS_B->CLASS_A"
    assert all(c["inventory_id"].startswith("DYN-") for c in comps)
    assert all(c["fact_accn"] == "accn-1" for c in comps)
    # derived tail: ev = 20000 + 30 - 10; pe = 20000/500; etc.
    assert r["enterprise_value"] == pytest.approx(20020.0)
    assert r["pe_ttm"] == pytest.approx(40.0)
    assert r["ev_ebitda"] == pytest.approx(20020.0 / 700.0)
    assert r["ev_sales"] == pytest.approx(20.02)
    assert r["p_fcf"] == pytest.approx(50.0)
    assert r["fcf_yield"] == pytest.approx(0.02)
    assert r["peg"] == pytest.approx(1.6)
    assert json.loads(r["valuation_missing_reasons"]) == {}


def test_same_day_post_close_disclosure_never_authorizes(db):
    # identical evidence but accepted AFTER the session close instant
    _two_class_setup(db)
    _exec(db, "DELETE FROM binding_reviews")
    _exec(db, "DELETE FROM class_bindings")
    insert_class_bindings(
        db,
        [
            _binding("bA", "CLASS_A", acc=POST),
            _binding("bB", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "AAA",
                     acc=POST, **_conv_terms()),
        ],
    )
    insert_binding_reviews(db, [_review("rA", "bA"), _review("rB", "bB")])
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])

    # and the inverse: pre-close acceptance authorizes
    _exec(db, "DELETE FROM binding_reviews")
    _exec(db, "DELETE FROM class_bindings")
    insert_class_bindings(
        db,
        [
            _binding("bA2", "CLASS_A", acc="2026-10-30 19:00:00"),
            _binding("bB2", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "AAA",
                     acc="2026-10-30 19:00:00", **_conv_terms()),
        ],
    )
    insert_binding_reviews(
        db, [_review("rA2", "bA2"), _review("rB2", "bB2")]
    )
    out = _overlay(db)
    assert out.iloc[0]["market_cap"] == pytest.approx(20000.0)


def test_post_close_cutoff_vs_later_instant_direct(db):
    """issuer_market_cap directly: post-close evidence invisible at the
    close instant, usable at a later instant — same calendar day."""
    _two_class_setup(db)
    _exec(db, "DELETE FROM binding_reviews")
    _exec(db, "DELETE FROM class_bindings")
    insert_class_bindings(
        db, [_binding("bA", "CLASS_A", acc=POST),
             _binding("bB", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "AAA",
                      acc=POST, **_conv_terms())]
    )
    insert_binding_reviews(
        db,
        [_review("rA", "bA", at="2026-10-30 21:30:00"),
         _review("rB", "bB", at="2026-10-30 21:30:00")],
    )
    price = lambda t: {  # noqa: E731
        "close": 100.0, "price_date": D, "price_currency": "USD"
    }
    early = reg.issuer_market_cap(
        db, CIK, cutoff="2026-10-30 20:00:00", price_asof=D,
        valuation_currency="USD", price_row=price,
    )
    assert early["market_cap"] is None
    later = reg.issuer_market_cap(
        db, CIK, cutoff="2026-10-30 22:00:00", price_asof=D,
        valuation_currency="USD", price_row=price,
    )
    assert later["market_cap"] == pytest.approx(20000.0)


def test_partial_capitalization_fails_closed(db):
    """A usable NONBINDING unit can never produce a leg — partial
    capitalization stays NULL + MISSING_DENOMINATOR (C-A2/R3(e))."""
    _two_class_setup(db)
    _exec(db, "DELETE FROM binding_reviews")
    _exec(db, "DELETE FROM class_bindings")
    insert_class_bindings(
        db,
        [
            _binding("bA", "CLASS_A"),
            _binding("bB", "CLASS_B", "UNLISTED_NONBINDING",
                     target=None),
        ],
    )
    insert_binding_reviews(
        db, [_review("rA", "bA"), _review("rB", "bB")]
    )
    out = _overlay(db)
    r = out.iloc[0]
    assert pd.isna(r["market_cap"])
    assert json.loads(r["valuation_missing_reasons"])["market_cap"] == (
        "MISSING_DENOMINATOR"
    )


def test_pending_review_binding_invisible(db):
    _two_class_setup(db)
    _exec(db, "DELETE FROM binding_reviews WHERE binding_id = 'bB'")
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_inventory_subject_review_authorizes_nothing(db):
    """C-A4: an APPROVED review on subject_type=INVENTORY must not
    validate a binding."""
    _two_class_setup(db)
    _exec(db, "DELETE FROM binding_reviews WHERE binding_id = 'bB'")
    insert_binding_reviews(
        db, [_review("rX", "bB", subject_type="INVENTORY")]
    )
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_terminated_binding_unusable_and_final(db):
    _two_class_setup(db)
    insert_binding_events(
        db,
        [
            {
                "event_id": "e1", "binding_id": "bB",
                "event_type": "TERMINATED",
                "effective_from": "2026-10-01 00:00:00",
                "evidence_known_at": "2026-10-01 00:00:00",
                "provenance": "x",
            },
            {
                "event_id": "e2", "binding_id": "bB",
                "event_type": "REINSTATED",
                "effective_from": "2026-10-02 00:00:00",
                "evidence_known_at": "2026-10-02 00:00:00",
                "provenance": "x",
            },
        ],
    )
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_combined_member_decomposed_no_double_count(db):
    _two_class_setup(db)
    # combined member carries an aggregate count — it must NOT add a leg
    _sec_fact(db, "accn-1", "COMBINED:A+B", 9999.0,
              member="us-gaap:AandBMember", fid="f-comb")
    out = _overlay(db)
    r = out.iloc[0]
    assert r["market_cap"] == pytest.approx(20000.0)  # not +9999*price
    comps = json.loads(r["market_cap_components"])
    assert all(
        "COMBINED:A+B" in c.get("excluded_units", []) for c in comps
    )


def test_combined_member_undecomposable_invalidates(db):
    _company(db)
    _price(db, "AAA")
    _filing(db, "accn-1", PRE)
    _sec_fact(db, "accn-1", "CLASS_A", 100.0, member="us-gaap:ClassAMember")
    _sec_fact(db, "accn-1", "COMBINED:B+C", 50.0,
              member="us-gaap:BandCMember", fid="f-comb")
    insert_class_bindings(db, [_binding("bA", "CLASS_A")])
    insert_binding_reviews(db, [_review("rA", "bA")])
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_conflated_member_invalidates(db):
    """HRL/MKC-style conflation: one member_class fed by two distinct
    XBRL member qnames -> ambiguous enumeration -> NULL."""
    _company(db)
    _price(db, "AAA")
    _filing(db, "accn-1", PRE)
    _sec_fact(db, "accn-1", "COMMON", 100.0, member="us-gaap:CommonStockMember")
    _sec_fact(db, "accn-1", "COMMON", 90.0,
              member="us-gaap:NonvotingCommonStockMember", fid="f-c2")
    insert_class_bindings(db, [_binding("bC", "COMMON")])
    insert_binding_reviews(db, [_review("rC", "bC")])
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_adr_underlying_dedup(db):
    _company(db)
    _price(db, "AAA")
    _price(db, "ADR1", close=20.0)
    _filing(db, "accn-1", PRE)
    _sec_fact(db, "accn-1", "ORDINARY", 100.0, member="ifrs-full:OrdinarySharesMember")
    _sec_fact(db, "accn-1", "CLASS_A", 50.0, member="x:AdsMember", fid="f-adr")
    insert_class_bindings(
        db,
        [
            _binding("bO", "ORDINARY"),
            _binding("bR", "CLASS_A", "ADR_RATIO", "ADR1",
                     conversion_direction="ORDINARY->ADR",
                     conversion_ratio=2,
                     conversion_restrictions="2 ordinary per ADS",
                     economic_rights="equivalent"),
        ],
    )
    insert_binding_reviews(db, [_review("rO", "bO"), _review("rR", "bR")])
    out = _overlay(db)
    r = out.iloc[0]
    # ORDINARY leg only: 100 * $100; ADR unit deduped, no double count
    assert r["market_cap"] == pytest.approx(10000.0)
    comps = json.loads(r["market_cap_components"])
    assert len(comps) == 1
    assert comps[0]["unit"] == "ORDINARY"
    assert "CLASS_A" in comps[0].get("excluded_units", [])


def test_upc_pairing_documented_vs_unverifiable(db):
    # documented pairing -> as-exchanged valuation
    _two_class_setup(db)
    _exec(db, "DELETE FROM binding_reviews")
    _exec(db, "DELETE FROM class_bindings")
    insert_class_bindings(
        db,
        [
            _binding("bA", "CLASS_A"),
            _binding("bB", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "AAA",
                     **_conv_terms(
                         restrictions="Up-C: B share + OpCo unit exchanges "
                         "for Class A one-for-one",
                         rights="B paired with OpCo Units")),
        ],
    )
    insert_binding_reviews(db, [_review("rA", "bA"), _review("rB", "bB")])
    out = _overlay(db)
    r = out.iloc[0]
    assert r["market_cap"] == pytest.approx(20000.0)
    comps = json.loads(r["market_cap_components"])
    assert comps[1]["upc_pairing"] == "documented"

    # Up-C hint but no documented pairing -> NULL
    _exec(db, "DELETE FROM binding_reviews")
    _exec(db, "DELETE FROM class_bindings")
    insert_class_bindings(
        db,
        [
            _binding("bA2", "CLASS_A"),
            _binding("bB2", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "AAA",
                     **_conv_terms(
                         restrictions="Up-C structure",
                         rights="voting")),
        ],
    )
    insert_binding_reviews(db, [_review("rA2", "bA2"), _review("rB2", "bB2")])
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_unpriced_bound_leg_fails_closed(db):
    """C-A3: a leg resolving to an unpriced target yields NULL — the
    issuer ticker's own price is never substituted."""
    _two_class_setup(db)
    _exec(db, "DELETE FROM binding_reviews")
    _exec(db, "DELETE FROM class_bindings")
    insert_class_bindings(
        db,
        [
            _binding("bA", "CLASS_A"),
            _binding("bB", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "ZZZ",
                     **_conv_terms()),
        ],
    )
    insert_binding_reviews(db, [_review("rA", "bA"), _review("rB", "bB")])
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_same_session_pricing_required(db):
    _two_class_setup(db)
    _exec(db, "DELETE FROM binding_reviews")
    _exec(db, "DELETE FROM class_bindings")
    _price(db, "BBB", d="2026-10-29", close=50.0)  # prior session only
    insert_class_bindings(
        db,
        [
            _binding("bA", "CLASS_A"),
            _binding("bB", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "BBB",
                     **_conv_terms()),
        ],
    )
    insert_binding_reviews(db, [_review("rA", "bA"), _review("rB", "bB")])
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_foreign_leg_currency_fails_closed_no_fx(db):
    _two_class_setup(db)
    _exec(db, "DELETE FROM binding_reviews")
    _exec(db, "DELETE FROM class_bindings")
    _price(db, "BBB", close=50.0, ccy="EUR")
    insert_class_bindings(
        db,
        [
            _binding("bA", "CLASS_A"),
            _binding("bB", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "BBB",
                     **_conv_terms()),
        ],
    )
    insert_binding_reviews(db, [_review("rA", "bA"), _review("rB", "bB")])
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_stale_persisted_inventory_null(db):
    _two_class_setup(db)
    # a persisted inventory that fails to incorporate accn-1
    insert_class_inventory(
        db,
        [
            {
                "inventory_id": "inv-1",
                "cik": CIK,
                "as_of": CLOSE,
                "economic_units": [
                    {"unit": "CLASS_A", "kind": "class",
                     "letters": ["A"], "members": ["us-gaap:ClassAMember"],
                     "filings": [], "status": "enumerated"},
                    {"unit": "CLASS_B", "kind": "class",
                     "letters": ["B"], "members": ["us-gaap:ClassBMember"],
                     "filings": [], "status": "enumerated"},
                ],
                "incorporated_filings": [],  # stale: accn-1 missing
                "latest_filing_accepted_at": PRE,
                "provenance": "test",
            }
        ],
    )
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_valid_persisted_inventory_used(db):
    _two_class_setup(db)
    inv = reg.build_class_inventory(db, CIK, CLOSE)
    assert inv["valid"]
    insert_class_inventory(
        db,
        [
            {
                "inventory_id": "inv-ok",
                "cik": CIK,
                "as_of": CLOSE,
                "economic_units": inv["economic_units"],
                "incorporated_filings": inv["incorporated_filings"],
                "latest_filing_accepted_at": inv["latest_filing_accepted_at"],
                "provenance": "test-persisted",
            }
        ],
    )
    out = _overlay(db)
    r = out.iloc[0]
    assert r["market_cap"] == pytest.approx(20000.0)
    comps = json.loads(r["market_cap_components"])
    assert all(c["inventory_id"] == "inv-ok" for c in comps)


def test_zero_regression_prefilled_cap_byte_identical(db):
    _two_class_setup(db)
    frame = _frame(
        market_cap=12345.0,
        market_cap_currency="USD",
        enterprise_value=12355.0,
        valuation_missing_reasons=json.dumps({"peg": "MISSING_DENOMINATOR"}),
    )
    before = frame.copy(deep=True)
    out = apply_registry_market_cap(db, frame, D, "test")
    pd.testing.assert_frame_equal(before, out)


def test_conversion_ratio_documented_direction(db):
    """Ratio applies in the documented direction — a target->class
    direction divides rather than multiplying."""
    _two_class_setup(db)
    _exec(db, "DELETE FROM binding_reviews")
    _exec(db, "DELETE FROM class_bindings")
    insert_class_bindings(
        db,
        [
            _binding("bA", "CLASS_A"),
            _binding(
                "bB", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "AAA",
                **_conv_terms(direction="CLASS_A->CLASS_B", ratio=4),
            ),
        ],
    )
    insert_binding_reviews(db, [_review("rA", "bA"), _review("rB", "bB")])
    out = _overlay(db)
    # A->B ratio 4 means 4 B per A -> B leg = 50/4 = 12.5 A-equivalents
    assert out.iloc[0]["market_cap"] == pytest.approx((100 + 12.5) * 100)


def test_missing_share_count_fails_closed(db):
    _company(db)
    _price(db, "AAA")
    _filing(db, "accn-1", PRE)
    _sec_fact(db, "accn-1", "CLASS_A", 100.0, member="us-gaap:ClassAMember")
    _sec_fact(db, "accn-1", "CLASS_B", 50.0, member="us-gaap:ClassBMember",
              fid="f-b1")
    # binding for B points at a class with a disclosed unit but the
    # fact instant postdates the session -> no usable count
    _exec(
        db,
        "UPDATE sec_shares_facts SET instant_date = '2026-10-31' "
        "WHERE member_class = 'CLASS_B'", [],
    )
    insert_class_bindings(
        db,
        [
            _binding("bA", "CLASS_A"),
            _binding("bB", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "AAA",
                     **_conv_terms()),
        ],
    )
    insert_binding_reviews(db, [_review("rA", "bA"), _review("rB", "bB")])
    out = _overlay(db)
    assert pd.isna(out.iloc[0]["market_cap"])


def test_post_close_filing_not_incorporated(db):
    """A class-affecting filing accepted after the cutoff is invisible:
    the unit it alone discloses cannot enter the inventory."""
    _company(db)
    _price(db, "AAA")
    _filing(db, "accn-1", PRE)
    _filing(db, "accn-2", POST)
    _sec_fact(db, "accn-1", "CLASS_A", 100.0, member="us-gaap:ClassAMember")
    _sec_fact(db, "accn-2", "CLASS_B", 50.0, member="us-gaap:ClassBMember",
              fid="f-b1", accepted=POST)
    insert_class_bindings(
        db,
        [
            _binding("bA", "CLASS_A"),
            _binding("bB", "CLASS_B", "CONVERTIBLE_EQUIVALENT", "AAA",
                     **_conv_terms()),
        ],
    )
    insert_binding_reviews(db, [_review("rA", "bA"), _review("rB", "bB")])
    out = _overlay(db)
    r = out.iloc[0]
    # only the A leg counts — B was disclosed post-close
    assert r["market_cap"] == pytest.approx(10000.0)
    comps = json.loads(r["market_cap_components"])
    assert len(comps) == 1 and comps[0]["unit"] == "CLASS_A"
