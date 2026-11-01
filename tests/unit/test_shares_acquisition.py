"""P38-I2 unit tests: filing-level iXBRL shares acquisition.

Covers the member->class decode, non-common exclusion (FOX/SHOP
defect class), conversion-member handling, PIT gating, ladder
selection, extraction on a synthetic iXBRL fixture, idempotent
re-runs, and the end-to-end acquire_issuer path with a fake client
(no network).
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import acquire_p38_shares as drv  # noqa: E402

from stock_fundamental.sec.filing_shares import (
    DISPOSITION_AGGREGATE,
    DISPOSITION_COMMON,
    DISPOSITION_CONVERSION,
    DISPOSITION_NON_COMMON,
    DISPOSITION_UNKNOWN,
    acquire_issuer,
    candidate_filings,
    decode_member,
    extract_share_facts,
    fact_id_for,
    is_class_axis,
)
from stock_fundamental.storage.duckdb import DuckDBManager

CUT_OFF = "2026-10-30"
BATCH = "test-batch-1"
NOW = "2026-10-31T12:00:00+00:00"

# --------------------------------------------------------- member decode


@pytest.mark.parametrize(
    "member, class_id",
    [
        ("us-gaap:CommonClassAMember", "CLASS_A"),
        ("us-gaap:CommonClassBMember", "CLASS_B"),
        ("us-gaap:CommonClassCMember", "CLASS_C"),
        ("v:CommonClassB1Member", "CLASS_B1"),
        ("v:CommonClassB2Member", "CLASS_B2"),
        ("v:CommonClassB3Member", "CLASS_B3"),
        ("nu:ClassAMember", "CLASS_A"),
        ("nu:ClassBMember", "CLASS_B"),
        ("jd:ClassAOrdinarySharesMember", "CLASS_A"),
        ("grab:ClassBOrdinarySharesMember", "CLASS_B"),
        ("ymm:ClassAOrdinarySharesMember", "CLASS_A"),
        ("ifrs-full:OrdinarySharesMember", "ORDINARY"),
        ("us-gaap:CommonStockMember", "COMMON"),
    ],
)
def test_decode_common_members(member, class_id):
    d = decode_member(member)
    assert d["disposition"] == DISPOSITION_COMMON
    assert d["class_id"] == class_id


@pytest.mark.parametrize(
    "member, expected",
    [
        ("v:CommonClassB1AndB2Member", "COMBINED:B1+B2"),
        ("v:CommonClassB1B2AndB3Member", "COMBINED:B1+B2+B3"),
    ],
)
def test_decode_combined_members(member, expected):
    d = decode_member(member)
    assert d["disposition"] == DISPOSITION_COMMON
    assert d["class_id"] == expected
    assert d["reason"] == "combined_class_member"


@pytest.mark.parametrize(
    "member",
    [
        "ifrs-full:WarrantsMember",
        "ifrs-full:PreferenceSharesMember",
        "shop:FounderShareMember",
        "us-gaap:PreferredStockMember",
        "us-gaap:StockRepurchaseProgramMember",
        "x:SponsorSharesMember",
        "x:ConvertiblePreferredMember",
        "x:ShareBasedAwardMember",
    ],
)
def test_decode_non_common_members_excluded(member):
    d = decode_member(member)
    assert d["disposition"] == DISPOSITION_NON_COMMON
    assert d["class_id"] is None
    assert d["reason"] == "non_common_member"


def test_decode_conversion_member_is_evidence_not_count():
    d = decode_member("brka:EquivalentClassAMember")
    assert d["disposition"] == DISPOSITION_CONVERSION
    assert d["class_id"] is None
    assert d["reason"] == "conversion_equivalence_member"


def test_decode_unknown_member_fails_closed():
    d = decode_member("x:SubsequentEventMember")
    assert d["disposition"] == DISPOSITION_UNKNOWN
    assert d["reason"] == "unrecognized_member"


@pytest.mark.parametrize(
    "axis, expected",
    [
        ("us-gaap:StatementClassOfStockAxis", True),
        ("ifrs-full:ClassesOfShareCapitalAxis", True),
        ("x:ShareClassAxis", True),
        ("srt:ConsolidatedEntitiesAxis", False),
        ("us-gaap:StatementEquityComponentsAxis", False),
        ("us-gaap:StatementBusinessSegmentsAxis", False),
    ],
)
def test_class_axis_detection(axis, expected):
    assert is_class_axis(axis) is expected


# ------------------------------------------------------ iXBRL extraction

FIXTURE = """<?xml version="1.0"?>
<html xmlns="http://www.w3.org/1999/xhtml"
      xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
      xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
      xmlns:dei="http://xbrl.sec.gov/dei/2024"
      xmlns:us-gaap="http://fasb.org/us-gaap/2024"
      xmlns:ifrs-full="http://xbrl.ifrs.org/taxonomy/2024-03-27/ifrs-full"
      xmlns:srt="http://fasb.org/srt/2024"
      xmlns:ixt="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12"
      xmlns:shop="http://example.com/shop">
 <head>
  <ix:resources>
   <xbrli:context id="cA">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier>
     <xbrli:segment><xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">us-gaap:CommonClassAMember</xbrldi:explicitMember></xbrli:segment>
    </xbrli:entity>
    <xbrli:period><xbrli:instant>2026-10-16</xbrli:instant></xbrli:period>
   </xbrli:context>
   <xbrli:context id="cB">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier>
     <xbrli:segment><xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">us-gaap:CommonClassBMember</xbrldi:explicitMember></xbrli:segment>
    </xbrli:entity>
    <xbrli:period><xbrli:instant>2026-10-16</xbrli:instant></xbrli:period>
   </xbrli:context>
   <xbrli:context id="cW">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier>
     <xbrli:segment><xbrldi:explicitMember dimension="ifrs-full:ClassesOfShareCapitalAxis">ifrs-full:WarrantsMember</xbrldi:explicitMember></xbrli:segment>
    </xbrli:entity>
    <xbrli:period><xbrli:instant>2026-10-16</xbrli:instant></xbrli:period>
   </xbrli:context>
   <xbrli:context id="cConv">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier>
     <xbrli:segment><xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">brka:EquivalentClassAMember</xbrldi:explicitMember></xbrli:segment>
    </xbrli:entity>
    <xbrli:period><xbrli:instant>2026-10-16</xbrli:instant></xbrli:period>
   </xbrli:context>
   <xbrli:context id="cAgg">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2026-10-16</xbrli:instant></xbrli:period>
   </xbrli:context>
   <xbrli:context id="cExtra">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier>
     <xbrli:segment>
      <xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">jd:ClassAOrdinarySharesMember</xbrldi:explicitMember>
      <xbrldi:explicitMember dimension="srt:ConsolidatedEntitiesAxis">srt:ParentCompanyMember</xbrldi:explicitMember>
     </xbrli:segment>
    </xbrli:entity>
    <xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period>
   </xbrli:context>
   <xbrli:context id="cSub">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier>
     <xbrli:segment><xbrldi:explicitMember dimension="srt:ConsolidatedEntitiesAxis">x:SubsidiaryFooMember</xbrldi:explicitMember></xbrli:segment>
    </xbrli:entity>
    <xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period>
   </xbrli:context>
   <xbrli:context id="cDur">
    <xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000000001</xbrli:identifier>
     <xbrli:segment><xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">us-gaap:CommonClassAMember</xbrldi:explicitMember></xbrli:segment>
    </xbrli:entity>
    <xbrli:period><xbrli:startDate>2026-01-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period>
   </xbrli:context>
   <xbrli:unit id="shares"><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unit>
   <xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
  </ix:resources>
 </head>
 <body>
  <ix:nonFraction name="dei:EntityCommonStockSharesOutstanding" contextRef="cA" unitRef="shares" decimals="INF" format="ixt:num-dot-decimal" scale="0">2,214,472,367</ix:nonFraction>
  <ix:nonFraction name="dei:EntityCommonStockSharesOutstanding" contextRef="cB" unitRef="shares" decimals="INF" format="ixt:num-dot-decimal" scale="0">341,768,886</ix:nonFraction>
  <ix:nonFraction name="dei:EntityCommonStockSharesOutstanding" contextRef="cW" unitRef="shares" decimals="INF" format="ixt:num-dot-decimal" scale="0">25,999,981</ix:nonFraction>
  <ix:nonFraction name="us-gaap:CommonStockSharesOutstanding" contextRef="cConv" unitRef="shares" decimals="INF" format="ixt:num-dot-decimal" scale="0">1,431,693</ix:nonFraction>
  <ix:nonFraction name="us-gaap:CommonStockSharesOutstanding" contextRef="cAgg" unitRef="shares" decimals="INF" format="ixt:num-dot-decimal" scale="6">1.5</ix:nonFraction>
  <ix:nonFraction name="us-gaap:CommonStockSharesOutstanding" contextRef="cExtra" unitRef="shares" decimals="INF" format="ixt:num-dot-decimal" scale="0">2,426,357,703</ix:nonFraction>
  <ix:nonFraction name="us-gaap:CommonStockSharesOutstanding" contextRef="cSub" unitRef="shares" decimals="INF" format="ixt:num-dot-decimal" scale="0">777</ix:nonFraction>
  <ix:nonFraction name="us-gaap:CommonStockSharesOutstanding" contextRef="cDur" unitRef="shares" decimals="INF" format="ixt:num-dot-decimal" scale="0">999</ix:nonFraction>
  <ix:nonFraction name="us-gaap:CommonStockSharesOutstanding" contextRef="cA" unitRef="usd" decimals="INF" format="ixt:num-dot-decimal" scale="0">888</ix:nonFraction>
  <ix:nonFraction name="dei:EntityPublicFloat" contextRef="cA" unitRef="usd" decimals="INF" format="ixt:num-dot-decimal" scale="0">5</ix:nonFraction>
 </body>
</html>
"""


def _extract(**kw):
    args = dict(
        ticker="META",
        cik="0000000001",
        accession_number="0000000000-26-000001",
        form="10-Q",
        filing_date="2026-10-22",
        report_date="2026-09-30",
        acceptance_datetime="2026-10-22T00:00:08.000Z",
        primary_document="meta-20260930.htm",
        source_url="https://www.sec.gov/Archives/edgar/data/1/x/meta-20260930.htm",
        source_sha256="abc123",
        acquired_at=NOW,
        batch_id=BATCH,
        cutoff_date=CUT_OFF,
    )
    args.update(kw)
    return extract_share_facts(FIXTURE.encode("utf-8"), **args)


def test_extract_all_target_facts_only():
    rows = _extract()
    # 9 target-concept facts (ECS+CSSO); EntityPublicFloat not matched
    assert len(rows) == 9
    assert {r["concept"] for r in rows} == {
        "dei:EntityCommonStockSharesOutstanding",
        "us-gaap:CommonStockSharesOutstanding",
    }


def test_extract_eligible_common_class_facts():
    rows = _extract()
    elig = [r for r in rows if r["eligible"]]
    by_member = {r["member"]: r for r in elig if r["member"]}
    assert by_member["us-gaap:CommonClassAMember"]["value"] == 2214472367.0
    assert by_member["us-gaap:CommonClassAMember"]["member_class"] == "CLASS_A"
    assert by_member["us-gaap:CommonClassAMember"]["instant_date"] == "2026-10-16"
    assert by_member["us-gaap:CommonClassBMember"]["value"] == 341768886.0
    assert by_member["us-gaap:CommonClassBMember"]["member_class"] == "CLASS_B"


def test_extract_scale_applied():
    rows = _extract()
    agg = [r for r in rows if r["context_ref"] == "cAgg" and r["unit"] == "shares"]
    assert len(agg) == 1
    assert agg[0]["value"] == 1500000.0  # 1.5 * 10^6
    assert agg[0]["scale"] == 6


def test_warrant_member_excluded():
    rows = _extract()
    w = [r for r in rows if r["member"] == "ifrs-full:WarrantsMember"]
    assert len(w) == 1
    assert w[0]["eligible"] is False
    assert w[0]["exclusion_reason"] == "non_common_member"
    assert w[0]["member_disposition"] == DISPOSITION_NON_COMMON


def test_conversion_member_excluded():
    rows = _extract()
    c = [r for r in rows if r["member"] == "brka:EquivalentClassAMember"]
    assert len(c) == 1
    assert c[0]["eligible"] is False
    assert c[0]["exclusion_reason"] == "conversion_equivalence_member"
    assert c[0]["member_disposition"] == DISPOSITION_CONVERSION


def test_dimensionless_aggregate_eligible():
    rows = _extract()
    agg = [r for r in rows if r["context_ref"] == "cAgg"]
    assert len(agg) == 1
    assert agg[0]["eligible"] is True
    assert agg[0]["member_disposition"] == DISPOSITION_AGGREGATE


def test_extra_dim_member_level_filtering_not_row_drop():
    """JD-style: class-axis member + srt consolidated-entity parent dim
    stays eligible — member-level filtering, not row-drop."""
    rows = _extract()
    x = [r for r in rows if r["context_ref"] == "cExtra"]
    assert len(x) == 1
    r = x[0]
    assert r["eligible"] is True
    assert r["member"] == "jd:ClassAOrdinarySharesMember"
    assert r["member_class"] == "CLASS_A"
    extra = json.loads(r["extra_dims"])
    assert extra == [
        {"axis": "srt:ConsolidatedEntitiesAxis", "member": "srt:ParentCompanyMember"}
    ]


def test_subsidiary_scope_excluded():
    rows = _extract()
    s = [r for r in rows if r["context_ref"] == "cSub"]
    assert len(s) == 1
    assert s[0]["eligible"] is False
    assert s[0]["exclusion_reason"] == "non_aggregate_dims"


def test_duration_fact_excluded():
    rows = _extract()
    d = [r for r in rows if r["context_ref"] == "cDur"]
    assert len(d) == 1
    assert d[0]["eligible"] is False
    assert d[0]["exclusion_reason"] == "duration_fact"
    assert d[0]["start_date"] == "2026-01-01"
    assert d[0]["end_date"] == "2026-09-30"


def test_non_shares_unit_excluded():
    rows = _extract()
    u = [r for r in rows if r["unit"] != "shares"]
    assert len(u) == 1
    assert u[0]["eligible"] is False
    assert u[0]["exclusion_reason"] == "non_shares_unit"


def test_pit_gating_post_cutoff_filing():
    rows = _extract(filing_date="2026-10-31")
    assert all(r["eligible"] is False for r in rows)
    assert all(r["pit_eligible"] is False for r in rows)
    eligible_otherwise = [r for r in rows if r["exclusion_reason"] == "post_cutoff_filing"]
    assert len(eligible_otherwise) >= 3  # class A + B + aggregate + jd-class


def test_fact_id_deterministic_and_content_derived():
    r1 = _extract()
    r2 = _extract()
    assert [r["fact_id"] for r in r1] == [r["fact_id"] for r in r2]
    # ticker participates in identity
    r3 = _extract(ticker="META2")
    assert all(a["fact_id"] != b["fact_id"] for a, b in zip(r1, r3))


# ------------------------------------------------------ ladder selection


def _subs(filings):
    """Build a submissions payload from (form, filingDate, accn, doc)."""
    return {
        "cik": 1,
        "filings": {
            "recent": {
                "accessionNumber": [f[2] for f in filings],
                "filingDate": [f[1] for f in filings],
                "reportDate": [f[1] for f in filings],
                "acceptanceDateTime": [f[1] + "T00:00:00.000Z" for f in filings],
                "form": [f[0] for f in filings],
                "primaryDocument": [f[3] for f in filings],
            }
        },
    }


def test_candidate_ladder_periodic_first_then_8k_then_s1():
    subs = _subs(
        [
            ("S-1", "2025-01-10", "0001-25-1", "s1.htm"),
            ("10-K", "2026-01-29", "0001-26-1", "k.htm"),
            ("8-K", "2026-03-01", "0001-26-2", "8k.htm"),
            ("10-Q", "2026-10-22", "0001-26-3", "q.htm"),
            ("10-Q", "2026-11-15", "0001-26-4", "q2.htm"),  # post-cutoff
        ]
    )
    pre, post = candidate_filings(subs, "0000000001", CUT_OFF)
    assert [f["form"] for f in pre] == ["10-Q", "10-K", "8-K", "S-1"]
    assert [f["form"] for f in post] == ["10-Q"]


def test_candidate_amendments_stay_periodic():
    subs = _subs(
        [
            ("10-K", "2026-01-29", "0001-26-1", "k.htm"),
            ("10-K/A", "2026-03-01", "0001-26-2", "ka.htm"),
            ("8-K", "2026-02-15", "0001-26-3", "8k.htm"),
        ]
    )
    pre, _ = candidate_filings(subs, "0000000001", CUT_OFF)
    assert [f["form"] for f in pre] == ["10-K/A", "10-K", "8-K"]


# ------------------------------------------------- end-to-end + storage


class FakeClient:
    """Fake SECClient: canned submissions + primary-doc bytes."""

    archives = "https://www.sec.gov/Archives"
    base = "https://data.sec.gov"

    def __init__(self, docs=None, fail_urls=None):
        self.docs = docs or {}
        self.fail_urls = fail_urls or set()
        self.calls = []

    def _cik_url(self, cik, endpoint):
        return f"{self.base}/{endpoint}/CIK{cik.zfill(10)}.json"

    def get_bytes(self, url):
        self.calls.append(url)
        if url in self.fail_urls:
            raise ConnectionError("boom")
        if url not in self.docs:
            raise FileNotFoundError(f"404 {url}")
        return self.docs[url]

    def get_json(self, url):
        self.calls.append(url)
        if url in self.docs:
            return json.loads(self.docs[url])
        raise FileNotFoundError(f"404 {url}")


def _make_doc_url(cik, accn, doc):
    return (
        f"https://www.sec.gov/Archives/edgar/data/"
        f"{int(cik)}/{accn.replace('-', '')}/{doc}"
    )


def test_acquire_issuer_acquired(tmp_path):
    subs = _subs(
        [
            ("10-Q", "2026-10-22", "0000000000-26-000001", "q.htm"),
            ("10-K", "2026-01-29", "0000000000-26-000002", "k.htm"),
        ]
    )
    url = _make_doc_url("0000000001", "0000000000-26-000001", "q.htm")
    client = FakeClient(docs={url: FIXTURE.encode()})
    res = acquire_issuer(
        client,
        ticker="META",
        cik="0000000001",
        submissions=subs,
        cutoff=CUT_OFF,
        batch_id=BATCH,
        acquired_at=NOW,
    )
    assert res["outcome"] == "ACQUIRED"
    assert res["reason"] is None
    assert len(res["filings_tried"]) == 1  # stopped at first eligible doc
    eligible = [r for r in res["facts"] if r["eligible"]]
    assert len(eligible) == 4  # A + B + aggregate + jd-class fact


def test_acquire_issuer_ladder_fallback_to_older(tmp_path):
    subs = _subs(
        [
            ("10-Q", "2026-10-22", "0000000000-26-000001", "q.htm"),
            ("10-K", "2026-01-29", "0000000000-26-000002", "k.htm"),
        ]
    )
    doc_no_facts = b"<html xmlns='http://www.w3.org/1999/xhtml'><body/></html>"
    url_q = _make_doc_url("0000000001", "0000000000-26-000001", "q.htm")
    url_k = _make_doc_url("0000000001", "0000000000-26-000002", "k.htm")
    client = FakeClient(docs={url_q: doc_no_facts, url_k: FIXTURE.encode()})
    res = acquire_issuer(
        client,
        ticker="META",
        cik="0000000001",
        submissions=subs,
        cutoff=CUT_OFF,
        batch_id=BATCH,
        acquired_at=NOW,
    )
    assert res["outcome"] == "ACQUIRED"
    assert len(res["filings_tried"]) == 2
    assert res["winning_filing"]["form"] == "10-K"


def test_acquire_issuer_unresolved_no_facts():
    subs = _subs([("10-Q", "2026-10-22", "0000000000-26-000001", "q.htm")])
    doc_no_facts = b"<html xmlns='http://www.w3.org/1999/xhtml'><body/></html>"
    url = _make_doc_url("0000000001", "0000000000-26-000001", "q.htm")
    client = FakeClient(docs={url: doc_no_facts})
    res = acquire_issuer(
        client,
        ticker="NONE",
        cik="0000000001",
        submissions=subs,
        cutoff=CUT_OFF,
        batch_id=BATCH,
        acquired_at=NOW,
    )
    assert res["outcome"] == "UNRESOLVED"
    assert res["reason"] == "no_share_facts_in_filings"


def test_acquire_issuer_fetch_error_continues_ladder():
    subs = _subs(
        [
            ("10-Q", "2026-10-22", "0000000000-26-000001", "q.htm"),
            ("10-K", "2026-01-29", "0000000000-26-000002", "k.htm"),
        ]
    )
    url_q = _make_doc_url("0000000001", "0000000000-26-000001", "q.htm")
    url_k = _make_doc_url("0000000001", "0000000000-26-000002", "k.htm")
    client = FakeClient(docs={url_k: FIXTURE.encode()}, fail_urls={url_q})
    res = acquire_issuer(
        client,
        ticker="META",
        cik="0000000001",
        submissions=subs,
        cutoff=CUT_OFF,
        batch_id=BATCH,
        acquired_at=NOW,
    )
    assert res["outcome"] == "ACQUIRED"
    errors = [m["error"] for m in res["manifest_rows"]]
    assert errors[0].startswith("doc_fetch:")


@pytest.fixture
def db(tmp_path):
    mgr = DuckDBManager(tmp_path / "t.duckdb")
    yield mgr
    mgr.close()


def _sample_rows():
    return _extract()


def test_sec_shares_facts_insert_and_idempotent_rerun(db):
    rows = _sample_rows()
    n1 = db.insert_sec_shares_facts(rows)
    assert n1 == len(rows)
    before = db.query_df("SELECT * FROM sec_shares_facts ORDER BY fact_id")
    # idempotent re-run: same content -> zero new rows -> byte-identical
    n2 = db.insert_sec_shares_facts(_sample_rows())
    assert n2 == 0
    after = db.query_df("SELECT * FROM sec_shares_facts ORDER BY fact_id")
    assert before.equals(after)


def test_sec_shares_facts_dedupe_subset(db):
    rows = _sample_rows()
    db.insert_sec_shares_facts(rows[:3])
    n = db.insert_sec_shares_facts(rows)
    assert n == len(rows) - 3


def test_sec_shares_runs_upsert_idempotent(db):
    row = {
        "batch_id": BATCH,
        "ticker": "META",
        "cik": "0000000001",
        "outcome": "ACQUIRED",
        "reason": None,
        "filings_considered": 1,
        "filings_fetched": 1,
        "facts_extracted": 9,
        "facts_eligible": 4,
        "winning_accn": "0000000000-26-000001",
        "winning_form": "10-Q",
        "winning_filed": "2026-10-22",
        "winning_instant": "2026-10-16",
        "ran_at": NOW,
        "cutoff_date": CUT_OFF,
    }
    db.upsert_sec_shares_runs([row])
    db.upsert_sec_shares_runs([row])
    df = db.query_df("SELECT * FROM sec_shares_acquisition_runs")
    assert len(df) == 1


def test_persisted_row_provenance_fields(db):
    db.insert_sec_shares_facts(_sample_rows())
    df = db.query_df(
        "SELECT * FROM sec_shares_facts WHERE member = 'us-gaap:CommonClassAMember'"
    )
    r = df.iloc[0]
    assert r["accession_number"] == "0000000000-26-000001"
    assert r["form"] == "10-Q"
    assert str(r["filing_date"])[:10] == "2026-10-22"
    assert str(r["instant_date"])[:10] == "2026-10-16"
    assert r["context_ref"] == "cA"
    assert r["axis"] == "us-gaap:StatementClassOfStockAxis"
    assert r["member_class"] == "CLASS_A"
    assert r["eligible"] is True or r["eligible"] == True
    assert r["pit_eligible"] is True or r["pit_eligible"] == True
    assert r["source_sha256"] == "abc123"
    assert str(r["cutoff_date"])[:10] == "2026-10-30"


# ------------------------------------- F1: filings provenance (hollow rows)


def test_filings_tried_carry_full_provenance():
    """F1 regression: filings_tried must retain the full parsed
    submissions dicts (acceptance_datetime/report_date/primary_document)
    so the filings upsert writes complete provenance, not hollow rows."""
    subs = _subs([("10-Q", "2026-10-22", "0000000000-26-000001", "q.htm")])
    url = _make_doc_url("0000000001", "0000000000-26-000001", "q.htm")
    client = FakeClient(docs={url: FIXTURE.encode()})
    res = acquire_issuer(
        client,
        ticker="META",
        cik="0000000001",
        submissions=subs,
        cutoff=CUT_OFF,
        batch_id=BATCH,
        acquired_at=NOW,
    )
    assert res["outcome"] == "ACQUIRED"
    assert len(res["filings_tried"]) == 1
    f = res["filings_tried"][0]
    assert f["accession_number"] == "0000000000-26-000001"
    assert f["form"] == "10-Q"
    assert f["filing_date"] == "2026-10-22"
    assert f["acceptance_datetime"] == "2026-10-22T00:00:00.000Z"
    assert f["report_date"] == "2026-10-22"
    assert f["primary_document"] == "q.htm"


def test_filing_row_upsert_payload_complete(db):
    """The upsert path (_filing_row over filings_tried) must carry all
    three provenance fields through insert_filings."""
    subs = _subs([("10-Q", "2026-10-22", "0000000000-26-000001", "q.htm")])
    url = _make_doc_url("0000000001", "0000000000-26-000001", "q.htm")
    client = FakeClient(docs={url: FIXTURE.encode()})
    res = acquire_issuer(
        client,
        ticker="META",
        cik="0000000001",
        submissions=subs,
        cutoff=CUT_OFF,
        batch_id=BATCH,
        acquired_at=NOW,
    )
    db.insert_filings(
        "0000000001", [drv._filing_row(f) for f in res["filings_tried"]]
    )
    df = db.query_df("SELECT * FROM filings")
    assert len(df) == 1
    r = df.iloc[0]
    assert r["accession_number"] == "0000000000-26-000001"
    assert str(r["acceptance_datetime"]).startswith("2026-10-22")
    assert str(r["report_date"])[:10] == "2026-10-22"
    assert r["primary_document"] == "q.htm"


def test_repair_filings_restores_provenance(db):
    """--repair-filings: submissions-only re-upsert fills the hollow
    filings rows for accns already consumed into sec_shares_facts;
    INSERT OR REPLACE makes it idempotent."""
    db.insert_sec_shares_facts(_sample_rows())  # accn ...-26-000001
    subs = _subs([("10-Q", "2026-10-22", "0000000000-26-000001", "q.htm")])
    sub_url = "https://data.sec.gov/submissions/CIK0000000001.json"
    client = FakeClient(docs={sub_url: json.dumps(subs).encode()})
    res = drv.repair_filings(client, db, CUT_OFF)
    assert res == {"repaired": 1, "missing": []}
    df = db.query_df("SELECT * FROM filings")
    assert len(df) == 1
    r = df.iloc[0]
    assert r["accession_number"] == "0000000000-26-000001"
    assert str(r["acceptance_datetime"]).startswith("2026-10-22")
    assert str(r["report_date"])[:10] == "2026-10-22"
    assert r["primary_document"] == "q.htm"
    # second pass repairs in place — still one row
    assert drv.repair_filings(client, db, CUT_OFF)["repaired"] == 1
    assert len(db.query_df("SELECT * FROM filings")) == 1


def test_repair_filings_reports_missing(db):
    """Accns absent from the issuer's current recent-submissions are
    reported, not silently skipped."""
    db.insert_sec_shares_facts(
        _extract(accession_number="0000000000-26-999999")
    )
    subs = _subs([("10-Q", "2026-10-22", "0000000000-26-000001", "q.htm")])
    sub_url = "https://data.sec.gov/submissions/CIK0000000001.json"
    client = FakeClient(docs={sub_url: json.dumps(subs).encode()})
    res = drv.repair_filings(client, db, CUT_OFF)
    assert res["repaired"] == 0
    assert res["missing"] == [
        {
            "cik": "0000000001",
            "accession_number": "0000000000-26-999999",
            "reason": "accn_not_in_recent_submissions",
        }
    ]


# ============================================================ P38-I3
# Engine consumption: sec_shares_facts -> market_cap (spec v8 R1/O2/Q4)

import pandas as pd  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

from stock_fundamental.sec.filing_shares import member_class_letters  # noqa: E402
from stock_fundamental.valuation import reasons as R  # noqa: E402
from stock_fundamental.valuation.canonical import parse_canonical_json  # noqa: E402
from stock_fundamental.valuation.engine import compute_valuation  # noqa: E402

V_D = date(2026, 10, 30)       # analysis date (Friday session)
V_PRICE = date(2026, 10, 30)   # price_asof session


class _FakePriceStore:
    def __init__(self, rows):
        self.rows = rows

    def price_row_asof(self, ticker, asof, source=None):
        return self.rows.get(ticker)


def _vprice(ticker, close=100.0, price_date=V_PRICE, **over):
    base = dict(
        ticker=ticker,
        price_date=price_date,
        close=close,
        price_currency="USD",
        close_basis="RAW",
        reconstruction_status="NOT_REQUIRED",
        provider_version="1.0",
        provider_symbol=ticker,
        retrieved_at=datetime(2026, 10, 30, 21, 0),
        factor_set_hash="f" * 64,
        reconstruction_policy_hash="p" * 64,
        source="yfinance",
    )
    base.update(over)
    return base


def _sec(ticker, member_class, value, instant, filed, accn="accn-1",
         cik=None, concept="dei:EntityCommonStockSharesOutstanding", **over):
    """sec_shares_facts-shaped row (table column names)."""
    row = dict(
        ticker=ticker,
        cik=cik or ("0001" + ticker),
        accession_number=accn,
        concept=concept,
        unit="shares",
        value=value,
        instant_date=instant,
        filing_date=filed,
        member_class=member_class,
        member_disposition="COMMON",
        eligible=True,
    )
    row.update(over)
    return row


def _nfact(ticker, metric, value, instant, filed, **over):
    row = dict(
        ticker=ticker,
        metric_name=metric,
        concept="dei:EntityCommonStockSharesOutstanding",
        unit="shares",
        value=value,
        start_date=None,
        end_date=None,
        instant_date=instant,
        fy=None,
        fp=None,
        form="8-K",
        filed=filed,
        frame=None,
        accn="n-accn-1",
        cik="cik-" + ticker,
    )
    row.update(over)
    return row


def _vdb(tmp_path, tickers_ciks):
    mgr = DuckDBManager(tmp_path / "v.duckdb")
    for t, cik in tickers_ciks:
        mgr.execute(
            "INSERT INTO companies (cik, ticker, company_name) VALUES (?,?,?)",
            [cik, t, t + " Inc"],
        )
    return mgr


def _vrun(db, tickers, sec=(), facts=None, prices=None, **kw):
    store = _FakePriceStore(
        {t: _vprice(t) for t in tickers} if prices is None else prices
    )
    defaults = dict(
        events_by_ticker={},
        class_map={},
        issuers={},
        bindings=[],
        adjudications={},
    )
    defaults.update(kw)
    return compute_valuation(
        db, V_D, "yfinance",
        price_store=store,
        facts=pd.DataFrame(list(facts or [])),
        sec_shares_facts=list(sec),
        **defaults,
    )


def _mcap_reason(row):
    return parse_canonical_json(row["valuation_missing_reasons"]).get(
        "market_cap"
    )


def test_member_class_letters_helper():
    assert member_class_letters("CLASS_A") == frozenset({"A"})
    assert member_class_letters("CLASS_B1") == frozenset({"B1"})
    assert member_class_letters("COMBINED:B1+B2+B3") == frozenset(
        {"B1", "B2", "B3"}
    )
    assert member_class_letters("COMMON") == frozenset()
    assert member_class_letters("ORDINARY") == frozenset()
    assert member_class_letters(None) == frozenset()


def test_sec_single_class_recovers_market_cap(tmp_path):
    """Unmapped issuer with exactly one member_class -> the ticker
    prices that class -> price x shares."""
    db = _vdb(tmp_path, [("AAA", "0001AAA")])
    sec = [
        _sec("AAA", "ORDINARY", 1_000_000.0,
             date(2026, 10, 15), date(2026, 10, 20))
    ]
    df = _vrun(db, ["AAA"], sec=sec)
    row = df.iloc[0]
    assert row["market_cap"] == pytest.approx(100.0 * 1_000_000)
    assert row["shares_outstanding_asof"] == 1_000_000.0
    assert row["shares_on_price_basis"] == 1_000_000.0
    assert row["shares_outstanding_concept"] == (
        "dei:EntityCommonStockSharesOutstanding"
    )
    assert row["shares_outstanding_accn"] == "accn-1"
    assert _mcap_reason(row) is None


def test_sec_single_class_precedence_latest_wins(tmp_path):
    """Deterministic precedence: max instant -> max filed -> concept ->
    accn, then roll onto the price basis."""
    db = _vdb(tmp_path, [("AAA", "0001AAA")])
    sec = [
        _sec("AAA", "CLASS_A", 900_000.0,
             date(2026, 9, 30), date(2026, 10, 5)),
        _sec("AAA", "CLASS_A", 1_000_000.0,
             date(2026, 10, 15), date(2026, 10, 20)),
    ]
    df = _vrun(db, ["AAA"], sec=sec)
    row = df.iloc[0]
    assert row["shares_outstanding_asof"] == 1_000_000.0
    assert row["market_cap"] == pytest.approx(100.0 * 1_000_000)


def test_sec_multiclass_unmapped_stays_null(tmp_path):
    """META-style: CLASS_A + CLASS_B on one listing — the unlisted
    class cannot be priced on the session and no documented
    equivalence exists -> unproven binding -> NULL (O2)."""
    db = _vdb(tmp_path, [("META", "0001META")])
    sec = [
        _sec("META", "CLASS_A", 2_000_000_000.0,
             date(2026, 10, 15), date(2026, 10, 20)),
        _sec("META", "CLASS_B", 300_000_000.0,
             date(2026, 10, 15), date(2026, 10, 20)),
    ]
    df = _vrun(db, ["META"], sec=sec)
    row = df.iloc[0]
    assert pd.isna(row["market_cap"])
    assert _mcap_reason(row) == R.MISSING_DENOMINATOR


def test_sec_sibling_cik_unmapped_stays_null(tmp_path):
    """Two listed tickers sharing one CIK without a governance map:
    which listing owns the common count is unprovable -> NULL both."""
    db = _vdb(tmp_path, [("AAA", "0001SH"), ("BBB", "0001SH")])
    sec = [
        _sec("AAA", "COMMON", 1_000_000.0,
             date(2026, 10, 15), date(2026, 10, 20)),
        _sec("BBB", "COMMON", 1_000_000.0,
             date(2026, 10, 15), date(2026, 10, 20)),
    ]
    df = _vrun(db, ["AAA", "BBB"], sec=sec)
    for _, row in df.iterrows():
        assert pd.isna(row["market_cap"])
        assert _mcap_reason(row) == R.MISSING_DENOMINATOR


def _governed_pair():
    class_map = {
        "AAA": {"issuer_key": "ISS1", "economic_class_id": "NEWS-CLASS-A",
                "instrument_role": "ORDINARY"},
        "BBB": {"issuer_key": "ISS1", "economic_class_id": "NEWS-CLASS-B",
                "instrument_role": "ORDINARY"},
    }
    issuers = {"ISS1": [
        {"ticker": "AAA", "economic_class_id": "NEWS-CLASS-A",
         "instrument_role": "ORDINARY"},
        {"ticker": "BBB", "economic_class_id": "NEWS-CLASS-B",
         "instrument_role": "ORDINARY"},
    ]}
    return class_map, issuers


def test_sec_governed_multiclass_sum_same_session(tmp_path):
    """NWS-style: two listed classes each priced on the SAME
    price_asof session; member decode binds each leg
    (member_class letter <-> governed economic_class_id)."""
    db = _vdb(tmp_path, [("AAA", "0001SH"), ("BBB", "0001SH")])
    sec = [
        _sec("AAA", "CLASS_A", 100.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("AAA", "CLASS_B", 200.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("BBB", "CLASS_A", 100.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("BBB", "CLASS_B", 200.0, date(2026, 10, 15), date(2026, 10, 20)),
    ]
    class_map, issuers = _governed_pair()
    prices = {"AAA": _vprice("AAA", close=10.0),
              "BBB": _vprice("BBB", close=20.0)}
    df = _vrun(db, ["AAA", "BBB"], sec=sec, prices=prices,
               class_map=class_map, issuers=issuers)
    row_a = df[df.ticker == "AAA"].iloc[0]
    row_b = df[df.ticker == "BBB"].iloc[0]
    # issuer cap = 10*100 + 20*200 = 5000 for BOTH tickers
    assert row_a["market_cap"] == pytest.approx(5000.0)
    assert row_b["market_cap"] == pytest.approx(5000.0)
    comps = parse_canonical_json(row_a["market_cap_components"])
    assert {c["class_ticker"] for c in comps} == {"AAA", "BBB"}
    assert {c["member_class"] for c in comps} == {"CLASS_A", "CLASS_B"}
    assert all(c["shares_source"] == "sec_shares_facts" for c in comps)


def test_sec_governed_multiclass_unlisted_class_nulls(tmp_path):
    """Unequal economics: issuer discloses a third member_class with
    no governed listing -> the issuer sum is unproven -> NULL."""
    db = _vdb(tmp_path, [("AAA", "0001SH"), ("BBB", "0001SH")])
    sec = [
        _sec("AAA", "CLASS_A", 100.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("AAA", "CLASS_B", 200.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("AAA", "CLASS_C", 50.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("BBB", "CLASS_A", 100.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("BBB", "CLASS_B", 200.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("BBB", "CLASS_C", 50.0, date(2026, 10, 15), date(2026, 10, 20)),
    ]
    class_map, issuers = _governed_pair()
    prices = {"AAA": _vprice("AAA", close=10.0),
              "BBB": _vprice("BBB", close=20.0)}
    df = _vrun(db, ["AAA", "BBB"], sec=sec, prices=prices,
               class_map=class_map, issuers=issuers)
    for _, row in df.iterrows():
        assert pd.isna(row["market_cap"])
        assert _mcap_reason(row) == R.MISSING_DENOMINATOR


def test_sec_governed_multiclass_generic_member_nulls(tmp_path):
    """CENT-style: a generic COMMON member (cent:CommonClassOneMember)
    cannot letter-bind any governed class -> unpriced class -> NULL."""
    db = _vdb(tmp_path, [("AAA", "0001SH"), ("BBB", "0001SH")])
    sec = [
        _sec("AAA", "CLASS_A", 100.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("AAA", "CLASS_B", 200.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("AAA", "COMMON", 60.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("BBB", "CLASS_A", 100.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("BBB", "CLASS_B", 200.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("BBB", "COMMON", 60.0, date(2026, 10, 15), date(2026, 10, 20)),
    ]
    class_map, issuers = _governed_pair()
    prices = {"AAA": _vprice("AAA", close=10.0),
              "BBB": _vprice("BBB", close=20.0)}
    df = _vrun(db, ["AAA", "BBB"], sec=sec, prices=prices,
               class_map=class_map, issuers=issuers)
    for _, row in df.iterrows():
        assert pd.isna(row["market_cap"])


def test_sec_governed_multiclass_combined_overlap_nulls(tmp_path):
    """V-style drift: a COMBINED member overlapping split members
    cannot be summed without double-counting -> NULL."""
    db = _vdb(tmp_path, [("AAA", "0001SH"), ("BBB", "0001SH")])
    sec = [
        _sec("AAA", "CLASS_A", 100.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("AAA", "CLASS_B", 200.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("AAA", "COMBINED:A+B", 300.0,
             date(2026, 9, 30), date(2026, 10, 20)),
    ]
    class_map, issuers = _governed_pair()
    prices = {"AAA": _vprice("AAA", close=10.0),
              "BBB": _vprice("BBB", close=20.0)}
    df = _vrun(db, ["AAA", "BBB"], sec=sec, prices=prices,
               class_map=class_map, issuers=issuers)
    row = df[df.ticker == "AAA"].iloc[0]
    assert pd.isna(row["market_cap"])
    assert _mcap_reason(row) == R.MISSING_DENOMINATOR


def test_sec_adr_underlying_sums_classes(tmp_path):
    """JD-style: ADR substitutes for the issuer's ordinary share
    capital — underlying = Sigma(member_class counts) / r."""
    db = _vdb(tmp_path, [("AAA", "0001JD")])
    db.execute(
        "INSERT INTO adr_ratio_history (issuer_key, adr_ticker, "
        "effective_date, revision_seq, ratio, public_at, "
        "public_by_date, provenance_ref, map_version) VALUES "
        "('ISS1','AAA','2020-01-01',1,'2',NULL,'2020-01-01','ref',1)"
    )
    sec = [
        _sec("AAA", "CLASS_A", 2_000.0, date(2026, 10, 15), date(2026, 10, 20)),
        _sec("AAA", "CLASS_B", 1_000.0, date(2026, 10, 15), date(2026, 10, 20)),
    ]
    class_map = {"AAA": {"issuer_key": "ISS1",
                         "economic_class_id": "JD-ADS",
                         "instrument_role": "ADR"}}
    df = _vrun(db, ["AAA"], sec=sec, class_map=class_map,
               issuers={"ISS1": []})
    row = df.iloc[0]
    # cap = price * (A + B) / r = 100 * 3000 / 2
    assert row["market_cap"] == pytest.approx(100.0 * 3_000.0 / 2)
    assert row["shares_on_price_basis"] == pytest.approx(3_000.0)
    comps = parse_canonical_json(row["market_cap_components"])
    assert comps[0]["adr_ratio"] == 2.0
    assert comps[0]["shares_source"] == "sec_shares_facts"
    assert {l["member_class"] for l in comps[0]["share_legs"]} == {
        "CLASS_A", "CLASS_B"
    }


def test_sec_adr_missing_ratio_nulls(tmp_path):
    """ADR-mapped ticker with no applicable ratio row -> NULL."""
    db = _vdb(tmp_path, [("AAA", "0001JD")])
    sec = [
        _sec("AAA", "CLASS_A", 2_000.0, date(2026, 10, 15), date(2026, 10, 20)),
    ]
    class_map = {"AAA": {"issuer_key": "ISS1",
                         "economic_class_id": "JD-ADS",
                         "instrument_role": "ADR"}}
    df = _vrun(db, ["AAA"], sec=sec, class_map=class_map,
               issuers={"ISS1": []})
    row = df.iloc[0]
    assert pd.isna(row["market_cap"])
    assert _mcap_reason(row) == R.MISSING_DENOMINATOR


def test_sec_excluded_dispositions_never_bind(tmp_path):
    """Exclusion classes: AGGREGATE-dimensionless is an issuer total
    (never class-bound), NON_COMMON/CONVERSION/eligible=FALSE rows are
    acquisition exclusions — none may feed market_cap."""
    db = _vdb(tmp_path, [("AAA", "0001AAA")])
    instant, filed = date(2026, 10, 15), date(2026, 10, 20)
    sec = [
        _sec("AAA", None, 1_000_000.0, instant, filed,
             member_disposition="AGGREGATE"),
        _sec("AAA", "CLASS_A", 1_000_000.0, instant, filed,
             member_disposition="NON_COMMON"),
        _sec("AAA", "CLASS_A", 1_000_000.0, instant, filed,
             member_disposition="CONVERSION"),
        _sec("AAA", "CLASS_A", 1_000_000.0, instant, filed,
             eligible=False),
        _sec("AAA", "CLASS_A", 1_000_000.0, instant, filed, unit="USD"),
    ]
    df = _vrun(db, ["AAA"], sec=sec)
    row = df.iloc[0]
    assert pd.isna(row["market_cap"])
    assert _mcap_reason(row) == R.MISSING_DENOMINATOR


def test_sec_pit_boundary_accepted_at(tmp_path):
    """PIT contract: filing_date == price_asof — conservative
    filed < session excludes it; a filings.acceptance_datetime before
    session close admits it via the TIMESTAMP branch; one after close
    still excludes it."""
    db = _vdb(tmp_path, [("AAA", "0001AAA")])
    sec = [
        _sec("AAA", "COMMON", 1_000_000.0,
             date(2026, 10, 15), V_PRICE, accn="accn-pit"),
    ]
    # (a) no filings row -> strict filed < price_asof fails -> NULL
    df = _vrun(db, ["AAA"], sec=sec)
    assert pd.isna(df.iloc[0]["market_cap"])
    # (b) acceptance after session close -> still NULL
    db.execute(
        "INSERT INTO filings (cik, accession_number, form, filing_date, "
        "acceptance_datetime) VALUES ('0001AAA','accn-pit','10-Q',"
        f"'{V_PRICE}','{V_PRICE} 23:00:00')"
    )
    df = _vrun(db, ["AAA"], sec=sec)
    assert pd.isna(df.iloc[0]["market_cap"])
    # (c) acceptance before session close -> TIMESTAMP branch admits it
    db.execute(
        "INSERT OR REPLACE INTO filings (cik, accession_number, form, "
        "filing_date, acceptance_datetime) VALUES ('0001AAA','accn-pit',"
        f"'10-Q','{V_PRICE}','{V_PRICE} 17:00:00')"
    )
    df = _vrun(db, ["AAA"], sec=sec)
    row = df.iloc[0]
    assert row["market_cap"] == pytest.approx(100.0 * 1_000_000)
    assert row["price_availability_rule"] == "TIMESTAMP"


def test_sec_roll_forward_confirmed_event(tmp_path):
    """Share-basis roll: a CONFIRMED FORWARD_SPLIT in
    (instant, price_asof] rolls the sec count onto the price basis."""
    db = _vdb(tmp_path, [("AAA", "0001AAA")])
    sec = [
        _sec("AAA", "COMMON", 1_000_000.0,
             date(2026, 10, 1), date(2026, 10, 5)),
    ]
    events = {"AAA": [
        {
            "ex_date": date(2026, 10, 15),
            "event_lineage_id": "ev-1",
            "canonical_event_class": "FORWARD_SPLIT",
            "classification_status": "CONFIRMED",
            "factor_parse_status": "OK",
            "capital_adjustment_factor_decimal": "2.0",
        }
    ]}
    df = _vrun(db, ["AAA"], sec=sec, events_by_ticker=events)
    row = df.iloc[0]
    assert row["shares_on_price_basis"] == pytest.approx(2_000_000.0)
    assert row["share_roll_factor"] == pytest.approx(2.0)
    assert row["market_cap"] == pytest.approx(100.0 * 2_000_000)


def test_sec_roll_unvalidated_event_nulls(tmp_path):
    """An UNVERIFIED share-unit event in the roll window ->
    UNPROVEN_EVENT -> NULL (never a guessed basis)."""
    db = _vdb(tmp_path, [("AAA", "0001AAA")])
    sec = [
        _sec("AAA", "COMMON", 1_000_000.0,
             date(2026, 10, 1), date(2026, 10, 5)),
    ]
    events = {"AAA": [
        {
            "ex_date": date(2026, 10, 15),
            "event_lineage_id": "ev-1",
            "canonical_event_class": "UNKNOWN",
            "classification_status": "UNVERIFIED",
            "factor_parse_status": "OK",
            "capital_adjustment_factor_decimal": "2.0",
        }
    ]}
    df = _vrun(db, ["AAA"], sec=sec, events_by_ticker=events)
    row = df.iloc[0]
    assert pd.isna(row["market_cap"])
    assert _mcap_reason(row) == R.MISSING_DENOMINATOR


def test_fox_class_wrong_value_bound_shares_null(tmp_path):
    """Q4 regression: the FOX/FOXA defect class — one undifferentiated
    normalized shares=1.0 fact bound to BOTH governed classes produced
    market_cap=$119.44-equivalent. Legs now require a PROVEN class
    binding (curated binding or member decode) -> NULL."""
    db = _vdb(tmp_path, [("AAA", "0001FOX"), ("BBB", "0001FOX")])
    instant, filed = date(2019, 3, 18), date(2019, 3, 18)
    facts = [
        _nfact("AAA", "shares_outstanding", 1.0, instant, filed),
        _nfact("BBB", "shares_outstanding", 1.0, instant, filed),
    ]
    class_map, issuers = _governed_pair()
    class_map["AAA"]["economic_class_id"] = "FOX-CLASS-A"
    class_map["BBB"]["economic_class_id"] = "FOX-CLASS-B"
    issuers["ISS1"][0]["economic_class_id"] = "FOX-CLASS-A"
    issuers["ISS1"][1]["economic_class_id"] = "FOX-CLASS-B"
    prices = {"AAA": _vprice("AAA", close=63.24),
              "BBB": _vprice("BBB", close=56.20)}
    df = _vrun(db, ["AAA", "BBB"], facts=facts, prices=prices,
               class_map=class_map, issuers=issuers)
    for _, row in df.iterrows():
        # the old engine emitted close_A*1.0 + close_B*1.0 = 119.44;
        # the binding rule now leaves the unbound fact unused
        assert pd.isna(row["market_cap"])
        assert _mcap_reason(row) == R.MISSING_DENOMINATOR


def test_sec_idempotent_rerun_identical_frame(tmp_path):
    """Second run over the same inputs reproduces the frame exactly."""
    db = _vdb(tmp_path, [("AAA", "0001AAA")])
    sec = [
        _sec("AAA", "COMMON", 1_000_000.0,
             date(2026, 10, 15), date(2026, 10, 20)),
        _sec("AAA", "COMMON", 900_000.0,
             date(2026, 9, 30), date(2026, 10, 5)),
    ]
    df1 = _vrun(db, ["AAA"], sec=sec)
    df2 = _vrun(db, ["AAA"], sec=sec)
    pd.testing.assert_frame_equal(df1, df2)
