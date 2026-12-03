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
    feature_variant_dollar_null_statement,
    innovation_ic_inference_calibration,
    lagged_ic_controlling_current_score,
    lagged_ic_decay,
    market_beta_residual,
    minimum_detectable_weekly_ic_effect,
    persistence_only_null_calibration,
    score_innovation_ic,
    score_turnover_metrics,
    simulate_noisy_static_innovation_null,
    simulate_small_timing_alternative,
    simulate_static_premium_retention_null,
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


def test_score_innovation_ic_synthetic_rank_change_math():
    # Week 0 score ranks are 1..30. Week 1 uses a non-monotonic permutation,
    # so score-level and score-innovation orderings are distinct. A label equal
    # to the signed innovation must produce innovation IC exactly +1 while the
    # matched level IC is materially below 1; this verifies that the innovation
    # column rather than the contemporaneous level is driving the statistic.
    n = 30
    perm = np.random.default_rng(0).permutation(n)
    week1_rank_position = np.argsort(np.argsort(perm)) + 1
    innovation = week1_rank_position / n - (np.arange(n) + 1) / n
    rows = []
    for w in range(2):
        d = pd.Timestamp("2020-01-03") + pd.Timedelta(days=7 * w)
        for i in range(n):
            score = float(i) if w == 0 else float(perm[i])
            label = score / n if w == 0 else float(innovation[i])
            rows.append({"date": d, "ticker": f"T{i}", "pred": score,
                         "label_rank": label})
    out = score_innovation_ic(pd.DataFrame(rows), min_n=20)
    assert out["n_transitions"] == 1
    assert np.isclose(out["innovation_ic"]["mean"], 1.0)
    assert 0.68 < out["level_ic_matched_innovation_sample"]["mean"] < 0.69


def test_lagged_ic_controlling_current_score_static_level_synthetic():
    # Outcomes are exactly the contemporaneous current score.  After linearly
    # residualizing lagged score ranks on current score ranks, the partial-rank
    # IC must vanish numerically even though raw lagged IC is very high.
    rng = np.random.default_rng(11)
    n = 100
    base = rng.normal(size=n)
    rows = []
    for w in range(8):
        d = pd.Timestamp("2020-01-03") + pd.Timedelta(days=7 * w)
        score = base + rng.normal(scale=0.1, size=n)
        for i, s in enumerate(score):
            rows.append({"date": d, "ticker": f"T{i}", "pred": float(s),
                         "label_rank": float(s)})
    out = lagged_ic_controlling_current_score(pd.DataFrame(rows), min_n=20)
    assert out["n_transitions"] == 7
    assert out["raw_lagged_ic_matched"]["mean"] > 0.95
    assert abs(out["residualized_lagged_ic"]["mean"]) < 1e-10
    assert np.isclose(out["current_score_ic_matched"]["mean"], 1.0)
    assert "rank-residual" in out["methodology"]


def test_static_premium_null_calibration_machinery_ar1():
    out = simulate_static_premium_retention_null(
        n_weeks=100, n_names=200, score_autocorr=0.9,
        target_contemporaneous_ic=0.05, n_sims=5, seed=123)
    assert out["n_sims"] == 5
    assert len(out["retention_ratio_draws"]) == 5
    assert np.isclose(out["analytical_expected_retention_ratio"], 0.9)
    assert abs(out["retention_ratio_mean"] - 0.9) < 0.08
    assert abs(out["simulated_contemporaneous_ic_mean"] - 0.05) < 0.02


def test_innovation_ic_minimum_detectable_effect_math():
    out = minimum_detectable_weekly_ic_effect(0.0404, 415)
    assert np.isclose(out["standard_error"], 0.0404 / np.sqrt(415))
    assert np.isclose(out["minimum_detectable_abs_mean_ic"], 0.005555986144824555)
    assert "independent weekly" in out["assumption"]


def test_noisy_static_innovation_calibration_is_zero_centered_and_matched():
    out = simulate_noisy_static_innovation_null(
        n_weeks=80, n_names=150, score_rank_autocorr=0.9,
        target_contemporaneous_ic=0.05, n_sims=5, seed=33)
    assert out["n_sims"] == 5
    assert abs(out["innovation_ic_panel_mean_mean"]) < 0.01
    assert out["innovation_ic_panel_mean_ci_lower"] < 0.0 < out["innovation_ic_panel_mean_ci_upper"]
    assert abs(out["simulated_score_rank_autocorrelation_mean"] - 0.9) < 0.02
    assert abs(out["simulated_contemporaneous_ic_mean"] - 0.05) < 0.015
    assert 0.0 < out["measurement_noise_variance_share_of_measured_score"] < 0.2


def test_small_timing_alternative_calibration_positive_and_attenuated():
    out = simulate_small_timing_alternative(
        n_weeks=80, n_names=150, score_rank_autocorr=0.9,
        target_contemporaneous_ic=0.05, n_sims=5, seed=34)
    assert out["timing_variance_share"] == 0.10
    assert out["innovation_ic_panel_mean_mean"] > 0.0
    assert out["linear_raw_innovation_association_before_ranking"] > 0.0
    assert out["score_measurement_noise_variance_relative_to_signal"] > 0.0
    assert abs(out["simulated_score_rank_autocorrelation_mean"] - 0.9) < 0.02
    assert abs(out["simulated_contemporaneous_ic_mean"] - 0.05) < 0.015


def test_innovation_ic_inference_calibration_combines_mde_and_models():
    rng = np.random.default_rng(2)
    n_weeks, n_names = 12, 30
    c = rng.normal(size=n_names)
    rows = []
    for w in range(n_weeks):
        d = pd.Timestamp("2020-01-03") + pd.Timedelta(days=7 * w)
        score = c + rng.normal(scale=0.35, size=n_names)
        label = 0.2 * c + rng.normal(size=n_names)
        for i in range(n_names):
            rows.append({"date": d, "ticker": f"T{i}", "pred": score[i],
                         "label_rank": label[i]})
    pred = pd.DataFrame(rows)
    probe = score_innovation_ic(pred, min_n=20)
    out = innovation_ic_inference_calibration(
        pred, probe, score_rank_autocorr=0.8, target_contemporaneous_ic=0.1,
        n_sims=2, seed=44)
    assert out["observed_innovation_ic_mean"] == probe["innovation_ic"]["mean"]
    assert out["minimum_detectable_effect"]["n_weeks"] == probe["n_transitions"]
    assert out["noisy_static_latent_model"]["n_sims"] == 2
    assert out["small_timing_alternative"]["n_sims"] == 2
    assert "small_timing_power_at_observed_precision" in out


def test_retention_null_converts_spearman_autocorr_and_reports_resolution():
    pred = small_prediction_frame(n_weeks=3)
    lag = lagged_ic_decay(pred)
    out = persistence_only_null_calibration(pred, lag, 0.9, n_sims=2, seed=8)
    expected = 2.0 * np.sin(np.pi * 0.9 / 6.0)
    assert np.isclose(out["input_score_rank_autocorrelation"], 0.9)
    assert np.isclose(out["gaussian_ar_coefficient_used"], expected)
    assert np.isclose(out["score_autocorrelation"], expected)
    assert "simulated_score_rank_autocorrelation_mean" in out
    assert "score_rank_autocorrelation_match_error" in out
    assert "of 2 draws" in out["mc_resolution_statement"]


def test_score_turnover_metrics_zero_for_perfectly_persistent_scores():
    out = score_turnover_metrics(small_prediction_frame(n_weeks=3))
    assert out["n_transitions"] == 2
    assert np.isclose(out["top_decile_membership_churn"]["mean"], 0.0)
    assert np.isclose(out["mean_abs_percentile_rank_change"]["mean"], 0.0)
    assert np.isclose(out["score_weighted_one_way_turnover"]["mean"], 0.0)
    assert np.isclose(out["score_weighted_one_way_turnover_annualized_simple"], 0.0)


def test_feature_variant_dollar_null_statement_programmatic():
    report = {"variants": {}}
    for name in ["FUND_ONLY", "FUND_PURE_ONLY", "PRICE_ONLY", "MINUS_REVERSAL", "REVERSAL_ONLY"]:
        report["variants"][name] = {"raw_fwd_ret_deciles": {"bootstrap": {
            "top_minus_bottom": {"ci_lower": -1.0, "ci_upper": 2.0}}}}
    txt = feature_variant_dollar_null_statement(report)
    assert "even before multiple-comparison adjustment" in txt
    assert "every feature-variant raw-dollar D10-D1 bootstrap 95% interval contains zero" in txt
    assert "no variant's dollar spread is statistically distinguishable from zero" in txt
