"""PERF-T8 — MarketPriceStore.price_rows_asof batch PIT lookup.

Asserts the set-based QUALIFY query is row-for-row identical to the
per-ticker price_row_asof path across duplicate dates, source-filtered
ties, NULL-close rows, post-asof-only rows and missing tickers, and
that compute_valuation output is unchanged under the batch wiring.
"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

from stock_fundamental.marketdata.store import MarketPriceStore

ASOF = date(2020, 9, 2)
ALL = ["T1", "T2", "T3", "T4", "T5", "T6", "GHOST"]


@pytest.fixture
def mdb(tmp_path):
    from stock_fundamental.storage.duckdb import DuckDBManager

    db = DuckDBManager(tmp_path / "t.duckdb")
    yield db
    db.close()


def _price_row(**over):
    row = {
        "ticker": "T", "price_date": date(2020, 8, 31),
        "close": 98.0, "normalized_close": 49.0,
        "split_adj_close": None, "adj_close": 49.0, "volume": 1e6,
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


def _seed(store: MarketPriceStore) -> None:
    store.upsert_prices([
        # T1: two fakeprov rows (8/28, 8/31) plus a NEWER row from
        # another source (9/01) that the source filter must exclude —
        # a naive max(price_date) would pick it.
        _price_row(ticker="T1", price_date=date(2020, 8, 28), close=100.0),
        _price_row(ticker="T1", price_date=date(2020, 8, 31), close=98.0),
        _price_row(ticker="T1", price_date=date(2020, 9, 1), close=999.0,
                   source="other"),
        # T2: identical max price_date in both sources — a true tie on
        # the ORDER BY term, resolved only by the source predicate.
        _price_row(ticker="T2", price_date=date(2020, 8, 31), close=50.0),
        _price_row(ticker="T2", price_date=date(2020, 8, 31), close=999.0,
                   source="other"),
        # T3: only a post-asof row -> no qualifying row.
        _price_row(ticker="T3", price_date=date(2020, 9, 5), close=10.0),
        # T4: only a foreign-source row -> no qualifying row for fakeprov.
        _price_row(ticker="T4", price_date=date(2020, 8, 31), close=20.0,
                   source="other"),
        # T5: UNAVAILABLE reconstruction — NULL close must round-trip
        # through the batch path exactly like the scalar path.
        _price_row(ticker="T5", price_date=date(2020, 8, 31), close=None,
                   normalized_close=None, adj_close=None,
                   reconstruction_status="UNAVAILABLE",
                   reconstruction_factor=None, factor_event_count=None,
                   normalization_cutoff=None, factor_set_hash=None,
                   reconstruction_version=None,
                   reconstruction_policy_version=None,
                   reconstruction_policy_hash=None),
        # T6: duplicate dates shared with T1 — partitions must not bleed.
        _price_row(ticker="T6", price_date=date(2020, 8, 28), close=7.0),
        _price_row(ticker="T6", price_date=date(2020, 8, 31), close=8.0),
        # GHOST: no rows at all.
    ])


def _norm_row(d: dict | None) -> dict | None:
    """Normalize a fetched row dict for equality: SQL NULL -> NaN and
    TIMESTAMP -> Timestamp must not defeat ==."""
    if d is None:
        return None
    out = {}
    for k, v in d.items():
        try:
            if pd.isna(v):
                out[k] = None
                continue
        except (TypeError, ValueError):
            pass
        out[k] = v
    return out


class TestPriceRowsAsof:
    def test_batch_matches_per_ticker(self, mdb):
        st = MarketPriceStore(mdb, "fakeprov")
        _seed(st)
        batch = st.price_rows_asof(ALL, ASOF, "fakeprov")
        for t in ALL:
            single = st.price_row_asof(t, ASOF, "fakeprov")
            assert _norm_row(batch.get(t)) == _norm_row(single), t
        # spot-check the tricky cases
        assert batch["T1"]["price_date"].date() == date(2020, 8, 31)
        assert batch["T1"]["close"] == 98.0      # not the 9/01 other row
        assert batch["T2"]["close"] == 50.0      # source-filtered tie
        assert batch["T6"]["close"] == 8.0       # partition isolation
        assert batch["T5"]["close"] is None or pd.isna(batch["T5"]["close"])
        for t in ("T3", "T4", "GHOST"):
            assert t not in batch

    def test_batch_issues_one_query(self, mdb, monkeypatch):
        st = MarketPriceStore(mdb, "fakeprov")
        _seed(st)
        calls: list[str] = []
        orig = mdb.query_df

        def spy(sql, params=None):
            calls.append(sql)
            return orig(sql, params)

        monkeypatch.setattr(mdb, "query_df", spy)
        st.price_rows_asof(ALL, ASOF, "fakeprov")
        assert len(calls) == 1
        assert "QUALIFY" in calls[0]

        calls.clear()
        for t in ALL:
            st.price_row_asof(t, ASOF, "fakeprov")
        assert len(calls) == len(ALL)  # the 1-per-ticker cost this replaces

    def test_default_source_and_empty(self, mdb):
        st = MarketPriceStore(mdb, "fakeprov")
        _seed(st)
        assert st.price_rows_asof([], ASOF) == {}
        default = st.price_rows_asof(["T1", "T4"], ASOF)  # active_source
        assert _norm_row(default.get("T1")) == _norm_row(
            st.price_row_asof("T1", ASOF)
        )
        assert "T4" not in default


class _PerTickerOnly:
    """Wraps MarketPriceStore exposing ONLY price_row_asof — forces
    compute_valuation's per-ticker fallback path."""

    def __init__(self, store: MarketPriceStore):
        self._store = store
        self.calls: list[str] = []

    def price_row_asof(self, ticker, asof, source=None):
        self.calls.append(ticker)
        return self._store.price_row_asof(ticker, asof, source)


def test_compute_valuation_batch_vs_per_ticker_parity(mdb):
    """End-to-end: compute_valuation over a real DuckDB must produce an
    identical frame whether the engine batch-fetches price rows or
    walks the per-ticker path (OK / STALE / MISSING branches all hit)."""
    from stock_fundamental.valuation.engine import compute_valuation

    for t, cik in (("AAA", "0001"), ("BBB", "0002"), ("NOP", "0003")):
        mdb.execute(
            "INSERT INTO companies (cik, ticker, company_name) "
            "VALUES (?,?,?)",
            [cik, t, t],
        )
    st = MarketPriceStore(mdb, "fakeprov")
    st.upsert_prices([
        _price_row(ticker="AAA", price_date=date(2020, 8, 31), close=98.0),
        # newer foreign-source row — batch must not leak it into AAA
        _price_row(ticker="AAA", price_date=date(2020, 9, 1), close=999.0,
                   source="other"),
        # stale (asof - 8/20 = 13d > 7d default lag)
        _price_row(ticker="BBB", price_date=date(2020, 8, 20), close=5.0),
        # NOP: no rows -> MISSING
    ])

    batch_df = compute_valuation(mdb, ASOF, "fakeprov")

    per = _PerTickerOnly(MarketPriceStore(mdb, "fakeprov"))
    single_df = compute_valuation(mdb, ASOF, "fakeprov", price_store=per)
    assert per.calls  # fallback path genuinely queried per ticker

    pd.testing.assert_frame_equal(batch_df, single_df)
    statuses = dict(zip(batch_df["ticker"], batch_df["price_status"]))
    assert statuses == {"AAA": "OK", "BBB": "STALE", "NOP": "MISSING"}
