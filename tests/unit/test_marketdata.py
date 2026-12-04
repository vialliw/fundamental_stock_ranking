"""P3.1 market-data tests — all provider-facing tests use a fake
provider; no test performs network I/O (frozen contract)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pandas as pd
import pytest

from stock_fundamental.marketdata import canonical
from stock_fundamental.marketdata.classify import (
    EvidenceRegistry,
    classify_event,
    parse_factor,
)
from stock_fundamental.marketdata.events import MarketEventStore
from stock_fundamental.marketdata.provider import (
    PriceFetchResult,
    PriceSemantics,
    ProviderEvent,
    ProviderSystemicError,
    TickerFetchError,
)
from stock_fundamental.marketdata.reconstruct import ReconstructionEngine
from stock_fundamental.marketdata.runner import ProviderOutageError, run_prices
from stock_fundamental.marketdata.store import MarketPriceStore
from stock_fundamental.config.models import MarketDataConfig


# ---------------------------------------------------------------- helpers

def _policy(**over):
    kw = dict(
        provider="yfinance",
        provider_version="1.7.0",
        reconstruction_version="yf-recon-v1",
        qualified_classes=["FORWARD_SPLIT", "REVERSE_SPLIT"],
        classes={
            "FORWARD_SPLIT": {
                "tolerance_abs": None, "tolerance_rel": "0.005",
                "calibration_version": "r0-cal-TBD",
                "boundary_rule": "ex_date>D",
            },
            "REVERSE_SPLIT": {
                "tolerance_abs": None, "tolerance_rel": "0.005",
                "calibration_version": "r0-cal-TBD",
                "boundary_rule": "ex_date>D",
            },
        },
        eligibility_rule_version="eligibility-v1",
    )
    kw.update(over)
    return canonical.policy_payload(**kw)


def _md(**over):
    base = dict(
        provider="yfinance", history_years=12, max_price_lag_days=7,
        provider_timeout_s=10, upsert_chunk_rows=1000,
        progress_every_tickers=50, outage_probe_n=5,
        outage_min_attempts=20, max_failure_rate=0.10,
        rate_limit=dict(requests_per_second=4, max_retries=3,
                        backoff_seconds=2),
        reconstruction=dict(
            reconstruction_version="reconstruction-v1",
            eligibility_rule_version="eligibility-rule-v1",
            qualified_classes=["FORWARD_SPLIT", "REVERSE_SPLIT"],
            classes={
                "FORWARD_SPLIT": {
                    "tolerance_abs": None, "tolerance_rel": "0.005",
                    "calibration_version": "r0-cal-TBD",
                    "boundary_rule": "ex_date_gt_price_date",
                },
                "REVERSE_SPLIT": {
                    "tolerance_abs": None, "tolerance_rel": "0.005",
                    "calibration_version": "r0-cal-TBD",
                    "boundary_rule": "ex_date_gt_price_date",
                },
            },
        ),
    )
    base.update(over)
    return MarketDataConfig(**base)


def _engine():
    payload = canonical.policy_payload(
        provider="fakeprov", provider_version="0.1",
        reconstruction_version="reconstruction-v1",
        qualified_classes=["FORWARD_SPLIT", "REVERSE_SPLIT"],
        classes={
            "FORWARD_SPLIT": {
                "tolerance_abs": None, "tolerance_rel": "0.005",
                "calibration_version": "r0-cal-TBD",
                "boundary_rule": "ex_date_gt_price_date",
            },
            "REVERSE_SPLIT": {
                "tolerance_abs": None, "tolerance_rel": "0.005",
                "calibration_version": "r0-cal-TBD",
                "boundary_rule": "ex_date_gt_price_date",
            },
        },
        eligibility_rule_version="eligibility-rule-v1",
    )
    h, _ = canonical.policy_hash(payload)
    return ReconstructionEngine(
        provider="fakeprov", provider_version="0.1",
        reconstruction_version="reconstruction-v1",
        policy_payload=payload, policy_hash=h,
        qualified_classes={"FORWARD_SPLIT", "REVERSE_SPLIT"},
        eligibility_rule_version="eligibility-rule-v1",
    )


def _ev(ex, factor="2", cls="FORWARD_SPLIT", status="CONFIRMED",
        parse="OK"):
    dec = Decimal(factor) if factor is not None else None
    return {
        "ex_date": ex,
        "capital_adjustment_factor": float(dec) if dec else None,
        "capital_adjustment_factor_decimal": dec,
        "factor_parse_status": parse,
        "canonical_event_class": cls,
        "classification_status": status,
        "classification_version": "ev1",
    }


class FakeProvider:
    name = "fakeprov"
    provider_version = "0.1"
    reconstruction_version = "reconstruction-v1"
    semantics = PriceSemantics(
        close="reconstructed_raw", close_basis="RECONSTRUCTED_RAW",
        normalized_close="split_normalized",
    )

    def __init__(self, bars=None, events=None, exc=None, calls=None):
        self._bars = bars
        self._events = events or []
        self._exc = exc
        self.calls = calls if calls is not None else []

    def fetch_history(self, ticker, start, end):
        self.calls.append(ticker)
        if callable(self._exc):
            raise self._exc(ticker)
        if self._exc:
            raise self._exc
        bars = self._bars if self._bars is not None else pd.DataFrame(
            {
                "price_date": [date(2020, 8, 28)],
                "normalized_close": [50.0],
                "adj_close": [50.0],
                "volume": [1e6],
            }
        )
        return PriceFetchResult(
            bars=bars, events=list(self._events),
            normalization_cutoff=date(2020, 9, 2),
            provider_symbol=ticker, currency="USD",
        )


REGISTRY = EvidenceRegistry(
    {"TEST|2020-09-01|2": {"canonical_event_class": "FORWARD_SPLIT",
                           "evidence_ref": "test-ev"}}
)

SPLIT = ProviderEvent(
    ex_date=date(2020, 9, 1), factor_raw="2.0",
    provider_event_type="Stock Splits",
)

BARS = pd.DataFrame(
    {
        "price_date": [date(2020, 8, 28), date(2020, 8, 31),
                       date(2020, 9, 1)],
        "normalized_close": [50.0, 49.0, 100.0],
        "adj_close": [50.0, 49.0, 100.0],
        "volume": [1e6, 1e6, 1e6],
    }
)


# ---------------------------------------------------------------- canonical

class TestCanonical:
    def test_policy_golden_vector(self):
        payload = _policy()
        h, b = canonical.policy_hash(payload)
        assert len(b) == 495
        assert (
            h
            == "21a52ce6c6af0f65527ae9a6267d302142038d66a9e02dae2785040be0d2522e"
        )

    def test_factor_set_closed_payload(self):
        p = canonical.factor_set_payload(
            ticker="TEST", provider="fakeprov", provider_version="0.1",
            reconstruction_version="reconstruction-v1",
            normalization_cutoff=date(2020, 9, 2),
            events=[_ev(date(2020, 9, 1))],
        )
        assert list(p.keys()) == [
            "schema_version", "ticker", "provider", "provider_version",
            "reconstruction_version", "normalization_cutoff", "events",
        ]
        ev = p["events"][0]
        assert list(ev.keys()) == [
            "ex_date", "canonical_event_class",
            "capital_adjustment_factor", "classification_status",
            "classification_version", "dup_ord",
        ]
        assert ev["capital_adjustment_factor"] == Decimal("2")
        assert ev["dup_ord"] == 0
        # canonical serialization emits the decimal as a bare string
        h, b = canonical.factor_set_hash(p)
        assert b'"capital_adjustment_factor":"2"' in b

    def test_factor_set_sort_and_dup_ord(self):
        events = [
            _ev(date(2020, 9, 2), "4"),
            _ev(date(2020, 9, 1), "2"),
            _ev(date(2020, 9, 2), "4"),  # exact duplicate -> dup_ord 1
        ]
        p = canonical.factor_set_payload(
            ticker="T", provider="p", provider_version="v",
            reconstruction_version="rv",
            normalization_cutoff=date(2020, 9, 3),
            events=events,
        )
        ords = [e["dup_ord"] for e in p["events"]]
        dates = [e["ex_date"].isoformat() for e in p["events"]]
        assert dates == ["2020-09-01", "2020-09-02", "2020-09-02"]
        assert ords == [0, 0, 1]

    def test_canonical_decimal(self):
        assert canonical.canonical_decimal(Decimal("4.000")) == "4"
        assert canonical.canonical_decimal(Decimal("0.125")) == "0.125"
        assert canonical.canonical_decimal(Decimal("1.998")) == "1.998"

    def test_hash_determinism(self):
        a = canonical.factor_set_hash(
            canonical.factor_set_payload(
                ticker="T", provider="p", provider_version="v",
                reconstruction_version="rv",
                normalization_cutoff=date(2020, 1, 1), events=[]
            )
        )
        b = canonical.factor_set_hash(
            canonical.factor_set_payload(
                ticker="T", provider="p", provider_version="v",
                reconstruction_version="rv",
                normalization_cutoff=date(2020, 1, 1), events=[]
            )
        )
        assert a == b


# ---------------------------------------------------------------- classify

class TestClassify:
    def test_dividend_excluded(self):
        ev = ProviderEvent(ex_date=date(2020, 1, 1), factor_raw="0.5",
                           provider_event_type="Dividends")
        assert classify_event("T", ev, EvidenceRegistry.empty()) is None

    def test_no_evidence_is_unknown_unverified(self):
        ce = classify_event("T", SPLIT, EvidenceRegistry.empty())
        assert ce.canonical_event_class == "UNKNOWN"
        assert ce.classification_status == "UNVERIFIED"

    def test_evidenced_event_confirmed(self):
        ce = classify_event("TEST", SPLIT, REGISTRY)
        assert ce.canonical_event_class == "FORWARD_SPLIT"
        assert ce.classification_status == "CONFIRMED"
        assert ce.share_count_factor == Decimal("2")
        assert ce.share_factor_status == "CONFIRMED"

    def test_unrepresentable(self):
        ev = ProviderEvent(ex_date=date(2020, 1, 1),
                           factor_raw="not-a-number",
                           provider_event_type="Stock Splits")
        ce = classify_event("T", ev, EvidenceRegistry.empty())
        assert ce.factor_parse_status == "UNREPRESENTABLE"
        assert ce.factor_decimal is None and ce.factor_double is None

    def test_parse_factor_precision(self):
        dec, dbl, st = parse_factor("1.3333333333333333")
        assert st == "OK" and float(dec) == dbl
        _, _, st2 = parse_factor("1" + "0" * 30 + ".1")
        assert st2 == "UNREPRESENTABLE"

    # -- P31-UP1 regression: registry-key canonicalization -----------
    #
    # Decimal.normalize() emits EXPONENT form for multiple-of-10 factors
    # ('50.0' -> '5E+1', '10.0' -> '1E+1', '20.0' -> '2E+1') while yaml
    # stores literals ('50', '10', '20'). The lookup key must use
    # canonical_decimal() on BOTH sides so these events can reach
    # CONFIRMED at ingest.

    @staticmethod
    def _yaml_registry(tmp_path, rows):
        p = tmp_path / "ev.yaml"
        p.write_text("events:\n" + "\n".join(rows) + "\n",
                     encoding="utf-8")
        return EvidenceRegistry.from_yaml(p)

    @pytest.mark.parametrize(
        "yaml_factor,raw,cls",
        [
            ("10", "10.0", "FORWARD_SPLIT"),
            ("20", "20.0", "FORWARD_SPLIT"),
            ("50", "50.0", "FORWARD_SPLIT"),
            ("0.1", "0.1", "REVERSE_SPLIT"),
            ("0.125", "0.125", "REVERSE_SPLIT"),
            ("0.3333333333333333", "0.3333333333333333", "OTHER"),
            # non-multiples of 10 already normalized cleanly — must
            # not regress (existing CONFIRMED set)
            ("25", "25.0", "FORWARD_SPLIT"),
            ("15", "15.0", "FORWARD_SPLIT"),
            ("4", "4.0", "FORWARD_SPLIT"),
            ("1.5", "1.5", "FORWARD_SPLIT"),
            ("1.998", "1.998", "STOCK_DISTRIBUTION"),
        ],
    )
    def test_registry_factor_canonicalization(self, tmp_path,
                                              yaml_factor, raw, cls):
        reg = self._yaml_registry(tmp_path, [
            "  - ticker: T",
            "    ex_date: \"2024-06-26\"",
            f"    factor: \"{yaml_factor}\"",
            f"    canonical_event_class: {cls}",
            "    evidence_ref: ev",
        ])
        ev = ProviderEvent(ex_date=date(2024, 6, 26), factor_raw=raw,
                           provider_event_type="Stock Splits")
        ce = classify_event("T", ev, reg)
        assert ce.canonical_event_class == cls
        assert ce.classification_status == "CONFIRMED"
        assert ce.classification_evidence_ref == "ev"
        if cls in ("FORWARD_SPLIT", "REVERSE_SPLIT"):
            assert ce.share_count_factor == Decimal(raw)
            assert ce.share_factor_status == "CONFIRMED"

    def test_registry_lookup_key_form(self, tmp_path):
        """Both key sides land on the canonical no-exponent form:
        str(Decimal('50.0').normalize()) is '5E+1' — the key must be
        'T|2024-06-26|50'."""
        reg = self._yaml_registry(tmp_path, [
            "  - ticker: T",
            "    ex_date: \"2024-06-26\"",
            "    factor: \"50\"",
            "    canonical_event_class: FORWARD_SPLIT",
            "    evidence_ref: ev",
        ])
        assert str(Decimal("50.0").normalize()) == "5E+1"  # the bug
        assert "T|2024-06-26|50" in reg._entries
        hit = reg.lookup("T", date(2024, 6, 26), Decimal("5E+1"))
        assert hit is not None
        assert hit["canonical_event_class"] == "FORWARD_SPLIT"

    def test_real_evidence_yaml_multiple_of_ten(self):
        """The shipped config/event_evidence.yaml confirms all
        multiple-of-10 corpus splits (CMG-50, NVDA-10, AMZN-20, ...)."""
        from pathlib import Path

        reg = EvidenceRegistry.from_yaml(
            Path(__file__).resolve().parents[2]
            / "config" / "event_evidence.yaml"
        )
        cases = [
            ("CMG", date(2024, 6, 26), "50.0"),
            ("NVDA", date(2024, 6, 10), "10.0"),
            ("AVGO", date(2024, 7, 15), "10.0"),
            ("MSTR", date(2024, 8, 8), "10.0"),
            ("SMCI", date(2024, 10, 1), "10.0"),
            ("LRCX", date(2024, 10, 3), "10.0"),
            ("COKE", date(2025, 5, 27), "10.0"),
            ("KLAC", date(2026, 6, 12), "10.0"),
            ("AMZN", date(2022, 6, 6), "20.0"),
            ("GOOGL", date(2022, 7, 18), "20.0"),
            ("GOOG", date(2022, 7, 18), "20.0"),
            ("BRK-B", date(2010, 1, 21), "50.0"),
        ]
        for ticker, exd, raw in cases:
            ev = ProviderEvent(ex_date=exd, factor_raw=raw,
                               provider_event_type="Stock Splits")
            ce = classify_event(ticker, ev, reg)
            assert ce.canonical_event_class == "FORWARD_SPLIT", ticker
            assert ce.classification_status == "CONFIRMED", ticker


# ---------------------------------------------------------------- engine

class TestEngine:
    def test_factor_product_bounded_window(self):
        eng = _engine()
        events = [
            _ev(date(2020, 9, 1), "2"),
            _ev(date(2021, 6, 1), "10"),
        ]
        out = eng.compute(
            ticker="T", price_date=date(2020, 8, 28), source="fakeprov",
            normalized_close=50.0, events=events,
            cutoff=date(2021, 6, 2),
        )
        assert out.validation_result == "PASS"
        assert out.reconstruction_factor == 20.0
        assert out.computed_close == 1000.0
        assert out.factor_event_count == 2

    def test_ex_date_boundary_excluded(self):
        eng = _engine()
        out = eng.compute(
            ticker="T", price_date=date(2020, 9, 1), source="fakeprov",
            normalized_close=100.0, events=[_ev(date(2020, 9, 1), "2")],
            cutoff=date(2020, 9, 2),
        )
        assert out.validation_result == "PASS"
        assert out.reconstruction_factor == 1.0
        assert out.factor_event_count == 0

    def test_horizon_cutoff_excludes_post_V(self):
        eng = _engine()
        out = eng.compute(
            ticker="T", price_date=date(2020, 8, 28), source="fakeprov",
            normalized_close=50.0, events=[_ev(date(2020, 9, 5), "2")],
            cutoff=date(2020, 9, 2),  # event after V
        )
        assert out.factor_event_count == 0

    def test_unverified_event_fails_closed(self):
        eng = _engine()
        out = eng.compute(
            ticker="T", price_date=date(2020, 8, 28), source="fakeprov",
            normalized_close=50.0,
            events=[_ev(date(2020, 9, 1), "2", cls="UNKNOWN",
                        status="UNVERIFIED")],
            cutoff=date(2020, 9, 2),
        )
        assert out.validation_result == "FAIL"
        assert out.computed_close is None
        assert "UNVERIFIED_EVENT" in out.failure_reason
        assert out.failure_stage == "ELIGIBILITY"
        assert out.factor_set_hash is not None  # parseable => admitted

    def test_unqualified_class_fails_closed(self):
        eng = _engine()
        out = eng.compute(
            ticker="T", price_date=date(2020, 8, 28), source="fakeprov",
            normalized_close=50.0,
            events=[_ev(date(2020, 9, 1), "2",
                        cls="SPINOFF_DISTRIBUTION", status="CONFIRMED")],
            cutoff=date(2020, 9, 2),
        )
        assert out.validation_result == "FAIL"
        assert "UNQUALIFIED_CLASS" in out.failure_reason

    def test_unrepresentable_factor_fails_closed(self):
        eng = _engine()
        out = eng.compute(
            ticker="T", price_date=date(2020, 8, 28), source="fakeprov",
            normalized_close=50.0,
            events=[_ev(date(2020, 9, 1), None, parse="UNREPRESENTABLE")],
            cutoff=date(2020, 9, 2),
        )
        assert out.validation_result == "FAIL"
        assert "UNREPRESENTABLE_FACTOR" in out.failure_reason

    def test_arithmetic_consistency_bit_exact(self):
        eng = _engine()
        out = eng.compute(
            ticker="T", price_date=date(2020, 8, 28), source="fakeprov",
            normalized_close=50.0, events=[_ev(date(2020, 9, 1), "2")],
            cutoff=date(2020, 9, 2), stored_close=100.0,
        )
        assert out.validation_result == "PASS"
        out2 = eng.compute(
            ticker="T", price_date=date(2020, 8, 28), source="fakeprov",
            normalized_close=50.0, events=[_ev(date(2020, 9, 1), "2")],
            cutoff=date(2020, 9, 2), stored_close=99.9999,
        )
        assert out2.validation_result == "FAIL"
        assert out2.failure_stage == "ARITHMETIC"

    def test_multi_failure_stage_precedence(self):
        eng = _engine()
        out = eng.compute(
            ticker="T", price_date=date(2020, 8, 28), source="fakeprov",
            normalized_close=50.0,
            events=[
                _ev(date(2020, 9, 1), None, parse="UNREPRESENTABLE"),
                _ev(date(2020, 9, 2), "2", cls="OTHER",
                    status="CONFIRMED"),
            ],
            cutoff=date(2020, 9, 3),
        )
        assert out.failure_stage == "ELIGIBILITY"
        reasons = out.failure_reason.split(",")
        assert reasons == sorted(set(reasons))


# ---------------------------------------------------------------- store

@pytest.fixture
def mdb(tmp_path):
    from stock_fundamental.storage.duckdb import DuckDBManager

    return DuckDBManager(tmp_path / "t.duckdb")


def _price_row(**over):
    row = {
        "ticker": "T", "price_date": date(2020, 8, 28),
        "close": 100.0, "normalized_close": 50.0,
        "split_adj_close": None, "adj_close": 50.0, "volume": 1e6,
        "price_currency": "USD", "close_basis": "RECONSTRUCTED_RAW",
        "reconstruction_status": "VALID", "price_status": "OK",
        "reconstruction_factor": 2.0, "factor_event_count": 1,
        "normalization_cutoff": date(2020, 9, 2),
        "factor_set_hash": "h" * 64,
        "reconstruction_version": "reconstruction-v1",
        "reconstruction_policy_version": "reconstruction-policy-v1",
        "reconstruction_policy_hash": "p" * 64,
        "source": "fakeprov", "provider_version": "0.1",
        "provider_symbol": "T", "retrieved_at": datetime(2020, 9, 3),
    }
    row.update(over)
    return row


class TestStore:
    def test_state_matrix_unavailable_null_close(self, mdb):
        st = MarketPriceStore(mdb, "fakeprov")
        good, rej = st.validate_rows(
            [_price_row(close=None,
                        reconstruction_status="UNAVAILABLE",
                        factor_set_hash=None,
                        reconstruction_policy_hash=None,
                        reconstruction_policy_version=None)],
            date(2020, 8, 1), date(2020, 9, 2),
        )
        assert len(good) == 1
        good, rej = st.validate_rows(
            [_price_row(close=100.0,
                        reconstruction_status="UNAVAILABLE")],
            date(2020, 8, 1), date(2020, 9, 2),
        )
        assert rej["state_matrix_violation"] == 1

    def test_valid_requires_hash_chain(self, mdb):
        st = MarketPriceStore(mdb, "fakeprov")
        _, rej = st.validate_rows(
            [_price_row(factor_set_hash=None)],
            date(2020, 8, 1), date(2020, 9, 2),
        )
        assert rej["state_matrix_violation"] == 1

    def test_raw_row_recon_fields_null(self, mdb):
        st = MarketPriceStore(mdb, "fakeprov")
        row = _price_row(
            close_basis="RAW", reconstruction_status="NOT_REQUIRED",
            normalized_close=None, reconstruction_factor=None,
            factor_event_count=None, factor_set_hash=None,
            reconstruction_version=None,
            reconstruction_policy_version=None,
            reconstruction_policy_hash=None, normalization_cutoff=None,
        )
        good, rej = st.validate_rows(
            [row], date(2020, 8, 1), date(2020, 9, 2)
        )
        assert len(good) == 1
        row["reconstruction_factor"] = 2.0
        _, rej = st.validate_rows(
            [row], date(2020, 8, 1), date(2020, 9, 2)
        )
        assert rej["state_matrix_violation"] == 1

    def test_upsert_idempotent_and_pit(self, mdb):
        st = MarketPriceStore(mdb, "fakeprov")
        r1 = _price_row()
        r2 = _price_row(price_date=date(2020, 8, 31), close=98.0)
        st.upsert_prices([r1, r2])
        st.upsert_prices([r1])  # idempotent re-upsert
        assert mdb.query_df(
            "SELECT COUNT(*) n FROM market_prices"
        ).iloc[0]["n"] == 2
        pit = st.price_row_asof("T", date(2020, 8, 30), "fakeprov")
        assert pit["price_date"].date() == date(2020, 8, 28)
        # source isolation — a different source sees nothing
        assert st.price_row_asof("T", date(2020, 9, 1), "other") is None

    def test_immutable_factor_set_equality(self, mdb):
        st = MarketPriceStore(mdb, "fakeprov")
        row = {
            "factor_set_hash": "ab" * 32, "canonical_payload": "{}",
            "ticker": "T", "source": "fakeprov", "provider_version": "0.1",
            "reconstruction_version": "rv",
            "normalization_cutoff": date(2020, 1, 1),
            "created_at": datetime(2020, 1, 2),
        }
        st.ensure_factor_set(row)
        st.ensure_factor_set(dict(row))  # identical re-encounter: no-op
        bad = dict(row, canonical_payload="DIFFERENT")
        with pytest.raises(ValueError):
            st.ensure_factor_set(bad)

    def test_qualification_pair_immutability(self, mdb):
        st = MarketPriceStore(mdb, "fakeprov")
        st.record_qualification("fs", "ph", "PASS", "ev",
                                datetime(2020, 1, 1))
        st.record_qualification("fs", "ph", "PASS", "ev",
                                datetime(2020, 1, 2))  # no-op
        with pytest.raises(ValueError):
            st.record_qualification("fs", "ph", "FAIL", "ev",
                                    datetime(2020, 1, 3))

    def test_qualification_is_eligibility_only(self):
        """Pair-level qualification must exclude row-arithmetic —
        stored_close/normalized_close are not factor-set payload inputs,
        so an ARITHMETIC_INCONSISTENT row cannot write a FAIL pair that
        would conflict with the set's eligibility-PASS."""
        eng = _engine()
        out = eng.compute(
            ticker="T", price_date=date(2020, 8, 28), source="fakeprov",
            normalized_close=50.0, events=[_ev(date(2020, 9, 1), "2")],
            cutoff=date(2020, 9, 2), stored_close=99.9999,
        )
        assert out.validation_result == "FAIL"
        assert "ARITHMETIC_INCONSISTENT" in out.failure_reason
        assert out.qualification_result == "PASS"

    def test_immutable_stores_no_mutation_path(self):
        """The production write path must contain no DELETE/UPDATE
        against the INSERT-ONLY stores (factor sets, policies,
        qualification history). Source-scan — the frozen contract."""
        import re
        from pathlib import Path

        pkg = (
            Path(__file__).resolve().parents[2]
            / "src" / "stock_fundamental"
        )
        immutable = (
            "market_factor_sets",
            "market_reconstruction_policies",
            "reconstruction_qualification_history",
        )
        pat = re.compile(
            r"(DELETE\s+FROM|UPDATE)\s+(?P<t>\w+)", re.IGNORECASE
        )
        offenders = []
        for f in pkg.rglob("*.py"):
            for m in pat.finditer(f.read_text(encoding="utf-8")):
                if m.group("t").lower() in immutable:
                    offenders.append(f"{f.name}: {m.group(0)}")
        assert offenders == []


# ---------------------------------------------------------------- events

class TestEvents:
    def test_ingest_insert_update_remove(self, mdb):
        reg = REGISTRY
        es = MarketEventStore(mdb, reg)
        now = datetime(2020, 9, 3)
        s1 = es.ingest_stream("TEST", "fakeprov", [SPLIT], now)
        assert s1["events_active"] == 1
        # identical re-ingest: stable lineage, no churn
        s2 = es.ingest_stream("TEST", "fakeprov", [SPLIT],
                              datetime(2020, 9, 4))
        assert s2["changes"] == []
        assert s2["events_active"] == 1
        # factor correction: same ex_date -> UPDATED tombstone
        corrected = ProviderEvent(ex_date=date(2020, 9, 1),
                                  factor_raw="4.0",
                                  provider_event_type="Stock Splits")
        s3 = es.ingest_stream("TEST", "fakeprov", [corrected],
                              datetime(2020, 9, 5))
        kinds = [c["kind"] for c in s3["changes"]]
        assert "updated" in kinds
        hist = mdb.query_df(
            "SELECT history_action FROM market_corporate_action_history "
            "ORDER BY recorded_at"
        )["history_action"].tolist()
        assert "OBSERVED" in hist and "UPDATED" in hist
        # removal: event absent from stream -> tombstone REMOVED
        s4 = es.ingest_stream("TEST", "fakeprov", [],
                              datetime(2020, 9, 6))
        assert s4["removed"] == 1
        assert s4["events_active"] == 0

    def test_ambiguous_correspondence_flagged(self, mdb):
        es = MarketEventStore(mdb, REGISTRY)
        now = datetime(2020, 9, 3)
        es.ingest_stream("TEST", "fakeprov", [SPLIT], now)
        # a second stream event on the same date with a different factor
        # plus the original — unique correspondence impossible
        dup = ProviderEvent(ex_date=date(2020, 9, 1), factor_raw="4.0",
                            provider_event_type="Stock Splits")
        s = es.ingest_stream("TEST", "fakeprov", [SPLIT, dup],
                             datetime(2020, 9, 4))
        assert s["ambiguous_correspondence"]


# ---------------------------------------------------------------- runner

class TestRunner:
    def _run(self, db, provider, tickers=("TEST",)):
        return run_prices(
            db=db, config=_md(provider="yfinance"), tickers=list(tickers),
            start=date(2020, 8, 1), end=date(2020, 9, 2),
            registry=REGISTRY, clock=lambda: date(2020, 9, 3),
            provider=provider,
        )

    def test_fetch_reconstruct_persist(self, mdb):
        rep = self._run(mdb, FakeProvider(bars=BARS, events=[SPLIT]))
        assert rep["covered"] == 1
        rows = mdb.query_df(
            "SELECT price_date, close, reconstruction_status, "
            "reconstruction_factor FROM market_prices ORDER BY price_date"
        )
        closes = rows["close"].tolist()
        assert closes == [100.0, 98.0, 100.0]
        assert set(rows["reconstruction_status"]) == {"VALID"}

    def test_completed_bars_excludes_today(self, mdb):
        bars = pd.concat(
            [BARS, pd.DataFrame({
                "price_date": [date(2020, 9, 3)],
                "normalized_close": [101.0], "adj_close": [101.0],
                "volume": [1e6],
            })]
        )
        rep = self._run(mdb, FakeProvider(bars=bars, events=[SPLIT]))
        n = mdb.query_df("SELECT COUNT(*) n FROM market_prices").iloc[0]["n"]
        assert n == 3  # clock() = 2020-09-03 excluded

    def test_systemic_probe_aborts(self, mdb):
        calls = []
        prov = FakeProvider(
            exc=lambda t: ProviderSystemicError("down"), calls=calls
        )
        md = _md()
        tickers = [f"T{i}" for i in range(30)]
        with pytest.raises(ProviderOutageError, match="5 consecutive"):
            run_prices(
                db=mdb, config=md, tickers=tickers,
                start=date(2020, 8, 1), end=date(2020, 9, 2),
                registry=REGISTRY, clock=lambda: date(2020, 9, 3),
                provider=prov,
            )
        # Fetch-pool prefetch submits every ticker up front; the abort
        # still trips when the 5th consecutive systemic error is
        # processed in ticker order (see "5 consecutive" above).
        assert len(calls) == len(tickers)

    def test_failure_rate_abort(self, mdb):
        def exc(t):
            if t.startswith("BAD"):
                return TickerFetchError("bad ticker")
            return ProviderSystemicError("nope")

        prov = FakeProvider(exc=exc)
        md = _md()
        tickers = ["OK", "BAD1", "OK", "BAD2"] * 10  # 50% failures
        with pytest.raises(ProviderOutageError):
            run_prices(
                db=mdb, config=md, tickers=tickers,
                start=date(2020, 8, 1), end=date(2020, 9, 2),
                registry=REGISTRY, clock=lambda: date(2020, 9, 3),
                provider=prov,
            )

    def test_systemic_counter_resets(self, mdb):
        seq = {"n": 0}

        def exc(t):
            seq["n"] += 1
            # 4 systemic (below probe 5), then success, then more
            if t.startswith("SYS"):
                return ProviderSystemicError("x")
            return None

        class P(FakeProvider):
            def fetch_history(self, ticker, start, end):
                e = exc(ticker)
                if e:
                    raise e
                return super().fetch_history(ticker, start, end)

        prov = P()
        tickers = [f"SYS{i}" for i in range(4)] + ["OK1"] + \
            [f"SYSa{i}" for i in range(4)] + ["OK2"]
        rep = run_prices(
            db=mdb, config=_md(), tickers=tickers,
            start=date(2020, 8, 1), end=date(2020, 9, 2),
            registry=REGISTRY, clock=lambda: date(2020, 9, 3),
            provider=prov,
        )
        assert rep["covered"] == 2 and rep["failed"] == 8

    def test_missing_ticker_is_coverage_not_outage(self, mdb):
        prov = FakeProvider(bars=pd.DataFrame(
            columns=["price_date", "normalized_close", "adj_close",
                     "volume"]
        ))
        rep = self._run(mdb, prov)
        assert rep["missing_tickers"] == ["TEST"]
        assert rep["failed"] == 0


# ------------------------------------------------------- fetch pool

class TestParallelFetch:
    """The bounded fetch pool must be observationally identical to the
    serial path: same persisted rows, same counters, same abort
    semantics — only the network fetches run concurrently."""

    def _run(self, db, provider, tickers, workers):
        return run_prices(
            db=db, config=_md(provider="yfinance"), tickers=list(tickers),
            start=date(2020, 8, 1), end=date(2020, 9, 2),
            registry=REGISTRY, clock=lambda: date(2020, 9, 3),
            provider=provider, fetch_workers=workers,
        )

    def test_parallel_parity_with_serial(self, tmp_path):
        """workers=1 vs workers=8: identical report + persisted rows."""
        from stock_fundamental.storage.duckdb import DuckDBManager

        tickers = [f"T{i}" for i in range(8)]
        reports, frames = [], []
        for workers in (1, 8):
            db = DuckDBManager(tmp_path / f"w{workers}.duckdb")
            rep = self._run(
                db, FakeProvider(bars=BARS, events=[SPLIT]),
                tickers, workers,
            )
            reports.append(rep)
            prices = db.query_df(
                "SELECT * FROM market_prices ORDER BY ticker, price_date"
            ).drop(columns=["retrieved_at"])
            hist = db.query_df(
                "SELECT * FROM market_price_reconstruction_history "
                "ORDER BY ticker, price_date"
            ).drop(columns=["computed_at"])
            frames.append((prices, hist))
            db.close()
        assert reports[0] == reports[1]
        pd.testing.assert_frame_equal(frames[0][0], frames[1][0])
        pd.testing.assert_frame_equal(frames[0][1], frames[1][1])

    def test_persistence_serialized_in_ticker_order(
        self, mdb, monkeypatch
    ):
        """Out-of-order fetch completion must NOT reorder persistence:
        upserts stay serialized on the main thread in ticker order."""
        import threading
        import time

        tickers = [f"T{i}" for i in range(6)]
        # Later tickers finish first — completion order is reversed
        # relative to submission order.
        delay = {t: (len(tickers) - 1 - i) * 0.05
                 for i, t in enumerate(tickers)}
        threads = []

        class SlowProvider(FakeProvider):
            def fetch_history(self, ticker, start, end):
                threads.append(threading.current_thread().name)
                time.sleep(delay[ticker])
                return super().fetch_history(ticker, start, end)

        upsert_order = []
        orig = MarketPriceStore.upsert_prices

        def spy(self, rows):
            # one entry per ticker (BARS carries several rows each)
            upsert_order.extend(
                dict.fromkeys(r["ticker"] for r in rows)
            )
            return orig(self, rows)

        monkeypatch.setattr(MarketPriceStore, "upsert_prices", spy)
        rep = self._run(mdb, SlowProvider(bars=BARS), tickers, workers=4)
        assert rep["covered"] == len(tickers)
        assert upsert_order == tickers  # deterministic ticker order
        assert len(set(threads)) > 1  # fetches really ran on workers

    def test_worker_exceptions_keep_serial_semantics(self, mdb):
        """A mix of systemic + ticker errors applied in ticker order:
        identical counters to the serial path."""
        def exc(t):
            if t.startswith("SYS"):
                return ProviderSystemicError("down")
            if t.startswith("BAD"):
                return TickerFetchError("bad")
            return None

        class P(FakeProvider):
            def fetch_history(self, ticker, start, end):
                e = exc(ticker)
                if e:
                    raise e
                return super().fetch_history(ticker, start, end)

        # 4 systemic (< probe 5), success resets, then a ticker error
        tickers = [f"SYS{i}" for i in range(4)] + ["OK1", "BAD1", "OK2"]
        rep = self._run(mdb, P(), tickers, workers=4)
        assert rep["covered"] == 2
        assert rep["failed"] == 5
        assert rep["attempted"] == 7

    def test_config_fetch_workers_sizes_pool(self, mdb, monkeypatch):
        """market_data.fetch_workers sizes the pool when the run_prices
        kwarg is absent; the kwarg still overrides the config value."""
        import stock_fundamental.marketdata.runner as runner_mod

        seen: list[int] = []
        orig = runner_mod.ThreadPoolExecutor

        class Spy(orig):
            def __init__(self, *a, **kw):
                seen.append(kw["max_workers"])
                super().__init__(*a, **kw)

        monkeypatch.setattr(runner_mod, "ThreadPoolExecutor", Spy)
        tickers = ["T0", "T1"]
        # No kwarg -> config value (3) sizes the pool.
        run_prices(
            db=mdb, config=_md(provider="yfinance", fetch_workers=3),
            tickers=tickers, start=date(2020, 8, 1), end=date(2020, 9, 2),
            registry=REGISTRY, clock=lambda: date(2020, 9, 3),
            provider=FakeProvider(bars=BARS),
        )
        # kwarg -> overrides the config value (3) with 2.
        run_prices(
            db=mdb, config=_md(provider="yfinance", fetch_workers=3),
            tickers=tickers, start=date(2020, 8, 1), end=date(2020, 9, 2),
            registry=REGISTRY, clock=lambda: date(2020, 9, 3),
            provider=FakeProvider(bars=BARS), fetch_workers=2,
        )
        assert seen == [3, 2]

    def test_keyboard_interrupt_not_deferred(self, mdb):
        """A non-Exception BaseException from a worker must escape the
        collect phase immediately — it is NOT captured for the deferred
        ticker-order re-raise, so earlier tickers are never processed
        or persisted before the interrupt propagates."""
        class KIProvider(FakeProvider):
            def fetch_history(self, ticker, start, end):
                if ticker == "T2":
                    raise KeyboardInterrupt
                return super().fetch_history(ticker, start, end)

        with pytest.raises(KeyboardInterrupt):
            run_prices(
                db=mdb, config=_md(provider="yfinance"),
                tickers=["T1", "T2"], start=date(2020, 8, 1),
                end=date(2020, 9, 2), registry=REGISTRY,
                clock=lambda: date(2020, 9, 3),
                provider=KIProvider(bars=BARS), fetch_workers=2,
            )
        # T1's fetch completed but its result was never processed —
        # under the old BaseException catch the interrupt was deferred
        # until index-1 processing and T1 would have been persisted.
        assert mdb.query_df(
            "SELECT COUNT(*) c FROM market_prices"
        ).iloc[0]["c"] == 0


# ----------------------------------------------------- rate limiter

class TestRateLimiterThreadSafety:
    def test_acquire_serialized_across_threads(self):
        """N threads x M acquires on one shared limiter must respect the
        global rate: K acquires span at least (K-1)*min_interval."""
        import threading
        import time

        from stock_fundamental.sec.client import RateLimiter

        n_threads, per_thread = 4, 15
        lim = RateLimiter(requests_per_second=500.0)  # 2 ms interval
        barrier = threading.Barrier(n_threads)
        starts, ends = [], []

        def work():
            barrier.wait()
            starts.append(time.monotonic())
            for _ in range(per_thread):
                lim.acquire()
            ends.append(time.monotonic())

        ts = [
            threading.Thread(target=work) for _ in range(n_threads)
        ]
        for t in ts:
            t.start()
        for t in ts:
            t.join()

        total = n_threads * per_thread
        span = max(ends) - min(starts)
        # 10% tolerance absorbs clock/scheduling jitter; an UNLOCKED
        # limiter would let the 4 threads race through in ~1/4 the time.
        assert span >= (total - 1) * lim.min_interval * 0.9


# ---------------------------------------------------------------- config

class TestConfig:
    def test_bad_provider_rejected(self):
        with pytest.raises(Exception):
            _md(provider="not-a-provider")

    def test_qualified_class_needs_policy(self):
        # a qualified class without a classes entry fails

        bad = dict(
            provider="yfinance", history_years=12,
            max_price_lag_days=7, provider_timeout_s=10,
            upsert_chunk_rows=1000, progress_every_tickers=50,
            outage_probe_n=5, outage_min_attempts=20,
            max_failure_rate=0.10,
            rate_limit=dict(requests_per_second=4, max_retries=3,
                            backoff_seconds=2),
            reconstruction=dict(
                reconstruction_version="rv",
                eligibility_rule_version="e",
                qualified_classes=["SPINOFF_DISTRIBUTION"],
                classes={},
            ),
        )
        with pytest.raises(Exception):
            MarketDataConfig(**bad)

    def test_boundary_domains(self):
        with pytest.raises(Exception):
            _md(max_failure_rate=1.0)
        with pytest.raises(Exception):
            _md(outage_probe_n=0)
        with pytest.raises(Exception):
            _md(history_years=0)

    def test_real_config_loads(self):
        from stock_fundamental.config.loader import load_app_config
        from pathlib import Path

        cfg = load_app_config(
            Path(__file__).resolve().parents[2]
            / "config" / "config.yaml"
        )
        assert cfg.market_data.provider == "yfinance"
        assert cfg.market_data.reconstruction.qualified_classes == [
            "FORWARD_SPLIT", "REVERSE_SPLIT"
        ]
