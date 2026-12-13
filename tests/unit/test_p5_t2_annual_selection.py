"""P5-T2: duration-aware annual selection, FY-end resolution, same-day ordering.

Covers the ADTN defect class (10-K/A same-filed sub-annual facts winning
groupby().last()), the canonical-window rule (R10), authoritative FY-end
resolution (R11), deterministic ordering with labelled fallback (R12), and
the instant-fact selection class (R13).
"""
from datetime import date

import pandas as pd

from stock_fundamental.config.loader import load_app_config
from stock_fundamental.fundamentals.metrics import MetricsEngine


CIK = "0000000001"
TKR = "TST"


def _fact(accn, start, end, value, *, fy=2024, fp="FY", form="10-K",
          filed="2025-03-01", metric="revenue", instant=None,
          cik=CIK, ticker=TKR):
    return {
        "cik": cik, "ticker": ticker, "metric_name": metric,
        "concept": "Revenue", "unit": "USD", "value": value,
        "start_date": start, "end_date": end, "instant_date": instant,
        "fy": fy, "fp": fp, "form": form, "filed": filed,
        "frame": None, "accn": accn,
    }


def _filing(accn, *, form="10-K", filing_date="2025-03-01", report_date=None,
            acceptance=None, cik=CIK):
    return {
        "accession_number": accn, "form": form, "filing_date": filing_date,
        "acceptance_datetime": acceptance, "report_date": report_date,
        "act": None, "file_number": None, "film_number": None, "items": None,
        "size": None, "is_xbrl": True, "is_inline_xbrl": True,
        "primary_document": "doc.htm", "primary_doc_description": None,
    }


def _engine(temp_duckdb, facts, filings=None, analysis_date=date(2026, 1, 15)):
    temp_duckdb.insert_company(TKR, CIK, "Test Co", "NMS", "3571",
                               "Tech", "Test Industry")
    temp_duckdb.insert_normalized_facts(facts)
    if filings:
        temp_duckdb.insert_filings(CIK, filings)
    return MetricsEngine(temp_duckdb, app_config=load_app_config(),
                         analysis_date=analysis_date)


def _winner(pivot, metric="revenue"):
    row = pivot.iloc[0]
    return {
        "value": row[metric],
        "accn": row[f"{metric}_source_accn"],
        "filed": row[f"{metric}_source_filing_date"],
        "ordering_fallback": row.get(f"{metric}_ordering_fallback"),
    }


def test_amendment_subannual_fact_cannot_win(temp_duckdb):
    """ADTN regression: a 10-K/A emits fy=FY facts for the full year AND Q4 at
    identical filed. The ~92d Q4 fact must be excluded (duration window), not
    selected by groupby().last() insertion order."""
    facts = [
        _fact("0001-A", "2023-10-01", "2024-09-30", 922_720_000,
              form="10-K/A", filed="2025-01-15"),
        _fact("0001-A", "2024-07-01", "2024-09-30", 242_852_000,
              form="10-K/A", filed="2025-01-15"),
        _fact("0001-B", "2023-10-01", "2024-09-30", 900_000_000,
              form="10-K", filed="2024-11-15"),
    ]
    eng = _engine(temp_duckdb, facts)
    pivot = eng._pivot_yearly()

    w = _winner(pivot)
    assert w["value"] == 922_720_000
    assert w["accn"] == "0001-A"
    # Two eligible same-window facts differ on filed -> 'filed' ordering.
    assert w["ordering_fallback"] == "filed"
    reasons = {r["accn"]: r["reason"] for r in eng._annual_exclusions
               if r["accn"] == "0001-A"}
    assert "duration_out_of_window" in reasons.values()


def test_same_filed_acceptance_datetime_decides(temp_duckdb):
    """R12: filed tie -> later acceptance_datetime wins, labelled."""
    facts = [
        _fact("0002-A", "2023-10-01", "2024-09-30", 100,
              form="10-K", filed="2025-01-15"),
        _fact("0002-B", "2023-10-01", "2024-09-30", 110,
              form="10-K/A", filed="2025-01-15"),
    ]
    filings = [
        _filing("0002-A", form="10-K", filing_date="2025-01-15",
                acceptance="2025-01-15T09:00:00Z"),
        _filing("0002-B", form="10-K/A", filing_date="2025-01-15",
                acceptance="2025-01-15T17:30:00Z"),
    ]
    eng = _engine(temp_duckdb, facts, filings)
    w = _winner(eng._pivot_yearly())
    assert w["value"] == 110
    assert w["ordering_fallback"] == "acceptance_datetime"


def test_same_filed_accession_fallback_labelled(temp_duckdb):
    """R12: no acceptance_datetime available -> highest accession wins and the
    fallback is labelled (deterministic, not claimed chronology)."""
    facts = [
        _fact("0002-A", "2023-10-01", "2024-09-30", 100,
              form="10-K", filed="2025-01-15"),
        _fact("0002-B", "2023-10-01", "2024-09-30", 110,
              form="10-K/A", filed="2025-01-15"),
    ]
    eng = _engine(temp_duckdb, facts)  # no filings rows -> no acceptance data
    w = _winner(eng._pivot_yearly())
    assert w["value"] == 110
    assert w["ordering_fallback"] == "accession"


def test_longer_duration_same_end_wins(temp_duckdb):
    """Same authoritative end_date: the longer-duration in-window fact wins
    over a shorter in-window fact (canonical-window rule)."""
    facts = [
        _fact("0003-A", "2023-10-01", "2024-09-30", 500,  # 364d
              form="10-K", filed="2025-01-15"),
        _fact("0003-B", "2023-12-01", "2024-09-30", 480,  # ~304d, in window
              form="10-K/A", filed="2025-02-01"),
        # in-window stub ending at a different date -> transition_or_stub
        _fact("0003-C", "2024-01-01", "2024-10-31", 490,  # ~304d
              form="10-K", filed="2025-01-15"),
    ]
    eng = _engine(temp_duckdb, facts)
    w = _winner(eng._pivot_yearly())
    assert w["value"] == 500
    assert w["ordering_fallback"] == "duration_window"
    reasons = {r["accn"]: r["reason"] for r in eng._annual_exclusions}
    assert reasons["0003-C"] == "transition_or_stub"


def test_fy_end_tie_resolved_by_report_date(temp_duckdb):
    """R11: modal end_date tie -> the issuer's report_date resolves it."""
    facts = [
        # Two candidate FY ends, equal population (one fact each pair).
        _fact("0004-A", "2023-10-01", "2024-09-30", 100, form="10-K"),
        _fact("0004-A", "2023-11-30", "2024-11-30", 200,
              metric="net_income", form="10-K"),
        # Both in-window -> ends 2024-09-30 and 2024-11-30 each count 1 -> tie
        # only if populations equal; give each end one more fact to make it a
        # real tie.
        _fact("0004-A", "2023-10-01", "2024-09-30", 50,
              metric="operating_income", form="10-K"),
        _fact("0004-A", "2023-11-30", "2024-11-30", 60,
              metric="gross_profit", form="10-K"),
    ]
    filings = [_filing("0004-A", form="10-K", filing_date="2025-03-01",
                       report_date="2024-11-30")]
    eng = _engine(temp_duckdb, facts, filings)
    eng._pivot_yearly()  # resolutions are collected during the pivot
    res = {(r["cik"], r["fy"]): r for r in eng._fy_end_resolutions}
    assert (CIK, 2024) in res
    # resolved end should be the report_date
    assert str(pd.Timestamp(res[(CIK, 2024)]["end"]).date()) == "2024-11-30"
    assert res[(CIK, 2024)]["rule"] == "modal_tie_report_date"
    pivot = eng._pivot_yearly()
    # revenue ended 2024-09-30 -> excluded; revenue column absent from winners
    assert "revenue" not in pivot.columns
    assert pivot.iloc[0]["net_income"] == 200


def test_unresolvable_fy_end_is_ambiguous(temp_duckdb):
    """R11: a (cik, fy) with only out-of-window facts -> ambiguous_period."""
    facts = [
        _fact("0005-A", "2024-03-01", "2024-09-30", 100,  # ~213d, out of window
              form="10-K", filed="2025-01-15"),
    ]
    eng = _engine(temp_duckdb, facts)
    pivot = eng._pivot_yearly()
    assert pivot.empty or "revenue" not in pivot.columns
    reasons = {r["accn"]: r["reason"] for r in eng._annual_exclusions}
    assert reasons["0005-A"] == "ambiguous_period"


def test_instant_facts_separate_selection_class(temp_duckdb):
    """R13: instant facts (no duration) are selected independently of the
    duration window and winner rules."""
    facts = [
        _fact("0006-A", "2023-10-01", "2024-09-30", 500, form="10-K"),
        _fact("0006-B", None, None, 999, metric="shareholders_equity",
              instant="2024-09-30", form="10-K", filed="2025-01-15"),
        _fact("0006-C", None, None, 888, metric="shareholders_equity",
              instant="2024-09-30", form="10-K/A", filed="2025-02-01"),
    ]
    eng = _engine(temp_duckdb, facts)
    pivot = eng._pivot_yearly()
    row = pivot.iloc[0]
    assert row["revenue"] == 500
    assert row["shareholders_equity"] == 888  # later filed wins
    assert row["shareholders_equity_ordering_fallback"] == "filed"


def test_selection_evidence_persists(temp_duckdb):
    """R11/R10: resolution + exclusion evidence lands in the audit tables."""
    facts = [
        _fact("0007-A", "2023-10-01", "2024-09-30", 500, form="10-K"),
        _fact("0007-A", "2024-07-01", "2024-09-30", 120,
              form="10-K/A", filed="2025-02-01"),
    ]
    eng = _engine(temp_duckdb, facts)
    eng._pivot_yearly()
    eng._persist_selection_evidence(date(2026, 1, 15))

    res = temp_duckdb.query_df(
        "SELECT cik, fy, rule_applied FROM fy_end_resolution WHERE cik = ?", [CIK])
    assert not res.empty
    assert res.iloc[0]["rule_applied"] == "modal_end"

    excl = temp_duckdb.query_df(
        "SELECT accn, reason FROM annual_selection_audit WHERE cik = ?", [CIK])
    assert len(excl) == 1
    assert excl.iloc[0]["reason"] == "duration_out_of_window"
