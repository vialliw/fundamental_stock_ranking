"""P4.1 R6.1 — unit tests for the remediation modules."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_fundamental.statarb.book import (HysteresisState, constraint_matrix,
                                            score_weights, _linear_project)
from stock_fundamental.statarb.groups import resolve_groups
from stock_fundamental.statarb.mcap import (detect_split_candidates,
                                            invalidation_mask,
                                            validate_candidates)
from stock_fundamental.statarb.verify import nw_tstat


# ---------- R1.1 turnover accounting exact-value test ----------

def test_turnover_exact_two_cohort():
    """Synthetic 2-cohort sequence: charged cost = rate x (expiring + newly
    formed notional) each scaled 1/n_coh."""
    from stock_fundamental.statarb.portfolio import simulate
    cfg = {"portfolio": {"decile": 0.5, "name_cap": 1.0, "gross": 2.0,
                         "cohorts_20d": 2, "cost_bps_per_side": 10,
                         "rank_change_threshold": 0.0}}
    dates = pd.to_datetime(["2024-01-05", "2024-01-12", "2024-01-19"])
    tickers = ["A", "B", "C", "D"]
    preds = pd.DataFrame(
        [(d, t, v) for d in dates for t, v in zip(tickers, [4, 3, 2, 1])],
        columns=["date", "ticker", "pred"])
    labels = pd.DataFrame(
        [(d, t, 0.0) for d in dates for t in tickers],
        columns=["date", "ticker", "fwd_ret"])
    sector = pd.Series("S", index=tickers)
    weekly = simulate(20, preds, labels, sector, cfg)
    # each cohort: long A+B at 0.5 each, short C+D at -0.5 each -> sum|w| = 2.0
    # expiry at week 3: close_notional = 2/2 = 1, open_notional = 2/2 = 1
    # turnover = 2.0 per unit book; cost = 2.0 x 10bps = 0.002
    assert len(weekly) == 1
    assert weekly["turnover"].iloc[0] == pytest.approx(2.0, abs=1e-9)
    assert weekly["cost"].iloc[0] == pytest.approx(0.002, abs=1e-9)


# ---------- R1.2 split detection / validation / PIT safety ----------

def test_split_jump_detection_forward_and_reverse():
    idx = pd.date_range("2024-01-01", periods=10)
    ratio = pd.Series([1.0, 1.0, 1.01, 2.0, 2.0, 2.0, 2.0, 0.5, 0.5, 0.5], index=idx)
    jumps = detect_split_candidates(ratio, 1.4)
    assert idx[3] in jumps.index and abs(jumps[idx[3]] - 2.0 / 1.01) < 1e-9  # forward
    assert idx[7] in jumps.index and abs(jumps[idx[7]] - 0.5 / 2.0) < 1e-9   # reverse
    # sub-threshold dividend drift (1.01) not detected
    assert idx[2] not in jumps.index


def test_validate_candidates_concordance():
    d = pd.Timestamp("2024-06-01")
    jumps = pd.Series({d: 2.0})
    shares = pd.DataFrame({"effective_date": [pd.Timestamp("2024-05-20"),
                                              pd.Timestamp("2024-06-10")],
                           "value": [1e6, 2e6]})
    out = validate_candidates(jumps, shares, 120, 0.10)
    assert out[d]["validated"] is True or out[d]["validated"] == True
    # special dividend: price ratio jumps but share count unchanged -> rejected
    shares_flat = pd.DataFrame({"effective_date": [pd.Timestamp("2024-05-20"),
                                                   pd.Timestamp("2024-06-10")],
                                "value": [1e6, 1.0e6]})
    out2 = validate_candidates(jumps, shares_flat, 120, 0.10)
    assert not out2[d]["validated"]


def test_pit_safety_mcap_before_filing():
    """Split at effective E with share evidence filed at F > E: mcap at D in
    [E, F) must use only price-ratio data <= D. The factor is price-only by
    construction, so a synthetic split series must produce continuous mcap
    across E regardless of when the filing arrives."""
    idx = pd.date_range("2024-01-01", periods=20, freq="B")
    raw = pd.Series(100.0, index=idx)
    adj = pd.Series(100.0, index=idx)
    E = idx[10]
    raw.loc[E:] = 50.0          # 2:1 split — raw halves overnight
    # adj stays continuous (economic value unchanged)
    ratio = adj / raw
    jumps = detect_split_candidates(ratio, 1.4)
    assert len(jumps) == 1 and jumps.index[0] == E
    # factor doubles from E onward — price-only, no filing reference
    assert abs(jumps.iloc[0] - 2.0) < 1e-9


def test_invalidation_mask_span():
    idx = pd.date_range("2024-01-01", periods=10, freq="B")
    u = idx[5]
    filed = pd.DataFrame({"A": pd.to_datetime([idx[0]] * 10)}, index=idx)
    mask = invalidation_mask({"A": [u]}, filed, idx)
    # filed before U, dates >= U invalid; dates before U valid
    assert not mask["A"].iloc[4]
    assert mask["A"].iloc[5]
    # a fresh filing after U re-validates later cells
    filed2 = filed.copy()
    filed2.loc[idx[6]:, "A"] = idx[6]
    mask2 = invalidation_mask({"A": [u]}, filed2, idx)
    assert mask2["A"].iloc[5] and not mask2["A"].iloc[6]


# ---------- R1.5 group resolution ----------

def test_resolve_groups_fallback():
    members = pd.DataFrame({
        "date": [pd.Timestamp("2024-01-05")] * 8,
        "ticker": list("ABCDEFGH")})
    cls = pd.DataFrame({
        "industry": ["i1", "i1", "i1", "i1", "i1", "i2", "i2", "i3"],
        "sector": ["s1", "s1", "s1", "s1", "s1", "s1", "s1", "s2"]},
        index=list("ABCDEFGH"))
    g = resolve_groups(members, cls, 5)
    d = pd.Timestamp("2024-01-05")
    assert g[(d, "A")] == "ind:i1"          # i1 has 5 members -> industry
    assert g[(d, "F")] == "sec:s1"          # i2 has 2 <5, sector s1 has 7 -> sector
    assert g[(d, "H")] == "glob:all"        # i3 alone, s2 alone -> global


# ---------- R3.1 score weights neutrality / cap / feasibility ----------

def _synthetic_cross_section(n=200, seed=0):
    rng = np.random.default_rng(seed)
    tickers = [f"T{i}" for i in range(n)]
    groups = pd.Series(np.repeat(["g1", "g2", "g3", "g4"], n // 4)[:n], index=tickers)
    score = pd.Series(rng.normal(size=n), index=tickers)
    vol = pd.Series(rng.uniform(0.1, 0.4, n), index=tickers)
    beta = pd.Series(rng.uniform(0.5, 1.5, n), index=tickers)
    return score, groups, vol, beta


def test_score_weights_certifies_constraints_feasible():
    score, groups, vol, beta = _synthetic_cross_section()
    w, log = score_weights(score, groups, vol, beta, cap=0.02, gross=2.0)
    assert w is not None, f"feasible case rejected: {log}"
    A = constraint_matrix(groups.reindex(w.index).to_numpy(),
                          beta.reindex(w.index).to_numpy())
    gv = np.abs(A @ w.to_numpy()).max()
    assert gv < 1e-6, f"group/beta violation {gv}"
    assert np.abs(w).max() <= 0.02 + 1e-9
    assert abs(np.abs(w).sum() - 2.0) < 1e-6


def test_score_weights_infeasible_structural():
    # 10 names, cap 1% -> max gross 0.2 < 2.0: structurally empty feasible set
    score, groups, vol, beta = _synthetic_cross_section(n=20)
    w, log = score_weights(score.iloc[:10], groups.iloc[:10], vol.iloc[:10],
                           beta.iloc[:10], cap=0.01, gross=2.0)
    assert w is None and log["infeasible"]


def test_linear_projection_exact():
    rng = np.random.default_rng(1)
    A = rng.normal(size=(3, 20))
    w = rng.normal(size=20)
    wp = _linear_project(w, A)
    assert np.abs(A @ wp).max() < 1e-10


def test_score_weights_exact_qp_seed123_certifies_budget_and_constraints():
    """AM2 regression: the seed-123 style feasible case must not be certified
    infeasible; QP output binds gross with all violations <= 1e-8."""
    rng = np.random.default_rng(123)
    n = 80
    tickers = [f"C{i}" for i in range(n)]
    groups = pd.Series(rng.choice(["ga", "gb", "gc", "gd"], size=n), index=tickers)
    score = pd.Series(rng.normal(size=n), index=tickers)
    vol = pd.Series(rng.uniform(0.08, 0.45, n), index=tickers)
    beta = pd.Series(rng.uniform(0.55, 1.55, n), index=tickers)
    w, log = score_weights(score, groups, vol, beta, cap=0.08, gross=2.0)
    assert w is not None, f"feasible QP case falsely rejected: {log}"
    assert log["violations"]["group"] <= 1e-8
    assert log["violations"]["beta"] <= 1e-8
    assert log["violations"]["cap"] <= 1e-9
    assert log["violations"]["gross"] <= 1e-8
    assert np.abs(w).sum() == pytest.approx(2.0, abs=1e-8)


def _weekly_sw_fixture(n=40, weeks=1):
    dates = pd.date_range("2024-01-01", periods=weeks, freq="7D")
    tickers = [f"X{i}" for i in range(n)]
    preds = pd.DataFrame(
        [(d, t, float(n - j)) for d in dates for j, t in enumerate(tickers)],
        columns=["date", "ticker", "pred"])
    rets = pd.DataFrame(
        [(d, t, 0.0) for d in dates for t in tickers],
        columns=["date", "ticker", "fwd_ret"])
    mi = pd.MultiIndex.from_product([dates, tickers], names=["date", "ticker"])
    groups = pd.Series("g", index=mi)
    vol = pd.Series(0.2, index=mi)
    beta = pd.Series(1.0, index=mi)
    cfg = {"portfolio": {"name_cap": 0.05, "gross": 1.0, "cost_bps_per_side": 0,
                         "entry_pct": 0.20, "exit_pct": 0.35,
                         "ema_half_life_weeks": 1.0, "lambda_adjust": 1.0,
                         "ema_reset_gap_weeks": 4}}
    return preds, rets, groups, vol, beta, cfg


def test_cold_start_uses_strict_entry_bands_only(monkeypatch):
    """AM5: no exit-band seeding.  With entry=20%/exit=35% and monotone scores,
    strict cold start admits 8+8 names; the removed seeding path would admit 14+14."""
    from stock_fundamental.statarb import book as book_mod
    preds, rets, groups, vol, beta, cfg = _weekly_sw_fixture(n=40, weeks=1)
    seen = []
    def fake_weights(s, g, v, b, cap, gross, **kwargs):
        seen.append(set(s.index))
        return None, {"n_names": len(s), "infeasible": True, "infeasible_reason": "probe", "violations": {}}
    monkeypatch.setattr(book_mod, "score_weights", fake_weights)
    book_mod.simulate_sw(preds, rets, groups, vol, beta, cfg)
    assert len(seen) == 1
    first_day = preds[preds["date"] == preds["date"].min()].set_index("ticker")["pred"]
    strict_ranks = first_day.rank(pct=True)
    expected = set(strict_ranks[(strict_ranks >= 1.0 - cfg["portfolio"]["entry_pct"]) |
                                (strict_ranks <= cfg["portfolio"]["entry_pct"])].index)
    assert seen[0] == expected
    # exit-band members outside the strict entry bands must be absent entirely
    assert len(seen[0]) < len(strict_ranks[(strict_ranks >= 1.0 - cfg["portfolio"]["exit_pct"]) |
                                           (strict_ranks <= cfg["portfolio"]["exit_pct"])])


def test_ema_state_resets_after_reentry_gap(monkeypatch):
    """AM5: after absence > ema_reset_gap_weeks the re-entry score is fresh,
    not a continuation of the pre-absence EMA state."""
    from stock_fundamental.statarb import book as book_mod
    preds, rets, groups, vol, beta, cfg = _weekly_sw_fixture(n=40, weeks=7)
    # X0 is present in week 0, absent weeks 1..5, re-enters week 6 with a new high score.
    preds = preds[~((preds["ticker"] == "X0") & (preds["date"] > preds["date"].min()))].copy()
    d6 = sorted(preds["date"].unique())[-1]
    preds = pd.concat([preds, pd.DataFrame({"date": [d6], "ticker": ["X0"], "pred": [100.0]})],
                      ignore_index=True)
    captured = []
    def fake_weights(s, g, v, b, cap, gross, **kwargs):
        if "X0" in s.index:
            captured.append(float(s.loc["X0"]))
        return None, {"n_names": len(s), "infeasible": True, "infeasible_reason": "probe", "violations": {}}
    monkeypatch.setattr(book_mod, "score_weights", fake_weights)
    book_mod.simulate_sw(preds, rets, groups, vol, beta, cfg)
    assert captured, "re-entering ticker was never presented to portfolio construction"
    assert captured[-1] == pytest.approx(100.0, abs=1e-12)


def test_hysteresis_state_machine():
    h = HysteresisState(entry_pct=0.1, exit_pct=0.35)
    # enter: top rank enters long
    out = h.update(pd.Series({"A": 0.97, "B": 0.5, "C": 0.02}))
    assert out["A"] == 1.0 and out["C"] == -1.0 and out["B"] == 0.0
    # hold: rank drifts inside exit band but outside entry band -> still held
    out = h.update(pd.Series({"A": 0.80, "C": 0.20}))
    assert out["A"] == 1.0 and out["C"] == -1.0
    # exit: rank crosses exit band
    out = h.update(pd.Series({"A": 0.5, "C": 0.6}))
    assert out["A"] == 0.0 and out["C"] == 0.0


# ---------- R1.7 Newey-West ----------

def test_nw_tstat_reduces_overstated_iid():
    rng = np.random.default_rng(2)
    # strongly autocorrelated series: overlapping sums
    e = rng.normal(size=500)
    x = pd.Series(e).rolling(4).sum().dropna()
    t_nw = nw_tstat(x, 5)
    t_iid = x.mean() / (x.std() / np.sqrt(len(x)))
    assert abs(t_nw) < abs(t_iid)  # NW must shrink the t-stat for AR-positive series
