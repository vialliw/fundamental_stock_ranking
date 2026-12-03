"""Synthetic unit tests for the P4.4 factor-attribution probe machinery.

All tests use constructed data only: no caches, no price panel, no holdout
logic beyond a synthetic boundary check.
"""
import numpy as np
import pandas as pd
import pytest

from stock_fundamental.statarb.factorattr44 import (
    _ols_residual,
    _spearman,
    long_book_attribution,
    monthly_top_n_returns,
    nw_ols,
    orthogonalization_table,
    proxy_check,
    rank_z,
    score_characteristic_correlations,
    weekly_residualized_ic,
    within_top_set_frame,
    within_top_set_monotonicity,
)


def _weekly_frame(n_weeks=30, n_names=100, seed=7, score_fn=None):
    """Synthetic weekly panel: date x ticker rows with pred/label/fwd_ret."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2020-01-03", periods=n_weeks, freq="7D")
    rows = []
    for d in dates:
        label = rng.normal(size=n_names)
        noise = rng.normal(size=n_names)
        pred = score_fn(label, noise, rng) if score_fn else label + 0.5 * noise
        fwd = label + 0.3 * rng.normal(size=n_names)
        for i in range(n_names):
            rows.append({"date": d, "ticker": f"T{i:03d}", "pred": pred[i],
                         "label_rank": label[i], "fwd_ret": fwd[i]})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# rank_z / _spearman / _ols_residual primitives


def test_rank_z_zero_mean_unit_std_and_monotone():
    s = pd.Series([5.0, 1.0, 3.0, 2.0, 4.0])
    z = rank_z(s)
    assert np.isclose(np.nanmean(z), 0.0)
    assert np.isclose(np.sqrt(np.nanmean(z ** 2)), 1.0)
    assert list(np.argsort(z)) == list(np.argsort(s))


def test_spearman_perfect_and_inverse():
    x = np.arange(10, dtype=float)
    assert _spearman(x, x * 3.0 + 2.0) == pytest.approx(1.0)
    assert _spearman(x, -x) == pytest.approx(-1.0)
    assert np.isnan(_spearman(x[:2], x[:2]))  # <3 complete cases


def test_ols_residual_recovers_noise_component():
    rng = np.random.default_rng(1)
    x = rng.normal(size=500)
    eps = rng.normal(size=500)
    y = 2.0 * x + eps
    resid = _ols_residual(y, x[:, None])
    # Residual is orthogonal to the regressor and close to the true noise.
    assert np.isclose(np.corrcoef(resid, x)[0, 1], 0.0, atol=1e-10)
    assert np.isclose(np.corrcoef(resid, eps)[0, 1], 1.0, atol=1e-2)


# ---------------------------------------------------------------------------
# P1 — within-top-set machinery


def test_within_top_set_frame_selects_decile_and_buckets():
    df = _weekly_frame(n_weeks=5, n_names=100)
    sel = within_top_set_frame(df, mode="decile", n_buckets=5)
    assert set(sel["within_bucket"].unique()) == {1, 2, 3, 4, 5}
    sizes = sel.groupby("date")["ticker"].size()
    assert (sizes == 10).all()  # top decile of 100 names
    # Within-set bucket 5 always holds the highest scores of the set.
    for _, g in sel.groupby("date"):
        assert g.loc[g["within_bucket"] == 5, "pred"].min() >= \
            g.loc[g["within_bucket"] == 4, "pred"].max()


def test_within_top_set_frame_top_n():
    df = _weekly_frame(n_weeks=4, n_names=80)
    sel = within_top_set_frame(df, mode="top_n", top_n=30, n_buckets=5)
    assert (sel.groupby("date")["ticker"].size() == 30).all()
    # The 30 selected are the week's 30 largest scores.
    for d, g in df.groupby("date"):
        cutoff = g["pred"].nlargest(30).min()
        assert (sel[sel["date"] == d]["pred"] >= cutoff).all()


def test_within_top_set_monotonicity_detects_ordering():
    # Score perfectly monotone inside the top set: within IC ~ +1 every week.
    rng = np.random.default_rng(3)
    dates = pd.date_range("2020-01-03", periods=10, freq="7D")
    n = 100
    rows = []
    for d in dates:
        pred = rng.normal(size=n)
        order = np.argsort(pred)
        fwd = np.empty(n)
        fwd[order] = np.linspace(-1.0, 1.0, n)  # fwd_ret increasing in score
        for i in range(n):
            rows.append({"date": d, "ticker": f"T{i}", "pred": pred[i],
                         "label_rank": fwd[i], "fwd_ret": fwd[i]})
    df = pd.DataFrame(rows)
    out = within_top_set_monotonicity(df, mode="decile")
    assert out["within_set_ic_vs_label_rank"]["mean"] == pytest.approx(1.0)
    assert out["top_minus_bottom_bps"] > 0
    assert out["frac_weeks_buckets_strictly_monotone"] == pytest.approx(1.0)


def test_within_top_set_monotonicity_noise_is_not_significant():
    # Score randomly reshuffled within the top set: within IC ~ 0.
    def score_fn(label, noise, rng):
        return noise  # score independent of label
    df = _weekly_frame(n_weeks=40, n_names=120, score_fn=score_fn)
    out = within_top_set_monotonicity(df, mode="decile")
    assert abs(out["within_set_ic_vs_label_rank"]["mean"]) < 0.15
    assert abs(out["within_set_ic_vs_label_rank"]["t_nw"]) < 3.0


def test_within_top_set_verdict_label_detectable_dollar_null():
    # The branch that fired in production: within-set IC vs label_rank is
    # statistically detectable, while fwd_ret IC and the bucket spread are
    # null. The verdict must describe the label correctly (industry-only
    # residualization) and must not claim industry/beta residualization.
    rng = np.random.default_rng(5)
    dates = pd.date_range("2020-01-03", periods=40, freq="7D")
    n = 100
    rows = []
    for d in dates:
        label = rng.normal(size=n)
        pred = label + 0.3 * rng.normal(size=n)
        fwd = rng.normal(size=n)  # independent of score and label
        for i in range(n):
            rows.append({"date": d, "ticker": f"T{i:03d}", "pred": pred[i],
                         "label_rank": label[i], "fwd_ret": fwd[i]})
    df = pd.DataFrame(rows)
    out = within_top_set_monotonicity(df, mode="decile")
    assert abs(out["within_set_ic_vs_label_rank"]["t_nw"]) >= 2
    assert abs(out["within_set_ic_vs_fwd_ret"]["t_nw"]) < 2
    assert abs(out["top_minus_bottom_t_nw"]) < 2
    assert "industry-residualized" in out["verdict"]
    assert "NOT raw dollar forward returns" in out["verdict"]
    assert "industry/beta" not in out["verdict"]


# ---------------------------------------------------------------------------
# P2 — residualization machinery


def test_weekly_residualized_ic_collapses_when_score_is_pure_characteristic():
    # score = characteristic only; label independent -> residualized IC ~ 0.
    rng = np.random.default_rng(11)
    dates = pd.date_range("2020-01-03", periods=25, freq="7D")
    rows = []
    for d in dates:
        char = rng.normal(size=80)
        label = rng.normal(size=80)
        pred = 3.0 * char  # score is exactly the characteristic
        for i in range(80):
            rows.append({"date": d, "ticker": f"T{i}", "pred": pred[i],
                         "label_rank": label[i], "char": char[i]})
    df = pd.DataFrame(rows)
    ic, cov = weekly_residualized_ic(df, ["char"])
    assert abs(ic.mean()) < 0.05
    assert cov["n_weeks"] == 25


def test_weekly_residualized_ic_survives_independent_signal():
    # score = char + label (informative independent signal): residualizing on
    # char removes only the characteristic part; IC vs label survives.
    rng = np.random.default_rng(13)
    dates = pd.date_range("2020-01-03", periods=25, freq="7D")
    rows = []
    for d in dates:
        char = rng.normal(size=80)
        label = rng.normal(size=80)
        pred = char + label
        for i in range(80):
            rows.append({"date": d, "ticker": f"T{i}", "pred": pred[i],
                         "label_rank": label[i], "char": char[i]})
    df = pd.DataFrame(rows)
    base, _ = weekly_residualized_ic(df, [])
    resid_ic, _ = weekly_residualized_ic(df, ["char"])
    assert base.mean() == pytest.approx(np.sqrt(0.5), abs=0.08)
    assert resid_ic.mean() > 0.5
    assert resid_ic.mean() > base.mean() - 0.01


def test_weekly_residualized_ic_records_dropped_columns():
    # A requested characteristic absent from the frame must be recorded as
    # dropped rather than silently weakening the joint removal.
    rng = np.random.default_rng(31)
    dates = pd.date_range("2020-01-03", periods=10, freq="7D")
    rows = []
    for d in dates:
        c1 = rng.normal(size=60)
        label = rng.normal(size=60)
        pred = c1 + label
        for i in range(60):
            rows.append({"date": d, "ticker": f"T{i}", "pred": pred[i],
                         "label_rank": label[i], "c1": c1[i]})
    df = pd.DataFrame(rows)
    ic, cov = weekly_residualized_ic(df, ["c1", "c2_missing"])
    assert cov["x_columns"] == ["c1"]
    assert cov["x_columns_dropped"] == ["c2_missing"]
    assert cov["n_weeks"] == 10
    assert cov["min_complete_cases"] == 60
    assert cov["mean_complete_cases"] == pytest.approx(60.0)


def test_orthogonalization_table_missing_chars_and_retention():
    rng = np.random.default_rng(37)
    dates = pd.date_range("2020-01-03", periods=10, freq="7D")
    rows = []
    for d in dates:
        c1 = rng.normal(size=60)
        label = rng.normal(size=60)
        pred = c1 + label
        for i in range(60):
            rows.append({"date": d, "ticker": f"T{i}", "pred": pred[i],
                         "label_rank": label[i], "c1": c1[i]})
    df = pd.DataFrame(rows)
    df.loc[df.sample(frac=0.1, random_state=1).index, "c1"] = np.nan
    out = orthogonalization_table(df, ["c1", "c2_missing"])
    assert out["missing_characteristics"] == ["c2_missing"]
    assert out["characteristics"] == ["c1"]
    s = out["sample"]
    assert s["frac_rows_retained"] == pytest.approx(
        s["rows_common_complete_case"] / s["rows_input"])
    assert s["frac_rows_retained"] == pytest.approx(0.9)
    # Joint removal must actually use only the surviving characteristic; the
    # dropped column is disclosed at the table level (missing_characteristics).
    assert out["joint_all_characteristics"]["coverage"]["x_columns"] == ["c1"]


def test_orthogonalization_table_joint_structure():
    rng = np.random.default_rng(17)
    dates = pd.date_range("2020-01-03", periods=20, freq="7D")
    rows = []
    for d in dates:
        c1 = rng.normal(size=90)
        c2 = rng.normal(size=90)
        label = 0.8 * c2 + 0.6 * rng.normal(size=90)
        pred = c1 + c2
        for i in range(90):
            rows.append({"date": d, "ticker": f"T{i}", "pred": pred[i],
                         "label_rank": label[i], "c1": c1[i], "c2": c2[i]})
    df = pd.DataFrame(rows)
    out = orthogonalization_table(df, ["c1", "c2"])
    assert out["sample"]["rows_common_complete_case"] == 20 * 90
    assert set(out["single_characteristic"]) == {"c1", "c2"}
    # Removing the uninformative c1 keeps IC; removing c2 (the label driver)
    # or both reduces it sharply.
    ic_c1 = out["single_characteristic"]["c1"]["mean"]
    ic_c2 = out["single_characteristic"]["c2"]["mean"]
    ic_all = out["joint_all_characteristics"]["mean"]
    assert ic_c1 > ic_c2
    assert abs(ic_all) < abs(ic_c2) + 0.05
    assert "verdict" in out


def test_score_characteristic_correlations_sign():
    df = _weekly_frame(n_weeks=10, n_names=60)
    df["char_pos"] = df["pred"] * 2.0 + 1.0   # perfectly correlated
    df["char_neg"] = -df["pred"]             # perfectly anti-correlated
    out = score_characteristic_correlations(df, ["char_pos", "char_neg"])
    assert out["char_pos"]["mean"] == pytest.approx(1.0)
    assert out["char_neg"]["mean"] == pytest.approx(-1.0)


# ---------------------------------------------------------------------------
# P3 — monthly long-book machinery


def _tiny_panel():
    """60 business days, 5 tickers with distinct drifts, plus a market."""
    dates = pd.bdate_range("2020-01-03", periods=60)
    rows = []
    drifts = {"AAA": 0.003, "BBB": 0.001, "CCC": 0.0, "DDD": -0.001, "SPY": 0.0005}
    for t, mu in drifts.items():
        px = 100.0
        for d in dates:
            px *= (1.0 + mu)
            rows.append({"Date": d, "Ticker": t, "Open": px, "Close": px,
                         "RawClose": px, "Volume": 1e6})
    return pd.DataFrame(rows), dates


def test_monthly_top_n_returns_picks_winners_and_respects_boundary():
    panel, _ = _tiny_panel()
    # Predict every Friday; AAA is always top score.
    fridays = pd.date_range("2020-01-03", "2020-03-20", freq="7D")
    rows = []
    for d in fridays:
        for t, s in {"AAA": 9.0, "BBB": 5.0, "CCC": 1.0, "DDD": 0.0}.items():
            rows.append({"date": d, "ticker": t, "pred": s})
    pred = pd.DataFrame(rows)
    ser = monthly_top_n_returns(pred, panel, top_n=1, market_ticker="SPY",
                              holdout_start=pd.Timestamp("2020-04-01"))
    assert len(ser) >= 2
    # AAA drifts +0.3%/day vs SPY +0.05%/day: positive excess every period.
    assert (ser["ret_port"] > ser["ret_market"]).all()
    assert (ser["n_names"] == 1).all()
    # Strict boundary: every exit session is before the holdout start.
    assert (ser["exit_date"] < pd.Timestamp("2020-04-01")).all()


def test_monthly_top_n_returns_drops_holdout_crossing_period():
    panel, _ = _tiny_panel()
    fridays = pd.date_range("2020-01-03", "2020-03-20", freq="7D")
    rows = []
    for d in fridays:
        for t, s in {"AAA": 9.0, "BBB": 5.0, "CCC": 1.0, "DDD": 0.0}.items():
            rows.append({"date": d, "ticker": t, "pred": s})
    pred = pd.DataFrame(rows)
    # Holdout starting mid-sample truncates the series at the boundary: the
    # Jan->Feb window exits 2020-02-10 (strictly before the start) and is kept;
    # the Feb->Mar window exits after it and is dropped.
    ser = monthly_top_n_returns(pred, panel, top_n=1, market_ticker="SPY",
                              holdout_start=pd.Timestamp("2020-02-11"))
    assert len(ser) >= 1
    assert (ser["exit_date"] < pd.Timestamp("2020-02-11")).all()
    # A boundary exactly equal to the exit session is excluded (strict <).
    ser_edge = monthly_top_n_returns(pred, panel, top_n=1, market_ticker="SPY",
                                     holdout_start=pd.Timestamp("2020-02-10"))
    assert len(ser_edge) == 0


def test_nw_ols_recovers_alpha_beta():
    rng = np.random.default_rng(23)
    x = rng.normal(0.005, 0.04, size=120)
    y = 0.01 + 1.3 * x + rng.normal(0.0, 0.02, size=120)
    out = nw_ols(y, x, lag=3)
    assert out["alpha"] == pytest.approx(0.01, abs=0.01)
    assert out["beta"] == pytest.approx(1.3, abs=0.15)
    assert out["n"] == 120
    assert out["r2"] > 0.5


def test_nw_ols_zero_alpha_has_small_t():
    rng = np.random.default_rng(29)
    x = rng.normal(0.005, 0.04, size=120)
    y = 1.0 * x + rng.normal(0.0, 0.02, size=120)
    out = nw_ols(y, x, lag=3)
    assert abs(out["t_alpha_nw"]) < 2.5


def test_long_book_attribution_structure():
    panel, _ = _tiny_panel()
    fridays = pd.date_range("2020-01-03", "2020-03-20", freq="7D")
    rows = []
    for d in fridays:
        for t, s in {"AAA": 9.0, "BBB": 5.0, "CCC": 1.0, "DDD": 0.0}.items():
            rows.append({"date": d, "ticker": t, "pred": s})
    pred = pd.DataFrame(rows)
    out = long_book_attribution(pred, panel, top_n=1, market_ticker="SPY",
                                holdout_start=pd.Timestamp("2020-04-01"))
    assert out["n_periods"] >= 2
    assert "ols_vs_market_ticker" in out and "excess_vs_market" in out
    assert out["excess_vs_market"]["monthly_mean"] > 0
    assert "verdict" in out and "disclosure" in out


def test_long_book_ew_universe_self_weight_disclosed():
    # The EW-universe sensitivity proxy contains the top-N names; the
    # self-weight and its conservative direction must be reported.
    panel, _ = _tiny_panel()
    fridays = pd.date_range("2020-01-03", "2020-03-20", freq="7D")
    rows = []
    for d in fridays:
        for t, s in {"AAA": 9.0, "BBB": 5.0, "CCC": 1.0, "DDD": 0.0}.items():
            rows.append({"date": d, "ticker": t, "pred": s})
    pred = pd.DataFrame(rows)
    out = long_book_attribution(pred, panel, top_n=1, market_ticker="SPY",
                                holdout_start=pd.Timestamp("2020-04-01"))
    assert out["mean_universe_size"] == pytest.approx(4.0)
    assert out["ew_universe_self_weight"] == pytest.approx(1.0 / 4.0)
    assert "self-weight" in out["disclosure"]
    assert "attenuates" in out["disclosure"]


# ---------------------------------------------------------------------------
# P4 — proxy check


def test_proxy_check_flags_strong_lowvol_loading():
    corr = {
        "vol_60d_ann": {"mean": -0.62, "median": -0.6, "t_nw": -8.0,
                        "frac_positive": 0.0, "n": 100},
        "mom_12_1": {"mean": 0.2, "median": 0.2, "t_nw": 3.0,
                     "frac_positive": 0.7, "n": 100},
        "log_adv_dollar": {"mean": -0.55, "median": -0.5, "t_nw": -6.0,
                           "frac_positive": 0.1, "n": 100},
    }
    out = proxy_check(corr)
    assert out["strongest_loading"]["characteristic"] == "vol_60d_ann"
    assert "vol_60d_ann" in out["strong_low_vol_liquidity_loadings"]
    assert "log_adv_dollar" in out["strong_low_vol_liquidity_loadings"]
    assert "proxy" in out["verdict"]


def test_proxy_check_no_strong_loadings():
    corr = {
        "mom_12_1": {"mean": 0.1, "median": 0.1, "t_nw": 1.0,
                     "frac_positive": 0.6, "n": 100},
        "rev_1w": {"mean": -0.05, "median": -0.05, "t_nw": -0.5,
                   "frac_positive": 0.4, "n": 100},
    }
    out = proxy_check(corr)
    assert out["strong_low_vol_liquidity_loadings"] == []
    assert "not a pure low-vol/liquidity proxy" in out["verdict"]
