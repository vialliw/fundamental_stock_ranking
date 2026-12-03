import numpy as np
import pandas as pd

from stock_fundamental.statarb.decomp42 import (
    BETA_FIRST_INDUSTRY_COL,
    FUND_ALL_BASE,
    FUND_PURE_BASE,
    INDUSTRY_EXCESS_BETA_COL,
    INDUSTRY_ONLY_COL,
    PRICE_VOLUME_BASE,
    REVERSAL_BASE,
    add_corrected_joint_residual_columns,
    assign_deciles,
    bootstrap_weekly_decile_inference,
    cross_sectional_residualize,
    decile_metrics,
    decile_reconciliation,
    feature_subsets,
    industry_median_residual,
    lagged_ic_decay,
    market_beta_residual,
    week_to_week_rank_autocorrelation,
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


def monotonic_frame(n_weeks=2):
    rows = []
    for w in range(n_weeks):
        date = pd.Timestamp("2020-01-03") + pd.Timedelta(days=7 * w)
        for i in range(20):
            dec = i // 2 + 1
            rows.append({"date": date, "ticker": f"T{i}",
                         "pred": float(i), "fwd_ret": dec * 0.001})
    return pd.DataFrame(rows)


def test_decile_metrics_synthetic_bootstrap_and_no_inversion_count():
    out = decile_metrics(monotonic_frame(), "fwd_ret", n_bootstrap=200)
    assert out["n_weeks"] == 2
    assert out["decile_mean_bps"]["1"] == 10.0
    assert out["decile_mean_bps"]["10"] == 100.0
    assert np.isclose(out["top_minus_bottom_bps"], 90.0)
    assert "monotonic_adjacent_violations" not in out
    assert out["units"]["outcome"] == "bps_per_5d_week"
    boot = out["bootstrap"]
    assert boot["n_draws"] == 200
    assert boot["resampling_unit"] == "week"
    assert len(boot["adjacent_differences"]) == 9
    # The synthetic spread is identical in both weeks, so every week-resample
    # draw has exactly the same spread and the percentile interval collapses.
    assert np.isclose(boot["top_minus_bottom"]["ci_lower"], 90.0)
    assert np.isclose(boot["top_minus_bottom"]["ci_upper"], 90.0)


def test_rank_unit_deciles_do_not_emit_bps_fields():
    df = monotonic_frame().rename(columns={"fwd_ret": "label_rank"})
    df["label_rank"] = df["label_rank"] * 10  # arbitrary rank-unit-like outcome
    out = decile_metrics(df, "label_rank", outcome_unit="rank", n_bootstrap=50)
    assert out["units"]["outcome"] == "rank_units"
    assert "decile_mean_bps" not in out
    assert "top_minus_bottom_bps" not in out
    assert "mean_bps" not in out["weekly_table"][0]
    assert "mean_rank_units" in out["weekly_table"][0]
    assert np.isclose(out["top_minus_bottom"], 0.09)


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
    assert np.allclose(r.iloc[3:].tolist(), [-0.05, 0.05])
    beta = pd.Series([1.0, 2.0, 0.0, 1.0, 1.0])
    spy = pd.Series([0.01] * 5)
    br = market_beta_residual(r, beta, spy)
    assert np.allclose(br.iloc[:3].tolist(), [-0.03, -0.02, 0.02])


def test_corrected_joint_residualization_variants_exact_math():
    # One three-member group makes medians transparent.  Raw returns are
    # [1%,3%,5%], beta is [1,2,0], and market forward return is 1%.
    df = pd.DataFrame({
        "date": [pd.Timestamp("2020-01-03")] * 3,
        "ticker": list("ABC"),
        "group": ["g"] * 3,
        "fwd_ret": [0.01, 0.03, 0.05],
        "beta_mkt": [1.0, 2.0, 0.0],
        "spy_fwd_ret": [0.01] * 3,
    })
    out = add_corrected_joint_residual_columns(df)
    assert np.allclose(out[INDUSTRY_ONLY_COL], [-0.02, 0.0, 0.02])

    # A: beta-first residuals are [0%,1%,5%]; subtract their 1% median.
    assert np.allclose(out["beta_first_market_residual"], [0.0, 0.01, 0.05])
    assert np.allclose(out[BETA_FIRST_INDUSTRY_COL], [-0.01, 0.0, 0.04])

    # B: group median beta is 1, so excess beta is [0,1,-1].  Only that excess
    # exposure is subtracted after industry median subtraction.
    assert np.allclose(out["group_median_beta_mkt"], [1.0, 1.0, 1.0])
    assert np.allclose(out["excess_beta_mkt"], [0.0, 1.0, -1.0])
    assert np.allclose(out[INDUSTRY_EXCESS_BETA_COL], [-0.02, -0.01, 0.03])


def test_weekly_bootstrap_adjacent_difference_keys():
    wd = []
    for w in range(4):
        for dec in range(1, 11):
            wd.append({"date": pd.Timestamp("2020-01-03") + pd.Timedelta(days=7*w),
                       "decile": dec, "mean_ret": 0.001 * dec, "count": 10})
    boot = bootstrap_weekly_decile_inference(pd.DataFrame(wd), n_boot=50, scale=1e4, seed=1)
    assert boot["n_weeks_with_complete_decile_panel"] == 4
    assert "D2_minus_D1" in boot["adjacent_differences"]
    assert "D10_minus_D9" in boot["adjacent_differences"]
    assert "middle_d2_d9_slope_per_decile" in boot
    assert np.isclose(boot["middle_d2_d9_slope_per_decile"]["mean"], 10.0)
    assert np.isclose(boot["top_minus_bottom"]["mean"], 90.0)


def small_prediction_frame(n_weeks=3):
    rows = []
    for w in range(n_weeks):
        d = pd.Timestamp("2020-01-03") + pd.Timedelta(days=7*w)
        for i in range(30):
            rows.append({"date": d, "ticker": f"T{i}", "pred": float(i),
                         "label_rank": (i + 0.5) / 30.0})
    return pd.DataFrame(rows)


def test_week_to_week_rank_autocorrelation_persistent_scores():
    pred = small_prediction_frame()
    ac = week_to_week_rank_autocorrelation(pred, "pred")
    assert len(ac) == 2
    assert np.allclose(ac["spearman_rank_autocorr"], 1.0)
    assert np.all(ac["n_overlap"] == 30)


def test_lagged_ic_decay_persistent_signal_ratio_one():
    pred = small_prediction_frame(n_weeks=3)
    out = lagged_ic_decay(pred)
    assert np.isclose(out["contemporaneous_ic_matched"]["mean"], 1.0)
    assert np.isclose(out["lagged_1w_ic"]["mean"], 1.0)
    assert np.isclose(out["decay_ratio"], 1.0)
    assert "lagged-1w IC mean divided" in out["decay_ratio_definition"]


def test_reconciliation_uses_common_complete_case_intersection():
    base = small_prediction_frame(n_weeks=2)
    dollar = base[["date", "ticker", "label_rank"]].copy()
    dollar["fwd_ret"] = 0.01
    dollar[INDUSTRY_ONLY_COL] = 0.002
    dollar[BETA_FIRST_INDUSTRY_COL] = 0.001
    dollar[INDUSTRY_EXCESS_BETA_COL] = 0.0015
    dollar.loc[0, BETA_FIRST_INDUSTRY_COL] = np.nan
    out = decile_reconciliation({}, base, n_bootstrap=20, dollar=dollar)
    assert out["sample"]["rows_after_prediction_label_merge"] == len(base)
    assert out["sample"]["rows_common_complete_case"] == len(base) - 1
    counts = {k: v["mean_cross_sectional_count"] for k, v in out["spaces"].items()}
    assert len(set(counts.values())) == 1
    assert counts["raw_fwd_ret"] == counts["label_rank"] == 29.5
    for tbl in out["spaces"].values():
        assert "monotonic_adjacent_violations" not in tbl
        assert "bootstrap" in tbl
    assert "nw_t_ratio" not in str(out.get("rank_dollar_reconciliation", {})).lower()
    assert out["rank_dollar_reconciliation"]["t_ratio_metric_withdrawn"] is True
