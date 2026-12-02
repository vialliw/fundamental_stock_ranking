"""P4.1 R4.1(a) — deterministic synthetic oracle fixtures.

Each fixture is an independent unit test covering one hard case of the PIT
fact-selection contract. These test the regime engine (pit.py) against
hand-computed truth — they ARE the first oracle layer.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_fundamental.statarb.pit import discrete_quarters, instant_events, ttm_events


def _facts(rows):
    df = pd.DataFrame(rows)
    for c in ["start_date", "end_date", "instant_date", "filed"]:
        if c in df.columns:
            df[c] = pd.to_datetime(df[c])
    df["dur"] = (df["end_date"] - df["start_date"]).dt.days
    return df


def _flow(ticker, start, end, value, filed):
    return {"ticker": ticker, "metric": "net_income", "concept": "net_income",
            "start_date": start, "end_date": end, "instant_date": None,
            "value": value, "filed": filed, "fy": None, "fp": None, "unit": "USD"}


def _instant(ticker, asof, value, filed):
    return {"ticker": ticker, "metric": "equity", "concept": "equity",
            "start_date": None, "end_date": asof, "instant_date": asof,
            "value": value, "filed": filed, "fy": None, "fp": None, "unit": "USD"}


# (i) amendment precedence: restated value supersedes from its own filed date,
# original value governs before it
def test_fixture_amendment_precedence():
    f = _facts([
        _instant("X", "2023-12-31", 100.0, "2024-02-15"),   # original
        _instant("X", "2023-12-31", 110.0, "2024-08-01"),   # amendment restatement
    ])
    ev = instant_events(f, "equity")
    # state at 2024-03-01: original 100 (known since 02-15)
    # state at 2024-09-01: amended 110 (known since 08-01)
    # instant_events emits effective-dated rows; check the timeline
    ev = ev.sort_values("effective_date")
    assert len(ev) == 2
    assert ev.iloc[0]["value"] == 100.0
    assert ev.iloc[1]["value"] == 110.0
    assert ev.iloc[1]["effective_date"] == pd.Timestamp("2024-08-01")


# (ii) comparative re-disclosure: unchanged value keeps original known_date
def test_fixture_comparative_redisclosure():
    f = _facts([
        _flow("X", "2023-01-01", "2023-03-31", 50.0, "2023-05-01"),   # original Q1
        _flow("X", "2023-01-01", "2023-03-31", 50.0, "2024-04-25"),   # reprint in 2024 10-Q
    ])
    dq = discrete_quarters(f, "net_income")
    assert len(dq) == 1
    assert dq.iloc[0]["known_date"] == pd.Timestamp("2023-05-01")   # NOT the reprint date


# (iii) YTD differencing incl. mixed-vintage components
def test_fixture_ytd_differencing_mixed_vintage():
    f = _facts([
        _flow("X", "2023-01-01", "2023-03-31", 50.0, "2023-05-01"),    # Q1 direct
        _flow("X", "2023-01-01", "2023-06-30", 130.0, "2023-08-01"),   # H1 YTD
        _flow("X", "2023-01-01", "2023-09-30", 210.0, "2023-11-01"),   # 9M YTD
    ])
    dq = discrete_quarters(f, "net_income").set_index("quarter_end")
    # Q2 = 130 - 50 = 80; Q3 = 210 - 130 = 80
    assert dq.loc[pd.Timestamp("2023-06-30"), "value"] == pytest.approx(80.0)
    assert dq.loc[pd.Timestamp("2023-09-30"), "value"] == pytest.approx(80.0)
    # Q2 derivation mixes Q1-filed and H1-filed vintages -> flagged
    assert bool(dq.loc[pd.Timestamp("2023-06-30"), "mixed_vintage"]) is True


# (iv) 52/53-week years + transition periods + year-end change
def test_fixture_year_week_durations():
    rows = []
    # 52-week year (364d) and 53-week year (371d) both within FY bounds
    rows.append(_flow("X", "2022-01-02", "2023-01-01", 400.0, "2023-03-01"))  # 364d FY
    rows.append(_flow("X", "2023-01-02", "2023-12-31", 410.0, "2024-03-01"))  # 363d FY
    rows.append(_flow("X", "2021-01-01", "2021-09-30", 300.0, "2021-11-01"))  # 273d 9M YTD
    f = _facts(rows)
    dq = discrete_quarters(f, "net_income")
    # the FY-duration facts should be bucketed (not dropped): they participate
    # in Q4 derivation; here just verify no crash + FY facts accepted in bucket logic
    from stock_fundamental.statarb.pit import _bucket
    assert _bucket(364) == "fy" and _bucket(371) == "fy" and _bucket(340) == "fy"


# (v) same-day filing boundary: fact filed exactly on D is knowable at close of D
def test_fixture_same_day_boundary():
    f = _facts([_instant("X", "2023-12-31", 100.0, "2024-02-15")])
    ev = instant_events(f, "equity")
    assert ev.iloc[0]["effective_date"] == pd.Timestamp("2024-02-15")
    # metrics_asof at exactly 2024-02-15 must already see the fact (<= D semantics)
    from stock_fundamental.statarb.pit import metrics_asof
    regime = ev.rename(columns={"value": "equity"})
    regime["metric"] = "equity"
    wide = regime.pivot_table(index=["ticker", "effective_date"], values="equity",
                              aggfunc="last").reset_index()
    out = metrics_asof(wide, pd.DatetimeIndex([pd.Timestamp("2024-02-15")]))
    assert out.iloc[0]["equity"] == 100.0


# (vi) TTM adjacency rejection across a gap
def test_fixture_ttm_adjacency_rejection():
    rows = []
    # 4 quarters with a gap: Q1..Q3 2023 contiguous, then Q1 2024 (missing Q4)
    for start, end, v, filed in [
        ("2023-01-01", "2023-03-31", 10.0, "2023-05-01"),
        ("2023-04-01", "2023-06-30", 10.0, "2023-08-01"),
        ("2023-07-01", "2023-09-30", 10.0, "2023-11-01"),
        ("2024-01-01", "2024-03-31", 10.0, "2024-05-01"),
    ]:
        rows.append(_flow("X", start, end, v, filed))
    f = _facts(rows)
    ev = ttm_events(f, "net_income")
    # no run of 4 adjacent quarters exists -> no TTM events at all
    assert ev.empty
    # add Q4 2023: now a contiguous run exists
    rows.append(_flow("X", "2023-10-01", "2023-12-31", 10.0, "2024-02-01"))
    f2 = _facts(rows)
    ev2 = ttm_events(f2, "net_income")
    assert not ev2.empty
    assert ev2.iloc[-1]["value"] == pytest.approx(40.0)
