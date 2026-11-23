"""P3.2 valuation tests — fake price-store/facts seams; no network."""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.valuation import reasons as R
from stock_fundamental.valuation.calendar import session_close
from stock_fundamental.valuation.canonical import canonical_json, fact_identity_hash, parse_canonical_json
from stock_fundamental.valuation.consumer import (
    InvalidationConsumer,
    detect_diff_gaps,
    detect_uncovered_rows,
    emit_catch_up_events,
    verify_diff_completeness,
    verify_snapshot_manifests,
    GovernanceVerificationError,
)
from stock_fundamental.valuation.engine import (
    PAYLOAD_COLUMNS,
    ValuationInfraError,
    add_valuation,
    coerce_for_storage,
    compute_valuation,
    skipped_valuation_frame,
)
from stock_fundamental.valuation.governance import (
    GovernanceError,
    GovernanceLoader,
    applicable_adr_ratio,
    current_class_map,
    parse_issuer_classes_yaml,
)
from stock_fundamental.valuation.normalize import (
    collect_shares_outstanding_rows,
    persist_shares_outstanding,
)
from stock_fundamental.valuation.ttm import (
    ValuationInputError,
    build_canonical_quarters,
    ttm_window,
)

D = date(2025, 10, 20)  # analysis date
PRICE_DATE = date(2025, 10, 17)  # a Friday session


# ----------------------------------------------------------------- fakes


class FakePriceStore:
    def __init__(self, rows: dict[str, dict[str, Any]] | None = None):
        self.rows = rows or {}
        self.calls: list[tuple] = []

    def price_row_asof(self, ticker, asof, source=None):
        self.calls.append((ticker, asof, source))
        return self.rows.get(ticker)


def _price(ticker: str = "AAA", **over) -> dict[str, Any]:
    base = dict(
        ticker=ticker,
        price_date=PRICE_DATE,
        close=100.0,
        price_currency="USD",
        close_basis="RAW",
        reconstruction_status="NOT_REQUIRED",
        provider_version="1.7.0",
        provider_symbol=ticker,
        retrieved_at=datetime(2025, 10, 17, 21, 0),
        factor_set_hash="f" * 64,
        reconstruction_policy_hash="p" * 64,
        source="yfinance",
    )
    base.update(over)
    return base


def _fact(ticker: str, metric: str, value: float, **over) -> dict[str, Any]:
    base = dict(
        ticker=ticker,
        metric_name=metric,
        concept="us-gaap:Test",
        unit="USD",
        value=value,
        start_date=None,
        end_date=None,
        instant_date=None,
        fy=None,
        fp=None,
        form="10-Q",
        filed=date(2025, 8, 1),
        frame=None,
        accn="0001-25-000001",
        cik="0000001",
    )
    base.update(over)
    return base


def _stock(ticker: str, metric: str, value: float, instant: date, filed: date, **over) -> dict[str, Any]:
    return _fact(ticker, metric, value, instant_date=instant, filed=filed, **over)


def _flow(ticker: str, metric: str, value: float, start: date, end: date,
          fy: int, fp: str, filed: date, unit: str = "USD", **over) -> dict[str, Any]:
    return _fact(
        ticker, metric, value, start_date=start, end_date=end,
        fy=fy, fp=fp, filed=filed, unit=unit, **over,
    )


def _facts_df(rows: list[dict[str, Any]]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def _quarters(ticker: str, metric: str, fy: int, vals=(10.0, 10.0, 10.0, 10.0), filed_base: date | None = None, unit: str = "USD") -> list[dict[str, Any]]:
    """Four quarterly facts for one fiscal year, each filed ~5 weeks
    after its period end so session-availability admits them."""
    bounds = [
        (date(fy - 1, 10, 1), date(fy - 1, 12, 31), "Q1"),
        (date(fy, 1, 1), date(fy, 3, 31), "Q2"),
        (date(fy, 4, 1), date(fy, 6, 30), "Q3"),
        (date(fy, 7, 1), date(fy, 9, 30), "Q4"),
    ]
    out = []
    for (s, e, fp), v in zip(bounds, vals):
        fb = filed_base or (e + __import__("datetime").timedelta(days=40))
        out.append(_flow(ticker, metric, v, s, e, fy, fp, fb, unit=unit))
    return out


def _ytd_year(ticker: str, metric: str, fy: int, quarterly=True) -> list[dict[str, Any]]:
    """A fy of Q1 + YTD Q2/Q3 + annual (Q4 derived)."""
    return [
        _flow(ticker, metric, 10.0, date(fy - 1, 10, 1), date(fy - 1, 12, 31), fy, "Q1", date(fy, 2, 5)),
        _flow(ticker, metric, 20.0, date(fy - 1, 10, 1), date(fy, 3, 31), fy, "Q2", date(fy, 5, 5)),
        _flow(ticker, metric, 30.0, date(fy - 1, 10, 1), date(fy, 6, 30), fy, "Q3", date(fy, 8, 5)),
        _flow(ticker, metric, 40.0, date(fy - 1, 10, 1), date(fy, 9, 30), fy, "FY", date(fy, 11, 1), form="10-K"),
    ]


def _full_facts(ticker: str) -> list[dict[str, Any]]:
    """Complete operand set for a clean evaluation."""
    rows = [
        _stock(ticker, "shares_outstanding", 1_000_000.0, date(2025, 10, 1), date(2025, 10, 2),
               concept="dei:EntityCommonStockSharesOutstanding", unit="shares"),
        _stock(ticker, "cash", 500_000.0, date(2025, 9, 30), date(2025, 10, 10),
               concept="us-gaap:CashAndCashEquivalentsAtCarryingValue"),
        _stock(ticker, "total_debt", 1_000_000.0, date(2025, 9, 30), date(2025, 10, 10),
               concept="us-gaap:LongTermDebt"),
    ]
    for metric in ("revenue", "net_income", "operating_income",
                   "depreciation_amortization", "operating_cash_flow",
                   "capital_expenditure"):
        rows += _quarters(ticker, metric, 2024)
        rows += _quarters(ticker, metric, 2025)
        rows += _quarters(ticker, metric, 2026)
    rows += _quarters(ticker, "eps_diluted", 2023, vals=(0.25, 0.25, 0.25, 0.25), unit="USD/shares")
    rows += _quarters(ticker, "eps_diluted", 2024, vals=(0.5, 0.5, 0.5, 0.5), unit="USD/shares")
    rows += _quarters(ticker, "eps_diluted", 2025, vals=(1.0, 1.0, 1.0, 1.0), unit="USD/shares")
    rows += _quarters(ticker, "eps_diluted", 2026, vals=(1.5, 1.5, 1.5, 1.5), unit="USD/shares")
    return rows


def _db(tmp_path: Path, tickers=("AAA",)) -> DuckDBManager:
    db = DuckDBManager(tmp_path / "v.duckdb")
    for t in tickers:
        db.execute(
            "INSERT INTO companies (cik, ticker, company_name) VALUES (?,?,?)",
            ["cik_" + t, t, t + " Inc"],
        )
    return db


def _run(db, tickers=("AAA",), facts=None, prices=None, **kw):
    store = FakePriceStore({t: _price(t) for t in tickers} if prices is None else prices)
    defaults = dict(events_by_ticker={}, class_map={}, issuers={}, bindings=[])
    defaults.update(kw)
    return compute_valuation(
        db, D, "yfinance",
        price_store=store,
        facts=_facts_df(facts) if facts is not None else None,
        **defaults,
    ), store


# ----------------------------------------------------------------- R1


class TestDedicatedNormalizer:
    def test_collects_both_concepts_and_dedupes_exact(self):
        from stock_fundamental.config.models import XBRLConceptConfig

        cfg = XBRLConceptConfig(
            concepts=[
                "dei:EntityCommonStockSharesOutstanding",
                "us-gaap:CommonStockSharesOutstanding",
            ],
            fallback_keywords=[],
            normalization_mode="dedicated_all_explicit",
        )
        dei_fact = {
            "end": "2025-09-30", "val": 1000, "accn": "a1",
            "fy": 2025, "fp": "Q3", "form": "10-Q",
            "filed": "2025-10-01", "frame": None,
        }
        companyfacts = {
            "cik": 1,
            "entityName": "X",
            "facts": {
                "dei": {
                    "EntityCommonStockSharesOutstanding": {
                        "label": "x", "description": "y",
                        "units": {"shares": [dei_fact, dict(dei_fact)]},
                    }
                },
                "us-gaap": {
                    "CommonStockSharesOutstanding": {
                        "label": "x", "description": "y",
                        "units": {"shares": [dict(dei_fact, val=900)]},
                    }
                },
            },
        }
        rows = collect_shares_outstanding_rows("1", "AAA", companyfacts, cfg)
        assert len(rows) == 2  # exact-duplicate dei row collapses
        concepts = {r["concept"] for r in rows}
        assert concepts == {
            "dei:EntityCommonStockSharesOutstanding",
            "us-gaap:CommonStockSharesOutstanding",
        }

    def test_persist_is_atomic_and_metric_scoped(self, tmp_path):
        db = _db(tmp_path)
        db.execute(
            "INSERT INTO normalized_facts (cik, ticker, metric_name, concept, "
            "unit, value, filed, accn) VALUES ('1','AAA','revenue','c','USD',5,"
            "'2025-01-01','a')"
        )
        db.execute(
            "INSERT INTO normalized_facts (cik, ticker, metric_name, concept, "
            "unit, value, filed, accn) VALUES ('1','AAA','shares_outstanding',"
            "'dei:X','shares',10,'2025-01-01','a')"
        )
        row = dict(
            cik="1", ticker="AAA", metric_name="shares_outstanding",
            concept="dei:X", unit="shares", value=20.0,
            start_date=None, end_date=None,
            instant_date=date(2025, 9, 30), fy=2025, fp="Q3",
            form="10-Q", filed=date(2025, 10, 1), frame=None, accn="a2",
        )
        persist_shares_outstanding(db, [row])
        df = db.query_df(
            "SELECT metric_name, value FROM normalized_facts ORDER BY metric_name"
        )
        assert set(df["metric_name"]) == {"revenue", "shares_outstanding"}
        assert float(df[df.metric_name == "shares_outstanding"]["value"].iloc[0]) == 20.0

    def test_persist_rolls_back_on_failure(self, tmp_path):
        db = _db(tmp_path)
        db.execute(
            "INSERT INTO normalized_facts (cik, ticker, metric_name, concept, "
            "unit, value, filed, accn) VALUES ('1','AAA','shares_outstanding',"
            "'dei:X','shares',10,'2025-01-01','a')"
        )
        bad = dict(
            cik="1", ticker="AAA", metric_name="shares_outstanding",
            concept="dei:X", unit="shares", value=20.0,
            start_date=None, end_date=None,
            instant_date=date(2025, 9, 30), fy=2025, fp="Q3",
            form="10-Q", filed=date(2025, 10, 1), frame=None, accn="a2",
        )

        class _Boom:
            def __init__(self, con):
                self._con = _FailCon(con)

        class _FailCon:
            def __init__(self, inner):
                self.inner = inner
                self.n = 0

            def execute(self, sql, params=None):
                self.n += 1
                if self.n == 3:  # fail on the INSERT
                    raise RuntimeError("boom")
                return self.inner.execute(sql, params)

            def register(self, n, df):
                self.inner.register(n, df)

            def unregister(self, n):
                self.inner.unregister(n)

        with pytest.raises(RuntimeError):
            persist_shares_outstanding(_Boom(db._con), [bad])
        df = db.query_df(
            "SELECT value FROM normalized_facts WHERE metric_name='shares_outstanding'"
        )
        assert float(df.iloc[0]["value"]) == 10.0


# ------------------------------------------------------------- reasons


class TestReasons:
    def test_vocabulary_and_payload(self):
        assert R.METRIC_NAMES == (
            "market_cap", "enterprise_value", "pe_ttm", "ev_ebitda",
            "ev_sales", "p_fcf", "fcf_yield", "peg",
        )
        p = parse_canonical_json(R.reasons_payload({}))
        assert p == {}
        p = parse_canonical_json(
            R.reasons_payload({"peg": R.MISSING_DENOMINATOR})
        )
        assert p == {"peg": "MISSING_DENOMINATOR"}
        with pytest.raises(ValueError):
            R.reasons_payload({"bogus": R.MISSING_DENOMINATOR})
        with pytest.raises(ValueError):
            R.reasons_payload({"peg": "NOT_A_REASON"})


# -------------------------------------------------------------- calendar


class TestCalendar:
    def test_early_close_is_actual_session_close(self):
        ts = session_close(date(2024, 7, 3), "XNYS")
        assert ts is not None
        # July 3 2024 XNYS early close: 13:00 ET = 17:00 UTC
        assert ts.hour == 17 and ts.minute == 0
        full = session_close(date(2024, 7, 5), "XNYS")
        assert full.hour == 20 and full.minute == 0


# ----------------------------------------------------------------- price


class TestPriceGate:
    def test_missing_price_all_metrics(self, tmp_path):
        db = _db(tmp_path)
        store = FakePriceStore({})
        df = compute_valuation(
            db, D, "yfinance", price_store=store,
            facts=_facts_df(_full_facts("AAA")),
            events_by_ticker={}, class_map={}, issuers={}, bindings=[],
        )
        row = df.iloc[0]
        assert row["valuation_evaluated"] is True or row["valuation_evaluated"] == True
        assert row["price_status"] == "MISSING"
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert set(reasons) == set(R.METRIC_NAMES)
        assert set(reasons.values()) == {R.MISSING_PRICE}
        assert row["market_cap"] is None or pd.isna(row["market_cap"])

    def test_stale_price(self, tmp_path):
        db = _db(tmp_path)
        store = FakePriceStore({"AAA": _price("AAA", price_date=date(2025, 10, 1))})
        df = compute_valuation(
            db, D, "yfinance", price_store=store,
            facts=_facts_df(_full_facts("AAA")),
            events_by_ticker={}, class_map={}, issuers={}, bindings=[],
            max_price_lag_days=7,
        )
        row = df.iloc[0]
        assert row["price_status"] == "STALE"
        assert row["price_lag_days"] == 19
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert set(reasons.values()) == {R.STALE_PRICE}
        # provenance retained
        assert row["price_asof_date"] == date(2025, 10, 1)

    def test_reconstruction_unavailable(self, tmp_path):
        db = _db(tmp_path)
        store = FakePriceStore({
            "AAA": _price(
                "AAA", close_basis="RECONSTRUCTED_RAW",
                reconstruction_status="UNAVAILABLE", close=None,
            )
        })
        df = compute_valuation(
            db, D, "yfinance", price_store=store,
            facts=_facts_df(_full_facts("AAA")),
            events_by_ticker={}, class_map={}, issuers={}, bindings=[],
        )
        row = df.iloc[0]
        assert row["price_status"] == "OK"
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert set(reasons.values()) == {R.RECONSTRUCTION_UNAVAILABLE}
        assert row["raw_close_asof"] is None or pd.isna(row["raw_close_asof"])

    def test_state_matrix_violation_raises(self, tmp_path):
        db = _db(tmp_path)
        store = FakePriceStore({
            "AAA": _price("AAA", close_basis="RECONSTRUCTED_RAW",
                          reconstruction_status=None)
        })
        with pytest.raises(ValuationInputError):
            compute_valuation(
                db, D, "yfinance", price_store=store,
                facts=_facts_df([]), events_by_ticker={},
                class_map={}, issuers={}, bindings=[],
            )

    def test_undeclared_currency_all_null_incl_market_cap(self, tmp_path):
        db = _db(tmp_path)
        store = FakePriceStore({"AAA": _price("AAA", price_currency=None)})
        df = compute_valuation(
            db, D, "yfinance", price_store=store,
            facts=_facts_df(_full_facts("AAA")),
            events_by_ticker={}, class_map={}, issuers={}, bindings=[],
        )
        row = df.iloc[0]
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert set(reasons.values()) == {R.INCOMPATIBLE_CURRENCY}
        assert row["market_cap"] is None or pd.isna(row["market_cap"])
        assert row["valuation_currency"] is None or pd.isna(row["valuation_currency"])

    def test_missing_price_store_table_raises(self, tmp_path):
        class NoPrices:
            def execute(self, sql, params=None):
                raise RuntimeError("table market_prices does not exist")

            def query_df(self, sql, params=None):
                raise RuntimeError("no")

        with pytest.raises(ValuationInfraError):
            compute_valuation(
                NoPrices(), D, "yfinance",
                price_store=FakePriceStore({}),
                facts=_facts_df([]), events_by_ticker={},
                class_map={}, issuers={}, bindings=[],
            )


# --------------------------------------------------------- availability


class TestAvailability:
    def test_strict_filing_session_excludes(self, tmp_path):
        """A fact filed ON price_asof_date is excluded (conservative),
        so the shares operand is missing."""
        db = _db(tmp_path)
        facts = _full_facts("AAA")
        for f in facts:
            if f["metric_name"] == "shares_outstanding":
                f["filed"] = PRICE_DATE  # filed on the session itself
        df, _ = _run(db, facts=facts)
        row = df.iloc[0]
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert reasons["market_cap"] == R.MISSING_DENOMINATOR
        assert row["price_availability_rule"] == "CONSERVATIVE_DATE"

    def test_filed_next_session_included(self, tmp_path):
        """Same fact filed on price_asof but instant<=asof: excluded
        today, available once price_asof moves past the filed date."""
        db = _db(tmp_path)
        facts = _full_facts("AAA")
        for f in facts:
            if f["metric_name"] == "shares_outstanding":
                f["filed"] = PRICE_DATE
        store = FakePriceStore({
            "AAA": _price("AAA", price_date=date(2025, 10, 20))
        })
        df = compute_valuation(
            db, date(2025, 10, 20), "yfinance", price_store=store,
            facts=_facts_df(facts), events_by_ticker={},
            class_map={}, issuers={}, bindings=[],
        )
        row = df.iloc[0]
        assert not pd.isna(row["market_cap"])

    def test_timestamp_branch(self, tmp_path):
        """acceptance_datetime <= session close admits a fact filed on
        the session day (TIMESTAMP branch recorded)."""
        db = _db(tmp_path)
        db.execute(
            "INSERT INTO filings (cik, accession_number, form, filing_date, "
            "report_date, acceptance_datetime, primary_document, is_amendment) "
            "VALUES ('cik_AAA','0001-25-000001','10-Q','2025-10-17',"
            "'2025-09-30','2025-10-17T19:00:00Z','d.htm',FALSE)"
        )
        facts = _full_facts("AAA")
        for f in facts:
            if f["metric_name"] == "shares_outstanding":
                f["filed"] = PRICE_DATE
                f["accn"] = "0001-25-000001"
        df, _ = _run(db, facts=facts)
        row = df.iloc[0]
        assert row["price_availability_rule"] == "TIMESTAMP"
        assert not pd.isna(row["market_cap"])

    def test_timestamp_branch_after_close_excludes(self, tmp_path):
        db = _db(tmp_path)
        db.execute(
            "INSERT INTO filings (cik, accession_number, form, filing_date, "
            "report_date, acceptance_datetime, primary_document, is_amendment) "
            "VALUES ('cik_AAA','0001-25-000001','10-Q','2025-10-17',"
            "'2025-09-30','2025-10-17T22:30:00Z','d.htm',FALSE)"
        )
        facts = _full_facts("AAA")
        for f in facts:
            if f["metric_name"] == "shares_outstanding":
                f["filed"] = PRICE_DATE
                f["accn"] = "0001-25-000001"
        df, _ = _run(db, facts=facts)
        row = df.iloc[0]
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert reasons["market_cap"] == R.MISSING_DENOMINATOR


# ------------------------------------------------- selection precedence


class TestSelection:
    def test_dei_beats_usgaap_at_same_precedence(self, tmp_path):
        db = _db(tmp_path)
        facts = _full_facts("AAA")
        instant, filed = date(2025, 10, 1), date(2025, 10, 2)
        facts = [f for f in facts if f["metric_name"] != "shares_outstanding"]
        facts += [
            _stock("AAA", "shares_outstanding", 999.0, instant, filed,
                   concept="us-gaap:CommonStockSharesOutstanding",
                   unit="shares", accn="a1"),
            _stock("AAA", "shares_outstanding", 1000.0, instant, filed,
                   concept="dei:EntityCommonStockSharesOutstanding",
                   unit="shares", accn="a2"),
        ]
        df, _ = _run(db, facts=facts)
        row = df.iloc[0]
        assert row["shares_outstanding_asof"] == 1000.0
        assert row["shares_outstanding_concept"] == (
            "dei:EntityCommonStockSharesOutstanding"
        )

    def test_stock_precedence_order(self, tmp_path):
        """max instant -> max filed: an older instant at a later filed
        loses to the newer instant."""
        db = _db(tmp_path)
        facts = _full_facts("AAA")
        facts = [f for f in facts if f["metric_name"] != "cash"]
        facts += [
            _stock("AAA", "cash", 500.0, date(2025, 6, 30), date(2025, 10, 15)),
            _stock("AAA", "cash", 600.0, date(2025, 9, 30), date(2025, 10, 10)),
        ]
        df, _ = _run(db, facts=facts)
        row = df.iloc[0]
        assert row["cash_asof"] == 600.0
        assert row["cash_instant_date"] == date(2025, 9, 30)

    def test_same_concept_conflict_raises(self, tmp_path):
        db = _db(tmp_path)
        facts = _full_facts("AAA")
        facts = [f for f in facts if f["metric_name"] != "cash"]
        instant, filed = date(2025, 9, 30), date(2025, 10, 10)
        facts += [
            _stock("AAA", "cash", 500.0, instant, filed, accn="a1"),
            _stock("AAA", "cash", 600.0, instant, filed, accn="a2"),
        ]
        with pytest.raises(ValuationInputError):
            _run(db, facts=facts)

    def test_share_ambiguity_unmapped_nulls(self, tmp_path):
        db = _db(tmp_path)
        facts = _full_facts("AAA")
        facts = [f for f in facts if f["metric_name"] != "shares_outstanding"]
        instant, filed = date(2025, 10, 1), date(2025, 10, 2)
        facts += [
            _stock("AAA", "shares_outstanding", 100.0, instant, filed,
                   concept="dei:EntityCommonStockSharesOutstanding",
                   unit="shares", accn="a1"),
            _stock("AAA", "shares_outstanding", 200.0, instant, filed,
                   concept="dei:EntityCommonStockSharesOutstanding",
                   unit="shares", accn="a2"),
        ]
        df, _ = _run(db, facts=facts)
        row = df.iloc[0]
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert reasons["market_cap"] == R.MISSING_DENOMINATOR

    def test_share_ambiguity_resolved_by_complete_bindings(self, tmp_path):
        db = _db(tmp_path)
        instant, filed = date(2025, 10, 1), date(2025, 10, 2)
        f_a = _stock("AAA", "shares_outstanding", 100.0, instant, filed,
                     concept="dei:EntityCommonStockSharesOutstanding",
                     unit="shares", accn="a1")
        f_b = _stock("AAA", "shares_outstanding", 200.0, instant, filed,
                     concept="dei:EntityCommonStockSharesOutstanding",
                     unit="shares", accn="a2")
        facts = [f for f in _full_facts("AAA")
                 if f["metric_name"] != "shares_outstanding"] + [f_a, f_b]
        bindings = [
            {"fact_identity_hash": fact_identity_hash(f_a),
             "economic_class_id": "CLASS_A", "issuer_key": "ISS1"},
            {"fact_identity_hash": fact_identity_hash(f_b),
             "economic_class_id": "CLASS_B", "issuer_key": "ISS1"},
        ]
        class_map = {"AAA": {"issuer_key": "ISS1",
                             "economic_class_id": "CLASS_A",
                             "instrument_role": "ORDINARY"}}
        issuers = {"ISS1": [
            {"ticker": "AAA", "economic_class_id": "CLASS_A",
             "instrument_role": "ORDINARY"},
        ]}
        df, _ = _run(db, facts=facts, class_map=class_map,
                     issuers=issuers, bindings=bindings)
        row = df.iloc[0]
        assert row["shares_outstanding_asof"] == 100.0

    def test_partial_bindings_stay_ambiguous(self, tmp_path):
        db = _db(tmp_path)
        instant, filed = date(2025, 10, 1), date(2025, 10, 2)
        f_a = _stock("AAA", "shares_outstanding", 100.0, instant, filed,
                     concept="dei:EntityCommonStockSharesOutstanding",
                     unit="shares", accn="a1")
        f_b = _stock("AAA", "shares_outstanding", 200.0, instant, filed,
                     concept="dei:EntityCommonStockSharesOutstanding",
                     unit="shares", accn="a2")
        facts = [f for f in _full_facts("AAA")
                 if f["metric_name"] != "shares_outstanding"] + [f_a, f_b]
        bindings = [
            {"fact_identity_hash": fact_identity_hash(f_a),
             "economic_class_id": "CLASS_A", "issuer_key": "ISS1"},
        ]
        class_map = {"AAA": {"issuer_key": "ISS1",
                             "economic_class_id": "CLASS_A",
                             "instrument_role": "ORDINARY"}}
        df, _ = _run(db, facts=facts, class_map=class_map,
                     issuers={"ISS1": []}, bindings=bindings)
        row = df.iloc[0]
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert reasons["market_cap"] == R.MISSING_DENOMINATOR


# ------------------------------------------------------- currency/units


class TestCurrencyUnits:
    def test_foreign_currency_only_operand(self, tmp_path):
        db = _db(tmp_path)
        facts = _full_facts("AAA")
        for f in facts:
            if f["metric_name"] == "revenue":
                f["unit"] = "EUR"
        df, _ = _run(db, facts=facts)
        row = df.iloc[0]
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert reasons["ev_sales"] == R.INCOMPATIBLE_CURRENCY
        assert not pd.isna(row["market_cap"])  # unaffected metrics stay

    def test_dimensionally_invalid_unit_missing(self, tmp_path):
        db = _db(tmp_path)
        facts = _full_facts("AAA")
        for f in facts:
            if f["metric_name"] == "cash":
                f["unit"] = "shares"
        df, _ = _run(db, facts=facts)
        row = df.iloc[0]
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert reasons["enterprise_value"] == R.MISSING_DENOMINATOR


# ---------------------------------------------------------------- TTM


class TestTTM:
    def test_q4_derived_from_annual_minus_ytd(self, tmp_path):
        facts = _ytd_year("AAA", "revenue", 2026)
        qs = build_canonical_quarters("revenue", facts)
        w = ttm_window(qs)
        assert w is not None
        q4 = [q for q in w if q.fp == "Q4"]
        assert q4 and q4[0].value == 10.0  # 40 annual - 30 ytd3
        # derived quarter retains both constituents
        assert len(q4[0].constituents) == 2

    def test_compound_alignment_required(self, tmp_path):
        """ebitda is NULL when oi/da quarter sets differ; a component
        that still has its own full window retains provenance."""
        db = _db(tmp_path)
        facts = _full_facts("AAA")
        # operating_income loses an eligible quarter -> its window is
        # incomplete while depreciation_amortization retains a full one
        facts = [
            f for f in facts
            if not (f["metric_name"] == "operating_income"
                    and f["fy"] == 2025 and f["fp"] == "Q3")
        ]
        df, _ = _run(db, facts=facts)
        row = df.iloc[0]
        assert pd.isna(row["ebitda_ttm"])
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert reasons["ev_ebitda"] == R.MISSING_DENOMINATOR
        prov = parse_canonical_json(row["valuation_ttm_provenance"])
        assert prov["ebitda_ttm"]["value"] is None
        assert "components" in prov["ebitda_ttm"]
        assert "depreciation_amortization" in prov["ebitda_ttm"]["components"]

    def test_provenance_top_keys_present(self, tmp_path):
        db = _db(tmp_path)
        df, _ = _run(db, facts=_full_facts("AAA"))
        prov = parse_canonical_json(df.iloc[0]["valuation_ttm_provenance"])
        for k in ("revenue_ttm", "net_income_ttm", "ebitda_ttm",
                  "fcf_ttm", "eps_growth_ttm_pct"):
            assert k in prov

    def test_conflict_at_identical_precedence_raises(self):
        facts = [
            _flow("AAA", "revenue", 10.0, date(2025, 1, 1), date(2025, 3, 31),
                  2025, "Q2", date(2025, 5, 1), accn="a1"),
            _flow("AAA", "revenue", 20.0, date(2025, 1, 1), date(2025, 3, 31),
                  2025, "Q2", date(2025, 5, 1), accn="a2"),
        ]
        with pytest.raises(ValuationInputError):
            build_canonical_quarters("revenue", facts)


# ------------------------------------------------------------- metrics


class TestMetrics:
    def test_clean_row(self, tmp_path):
        db = _db(tmp_path)
        df, _ = _run(db, facts=_full_facts("AAA"))
        row = df.iloc[0]
        assert row["market_cap"] == pytest.approx(100.0 * 1_000_000)
        assert row["enterprise_value"] == pytest.approx(
            100_000_000 + 1_000_000 - 500_000
        )
        assert row["pe_ttm"] == pytest.approx(100_000_000 / 40.0)
        assert row["ev_sales"] == pytest.approx(100_500_000 / 40.0)
        assert row["fcf_ttm"] == pytest.approx(40.0 - 40.0)
        # fcf_ttm == 0 -> NON_POSITIVE for p_fcf; fcf_yield computable
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert reasons.get("p_fcf") == R.NON_POSITIVE_DENOMINATOR
        assert row["fcf_yield"] == pytest.approx(0.0)
        assert row["peg"] is not None and not pd.isna(row["peg"])
        prov = parse_canonical_json(row["valuation_ttm_provenance"])
        assert prov["revenue_ttm"]["value"] == pytest.approx(40.0)

    def test_non_positive_denominator(self, tmp_path):
        db = _db(tmp_path)
        facts = [
            f if f["metric_name"] != "net_income" else {**f, "value": -1.0}
            for f in _full_facts("AAA")
        ]
        df, _ = _run(db, facts=facts)
        row = df.iloc[0]
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert reasons["pe_ttm"] == R.NON_POSITIVE_DENOMINATOR
        assert pd.isna(row["pe_ttm"])
        assert not pd.isna(row["market_cap"])

    def test_reasons_payload_empty_when_clean(self, tmp_path):
        db = _db(tmp_path)
        df, _ = _run(db, facts=_full_facts("AAA"))
        reasons = parse_canonical_json(df.iloc[0]["valuation_missing_reasons"])
        # fcf_ttm == 0 -> p_fcf NPD only; no missingness
        assert set(reasons) <= set(R.METRIC_NAMES)
        assert "market_cap" not in reasons


# ------------------------------------------------------------- roll fwd


class TestShareRoll:
    def test_split_rolls_shares_forward(self, tmp_path):
        db = _db(tmp_path)
        facts = _full_facts("AAA")
        events = {"AAA": [
            dict(
                ticker="AAA", ex_date=date(2025, 10, 10),
                canonical_event_class="FORWARD_SPLIT",
                classification_status="CONFIRMED",
                factor_parse_status="OK",
                capital_adjustment_factor_decimal=Decimal("2"),
                share_count_factor=None, share_factor_status=None,
                event_lineage_id="ev1",
            )
        ]}
        df, _ = _run(db, facts=facts, events_by_ticker=events)
        row = df.iloc[0]
        assert row["share_roll_factor"] == pytest.approx(2.0)
        assert row["share_roll_event_count"] == 1
        assert row["shares_on_price_basis"] == pytest.approx(2_000_000.0)
        assert row["market_cap"] == pytest.approx(200_000_000.0)

    def test_unverified_event_fails_closed(self, tmp_path):
        db = _db(tmp_path)
        events = {"AAA": [
            dict(
                ticker="AAA", ex_date=date(2025, 10, 10),
                canonical_event_class="UNKNOWN",
                classification_status="UNVERIFIED",
                factor_parse_status="OK",
                capital_adjustment_factor_decimal=Decimal("3"),
                share_count_factor=None, share_factor_status=None,
                event_lineage_id="ev1",
            )
        ]}
        df, _ = _run(db, facts=_full_facts("AAA"), events_by_ticker=events)
        row = df.iloc[0]
        reasons = parse_canonical_json(row["valuation_missing_reasons"])
        assert reasons["market_cap"] == R.MISSING_DENOMINATOR
        assert pd.isna(row["shares_on_price_basis"])
        assert row["share_roll_event_count"] == 1

    def test_event_before_instant_ignored(self, tmp_path):
        db = _db(tmp_path)
        events = {"AAA": [
            dict(
                ticker="AAA", ex_date=date(2025, 9, 15),  # before instant 10/1
                canonical_event_class="FORWARD_SPLIT",
                classification_status="CONFIRMED",
                factor_parse_status="OK",
                capital_adjustment_factor_decimal=Decimal("2"),
                share_count_factor=None, share_factor_status=None,
                event_lineage_id="ev1",
            )
        ]}
        df, _ = _run(db, facts=_full_facts("AAA"), events_by_ticker=events)
        row = df.iloc[0]
        assert row["share_roll_event_count"] == 0
        assert row["shares_on_price_basis"] == pytest.approx(1_000_000.0)


# ------------------------------------------------------------- issuer cap


class TestIssuerCap:
    def test_adr_ratio_applies(self, tmp_path):
        db = _db(tmp_path)
        db.execute(
            "INSERT INTO adr_ratio_history (issuer_key, adr_ticker, "
            "effective_date, revision_seq, ratio, public_at, "
            "public_by_date, provenance_ref, map_version) VALUES "
            "('ISS1','AAA','2020-01-01',1,'5',NULL,'2020-01-01','ref',1)"
        )
        class_map = {"AAA": {"issuer_key": "ISS1",
                             "economic_class_id": "ADS",
                             "instrument_role": "ADR"}}
        df, _ = _run(db, facts=_full_facts("AAA"), class_map=class_map,
                     issuers={"ISS1": []})
        row = df.iloc[0]
        # cap = price * shares / r
        assert row["market_cap"] == pytest.approx(100.0 * 1_000_000 / 5)
        comps = parse_canonical_json(row["market_cap_components"])
        assert comps[0]["adr_ratio"] == 5.0

    def test_multiclass_sum_same_session(self, tmp_path):
        db = _db(tmp_path, tickers=("AAA", "BBB"))
        instant, filed = date(2025, 10, 1), date(2025, 10, 2)
        f_a = _stock("AAA", "shares_outstanding", 100.0, instant, filed,
                     concept="dei:EntityCommonStockSharesOutstanding",
                     unit="shares", accn="a1")
        f_b = _stock("AAA", "shares_outstanding", 200.0, instant, filed,
                     concept="dei:EntityCommonStockSharesOutstanding",
                     unit="shares", accn="a2")
        facts_a = [f for f in _full_facts("AAA")
                   if f["metric_name"] != "shares_outstanding"] + [f_a, f_b]
        # BBB lists the same issuer's classes — same ambiguous fact pair
        f_a2 = dict(f_a, ticker="BBB")
        f_b2 = dict(f_b, ticker="BBB")
        facts_b = [f for f in _full_facts("BBB")
                   if f["metric_name"] != "shares_outstanding"] + [f_a2, f_b2]
        facts = facts_a + facts_b
        bindings = [
            {"fact_identity_hash": fact_identity_hash(f_a),
             "economic_class_id": "CLASS_A", "issuer_key": "ISS1"},
            {"fact_identity_hash": fact_identity_hash(f_b),
             "economic_class_id": "CLASS_B", "issuer_key": "ISS1"},
            {"fact_identity_hash": fact_identity_hash(f_a2),
             "economic_class_id": "CLASS_A", "issuer_key": "ISS1"},
            {"fact_identity_hash": fact_identity_hash(f_b2),
             "economic_class_id": "CLASS_B", "issuer_key": "ISS1"},
        ]
        class_map = {
            "AAA": {"issuer_key": "ISS1", "economic_class_id": "CLASS_A",
                    "instrument_role": "ORDINARY"},
            "BBB": {"issuer_key": "ISS1", "economic_class_id": "CLASS_B",
                    "instrument_role": "ORDINARY"},
        }
        issuers = {"ISS1": [
            {"ticker": "AAA", "economic_class_id": "CLASS_A",
             "instrument_role": "ORDINARY"},
            {"ticker": "BBB", "economic_class_id": "CLASS_B",
             "instrument_role": "ORDINARY"},
        ]}
        prices = {"AAA": _price("AAA", close=10.0),
                  "BBB": _price("BBB", close=20.0)}
        df, _ = _run(db, tickers=("AAA", "BBB"), facts=facts, prices=prices,
                     class_map=class_map, issuers=issuers, bindings=bindings)
        row_a = df[df.ticker == "AAA"].iloc[0]
        row_b = df[df.ticker == "BBB"].iloc[0]
        # issuer cap = 10*100 + 20*200 = 5000 for both classes
        assert row_a["market_cap"] == pytest.approx(5000.0)
        assert row_b["market_cap"] == pytest.approx(5000.0)
        comps = parse_canonical_json(row_a["market_cap_components"])
        assert {c["class_ticker"] for c in comps} == {"AAA", "BBB"}

    def test_multiclass_session_mismatch_fails(self, tmp_path):
        db = _db(tmp_path, tickers=("AAA", "BBB"))
        instant, filed = date(2025, 10, 1), date(2025, 10, 2)
        f_a = _stock("AAA", "shares_outstanding", 100.0, instant, filed,
                     concept="dei:EntityCommonStockSharesOutstanding",
                     unit="shares", accn="a1")
        f_b = _stock("AAA", "shares_outstanding", 200.0, instant, filed,
                     concept="dei:EntityCommonStockSharesOutstanding",
                     unit="shares", accn="a2")
        f_a2 = dict(f_a, ticker="BBB")
        f_b2 = dict(f_b, ticker="BBB")
        facts = ([f for f in _full_facts("AAA")
                  if f["metric_name"] != "shares_outstanding"] + [f_a, f_b]
                 + [f for f in _full_facts("BBB")
                    if f["metric_name"] != "shares_outstanding"] + [f_a2, f_b2])
        bindings = [
            {"fact_identity_hash": fact_identity_hash(f_a),
             "economic_class_id": "CLASS_A", "issuer_key": "ISS1"},
            {"fact_identity_hash": fact_identity_hash(f_b),
             "economic_class_id": "CLASS_B", "issuer_key": "ISS1"},
            {"fact_identity_hash": fact_identity_hash(f_a2),
             "economic_class_id": "CLASS_A", "issuer_key": "ISS1"},
            {"fact_identity_hash": fact_identity_hash(f_b2),
             "economic_class_id": "CLASS_B", "issuer_key": "ISS1"},
        ]
        class_map = {
            "AAA": {"issuer_key": "ISS1", "economic_class_id": "CLASS_A",
                    "instrument_role": "ORDINARY"},
            "BBB": {"issuer_key": "ISS1", "economic_class_id": "CLASS_B",
                    "instrument_role": "ORDINARY"},
        }
        issuers = {"ISS1": [
            {"ticker": "AAA", "economic_class_id": "CLASS_A",
             "instrument_role": "ORDINARY"},
            {"ticker": "BBB", "economic_class_id": "CLASS_B",
             "instrument_role": "ORDINARY"},
        ]}
        prices = {"AAA": _price("AAA", close=10.0),
                  "BBB": _price("BBB", close=20.0,
                                price_date=date(2025, 10, 16))}
        df, _ = _run(db, tickers=("AAA", "BBB"), facts=facts, prices=prices,
                     class_map=class_map, issuers=issuers, bindings=bindings)
        row_a = df[df.ticker == "AAA"].iloc[0]
        reasons = parse_canonical_json(row_a["valuation_missing_reasons"])
        assert reasons["market_cap"] == R.MISSING_DENOMINATOR


# -------------------------------------------------------------- ADR ratio


class TestAdrRatio:
    def _insert_ratio(self, db, **kw):
        base = dict(
            issuer_key="ISS1", adr_ticker="AAA",
            effective_date=date(2020, 1, 1), revision_seq=1,
            ratio=Decimal("5"), public_at=None,
            public_by_date=date(2020, 1, 2), provenance_ref="r",
            map_version=1,
        )
        base.update(kw)
        db.execute(
            "INSERT INTO adr_ratio_history (issuer_key, adr_ticker, "
            "effective_date, revision_seq, ratio, public_at, "
            "public_by_date, provenance_ref, map_version) VALUES "
            "(?,?,?,?,?,?,?,?,?)",
            [base["issuer_key"], base["adr_ticker"], base["effective_date"],
             base["revision_seq"], base["ratio"], base["public_at"],
             base["public_by_date"], base["provenance_ref"], base["map_version"]],
        )

    def test_strict_date_only_publicity(self, tmp_path):
        db = _db(tmp_path)
        self._insert_ratio(db, public_by_date=PRICE_DATE)  # not < asof
        assert applicable_adr_ratio(db, "AAA", PRICE_DATE, None) is None
        self._insert_ratio(db, public_by_date=date(2025, 10, 16),
                           revision_seq=2)
        r = applicable_adr_ratio(db, "AAA", PRICE_DATE, None)
        assert r is not None and int(r["revision_seq"]) == 2

    def test_timestamp_publicity_vs_close(self, tmp_path):
        db = _db(tmp_path)
        close = datetime(2025, 10, 17, 20, 0)  # UTC session close
        self._insert_ratio(
            db, public_at=datetime(2025, 10, 17, 21, 0),
            public_by_date=date(2025, 10, 1),  # date passes; ts governs
        )
        # 21:00 UTC > 20:00 close -> not applicable
        assert applicable_adr_ratio(db, "AAA", PRICE_DATE, close) is None
        self._insert_ratio(
            db, public_at=datetime(2025, 10, 17, 19, 0),
            public_by_date=date(2025, 10, 1), revision_seq=2,
        )
        r = applicable_adr_ratio(db, "AAA", PRICE_DATE, close)
        assert r is not None and int(r["revision_seq"]) == 2

    def test_no_future_retrospective(self, tmp_path):
        """A later effective_date never applies to an earlier session."""
        db = _db(tmp_path)
        self._insert_ratio(db, effective_date=date(2025, 10, 18),
                           public_by_date=date(2025, 10, 17))
        assert applicable_adr_ratio(db, "AAA", PRICE_DATE, None) is None


# ------------------------------------------------------------- governance


def _map_yaml(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "issuer_classes.yaml"
    p.write_text(body, encoding="utf-8")
    return p


class TestGovernance:
    def test_load_atomic_version_and_idempotent(self, tmp_path):
        db = _db(tmp_path)
        p = _map_yaml(tmp_path, """\
issuers:
  - issuer_key: ISS1
    provenance_ref: "sec:10k"
    classes:
      - economic_class_id: CLASS_A
        instrument_role: ORDINARY
        tickers: [AAA]
""")
        content = parse_issuer_classes_yaml(p)
        loader = GovernanceLoader(db)
        r1 = loader.load(content, "ref")
        assert r1["changed"] is True and r1["map_version"] == 1
        r2 = loader.load(content, "ref")
        assert r2["changed"] is False  # no version churn
        verify_snapshot_manifests(db)
        verify_diff_completeness(db, 1)

    def test_change_bumps_version_and_events(self, tmp_path):
        db = _db(tmp_path)
        p = _map_yaml(tmp_path, """\
issuers:
  - issuer_key: ISS1
    provenance_ref: "sec:10k"
    classes:
      - economic_class_id: CLASS_A
        instrument_role: ORDINARY
        tickers: [AAA]
""")
        loader = GovernanceLoader(db)
        loader.load(parse_issuer_classes_yaml(p), "ref")
        p.write_text("""\
issuers:
  - issuer_key: ISS1
    provenance_ref: "sec:10k"
    classes:
      - economic_class_id: CLASS_A
        instrument_role: ORDINARY
        tickers: [AAA]
      - economic_class_id: CLASS_B
        instrument_role: ORDINARY
        tickers: [BBB]
""", encoding="utf-8")
        r = loader.load(parse_issuer_classes_yaml(p), "ref")
        assert r["map_version"] == 2
        ev = db.query_df(
            "SELECT event_type, affected_scope FROM "
            "valuation_dependency_events WHERE map_version=2"
        ).to_dict("records")
        assert ev
        scope = parse_canonical_json(ev[0]["affected_scope"])
        assert "BBB" in scope["tickers"] or "AAA" in scope["tickers"]
        verify_diff_completeness(db, 2)

    def test_integrity_rejects_duplicate_ticker(self, tmp_path):
        p = _map_yaml(tmp_path, """\
issuers:
  - issuer_key: ISS1
    provenance_ref: "r"
    classes:
      - economic_class_id: CLASS_A
        instrument_role: ORDINARY
        tickers: [AAA]
  - issuer_key: ISS2
    provenance_ref: "r"
    classes:
      - economic_class_id: CLASS_X
        instrument_role: ORDINARY
        tickers: [AAA]
""")
        with pytest.raises(GovernanceError):
            parse_issuer_classes_yaml(p)

    def test_adr_requires_ratio_coverage(self, tmp_path):
        p = _map_yaml(tmp_path, """\
issuers:
  - issuer_key: ISS1
    provenance_ref: "r"
    classes:
      - economic_class_id: ADS
        instrument_role: ADR
        tickers: [AAA]
""")
        with pytest.raises(GovernanceError):
            parse_issuer_classes_yaml(p)

    def test_manifest_mismatch_fails_closed(self, tmp_path):
        db = _db(tmp_path)
        p = _map_yaml(tmp_path, """\
issuers:
  - issuer_key: ISS1
    provenance_ref: "r"
    classes:
      - economic_class_id: CLASS_A
        instrument_role: ORDINARY
        tickers: [AAA]
""")
        GovernanceLoader(db).load(parse_issuer_classes_yaml(p), "ref")
        db.execute(
            "UPDATE issuer_classes SET economic_class_id='TAMPERED' "
            "WHERE ticker='AAA'"
        )
        with pytest.raises(GovernanceVerificationError):
            verify_snapshot_manifests(db)

    def test_uncovered_row_detection(self, tmp_path):
        db = _db(tmp_path)
        db.execute(
            "INSERT INTO issuer_classes (issuer_key, ticker, "
            "economic_class_id, instrument_role, provenance_ref, "
            "map_version) VALUES ('ISSX','ZZZ','C','ORDINARY','r',9)"
        )
        events = detect_uncovered_rows(db)
        assert events
        assert events[0]["event_type"] == "ISSUER_CLASS_MAP_CHANGE"
        assert "ZZZ" in parse_canonical_json(events[0]["affected_scope"])["tickers"]


_V1 = """\
issuers:
  - issuer_key: ISS1
    provenance_ref: "r"
    classes:
      - economic_class_id: CA
        instrument_role: ORDINARY
        tickers: [AAA]
"""

_TWO_CLASS = """\
issuers:
  - issuer_key: ISS1
    provenance_ref: "r"
    classes:
      - economic_class_id: CA
        instrument_role: ORDINARY
        tickers: [AAA]
      - economic_class_id: CB
        instrument_role: ORDINARY
        tickers: [BBB]
"""

_ADR_V1 = """\
issuers:
  - issuer_key: ISS1
    provenance_ref: "r"
    classes:
      - economic_class_id: ADS
        instrument_role: ADR
        tickers: [ADR1]
        adr_ratios:
          - effective_date: "2020-01-01"
            revision_seq: 1
            ratio: "5"
            public_by_date: "2020-01-02"
            provenance_ref: "sec:20f"
"""

_ADR_V1_REV2 = """\
issuers:
  - issuer_key: ISS1
    provenance_ref: "r"
    classes:
      - economic_class_id: ADS
        instrument_role: ADR
        tickers: [ADR1]
        adr_ratios:
          - effective_date: "2020-01-01"
            revision_seq: 1
            ratio: "5"
            public_by_date: "2020-01-02"
            provenance_ref: "sec:20f"
          - effective_date: "2020-01-01"
            revision_seq: 2
            ratio: "10"
            public_by_date: "2021-06-01"
            provenance_ref: "sec:20f-correction"
"""


def _load_map(db, tmp_path: Path, body: str, ref: str = "r"):
    return GovernanceLoader(db).load(
        parse_issuer_classes_yaml(_map_yaml(tmp_path, body)), ref
    )


class TestGovernanceR7r:
    """R7r: snapshot manifests, diff-completeness catch-ups, event load
    validation, ADR revision semantics, consumer scoping."""

    def test_insert_then_remove_lifecycle_validates(self, tmp_path):
        db = _db(tmp_path)
        _load_map(db, tmp_path, _V1)
        _load_map(db, tmp_path, _TWO_CLASS)  # v2 inserts BBB
        _load_map(db, tmp_path, _V1)         # v3 removes BBB
        verify_snapshot_manifests(db)
        for v in (1, 2, 3):
            verify_diff_completeness(db, v)
        covered, removed = set(), set()
        for ev in db.query_df(
            "SELECT affected_scope FROM valuation_dependency_events"
        ).to_dict("records"):
            s = parse_canonical_json(ev["affected_scope"])
            covered |= set(s.get("covers") or [])
            removed |= set(s.get("removes") or [])
        bbb_id = canonical_json(["ISS1", "BBB", 2])
        # normal lifecycle: covered at insertion version, removed later
        assert bbb_id in covered and bbb_id in removed

    def test_unevented_removal_caught_by_diff_completeness(self, tmp_path):
        db = _db(tmp_path)
        _load_map(db, tmp_path, _TWO_CLASS)
        _load_map(db, tmp_path, _V1)  # v2 removes BBB
        ev = db.query_df(
            "SELECT event_id, affected_scope FROM "
            "valuation_dependency_events WHERE map_version = 2"
        ).to_dict("records")[0]
        s = parse_canonical_json(ev["affected_scope"])
        s["removes"] = []  # suppress the removal evidence
        db.execute(
            "UPDATE valuation_dependency_events SET affected_scope = ? "
            "WHERE event_id = ?",
            [canonical_json(s), ev["event_id"]],
        )
        gaps = detect_diff_gaps(db)
        assert gaps and all(g["map_version"] == 2 for g in gaps)
        scope = parse_canonical_json(gaps[0]["affected_scope"])
        removed_id = canonical_json(["ISS1", "BBB", 1])
        assert removed_id in scope["removes"]
        # catch-up closure spans old + new issuer unions
        assert set(scope["tickers"]) == {"AAA", "BBB"}
        emit_catch_up_events(db)
        verify_diff_completeness(db, 2)

    def test_completely_unevented_version_caught(self, tmp_path):
        db = _db(tmp_path)
        _load_map(db, tmp_path, _V1)
        _load_map(db, tmp_path, _TWO_CLASS)
        db.execute(
            "DELETE FROM valuation_dependency_events WHERE map_version = 2"
        )
        emit_catch_up_events(db)
        verify_diff_completeness(db, 2)

    def test_same_version_adr_revision_consistent(self, tmp_path):
        db = _db(tmp_path)
        r1 = _load_map(db, tmp_path, _ADR_V1)
        assert r1["map_version"] == 1
        r2 = _load_map(db, tmp_path, _ADR_V1_REV2)
        # producer contract: unconditional event even under unchanged
        # map_version; no version bump, no new snapshot row
        assert r2["map_version"] == 1 and r2["changed"] is True
        evs = db.query_df(
            "SELECT event_type, map_version, affected_scope FROM "
            "valuation_dependency_events WHERE event_type = "
            "'ADR_RATIO_CHANGE' ORDER BY emitted_at"
        ).to_dict("records")
        assert len(evs) == 2 and all(int(e["map_version"]) == 1 for e in evs)
        verify_snapshot_manifests(db)
        # typed projection excludes the ratio id — snapshot diff equality
        # still holds despite the new event at version 1
        verify_diff_completeness(db, 1)

    def test_duplicate_covers_entry_fails_validation(self, tmp_path):
        db = _db(tmp_path)
        loader = GovernanceLoader(db)
        _load_map(db, tmp_path, _V1)
        cid = canonical_json(["ISS1", "ZZZ", 9])
        ev = {
            "event_type": "ISSUER_CLASS_MAP_CHANGE",
            "affected_scope": canonical_json(
                {"tickers": ["ZZZ"], "covers": [cid, cid], "removes": []}
            ),
        }
        with pytest.raises(GovernanceError, match="duplicate"):
            loader._validate_events([ev], [["ISS1", "ZZZ", 9]], [], [])

    def test_dangling_identifier_fails_validation(self, tmp_path):
        db = _db(tmp_path)
        loader = GovernanceLoader(db)
        _load_map(db, tmp_path, _V1)
        ev = {
            "event_type": "ISSUER_CLASS_MAP_CHANGE",
            "affected_scope": canonical_json(
                {
                    "tickers": ["ZZZ"],
                    "covers": [canonical_json(["ISS1", "ZZZ", 9])],
                    "removes": [],
                }
            ),
        }
        with pytest.raises(GovernanceError, match="dangling"):
            loader._validate_events([ev], [], [], [])
        # removes id not in the removed set is equally dangling
        ev["affected_scope"] = canonical_json(
            {
                "tickers": ["ZZZ"],
                "covers": [],
                "removes": [canonical_json(["ISS1", "AAA", 1])],
            }
        )
        with pytest.raises(GovernanceError, match="dangling"):
            loader._validate_events([ev], [], [], [])

    def test_unevented_binding_reattribution_distinct_by_pk(self, tmp_path):
        import yaml

        db = _db(tmp_path)
        fact = {
            "cik": "1", "ticker": "AAA", "taxonomy": "dei",
            "concept": "EntityCommonStockSharesOutstanding",
            "accn": "a1", "filed": "2025-01-01", "form": "10-Q",
            "fy": 2025, "fp": "Q1", "frame": None, "start_date": None,
            "end_date": None, "instant_date": "2024-12-31",
            "unit": "shares", "value": 1000,
        }

        def _doc(class_id):
            d = yaml.safe_load(_V1)
            d["fact_bindings"] = [
                {
                    "issuer_key": "ISS1",
                    "economic_class_id": class_id,
                    "provenance_ref": "r",
                    "fact": fact,
                }
            ]
            return yaml.safe_dump(d)

        _load_map(db, tmp_path, _doc("CA"))          # v1: fact -> CA
        _load_map(db, tmp_path, _doc("CB"))          # v2: same hash -> CB
        h = fact_identity_hash(fact)
        rows = db.query_df(
            "SELECT economic_class_id, map_version FROM "
            "issuer_class_fact_bindings WHERE fact_identity_hash = ? "
            "ORDER BY map_version",
            [h],
        ).to_dict("records")
        # same fact_identity_hash, distinct PK-level identifiers
        assert [(r["economic_class_id"], int(r["map_version"]))
                for r in rows] == [("CA", 1), ("CB", 2)]
        db.execute(
            "DELETE FROM valuation_dependency_events WHERE map_version = 2"
        )
        emit_catch_up_events(db)
        verify_diff_completeness(db, 2)

    def test_map_version_numeric_ordering(self, tmp_path):
        db = _db(tmp_path)
        db.execute(
            "INSERT INTO governance_snapshots (map_version, manifest_hash, "
            "diff_hash, emitted_at, provenance_ref) VALUES "
            "(9,'x','x',CURRENT_TIMESTAMP,'r'),"
            "(10,'x','x',CURRENT_TIMESTAMP,'r')"
        )
        # lexical max would be "9"; numeric must be 10
        assert GovernanceLoader(db).current_version() == 10
        r = _load_map(db, tmp_path, _V1)
        assert r["map_version"] == 11

    def test_aborted_load_leaves_previous_current(self, tmp_path):
        db = _db(tmp_path)
        _load_map(db, tmp_path, _V1)

        class _FailCon:
            def __init__(self, real):
                self._real = real

            def execute(self, sql, params=None):
                if "INSERT INTO valuation_dependency_events" in str(sql):
                    raise RuntimeError("mid-version failure")
                return (
                    self._real.execute(sql, params)
                    if params is not None
                    else self._real.execute(sql)
                )

            def __getattr__(self, k):
                return getattr(self._real, k)

        real = db._con
        db._con = _FailCon(real)
        try:
            with pytest.raises(RuntimeError):
                _load_map(db, tmp_path, _TWO_CLASS)
        finally:
            db._con = real
        assert GovernanceLoader(db).current_version() == 1
        assert db.query_df(
            "SELECT COUNT(*) AS c FROM issuer_classes WHERE map_version = 2"
        ).iloc[0]["c"] == 0
        assert db.query_df(
            "SELECT COUNT(*) AS c FROM governance_snapshots WHERE "
            "map_version = 2"
        ).iloc[0]["c"] == 0

    def test_absent_ticker_unmapped_going_forward(self, tmp_path):
        db = _db(tmp_path)
        _load_map(db, tmp_path, _TWO_CLASS)
        _load_map(db, tmp_path, _V1)  # BBB absent from the new snapshot
        cm = current_class_map(db)
        assert "AAA" in cm and "BBB" not in cm
        # removal = absence; the old-version row is retained
        assert len(
            db.query_df(
                "SELECT * FROM issuer_classes WHERE ticker = 'BBB'"
            ).to_dict("records")
        ) == 1

    def test_moved_ticker_emits_both_issuer_events(self, tmp_path):
        db = _db(tmp_path)
        _load_map(db, tmp_path, _V1)
        _load_map(
            db, tmp_path, _V1.replace("ISS1", "ISS2")
        )  # AAA moves ISS1 -> ISS2
        evs = db.query_df(
            "SELECT issuer_key FROM valuation_dependency_events "
            "WHERE map_version = 2"
        ).to_dict("records")
        assert {"ISS1", "ISS2"} <= {e["issuer_key"] for e in evs}

    def test_adr_changed_price_dates_exact(self, tmp_path):
        db = _db(tmp_path, tickers=("ADR1",))
        con = db._con
        con.execute(
            "INSERT INTO ranking_results (ticker, analysis_date, "
            "valuation_evaluated, price_asof_date) VALUES "
            "('ADR1','2025-10-20',TRUE,'2025-10-10'),"
            "('ADR1','2025-10-20',TRUE,'2025-10-17')"
        )
        for rev, eff, ratio, pbd in (
            (1, "2020-01-01", "5", "2020-01-02"),
            (2, "2025-10-15", "10", "2025-10-16"),
        ):
            con.execute(
                "INSERT INTO adr_ratio_history (issuer_key, adr_ticker, "
                "effective_date, revision_seq, ratio, public_at, "
                "public_by_date, provenance_ref, map_version) VALUES "
                "('ISS1','ADR1',?, ?, ?, NULL, ?, 'r', 1)",
                [eff, rev, ratio, pbd],
            )
        covered = {canonical_json(["ISS1", "ADR1", "2025-10-15", 2, 1])}
        cons = InvalidationConsumer(db, "yfinance")
        changed = cons._adr_changed_dates("ADR1", covered)
        # the 10-10 session predates the new effective window — only
        # 10-17's applicable ratio differs
        assert changed == [date(2025, 10, 17)]

    def test_adr_scope_keys_on_price_asof_not_analysis_date(self, tmp_path):
        db = _db(tmp_path, tickers=("ADR1",))
        con = db._con
        # weekend/stale row: analysis_date Monday, price_asof Friday
        con.execute(
            "INSERT INTO ranking_results (ticker, analysis_date, "
            "valuation_evaluated, price_asof_date) VALUES "
            "('ADR1','2025-10-20',TRUE,'2025-10-17')"
        )
        df = db.query_df(
            "SELECT DISTINCT analysis_date FROM ranking_results WHERE "
            "ticker = ? AND valuation_evaluated = TRUE AND "
            "price_asof_date IN (?)",
            ["ADR1", date(2025, 10, 17)],
        )
        assert [str(r["analysis_date"])[:10]
                for r in df.to_dict("records")] == ["2025-10-20"]

    def test_manifest_mismatch_blocks_consume(self, tmp_path):
        db = _db(tmp_path)
        _load_map(db, tmp_path, _V1)
        db.execute(
            "UPDATE issuer_classes SET economic_class_id = 'TAMPERED' "
            "WHERE ticker = 'AAA'"
        )
        with pytest.raises(GovernanceVerificationError):
            InvalidationConsumer(db, "yfinance").consume()

    def test_p32_event_re_derives_and_acks(self, tmp_path):
        db = _db(tmp_path)
        con = db._con
        con.execute(
            "INSERT INTO ranking_results (ticker, analysis_date, "
            "valuation_evaluated) VALUES ('AAA', ?, TRUE)",
            [D],
        )
        _load_map(db, tmp_path, _V1)
        cons = InvalidationConsumer(
            db,
            "yfinance",
            engine_kwargs={
                "price_store": FakePriceStore({"AAA": _price("AAA")}),
                "facts": _facts_df(_full_facts("AAA")),
                "events_by_ticker": {},
                "class_map": {},
                "issuers": {},
                "bindings": [],
            },
        )
        out = cons.consume()
        assert out["p32_events_consumed"] >= 1
        acks = db.query_df(
            "SELECT * FROM valuation_dependency_acks"
        ).to_dict("records")
        assert len(acks) == 1


# ------------------------------------------------------- adjudication


def _adj_row(fact, action="EXCLUDE", role=None,
             reason="SUPERSEDED_BY_AMENDMENT", seq=1,
             pbd=date(2025, 1, 1), pat=None, ref="sec:filing-evidence"):
    """An adjudication table row targeting `fact`'s complete identity."""
    return {
        "fact_identity_hash": fact_identity_hash(fact),
        "revision_seq": seq,
        "action": action,
        "role_override": role,
        "reason_code": reason,
        "public_at": pat,
        "public_by_date": pbd,
        "provenance_ref": ref,
        "ticker": fact.get("ticker"),
    }


def _conflicting_facts():
    """_full_facts plus an equal-filed conflicting revenue fact."""
    facts = _full_facts("AAA")
    facts.append(
        _flow(
            "AAA", "revenue", 99.0, date(2024, 10, 1), date(2024, 12, 31),
            2025, "Q1", date(2025, 2, 9), accn="a-conf",
            concept="us-gaap:Other",
        )
    )
    return facts


class TestAdjudication:
    """R7r/adjudication: PIT publicity, revision immutability, load
    validation, fail-closed preservation, identity completeness."""

    def test_unadjudicated_conflict_still_raises(self, tmp_path):
        db = _db(tmp_path)
        with pytest.raises(ValuationInputError):
            _run(db, facts=_conflicting_facts())

    def test_exclude_resolves_conflict(self, tmp_path):
        db = _db(tmp_path)
        facts = _conflicting_facts()
        target = facts[-1]  # the 99.0 conflict fact
        df, _ = _run(
            db,
            facts=facts,
            adjudications={
                fact_identity_hash(target): [
                    _adj_row(target, pbd=date(2025, 10, 16))
                ]
            },
        )
        row = df.iloc[0]
        assert row["revenue_ttm"] == pytest.approx(40.0)
        prov = parse_canonical_json(row["valuation_ttm_provenance"])
        adj = prov["adjudicated"][0]
        assert adj["action"] == "EXCLUDE"
        assert adj["fact_identity_hash"] == fact_identity_hash(target)

    def test_strict_date_only_publicity(self, tmp_path):
        db = _db(tmp_path)
        facts = _conflicting_facts()
        target = facts[-1]
        # announced ON the price session day — not yet safely public at
        # the session close under the strict rule
        with pytest.raises(ValuationInputError):
            _run(
                db,
                facts=facts,
                adjudications={
                    fact_identity_hash(target): [
                        _adj_row(target, pbd=PRICE_DATE)
                    ]
                },
            )
        # public the day before — applies
        df, _ = _run(
            db,
            facts=facts,
            adjudications={
                fact_identity_hash(target): [
                    _adj_row(target, pbd=date(2025, 10, 16))
                ]
            },
        )
        assert df.iloc[0]["revenue_ttm"] == pytest.approx(40.0)

    def test_timestamp_publicity_branch(self, tmp_path):
        db = _db(tmp_path)
        facts = _conflicting_facts()
        target = facts[-1]
        close = session_close(PRICE_DATE, "XNYS")
        # after the session close — invisible at P
        with pytest.raises(ValuationInputError):
            _run(
                db,
                facts=facts,
                adjudications={
                    fact_identity_hash(target): [
                        _adj_row(
                            target,
                            pbd=date(2025, 10, 16),
                            pat=close + __import__("datetime").timedelta(hours=2),
                        )
                    ]
                },
            )
        # before the close — applies
        df, _ = _run(
            db,
            facts=facts,
            adjudications={
                fact_identity_hash(target): [
                    _adj_row(
                        target,
                        pbd=date(2025, 10, 16),
                        pat=close - __import__("datetime").timedelta(hours=2),
                    )
                ]
            },
        )
        assert df.iloc[0]["revenue_ttm"] == pytest.approx(40.0)

    def test_later_nonpublic_revision_invisible(self, tmp_path):
        db = _db(tmp_path)
        facts = _conflicting_facts()
        target = facts[-1]
        # rev1 applies (public); rev2 exists but not yet public at P —
        # the earlier public revision governs
        rows = [
            _adj_row(target, seq=1, pbd=date(2025, 10, 16)),
            _adj_row(
                target, seq=2, action="ROLE_OVERRIDE", role="TRANSITION",
                reason="TRANSITION_STUB", pbd=date(2025, 10, 18),
            ),
        ]
        df, _ = _run(
            db,
            facts=facts,
            adjudications={fact_identity_hash(target): rows},
        )
        prov = parse_canonical_json(df.iloc[0]["valuation_ttm_provenance"])
        assert prov["adjudicated"][0]["revision_seq"] == 1
        assert prov["adjudicated"][0]["action"] == "EXCLUDE"

    def test_role_override_removes_from_grid_keeps_audit(self, tmp_path):
        db = _db(tmp_path)
        facts = _conflicting_facts()
        target = facts[-1]
        df, _ = _run(
            db,
            facts=facts,
            adjudications={
                fact_identity_hash(target): [
                    _adj_row(
                        target, action="ROLE_OVERRIDE", role="TRANSITION",
                        reason="TRANSITION_STUB", pbd=date(2025, 10, 16),
                    )
                ]
            },
        )
        row = df.iloc[0]
        assert row["revenue_ttm"] == pytest.approx(40.0)
        prov = parse_canonical_json(row["valuation_ttm_provenance"])
        adj = prov["adjudicated"][0]
        assert adj["action"] == "ROLE_OVERRIDE"
        assert adj["role_override"] == "TRANSITION"

    def test_unsupported_adjudications_fail_parse(self, tmp_path):
        import yaml

        from stock_fundamental.valuation.governance import (
            parse_fact_adjudications_yaml,
        )

        fact = {"ticker": "AAA", "concept": "us-gaap:X", "accn": "a1"}
        base = {
            "fact": fact,
            "action": "EXCLUDE",
            "reason_code": "SUPERSEDED_BY_AMENDMENT",
            "revision_seq": 1,
            "public_by_date": "2025-01-01",
            "provenance_ref": "sec:ev",
        }

        def _doc(**over):
            d = dict(base)
            d.update(over)
            p = tmp_path / "adj.yaml"
            p.write_text(yaml.safe_dump({"adjudications": [d]}))
            return p

        for over in (
            {"action": "JUST_BECAUSE"},
            {"reason_code": "DISAGREES_WITH_VALUE"},
            {"action": "ROLE_OVERRIDE", "reason_code": "TRANSITION_STUB"},
            {"role_override": "TRANSITION"},
            {"provenance_ref": ""},
            {"revision_seq": 0},
        ):
            with pytest.raises(GovernanceError):
                parse_fact_adjudications_yaml(_doc(**over))

    def test_loader_append_only_and_monotonic_revision(self, tmp_path):
        db = _db(tmp_path)
        loader = GovernanceLoader(db)
        fact = _conflicting_facts()[-1]
        e1 = _adj_row(fact, seq=1)
        from stock_fundamental.valuation.governance import AdjudicationEntry

        entry = AdjudicationEntry(
            fact=fact,
            fact_identity_hash=fact_identity_hash(fact),
            revision_seq=1,
            action="EXCLUDE",
            role_override=None,
            reason_code="SUPERSEDED_BY_AMENDMENT",
            public_at=None,
            public_by_date=date(2025, 1, 1),
            provenance_ref="sec:ev",
        )
        r = loader.load_adjudications([entry], "r")
        assert r["inserted"] == 1
        row = db.query_df(
            "SELECT * FROM fact_adjudications"
        ).to_dict("records")[0]
        # complete original identity preserved
        for k in (
            "cik", "ticker", "taxonomy", "concept", "accn", "filed",
            "form", "fy", "fp", "frame", "start_date", "end_date",
            "instant_date", "unit", "value",
        ):
            assert k in row
        assert row["fact_identity_hash"] == fact_identity_hash(fact)
        # reload identical — reaffirmation, no-op
        r2 = loader.load_adjudications([entry], "r")
        assert r2["inserted"] == 0
        # a correction at a LOWER-or-equal revision is rejected
        bad = AdjudicationEntry(
            fact=fact,
            fact_identity_hash=fact_identity_hash(fact),
            revision_seq=1,
            action="EXCLUDE",
            role_override=None,
            reason_code="SUPERSEDED_BY_AMENDMENT",
            public_at=None,
            public_by_date=date(2025, 2, 1),
            provenance_ref="sec:ev2",
        )
        # same key is a reaffirmation (skip); a different seq<=max raises
        bad.revision_seq = 1
        r3 = loader.load_adjudications([bad], "r")
        assert r3["inserted"] == 0
        bad2 = AdjudicationEntry(
            fact=dict(fact, accn="a2"),
            fact_identity_hash=fact_identity_hash(dict(fact, accn="a2")),
            revision_seq=1,
            action="EXCLUDE",
            role_override=None,
            reason_code="SUPERSEDED_BY_AMENDMENT",
            public_at=None,
            public_by_date=date(2025, 2, 1),
            provenance_ref="sec:ev2",
        )
        r4 = loader.load_adjudications([bad2], "r")
        assert r4["inserted"] == 1  # new fact target — fresh seq space
        # event emitted per insert
        evs = db.query_df(
            "SELECT event_type FROM valuation_dependency_events WHERE "
            "event_type = 'FACT_ADJUDICATION_CHANGE'"
        ).to_dict("records")
        assert len(evs) == 2

    def test_unevented_adjudication_row_caught(self, tmp_path):
        db = _db(tmp_path)
        fact = _conflicting_facts()[-1]
        db.execute(
            "INSERT INTO fact_adjudications (fact_identity_hash, "
            "revision_seq, action, role_override, reason_code, ticker, "
            "public_by_date, provenance_ref) VALUES (?,1,'EXCLUDE',NULL,"
            "'SUPERSEDED_BY_AMENDMENT','AAA','2025-01-01','r')",
            [fact_identity_hash(fact)],
        )
        events = detect_uncovered_rows(db)
        assert events
        assert events[0]["event_type"] == "FACT_ADJUDICATION_CHANGE"


# ----------------------------------------------------------------- merge


class TestMerge:
    def test_contract(self):
        ranking = pd.DataFrame({"ticker": ["AAA", "BBB"], "score": [1.0, 2.0]})
        val = pd.concat(
            [skipped_valuation_frame(["AAA", "BBB"])], ignore_index=True
        )
        merged = add_valuation(ranking, val)
        assert len(merged) == 2
        assert (merged["valuation_evaluated"] == False).all()

    def test_missing_ticker_fails(self):
        ranking = pd.DataFrame({"ticker": ["AAA", "BBB"], "score": [1.0, 2.0]})
        val = skipped_valuation_frame(["AAA"])
        val["valuation_evaluated"] = True
        with pytest.raises(ValueError):
            add_valuation(ranking, val)

    def test_collision_fails(self):
        ranking = pd.DataFrame({"ticker": ["AAA"], "market_cap": [1.0]})
        val = skipped_valuation_frame(["AAA"])
        with pytest.raises(ValueError):
            add_valuation(ranking, val)

    def test_duplicate_ticker_fails(self):
        ranking = pd.DataFrame({"ticker": ["AAA", "AAA"], "score": [1.0, 2.0]})
        val = skipped_valuation_frame(["AAA"])
        with pytest.raises(ValueError):
            add_valuation(ranking, val)

    def test_extra_valuation_rows_ignored_when_unevaluated(self):
        ranking = pd.DataFrame({"ticker": ["AAA"], "score": [1.0]})
        val = skipped_valuation_frame(["AAA", "GHOST"])
        merged = add_valuation(ranking, val)
        assert len(merged) == 1

    def test_scattered_index_preserved(self):
        # upstream scoring sorts by score but keeps the metrics index —
        # merge must preserve values positionally and restore the index
        ranking = pd.DataFrame(
            {"ticker": ["AAA", "BBB", "CCC"], "cik": ["1", "2", "3"],
             "score": [3.0, 1.0, 2.0]},
            index=[1115, 602, 42],
        )
        val = skipped_valuation_frame(ranking["ticker"])
        merged = add_valuation(ranking, val)
        assert merged.index.tolist() == [1115, 602, 42]
        assert merged["cik"].tolist() == ["1", "2", "3"]
        assert merged["score"].tolist() == [3.0, 1.0, 2.0]


# ------------------------------------------------------------- skip mode


class TestSkipMode:
    def test_skip_frame_markers(self):
        df = skipped_valuation_frame(["AAA", "BBB"])
        assert (df["valuation_evaluated"] == False).all()
        payload_cols = [c for c in df.columns if c not in ("ticker", "valuation_evaluated")]
        assert df[payload_cols].isna().all().all()

    def test_coerce_for_storage_nulls(self):
        df = coerce_for_storage(skipped_valuation_frame(["AAA"]))
        assert str(df["market_cap"].dtype) == "Float64"
        assert pd.isna(df["market_cap"].iloc[0])


# ---------------------------------------------------------------- schema


class TestSchema:
    def test_57_columns_declared(self, tmp_path):
        db = DuckDBManager(tmp_path / "s.duckdb")
        cols = {
            r["column_name"]: r["data_type"]
            for r in db.query_df(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_name='ranking_results'"
            ).to_dict("records")
        }
        for c in PAYLOAD_COLUMNS:
            assert c in cols, c
        assert cols["valuation_evaluated"] == "BOOLEAN"
        assert cols["market_cap"] == "DOUBLE"
        assert cols["valuation_missing_reasons"] == "VARCHAR"
        assert cols["price_asof_date"] == "DATE"

    def test_governance_tables_exist(self, tmp_path):
        db = DuckDBManager(tmp_path / "s.duckdb")
        tables = {
            r["table_name"]
            for r in db.query_df(
                "SELECT table_name FROM information_schema.tables"
            ).to_dict("records")
        }
        for t in (
            "issuer_classes", "adr_ratio_history",
            "issuer_class_fact_bindings", "governance_snapshots",
            "valuation_dependency_events", "valuation_dependency_acks",
            "valuation_invalidation_events", "valuation_invalidation_acks",
        ):
            assert t in tables, t


# ------------------------------------------------------------- consumer


class TestConsumer:
    def test_p31_event_consumed_and_acked(self, tmp_path):
        db = _db(tmp_path)
        # seed a ranking_results row for ticker AAA at analysis date D
        db.execute(
            "INSERT INTO ranking_results (ticker, analysis_date, "
            "valuation_evaluated, price_asof_date, methodology_version) "
            "VALUES ('AAA', ?, TRUE, ?, ?)",
            [str(D), str(PRICE_DATE), load_ranking_config().methodology_version],
        )
        db.execute(
            "INSERT INTO valuation_invalidation_events (invalidation_id, "
            "ticker, source, dependency_change, dependency_ref, "
            "affected_price_date_start, affected_price_date_end, "
            "recorded_at) VALUES ('iv1','AAA','yfinance','PRICE_CORRECTION',"
            "'ref', ?, ?, '2025-10-20 00:00:00')",
            [str(PRICE_DATE), str(PRICE_DATE)],
        )

        class _StubConsumer(InvalidationConsumer):
            def _recompute(self, tickers, analysis_date):
                return pd.DataFrame([{
                    "ticker": "AAA", **{c: None for c in PAYLOAD_COLUMNS},
                    "valuation_evaluated": True, "market_cap": 42.0,
                }])

        consumer = _StubConsumer(db, "yfinance")
        out = consumer.consume()
        assert out["p31_events_consumed"] == 1
        row = db.query_df(
            "SELECT market_cap, valuation_evaluated FROM ranking_results "
            "WHERE ticker='AAA'"
        ).iloc[0]
        assert row["market_cap"] == 42.0
        assert row["valuation_evaluated"] is True or row["valuation_evaluated"] == True
        acks = db.query_df(
            "SELECT * FROM valuation_invalidation_acks WHERE consumer='P3.2 v7'"
        )
        assert len(acks) == 1
        # second consume: nothing pending
        out2 = consumer.consume()
        assert out2["p31_events_consumed"] == 0

    def test_failed_derivation_leaves_no_ack(self, tmp_path):
        db = _db(tmp_path)
        db.execute(
            "INSERT INTO ranking_results (ticker, analysis_date, "
            "valuation_evaluated, price_asof_date, methodology_version) "
            "VALUES ('AAA', ?, TRUE, ?, ?)",
            [str(D), str(PRICE_DATE), load_ranking_config().methodology_version],
        )
        db.execute(
            "INSERT INTO valuation_invalidation_events (invalidation_id, "
            "ticker, source, dependency_change, dependency_ref, "
            "affected_price_date_start, affected_price_date_end, "
            "recorded_at) VALUES ('iv1','AAA','yfinance','PRICE_CORRECTION',"
            "'ref', ?, ?, '2025-10-20 00:00:00')",
            [str(PRICE_DATE), str(PRICE_DATE)],
        )

        class _FailConsumer(InvalidationConsumer):
            def _recompute(self, tickers, analysis_date):
                raise RuntimeError("derivation failed")

        with pytest.raises(RuntimeError):
            _FailConsumer(db, "yfinance").consume()
        acks = db.query_df("SELECT * FROM valuation_invalidation_acks")
        assert acks.empty



class TestSubsetBatchLoads:
    """PERF-T12 F1: ``tickers=[...]`` bounds the batch stage to the
    member-ticker union — subset rows must equal the unfiltered run's
    rows for the same tickers, multi-class legs included."""

    def _multiclass_db(self, tmp_path):
        db = _db(tmp_path, tickers=("AAA", "BBB", "ZZZ"))
        instant, filed = date(2025, 10, 1), date(2025, 10, 2)
        f_a = _stock("AAA", "shares_outstanding", 100.0, instant, filed,
                     concept="dei:EntityCommonStockSharesOutstanding",
                     unit="shares", accn="a1")
        f_b = _stock("BBB", "shares_outstanding", 200.0, instant, filed,
                     concept="dei:EntityCommonStockSharesOutstanding",
                     unit="shares", accn="b1")
        facts = (
            [f for f in _full_facts("AAA")
             if f["metric_name"] != "shares_outstanding"] + [f_a]
            + [f for f in _full_facts("BBB")
               if f["metric_name"] != "shares_outstanding"] + [f_b]
            + _full_facts("ZZZ")
        )
        db.insert_normalized_facts(facts)
        import yaml

        def _fact_row(t):
            r = db.query_df(
                "SELECT * FROM normalized_facts WHERE ticker = ? AND "
                "metric_name = 'shares_outstanding'",
                [t],
            ).iloc[0].to_dict()
            keep = {"cik", "ticker", "taxonomy", "concept", "accn",
                    "filed", "form", "fy", "fp", "frame", "start_date",
                    "end_date", "instant_date", "unit", "value"}
            out = {}
            for k, v in r.items():
                if k not in keep:
                    continue
                if pd.isna(v):
                    out[k] = None
                elif isinstance(v, (date, datetime)):
                    out[k] = str(v)
                elif isinstance(v, float):
                    out[k] = int(v) if v.is_integer() else v
                else:
                    out[k] = v
            return out

        doc = {
            "issuers": [{
                "issuer_key": "ISS1", "provenance_ref": "r",
                "classes": [
                    {"economic_class_id": "CLASS_A",
                     "instrument_role": "ORDINARY", "tickers": ["AAA"]},
                    {"economic_class_id": "CLASS_B",
                     "instrument_role": "ORDINARY", "tickers": ["BBB"]},
                ],
            }],
            "fact_bindings": [
                {"issuer_key": "ISS1", "economic_class_id": "CLASS_A",
                 "provenance_ref": "r", "fact": _fact_row("AAA")},
                {"issuer_key": "ISS1", "economic_class_id": "CLASS_B",
                 "provenance_ref": "r", "fact": _fact_row("BBB")},
            ],
        }
        p = tmp_path / "map.yaml"
        p.write_text(yaml.safe_dump(doc), encoding="utf-8")
        GovernanceLoader(db).load(parse_issuer_classes_yaml(p), "ref")
        return db

    @staticmethod
    def _store():
        return FakePriceStore({t: _price(t) for t in ("AAA", "BBB", "ZZZ")})

    def test_subset_rows_identical_to_universe(self, tmp_path):
        db = self._multiclass_db(tmp_path)
        full = compute_valuation(db, D, "yfinance",
                                 price_store=self._store())
        sub = compute_valuation(db, D, "yfinance",
                                price_store=self._store(),
                                tickers=["AAA", "ZZZ"])
        assert set(sub["ticker"]) == {"AAA", "ZZZ"}
        pd.testing.assert_frame_equal(
            full[full["ticker"].isin(["AAA", "ZZZ"])].reset_index(drop=True),
            sub.reset_index(drop=True),
        )

    def test_subset_multiclass_cap_resolves(self, tmp_path):
        db = self._multiclass_db(tmp_path)
        sub = compute_valuation(db, D, "yfinance",
                                price_store=self._store(), tickers=["AAA"])
        row = sub.iloc[0]
        # issuer cap = 100*100 (AAA leg) + 100*200 (BBB leg)
        assert row["market_cap"] == pytest.approx(30000.0)
        comps = parse_canonical_json(row["market_cap_components"])
        assert {c["class_ticker"] for c in comps} == {"AAA", "BBB"}

    def test_subset_load_bounded_to_member_union(self, tmp_path):
        db = self._multiclass_db(tmp_path)
        seen: list[set] = []
        orig = db.query_df

        def spy(sql, params=None):
            df = orig(sql, params)
            if "FROM normalized_facts" in sql:
                seen.append(set(df["ticker"]) if not df.empty else set())
            return df

        db.query_df = spy
        compute_valuation(db, D, "yfinance",
                          price_store=self._store(), tickers=["AAA"])
        assert seen and seen[0] == {"AAA", "BBB"}

    def test_universe_load_unfiltered(self, tmp_path):
        db = self._multiclass_db(tmp_path)
        seen: list[set] = []
        orig = db.query_df

        def spy(sql, params=None):
            df = orig(sql, params)
            if "FROM normalized_facts" in sql:
                seen.append(set(df["ticker"]) if not df.empty else set())
            return df

        db.query_df = spy
        compute_valuation(db, D, "yfinance", price_store=self._store())
        assert seen and seen[0] == {"AAA", "BBB", "ZZZ"}

    def test_unknown_subset_returns_empty(self, tmp_path):
        db = self._multiclass_db(tmp_path)
        df = compute_valuation(db, D, "yfinance",
                               price_store=self._store(), tickers=["NOPE"])
        assert len(df) == 0
