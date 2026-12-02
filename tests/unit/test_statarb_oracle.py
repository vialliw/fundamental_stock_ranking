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
    ev = ttm_events(f, "net_income", 210)
    # no run of 4 adjacent quarters exists -> no TTM events at all
    assert ev.empty
    # add Q4 2023: now a contiguous run exists
    rows.append(_flow("X", "2023-10-01", "2023-12-31", 10.0, "2024-02-01"))
    f2 = _facts(rows)
    ev2 = ttm_events(f2, "net_income", 210)
    assert not ev2.empty
    finite = ev2[~ev2["staleness_invalidation"]]
    assert finite.iloc[-1]["value"] == pytest.approx(40.0)
    # AM3 appends an explicit invalidation state after the active window stales;
    # the finite value itself remains inspectable in the event tape.
    assert ev2["staleness_invalidation"].any()


# AM3 — valid 2020 TTM plus an isolated later quarter must invalidate after
# the staleness boundary rather than stale-fill forever.
def test_fixture_ttm_staleness_invalidates_end_to_end():
    rows = []
    for start, end, v, filed in [
        ("2020-01-01", "2020-03-31", 10.0, "2020-05-01"),
        ("2020-04-01", "2020-06-30", 10.0, "2020-08-01"),
        ("2020-07-01", "2020-09-30", 10.0, "2020-11-01"),
        ("2020-10-01", "2020-12-31", 10.0, "2021-02-01"),
        ("2021-04-01", "2021-06-30", 99.0, "2021-08-01"),  # isolated, no new TTM
    ]:
        rows.append(_flow("X", start, end, v, filed))
    f = _facts(rows)
    ev = ttm_events(f, "net_income", 210)
    finite = ev[~ev["staleness_invalidation"]].iloc[0]
    assert finite["value"] == pytest.approx(40.0)
    invalid = ev[ev["staleness_invalidation"]].iloc[0]
    assert pd.isna(invalid["value"])
    assert invalid["effective_date"] == pd.Timestamp("2020-12-31") + pd.Timedelta(days=211)

    from stock_fundamental.statarb.pit import metrics_asof, regime_frame
    from stock_fundamental.statarb.oracle import brute_force_ttm
    reg = regime_frame(f, 210)
    valid_day = pd.Timestamp("2020-12-31") + pd.Timedelta(days=210)
    stale_day = pd.Timestamp("2020-12-31") + pd.Timedelta(days=211)
    got = metrics_asof(reg, pd.DatetimeIndex([valid_day, stale_day])).set_index("date")
    assert got.loc[valid_day, "net_income_ttm"] == pytest.approx(40.0)
    assert pd.isna(got.loc[stale_day, "net_income_ttm"])
    assert brute_force_ttm(f, "X", "net_income", valid_day, 210) == pytest.approx(40.0)
    assert pd.isna(brute_force_ttm(f, "X", "net_income", stale_day, 210))


def test_am8_late_born_stale_window_emits_no_finite_events():
    """AM8: four 2020 quarters first knowable at least 213 days after window
    end are already economically stale at birth, so the window contributes no finite
    TTM event at any date (not even a one-day finite flash)."""
    rows = []
    for start, end in [
        ("2020-01-01", "2020-03-31"),
        ("2020-04-01", "2020-06-30"),
        ("2020-07-01", "2020-09-30"),
        ("2020-10-01", "2020-12-31"),
    ]:
        rows.append(_flow("X", start, end, 10.0, "2021-08-01"))
    f = _facts(rows)
    ev = ttm_events(f, "net_income", 210)
    finite = ev[~ev["staleness_invalidation"]] if not ev.empty else ev
    assert finite.empty
    from stock_fundamental.statarb.pit import metrics_asof, regime_frame
    empty_state = metrics_asof(regime_frame(f, 210), pd.DatetimeIndex([pd.Timestamp("2021-08-01")]))
    assert empty_state.empty
    from stock_fundamental.statarb.oracle import brute_force_ttm
    assert pd.isna(brute_force_ttm(f, "X", "net_income",
                                   pd.Timestamp("2021-08-01"), 210))
    assert pd.isna(brute_force_ttm(f, "X", "net_income",
                                   pd.Timestamp("2021-09-01"), 210))


def test_am8_timely_windows_emit_but_late_born_successor_does_not():
    """Mixed AM8 case: timely rolling windows emit normally; a later window
    first knowable after its own staleness boundary is suppressed rather than
    resurrecting a finite value."""
    rows = []
    specs = [
        ("2019-01-01", "2019-03-31", "2019-05-01"),
        ("2019-04-01", "2019-06-30", "2019-08-01"),
        ("2019-07-01", "2019-09-30", "2019-11-01"),
        ("2019-10-01", "2019-12-31", "2020-02-01"),
        ("2020-01-01", "2020-03-31", "2020-05-01"),
        ("2020-04-01", "2020-06-30", "2020-08-01"),
        ("2020-07-01", "2020-09-30", "2021-05-01"),  # late-born: 213d after end
    ]
    for start, end, filed in specs:
        rows.append(_flow("X", start, end, 10.0, filed))
    f = _facts(rows)
    ev = ttm_events(f, "net_income", 210)
    finite = ev[~ev["staleness_invalidation"]]
    ends = list(pd.to_datetime(finite["window_end"]))
    assert ends == [pd.Timestamp("2019-12-31"), pd.Timestamp("2020-03-31"),
                    pd.Timestamp("2020-06-30")]
    assert pd.Timestamp("2020-09-30") not in ends

    from stock_fundamental.statarb.pit import metrics_asof, regime_frame
    reg = regime_frame(f, 210)
    got = metrics_asof(reg, pd.DatetimeIndex([pd.Timestamp("2021-05-02")]))
    assert pd.isna(got.iloc[0]["net_income_ttm"])
    from stock_fundamental.statarb.oracle import brute_force_ttm
    assert pd.isna(brute_force_ttm(f, "X", "net_income",
                                   pd.Timestamp("2021-05-02"), 210))


# AM6 — per-window provenance in the vintage-aware event tape.
def test_fixture_ttm_window_provenance_direct_derived_mixed():
    rows = [
        _flow("X", "2020-01-01", "2020-03-31", 10.0, "2020-05-01"),   # direct Q1
        _flow("X", "2020-01-01", "2020-06-30", 25.0, "2020-08-01"),   # H1 YTD
        _flow("X", "2020-01-01", "2020-09-30", 40.0, "2020-11-01"),   # 9M YTD
        _flow("X", "2020-01-01", "2020-12-31", 60.0, "2021-03-01"),   # FY
    ]
    f = _facts(rows)
    ev = ttm_events(f, "net_income", 210)
    finite = ev[~ev["staleness_invalidation"]].iloc[0]
    assert finite["value"] == pytest.approx(60.0)
    assert finite["n_direct"] == 1
    assert finite["n_derived"] == 3
    assert tuple(finite["component_provenance"]) == ("direct", "derived", "derived", "derived")
    assert bool(finite["mixed_vintage"]) is True
    from stock_fundamental.statarb.pit import vintage_coverage
    cov = vintage_coverage(ev)
    assert cov["direct_component_share"] == pytest.approx(0.25)
    assert cov["derived_component_share"] == pytest.approx(0.75)
    assert cov["mixed_vintage_window_share"] == pytest.approx(1.0)


# AM4 — oracle implementation independence and 1e-9 relative tolerance.
def test_oracle_module_has_no_pit_imports():
    import ast
    from pathlib import Path
    import stock_fundamental.statarb.oracle as oracle_mod
    tree = ast.parse(Path(oracle_mod.__file__).read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module != "pit"
            assert not (node.module or "").endswith(".pit")
        elif isinstance(node, ast.Import):
            assert all(alias.name != "stock_fundamental.statarb.pit" for alias in node.names)


def test_oracle_tolerance_is_relative_1e9():
    from stock_fundamental.statarb.oracle import _eq
    base = 1.0e8
    assert _eq(base, base * (1.0 + 5e-10))
    assert not _eq(base, base * (1.0 + 2e-9))


def test_oracle_staleness_days_is_explicit_runtime_parameter():
    """AM10: oracle behavior follows the supplied config value; there is no
    hidden 210-day default in the oracle implementation."""
    import inspect
    from stock_fundamental.statarb.oracle import brute_force_ttm, oracle_check
    assert inspect.signature(brute_force_ttm).parameters["staleness_days"].default is inspect.Parameter.empty
    assert inspect.signature(oracle_check).parameters["staleness_days"].default is inspect.Parameter.empty
    rows = []
    for start, end, filed in [
        ("2020-01-01", "2020-03-31", "2020-04-05"),
        ("2020-04-01", "2020-06-30", "2020-07-05"),
        ("2020-07-01", "2020-09-30", "2020-10-05"),
        ("2020-10-01", "2020-12-31", "2021-01-05"),
    ]:
        rows.append(_flow("X", start, end, 10.0, filed))
    f = _facts(rows)
    D = pd.Timestamp("2020-12-31") + pd.Timedelta(days=20)
    assert brute_force_ttm(f, "X", "net_income", D, 210) == pytest.approx(40.0)
    assert pd.isna(brute_force_ttm(f, "X", "net_income", D, 10))
    from stock_fundamental.statarb.pit import metrics_asof, regime_frame
    got10 = metrics_asof(regime_frame(f, 10), pd.DatetimeIndex([D]))
    got210 = metrics_asof(regime_frame(f, 210), pd.DatetimeIndex([D]))
    assert pd.isna(got10.iloc[0]["net_income_ttm"])
    assert got210.iloc[0]["net_income_ttm"] == pytest.approx(40.0)


def test_oracle_check_agrees_on_staleness_boundary_states():
    rows = []
    for start, end, v, filed in [
        ("2020-01-01", "2020-03-31", 10.0, "2020-05-01"),
        ("2020-04-01", "2020-06-30", 10.0, "2020-08-01"),
        ("2020-07-01", "2020-09-30", 10.0, "2020-11-01"),
        ("2020-10-01", "2020-12-31", 10.0, "2021-02-01"),
        ("2021-04-01", "2021-06-30", 99.0, "2021-08-01"),
    ]:
        rows.append(_flow("X", start, end, v, filed))
    f = _facts(rows)
    from stock_fundamental.statarb.pit import regime_frame
    from stock_fundamental.statarb.oracle import oracle_check
    reg = regime_frame(f, 210)
    dates = pd.DatetimeIndex([pd.Timestamp("2020-12-31") + pd.Timedelta(days=210),
                              pd.Timestamp("2020-12-31") + pd.Timedelta(days=211)])
    out = oracle_check(f, reg, dates, n_random=1, n_targeted=0,
                       staleness_days=210, seed=0)
    assert out["n_mismatches"] == 0, out["mismatches"]
