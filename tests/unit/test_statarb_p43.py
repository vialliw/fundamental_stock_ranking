import numpy as np
import pandas as pd

from stock_fundamental.statarb.longhorizon43 import (
    PAIR_LONG_SHARE,
    PAIR_SHORT_SHARE,
    annualization_scale,
    annualize_mean_return,
    build_horizon_label_frame,
    choose_nonoverlap_step,
    concentrated_grid_cell,
    concentrated_membership,
    concentrated_schedule_costs,
    concentrated_formation_table,
    concentrated_weights,
    entry_indices_after_feature,
    estimate_retail_cost_drag,
    long_short_decomposition,
    moving_block_bootstrap_mean_ci,
    retail_delta_cost,
    nonoverlapping_grid_inference,
    regime_spread_sensitivity,
    run_concentrated_pair_grid,
    select_rebalance_dates,
    simulate_staggered_ladder,
    top_bottom_spread,
    decile_mean_matrix,
)


def synthetic_panel():
    dates = pd.date_range("2020-01-03", periods=8, freq="B")
    rows = []
    # T1: open 10 on entry Monday, close 12 on the third trading day.
    t1_open = [11.0, 10.0, 10.5, 11.0, 11.0, 11.0, 11.0, 11.0]
    t1_close = [11.0, 10.2, 11.8, 12.0, 11.5, 11.5, 11.5, 11.5]
    for i, d in enumerate(dates):
        rows.append({"Date": d, "Ticker": "T1", "Open": t1_open[i],
                     "Close": t1_close[i], "RawClose": t1_close[i], "Volume": 1e6})
        rows.append({"Date": d, "Ticker": "T2", "Open": 20.0,
                     "Close": 20.0 + i, "RawClose": 20.0 + i, "Volume": 1e6})
    return pd.DataFrame(rows), dates


def test_entry_indices_strictly_after_feature_friday():
    _, dates = synthetic_panel()
    idx = entry_indices_after_feature(pd.DatetimeIndex([dates[0]]), dates)
    assert idx.tolist() == [1.0]
    # A feature timestamp on a non-trading weekend also maps to Monday.
    idx_weekend = entry_indices_after_feature(pd.DatetimeIndex([pd.Timestamp("2020-01-04")]), dates)
    assert idx_weekend.tolist() == [1.0]


def test_label_alignment_open_entry_to_hth_close_counting_entry():
    panel, dates = synthetic_panel()
    lab = build_horizon_label_frame(
        panel, 3, feature_dates=pd.DatetimeIndex([dates[0]]), members=None, classification=None)
    row = lab[lab["ticker"] == "T1"].iloc[0]
    assert row["entry_date"] == dates[1]
    assert row["exit_date"] == dates[3]  # Monday day 1, Wednesday day 3
    assert np.isclose(row["fwd_ret"], 12.0 / 10.0 - 1.0)
    assert row["entry_pos"] == 1.0
    assert row["exit_pos"] == 3.0


def test_industry_group_median_residual_math():
    panel, dates = synthetic_panel()
    # Add a third name so the industry median is well defined.
    extra = []
    for d in dates:
        extra.append({"Date": d, "Ticker": "T3", "Open": 30.0,
                      "Close": 30.0, "RawClose": 30.0, "Volume": 1e6})
    panel = pd.concat([panel, pd.DataFrame(extra)], ignore_index=True)
    members = pd.DataFrame({"date": [dates[0]] * 3, "ticker": ["T1", "T2", "T3"]})
    cls = pd.DataFrame({"ticker": ["T1", "T2", "T3"],
                        "sector": ["S"] * 3, "industry": ["I"] * 3})
    lab = build_horizon_label_frame(panel, 3, pd.DatetimeIndex([dates[0]]),
                                    members=members, classification=cls, min_group_n=3)
    vals = lab.set_index("ticker")["fwd_ret"]
    med = vals.median()
    got = lab.set_index("ticker")["resid_industry"]
    assert np.allclose(got, vals - med)


def test_annualization_math():
    assert np.isclose(annualization_scale(63), 252.0 / 63.0)
    assert np.isclose(annualize_mean_return(0.01, 63), 0.04)
    assert np.isclose(annualize_mean_return(0.02, 252), 0.02)


def test_nonoverlap_step_uses_trading_position_gaps_not_week_count():
    # Five-position spacing (weekly) is insufficient for H=10; every second
    # feature date gives a gap of exactly 10 trading positions.
    pos = pd.Series(np.arange(12) * 5.0)
    assert choose_nonoverlap_step(pos, 10) == 2
    spread = pd.Series([0.01] * 12, index=pd.date_range("2020-01-03", periods=12, freq="7D"))
    out = nonoverlapping_grid_inference(spread, pos, 10)
    assert out["step_feature_dates"] == 2
    assert out["n_grids"] == 2
    assert len(out["grids"]) == 2
    assert all(g["n"] == 6 for g in out["grids"])
    assert np.isclose(out["aggregate"]["mean_of_grid_annualized_spreads"],
                      0.01 * 252.0 / 10.0)


def test_rebalance_date_selection_first_feature_per_frequency():
    dates = pd.DatetimeIndex([
        "2020-01-03", "2020-01-10", "2020-02-07", "2020-02-14",
        "2020-04-03", "2020-07-03", "2020-08-07", "2021-01-08",
    ])
    assert list(select_rebalance_dates(dates, "monthly")) == list(pd.DatetimeIndex([
        "2020-01-03", "2020-02-07", "2020-04-03", "2020-07-03", "2020-08-07", "2021-01-08"]))
    assert list(select_rebalance_dates(dates, "quarterly")) == list(pd.DatetimeIndex([
        "2020-01-03", "2020-04-03", "2020-07-03", "2021-01-08"]))
    assert list(select_rebalance_dates(dates, "semi_annual")) == list(pd.DatetimeIndex([
        "2020-01-03", "2020-07-03", "2021-01-08"]))
    assert list(select_rebalance_dates(dates, "annual")) == list(pd.DatetimeIndex([
        "2020-01-03", "2021-01-08"]))


def cost_synthetic_inputs(n=40):
    dates = pd.DatetimeIndex(["2020-01-03", "2020-02-07", "2020-03-06"])
    tickers = [f"T{i}" for i in range(n)]
    rows = []
    # Reversing the ranking creates high but deterministic rank churn.
    for j, d in enumerate(dates):
        order = np.arange(n) if j % 2 == 0 else np.arange(n)[::-1]
        for i, t in enumerate(tickers):
            rows.append({"date": d, "ticker": t, "pred": float(order[i])})
    pred = pd.DataFrame(rows)
    raw_close = pd.DataFrame(100.0, index=dates, columns=tickers)
    adv = pd.DataFrame(1000.0, index=dates, columns=tickers)
    return pred, dates, raw_close, adv


def test_retail_cost_drag_annualizes_transition_cost_and_enforces_ticket_cap():
    pred, dates, raw_close, adv = cost_synthetic_inputs()
    out = estimate_retail_cost_drag(pred, dates, raw_close, adv,
                                    "monthly", book_size=100000.0, ticket_cap=8000.0)
    assert out["n_transition_rebalances"] == 2
    assert out["n_cost_events"] > 0
    assert out["mean_cost_per_rebalance_return"] > 0
    assert np.isclose(out["annual_cost_drag_return"],
                      out["mean_cost_per_rebalance_return"] * 12.0)
    assert np.isclose(out["annual_cost_drag_bps_of_book"],
                      out["annual_cost_drag_return"] * 1e4)
    assert out["annual_turnover_total_traded_per_book"] > 0
    # With 4 long and 4 short decile names in this synthetic, the $8k cap is
    # below the uncapped $25k per-name weight: 8 x 0.08 gross / 2 = 0.32.
    assert np.isclose(out["mean_deployment_fraction_vs_gross2"], 0.32)


def test_decile_spread_matrix_math():
    rows = []
    for i in range(20):
        rows.append({"date": pd.Timestamp("2020-01-03"), "ticker": f"T{i}",
                     "pred": float(i), "fwd_ret": 0.01 if i >= 18 else (0.0 if i < 2 else 0.005)})
    dm = decile_mean_matrix(pd.DataFrame(rows), "fwd_ret")
    sp = top_bottom_spread(dm)
    assert np.isclose(sp.iloc[0], 0.01)
    assert np.isclose(dm.loc[pd.Timestamp("2020-01-03"), 1], 0.0)
    assert np.isclose(dm.loc[pd.Timestamp("2020-01-03"), 10], 0.01)


def decomposition_synthetic():
    d = pd.Timestamp("2020-01-03")
    rows = []
    for i in range(20):
        # Bottom two total 1%, top two total 3%, middle total 2%.
        ret = 0.01 if i < 2 else (0.03 if i >= 18 else 0.02)
        resid = 0.002 if i < 2 else (0.006 if i >= 18 else 0.004)
        rows.append({"date": d, "ticker": f"T{i}", "pred": float(i),
                     "fwd_ret": ret, "resid_industry": resid,
                     "entry_pos": 1.0, "exit_pos": 11.0,
                     "entry_date": d, "exit_date": d})
    merged = pd.DataFrame(rows)
    ep = pd.Series([1.0], index=[d])
    spy = pd.Series([0.015], index=[d])
    return merged, ep, spy


def test_long_short_decomposition_benchmarks_and_short_sign():
    merged, ep, spy = decomposition_synthetic()
    out = long_short_decomposition(merged, ep, 10, spy)
    bspy = out["benchmarks"]["spy"]
    assert np.isclose(bspy["long_only_excess"]["mean_horizon_excess"], 0.015)
    assert np.isclose(bspy["bottom_decile_excess_before_shorting"]["mean_horizon_excess"], -0.005)
    # Bottom decile underperforms SPY, so shorting it adds +0.5%.
    assert np.isclose(bspy["short_leg_contribution"]["mean_horizon_contribution"], 0.005)
    bind = out["benchmarks"]["industry_median"]
    # Bottom decile beats its industry median, so shorting it costs 0.2%.
    assert np.isclose(bind["short_leg_contribution"]["mean_horizon_contribution"], -0.002)
    assert np.isclose(out["raw_totals"]["d10_top"]["mean_horizon_total_return"], 0.03)


def test_block_bootstrap_constant_series_and_regime_exclusion():
    ci = moving_block_bootstrap_mean_ci(pd.Series([0.01] * 30), 3, n_boot=25)
    assert np.isclose(ci["mean"], 0.01)
    assert np.isclose(ci["ci95_low"], 0.01)
    dates = pd.DatetimeIndex(["2019-01-04", "2020-01-03", "2021-01-08"])
    s = pd.Series([0.01, 0.10, 0.02], index=dates)
    reg = regime_spread_sensitivity(s, 10)
    assert np.isclose(reg["exclude_2020_formation_year"]["mean_horizon_spread"], 0.015)
    assert reg["rolling_3y_windows"]


def test_staggered_ladder_outputs_endpoint_cost_and_borrow_scenarios():
    merged, _, _ = decomposition_synthetic()
    # Repeat the same cross-section over enough weekly formation dates for a tiny ladder.
    frames = []
    for j, d in enumerate(pd.date_range("2020-01-03", periods=8, freq="7D")):
        x = merged.copy()
        x["date"] = d
        x["entry_date"] = d
        x["exit_date"] = d + pd.Timedelta(days=14)
        frames.append(x)
    df = pd.concat(frames, ignore_index=True)
    pred = df[["date", "ticker", "pred"]]
    lab = df[["date", "ticker", "fwd_ret", "resid_industry", "entry_date", "exit_date", "entry_pos", "exit_pos"]]
    tickers = [f"T{i}" for i in range(20)]
    dates = pd.DatetimeIndex(sorted(df["date"].unique()))
    raw_close = pd.DataFrame(100.0, index=dates, columns=tickers)
    adv = pd.DataFrame(1000.0, index=dates, columns=tickers)
    sim = simulate_staggered_ladder(pred, lab, 10, raw_close, adv, 100000.0, "long_short")
    assert sim["available"]
    assert sim["n_cohorts"] == 2
    assert sim["transaction_cost_total_per_book"] > 0
    assert set(sim["borrow_scenarios"]) == {"0.000", "0.005", "0.010", "0.030"}
    assert sim["borrow_scenarios"]["0.030"]["net_annualized_return"] < sim["borrow_scenarios"]["0.000"]["net_annualized_return"]


def test_vectorized_retail_delta_cost_matches_scalar_event_model():
    from stock_fundamental.statarb.experiments import retail_event_cost_details, retail_settings
    d = pd.Timestamp("2020-01-03")
    tickers = ["A", "B", "C"]
    raw_close = pd.DataFrame([[50.0, 100.0, 25.0]], index=[d], columns=tickers)
    adv = pd.DataFrame([[500.0, 20.0, 5.0]], index=[d], columns=tickers)
    delta = pd.Series({"A": 0.01, "B": -0.02, "C": 0.005})
    cfg = retail_settings()
    got = retail_delta_cost(delta, d, raw_close, adv, cfg, 100000.0)
    total = 0.0
    for _, w in delta.items():
        px = float(raw_close.loc[d, _])
        av = float(adv.loc[d, _])
        total += retail_event_cost_details(w, px, av, cfg, book_size_dollars=100000.0)["cost_return"]
    assert np.isclose(got["cost_return"], total)


# ---------------------------------------------------------------------------
# R3.5 concentrated-pair grid (P43-A1/A2)


def concentrated_synthetic(n_names=30, n_dates=10, mode="roll"):
    """Synthetic merged frame + open panel with deterministic per-name returns.

    Ticker Tj has per-session growth 1 + 0.001*j, so the open-to-open return
    over a k-position entry gap is exactly g_j^k - 1; terminal periods use the
    same value as fwd_ret (k=5).  mode="roll" rotates ranks by one name per
    date so a step-2 grid churns two names per side per rebalance; mode=
    "reversal" flips ranks on odd dates (constant membership within a grid).
    """
    tickers = [f"T{j}" for j in range(n_names)]
    fdates = pd.date_range("2020-01-03", periods=n_dates, freq="7D")
    n_pos = 5 * n_dates + 20
    trading = pd.date_range("2020-01-03", periods=n_pos, freq="B")
    g = {t: 1.0 + 0.001 * j for j, t in enumerate(tickers)}
    open_wide = pd.DataFrame(
        {t: 100.0 * (g[t] ** np.arange(n_pos)) for t in tickers}, index=trading)
    rows = []
    for i, d in enumerate(fdates):
        epos = 5 * i + 1
        if mode == "reversal":
            order = np.arange(n_names) if i % 2 == 0 else np.arange(n_names)[::-1]
        else:
            order = (np.arange(n_names) + i) % n_names
        for j, t in enumerate(tickers):
            rows.append({"date": d, "ticker": t, "pred": float(order[j]),
                         "fwd_ret": g[t] ** 5 - 1.0,
                         "entry_pos": float(epos),
                         "exit_pos": float(min(epos + 9, n_pos - 1)),
                         "entry_date": trading[epos],
                         "exit_date": trading[min(epos + 9, n_pos - 1)]})
    merged = pd.DataFrame(rows)
    raw_close = pd.DataFrame(100.0, index=trading, columns=tickers)
    adv = pd.DataFrame(1000.0, index=trading, columns=tickers)
    return merged, fdates, open_wide, raw_close, adv


def test_concentrated_membership_top_bottom_deterministic():
    merged, _, _, _, _ = concentrated_synthetic()
    g = merged[merged["date"] == merged["date"].min()]
    longs, shorts = concentrated_membership(g, 5)
    assert sorted(longs) == ["T25", "T26", "T27", "T28", "T29"]
    assert sorted(shorts) == ["T0", "T1", "T2", "T3", "T4"]
    # Insufficient cross-section cannot form disjoint sides.
    few = g[g["ticker"].isin(["T0", "T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8"])]
    assert concentrated_membership(few, 5) == ([], [])


def test_concentrated_weights_10_3_sizing_and_no_ticket_cap():
    longs = ["A", "B", "C", "D", "E"]
    shorts = ["F", "G", "H", "I", "J"]
    w = concentrated_weights(longs, shorts, "pair")
    # A2: long name = book x (10/13)/N; at a $500k book and N=5 that is ~$76.9k
    # per ticket -- far above the cancelled $8k cap, and weights must NOT clip.
    assert np.isclose(w["A"], PAIR_LONG_SHARE / 5.0)
    assert np.isclose(w["F"], -PAIR_SHORT_SHARE / 5.0)
    assert np.isclose(w[w > 0].sum(), 10.0 / 13.0)
    assert np.isclose(-w[w < 0].sum(), 3.0 / 13.0)
    assert np.isclose(w.abs().sum(), 1.0)
    wl = concentrated_weights(longs, shorts, "long_only")
    assert np.isclose(wl["A"], 0.2) and np.isclose(wl.sum(), 1.0)


def test_concentrated_grid_cell_math_dispersion_and_costs():
    merged, _, open_wide, raw_close, adv = concentrated_synthetic(mode="roll")
    from stock_fundamental.statarb.experiments import retail_settings
    cell = concentrated_grid_cell(merged, open_wide, 10, 5, raw_close, adv,
                                  retail_settings(), book_sizes=(100000.0, 250000.0, 500000.0))
    assert cell["available"]
    assert cell["n_pairs"] == 5
    assert cell["ticket_cap"].startswith("cancelled")
    assert len(cell["grids"]) == 2  # step=2 at H=10 with 5-position spacing
    # Even-offset grid uses formation-date indices {0,2,4,6,8}; roll mode gives
    # pred_j = (j + i) % 30 at date i, so longs = j with (j+i)%30 in {25..29}.
    # Intermediate open-to-open returns span 10 positions (g^10 - 1); the
    # terminal formation exits on its label value (g^5 - 1).
    g10 = {j: (1.0 + 0.001 * j) ** 10 - 1.0 for j in range(30)}
    g5 = {j: (1.0 + 0.001 * j) ** 5 - 1.0 for j in range(30)}
    pairs, longs_m, shorts_m = [], [], []
    for k, i in enumerate([0, 2, 4, 6, 8]):
        rr = g10 if k < 4 else g5
        lset = [(25 - i + m) % 30 for m in range(5)]
        sset = [(0 - i + m) % 30 for m in range(5)]
        lr = np.mean([rr[j] for j in lset])
        sr = np.mean([rr[j] for j in sset])
        longs_m.append(lr)
        shorts_m.append(sr)
        pairs.append(PAIR_LONG_SHARE * lr - PAIR_SHORT_SHARE * sr)
    even = next(x for x in cell["grids"] if x["offset"] == 0)
    assert np.isclose(even["pair_ann_10_3"], np.mean(pairs) * 252.0 / 10.0)
    assert np.isclose(even["long_ann"], np.mean(longs_m) * 252.0 / 10.0)
    assert np.isclose(even["short_ann"], np.mean(shorts_m) * 252.0 / 10.0)
    # Offset dispersion is real and min <= median <= max.
    agg = cell["aggregate"]
    assert agg["pair_ann_10_3"]["min"] < agg["pair_ann_10_3"]["max"]
    assert (agg["pair_ann_10_3"]["min"] <= agg["pair_ann_10_3"]["median"]
            <= agg["pair_ann_10_3"]["max"])
    assert agg["n_periods_min"] == agg["n_periods_max"] == 5
    # Roll-by-2 within a grid churns 2 of 5 names per side per rebalance; the
    # pair turnover is 4 exits+entries x (10/65 + 3/65) = 0.8 of book.
    for bk in ("100000", "250000", "500000"):
        pb = even["per_book"][bk]
        assert np.isclose(pb["pair"]["cost"]["mean_rank_churn"], 0.4)
        assert np.isclose(pb["pair"]["cost"]["mean_turnover_per_rebalance_per_book"], 0.8)
        assert pb["pair"]["cost"]["annual_cost_drag_return"] > 0
        assert pb["pair"]["cost"]["initial_formation_cost_return"] > 0
        b = pb["pair"]["borrow_scenarios"]
        assert set(b) == {"0.000", "0.005", "0.010", "0.030"}
        assert (b["0.030"]["net_annualized_pair_return"]
                < b["0.000"]["net_annualized_pair_return"])
        # Borrow drag is the rate on the constant 3/13 short notional.
        assert np.isclose(b["0.010"]["borrow_cost_annualized"], 0.01 * PAIR_SHORT_SHARE)
        # Net decomposes exactly: gross - drag - borrow.
        assert np.isclose(b["0.010"]["net_annualized_pair_return"],
                          even["pair_ann_10_3"]
                          - pb["pair"]["cost"]["annual_cost_drag_return"]
                          - 0.01 * PAIR_SHORT_SHARE)
        assert np.isfinite(pb["long_only"]["net_annualized_return"])
    assert np.isclose(agg["per_book"]["250000"]["mean_rank_churn_median"], 0.4)


def test_concentrated_reversal_grid_zero_churn_and_endpoint_costs():
    merged, _, open_wide, raw_close, adv = concentrated_synthetic(mode="reversal")
    from stock_fundamental.statarb.experiments import retail_settings
    cell = concentrated_grid_cell(merged, open_wide, 10, 5, raw_close, adv,
                                  retail_settings(), book_sizes=(250000.0,))
    assert cell["available"]
    even = next(x for x in cell["grids"] if x["offset"] == 0)
    cost = even["per_book"]["250000"]["pair"]["cost"]
    # Within one offset grid every formation has the same parity, so rank
    # membership is constant: no transition turnover or steady-state drag.
    assert cost["mean_rank_churn"] == 0.0
    assert cost["mean_turnover_per_rebalance_per_book"] == 0.0
    assert cost["annual_cost_drag_return"] == 0.0
    # Endpoints are still charged explicitly.
    assert cost["initial_formation_cost_return"] > 0
    assert cost["final_liquidation_cost_return"] > 0
    sv = cell["short_side_verdict"]
    assert "pair_vs_long_only_net_at_mid_book" in sv
    ivd = cell["idiosyncratic_variance_disclosure"]
    assert np.isclose(ivd["single_name_weight_of_book_long"], PAIR_LONG_SHARE / 5.0)


def test_run_concentrated_pair_grid_shape_and_conclusion():
    merged, fdates, open_wide, raw_close, adv = concentrated_synthetic(n_dates=60)
    pred = merged[["date", "ticker", "pred"]]
    lab = merged[["date", "ticker", "fwd_ret", "entry_date",
                  "exit_date", "entry_pos", "exit_pos"]]
    labels = {63: lab, 126: lab, 189: lab, 252: lab}
    # economics outside the T3 cost-estimate set exercise the on-the-fly
    # full-decile baseline fallback inside run_concentrated_pair_grid.
    grids = [{"annualized_spread": 0.05, "offset": k, "n": 5} for k in range(4)]
    economics = {"baseline": {str(h): {"outcomes": {"raw": {
        "nonoverlapping": {"grids": grids}}}} for h in (63, 126, 189, 252)}}
    out = run_concentrated_pair_grid(
        {"baseline": pred}, labels, economics, open_wide, raw_close, adv,
        {"summary": []}, variants=("baseline",), book_sizes=(250000.0,))
    assert len(out["cells"]) == 4 * 3
    avail = [c for c in out["cells"] if c["available"]]
    assert avail
    assert all(c["variant"] == "baseline" for c in avail)
    concl = out["conclusion"]
    assert concl["certified_positive_net_alpha_any_cell"] is False
    assert concl["n_cells_evaluated"] == len(avail)
    # With synthetic prices, exit dates are pre-2025 so nothing is truncated.
    for c in avail:
        assert c["aggregate"]["n_grids"] >= 1
        assert "250000" in c["aggregate"]["per_book"]
        fd = c["full_decile_comparison"]["by_book"].get("250000")
        assert fd is not None
        assert np.isfinite(fd["full_decile_net_ann_median"])
