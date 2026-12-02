"""P4.0 statarb unit tests — PIT fact-selection contract, harness purge,
label/feature date alignment. Synthetic frames; no network, no DB."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_fundamental.statarb.pit import (
    _bucket, _period_winners, discrete_quarters, ttm_events, instant_events,
    metrics_asof, regime_frame,
)
from stock_fundamental.statarb.harness import label_window, purge_train, assert_no_overlap


def _fact(ticker, start, end, value, filed, metric="net_income"):
    return {"ticker": ticker, "metric": metric, "concept": metric,
            "value": value, "start_date": pd.Timestamp(start),
            "end_date": pd.Timestamp(end), "instant_date": pd.NaT,
            "fy": None, "fp": None, "filed": pd.Timestamp(filed), "unit": "USD",
            "dur": (pd.Timestamp(end) - pd.Timestamp(start)).days}


def _fy_quarters(ticker, fy_start, vals, filed_dates, metric="net_income"):
    """Q1/Q2YTD/Q3YTD/FY facts sharing fy_start."""
    s = pd.Timestamp(fy_start)
    ends = [s + pd.Timedelta(days=90), s + pd.Timedelta(days=180),
            s + pd.Timedelta(days=270), s + pd.Timedelta(days=360)]
    return [_fact(ticker, fy_start, e, v, f, metric)
            for e, v, f in zip(ends, vals, filed_dates)]


class TestPeriodWinners:
    @staticmethod
    def _facts(rows):
        f = pd.DataFrame(rows)
        f["bucket"] = f["dur"].map(_bucket)
        return f

    def test_latest_filed_wins_value_earliest_disclosure_keeps_known(self):
        # same period disclosed twice: original + comparative re-print
        f = self._facts([
            _fact("X", "2020-01-01", "2020-03-31", 100.0, "2020-05-01"),
            _fact("X", "2020-01-01", "2020-03-31", 100.0, "2021-05-01"),  # comparative
        ])
        w = _period_winners(f)
        assert w.loc[0, "value"] == 100.0
        # known_date = earliest disclosure of the winning value, NOT re-print
        assert w.loc[0, "known_date"] == pd.Timestamp("2020-05-01")

    def test_amendment_changes_value_known_date_resets(self):
        f = self._facts([
            _fact("X", "2020-01-01", "2020-03-31", 100.0, "2020-05-01"),
            _fact("X", "2020-01-01", "2020-03-31", 120.0, "2020-08-01"),  # restated
        ])
        w = _period_winners(f)
        assert w.loc[0, "value"] == 120.0
        assert w.loc[0, "known_date"] == pd.Timestamp("2020-08-01")


class TestDiscreteQuarters:
    def test_ytd_differencing(self):
        # YTD facts only: Q2=H1-Q1, Q3=9M-H1, Q4=FY-9M
        f = pd.DataFrame(_fy_quarters(
            "X", "2020-01-01", [10.0, 25.0, 40.0, 60.0],
            ["2020-05-01", "2020-08-01", "2020-11-01", "2021-03-01"]))
        dq = discrete_quarters(f, "net_income").set_index("quarter_end")
        assert dq.loc[pd.Timestamp("2020-03-31"), "value"] == 10.0  # Q1 direct
        assert dq.loc[pd.Timestamp("2020-06-29"), "value"] == 15.0  # 25-10
        assert dq.loc[pd.Timestamp("2020-09-27"), "value"] == 15.0  # 40-25
        assert dq.loc[pd.Timestamp("2020-12-26"), "value"] == 20.0  # 60-40

    def test_no_double_count_direct_plus_ytd(self):
        # Direct Q2 fact AND YTD chain — Q2 must not be double-counted
        rows = _fy_quarters("X", "2020-01-01", [10.0, 25.0, 40.0, 60.0],
                            ["2020-05-01", "2020-08-01", "2020-11-01", "2021-03-01"])
        rows.append(_fact("X", "2020-04-01", "2020-06-29", 14.5, "2020-08-01"))  # direct Q2
        dq = discrete_quarters(pd.DataFrame(rows), "net_income")
        q2 = dq[dq["quarter_end"] == pd.Timestamp("2020-06-29")]
        assert len(q2) == 1
        assert q2.iloc[0]["value"] == 14.5  # direct preferred over derived 15.0

    def test_known_date_of_derived_quarter(self):
        f = pd.DataFrame(_fy_quarters(
            "X", "2020-01-01", [10.0, 25.0, 40.0, 60.0],
            ["2020-05-01", "2020-08-01", "2020-11-01", "2021-03-01"]))
        dq = discrete_quarters(f, "net_income").set_index("quarter_end")
        # Q3 = 9M - H1 -> knowable when the LATER of the two disclosures landed
        assert dq.loc[pd.Timestamp("2020-09-27"), "known_date"] == pd.Timestamp("2020-11-01")


class TestTtmEvents:
    def test_ttm_sum_and_effective_date(self):
        rows = []
        for i in range(6):
            s = pd.Timestamp("2019-01-01") + pd.Timedelta(days=91 * i)
            e = s + pd.Timedelta(days=90)
            filed = e + pd.Timedelta(days=40)
            rows.append(_fact("X", s, e, float(i + 1), filed))
        ev = ttm_events(pd.DataFrame(rows), "net_income", 210)
        # first TTM after 4 quarters: 1+2+3+4=10
        assert ev.iloc[0]["value"] == 10.0
        # effective = filed of the 4th quarter
        assert ev.iloc[0]["effective_date"] > pd.Timestamp("2019-12-31")

    def test_gap_blocks_ttm(self):
        rows = []
        for i in [0, 1, 2, 4]:  # missing quarter 3
            s = pd.Timestamp("2019-01-01") + pd.Timedelta(days=91 * i)
            e = s + pd.Timedelta(days=90)
            rows.append(_fact("X", s, e, 1.0, e + pd.Timedelta(days=40)))
        ev = ttm_events(pd.DataFrame(rows), "net_income", 210)
        # no window of 4 consecutive quarters exists
        assert ev.empty


class TestInstantEvents:
    def test_latest_period_wins_not_latest_filed(self):
        # filed order: Q3 balance filed, then comparative re-print of Q2
        f = pd.DataFrame([
            {"ticker": "X", "metric": "equity", "concept": "equity",
             "value": 500.0, "start_date": pd.NaT, "end_date": pd.NaT,
             "instant_date": pd.Timestamp("2020-09-30"), "fy": None, "fp": None,
             "filed": pd.Timestamp("2020-11-01"), "unit": "USD", "dur": np.nan},
            {"ticker": "X", "metric": "equity", "concept": "equity",
             "value": 400.0, "start_date": pd.NaT, "end_date": pd.NaT,
             "instant_date": pd.Timestamp("2020-06-30"), "fy": None, "fp": None,
             "filed": pd.Timestamp("2020-11-01"), "unit": "USD", "dur": np.nan},
        ])
        ev = instant_events(f, "equity")
        assert ev.iloc[0]["value"] == 500.0  # Q3 (newer period) not Q2 re-print


class TestMetricsAsof:
    def test_pit_lookup_no_lookahead(self):
        reg = pd.DataFrame({
            "ticker": ["X", "X"],
            "effective_date": [pd.Timestamp("2020-05-01"), pd.Timestamp("2020-08-01")],
            "net_income_ttm": [100.0, 200.0],
        })
        out = metrics_asof(reg, pd.DatetimeIndex(["2020-06-01", "2020-09-01"]))
        out = out.set_index("date")
        assert out.loc[pd.Timestamp("2020-06-01"), "net_income_ttm"] == 100.0
        assert out.loc[pd.Timestamp("2020-09-01"), "net_income_ttm"] == 200.0

    def test_unknown_before_first_event(self):
        reg = pd.DataFrame({"ticker": ["X"],
                            "effective_date": [pd.Timestamp("2020-05-01")],
                            "v": [1.0]})
        out = metrics_asof(reg, pd.DatetimeIndex(["2020-01-01"]))
        assert out["v"].isna().all()


class TestHarness:
    def test_label_window_day_count(self):
        days = pd.bdate_range("2026-01-05", periods=30)  # Mon start
        fri = days[4]                                    # Friday
        w = label_window(pd.Series([fri]), days, 5).iloc[0]
        assert w["entry"] == days[5]      # next session = Monday
        assert w["exit"] == days[9]       # entry + 4 = Friday close (day 5)

    def test_purge_drops_overlap_and_embargo(self):
        days = pd.bdate_range("2026-01-05", periods=60)
        feat_dates = pd.DatetimeIndex([days[4], days[9], days[14], days[19], days[24]])
        df = pd.DataFrame({"feat_date": feat_dates})
        windows = label_window(df["feat_date"], days, 5)
        test_window = (days[15], days[40])  # test label windows span this range
        tr, n_purged = purge_train(df, windows, test_window, 5, days)
        # window for day[14] runs entry day[15]..day[19] -> overlaps test start
        # plus >=5-day embargo before test_first_entry kills day[9] too
        assert all(d <= days[9] for d in tr["feat_date"])
        tw = windows.set_index("feat_date").reindex(tr["feat_date"])
        assert_no_overlap(tw.reset_index(), test_window)
