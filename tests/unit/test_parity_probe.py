"""PERF-T5 — delta-vs-full-window parity probe tests.

All cases run the real ``run_prices`` twice (delta path vs wiped-coverage
full-window rebuild) through ``scripts/prices_parity_probe.py`` on temp
copies of a seeded DuckDB — FakeProvider-driven, no network.

Cases:
1. identical outputs from delta vs full windows (canonical close,
   reconstruction_status, factor_set_hash, PIT fields);
2. an injected retro-correction inside the 14d overlap IS repaired by
   the delta path — parity holds;
3. a CONFIRMED event-factor revision flips dependent rows to
   UNAVAILABLE in delta while the full rebuild republishes them VALID —
   the probe must flag the divergence (repair channel is the weekly
   ``prices --revalidate`` backstop, not the delta tail);
4. a hole behind ``last_d - 14d`` stays absent in delta — documented
   known-limit, asserted explicitly so reviewers see the boundary is
   intentional, not silent;
5. the source DB is never mutated;
6. a locked source fails with a clear single-writer message.
"""
from __future__ import annotations

import hashlib
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import prices_parity_probe as probe  # noqa: E402

from stock_fundamental.config.models import MarketDataConfig  # noqa: E402
from stock_fundamental.marketdata.classify import (  # noqa: E402
    EvidenceRegistry,
)
from stock_fundamental.marketdata.provider import (  # noqa: E402
    PriceFetchResult,
    PriceSemantics,
    ProviderEvent,
)
from stock_fundamental.marketdata.runner import run_prices  # noqa: E402
from stock_fundamental.storage.duckdb import DuckDBManager  # noqa: E402


START = date(2020, 8, 1)
ASOF = date(2020, 9, 19)          # run date; bars on/after this are excluded
CUTOFF = date(2020, 12, 31)       # replay normalization horizon V
# last stored date for a ticker with a 2020-09-18 bar -> delta overlap
# start = 2020-09-18 - 14d = 2020-09-04
EXPECTED_DELTA_START = date(2020, 9, 4)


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


def _reg(*keys):
    """Registry entries: keys like 'SPL|2020-09-01|2' -> CONFIRMED split."""
    return EvidenceRegistry(
        {
            k: {
                "canonical_event_class": "FORWARD_SPLIT",
                "evidence_ref": f"ev-{k}",
            }
            for k in keys
        }
    )


def _bars(dates_nc):
    return pd.DataFrame(
        {
            "price_date": [d for d, _ in dates_nc],
            "normalized_close": [float(nc) for _, nc in dates_nc],
            "adj_close": [float(nc) for _, nc in dates_nc],
            "volume": [1e6] * len(dates_nc),
        }
    )


class WindowedProvider:
    """FakeProvider that honours the requested [start, end) window —
    this is what lets the probe observe the delta fetch restriction;
    a provider that ignores `start` would mask it."""

    name = "fakeprov"
    provider_version = "0.1"
    reconstruction_version = "reconstruction-v1"
    semantics = PriceSemantics(
        close="reconstructed_raw",
        close_basis="RECONSTRUCTED_RAW",
        normalized_close="split_normalized",
    )

    def __init__(self, bars, events=None, cutoff=CUTOFF):
        self._bars = bars          # {ticker: DataFrame}
        self._events = events or {}  # {ticker: [ProviderEvent]}
        self._cutoff = cutoff
        self.calls = []            # [(ticker, start, end)]

    def fetch_history(self, ticker, start, end):
        self.calls.append((ticker, start, end))
        df = self._bars.get(ticker)
        if df is None:
            bars = pd.DataFrame(
                columns=["price_date", "normalized_close", "adj_close", "volume"]
            )
        else:
            mask = (df["price_date"] >= start) & (df["price_date"] < end)
            bars = df.loc[mask].reset_index(drop=True)
        return PriceFetchResult(
            bars=bars,
            events=list(self._events.get(ticker, [])),
            normalization_cutoff=self._cutoff,
            provider_symbol=ticker,
            currency="USD",
        )


SPLIT = ProviderEvent(
    ex_date=date(2020, 9, 1), factor_raw="2.0",
    provider_event_type="Stock Splits",
)
UNVERIFIED = ProviderEvent(
    ex_date=date(2020, 9, 10), factor_raw="3.0",
    provider_event_type="Stock Splits",
)

# pre-split dates (all < expected delta start 2020-09-04) + post dates
SPL_PRE = [(date(2020, 8, d), 50.0) for d in
           (10, 12, 14, 17, 19, 21, 24, 26, 28, 31)]
SPL_POST = [(date(2020, 9, d), 100.0) for d in (1, 3, 8, 10, 15, 18)]
UNAV_DATES = [(date(2020, 9, d), 50.0) for d in (1, 8, 15, 18)]
RCNT_DATES = [(date(2020, 9, d), 25.0) for d in (8, 15, 18)]


def _universe(split_factor="2.0"):
    split_ev = ProviderEvent(
        ex_date=date(2020, 9, 1), factor_raw=split_factor,
        provider_event_type="Stock Splits",
    )
    bars = {
        "SPL": _bars(SPL_PRE + SPL_POST),
        "DIVY": _bars(SPL_PRE + SPL_POST),
        "UNAV": _bars(UNAV_DATES),
        "RCNT": _bars(RCNT_DATES),
    }
    events = {"SPL": [split_ev], "UNAV": [UNVERIFIED]}
    return bars, events


def _seed(path: Path, provider, tickers, md, reg,
          start=START, end=ASOF, asof=ASOF):
    db = DuckDBManager(path)
    try:
        run_prices(
            db=db, config=md, tickers=list(tickers), start=start, end=end,
            registry=reg, clock=lambda: asof, provider=provider,
        )
    finally:
        db.close()


def _rows(db_path: Path, ticker: str) -> pd.DataFrame:
    db = DuckDBManager(db_path)
    try:
        df = db.query_df(
            "SELECT * FROM market_prices WHERE ticker=? ORDER BY price_date",
            [ticker],
        )
    finally:
        db.close()
    df["price_date"] = pd.to_datetime(df["price_date"]).dt.date
    return df


def _seed_all(tmp_path, tickers=("SPL", "DIVY", "UNAV", "RCNT"),
              split_factor="2.0", reg=None):
    reg = reg or _reg("SPL|2020-09-01|2", "SPL|2020-09-01|4")
    bars, events = _universe(split_factor)
    seed_path = tmp_path / "seed.duckdb"
    _seed(seed_path, WindowedProvider(bars, events), tickers, _md(), reg)
    return seed_path, reg


# ---------------------------------------------------------------- parity


class TestParityProbe:
    def test_delta_full_parity_identical_outputs(self, tmp_path):
        seed_path, reg = _seed_all(tmp_path)
        bars, events = _universe()
        prov = WindowedProvider(bars, events)

        rep = probe.run_parity_probe(
            db_path=seed_path, config=_md(), registry=reg,
            tickers=["SPL", "DIVY", "UNAV", "RCNT"], asof=ASOF,
            provider=prov, workdir=tmp_path / "work",
        )

        assert rep["parity"] is True
        assert rep["divergences"] == []
        assert rep["missing_in_delta"] == []
        assert rep["missing_in_full"] == []
        assert rep["rows_compared"] == 16 + 16 + 4 + 3
        assert rep["history"]["outcome_subset_ok"] is True
        assert rep["history"]["keys_subset_ok"] is True
        assert rep["fundamental_metrics_mismatch"] == {}

        # the delta run must actually have restricted its fetch windows
        # (last_d 2020-09-18 -> eff_start 2020-09-04), while the full
        # rebuild requested the global history start — both recorded.
        full_start = ASOF.replace(year=ASOF.year - 12)
        delta_calls = [c for c in prov.calls if c[1] == EXPECTED_DELTA_START]
        full_calls = [c for c in prov.calls if c[1] == full_start]
        assert len(delta_calls) == 4 and len(full_calls) == 4
        assert {c[0] for c in delta_calls} == {"SPL", "DIVY", "UNAV", "RCNT"}

        # spot-check reconstructed values survived both paths
        rows = _rows(tmp_path / "work" / "parity_delta.duckdb", "SPL")
        pre = rows[rows["price_date"] < date(2020, 9, 1)]
        assert set(pre["reconstruction_status"]) == {"VALID"}
        assert set(pre["close"]) == {100.0}          # 50 * factor 2
        assert set(pre["reconstruction_factor"]) == {2.0}
        unav = _rows(tmp_path / "work" / "parity_delta.duckdb", "UNAV")
        assert (unav["reconstruction_status"] == "UNAVAILABLE").any()

    def test_retro_correction_inside_overlap_repaired(self, tmp_path):
        seed_path, reg = _seed_all(tmp_path)
        # provider now emits a corrected bar inside the 14d overlap
        # (2020-09-15 >= 2020-09-04): normalized_close 100 -> 110.
        bars, events = _universe()
        spl = bars["SPL"].copy()
        spl.loc[spl["price_date"] == date(2020, 9, 15),
                "normalized_close"] = 110.0
        spl.loc[spl["price_date"] == date(2020, 9, 15),
                "adj_close"] = 110.0
        bars["SPL"] = spl
        prov = WindowedProvider(bars, events)

        rep = probe.run_parity_probe(
            db_path=seed_path, config=_md(), registry=reg,
            tickers=["SPL", "DIVY", "UNAV", "RCNT"], asof=ASOF,
            provider=prov, workdir=tmp_path / "work",
        )

        assert rep["parity"] is True
        assert rep["divergences"] == []
        # the correction actually flowed through the delta path —
        # not just identical stale state on both sides
        seed_row = _rows(seed_path, "SPL")
        seed_row = seed_row[seed_row["price_date"] == date(2020, 9, 15)]
        assert seed_row.iloc[0]["normalized_close"] == 100.0
        delta_row = _rows(tmp_path / "work" / "parity_delta.duckdb", "SPL")
        delta_row = delta_row[
            delta_row["price_date"] == date(2020, 9, 15)
        ]
        assert delta_row.iloc[0]["normalized_close"] == 110.0
        assert delta_row.iloc[0]["close"] == 110.0

    def test_confirmed_event_revision_beyond_overlap_flags_divergence(
        self, tmp_path
    ):
        """Confirmed corporate-action revision (split factor 2 -> 4 at
        the same ex_date): the dependency-closure invalidation recomputes
        every stored row against the new corpus. Rows behind the delta
        overlap can no longer verify their stored close (50*2 vs 50*4)
        -> UNAVAILABLE/NULL in the delta copy, while the wiped full
        rebuild republishes them VALID at the corrected factor. The
        probe must flag this — the delta tail alone cannot republish
        pre-overlap rows (weekly --revalidate is the repair channel)."""
        seed_path, reg = _seed_all(tmp_path)
        bars, events = _universe(split_factor="4.0")
        prov = WindowedProvider(bars, events)

        rep = probe.run_parity_probe(
            db_path=seed_path, config=_md(), registry=reg,
            tickers=["SPL", "DIVY", "UNAV", "RCNT"], asof=ASOF,
            provider=prov, workdir=tmp_path / "work",
        )

        assert rep["parity"] is False
        status_divs = [
            d for d in rep["divergences"]
            if d["column"] == "reconstruction_status"
            and d["ticker"] == "SPL"
        ]
        pre_dates = {d for d, _ in SPL_PRE}
        assert {d["price_date"] for d in status_divs} == {
            d.isoformat() for d in pre_dates
        }
        assert all(d["delta_value"] == "UNAVAILABLE" for d in status_divs)
        assert all(d["full_value"] == "VALID" for d in status_divs)
        # corrected close republished only in the full copy
        close_divs = {
            d["price_date"]: d for d in rep["divergences"]
            if d["column"] == "close" and d["ticker"] == "SPL"
        }
        assert close_divs[date(2020, 8, 10).isoformat()]["delta_value"] is None
        assert close_divs[date(2020, 8, 10).isoformat()]["full_value"] == 200.0

    def test_hole_behind_last_date_stays_absent_in_delta(self, tmp_path):
        """KNOWN-LIMIT (asserted, not silent): a hole behind
        ``last_d - 14d`` is never re-served by the delta path, so it
        stays absent — while the full rebuild repairs it. The probe
        flags the missing key as a divergence."""
        seed_path, reg = _seed_all(tmp_path)
        hole = date(2020, 8, 28)          # behind eff_start 2020-09-04
        db = DuckDBManager(seed_path)
        try:
            db.execute(
                "DELETE FROM market_prices WHERE ticker='SPL' AND "
                "price_date=?", [hole],
            )
        finally:
            db.close()

        bars, events = _universe()
        prov = WindowedProvider(bars, events)
        rep = probe.run_parity_probe(
            db_path=seed_path, config=_md(), registry=reg,
            tickers=["SPL", "DIVY", "UNAV", "RCNT"], asof=ASOF,
            provider=prov, workdir=tmp_path / "work",
        )

        assert rep["parity"] is False
        assert {
            "ticker": "SPL",
            "price_date": hole.isoformat(),
            "source": "fakeprov",
        } in rep["missing_in_delta"]
        # boundary is the fetch window, not an upsert bug: the delta
        # call for SPL never requested the holed date
        spl_calls = [c for c in prov.calls if c[0] == "SPL"]
        delta_starts = [c[1] for c in spl_calls if c[1] == EXPECTED_DELTA_START]
        assert len(delta_starts) == 1          # delta call
        assert EXPECTED_DELTA_START > hole     # hole never re-requested
        full_start = ASOF.replace(year=ASOF.year - 12)
        assert any(c[1] == full_start for c in spl_calls)  # full call
        # and the delta copy still lacks the row after the run
        db = DuckDBManager(tmp_path / "work" / "parity_delta.duckdb")
        try:
            n = db.query_df(
                "SELECT COUNT(*) n FROM market_prices WHERE ticker='SPL' "
                "AND price_date=?", [hole],
            ).iloc[0]["n"]
        finally:
            db.close()
        assert n == 0

    def test_source_db_never_modified(self, tmp_path):
        seed_path, reg = _seed_all(tmp_path)
        digest_before = hashlib.sha256(seed_path.read_bytes()).hexdigest()
        bars, events = _universe()
        probe.run_parity_probe(
            db_path=seed_path, config=_md(), registry=reg,
            tickers=["SPL", "DIVY"], asof=ASOF,
            provider=WindowedProvider(bars, events),
            workdir=tmp_path / "work",
        )
        assert hashlib.sha256(
            seed_path.read_bytes()
        ).hexdigest() == digest_before

    def test_locked_source_fails_clearly(self, tmp_path, monkeypatch):
        seed_path, _ = _seed_all(tmp_path)

        def _locked(*a, **kw):
            raise probe.duckdb.IOException(
                "Cannot open file: being used by another process"
            )

        monkeypatch.setattr(probe.duckdb, "connect", _locked)
        with pytest.raises(probe.ProbeError, match="single-writer"):
            probe.assert_db_openable(seed_path)


# ------------------------------------------------------------- selection


class TestRepresentativeSelection:
    def test_roles_cover_split_dividend_recent_unavailable(self, tmp_path):
        bars = {
            # dividend-heavy pool member with a deep history
            "O": _bars(SPL_PRE + SPL_POST),
            # recent listing: latest first_date with >= 10 rows
            "RCNT": _bars([(date(2020, 9, d), 25.0) for d in
                           (1, 2, 3, 4, 7, 8, 9, 10, 11, 14, 15, 18)]),
            "SPLX": _bars(SPL_PRE + SPL_POST),
            "UNAV": _bars(UNAV_DATES),
        }
        events = {
            "SPLX": [SPLIT],
            "UNAV": [UNVERIFIED],
        }
        reg = _reg("SPLX|2020-09-01|2")
        seed_path = tmp_path / "seed.duckdb"
        _seed(seed_path, WindowedProvider(bars, events),
              ["O", "RCNT", "SPLX", "UNAV"], _md(), reg)

        db = DuckDBManager(seed_path)
        try:
            roles = probe.select_representative_tickers(db, "fakeprov")
        finally:
            db.close()

        assert "split_event" in roles.get("SPLX", [])
        assert any(
            r.startswith("dividend_heavy") for r in roles.get("O", [])
        )
        assert "recently_listed" in roles.get("RCNT", [])
        assert "unavailable_rows" in roles.get("UNAV", [])
