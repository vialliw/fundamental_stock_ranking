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
