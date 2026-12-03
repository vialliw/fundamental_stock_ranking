import numpy as np
import pandas as pd

from stock_fundamental.statarb.decomp42 import (
    FUND_ALL_BASE,
    FUND_PURE_BASE,
    PRICE_VOLUME_BASE,
    REVERSAL_BASE,
    assign_deciles,
    cross_sectional_residualize,
    decile_metrics,
    feature_subsets,
    industry_median_residual,
    market_beta_residual,
    with_disp,
)


def certified_like_columns():
    base = [
        "abnormal_vol", "amihud", "book_price", "earnings_yield", "fcf_margin",
        "gross_profitability", "idio_vol", "mom_12_1", "mom_6_1", "resid_cum5",
        "resid_z", "rev_1m", "rev_1w", "roe", "turnover_chg", "vol_20d",
        "vol_of_vol",
    ]
    out = []
    for c in base:
        out.extend([c, c + "_disp"])
    return out


def test_feature_subsets_exact_specification():
    cols = certified_like_columns()
    s = feature_subsets(cols)
    assert len(cols) == 34
    assert len(s["FUND_ONLY"]) == 10
    assert len(s["FUND_PURE_ONLY"]) == 6
    assert len(s["PRICE_ONLY"]) == 24
    assert len(s["MINUS_REVERSAL"]) == 26
    assert len(s["REVERSAL_ONLY"]) == 8

    assert set(s["FUND_ONLY"]) == set(with_disp(FUND_ALL_BASE))
    assert set(s["FUND_PURE_ONLY"]) == set(with_disp(FUND_PURE_BASE))
    assert set(s["PRICE_ONLY"]) == set(with_disp(PRICE_VOLUME_BASE))
    assert set(s["REVERSAL_ONLY"]) == set(with_disp(REVERSAL_BASE))

    forbidden = set(with_disp(REVERSAL_BASE))
    assert forbidden.isdisjoint(s["MINUS_REVERSAL"])
    assert "mom_12_1" in s["MINUS_REVERSAL"]
    assert "roe_disp" in s["MINUS_REVERSAL"]
    # preserving certified order makes positional model inputs comparable
    assert s["PRICE_ONLY"] == [c for c in cols if c in set(with_disp(PRICE_VOLUME_BASE))]


def test_assign_deciles_balanced_and_deterministic():
    scores = pd.Series(np.arange(20, dtype=float))
    d = assign_deciles(scores)
    assert d.value_counts().sort_index().tolist() == [2] * 10
    assert d.iloc[0] == 1
    assert d.iloc[-1] == 10
    tied = pd.Series([1.0] * 20)
    dt = assign_deciles(tied)
    assert dt.value_counts().sort_index().tolist() == [2] * 10


def test_decile_metrics_synthetic_monotonic():
    rows = []
    for date in ["2020-01-03", "2020-01-10"]:
        for i in range(20):
            dec = i // 2 + 1
            rows.append({"date": pd.Timestamp(date), "ticker": f"T{i}",
                         "pred": float(i), "fwd_ret": dec * 0.001})
    out = decile_metrics(pd.DataFrame(rows), "fwd_ret")
    assert out["n_weeks"] == 2
    assert out["decile_mean_bps"]["1"] == 10.0
    assert out["decile_mean_bps"]["10"] == 100.0
    assert np.isclose(out["top_minus_bottom_bps"], 90.0)
    assert out["monotonic_adjacent_violations"] == 0
    assert out["mean_cross_sectional_count"] == 20.0


def test_cross_sectional_residualize_exact_linear_relation():
    rows = []
    rng = np.random.default_rng(4)
    for date in pd.date_range("2020-01-03", periods=3, freq="7D"):
        x1 = rng.normal(size=30)
        x2 = rng.normal(size=30)
        y = 0.7 + 2.0 * x1 - 3.0 * x2
        for i in range(30):
            rows.append({"date": date, "ticker": f"T{i}", "pred": y[i],
                         "x1": x1[i], "x2": x2[i]})
    rr = cross_sectional_residualize(pd.DataFrame(rows), "pred", ["x1", "x2"])
    assert len(rr) == 90
    assert np.max(np.abs(rr["residual"])) < 1e-10


def test_cross_sectional_residualize_orthogonal_to_regressors():
    rng = np.random.default_rng(8)
    x = rng.normal(size=40)
    y = 3 + 0.5 * x + rng.normal(scale=0.2, size=40)
    df = pd.DataFrame({"date": pd.Timestamp("2020-01-03"),
                       "ticker": [f"T{i}" for i in range(40)],
                       "pred": y, "rev_1w": x})
    rr = cross_sectional_residualize(df, "pred", ["rev_1w"])
    z = rr.set_index("ticker").join(df.set_index("ticker"), rsuffix="_x")
    assert abs((z["residual"] * z["rev_1w"]).mean()) < 1e-10
    assert abs(z["residual"].mean()) < 1e-10


def test_industry_median_and_beta_residual_math():
    df = pd.DataFrame({
        "date": [pd.Timestamp("2020-01-03")] * 5,
        "ticker": list("ABCDE"),
        "group": ["g1", "g1", "g1", "g2", "g2"],
        "fwd_ret": [0.01, 0.03, 0.05, 0.10, 0.20],
    })
    r = industry_median_residual(df)
    assert np.allclose(r.iloc[:3].tolist(), [-0.02, 0.0, 0.02])
    # two-member group median is the mean, so residuals are symmetric
    assert np.allclose(r.iloc[3:].tolist(), [-0.05, 0.05])
    beta = pd.Series([1.0, 2.0, 0.0, 1.0, 1.0])
    spy = pd.Series([0.01] * 5)
    br = market_beta_residual(r, beta, spy)
    assert np.allclose(br.iloc[:3].tolist(), [-0.03, -0.02, 0.02])
