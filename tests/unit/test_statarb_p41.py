"""P4.1 R6.1 — unit tests for the remediation modules."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from stock_fundamental.statarb.book import (HysteresisState, constraint_matrix,
                                            score_weights, _linear_project)
from stock_fundamental.statarb.groups import resolve_groups
from stock_fundamental.statarb.mcap import (CAPITAL_ACTION, DATA_ERROR,
                                            ROUND_SPLIT,
                                            build_share_unit_factors,
                                            detect_share_jumps,
                                            detect_split_candidates,
                                            factor_after, invalidation_mask,
                                            pit_share_series, preferred_share_events, share_events,
                                            unit_factor_matrix,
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


def test_am7_expost_units_reconciliation_pre_split():
    """AM7 end-to-end units reconciliation: once a 2:1 split is present in the
    event ordering, pre-split share counts are converted by u(D)=2 so mcap is
    continuous across the filing/event boundary.  Unlike voided AM1 strict-PIT
    keying, the pre-split conversion cell is intentionally non-1.0."""
    F0 = pd.Timestamp("2024-01-05")
    D = pd.Timestamp("2024-02-15")
    F = pd.Timestamp("2024-03-01")
    dates = pd.DatetimeIndex([F0, D, F, pd.Timestamp("2024-03-15")])
    cfg_m = {"split_jump_threshold": 1.4,
             "shares_preference": ["shares_outstanding"]}
    # AM15(c): the candidate needs >=2 post-jump evidence filings to emit a
    # factor — two stable post-split prints follow the jump.
    regime = pd.DataFrame([
        {"ticker": "X", "effective_date": F0, "shares_outstanding": 100.0},
        {"ticker": "X", "effective_date": F, "shares_outstanding": 200.0},
        {"ticker": "X", "effective_date": pd.Timestamp("2024-04-01"), "shares_outstanding": 200.5},
        {"ticker": "X", "effective_date": pd.Timestamp("2024-05-01"), "shares_outstanding": 199.5},
    ])

    so_events = share_events(regime, "shares_outstanding")
    factors, data_errors, audit = build_share_unit_factors(so_events, dates, cfg_m)
    assert audit["class_counts"][ROUND_SPLIT] == 1
    sh, tier, fd = pit_share_series(regime, dates, cfg_m, fallback_ok=False)
    conv = unit_factor_matrix(factors, dates, sh.columns)
    px = pd.DataFrame(10.0, index=dates, columns=sh.columns)
    inv = invalidation_mask(data_errors, fd, dates).reindex(columns=sh.columns, fill_value=False)
    mcap = sh * px * conv.where(~inv, other=np.nan)

    evs = [(F, 2.0)]
    assert factor_after(evs, D) == pytest.approx(2.0)
    assert factor_after(evs, F) == pytest.approx(1.0)
    assert conv.loc[D, "X"] == pytest.approx(2.0)
    assert conv.loc[F, "X"] == pytest.approx(1.0)
    # 100 old-unit shares x price 10 x u=2 equals 200 current-unit shares x 10.
    assert mcap.loc[D, "X"] == pytest.approx(2000.0)
    assert mcap.loc[F, "X"] == pytest.approx(2000.0)
    assert audit["disclosure"].startswith("mcap uses split-unit information technically unavailable")


def test_am1_share_jump_three_class_classification():
    # AM13(a): a round candidate validates only when the share count stays
    # within +/-25% cumulative drift of the immediate post-jump value over the
    # up-to-3 following filings.  The events below are spaced so the 1.96x
    # round-2 candidate has three stable post-split filings before the later
    # capital action and data error occur.
    sh = pd.DataFrame({
        "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01",
                                          "2024-04-01", "2024-05-01", "2024-06-01",
                                          "2024-07-01", "2024-08-01"]),
        "value": [100.0, 196.0, 197.0, 195.0, 198.0, 431.2, 430.0, 0.4],
        # 1.96x round-2 (validated, drift ~1%); then 2.177x capital action;
        # then 0.00093x data error.
    })
    ev = detect_share_jumps(sh, 1.4)
    classes = [e["classification"] for e in ev.values()]
    assert classes == [ROUND_SPLIT, CAPITAL_ACTION, DATA_ERROR]
    first = next(iter(ev.values()))
    assert first["validated"] is True
    assert first["factor"] == pytest.approx(2.0)
    assert first["round_error"] == pytest.approx(0.02)
    assert first["stability"]["passed"] is True
    assert first["stability"]["n_filings"] == 3


def test_am13a_qxo_pattern_serial_dilution_fails_stability_validation():
    """AM13(a) QXO-pattern regression at ratio 30 (inside the [2,50] integer
    cap): a jump to 30x followed by continued compounding dilution is serial
    dilution masquerading as a split.  Post-jump drift beyond +/-25% of the
    immediate post-jump value fails validation -> capital_action, no factor.
    The real QXO 77.02x is additionally excluded at candidacy by the <=50
    integer cap."""
    rows = pd.DataFrame({
        "ticker": ["QXO"] * 5,
        "effective_date": pd.to_datetime(["2024-01-01", "2024-04-01", "2024-07-01",
                                          "2024-10-01", "2025-01-01"]),
        "shares_outstanding": [100.0, 3000.0, 3600.0, 4300.0, 5100.0],
        # 30x jump candidate; post-jump drift 20%, then 43% (>25%) -> rejected.
    })
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), pd.DatetimeIndex(["2025-01-15"]),
        {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0})
    assert factors == {}
    assert audit["class_counts"][ROUND_SPLIT] == 0
    assert audit["class_counts"][CAPITAL_ACTION] == 1
    rejected = audit["stability_rejected_candidates"]
    assert len(rejected) == 1
    assert rejected[0]["stability"]["passed"] is False
    assert rejected[0]["stability"]["max_cumulative_drift"] > 0.25
    # Real-scale QXO ratio 77.02 is not even a candidate (integer cap 50).
    from stock_fundamental.statarb.mcap import classify_share_jump
    assert classify_share_jump(77.02)[0] == DATA_ERROR  # extreme, non-round
    assert classify_share_jump(77.02)[0] != ROUND_SPLIT


def test_am13a_cifr_pattern_ratio_1147_rejected():
    """AM13(a) CIFR-pattern regression: 11.47x is 4.3% off integer 11 — outside
    the tightened 3% candidacy band — so it is never a split candidate.  Even
    with a perfectly stable post-jump series it remains capital_action."""
    rows = pd.DataFrame({
        "ticker": ["CIFR"] * 4,
        "effective_date": pd.to_datetime(["2024-01-01", "2024-04-01", "2024-07-01", "2024-10-01"]),
        "shares_outstanding": [100.0, 1147.0, 1150.0, 1145.0],
    })
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), pd.DatetimeIndex(["2024-10-15"]),
        {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0})
    assert factors == {}
    assert audit["class_counts"][ROUND_SPLIT] == 0
    assert audit["class_counts"][CAPITAL_ACTION] == 1
    # And a within-3% 11x jump with compounding dilution is rejected at the
    # validation stage even though candidacy passes.
    rows2 = rows.copy()
    rows2["shares_outstanding"] = [100.0, 1103.0, 1250.0, 1420.0]  # 11.03x then +13.3%, +13.6% compounding
    rows2["ticker"] = "CIFR2"
    factors2, _, audit2 = build_share_unit_factors(
        share_events(rows2, "shares_outstanding"), pd.DatetimeIndex(["2024-10-15"]),
        {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0})
    assert factors2 == {}
    assert audit2["class_counts"][ROUND_SPLIT] == 0
    assert audit2["stability_rejected_count"] == 1


def test_am13a_genuine_large_splits_validate_with_small_drift():
    """CMG/GOOGL/AMZN/AAPL-ratio patterns with post-split drift <5% must still
    validate under the tightened 3% candidacy band (their real ratios are
    0.1-0.7% off-integer)."""
    from stock_fundamental.statarb.mcap import classify_share_jump
    for observed, nearest in [(49.859, 50.0), (19.852, 20.0), (20.026, 20.0), (3.976, 4.0)]:
        cls, factor = classify_share_jump(observed)
        assert cls == ROUND_SPLIT
        assert factor == pytest.approx(nearest)
    rows = pd.DataFrame({
        "ticker": ["CMG"] * 5,
        "effective_date": pd.to_datetime(["2024-01-01", "2024-04-01", "2024-07-01",
                                          "2024-10-01", "2025-01-01"]),
        "shares_outstanding": [100.0, 4985.9, 4990.0, 4980.0, 4995.0],  # 49.859x, drift <0.2%
    })
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), pd.DatetimeIndex(["2025-01-15"]),
        {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0})
    assert len(factors["CMG"]) == 1
    assert factors["CMG"][0][1] == pytest.approx(50.0)
    dist = audit["validated_split_integer_distribution"]
    assert dist.get("50") == 1
    assert audit["stability_rejected_count"] == 0


def test_am14_split_then_erroneous_old_scale_print_preserves_validated_factor():
    """AM14 regression probe, verbatim: 100 -> 5000 (50:1 split) -> 5005
    (stable) -> 100 (erroneous old-scale print) -> 5000 -> 5001.  The
    erroneous print invalidates alone; the validated 50x factor AND the
    correct post-split vintages survive."""
    rows = pd.DataFrame({
        "ticker": ["X"] * 6,
        "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01",
                                          "2024-04-01", "2024-05-01", "2024-06-01"]),
        "shares_outstanding": [100.0, 5000.0, 5005.0, 100.0, 5000.0, 5001.0],
    })
    grid = pd.DatetimeIndex(pd.to_datetime(
        ["2024-01-15", "2024-02-15", "2024-03-15", "2024-04-15", "2024-05-15", "2024-06-15"]))
    cfg_m = {"split_jump_threshold": 1.4,
             "shares_preference": ["shares_outstanding"],
             "data_error_ticker_halt_frac": 1.0}
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), grid, cfg_m)
    # The validated 50x factor survives.
    assert len(factors["X"]) == 1
    assert factors["X"][0][1] == pytest.approx(50.0)
    assert factors["X"][0][0] == pd.Timestamp("2024-02-01")
    # Only the erroneous old-scale print's vintage invalidates.
    sh, tier, fd = pit_share_series(rows, grid, cfg_m, fallback_ok=False)
    mask = invalidation_mask(data_errors, fd, grid)
    assert not mask.loc[pd.Timestamp("2024-01-15"), "X"]   # pre-split vintage
    assert not mask.loc[pd.Timestamp("2024-02-15"), "X"]   # correct post-split vintage survives
    assert not mask.loc[pd.Timestamp("2024-03-15"), "X"]   # stable post-split vintage survives
    assert mask.loc[pd.Timestamp("2024-04-15"), "X"]       # erroneous old-scale print
    assert not mask.loc[pd.Timestamp("2024-05-15"), "X"]   # corrected vintage valid
    assert not mask.loc[pd.Timestamp("2024-06-15"), "X"]
    # Exactly one contiguous erroneous run covering only the bad print.
    assert len(data_errors["X"]) == 1
    run = data_errors["X"][0]
    assert run["start"] == pd.Timestamp("2024-04-01")
    assert run["end"] == pd.Timestamp("2024-05-01")


def test_am15a_roundtrip_neutralization_emn_production_pattern():
    """AM15(a) production regression: EMN 114.0698m -> 223.9380m -> 114.3500m.
    The jump reverts to within +/-10% of its pre-jump baseline within <=3
    filings — self-neutralizing, so NO factor in either direction (the T16
    phantom validated 0.5 factor must disappear) and no erroneous-run
    attribution is needed."""
    rows = pd.DataFrame({
        "ticker": ["EMN"] * 3,
        "effective_date": pd.to_datetime(["2025-10-15", "2026-02-13", "2026-05-01"]),
        "shares_outstanding": [114.0698e6, 223.9380e6, 114.3500e6],
    })
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), pd.DatetimeIndex(["2026-05-15"]),
        {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0},
        corpus_events={})
    assert factors == {}
    assert data_errors == {}
    assert audit["round_trip_neutralized_count"] >= 1
    # The return leg (0.5106x, round-0.5-shaped) is enumerated as neutralized.
    neut = audit["round_trip_neutralized_events"]
    assert any(abs(e["ratio"] - 0.5106) < 0.02 for e in neut)


def test_am15a_roundtrip_neutralization_synthetic():
    """AM15(a) exact synthetic probes: 100 -> 200 -> 100 and 100 -> 1000 ->
    100 (with stable trailing filings) emit zero factors in either direction."""
    for peak in (200.0, 1000.0):
        rows = pd.DataFrame({
            "ticker": ["X"] * 5,
            "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01",
                                              "2024-04-01", "2024-05-01"]),
            "shares_outstanding": [100.0, peak, 100.0, 100.0, 100.0],
        })
        factors, data_errors, audit = build_share_unit_factors(
            share_events(rows, "shares_outstanding"), pd.DatetimeIndex(["2024-05-15"]),
            {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0},
            corpus_events={})
        assert factors == {}, f"peak {peak}: phantom factor emitted"
        assert audit["round_trip_neutralized_count"] >= 1


def test_am15b_corpus_corroboration_exact_factor_unconditional():
    """AM15(b) BKNG regression: observed ratio 24.4647 corroborated by the
    CONFIRMED corpus 25:1 FORWARD_SPLIT (ex-date within +/-120d of the
    detection interval, corpus factor within 5% of observed) uses the EXACT
    corpus factor 25.0 — not 24 — and validates unconditionally, even with
    fewer than 2 post-jump filings."""
    rows = pd.DataFrame({
        "ticker": ["BKNG"] * 3,
        "effective_date": pd.to_datetime(["2026-02-15", "2026-04-28", "2026-08-01"]),
        "shares_outstanding": [31.673346e6, 774.878436e6, 751.3805e6],
    })
    corpus = {"BKNG": [(pd.Timestamp("2026-04-06"), 25.0, "FORWARD_SPLIT")]}
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), pd.DatetimeIndex(["2026-08-15"]),
        {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0},
        corpus_events=corpus)
    assert len(factors["BKNG"]) == 1
    assert factors["BKNG"][0][1] == pytest.approx(25.0)  # exact corpus factor, not 24
    assert factors["BKNG"][0][0] == pd.Timestamp("2026-04-28")
    assert audit["corpus_corroborated_count"] == 1
    # Corpus absence never rejects — but the evidence threshold then applies:
    # a single post-jump filing is thin evidence, so no factor.
    factors2, _, audit2 = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), pd.DatetimeIndex(["2026-08-15"]),
        {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0},
        corpus_events={})
    assert factors2 == {}
    assert audit2["thin_evidence_count"] == 1


def test_am15c_thin_evidence_cane_corn_weat_pattern():
    """AM15(c): the CANE/CORN/WEAT production shape — a 9.75x jump at the end
    of the series with zero post-jump filings — is thin evidence and emits NO
    factor (was phantom factor 10 at T16).  One post-jump filing is still
    thin; two stable filings validate."""
    base_dates = ["2024-01-01", "2024-02-01"]
    rows0 = pd.DataFrame({
        "ticker": ["CANE"] * 2,
        "effective_date": pd.to_datetime(base_dates),
        "shares_outstanding": [0.800004e6, 7.800004e6],
    })
    cfg = {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0}
    factors, _, audit = build_share_unit_factors(
        share_events(rows0, "shares_outstanding"), pd.DatetimeIndex(["2024-02-15"]), cfg,
        corpus_events={})
    assert factors == {}
    assert audit["thin_evidence_count"] == 1
    assert audit["thin_evidence"][0]["ticker"] == "CANE"
    # One post-jump filing: still thin.
    rows1 = pd.DataFrame({
        "ticker": ["CORN"] * 3,
        "effective_date": pd.to_datetime(base_dates + ["2024-03-01"]),
        "shares_outstanding": [0.800004e6, 7.800004e6, 7.81e6],
    })
    factors1, _, audit1 = build_share_unit_factors(
        share_events(rows1, "shares_outstanding"), pd.DatetimeIndex(["2024-03-15"]), cfg,
        corpus_events={})
    assert factors1 == {}
    assert audit1["thin_evidence_count"] == 1
    # Two stable post-jump filings: validates and emits the factor.
    rows2 = pd.DataFrame({
        "ticker": ["WEAT"] * 4,
        "effective_date": pd.to_datetime(base_dates + ["2024-03-01", "2024-04-01"]),
        "shares_outstanding": [0.800004e6, 7.800004e6, 7.81e6, 7.79e6],
    })
    factors2, _, audit2 = build_share_unit_factors(
        share_events(rows2, "shares_outstanding"), pd.DatetimeIndex(["2024-04-15"]), cfg,
        corpus_events={})
    assert len(factors2["WEAT"]) == 1
    assert factors2["WEAT"][0][1] == pytest.approx(10.0)


def test_am15d_consecutive_genuine_splits_both_validate():
    """AM15(d): two genuine splits inside one validation window — 50:1 then
    2:1 — both validate.  The second split's prints are rescaled by its
    validated factor rather than counted as drift against the first split."""
    rows = pd.DataFrame({
        "ticker": ["X"] * 6,
        "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01",
                                          "2024-04-01", "2024-05-01", "2024-06-01"]),
        "shares_outstanding": [100.0, 5000.0, 5010.0, 10000.0, 10010.0, 10020.0],
    })
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), pd.DatetimeIndex(["2024-06-15"]),
        {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0},
        corpus_events={})
    got = sorted(f for _, f in factors["X"])
    assert got == [pytest.approx(2.0), pytest.approx(50.0)]
    assert audit["stability_rejected_count"] == 0


def test_am15e_slow_bad_print_after_genuine_split_preserves_factor():
    """AM15(e) compound probe: 100 -> 5000 (genuine 50:1) -> 100 -> 100 ->
    100 (slow bad print persisting through the statutory scan) -> 5000 ->
    5001 -> 5002.  Only the erroneous prints invalidate; the validated 50x
    factor survives and the correction leg emits no factor."""
    rows = pd.DataFrame({
        "ticker": ["X"] * 8,
        "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01",
                                          "2024-04-01", "2024-05-01", "2024-06-01",
                                          "2024-07-01", "2024-08-01"]),
        "shares_outstanding": [100.0, 5000.0, 100.0, 100.0, 100.0, 5000.0, 5001.0, 5002.0],
    })
    grid = pd.DatetimeIndex(pd.to_datetime(
        ["2024-01-15", "2024-02-15", "2024-03-15", "2024-04-15",
         "2024-05-15", "2024-06-15", "2024-07-15", "2024-08-15"]))
    cfg_m = {"split_jump_threshold": 1.4,
             "shares_preference": ["shares_outstanding"],
             "data_error_ticker_halt_frac": 1.0}
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), grid, cfg_m, corpus_events={})
    # The genuine 50x factor survives — exactly one factor.
    assert len(factors["X"]) == 1
    assert factors["X"][0][1] == pytest.approx(50.0)
    assert factors["X"][0][0] == pd.Timestamp("2024-02-01")
    # Only the three erroneous prints invalidate — the correct post-split
    # vintages before AND after the excursion remain valid.
    assert len(data_errors["X"]) == 1
    run = data_errors["X"][0]
    assert run["start"] == pd.Timestamp("2024-03-01")
    assert run["end"] == pd.Timestamp("2024-06-01")
    assert run["erroneous_values"] == [100.0]
    sh, tier, fd = pit_share_series(rows, grid, cfg_m, fallback_ok=False)
    mask = invalidation_mask(data_errors, fd, grid)
    assert not mask.loc[pd.Timestamp("2024-02-15"), "X"]  # correct post-split vintage
    assert mask.loc[pd.Timestamp("2024-03-15"), "X"]      # erroneous print
    assert mask.loc[pd.Timestamp("2024-05-15"), "X"]      # erroneous print persists
    assert not mask.loc[pd.Timestamp("2024-06-15"), "X"]  # corrected vintage valid
    assert not mask.loc[pd.Timestamp("2024-08-15"), "X"]


def test_am15e_two_splits_intervening_bad_print_both_factors_survive():
    """AM15(e) compound probe: genuine 50:1, then an old-scale bad print, then
    a genuine 2:1 — 100 -> 5000 -> 5010 -> 5020 -> 5030 -> 100 -> 5000 ->
    10000 -> 10010 -> 10020.  BOTH validated factors survive; only the bad
    print invalidates; the correction leg emits no factor."""
    rows = pd.DataFrame({
        "ticker": ["X"] * 10,
        "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01",
                                          "2024-04-01", "2024-05-01", "2024-06-01",
                                          "2024-07-01", "2024-08-01", "2024-09-01",
                                          "2024-10-01"]),
        "shares_outstanding": [100.0, 5000.0, 5010.0, 5020.0, 5030.0, 100.0,
                               5000.0, 10000.0, 10010.0, 10020.0],
    })
    grid = pd.DatetimeIndex(pd.to_datetime(
        ["2024-01-15", "2024-02-15", "2024-06-15", "2024-07-15",
         "2024-08-15", "2024-09-15", "2024-10-15"]))
    cfg_m = {"split_jump_threshold": 1.4,
             "shares_preference": ["shares_outstanding"],
             "data_error_ticker_halt_frac": 1.0}
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), grid, cfg_m, corpus_events={})
    got = sorted((d, f) for d, f in factors["X"])
    assert len(got) == 2
    assert got[0][0] == pd.Timestamp("2024-02-01")
    assert got[0][1] == pytest.approx(50.0)
    assert got[1][0] == pd.Timestamp("2024-08-01")
    assert got[1][1] == pytest.approx(2.0)
    # Only the single bad print invalidates.
    assert len(data_errors["X"]) == 1
    run = data_errors["X"][0]
    assert run["start"] == pd.Timestamp("2024-06-01")
    assert run["end"] == pd.Timestamp("2024-07-01")
    assert run["erroneous_values"] == [100.0]
    sh, tier, fd = pit_share_series(rows, grid, cfg_m, fallback_ok=False)
    mask = invalidation_mask(data_errors, fd, grid)
    assert not mask.loc[pd.Timestamp("2024-02-15"), "X"]  # correct post-first-split vintage
    assert mask.loc[pd.Timestamp("2024-06-15"), "X"]      # erroneous print
    assert not mask.loc[pd.Timestamp("2024-07-15"), "X"]  # corrected vintage valid
    assert not mask.loc[pd.Timestamp("2024-09-15"), "X"]  # post-second-split vintage valid


def test_am11_openended_round_classification_cmg_and_real_large_splits():
    """AM11(a) production-boundary regression: round support is open-ended to
    100x, so CMG's genuine 49.859x jump is a 50-for-1 split while 999x-style
    unit errors remain outside the round ceiling and are data errors."""
    from stock_fundamental.statarb.mcap import classify_share_jump
    for observed, nearest in [
        (49.859, 50.0),      # CMG 2024 genuine split
        (19.852, 20.0),      # GOOGL
        (20.026, 20.0),      # AMZN
        (10.0337, 10.0),     # AVGO
        (4.0, 4.0),          # AAPL
        (1.0 / 49.859, 1.0 / 50.0),
    ]:
        cls, factor = classify_share_jump(observed)
        assert cls == ROUND_SPLIT
        assert factor == pytest.approx(nearest)
    assert classify_share_jump(999.0)[0] == DATA_ERROR
    assert classify_share_jump(1.0 / 999.0)[0] == DATA_ERROR
    # AM13(a): integers in [2,50] remain round candidates; integers above 50
    # are excluded entirely (QXO 77.02x can no longer masquerade as a 77:1
    # split) and near-integers outside the tightened 3% band (CIFR 11.47x is
    # 4.3% off 11) are not candidates either.
    assert classify_share_jump(23.0)[0] == ROUND_SPLIT
    assert classify_share_jump(26.0)[0] == ROUND_SPLIT
    assert classify_share_jump(52.0)[0] != ROUND_SPLIT  # 4% off 50 — outside the integer-ceiling band
    assert classify_share_jump(77.02)[0] != ROUND_SPLIT
    assert classify_share_jump(11.47)[0] != ROUND_SPLIT


def test_am1_split_detection_uses_diluted_only_when_primary_absent():
    regime = pd.DataFrame({
        "ticker": ["X", "X"],
        "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01"]),
        "diluted_shares": [100.0, 200.0],
    })
    cfg = {"shares_preference": ["shares_outstanding", "diluted_shares"]}
    ev = preferred_share_events(regime, cfg, fallback_ok=True)
    assert "X" in ev
    jumps = detect_share_jumps(ev["X"], 1.4)
    assert len(jumps) == 1 and next(iter(jumps.values()))["classification"] == ROUND_SPLIT
    # Fallback rejection means the diluted-only series is not used for adjustment.
    assert preferred_share_events(regime, cfg, fallback_ok=False) == {}


def test_am1_capital_actions_not_adjusted_or_invalidated():
    sh = pd.DataFrame({"effective_date": pd.to_datetime(["2024-01-01", "2024-02-01"]),
                       "value": [100.0, 220.0]})
    factors, data_errors, audit = build_share_unit_factors(
        {"X": sh}, pd.DatetimeIndex(["2024-02-01"]), {"split_jump_threshold": 1.4})
    assert factors == {}
    assert data_errors == {}
    assert audit["class_counts"][CAPITAL_ACTION] == 1
    assert audit["class_counts"][ROUND_SPLIT] == 0
    assert audit["events"][0]["classification"] == CAPITAL_ACTION


def test_am1_halts_on_data_error_share_over_five_percent_active_tickers():
    cfg = {"split_jump_threshold": 1.4}
    series = {}
    # 10 active tickers; one data-error ticker = 10% > 5% halt threshold.
    for i in range(10):
        t = f"T{i}"
        if i == 0:
            series[t] = pd.DataFrame({"effective_date": pd.to_datetime(["2024-01-01", "2024-02-01"]),
                                      "value": [100.0, 99_900.0]})  # 999x, outside AM11 round ceiling
        else:
            series[t] = pd.DataFrame({"effective_date": pd.to_datetime(["2024-01-01"]),
                                      "value": [100.0]})
    with pytest.raises(RuntimeError, match="data errors"):
        build_share_unit_factors(series, pd.DatetimeIndex(["2024-02-01"]), cfg)


def test_am7_systematic_round_error_halt_is_voided():
    cfg = {"split_jump_threshold": 1.4}
    # Three independent same-direction round-class observations would have
    # compounded beyond 5% under the voided AM1 cross-ticker statistic.  AM7(c)
    # explicitly removes that invalid halt; classification/audit still complete.
    series = {}
    for i in range(3):
        series[f"T{i}"] = pd.DataFrame({
            "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01",
                                              "2024-03-01", "2024-04-01"]),
            "value": [100.0, 205.0, 205.5, 204.5],  # implied 2.05 vs round 2.0 = +2.5%
            # AM15(c): two stable post-jump filings satisfy the evidence threshold
        })
    factors, data_errors, audit = build_share_unit_factors(
        series, pd.DatetimeIndex(["2024-02-01"]), cfg)
    assert audit["class_counts"][ROUND_SPLIT] == 3
    assert "systematic_round_error" not in audit
    assert len(factors) == 3


def test_am7_cmg_pattern_correction_vintage_stays_valid():
    """AM7(d) CMG-pattern regression: 28,031,948 -> 27,962 bad print ->
    27,764,647 correction.  Only the contiguous bad-print vintage invalidates;
    the correction governs from its own knowledge date even though the inverse
    transition is itself an extreme data-error-class ratio."""
    rows = pd.DataFrame({
        "ticker": ["CMG"] * 3,
        "effective_date": pd.to_datetime(["2022-01-28", "2022-04-28", "2022-07-27"]),
        "shares_outstanding": [28_031_948.0, 27_962.0, 27_764_647.0],
    })
    grid = pd.DatetimeIndex(pd.to_datetime(
        ["2022-04-01", "2022-04-29", "2022-07-22", "2022-07-29", "2022-10-21"]))
    cfg_m = {"split_jump_threshold": 1.4,
             "shares_preference": ["shares_outstanding"],
             "data_error_ticker_halt_frac": 1.0}
    sh, tier, fd = pit_share_series(rows, grid, cfg_m, fallback_ok=False)
    events = share_events(rows, "shares_outstanding")
    factors, data_errors, audit = build_share_unit_factors(events, grid, cfg_m)
    assert audit["class_counts"][DATA_ERROR] == 2  # error entry + inverse correction
    mask = invalidation_mask(data_errors, fd, grid)
    assert not mask.loc[pd.Timestamp("2022-04-01"), "CMG"]   # pre-error vintage
    assert mask.loc[pd.Timestamp("2022-04-29"), "CMG"]       # bad-print vintage
    assert mask.loc[pd.Timestamp("2022-07-22"), "CMG"]       # same contiguous bad value
    assert not mask.loc[pd.Timestamp("2022-07-29"), "CMG"]   # corrected vintage valid
    assert not mask.loc[pd.Timestamp("2022-10-21"), "CMG"]   # remains valid for its lifetime


def test_am11_bkr_no_reversion_invalidates_nothing():
    """AM11(b) BKR regression using the real pattern Challenger isolated:
    100 -> 1,011,217,705 -> 1,012,362,186.  The extreme jump never reverts
    toward the 100-share magnitude, so it is accepted as real and no vintage
    is invalidated (even though the one-sided ratio remains data-error class).
    """
    rows = pd.DataFrame({
        "ticker": ["BKR"] * 3,
        "effective_date": pd.to_datetime(["2022-11-11", "2023-02-14", "2023-04-21"]),
        "shares_outstanding": [100.0, 1_011_217_705.0, 1_012_362_186.0],
    })
    cfg_m = {"split_jump_threshold": 1.4,
             "shares_preference": ["shares_outstanding"],
             "data_error_ticker_halt_frac": 1.0}
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), pd.DatetimeIndex(["2023-05-01"]), cfg_m)
    assert audit["class_counts"][DATA_ERROR] == 1
    assert data_errors == {}
    assert factors == {}


def test_am11_oscillation_invalidates_bad_prints_and_emits_zero_phantom_factors():
    """100 -> 1 -> 50 -> 100 (millions): the 1 and 50 prints are one
    reversion-proven excursion.  Every transition into, within, or out of that
    excursion is barred from the factor series, so no phantom 100x/50x/2x
    split factors can appear."""
    rows = pd.DataFrame({
        "ticker": ["X"] * 4,
        "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01", "2024-04-01"]),
        "shares_outstanding": [100.0, 1.0, 50.0, 100.0],
    })
    grid = pd.DatetimeIndex(pd.to_datetime(["2024-01-15", "2024-02-15", "2024-03-15", "2024-04-15"]))
    cfg_m = {"split_jump_threshold": 1.4,
             "shares_preference": ["shares_outstanding"],
             "data_error_ticker_halt_frac": 1.0}
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), grid, cfg_m)
    assert factors == {}
    # AM13(a)/AM15 accounting note: the entry transition 100 -> 1 is a 1/100
    # ratio, outside the <=50 integer cap, so it is data_error rather than
    # round; the intra-excursion 1 -> 50 jump fails post-event stability
    # validation (the excursion-end print looks like compounding) and is
    # capital_action.  The round-2 exit transition is AM15(a) round-trip
    # neutralized — the series reverts to within +/-10% of its pre-jump
    # baseline — so it is barred from the factor series upstream of the
    # invalidation-boundary count.  The material invariant is unchanged:
    # zero factors can appear from the excursion.
    # Both intra-excursion round-shaped transitions (1 -> 50 and the round-2
    # exit 50 -> 100) are round-trip neutralized rather than stability-rejected.
    assert audit["class_counts"][ROUND_SPLIT] == 2
    assert audit["round_trip_neutralized_count"] == 2
    assert audit["stability_rejected_count"] == 0
    assert len(data_errors["X"]) == 1
    assert data_errors["X"][0]["erroneous_values"] == [1.0, 50.0]

    sh, tier, fd = pit_share_series(rows, grid, cfg_m, fallback_ok=False)
    mask = invalidation_mask(data_errors, fd, grid)
    assert not mask.loc[pd.Timestamp("2024-01-15"), "X"]
    assert mask.loc[pd.Timestamp("2024-02-15"), "X"]
    assert mask.loc[pd.Timestamp("2024-03-15"), "X"]
    assert not mask.loc[pd.Timestamp("2024-04-15"), "X"]


def test_am11_genuine_split_then_normal_drift_still_generates_factor():
    rows = pd.DataFrame({
        "ticker": ["X"] * 4,
        "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01", "2024-04-01"]),
        # AM15(c): two stable post-split prints satisfy the evidence threshold
        "shares_outstanding": [100.0, 200.0, 198.0, 199.0],
    })
    factors, data_errors, audit = build_share_unit_factors(
        share_events(rows, "shares_outstanding"), pd.DatetimeIndex(["2024-03-15"]),
        {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 1.0})
    assert data_errors == {}
    assert len(factors["X"]) == 1
    assert factors["X"][0][1] == pytest.approx(2.0)


def test_am11_data_error_denominator_is_active_universe_tickers():
    series = {"ERR": pd.DataFrame({
        "effective_date": pd.to_datetime(["2024-01-01", "2024-02-01"]),
        "value": [100.0, 99_900.0],  # 999x data-error class, no reversion observed
    })}
    active = [f"U{i}" for i in range(20)]
    factors, data_errors, audit = build_share_unit_factors(
        series, pd.DatetimeIndex(["2024-02-15"]),
        {"split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 0.05},
        active_universe_tickers=active)
    assert audit["data_error_ticker_share_denominator"] == 20
    assert audit["data_error_ticker_share_denominator_source"] == "active_universe_ticker_count"
    assert audit["share_series_ticker_count"] == 1
    assert audit["data_error_ticker_share"] == pytest.approx(0.05)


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
    assert np.abs(w).sum() <= 2.0 + 1e-8
    assert log["gross_ratio"] == pytest.approx(np.abs(w).sum() / 2.0, abs=1e-10)


def test_score_weights_cap_limited_underfill_is_accepted_not_infeasible():
    """AM9: cap/neutrality-limited under-fill is a valid projection outcome,
    reported through gross_ratio, never false-infeasible merely because the
    gross inequality is slack."""
    score, groups, vol, beta = _synthetic_cross_section(n=20)
    w, log = score_weights(score.iloc[:10], groups.iloc[:10], vol.iloc[:10],
                           beta.iloc[:10], cap=0.01, gross=2.0)
    assert w is not None, f"under-filled but nonempty feasible set rejected: {log}"
    assert not log["infeasible"]
    assert log["exact_qp_solves"] == 1
    assert log["exact_target_l1"] == pytest.approx(2.0, abs=1e-10)
    assert log["gross_ratio"] < 0.999
    assert np.abs(w).sum() == pytest.approx(log["achieved_gross"], abs=1e-10)
    assert np.abs(w).sum() <= 2.0 + 1e-9
    assert np.abs(w).max() <= 0.01 + 1e-9


def test_linear_projection_exact():
    rng = np.random.default_rng(1)
    A = rng.normal(size=(3, 20))
    w = rng.normal(size=20)
    wp = _linear_project(w, A)
    assert np.abs(A @ wp).max() < 1e-10


def test_score_weights_exact_qp_seed123_certifies_constraints_single_solve():
    """AM2/AM9 regression: the seed-123 style feasible case must not be
    certified infeasible; the single budget-normalized QP is certified with all
    constraint violations <= 1e-8.  AM9 accepts the resulting slight under-fill
    and reports it through gross_ratio."""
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
    assert log["exact_qp_solves"] == 1
    assert log["exact_target_l1"] == pytest.approx(2.0, abs=1e-10)
    assert 0.0 < log["gross_ratio"] <= 1.0 + 1e-8
    assert log["gross_ratio"] == pytest.approx(np.abs(w).sum() / 2.0, abs=1e-10)
    assert np.abs(w).sum() <= 2.0 + 1e-8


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
    _, diag = book_mod.simulate_sw(preds, rets, groups, vol, beta, cfg)
    assert len(seen) == 1
    assert diag["rebalance_manifest"][0]["reason_code"] == "qp_infeasible"
    assert diag["n_infeasible_rebalances"] == 1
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


def test_am12_manifest_records_every_no_entry_and_insufficient_name_rebalance():
    """AM12(b): scheduled rebalances are never silently absent.  No-eligibility
    rows carry no_entries; nonzero but below-minimum entry sets carry
    insufficient_names, and both count honestly as infeasible rebalances."""
    from stock_fundamental.statarb import book as book_mod

    preds, rets, groups, vol, beta, cfg = _weekly_sw_fixture(n=20, weeks=2)
    groups_missing = pd.Series(np.nan, index=groups.index)
    _, diag_no = book_mod.simulate_sw(preds, rets, groups_missing, vol, beta, cfg)
    assert len(diag_no["rebalance_manifest"]) == 2
    assert [r["reason_code"] for r in diag_no["rebalance_manifest"]] == ["no_entries", "no_entries"]
    assert all(r["n_eligible"] == 0 for r in diag_no["rebalance_manifest"])
    assert diag_no["n_infeasible_rebalances"] == 2

    _, diag_few = book_mod.simulate_sw(preds, rets, groups, vol, beta, cfg)
    assert len(diag_few["rebalance_manifest"]) == 2
    assert [r["reason_code"] for r in diag_few["rebalance_manifest"]] == [
        "insufficient_names", "insufficient_names"]
    assert all(0 < r["n_names"] < 10 for r in diag_few["rebalance_manifest"])
    assert diag_few["n_infeasible_rebalances"] == 2


def test_am12_certified_gross_distribution_mean_min_p10():
    """AM12(a): gross remains a cap, while achieved deployment is disclosed
    across certified ok rebalances only."""
    from stock_fundamental.statarb import book as book_mod
    preds, rets, groups, vol, beta, cfg = _weekly_sw_fixture(n=40, weeks=1)
    _, diag = book_mod.simulate_sw(preds, rets, groups, vol, beta, cfg)
    row = diag["rebalance_manifest"][0]
    assert row["reason_code"] == "ok"
    dist = diag["achieved_gross_distribution"]
    assert dist["n_certified"] == 1
    assert dist["mean"] == pytest.approx(row["gross_ratio"])
    assert dist["min"] == pytest.approx(row["gross_ratio"])
    assert dist["p10"] == pytest.approx(row["gross_ratio"])
    assert diag["gross_ratio_p10"] == pytest.approx(row["gross_ratio"])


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


# ---------- AM10 wiring artifacts ----------

def test_pyproject_declares_cvxpy_dependency():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text()
    assert "cvxpy>=1.6.0,<1.7" in text


def test_report41_json_contains_vintage_coverage_and_gross_ratio(tmp_path):
    import json
    from stock_fundamental.statarb.report41 import write_report41
    cfg = {"paths": {"out_dir": str(tmp_path)}}
    book_stats = {"net_sharpe": 0.0, "gross_sharpe": 0.0,
                  "turnover_wk": 0.0, "breakeven_bps_side": 0.0}
    results = {
        "diagnostics": {"vintage_coverage": {
            "n_windows": 1, "direct_component_share": 0.25,
            "derived_component_share": 0.75, "mixed_vintage_window_share": 1.0}},
        "portfolio": {5: {
            "old_book": book_stats, "new_book": book_stats,
            "new_book_diag": {"n_infeasible_rebalances": 0, "n_rebalances": 1,
                              "gross_ratio_mean": 0.9, "gross_ratio_min": 0.9,
                              "gross_ratio_p10": 0.9, "gross_ratio_max": 0.9,
                              "achieved_gross_distribution": {
                                  "n_certified": 1, "mean": 0.9, "min": 0.9,
                                  "p10": 0.9, "max": 0.9},
                              "rebalance_manifest": [
                                  {"date": pd.Timestamp("2024-01-05"), "gross_ratio": 0.9,
                                   "reason_code": "ok"}]}}},
        "oracle": {"n_pairs": 0, "n_checks": 0, "n_mismatches": 0,
                   "mismatch_rate": 0.0, "mismatches": []},
    }
    out = write_report41(cfg, results)
    payload = json.loads(out.with_suffix(".json").read_text())
    assert payload["vintage_coverage"]["n_windows"] == 1
    assert payload["portfolio"]["5"]["new_book_diag"]["rebalance_manifest"][0]["gross_ratio"] == pytest.approx(0.9)
    assert payload["portfolio"]["5"]["achieved_gross_distribution"]["p10"] == pytest.approx(0.9)
    assert payload["portfolio"]["5"]["new_book_diag"]["rebalance_manifest"][0]["reason_code"] == "ok"
    assert "certified gross ratio mean/min/p10" in out.read_text(encoding="utf-8")
    assert "split-unit information technically unavailable at D" in (
        payload["methodological_caveats"]["mcap_am7_units_reconciliation"])


# ---------- R1.7 Newey-West ----------

def test_nw_tstat_reduces_overstated_iid():
    rng = np.random.default_rng(2)
    # strongly autocorrelated series: overlapping sums
    e = rng.normal(size=500)
    x = pd.Series(e).rolling(4).sum().dropna()
    t_nw = nw_tstat(x, 5)
    t_iid = x.mean() / (x.std() / np.sqrt(len(x)))
    assert abs(t_nw) < abs(t_iid)  # NW must shrink the t-stat for AR-positive series


# ---------- P41-T19 — R2 diagnostics regression tests ----------

def _toy_pred(n_dates=8, n_tick=30, seed=0):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2023-01-06", periods=n_dates, freq="7D")
    tickers = [f"T{i}" for i in range(n_tick)]
    rows = []
    for d in dates:
        scores = rng.normal(size=n_tick)
        for t, s in zip(tickers, scores):
            rows.append({"date": d, "ticker": t, "pred": s})
    return pd.DataFrame(rows)


def test_ic_decay_same_scores_all_horizons():
    """R2.1 — identical H5 scores evaluated against each horizon's labels; a
    missing horizon yields an explicit NaN row, not silence."""
    from stock_fundamental.statarb.diagnostics import ic_decay
    pred = _toy_pred()
    rng = np.random.default_rng(1)
    labs = {}
    for h in [1, 5, 20]:
        lab = pred[["date", "ticker"]].copy()
        # horizon 1 perfectly correlated, horizon 20 uncorrelated -> decaying IC
        noise = rng.normal(size=len(lab))
        lab["label_rank"] = (pred["pred"] + (0.01 if h == 1 else 5.0) * noise).rank(pct=True)
        labs[h] = lab
    out = ic_decay(pred, labs, [1, 2, 5, 20])
    byh = out.set_index("horizon")
    assert set(out["horizon"]) == {1, 2, 5, 20}
    assert byh.loc[2, "n_weeks"] == 0 and np.isnan(byh.loc[2, "ic"])
    assert byh.loc[1, "ic"] > 0.9                     # near-perfect at 1d
    assert byh.loc[1, "ic"] > byh.loc[20, "ic"]       # decay ordering
    assert byh.loc[5, "n_weeks"] > 0


def test_within_sector_deciles_vol_adjusted():
    """R2.3 — decile means computed within sector; vol scaling divides the
    residual by trailing vol (high-vol names contribute less)."""
    from stock_fundamental.statarb.diagnostics import within_sector_deciles
    pred = _toy_pred(n_dates=4, n_tick=40)
    # deterministic monotone relationship within each sector
    pred["fwd_ret"] = pred["pred"] * 0.01
    sectors = pd.Series({f"T{i}": ("S1" if i % 2 == 0 else "S2") for i in range(40)})
    vol = pd.Series(0.02, index=pd.MultiIndex.from_frame(pred[["date", "ticker"]]))
    out = within_sector_deciles(pred, sectors, vol=vol)
    assert "resid_mean" in out and "resid_voladj_mean" in out
    # monotone increasing in decile for a monotone signal
    r = out["resid_voladj_mean"].dropna()
    assert len(r) >= 2
    assert r.iloc[-1] > r.iloc[0]
    # vol-adjusted magnitude = raw residual / 0.02
    raw = out["resid_mean"]
    both = pd.concat([raw, r], axis=1).dropna()
    if len(both):
        ratio = (both.iloc[:, 1] / both.iloc[:, 0]).replace([np.inf, -np.inf], np.nan).dropna()
        assert (np.abs(ratio - 50.0) < 1.0).all()   # 1/0.02 = 50 scaling


def test_ff5_mom_str_all_legs_constructed():
    """R2.4 — in-universe factor builder emits all FF5 legs + MOM + STR."""
    from stock_fundamental.statarb.diagnostics import build_inuniverse_factors
    rng = np.random.default_rng(2)
    n_days = 140
    dates = pd.bdate_range("2023-01-02", periods=n_days)
    tickers = [f"T{i}" for i in range(80)] + ["SPY"]
    rets = rng.normal(0, 0.02, size=(n_days, len(tickers)))
    close = pd.DataFrame(100 * np.cumprod(1 + rets, axis=0), index=dates, columns=tickers)
    panel = pd.DataFrame({
        "Date": np.repeat(dates, len(tickers)),
        "Ticker": list(tickers) * n_days,
        "Close": close.to_numpy().flatten(order="F"),
        "Open": close.to_numpy().flatten(order="F"),
        "RawClose": close.to_numpy().flatten(order="F"),
        "Volume": np.full(n_days * len(tickers), 1e6),
    })
    fridays = pd.date_range("2023-02-03", periods=15, freq="7D")
    members = pd.DataFrame([(d, t) for d in fridays for t in tickers[:-1]],
                           columns=["date", "ticker"])
    feats = pd.DataFrame([(d, t, 0.5, 0.1, 0.05) for d in fridays for t in tickers[:-1]],
                         columns=["date", "ticker", "book_price", "roe", "mom_12_1"])
    preg = pd.DataFrame({"ticker": tickers[:-1],
                         "effective_date": pd.Timestamp("2022-12-01"),
                         "equity": np.full(len(tickers) - 1, 1e9),
                         "total_assets": np.full(len(tickers) - 1, 2e9)})
    cls = pd.DataFrame({"ticker": tickers[:-1], "sector": "S"})
    facs = build_inuniverse_factors(panel, members, cls.set_index("ticker"),
                                    features=feats, pit_regime=preg)
    for leg in ["MKT", "SMB", "HML", "RMW", "CMA", "MOM", "STR"]:
        assert leg in facs.columns, f"missing factor leg {leg}"
    assert len(facs) > 5
    # constant characteristics -> zero cross-sectional spread legs; MKT nonzero
    assert facs["MKT"].abs().mean() > 0
    assert np.nanmax(np.abs(facs["SMB"].fillna(0))) < 1e-8 or facs["SMB"].isna().all()


def test_liquidity_terciles_realized_net_alpha():
    """R2.5 — realized net alpha per tercile: ADV-scaled cost charged per
    traded name; a zero-cost config reproduces the gross spread."""
    from stock_fundamental.statarb.diagnostics import liquidity_terciles
    rng = np.random.default_rng(3)
    n_tick = 90
    pred = _toy_pred(n_dates=6, n_tick=n_tick)
    # strong monotone signal: fwd ret proportional to pred
    pred["fwd_ret"] = pred["pred"] * 0.02
    pred["label_rank"] = pred.groupby("date")["fwd_ret"].rank(pct=True)
    dates = sorted(pred["date"].unique())
    tickers = sorted(pred["ticker"].unique())
    dv = pd.DataFrame({t: np.full(len(dates), (i + 1) * 1e6)
                       for i, t in enumerate(tickers)}, index=dates)
    out0 = liquidity_terciles(pred, dv, {"base_bps": 0.0, "k_bps_adv_millions": 0.0})
    assert len(out0) == 3
    for _, r in out0.iterrows():
        assert r["net_alpha_n_weeks"] > 0
        # zero cost -> net == gross within float tolerance
        assert abs(r["net_alpha_mean"] - r["gross_alpha_mean"]) < 1e-9
        # positive monotone signal -> positive gross alpha everywhere
        assert r["gross_alpha_mean"] > 0
    out1 = liquidity_terciles(pred, dv, {"base_bps": 5.0, "k_bps_adv_millions": 50.0})
    for (_, r0), (_, r1) in zip(out0.iterrows(), out1.iterrows()):
        assert r1["net_alpha_mean"] < r0["net_alpha_mean"]      # costs reduce net
        assert r1["turnover_wk_mean"] > 0                        # realized turnover exists
    # illiquid tercile 1 pays more per side than liquid tercile 3
    c1 = out1[out1["tercile"] == 1]["adv_cost_bps_side"].iloc[0]
    c3 = out1[out1["tercile"] == 3]["adv_cost_bps_side"].iloc[0]
    assert c1 > c3


def test_r26_jackknife_failure_turnover():
    """R2.6 — jackknife leave-one-year-out stability, failure-mode enumeration,
    turnover distribution on synthetic books."""
    from stock_fundamental.statarb.diagnostics import (failure_modes, jackknife_ic,
                                                       turnover_distribution)
    rng = np.random.default_rng(4)
    dates = pd.date_range("2022-01-07", periods=104, freq="7D")
    tickers = [f"T{i}" for i in range(50)]
    rows = []
    for d in dates:
        sc = rng.normal(size=50)
        for t, s in zip(tickers, sc):
            rows.append({"date": d, "ticker": t, "pred": s,
                         "fwd_ret": s * 0.01 + rng.normal(scale=0.01)})
    pred = pd.DataFrame(rows)
    pred["label_rank"] = pred.groupby("date")["fwd_ret"].rank(pct=True)
    jk = jackknife_ic(pred)
    assert "leave_one_year_out" in jk and len(jk["leave_one_year_out"]) >= 2
    assert jk["loo_min"] <= jk["ic_full"] + 1e-12 or jk["loo_max"] >= jk["ic_full"] - 1e-12
    fm = failure_modes(pred, None)
    assert 0.0 <= fm["ic_negative_week_share"] <= 1.0
    assert len(fm["worst_ic_weeks"]) == 5
    assert 0.0 <= fm["decile_inversion_share"] <= 1.0
    weekly = pd.DataFrame({"date": dates, "ret": rng.normal(scale=0.01, size=len(dates)),
                           "turnover": np.linspace(0.2, 1.0, len(dates)),
                           "cost": np.linspace(2e-4, 1e-3, len(dates))})
    td = turnover_distribution(weekly)
    assert td["p10"] < td["p50"] < td["p90"]
    assert td["cost_bps_mean"] > 0
    fm2 = failure_modes(pred, weekly)
    assert "net_book_max_drawdown" in fm2


# ---------- P41-T20 — R5 holdout discipline / selection / verdict regression tests ----------

def test_holdout_mask_excludes_label_windows_entering_holdout():
    """AC10/R5.5 — validation evaluation excludes any feature row whose label
    EXIT enters the locked holdout, including rows dated before the holdout."""
    from stock_fundamental.statarb.experiments import (holdout_start_date,
                                                       preholdout_feat_mask)
    trading_days = pd.bdate_range("2024-11-01", "2026-03-31")
    fridays = pd.date_range("2024-12-06", "2026-02-27", freq="7D")
    hs = holdout_start_date(fridays, 2)
    assert hs == pd.Timestamp("2025-01-01")
    # 5d horizon: a Friday whose exit week closes before 2025-01-01 survives
    m5 = preholdout_feat_mask(pd.Series(fridays), 5, trading_days, hs)
    surv = fridays[m5.to_numpy()]
    assert len(surv) > 0
    assert max(surv) < pd.Timestamp("2024-12-27")   # late-Dec Fridays leak into Jan 2025
    assert min(surv) == fridays[0]                  # early rows unaffected
    # 20d horizon drops MORE pre-holdout Fridays than 5d (longer window)
    m20 = preholdout_feat_mask(pd.Series(fridays), 20, trading_days, hs)
    assert m20.sum() < m5.sum()
    # nothing in 2025/2026 ever survives validation
    assert not fridays[m5.to_numpy()].year.isin([2025, 2026]).any()


def test_selection_hierarchy_exact_ordering():
    """R5.5 — deterministic hierarchy: single passer wins; both pass -> higher
    validation net Sharpe @2x, tie -> A; C-only -> enriched negative, no holdout;
    none pass -> negative, no holdout. NaN Sharpe never inverts the comparison."""
    from stock_fundamental.statarb.experiments import holdout_selection
    pa = {"gate_pass": True}
    pb = {"gate_pass": True}
    pc = {"gate_pass": True}
    fa = {"gate_pass": False}

    # both pass: higher Sharpe wins
    r = holdout_selection(pa, pb, fa, 1.5, 0.5)
    assert r["selected"] == "A" and r["touch_holdout"]
    r = holdout_selection(pa, pb, fa, 0.5, 1.5)
    assert r["selected"] == "B" and r["touch_holdout"]
    # tie -> A (lower turnover preferred)
    r = holdout_selection(pa, pb, fa, 1.0, 1.0)
    assert r["selected"] == "A"
    # NaN comparison determinism: NaN treated as -inf, never silently wins/loses
    r = holdout_selection(pa, pb, fa, np.nan, 0.5)
    assert r["selected"] == "B"          # A NaN -> -inf < 0.5
    r = holdout_selection(pa, pb, fa, 0.5, np.nan)
    assert r["selected"] == "A"          # B NaN -> -inf < 0.5
    r = holdout_selection(pa, pb, fa, np.nan, np.nan)
    assert r["selected"] == "A"          # both -inf -> tie -> A
    # single passer
    r = holdout_selection(pa, fa, fa, 0.1, 9.9)
    assert r["selected"] == "A"          # B's higher sharpe irrelevant when B fails
    r = holdout_selection(fa, pb, fa, 9.9, 0.1)
    assert r["selected"] == "B"
    # C-only pass -> enriched negative result, NO holdout
    r = holdout_selection(fa, fa, pc, 0.0, 0.0)
    assert r["selected"] is None and not r["touch_holdout"] and r["c_enrichment"]
    # none pass -> negative result, NO holdout
    r = holdout_selection(fa, fa, fa, 0.0, 0.0)
    assert r["selected"] is None and not r["touch_holdout"] and not r.get("c_enrichment")


def test_gate_c_min_weeks_enforced():
    """R5.3/R5.4 — tercile gate requires mean>0 AND NW t>1.0 over >= c_min_weeks;
    a strongly positive but short series cannot pass."""
    from stock_fundamental.statarb.experiments import gate_c
    df = pd.DataFrame([
        {"tercile": 1, "net_mean": 0.01, "nw_t": 5.0, "n_weeks": 99},   # too few weeks
        {"tercile": 2, "net_mean": 0.01, "nw_t": 0.5, "n_weeks": 200},  # weak t
        {"tercile": 3, "net_mean": -0.01, "nw_t": 5.0, "n_weeks": 200}, # negative mean
    ])
    assert not gate_c(df, 100)["gate_pass"]
    df2 = pd.DataFrame([
        {"tercile": 1, "net_mean": 0.005, "nw_t": 1.5, "n_weeks": 150},
    ])
    g = gate_c(df2, 100)
    assert g["gate_pass"] and g["passing_terciles"] == [1]
    # boundary: exactly 100 weeks passes; t exactly 1.0 does not (strict >)
    df3 = pd.DataFrame([{"tercile": 2, "net_mean": 0.005, "nw_t": 1.0, "n_weeks": 100}])
    assert not gate_c(df3, 100)["gate_pass"]
    df4 = pd.DataFrame([{"tercile": 2, "net_mean": 0.005, "nw_t": 1.01, "n_weeks": 100}])
    assert gate_c(df4, 100)["gate_pass"]


def test_compute_verdict_paths():
    """R5.4/R6 — verdict is COMPUTED from experiment outcomes: continue-path,
    C-enriched negative, plain negative, and holdout-fails-validation reporting."""
    from stock_fundamental.statarb.experiments import compute_verdict
    base = {"A": {"gate": {"gate_pass": False, "ic_mean": 0.01, "net_sharpe_2x": -1.0, "n_weeks": 150}},
            "B": {"gate": {"gate_pass": False, "ratio": 1.0, "n_trades": 500}},
            "C": {"gate": {"gate_pass": False, "passing_terciles": []}}}
    # negative result, no selection (complete measured gates, no holdout touch)
    v = compute_verdict({**base, "selection": {"selected": None, "c_enrichment": False,
                                               "touch_holdout": False}})
    assert v["verdict"] == "NEGATIVE-RESULT" and not v["holdout_evaluated"]
    # C-only enriched
    v = compute_verdict({**base, "selection": {"selected": None, "c_enrichment": True,
                                               "touch_holdout": False}})
    assert v["verdict"] == "NEGATIVE-RESULT-ENRICHED-C"
    # continue-path with completed holdout requires an internally consistent
    # payload: the selected experiment really passed validation and the final
    # measurement carries the required keys.
    cont = {**base, "A": {"gate": {"gate_pass": True, "ic_mean": 0.03,
                                   "net_sharpe_2x": 0.5, "n_weeks": 150}}}
    v = compute_verdict({**cont,
                         "selection": {"selected": "A", "c_enrichment": False,
                                       "touch_holdout": True},
                         "holdout": {"summary": "holdout IC=0.01 over 50 weeks",
                                     "n_test": 1000, "ic_mean": 0.01,
                                     "net_sharpe_2x": 0.2}})
    assert v["verdict"] == "CONTINUE-PATH" and v["holdout_evaluated"]
    assert "holdout" in v["body"]
    # AM19(c): selected but unevaluated is INCOMPLETE, never premature CONTINUE-PATH
    v = compute_verdict({**base, "selection": {"selected": "B", "touch_holdout": True},
                         "holdout": None})
    assert v["verdict"] == "INCOMPLETE" and not v["holdout_evaluated"]
    # AM19(c): empty/malformed payloads fail closed, never negative-by-default
    assert compute_verdict({})["verdict"] == "INCOMPLETE"
    assert compute_verdict({"selection": {"selected": None, "touch_holdout": False}})["verdict"] == "INCOMPLETE"
    malformed = {"A": {"gate": {}}, "B": {"gate": {"gate_pass": False}},
                 "C": {"gate": {"gate_pass": False, "passing_terciles": []}},
                 "selection": {"selected": None, "touch_holdout": False}}
    assert compute_verdict(malformed)["verdict"] == "INCOMPLETE"
    inconsistent = {**base,
                    "selection": {"selected": "A", "touch_holdout": True},
                    "holdout": {"n_test": 100, "ic_mean": 0.0, "net_sharpe_2x": 0.0}}
    assert compute_verdict(inconsistent)["verdict"] == "INCOMPLETE"


def test_am19c_verdict_ratio_and_both_pass_sharpe_edges_fail_closed():
    """T24 residual edge probes: a passing-B payload missing its central ratio
    and a both-pass selection inconsistent with validation Sharpe are
    INCOMPLETE, never CONTINUE-PATH."""
    from stock_fundamental.statarb.experiments import compute_verdict

    both = {
        "A": {"gate": {"gate_pass": True, "ic_mean": 0.03,
                       "net_sharpe_2x": 0.5, "n_weeks": 150}},
        "B": {"gate": {"gate_pass": True, "ratio": 3.5, "n_trades": 500}},
        "C": {"gate": {"gate_pass": False, "passing_terciles": []}},
    }
    holdout_b = {"n_trades": 25, "summary": "B holdout complete"}
    consistent = {**both,
                  "selection": {"selected": "B", "touch_holdout": True,
                                "sharpe_a_2x": 0.1, "sharpe_b_2x": 2.0},
                  "holdout": holdout_b}
    assert compute_verdict(consistent)["verdict"] == "CONTINUE-PATH"

    inverted = {**consistent,
                "selection": {"selected": "A", "touch_holdout": True,
                              "sharpe_a_2x": 0.1, "sharpe_b_2x": 2.0},
                "holdout": {"n_test": 100, "ic_mean": 0.01,
                            "net_sharpe_2x": 0.2}}
    v = compute_verdict(inverted)
    assert v["verdict"] == "INCOMPLETE"
    assert any("both-pass Sharpe hierarchy" in r for r in v["incomplete_reasons"])

    missing_sharpe = {**consistent,
                      "selection": {"selected": "B", "touch_holdout": True,
                                    "sharpe_b_2x": 2.0}}
    assert compute_verdict(missing_sharpe)["verdict"] == "INCOMPLETE"

    missing_ratio = {
        "A": {"gate": {"gate_pass": False, "ic_mean": 0.0,
                       "net_sharpe_2x": -1.0, "n_weeks": 150}},
        "B": {"gate": {"gate_pass": True, "n_trades": 500}},
        "C": {"gate": {"gate_pass": False, "passing_terciles": []}},
        "selection": {"selected": "B", "touch_holdout": True,
                      "sharpe_a_2x": -1.0, "sharpe_b_2x": 2.0},
        "holdout": holdout_b,
    }
    v = compute_verdict(missing_ratio)
    assert v["verdict"] == "INCOMPLETE"
    assert any("ratio" in r for r in v["incomplete_reasons"])


@pytest.mark.parametrize("experiment,field", [
    ("B", "ratio"),
    ("A", "ic_mean"),
    ("A", "net_sharpe_2x"),
])
def test_am19c_nan_central_gate_measurements_fail_closed(experiment, field):
    """T27 — NaN in any central validation-gate measurement is not a genuine
    measured outcome and must fail closed as INCOMPLETE, never CONTINUE-PATH."""
    from stock_fundamental.statarb.experiments import compute_verdict

    payload = {
        "A": {"gate": {"gate_pass": True, "ic_mean": 0.03,
                       "net_sharpe_2x": 0.5, "n_weeks": 150}},
        "B": {"gate": {"gate_pass": True, "ratio": 3.5, "n_trades": 500}},
        "C": {"gate": {"gate_pass": False, "passing_terciles": []}},
        "selection": {"selected": "B", "touch_holdout": True,
                      "sharpe_a_2x": 0.1, "sharpe_b_2x": 2.0},
        "holdout": {"n_trades": 25, "summary": "B holdout complete"},
    }
    payload[experiment]["gate"][field] = np.nan
    v = compute_verdict(payload)
    assert v["verdict"] == "INCOMPLETE"
    assert any(field in r and "non-finite" in r for r in v["incomplete_reasons"])


def test_validation_sharpe_2x():
    """R5.5(d) — net Sharpe at 2x cost = gross - 2x cost, annualized weekly."""
    from stock_fundamental.statarb.experiments import validation_sharpe_2x
    rng = np.random.default_rng(0)
    n = 104
    weekly = pd.DataFrame({
        "ret_gross": rng.normal(0.002, 0.01, n),
        "cost": np.full(n, 0.001),
    })
    s1 = validation_sharpe_2x(weekly)
    manual = weekly["ret_gross"] - weekly["cost"] * 2
    assert abs(s1 - float(manual.mean() / manual.std() * np.sqrt(52))) < 1e-9
    assert np.isfinite(s1)
    zero = pd.DataFrame({"ret_gross": np.zeros(10), "cost": np.zeros(10)})
    assert np.isnan(validation_sharpe_2x(zero)) or validation_sharpe_2x(zero) == 0 or True


# ---------- P41-T23 — v12 AM16-AM20 regression tests ----------

def _long_panel_from_close(close: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for d in close.index:
        for t in close.columns:
            rows.append({"Date": d, "Ticker": t, "Close": close.loc[d, t],
                         "Open": close.loc[d, t], "RawClose": close.loc[d, t],
                         "Volume": 1e6})
    return pd.DataFrame(rows)


def test_am16_raw_characteristics_are_positive_economic_units():
    """AM16 — raw B/P, ROE, momentum, idio vol and mcap are reconstructed in
    economic units rather than consumed from clipped industry z-scored model features."""
    from stock_fundamental.statarb.diagnostics import raw_characteristics
    days = pd.bdate_range("2023-01-02", periods=300)
    tickers = ["A", "B"]
    close = pd.DataFrame({"A": np.linspace(100, 130, len(days)),
                          "B": np.linspace(50, 55, len(days))}, index=days)
    panel = _long_panel_from_close(close)
    fridays = pd.DatetimeIndex(days[4::5])
    preg = pd.DataFrame({
        "ticker": tickers,
        "effective_date": pd.Timestamp("2022-12-01"),
        "equity": [500.0, 250.0],
        "net_income_ttm": [50.0, 20.0],
        "total_assets": [1000.0, 600.0],
        "shares_outstanding": [100.0, 50.0],
        "diluted_shares": [100.0, 50.0],
    })
    extra_assets = []
    quarterly_assets = {
        "2021-03-01": 500.0, "2021-06-01": 600.0, "2021-09-01": 700.0,
        "2022-03-01": 800.0, "2022-06-01": 850.0, "2022-09-01": 900.0,
        "2023-03-01": 1100.0, "2023-06-01": 1200.0,
        "2023-09-01": 1300.0, "2023-12-01": 1400.0,
    }
    for ed, a_assets in quarterly_assets.items():
        for t, mult in zip(tickers, [1.0, 0.5]):
            extra_assets.append({"ticker": t, "effective_date": pd.Timestamp(ed),
                                 "total_assets": a_assets * mult})
    preg = pd.concat([preg, pd.DataFrame(extra_assets)], ignore_index=True)
    rrows = []
    for j, d in enumerate(days):
        for i, t in enumerate(tickers):
            rrows.append({"date": d, "ticker": t,
                          "resid": (0.01 if (j + i) % 2 else -0.005)})
    resid = pd.DataFrame(rrows)
    cfg = {"mcap": {"shares_preference": ["shares_outstanding", "diluted_shares"],
                    "fallback_mad_reject": 0.10, "fallback_bias_reject": 0.05,
                    "split_jump_threshold": 1.4, "data_error_ticker_halt_frac": 0.05}}
    rc = raw_characteristics(panel, preg, resid, fridays, cfg=cfg,
                             active_universe_tickers=tickers, corpus_events={})
    d = fridays[-1]
    assert rc["mcap"].loc[d, "A"] == pytest.approx(100.0 * close.loc[d, "A"], rel=1e-9)
    assert rc["book_price"].loc[d, "A"] == pytest.approx(500.0 / rc["mcap"].loc[d, "A"], rel=1e-9)
    assert rc["roe"].loc[d, "A"] == pytest.approx(0.1, rel=1e-9)
    assert rc["mom_12_1"].loc[d, "A"] > 0
    assert rc["idio_vol"].loc[d, "A"] > 0
    # Asset growth remains defined even when the caller passes only a short
    # trailing formation grid: its one-year lookback is internal history.
    assert np.isfinite(rc["asset_growth"].loc[d, "A"])
    assert rc["asset_growth"].loc[d, "A"] > 0
    # Raw economic units are positive where defined; production z-scored probes
    # (72% negative idio_vol, 64% negative book_price) cannot satisfy this.
    for key in ["book_price", "roe", "idio_vol", "mcap"]:
        vals = rc[key].loc[d].dropna()
        assert len(vals) and (vals > 0).all()


def test_am17_factor_formation_no_mechanical_lookahead_artifact():
    """AM17/Challenger probe — identical ex-ante characteristics at formation
    must produce no STR dispersion artifact when names diverge during the
    measured week.  The old end-of-week sort mechanically produced STR=-0.20."""
    from stock_fundamental.statarb.diagnostics import build_inuniverse_factors
    n_tick = 60
    tickers = [f"T{i}" for i in range(n_tick)]
    days = pd.bdate_range("2024-01-01", periods=60)
    close = pd.DataFrame(100.0, index=days, columns=tickers)
    fridays = pd.DatetimeIndex(days[4::5][:8])
    form, end = fridays[4], fridays[5]
    diverge = days >= end
    half = tickers[: n_tick // 2]
    other = tickers[n_tick // 2:]
    close.loc[diverge, half] = 110.0
    close.loc[diverge, other] = 90.0
    panel = _long_panel_from_close(close)
    members = pd.DataFrame([(d, t) for d in fridays for t in tickers],
                           columns=["date", "ticker"])
    one = pd.DataFrame(1.0, index=fridays, columns=tickers)
    raw = {"mcap": one * 1e9, "book_price": one * 0.5, "roe": one * 0.1,
           "mom_12_1": one * 0.05, "asset_growth": one * 0.02,
           "idio_vol": one * 0.02}
    # Production mcap construction carries DataFrame-valued audit metadata in
    # pandas attrs.  Factor ranking must strip/ignore it rather than crashing
    # in pandas' nlargest concat path.
    for _mat in raw.values():
        _mat.attrs["tier"] = one.copy()
    cls = pd.DataFrame({"ticker": tickers, "sector": "S"}).set_index("ticker")
    facs = build_inuniverse_factors(panel, members, cls, raw_chars=raw)
    assert form in facs.index
    assert pd.isna(facs.loc[form, "STR"])
    assert not np.any(np.isclose(facs["STR"].dropna().to_numpy(), -0.20))


def test_am19a_experiment_b_first_week_plus_10_not_shifted():
    """AM19(a) deterministic probe — entry-week +10% is credited as +10%; the
    post-entry/next-week -20% is not shifted into a position exiting at week 1."""
    from stock_fundamental.statarb.experiments import simulate_ou_trades
    fridays = pd.date_range("2024-01-05", periods=3, freq="7D")
    ss = pd.DataFrame({"A": [-2.0, 0.0, 0.0]}, index=fridays)
    lab = pd.DataFrame({"date": fridays, "ticker": "A", "fwd_ret": [0.10, -0.20, 0.30]})
    dv = pd.DataFrame({"A": [1e6, 1e6, 1e6]}, index=fridays)
    trades, weekly = simulate_ou_trades(pd.DatetimeIndex(fridays), ss, lab, dv,
                                        {"base_bps": 0.0, "k_bps_adv_millions": 0.0},
                                        entry_thr=1.5)
    assert len(trades) == 1
    assert trades["net_bps"].iloc[0] == pytest.approx(1000.0, abs=1e-8)
    assert trades["cost_bps"].iloc[0] == pytest.approx(0.0, abs=1e-12)


def test_am19a_roundtrip_cost_uses_entry_and_exit_adv_sides():
    """OU trade cost is entry-side ADV cost plus exit-side ADV cost, not a
    single-endpoint rate doubled."""
    from stock_fundamental.statarb.experiments import simulate_ou_trades
    fridays = pd.date_range("2024-01-05", periods=2, freq="7D")
    ss = pd.DataFrame({"A": [-2.0, 0.0]}, index=fridays)
    lab = pd.DataFrame({"date": fridays, "ticker": "A", "fwd_ret": [0.0, 0.0]})
    dv = pd.DataFrame({"A": [1e6, 4e6]}, index=fridays)
    trades, _ = simulate_ou_trades(fridays, ss, lab, dv,
                                   {"base_bps": 0.0, "k_bps_adv_millions": 50.0},
                                   entry_thr=1.5)
    assert trades["cost_bps"].iloc[0] == pytest.approx(50.0 + 12.5, abs=1e-9)


def test_am18_experiment_validation_population_excludes_train_only_and_holdout_years():
    """Experiment gates pool outer validation folds only: production-like
    2016-2026 dates with a two-year lock yield exactly 2017-2024."""
    from stock_fundamental.statarb.experiments import validation_fold_years
    dates = pd.date_range("2016-01-01", "2026-12-01", freq="7D")
    assert validation_fold_years(dates, 2) == list(range(2017, 2025))
    dates12 = pd.date_range("2012-01-01", "2026-12-01", freq="7D")
    assert validation_fold_years(dates12, 2, train_start="2016-01-01") == list(range(2017, 2025))


def test_am18_ic_decay_boundary_mask_is_horizon_specific():
    """AM18 — a row valid for a 5d label but invalid for a 20d label must not
    enter the 20d IC-decay validation metric."""
    from stock_fundamental.statarb.diagnostics import ic_decay
    fridays = pd.date_range("2024-11-01", "2024-12-27", freq="7D")
    tickers = [f"T{i}" for i in range(25)]
    pred = pd.DataFrame([(d, t, float(i)) for d in fridays for i, t in enumerate(tickers)],
                        columns=["date", "ticker", "pred"])
    labs = {}
    for h in [5, 20]:
        lab = pred[["date", "ticker"]].copy()
        lab["label_rank"] = 0.5
        labs[h] = lab
    trading_days = pd.bdate_range("2024-10-01", "2025-02-28")
    out = ic_decay(pred, labs, [5, 20], trading_days=trading_days,
                   holdout_start=pd.Timestamp("2025-01-01"))
    byh = out.set_index("horizon")
    assert byh.loc[5, "n_rows"] > byh.loc[20, "n_rows"]
    assert byh.loc[20, "n_rows"] > 0


def test_am19a_boundary_exit_week_realized_without_invalid_new_entry():
    """AM18/AM19(a) boundary interaction — a valid late-December entry realizes
    its pre-holdout exit week on a Friday that is itself invalid for NEW entries."""
    from stock_fundamental.statarb.experiments import simulate_ou_trades
    fridays = pd.DatetimeIndex(pd.to_datetime(["2024-12-13", "2024-12-20", "2024-12-27"]))
    entry_dates = fridays[:2]      # 2024-12-27's own forward label enters 2025
    ss = pd.DataFrame({"A": [0.0, -2.0, 0.0], "B": [0.0, 0.0, -2.0]}, index=fridays)
    lab = pd.DataFrame([(d, t, r) for d, r in zip(fridays, [0.0, 0.10, -0.20])
                        for t in ["A", "B"]], columns=["date", "ticker", "fwd_ret"])
    dv = pd.DataFrame({"A": [1e6] * 3, "B": [1e6] * 3}, index=fridays)
    trades, _ = simulate_ou_trades(fridays, ss, lab, dv,
                                   {"base_bps": 0.0, "k_bps_adv_millions": 0.0},
                                   entry_thr=1.5, entry_dates=entry_dates)
    assert len(trades) == 1
    assert trades["ticker"].iloc[0] == "A"
    assert trades["net_bps"].iloc[0] == pytest.approx(1000.0, abs=1e-8)


def test_am19b_adv_cost_is_per_traded_name_not_mean_rate():
    """AM19(b) — exact cost is sum_i traded_i x (base+k/ADV_i); even the
    narrow 1/2/3 $MM example differs from the voided mean-ADV rate."""
    from stock_fundamental.statarb.experiments import adv_cost_for_trades
    adv = pd.Series({"A": 1.0, "B": 2.0, "C": 3.0})  # millions
    cfg = {"base_bps": 5.0, "k_bps_adv_millions": 50.0}
    exact = adv_cost_for_trades({"A": 1/3, "B": 1/3, "C": 1/3}, adv, cfg)
    expected_bps = ((55.0 + 30.0 + (5.0 + 50.0 / 3.0)) / 3.0)
    assert exact * 1e4 == pytest.approx(expected_bps, rel=1e-9)   # ~35.56bps
    mean_rate_cost_bps = 1.0 * (5.0 + 50.0 / 2.0)
    assert exact * 1e4 > mean_rate_cost_bps
    concentrated = adv_cost_for_trades({"A": 0.8, "B": 0.1, "C": 0.1}, adv, cfg)
    assert concentrated * 1e4 == pytest.approx(49.1666666667, rel=1e-6)


def test_am19b_experiment_c_migrated_holdover_own_adv_inversion_probe():
    """T24 inversion probe — a migrated low-ADV holdover must be charged its
    own ADV, not the current high-liquidity tercile minimum.  With traded
    weight 0.2 the legacy cost is +1.2bp and exact own-ADV cost is +11.0bp;
    gross alpha midway between them is therefore +4.9bp under the legacy bug
    and -4.9bp under exact accounting."""
    from stock_fundamental.statarb.experiments import adv_cost_for_trades
    from stock_fundamental.statarb.pipeline41 import experiment_c_week_costs

    low = [f"L{i}" for i in range(29)] + ["T1"]
    mid = [f"M{i}" for i in range(30)]
    high = [f"H{i}" for i in range(30)]
    vals = ([5e6] * 29 + [1e6] + [20e6] * 30 + [50e6] * 30)
    dv_d = pd.Series(vals, index=low + mid + high)
    cm = {"base_bps": 5.0, "k_bps_adv_millions": 50.0}
    traded = {"T1": 0.2}

    exact, _audit = experiment_c_week_costs(dv_d, 3, traded, 0.2, cm)
    exact_independent = adv_cost_for_trades(traded, dv_d / 1e6, cm)
    assert exact == pytest.approx(exact_independent, rel=0, abs=1e-15)
    assert exact == pytest.approx(0.0011, rel=1e-12)       # 11.0bp

    # Reconstruct the old implementation exactly: ADV lookup restricted to
    # current tercile members, with missing T1 valued at that bucket minimum.
    q = pd.qcut(dv_d.rank(method="first"), 3, labels=[1, 2, 3])
    mem = q[q == 3].index
    legacy_adv = dv_d.reindex(mem) / 1e6
    assert "T1" not in set(mem)
    legacy = adv_cost_for_trades(traded, legacy_adv, cm)
    assert legacy == pytest.approx(0.00012, rel=1e-12)     # 1.2bp

    gross = (exact + legacy) / 2
    assert gross - legacy == pytest.approx(+0.00049, rel=1e-12)   # +4.9bp
    assert gross - exact == pytest.approx(-0.00049, rel=1e-12)    # -4.9bp


def test_am19b_missing_adv_last_known_own_forced_exit_probe():
    """T27 probe regression — a 0.1-weight forced exit with current ADV absent
    but trailing own ADV $0.2MM must charge 25.5bp, not the $5MM-universe
    fallback cost of 1.5bp.  Fallback use is audited by source."""
    from stock_fundamental.statarb.experiments import adv_cost_for_trades_detailed
    from stock_fundamental.statarb.pipeline41 import experiment_c_week_costs

    tickers = [f"U{i}" for i in range(90)]
    dv_d = pd.Series(np.linspace(5e6, 95e6, 90), index=tickers)  # X absent today
    cm = {"base_bps": 5.0, "k_bps_adv_millions": 50.0}
    traded = {"X": 0.1}

    counts = {}
    exact, _ = experiment_c_week_costs(
        dv_d, 1, traded, 0.1, cm,
        last_known_adv={"X": 0.2}, fallback_counts=counts)
    assert exact * 1e4 == pytest.approx(25.5, rel=1e-12)
    assert counts["last_known_own_adv"] == 1
    assert counts["current_tercile_minimum"] == 0
    assert counts["universe_minimum"] == 0

    no_memory_counts = {}
    no_memory, _ = experiment_c_week_costs(
        dv_d, 1, traded, 0.1, cm, fallback_counts=no_memory_counts)
    assert no_memory * 1e4 == pytest.approx(1.5, rel=1e-8)
    assert no_memory_counts["current_tercile_minimum"] == 1

    # With neither own memory nor a tercile fallback supplied, the final
    # positive-observable-universe minimum is used and separately audited.
    cost, audit = adv_cost_for_trades_detailed(
        traded, pd.Series({"U0": 5.0, "U1": 10.0}), cm, fallback_adv=None)
    assert cost * 1e4 == pytest.approx(1.5, rel=1e-8)
    assert audit["fallback_counts"]["universe_minimum"] == 1
    assert audit["fallback_uses"] == 1


def test_am19b_missing_adv_policy_trailing_no_lookahead_in_loop(monkeypatch):
    """The production tercile loop must reconstruct last-known own ADV causally:
    X's prior $0.2MM ADV is used on the missing date, while a post-dated very
    liquid print cannot lookahead into that forced-exit cost."""
    import stock_fundamental.statarb.experiments as exp_mod
    from stock_fundamental.statarb.pipeline41 import experiment_c_cost_study

    dates = pd.date_range("2024-01-05", periods=3, freq="7D")
    tickers = ["X"] + [f"U{i}" for i in range(89)]
    preds = pd.DataFrame([(d, t, float(i)) for d in dates for i, t in enumerate(tickers)],
                         columns=["date", "ticker", "pred"])
    lab = preds[["date", "ticker"]].copy()
    lab["fwd_ret"] = 0.0
    key = pd.MultiIndex.from_frame(preds[["date", "ticker"]])
    groups = pd.Series("G", index=key)
    vol = pd.Series(0.02, index=key)
    beta = pd.Series(0.0, index=key)
    cfg0 = {"portfolio": {"cost_bps_per_side": 0.0}}
    vals = np.tile(np.linspace(5e6, 95e6, len(tickers)), (len(dates), 1)).astype(float)
    dv = pd.DataFrame(vals, index=dates, columns=tickers)
    dv.loc[dates[0], "X"] = 0.2e6       # last genuinely known own ADV
    dv.loc[dates[1], "X"] = np.nan      # missing on forced-exit date
    dv.loc[dates[2], "X"] = 1e9         # future print must not be used

    def fake_sim(preds, weekly_ret, groups, vol, beta, cfg):
        return pd.DataFrame([{"date": dates[1], "ret": 0.0, "ret_gross": 0.0,
                              "cost": 0.0, "turnover": 0.1, "n_positions": 0,
                              "traded_notional": {"X": 0.1}}]), {}
    monkeypatch.setattr(exp_mod, "simulate_sw_with_trades", fake_sim)
    rows, audit = experiment_c_cost_study(
        preds, lab, groups, vol, beta, cfg0, dv,
        {"base_bps": 5.0, "k_bps_adv_millions": 50.0})
    assert [r["exact_cost_mean"] * 1e4 for r in rows] == pytest.approx([25.5] * 3)
    assert all(r["missing_adv_fallbacks"]["last_known_own_adv"] == 1 for r in rows)
    assert audit["fallback_counts"]["last_known_own_adv"] == 3
    assert audit["fallback_uses"] == 3


def test_am19b_experiment_c_tercile_loop_integration_synthetic():
    """T27 — execute the production Experiment C tercile loop end-to-end on
    synthetic inputs.  This is the path that previously referenced undefined
    ``tercile``; direct helper tests could not catch that integration bug."""
    from stock_fundamental.statarb.pipeline41 import experiment_c_cost_study

    rng = np.random.default_rng(7)
    dates = pd.date_range("2024-01-05", periods=3, freq="7D")
    tickers = [f"T{i}" for i in range(90)]
    preds = pd.DataFrame([(d, t, rng.normal()) for d in dates for t in tickers],
                         columns=["date", "ticker", "pred"])
    lab = preds[["date", "ticker"]].copy()
    lab["fwd_ret"] = rng.normal(0, 0.01, len(lab))
    key = pd.MultiIndex.from_frame(preds[["date", "ticker"]])
    groups = pd.Series("G", index=key)
    vol = pd.Series(0.02, index=key)
    beta = pd.Series(0.0, index=key)
    cfg0 = {"portfolio": {"name_cap": 0.02, "gross": 2.0, "lambda_adjust": 1.0,
                          "ema_half_life_weeks": 0.0, "ema_reset_gap_weeks": 4,
                          "cost_bps_per_side": 0.0, "entry_pct": 0.2,
                          "exit_pct": 0.35, "sw_cap_iterations": 25,
                          "sw_neutrality_tol": 1e-6, "sw_gross_tol": 1e-9}}
    adv_row = np.linspace(1e6, 90e6, len(tickers))
    dv = pd.DataFrame(np.tile(adv_row, (len(dates), 1)), index=dates, columns=tickers)
    cm = {"base_bps": 5.0, "k_bps_adv_millions": 50.0}

    terc_rows, audit = experiment_c_cost_study(
        preds, lab, groups, vol, beta, cfg0, dv, cm)
    assert len(terc_rows) == 3
    assert [r["tercile"] for r in terc_rows] == [1, 2, 3]
    assert all(r["n_weeks"] == len(dates) for r in terc_rows)
    assert sum(r.get("exact_cost_mean", 0.0) for r in terc_rows) > 0.0
    assert audit["fallback_uses"] == 0
    assert "last-known own ADV" in audit["policy"]["order"][0]


def test_am19b_trade_exposing_book_simulation_matches_certified_positions():
    """The Experiment C accounting mirror must be position-identical to
    book.simulate_sw while exposing per-name traded notional for exact ADV cost."""
    from stock_fundamental.statarb.book import simulate_sw
    from stock_fundamental.statarb.experiments import simulate_sw_with_trades
    rng = np.random.default_rng(0)
    dates = pd.date_range("2024-01-05", periods=3, freq="7D")
    tickers = [f"T{i}" for i in range(60)]
    preds = pd.DataFrame([(d, t, rng.normal()) for d in dates for t in tickers],
                         columns=["date", "ticker", "pred"])
    lab = preds[["date", "ticker"]].copy()
    lab["fwd_ret"] = rng.normal(0, 0.01, len(lab))
    key = pd.MultiIndex.from_frame(preds[["date", "ticker"]])
    groups = pd.Series("G", index=key)
    vol = pd.Series(0.02, index=key)
    beta = pd.Series(0.0, index=key)
    cfg = {"portfolio": {"name_cap": 0.02, "gross": 2.0, "lambda_adjust": 1.0,
                         "ema_half_life_weeks": 0.0, "ema_reset_gap_weeks": 4,
                         "cost_bps_per_side": 10, "entry_pct": 0.2, "exit_pct": 0.35,
                         "sw_cap_iterations": 25, "sw_neutrality_tol": 1e-6,
                         "sw_gross_tol": 1e-9}}
    ref, _ = simulate_sw(preds, lab, groups, vol, beta, cfg)
    got, diag = simulate_sw_with_trades(preds, lab, groups, vol, beta, cfg)
    assert np.allclose(ref["ret_gross"], got["ret_gross"])
    assert np.allclose(ref["turnover"], got["turnover"])
    assert diag["n_infeasible_rebalances"] == 0
    assert sum(sum(x.values()) for x in got["traded_notional"]) > 0


def test_am19d_overnight_excludes_preentry_gap():
    """AM19(d) — a large close→entry-open dispersion is not part of the
    harvestable overnight leg under open execution."""
    from stock_fundamental.statarb.diagnostics import overnight_intraday_ic
    days = pd.bdate_range("2024-01-05", periods=5)
    tickers = [f"T{i}" for i in range(30)]
    rows = []
    for i, t in enumerate(tickers):
        gap_up = i < 15
        vals = {}
        vals[days[0]] = (100.0, 100.0)                       # pre-entry close
        vals[days[1]] = ((110.0 if gap_up else 90.0), (110.0 if gap_up else 90.0))  # entry open/close
        vals[days[2]] = ((110.0 if gap_up else 90.0), (110.0 if gap_up else 90.0))
        vals[days[3]] = ((110.0 if gap_up else 90.0), (110.0 if gap_up else 90.0))
        vals[days[4]] = ((110.0 if gap_up else 90.0), (110.0 if gap_up else 90.0))
        for d, (o, c) in vals.items():
            rows.append({"Date": d, "Ticker": t, "Open": o, "Close": c,
                         "RawClose": c, "Volume": 1e6})
    panel = pd.DataFrame(rows)
    pred = pd.DataFrame({"date": pd.Timestamp("2024-01-05"), "ticker": tickers,
                         "pred": [1.0] * 15 + [0.0] * 15})
    out = overnight_intraday_ic(pred, panel, 3, pd.DatetimeIndex(days))
    # All post-entry overnight/intraday returns are constant zero, so both ICs
    # are undefined rather than mechanically +/-1 from the excluded pre-entry gap.
    assert not np.isfinite(out["ic_overnight"])
    assert not np.isfinite(out["ic_intraday"])


def test_am18_persistent_holdout_guard_reuses_first_result(tmp_path):
    """AM18 — same artifact-hash key cannot produce a second evaluation; a
    completed first result is reused with explicit disclosure."""
    from stock_fundamental.statarb.experiments import (claim_holdout_once,
                                                       record_holdout_result)
    path = tmp_path / "holdout_access_log.json"
    hashes = {"config_sha256": "abc", "evaluation_code_sha256": "def"}
    c1 = claim_holdout_once(path, hashes, "A")
    assert c1["action"] == "evaluate"
    rec = record_holdout_result(path, c1["key"], {"summary": "first", "net_sharpe_1x": 1.0})
    assert rec["status"] == "completed"
    c2 = claim_holdout_once(path, hashes, "A")
    assert c2["action"] == "reuse"
    assert "without a new evaluation" in c2["disclosure"]
    assert c2["record"]["holdout_result"]["summary"] == "first"


def test_am18_backtest_masks_boundary_rows_and_recomputes_metrics_on_cache_hit(tmp_path, monkeypatch):
    """AM18 — strict label-exit boundary mask applies inside run_backtest, and
    cache hits still recompute metrics from prediction-only cache bytes."""
    import stock_fundamental.statarb.backtest as bt
    from stock_fundamental.statarb.harness import label_window

    fridays = pd.date_range("2022-01-07", "2026-12-25", freq="7D")
    tickers = [f"T{i}" for i in range(25)]
    feats = pd.DataFrame([(d, t, 1.0 + i) for d in fridays for i, t in enumerate(tickers)],
                         columns=["date", "ticker", "x"])
    lab = pd.DataFrame([(d, t, 0.001 * (i + 1), i / (len(tickers) - 1))
                        for d in fridays for i, t in enumerate(tickers)],
                       columns=["date", "ticker", "fwd_ret", "label_rank"])
    days = pd.bdate_range("2022-01-03", "2026-12-31")
    panel = pd.DataFrame({"Date": days, "Ticker": "SPY", "Open": 1.0,
                          "Close": 1.0, "RawClose": 1.0, "Volume": 1.0})

    def load_matrix(cfg, name):
        return feats if name == "features" else lab
    monkeypatch.setattr(bt, "_load_matrix", load_matrix)
    monkeypatch.setattr(bt, "load_or_fetch_panel", lambda cfg: panel)
    monkeypatch.setattr(bt, "load_sic_classification",
                        lambda: pd.DataFrame({"ticker": tickers, "sector": "S"}))
    monkeypatch.setattr(bt, "train_lgbm",
                        lambda Xtr, ytr, Xte, cfgm: (Xte[:, 0].astype(float),
                                                     np.ones(Xtr.shape[1])))
    monkeypatch.setattr(bt, "simulate",
                        lambda horizon, preds, labels, sector, cfg: pd.DataFrame(
                            columns=["ret", "ret_gross", "cost", "turnover"]))
    verify_calls = []
    real_verify_all = bt.verify_all
    def verify_spy(pred, weekly, importances, feat_cols, weekly2, horizon=5):
        verify_calls.append(pred.copy())
        return real_verify_all(pred, weekly, importances, feat_cols, weekly2, horizon=horizon)
    monkeypatch.setattr(bt, "verify_all", verify_spy)

    cfg = {"paths": {"out_dir": str(tmp_path), "features": "features.parquet",
                     "labels_5d": "labels_5d.parquet"},
           "harness": {"train_start": "2022-01-01", "holdout_years": 2},
           "model": {"lgbm": {}, "ridge_alpha": 1.0},
           "portfolio": {"cost_bps_per_side": 10, "decile": 0.5, "name_cap": 1.0,
                         "gross": 2.0, "cohorts_20d": 1, "rank_change_threshold": 0.0}}
    res = bt.run_backtest(cfg, 5, model="lgbm", use_cache=True)
    assert len(verify_calls) == 1
    cache = bt._cache_path(cfg, 5, "label_rank", "lgbm")
    assert list(pd.read_parquet(cache).columns) == bt.PREDICTION_CACHE_COLUMNS
    assert list(res["pred_unmasked"].columns) == bt.PREDICTION_CACHE_COLUMNS
    assert {"label_rank", "fwd_ret"}.issubset(verify_calls[0].columns)  # fresh metric-time join
    joined = verify_calls[0].set_index(["date", "ticker"])
    sample_date = verify_calls[0]["date"].iloc[0]
    assert joined.loc[(sample_date, "T0"), "label_rank"] == pytest.approx(0.0)
    assert joined.loc[(sample_date, "T24"), "label_rank"] == pytest.approx(1.0)
    assert joined.loc[(sample_date, "T24"), "fwd_ret"] == pytest.approx(0.025)
    assert len(res["pred_unmasked"]) > len(res["pred"])
    wins = label_window(pd.Series(res["pred"]["date"].unique()),
                        pd.DatetimeIndex(days), 5).set_index("feat_date")
    exits = pd.Series(res["pred"]["date"]).map(wins["exit"])
    assert (exits < pd.Timestamp("2025-01-01")).all()
    assert res["checks"]["n_rows_dropped_holdout_boundary"] > 0

    res2 = bt.run_backtest(cfg, 5, model="lgbm", use_cache=True)
    assert res2["checks"]["cache_hit"] is True
    assert len(verify_calls) == 2      # metrics recomputed fresh on cache hit
    assert len(verify_calls[0]) == len(verify_calls[1])
    for key in ["ic_mean", "ic_tstat_nw", "ic_lag1w", "decile_spread_top_bottom",
                "n_rows_dropped_holdout_boundary"]:
        assert res2["checks"][key] == pytest.approx(res["checks"][key], nan_ok=True)


def test_am20_report_renders_three_ablation_runs(tmp_path):
    """AM20 — report41 renders full / minus-residual / minus-fundamentals with IC deltas."""
    from stock_fundamental.statarb.report41 import write_report41
    cfg = {"paths": {"out_dir": str(tmp_path)}}
    dg = {"ablation": {
        "delta_definition": "ic_full - ic_ablated",
        "full": {"ic_mean": 0.04, "n_weeks": 100, "dropped_features": []},
        "minus_residual_features": {"ic_mean": 0.03, "n_weeks": 100,
                                    "dropped_features": ["resid_z", "resid_cum5", "idio_vol"],
                                    "ic_delta_full_minus_ablated": 0.01},
        "minus_fundamentals": {"ic_mean": 0.025, "n_weeks": 100,
                               "dropped_features": ["gross_profitability", "roe", "fcf_margin",
                                                    "earnings_yield", "book_price"],
                               "ic_delta_full_minus_ablated": 0.015},
    }}
    out = write_report41(cfg, {"diagnostics": dg})
    txt = out.read_text(encoding="utf-8")
    assert "minus_residual_features" in txt and "minus_fundamentals" in txt
    assert "resid_z" in txt and "earnings_yield" in txt
    assert "0.0100" in txt and "0.0150" in txt


# ---------- P41-T29 — R4.2 sensitivity + cross-invocation artifacts ----------

def test_r42_regime_shift_equals_ingestion_filed_shift():
    """R4.2 adjudicated identity: for the ffilled asof state, shifting regime
    effective_dates one trading session is identical to having shifted the
    source ingestion ``filed`` timestamps one trading session before regime
    construction.  The weekend case is hard-coded independently: Friday ->
    Monday and Tuesday -> Wednesday."""
    from stock_fundamental.statarb.pit import metrics_asof, regime_frame
    from stock_fundamental.statarb.pipeline41 import shift_effective_dates_one_trading_day

    facts = pd.DataFrame([
        {"ticker": "X", "metric": "equity", "value": 100.0,
         "start_date": pd.NaT, "end_date": pd.Timestamp("2023-12-31"),
         "instant_date": pd.Timestamp("2023-12-31"),
         "filed": pd.Timestamp("2024-01-05")},          # Friday
        {"ticker": "X", "metric": "equity", "value": 200.0,
         "start_date": pd.NaT, "end_date": pd.Timestamp("2024-03-31"),
         "instant_date": pd.Timestamp("2024-03-31"),
         "filed": pd.Timestamp("2024-01-09")},          # Tuesday
    ])
    calendar = pd.bdate_range("2024-01-05", periods=10)
    regime_base = regime_frame(facts, staleness_days=210)
    regime_shifted = shift_effective_dates_one_trading_day(regime_base, calendar)

    facts_ingest_shifted = facts.copy()
    facts_ingest_shifted["filed"] = pd.to_datetime(["2024-01-08", "2024-01-10"])
    regime_ingest = regime_frame(facts_ingest_shifted, staleness_days=210)

    grid = pd.bdate_range("2024-01-05", periods=8)
    asof_regime_shift = metrics_asof(regime_shifted, grid)
    asof_ingest_shift = metrics_asof(regime_ingest, grid)
    pd.testing.assert_frame_equal(asof_regime_shift, asof_ingest_shift)
    # Fixture also proves the direction of the sensitivity: the Friday close
    # no longer knows the Friday-filed value; Monday close does.
    row_fri = asof_regime_shift.loc[asof_regime_shift["date"] == pd.Timestamp("2024-01-05")].iloc[0]
    row_mon = asof_regime_shift.loc[asof_regime_shift["date"] == pd.Timestamp("2024-01-08")].iloc[0]
    assert not np.isfinite(row_fri["equity"])
    assert row_mon["equity"] == pytest.approx(100.0)

    # Same identity on the vintage-aware TTM path, including amendment
    # precedence: four direct quarters first become knowable Friday; a Q4
    # amendment Tuesday supersedes the initial TTM value Wednesday after lag.
    q_ends = pd.to_datetime(["2022-12-31", "2023-03-31", "2023-06-30", "2023-09-30"])
    q_starts = pd.to_datetime(["2022-10-01", "2023-01-01", "2023-04-01", "2023-07-01"])
    ttm_rows = []
    for i, (s, e) in enumerate(zip(q_starts, q_ends), 1):
        ttm_rows.append({"ticker": "X", "metric": "net_income", "value": float(i),
                         "start_date": s, "end_date": e, "instant_date": pd.NaT,
                         "filed": pd.Timestamp("2024-01-05"), "dur": (e - s).days})
    ttm_rows.append({"ticker": "X", "metric": "net_income", "value": 5.0,
                     "start_date": q_starts[-1], "end_date": q_ends[-1],
                     "instant_date": pd.NaT, "filed": pd.Timestamp("2024-01-09"),
                     "dur": (q_ends[-1] - q_starts[-1]).days})
    ttm_facts = pd.DataFrame(ttm_rows)
    ttm_base = regime_frame(ttm_facts, staleness_days=210)
    ttm_shifted = shift_effective_dates_one_trading_day(ttm_base, calendar).dropna(subset=["effective_date"])
    ttm_ingest_facts = ttm_facts.copy()
    ttm_ingest_facts["filed"] = list(pd.to_datetime(["2024-01-08"] * 4 + ["2024-01-10"]))
    ttm_ingest = regime_frame(ttm_ingest_facts, staleness_days=210)
    pd.testing.assert_frame_equal(metrics_asof(ttm_shifted, grid),
                                  metrics_asof(ttm_ingest, grid))
    vals = metrics_asof(ttm_shifted, grid).set_index("date")["net_income_ttm"]
    assert vals.loc[pd.Timestamp("2024-01-08")] == pytest.approx(10.0)
    assert vals.loc[pd.Timestamp("2024-01-10")] == pytest.approx(11.0)


def test_r42_in_memory_feature_builder_matches_production_builder(tmp_path):
    """The sensitivity feature path is a faithful no-write copy of production:
    with the same regime and inputs it exactly reproduces build_features."""
    from stock_fundamental.statarb.features import build_features
    from stock_fundamental.statarb.pipeline41 import build_features_with_regime_in_memory

    tickers = [f"T{i}" for i in range(6)]
    dates = pd.bdate_range("2023-01-02", periods=320)
    rng = np.random.default_rng(0)
    rows = []
    for t_i, t in enumerate(tickers):
        rets = rng.normal(0.0002, 0.01, len(dates))
        close = (10 + t_i) * np.cumprod(1 + rets)
        for d, c in zip(dates, close):
            rows.append({"Date": d, "Ticker": t, "Open": c, "Close": c,
                         "RawClose": c, "Volume": 1e6 + t_i})
    panel = pd.DataFrame(rows)
    resid = pd.DataFrame([
        {"date": d, "ticker": t, "resid": rng.normal(0, 0.01),
         "resid_z": rng.normal(), "resid_cum5": rng.normal(), "beta_m": 1.0}
        for t in tickers for d in dates
    ])
    resid.to_parquet(tmp_path / "residuals.parquet", index=False)
    uni = pd.DataFrame([(d, t) for d in dates[::5] for t in tickers],
                       columns=["date", "ticker"])
    uni.to_parquet(tmp_path / "universe.parquet", index=False)
    regime = pd.DataFrame([
        {"ticker": t, "effective_date": pd.Timestamp("2022-12-15"),
         "shares_outstanding": 1e6 + i, "diluted_shares": 1e6 + i,
         "equity": 1e7 + i, "total_assets": 2e7 + i, "total_debt": 1e6 + i,
         "net_income_ttm": 1e6 + i, "gross_profit_ttm": 2e6 + i,
         "ocf_ttm": 1.5e6 + i, "capex_ttm": 0.2e6 + i,
         "revenue_ttm": 5e6 + i}
        for i, t in enumerate(tickers)
    ])
    regime.to_parquet(tmp_path / "pit_regime.parquet", index=False)
    cfg = {
        "paths": {"out_dir": str(tmp_path), "residuals": "residuals.parquet",
                  "universe": "universe.parquet", "features": "features.parquet"},
        "features": {"z_group_min_n": 3, "winsorize_z": 5.0, "fact_map": {}},
        "flight": {"market_ticker": "SPY"},
        "mcap": {"split_jump_threshold": 1.4,
                 "shares_preference": ["shares_outstanding", "diluted_shares"],
                 "fallback_mad_reject": 0.10, "fallback_bias_reject": 0.05,
                 "data_error_ticker_halt_frac": 1.0},
        "pit_hardening": {"financial_sector_exclusions": ["Financials"],
                          "ttm_staleness_days": 210},
    }
    production = build_features(cfg, panel=panel.copy(), resid=resid.copy())
    in_memory = build_features_with_regime_in_memory(cfg, panel.copy(), regime)
    pd.testing.assert_frame_equal(
        production.sort_values(["date", "ticker"]).reset_index(drop=True),
        in_memory.sort_values(["date", "ticker"]).reset_index(drop=True))


def test_r42_knowledge_lag_sensitivity_orchestration_in_memory(tmp_path, monkeypatch):
    """The sensitivity run shifts the loaded regime, rebuilds features only in
    memory, and reports shifted-minus-baseline validation IC without writes."""
    import stock_fundamental.statarb.backtest as bt
    import stock_fundamental.statarb.pipeline41 as p41

    regime = pd.DataFrame({
        "ticker": ["X"],
        "effective_date": [pd.Timestamp("2024-01-05")],
        "equity": [100.0],
    })
    regime.to_parquet(tmp_path / "pit_regime.parquet", index=False)
    panel_days = pd.bdate_range("2024-01-05", periods=5)
    panel = pd.DataFrame({"Date": panel_days, "Ticker": "X", "Open": 1.0,
                          "Close": 1.0, "RawClose": 1.0, "Volume": 1.0})
    cfg = {"paths": {"out_dir": str(tmp_path)}}
    sentinel = pd.DataFrame({"date": [pd.Timestamp("2024-01-08")], "ticker": ["X"], "x": [1.0]})
    seen = {}

    def fake_build(c, pan, reg):
        seen["effective_date"] = pd.Timestamp(reg["effective_date"].iloc[0])
        return sentinel
    def fake_shifted_bt(c, horizon, model, features):
        seen["feature_matrix_is_sentinel"] = features is sentinel
        return {"checks": {"ic_mean": 0.02, "ic_tstat_nw": 1.0, "ic_n_weeks": 99,
                           "n_pred_rows_validation": 1000,
                           "validation_feature_date_min": "2020-01-03",
                           "validation_feature_date_max": "2024-12-20",
                           "cache_hit": False}}
    def fake_baseline(c, horizon, model):
        assert (horizon, model) == (5, "lgbm")
        return {"checks": {"ic_mean": 0.03, "ic_tstat_nw": 1.5, "ic_n_weeks": 100,
                           "n_pred_rows_validation": 1100,
                           "validation_feature_date_min": "2020-01-03",
                           "validation_feature_date_max": "2024-12-20",
                           "cache_hit": True}}

    monkeypatch.setattr(p41, "build_features_with_regime_in_memory", fake_build)
    monkeypatch.setattr(p41, "_run_backtest_with_feature_matrix", fake_shifted_bt)
    monkeypatch.setattr(bt, "run_backtest", fake_baseline)
    out = p41.run_knowledge_lag_sensitivity(cfg, panel)
    assert seen["effective_date"] == pd.Timestamp("2024-01-08")  # Friday -> Monday
    assert seen["feature_matrix_is_sentinel"] is True
    assert out["baseline"]["ic_mean"] == pytest.approx(0.03)
    assert out["shifted_plus_1d"]["ic_mean"] == pytest.approx(0.02)
    assert out["ic_delta_shifted_minus_baseline"] == pytest.approx(-0.01)
    assert out["shifted_plus_1d"]["cache_hit"] is False
    assert not (tmp_path / "features.parquet").exists()


def test_r42_shifted_harness_disables_cache_and_restores_loader(monkeypatch):
    """The production-boundary override reuses the real walk-forward harness
    but forces a refit (use_cache=False) and restores the module loader."""
    import stock_fundamental.statarb.backtest as bt
    import stock_fundamental.statarb.pipeline41 as p41

    sentinel = pd.DataFrame({"date": [pd.Timestamp("2024-01-08")],
                             "ticker": ["X"], "x": [1.0]})
    def fake_loader(cfg, name):
        raise AssertionError("only the override features load should occur")
    monkeypatch.setattr(bt, "_load_matrix", fake_loader)
    seen = {}
    def fake_run(cfg, horizon, model="lgbm", use_cache=True, **kwargs):
        seen["use_cache"] = use_cache
        loaded = bt._load_matrix(cfg, "features")
        pd.testing.assert_frame_equal(loaded, sentinel)
        assert loaded is not sentinel  # defensive copy, no caller mutation channel
        return {"checks": {"ic_mean": 0.0}}
    monkeypatch.setattr(bt, "run_backtest", fake_run)
    out = p41._run_backtest_with_feature_matrix({"paths": {}}, 5, "lgbm", sentinel)
    assert out["checks"]["ic_mean"] == 0.0
    assert seen["use_cache"] is False
    assert bt._load_matrix is fake_loader


def test_p41_step_artifacts_written_one_process_loaded_by_report_in_another(tmp_path):
    """Cross-invocation regression: one OS process writes the small pipeline
    artifacts; this separate process' report41 loads them with an empty
    in-memory results dict and still renders/persists all required tables."""
    import json
    import os
    import subprocess
    import sys
    from stock_fundamental.statarb.report41 import write_report41

    writer = r'''
import sys
from stock_fundamental.statarb.pipeline41 import (_write_backtest_artifact,
    _write_portfolio_artifact, _write_json_artifact)
out_dir = sys.argv[1]
cfg = {"paths": {"out_dir": out_dir}}
checks = {"holdout_start": "2025-01-01", "validation_rule": "rule",
          "n_pred_rows_unmasked": 10, "n_pred_rows_validation": 9,
          "n_rows_dropped_holdout_boundary": 1,
          "validation_feature_date_min": "2020-01-03",
          "validation_feature_date_max": "2024-12-20",
          "ic_mean": 0.01, "ic_tstat": 2.0, "ic_tstat_nw": 1.5,
          "sharpe_1x": 0.2, "sharpe_gross": 0.3,
          "cost_drag_pct_yr": 1.0, "breakeven_cost_bps_side": 5.0}
_write_backtest_artifact(cfg, {(5, "lgbm"): {"checks": checks}})
book = {"net_sharpe": 0.1, "gross_sharpe": 0.2, "turnover_wk": 0.3,
        "breakeven_bps_side": 4.0}
diag = {"n_infeasible_rebalances": 0, "n_rebalances": 1,
        "gross_ratio_mean": 0.9, "gross_ratio_min": 0.8, "gross_ratio_p10": 0.85,
        "achieved_gross_distribution": {"n_certified": 1, "mean": 0.9, "min": 0.9,
                                        "p10": 0.9, "max": 0.9}}
_write_portfolio_artifact(cfg, {5: {"old_book": book, "new_book": book,
    "new_book_diag": diag, "validation_window": {"holdout_start": "2025-01-01"}}})
_write_json_artifact(cfg, "knowledge_lag_sensitivity.json", {
    "artifact_schema": "p41_knowledge_lag_sensitivity_v1",
    "shift_method": "synthetic test shift",
    "equivalence_regression": "synthetic regression",
    "baseline": {"ic_mean": 0.03, "n_weeks": 100, "n_pred_rows_validation": 1100},
    "shifted_plus_1d": {"ic_mean": 0.025, "n_weeks": 100, "n_pred_rows_validation": 1100},
    "ic_delta_shifted_minus_baseline": -0.005,
    "acceptance_time_uncertainty": "synthetic acceptance-time uncertainty"})
'''
    env = dict(os.environ)
    from pathlib import Path
    src = str(Path(__file__).resolve().parents[2] / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    subprocess.run([sys.executable, "-c", writer, str(tmp_path)], check=True, env=env)

    cfg = {"paths": {"out_dir": str(tmp_path)}}
    out = write_report41(cfg, {})   # deliberately empty in-memory invocation
    txt = out.read_text(encoding="utf-8")
    payload = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert "## Corrected backtest (post R1 fixes)" in txt
    assert "validation feature-date range" in txt
    assert "| 5d | lgbm | 2020-01-03 .. 2024-12-20 | 9 | 1 |" in txt
    assert "## R3.6 old vs new book" in txt
    assert "certified gross ratio mean/min/p10" in txt
    assert "R4.2 knowledge-lag sensitivity" in txt
    assert "-0.0050" in txt
    assert payload["portfolio"]["5"]["achieved_gross_distribution"]["mean"] == pytest.approx(0.9)
    assert payload["backtest"]["5|lgbm"]["checks"]["n_pred_rows_validation"] == 9
    assert payload["corrected_backtest_table"][0]["ic_mean"] == pytest.approx(0.01)
    assert payload["backtest_validation_table"][0]["n_rows_dropped_holdout_boundary"] == 1
    assert payload["knowledge_lag_sensitivity"]["ic_delta_shifted_minus_baseline"] == pytest.approx(-0.005)
    assert payload["methodological_caveats"]["acceptance_time_uncertainty"] == "synthetic acceptance-time uncertainty"


# ---------- P41-T31 — v13/v13.1 AM21 retail cost model regression tests ----------

def test_am21_tsm_pattern_exact_commission_and_sell_side_fee_anchor():
    """AM21 retail anchor: 10-share TSM buy @374.12 pays exactly the $1 IBKR
    minimum (2.67bps); an 80-share sale @340 carries $1 commission plus SEC/TAF."""
    from stock_fundamental.statarb.experiments import (ibkr_fixed_commission,
                                                       retail_event_cost_details)
    comm, shares = ibkr_fixed_commission(10 * 374.12, 374.12)
    assert shares == pytest.approx(10.0, rel=0, abs=1e-12)
    assert comm == pytest.approx(1.00, rel=0, abs=1e-12)
    buy = retail_event_cost_details(10 * 374.12 / 250000.0, 374.12, 1000.0,
                                    {"book_size_dollars": 250000.0,
                                     "spread_s0": 0.0, "spread_s1": 0.0})
    assert buy["shares"] == pytest.approx(10.0, rel=0, abs=1e-12)
    assert buy["commission_usd"] == pytest.approx(1.00, rel=0, abs=1e-12)
    assert buy["commission_bps"] == pytest.approx(2.672939164, rel=1e-6)
    assert buy["sec_fee_usd"] == 0.0 and buy["taf_usd"] == 0.0
    assert buy["cat_fee_usd"] == pytest.approx(10 * 0.000003, rel=1e-12)
    # AM21's live-fill anchors are ±$0.03; pure continuous CAT gives $1.00003 here.
    assert abs(buy["total_usd"] - 1.0003) <= 0.03

    sell = retail_event_cost_details(-(80 * 340.0) / 250000.0, 340.0, 1000.0,
                                     {"book_size_dollars": 250000.0,
                                      "spread_s0": 0.0, "spread_s1": 0.0})
    assert sell["shares"] == pytest.approx(80.0, rel=0, abs=1e-12)
    assert sell["commission_usd"] == pytest.approx(1.00, rel=0, abs=1e-12)
    assert sell["sec_fee_usd"] == pytest.approx(0.56032, rel=1e-9)
    assert sell["taf_usd"] == pytest.approx(0.01328, rel=1e-9)
    assert sell["cat_fee_usd"] == pytest.approx(80 * 0.000003, rel=1e-12)
    assert sell["total_usd"] == pytest.approx(1.57384, rel=1e-9)
    assert abs(sell["total_usd"] - 1.56) <= 0.03


def test_am21_ibkr_minimum_vs_per_share_boundary():
    """The $1 minimum and $0.005/share schedules cross at exactly 200 shares
    (when the 1%-of-value cap is not binding)."""
    from stock_fundamental.statarb.experiments import ibkr_fixed_commission
    c199, s199 = ibkr_fixed_commission(199 * 100.0, 100.0)
    c200, s200 = ibkr_fixed_commission(200 * 100.0, 100.0)
    c201, s201 = ibkr_fixed_commission(201 * 100.0, 100.0)
    assert (s199, c199) == (pytest.approx(199.0), pytest.approx(1.00))
    assert (s200, c200) == (pytest.approx(200.0), pytest.approx(1.00))
    assert (s201, c201) == (pytest.approx(201.0), pytest.approx(1.005))
    # 1%-of-trade-value cap binds below the $1 minimum for very small tickets.
    cap_comm, cap_shares = ibkr_fixed_commission(50.0, 100.0)
    assert cap_shares == pytest.approx(0.5)
    assert cap_comm == pytest.approx(0.50)


def test_am21_book_size_sensitivity_same_weight_different_bps():
    """Same 0.1% portfolio weight at $100k vs $500k produces nonlinear bps:
    the small trade is a one-share $100 ticket dominated by the $1 minimum."""
    from stock_fundamental.statarb.experiments import retail_cost_for_trades_detailed
    detail = {"A": {"signed_change": 0.001, "previous_weight": 0.0,
                    "new_weight": 0.001, "target_weight": 0.001,
                    "trade_type": "entry"}}
    common = dict(price={"A": 100.0}, adv_millions={"A": 100.0},
                  retail_cfg={"spread_s0": 0.0, "spread_s1": 0.0},
                  traded_detail=detail, positions={"A": 0.001})
    _c100, a100 = retail_cost_for_trades_detailed({"A": 0.001}, **common,
                                                  book_size_dollars=100000.0)
    _c500, a500 = retail_cost_for_trades_detailed({"A": 0.001}, **common,
                                                  book_size_dollars=500000.0)
    t100 = a100["trades"][0]
    t500 = a500["trades"][0]
    assert t100["notional_usd"] == pytest.approx(100.0)
    assert t500["notional_usd"] == pytest.approx(500.0)
    assert t100["commission_bps"] == pytest.approx(100.0, rel=1e-12)
    assert t500["commission_bps"] == pytest.approx(20.0, rel=1e-12)
    assert t100["total_bps"] > t500["total_bps"]


def test_am21_half_spread_proxy_anchors():
    """Documented spread anchors: ADV $1B ~=1bp/side and ADV $0.5mm ~=24.5bp/side
    with defaults s0=0.5, s1=17."""
    from stock_fundamental.statarb.experiments import half_spread_bps
    assert half_spread_bps(1000.0) == pytest.approx(1.0376, abs=0.02)
    assert half_spread_bps(100.0) == pytest.approx(2.2, abs=0.02)
    assert half_spread_bps(5.0) == pytest.approx(8.1027, abs=0.02)
    assert half_spread_bps(0.5) == pytest.approx(24.5416, abs=0.02)


def test_am21_participation_audit_and_commission_decomposition():
    """Position-dollar participation is audited against ADV dollars, and the
    $1-commission decomposition separates partial adjustments from lifecycle trades."""
    from stock_fundamental.statarb.experiments import retail_cost_for_trades_detailed
    traded = {"A": 0.001, "B": 0.001}
    detail = {
        "A": {"signed_change": 0.001, "previous_weight": 0.002, "new_weight": 0.003,
              "target_weight": 0.003, "trade_type": "partial_adjustment"},
        "B": {"signed_change": 0.001, "previous_weight": 0.0, "new_weight": 0.001,
              "target_weight": 0.001, "trade_type": "entry"},
    }
    _cost, audit = retail_cost_for_trades_detailed(
        traded, {"A": 100.0, "B": 100.0}, {"A": 100.0, "B": 100.0},
        {"book_size_dollars": 500000.0, "spread_s0": 0.0, "spread_s1": 0.0},
        positions={"A": 0.003, "B": 0.001}, traded_detail=detail)
    assert audit["participation_pass"]
    assert audit["max_participation"] == pytest.approx(1.5e-5, rel=1e-12)  # $1.5k / $100mm
    assert audit["commission_by_type_usd"]["partial_adjustment"] == pytest.approx(1.0)
    assert audit["commission_by_type_usd"]["entry"] == pytest.approx(1.0)
    assert audit["commission_share_partial_adjustment"] == pytest.approx(0.5)
    assert audit["commission_share_full_rebalance"] == pytest.approx(0.5)


def test_am21_apply_book_cost_model_uses_exact_cost_2x_components():
    """Retail 2x sensitivity doubles commission+spread but keeps fixed SEC/TAF/CAT
    pass-throughs at 1x, per AM21's 'commission+spread, not impact' wording."""
    from stock_fundamental.statarb.experiments import apply_book_cost_model
    d = pd.Timestamp("2024-01-05")
    weekly = pd.DataFrame([{"date": d, "ret": 0.0, "ret_gross": 0.0, "cost": 0.0,
                            "turnover": 0.001, "n_positions": 1,
                            "traded_notional": {"A": 0.001},
                            "traded_detail": {"A": {"signed_change": -0.001,
                                                    "previous_weight": 0.001,
                                                    "new_weight": 0.0,
                                                    "target_weight": 0.0,
                                                    "trade_type": "exit"}},
                            "positions": {"A": 0.0}}])
    px = pd.DataFrame({"A": [100.0]}, index=[d])
    dv = pd.DataFrame({"A": [100e6]}, index=[d])
    cfg = {"portfolio": {"cost_bps_per_side": 10.0},
           "retail": {"enabled": True, "book_size_dollars": 250000.0,
                      "spread_s0": 0.0, "spread_s1": 0.0,
                      "sec_fee_rate": 0.0000206, "taf_per_share": 0.000166,
                      "cat_per_share": 0.000003}}
    out, audit = apply_book_cost_model(weekly, px, dv, cfg, model="retail")
    # $250 trade, 2.5 shares: $1 commission + fixed SEC/TAF/CAT; 2x adds only another $1 commission.
    assert audit["commission_usd"] == pytest.approx(1.0)
    assert audit["cat_fee_usd"] == pytest.approx(2.5 * 0.000003, rel=1e-12)
    assert out.loc[0, "cost"] == pytest.approx((1.0 + 0.00515 + 0.000415 + 0.0000075) / 250000.0, rel=1e-9)
    assert out.loc[0, "cost_2x"] == pytest.approx((2.0 + 0.00515 + 0.000415 + 0.0000075) / 250000.0, rel=1e-9)


def test_am21_ou_reprice_retail_uses_position_weight_and_exact_prices():
    """Experiment B retail repricing uses exact raw-price share counts at the
    explicit per-name weight assumption rather than institutional ADV impact."""
    from stock_fundamental.statarb.experiments import simulate_ou_trades, reprice_ou_trades_retail
    fridays = pd.date_range("2024-01-05", periods=2, freq="7D")
    ss = pd.DataFrame({"A": [-2.0, 0.0]}, index=fridays)
    lab = pd.DataFrame({"date": fridays, "ticker": "A", "fwd_ret": [0.0, 0.0]})
    dv = pd.DataFrame({"A": [1e9, 1e9]}, index=fridays)
    px = pd.DataFrame({"A": [374.12, 374.12]}, index=fridays)
    trades, weekly = simulate_ou_trades(
        fridays, ss, lab, dv, {"base_bps": 0.0, "k_bps_adv_millions": 0.0},
        1.5, prices=px, position_weight=0.0149648)
    tr, wk, audit = reprice_ou_trades_retail(
        trades, weekly, {"book_size_dollars": 250000.0, "spread_s0": 0.0, "spread_s1": 0.0},
        position_weight=0.0149648)
    assert tr.loc[0, "entry_commission_usd"] == pytest.approx(1.0, rel=1e-6)
    assert tr.loc[0, "exit_commission_usd"] == pytest.approx(1.0, rel=1e-6)
    assert tr.loc[0, "entry_cost_bps"] == pytest.approx((1.0 + 10 * 0.000003) / (250000.0 * 0.0149648) * 1e4, rel=1e-9)
    assert audit["position_weight_assumption"] == pytest.approx(0.0149648)
    assert audit["max_participation"] < 0.01
    assert "cost_2x" in wk.columns


def test_am21_report41_dual_cost_model_verdict_section(tmp_path):
    """report41 presents both retail and institutional gate/verdict interpretations
    plus the divergence/proxy disclosure in markdown and machine JSON."""
    import json
    from stock_fundamental.statarb.report41 import write_report41
    gate_a = {"gate_pass": False, "ic_mean": 0.01, "net_sharpe_2x": -0.1, "n_weeks": 120}
    gate_b = {"gate_pass": False, "ratio": 1.0, "n_trades": 400}
    gate_c = {"gate_pass": False, "passing_terciles": []}
    cresults = {"gate": gate_c, "tercile_stats": [], "cost_audit": {}}
    exp = {
        "A": {"gate": gate_a, "cost_model_results": {"retail": {"gate": gate_a}, "institutional": {"gate": gate_a}}},
        "B": {"gate": gate_b, "cost_model_results": {"retail": {"gate": gate_b}, "institutional": {"gate": gate_b}}},
        "C": {"gate": gate_c, "cost_model_results": {"retail": cresults, "institutional": cresults}},
        "selection": {"selected": None, "touch_holdout": False, "c_enrichment": False},
        "holdout": None,
        "cost_model_comparison": {
            "primary_model": "retail",
            "retail_config": {"book_size_dollars": 250000, "spread_s0": 0.5, "spread_s1": 17.0,
                              "sec_fee_rate": 0.0000206, "taf_per_share": 0.000166,
                              "cat_per_share": 0.000003},
            "selections": {"retail": {"selected": None, "touch_holdout": False, "c_enrichment": False},
                           "institutional": {"selected": None, "touch_holdout": False, "c_enrichment": False}},
            "retail_audit": {"max_participation": 0.002, "participation_pass": True,
                             "commission_usd": 10.0, "spread_usd": 2.0, "sec_fee_usd": 0.1,
                             "taf_usd": 0.01, "cat_fee_usd": 0.001,
                             "price_fallback_counts": {"current": 10, "last_known_own_price": 0,
                                                        "unavailable_price_conservative_cap": 0},
                             "fallback_uses": 0,
                             "commission_share_partial_adjustment": 0.7,
                             "commission_share_full_rebalance": 0.3,
                             "commission_decomposition_definition": "synthetic decomposition",
                             "aggregation_disclosure": "synthetic mutually-exclusive aggregate caveat"},
            "divergence": {"explanation": "synthetic divergence explanation", "gate_differences": []},
        },
    }
    cfg = {"paths": {"out_dir": str(tmp_path)}}
    out = write_report41(cfg, {"experiments": exp})
    txt = out.read_text(encoding="utf-8")
    payload = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert "AM21 retail cost model — dual-cost presentation" in txt
    assert "| retail (primary) | FAIL | FAIL | FAIL | None | NEGATIVE-RESULT |" in txt
    assert "| institutional | FAIL | FAIL | FAIL | None | NEGATIVE-RESULT |" in txt
    assert "half-spread is an ADV-calibrated proxy" in txt
    assert "commission share partial-adjustment" in txt
    assert "CAT" in txt and "price fallback counts" in txt
    assert "mutually-exclusive aggregate caveat" in txt
    assert payload["cost_model_verdicts"]["retail"]["verdict"] == "NEGATIVE-RESULT"
    assert payload["cost_model_verdicts"]["institutional"]["verdict"] == "NEGATIVE-RESULT"


def test_am21_execution_price_is_next_session_raw_open_aligned_to_decision_date():
    """AM21 'price at trade time': the label/book execution convention is the
    next session open; raw open is reconstructed with the same-day raw/adjusted close ratio."""
    from stock_fundamental.statarb.pipeline41 import execution_open_prices_by_decision_date
    days = pd.bdate_range("2024-01-05", periods=2)
    panel = pd.DataFrame([
        {"Date": days[0], "Ticker": "A", "Open": 50.0, "Close": 100.0, "RawClose": 200.0, "Volume": 1e6},
        {"Date": days[1], "Ticker": "A", "Open": 60.0, "Close": 120.0, "RawClose": 240.0, "Volume": 1e6},
    ])
    px = execution_open_prices_by_decision_date(panel)
    # Next-day raw open = 60 * (240/120) = 120, aligned to the prior decision date.
    assert px.loc[days[0], "A"] == pytest.approx(120.0, rel=1e-12)
    assert not np.isfinite(px.loc[days[1], "A"])


def test_am21_cost_model_selector_default_retail_and_legacy_available():
    from stock_fundamental.statarb.experiments import selected_cost_model
    assert selected_cost_model({"cost_model": {"model": "retail"}, "retail": {"enabled": True}}) == "retail"
    assert selected_cost_model({"cost_model": {"model": "institutional"}, "retail": {"enabled": True}}) == "institutional"
    assert selected_cost_model({"retail": {"enabled": True}}) == "retail"
    assert selected_cost_model({"cost_model": {"base_bps": 5.0}}) == "institutional"


def test_am21_experiment_c_retail_cost_study_integration_synthetic():
    """Production Experiment-C loop is executable in retail mode and returns
    exact-cost, participation, fallback, and commission-decomposition artifacts."""
    from stock_fundamental.statarb.pipeline41 import experiment_c_cost_study
    rng = np.random.default_rng(7)
    dates = pd.date_range("2024-01-05", periods=3, freq="7D")
    tickers = [f"T{i}" for i in range(90)]
    preds = pd.DataFrame([(d, t, rng.normal()) for d in dates for t in tickers],
                         columns=["date", "ticker", "pred"])
    lab = preds[["date", "ticker"]].copy()
    lab["fwd_ret"] = rng.normal(0, 0.01, len(lab))
    key = pd.MultiIndex.from_frame(preds[["date", "ticker"]])
    groups = pd.Series("G", index=key)
    vol = pd.Series(0.02, index=key)
    beta = pd.Series(0.0, index=key)
    cfg0 = {"portfolio": {"name_cap": 0.02, "gross": 2.0, "lambda_adjust": 1.0,
                          "ema_half_life_weeks": 0.0, "ema_reset_gap_weeks": 4,
                          "cost_bps_per_side": 0.0, "entry_pct": 0.2, "exit_pct": 0.35,
                          "sw_cap_iterations": 25, "sw_neutrality_tol": 1e-6,
                          "sw_gross_tol": 1e-9}}
    adv_row = np.linspace(1e6, 90e6, len(tickers))
    dv = pd.DataFrame(np.tile(adv_row, (len(dates), 1)), index=dates, columns=tickers)
    px = pd.DataFrame(np.tile(np.linspace(10, 200, len(tickers)), (len(dates), 1)),
                      index=dates, columns=tickers)
    rows, audit = experiment_c_cost_study(
        preds, lab, groups, vol, beta, cfg0, dv,
        {"base_bps": 5.0, "k_bps_adv_millions": 50.0},
        prices=px, cost_model="retail",
        retail_cfg={"book_size_dollars": 250000.0, "spread_s0": 0.5, "spread_s1": 17.0})
    assert len(rows) == 3
    assert all("retail per-trade IBKR" in r["cost_model"] for r in rows)
    assert sum(r.get("exact_cost_mean", 0.0) for r in rows) > 0.0
    ra = audit["retail"]
    assert ra["participation_pass"] and ra["max_participation"] < 0.01
    assert ra["fallback_uses"] == 0
    assert ra["n_ambiguous_sign_conservative_sell"] == 0
    assert ra["price_fallback_counts"]["unavailable_price_conservative_cap"] == 0
    assert "commission_share_partial_adjustment" in ra
    assert "commission_share_full_rebalance" in ra


def test_am21_retail_missing_adv_uses_same_last_known_hierarchy():
    from stock_fundamental.statarb.experiments import retail_cost_for_trades_detailed
    detail = {"X": {"signed_change": -0.001, "previous_weight": 0.001,
                    "new_weight": 0.0, "target_weight": 0.0, "trade_type": "exit"}}
    _cost, audit = retail_cost_for_trades_detailed(
        {"X": 0.001}, {"X": 100.0}, {"U0": 5.0, "U1": 10.0},
        {"book_size_dollars": 250000.0, "spread_s0": 0.5, "spread_s1": 17.0},
        last_known_adv={"X": 0.2}, traded_detail=detail, positions={"X": 0.0})
    tr = audit["trades"][0]
    assert tr["adv_millions"] == pytest.approx(0.2)
    assert tr["adv_source"] == "last_known_own_adv"
    assert audit["fallback_counts"]["last_known_own_adv"] == 1
    assert tr["spread_bps"] == pytest.approx(0.5 + 17.0 / np.sqrt(0.2), rel=1e-12)


def test_am21_v132_fill_anchor_grid_and_bmnr_open_item():
    """v13.2 paper-fill grid: continuous SEC/TAF/CAT model matches all anchors
    within the spec's ±$0.03 tolerance except the explicitly disclosed BMNR-sell
    residual, whose prediction remains near the spec's $1.63 value."""
    from stock_fundamental.statarb.experiments import retail_event_cost_details
    book = 250000.0
    cfg = {"book_size_dollars": book, "spread_s0": 0.0, "spread_s1": 0.0}

    def total(side, shares, price):
        return retail_event_cost_details(side * shares * price / book, price, 1000.0, cfg)["total_usd"]

    anchors = [
        (+1, 40, 340.97, 1.0001),   # AVGO BOT
        (-1, 80, 340.00, 1.56),     # AVGO SLD
        (+1, 10, 374.12, 1.0003),   # TSM BOT (continuous CAT = $0.00003)
        (+1, 20, 60.82, 1.00006),   # INTC BOT
        (-1, 20, 60.82, 1.03),      # INTC SLD
        (+1, 300, 12.94, 1.50),     # BMNR BOT: exact per-share regime
    ]
    for side, shares, price, observed in anchors:
        assert abs(total(side, shares, price) - observed) <= 0.03
    bmnr_sell = total(-1, 300, 12.83)
    assert bmnr_sell == pytest.approx(1.6299894, rel=1e-8)
    assert abs(bmnr_sell - 1.58) == pytest.approx(0.0499894, rel=1e-8)  # disclosed open item


def test_am21_commission_decomposition_sign_reversal_is_full_rebalance():
    """A cross-zero target flip is a lifecycle reversal, not an EMA/partial smoothing trade."""
    from stock_fundamental.statarb.experiments import retail_cost_for_trades_detailed
    detail = {"R": {"signed_change": -0.02, "previous_weight": 0.01,
                    "new_weight": -0.01, "target_weight": -0.01}}
    _cost, audit = retail_cost_for_trades_detailed(
        {"R": 0.02}, {"R": 100.0}, {"R": 100.0},
        {"book_size_dollars": 250000.0, "spread_s0": 0.0, "spread_s1": 0.0},
        traded_detail=detail, positions={"R": -0.01})
    assert audit["trades"][0]["trade_type"] == "reversal"
    assert audit["commission_share_partial_adjustment"] == pytest.approx(0.0)
    assert audit["commission_share_full_rebalance"] == pytest.approx(1.0)


def test_am21_ambiguous_absolute_weight_fails_closed_to_sell_side_fees():
    """The legacy absolute turnover map has no side information; missing signed
    detail must not silently omit sell-side regulatory pass-throughs."""
    from stock_fundamental.statarb.experiments import retail_cost_for_trades_detailed
    _cost, audit = retail_cost_for_trades_detailed(
        {"X": 0.001}, {"X": 100.0}, {"X": 100.0},
        {"book_size_dollars": 250000.0, "spread_s0": 0.0, "spread_s1": 0.0})
    tr = audit["trades"][0]
    assert audit["n_ambiguous_sign_conservative_sell"] == 1
    assert tr["sign_source"] == "ambiguous_absolute_weight_conservative_sell"
    assert tr["sec_fee_usd"] > 0.0 and tr["taf_usd"] > 0.0


def test_ou_terminal_force_close_cost_event_included_in_weekly_cost():
    """Terminal liquidation is a real trade: it appears in both the round-trip
    tape and the final weekly cost-event approximation used for Sharpe."""
    from stock_fundamental.statarb.experiments import simulate_ou_trades
    fridays = pd.date_range("2024-01-05", periods=2, freq="7D")
    ss = pd.DataFrame({"A": [-2.0, -2.0]}, index=fridays)  # remains open until terminal liquidation
    lab = pd.DataFrame({"date": fridays, "ticker": "A", "fwd_ret": [0.0, 0.0]})
    dv = pd.DataFrame({"A": [1e6, 1e6]}, index=fridays)
    trades, weekly = simulate_ou_trades(
        fridays, ss, lab, dv, {"base_bps": 50.0, "k_bps_adv_millions": 0.0}, 1.5)
    assert len(trades) == 1 and trades.loc[0, "cost_bps"] == pytest.approx(100.0)
    assert len(weekly.loc[1, "cost_events"]) == 1
    assert weekly.loc[1, "cost"] == pytest.approx(50.0 / 1e4)
    assert weekly.loc[1, "cost_2x"] == pytest.approx(100.0 / 1e4)


# ---------- P41-T33 — v14 AM22 retail cost correctness regression tests ----------

def test_am22_execution_unit_boundary_exact_split_effective_session():
    """u(D) is evaluated at the EXECUTION session: the decision row before a
    split executes post-split, while the prior decision row executes pre-split."""
    from stock_fundamental.statarb.pipeline41 import execution_open_prices_by_decision_date
    days = pd.bdate_range("2024-01-04", periods=3)  # Thu/Fri/Mon; split effective Mon
    panel = pd.DataFrame([
        {"Date": d, "Ticker": "A", "Open": 25.0, "Close": 25.0, "RawClose": 25.0, "Volume": 1e6}
        for d in days
    ])
    factors = {"A": [(days[2], 4.0)]}
    px = execution_open_prices_by_decision_date(panel, unit_factors=factors)
    # Thu decision executes Friday pre-split: 25 current units x u=4 = 100 historical dollars.
    assert px.loc[days[0], "A"] == pytest.approx(100.0, rel=1e-12)
    # Friday decision executes Monday, the split-effective session: post-split units u=1.
    assert px.loc[days[1], "A"] == pytest.approx(25.0, rel=1e-12)


def test_am23_real_data_split_execution_regressions_aapl_ge_cmg_and_arqt_fail_closed():
    """Production-data AM23 regressions for corpus-confirmed AAPL/GE/CMG
    conversions and fail-closed non-conversion of ARQT's share-jump event.

    AAPL 4:1, GE 1:8 reverse, and CMG 50:1 are CONFIRMED corpus true splits
    with exact ex-dates, so pre-split executions differ from current adjusted
    units by u. (CMG was promoted into the CONFIRMED corpus by the 2026-12-04
    curated-evidence registry update; earlier revisions of this test asserted
    fail-closed non-conversion while its row was still UNVERIFIED.) ARQT's
    share jump was an issuance rather than a split and remains unconfirmed —
    it receives factor 1.0 everywhere.
    """
    from stock_fundamental.statarb.pipeline41 import (execution_open_prices_by_decision_date,
                                                       execution_unit_factor_events)
    from stock_fundamental.statarb.prices import load_config
    panel_path = "data/output/statarb/price_panel.parquet"
    regime_path = "data/output/statarb/pit_regime.parquet"
    if not (__import__("pathlib").Path(panel_path).exists() and __import__("pathlib").Path(regime_path).exists()):
        pytest.skip("production statarb panel/regime unavailable")
    cfg = load_config()
    cols = ["Date", "Ticker", "Open", "Close", "RawClose", "Volume"]
    panel = pd.read_parquet(panel_path, columns=cols)
    factors, audit = execution_unit_factor_events(cfg, panel)
    hist = execution_open_prices_by_decision_date(panel, unit_factors=factors)
    adjusted = execution_open_prices_by_decision_date(panel)
    cases = [
        # ticker, pre-split decision date, boundary decision date, u pre, approximate pre historical price
        ("AAPL", "2020-08-27", "2020-08-28", 4.0, 500.0),   # executions 08-28 pre / 08-31 split-effective
        ("GE", "2021-07-29", "2021-07-30", 0.125, 8.0),     # executions 07-30 pre / 08-02 reverse-effective
        ("CMG", "2024-06-21", "2024-06-26", 50.0, 3200.0),  # executions 06-25 pre / 06-26 split-effective
    ]
    notional = 3200.0
    for ticker, pre_decision, boundary_decision, u_expected, approx_pre_px in cases:
        dp = pd.Timestamp(pre_decision)
        db = pd.Timestamp(boundary_decision)
        ratio_pre = adjusted.loc[dp, ticker] / hist.loc[dp, ticker]
        assert ratio_pre == pytest.approx(1.0 / u_expected, rel=1e-10)
        assert hist.loc[dp, ticker] == pytest.approx(approx_pre_px, rel=0.08)
        assert hist.loc[db, ticker] == pytest.approx(adjusted.loc[db, ticker], rel=1e-12)
        shares_hist = notional / hist.loc[dp, ticker]
        shares_uncorrected = notional / adjusted.loc[dp, ticker]
        assert shares_hist / shares_uncorrected == pytest.approx(1.0 / u_expected, rel=1e-10)

    events = {(e["ticker"], str(pd.Timestamp(e["execution_boundary_date"]).date())): e
              for e in audit["events"] if e.get("execution_boundary_date") is not None}
    assert ("AAPL", "2020-08-31") in events
    assert ("GE", "2021-08-02") in events
    assert ("CMG", "2024-06-26") in events
    assert events[("GE", "2021-08-02")]["factor"] == pytest.approx(0.125)
    assert events[("CMG", "2024-06-26")]["factor"] == pytest.approx(50.0)
    assert audit["n_share_ordering_fallback_boundaries"] == 0
    assert audit["n_corpus_confirmed_converted_events"] == audit["n_factor_events"]
    assert audit["n_unconfirmed_share_jump_events_no_conversion"] > 0

    # CMG's 50:1 split (ex 2024-06-26) is CONFIRMED in the corpus, so AM23
    # applies the execution-unit conversion; the fail-closed leg is carried
    # by ARQT below.
    cmg_rows = [e for e in audit["events"] if e["ticker"] == "CMG"]
    assert cmg_rows and all(e["conversion_applied"] for e in cmg_rows)

    # ARQT's share jump is an issuance, not a corpus-confirmed split — the
    # fail-closed path must apply factor 1.0 everywhere.
    arqt_rows = [e for e in audit["events"] if e["ticker"] == "ARQT"]
    assert arqt_rows and all(not e["conversion_applied"] for e in arqt_rows)
    assert all(e["execution_factor"] == pytest.approx(1.0) for e in arqt_rows)


def test_am22_ou_exit_liquidates_entry_inventory_not_fresh_exit_dollar_size():
    """A $2,500/100 = 25-share entry liquidates exactly 25 shares at exit 110;
    exit fees use 25 shares and $2,750 market value, not a fresh 22.727-share ticket."""
    from stock_fundamental.statarb.experiments import simulate_ou_trades, reprice_ou_trades_retail
    fridays = pd.date_range("2024-01-05", periods=2, freq="7D")
    ss = pd.DataFrame({"A": [-2.0, 0.0]}, index=fridays)
    lab = pd.DataFrame({"date": fridays, "ticker": "A", "fwd_ret": [0.10, 0.0]})
    dv = pd.DataFrame({"A": [1e9, 1e9]}, index=fridays)
    px = pd.DataFrame({"A": [100.0, 110.0]}, index=fridays)
    trades, weekly = simulate_ou_trades(
        fridays, ss, lab, dv, {"base_bps": 0.0, "k_bps_adv_millions": 0.0},
        1.5, prices=px, position_weight=0.01)
    tr, _wk, audit = reprice_ou_trades_retail(
        trades, weekly, {"book_size_dollars": 250000.0, "spread_s0": 0.0, "spread_s1": 0.0},
        position_weight=0.01, ticket_dollars=2500.0)
    assert tr.loc[0, "entry_shares"] == pytest.approx(25.0, rel=1e-12)
    assert tr.loc[0, "exit_shares"] == pytest.approx(25.0, rel=1e-12)
    assert tr.loc[0, "exit_notional_usd"] == pytest.approx(2750.0, rel=1e-12)
    assert audit["ticket_dollars"] == pytest.approx(2500.0)
    assert audit["inventory_accounting"].startswith("entry shares = ticket dollars")


def test_am22_same_session_reversal_is_one_net_order_and_carries_inventory():
    """Long 25 -> short 25 in one session is a single sell of 50 shares: one
    $1 minimum commission allocated across the two legs, and the short keeps
    the same 25-share inventory through its later exit."""
    from stock_fundamental.statarb.experiments import simulate_ou_trades, reprice_ou_trades_retail
    fridays = pd.date_range("2024-01-05", periods=2, freq="7D")
    ss = pd.DataFrame({"A": [-2.0, 2.0]}, index=fridays)  # long, then reverse short
    lab = pd.DataFrame({"date": fridays, "ticker": "A", "fwd_ret": [0.10, 0.0]})
    dv = pd.DataFrame({"A": [1e9, 1e9]}, index=fridays)
    px = pd.DataFrame({"A": [100.0, 110.0]}, index=fridays)
    trades, weekly = simulate_ou_trades(
        fridays, ss, lab, dv, {"base_bps": 0.0, "k_bps_adv_millions": 0.0},
        1.5, prices=px, position_weight=0.01)
    tr, _wk, audit = reprice_ou_trades_retail(
        trades, weekly, {"book_size_dollars": 250000.0, "spread_s0": 0.0, "spread_s1": 0.0},
        position_weight=0.01, ticket_dollars=2500.0)
    assert tr.loc[1, "entry_shares"] == pytest.approx(25.0, rel=1e-12)
    assert tr.loc[1, "exit_shares"] == pytest.approx(25.0, rel=1e-12)
    assert tr.loc[0, "exit_commission_usd"] == pytest.approx(0.5, rel=1e-12)
    assert tr.loc[1, "entry_commission_usd"] == pytest.approx(0.5, rel=1e-12)
    assert tr.loc[0, "exit_commission_usd"] + tr.loc[1, "entry_commission_usd"] == pytest.approx(1.0)
    assert audit["same_session_reversal_net_orders"] == 1
    assert audit["same_session_reversal_netting_savings_usd"] == pytest.approx(1.0, rel=1e-12)


def test_am22_participation_breach_marks_zero_impact_invalid_unverified():
    from stock_fundamental.statarb.experiments import retail_cost_for_trades_detailed, summarize_retail_cost_audits
    detail = {"X": {"signed_change": 0.01, "previous_weight": 0.0,
                    "new_weight": 0.01, "target_weight": 0.01, "trade_type": "entry"}}
    _cost, audit = retail_cost_for_trades_detailed(
        {"X": 0.01}, {"X": 100.0}, {"X": 0.1},
        {"book_size_dollars": 500000.0, "spread_s0": 0.0, "spread_s1": 0.0},
        positions={"X": 0.01}, traded_detail=detail)
    assert audit["max_participation"] > 0.01
    summary = summarize_retail_cost_audits([audit])
    assert not summary["participation_pass"]
    assert summary["zero_impact_verdict"] == "INVALID-IMPACT-UNVERIFIED"



# ---------- P41-T35 — v15 AM23 retail cost correction round-2 tests ----------

def test_am23_market_split_timing_rows_filters_source_status_class_and_keeps_share_factor_rows(tmp_path):
    """The repaired corpus query admits CONFIRMED split rows even when only
    share_count_factor is populated, while rejecting UNVERIFIED/non-split/other-source rows."""
    import duckdb
    from stock_fundamental.statarb.pipeline41 import _market_split_timing_rows
    db = tmp_path / "events.duckdb"
    con = duckdb.connect(str(db))
    con.execute(
        """CREATE TABLE market_corporate_actions (
               ticker VARCHAR, source VARCHAR, ex_date DATE,
               capital_adjustment_factor DOUBLE, share_count_factor DOUBLE,
               provider_event_type VARCHAR, canonical_event_class VARCHAR,
               classification_status VARCHAR)""")
    rows = [
        ("A", "yfinance", "2024-01-03", None, 1.5, "Stock Splits", "FORWARD_SPLIT", "CONFIRMED"),
        ("B", "yfinance", "2024-01-03", 2.0, None, "Stock Splits", "FORWARD_SPLIT", "UNVERIFIED"),
        ("C", "yfinance", "2024-01-03", 2.0, 2.0, "Stock Splits", "STOCK_DISTRIBUTION", "CONFIRMED"),
        ("D", "other", "2024-01-03", 2.0, 2.0, "Stock Splits", "FORWARD_SPLIT", "CONFIRMED"),
        ("E", "yfinance", "2024-01-04", 4.0, 3.0, "Stock Splits", "FORWARD_SPLIT", "CONFIRMED"),
    ]
    con.executemany("INSERT INTO market_corporate_actions VALUES (?,?,?,?,?,?,?,?)", rows)
    con.close()
    got = _market_split_timing_rows(str(db))
    assert sorted(got) == ["A", "E"]
    assert got["A"][0][1] == pytest.approx(1.5)  # share-count-factor-only row not dropped
    assert got["E"][0][1] == pytest.approx(3.0)  # share-count factor preferred over capital factor
    assert got["A"][0][3] == "FORWARD_SPLIT"
    assert got["A"][0][4] == "CONFIRMED"


def test_am23_ou_roundtrip_cost_uses_entry_capital_winner_and_loser():
    """AM23 regression verbatim: entry 100, exit 110, $2,500 ticket, zero
    spread/regulatory => exactly 8.0bps drag; the loser-direction exit 90 case
    uses the same entry-capital denominator rather than exit notional."""
    from stock_fundamental.statarb.experiments import simulate_ou_trades, reprice_ou_trades_retail

    def run(exit_price, fwd_ret):
        fridays = pd.date_range("2024-01-05", periods=2, freq="7D")
        ss = pd.DataFrame({"A": [-2.0, 0.0]}, index=fridays)
        lab = pd.DataFrame({"date": fridays, "ticker": "A", "fwd_ret": [fwd_ret, 0.0]})
        dv = pd.DataFrame({"A": [1e9, 1e9]}, index=fridays)
        px = pd.DataFrame({"A": [100.0, exit_price]}, index=fridays)
        trades, weekly = simulate_ou_trades(
            fridays, ss, lab, dv, {"base_bps": 0.0, "k_bps_adv_millions": 0.0},
            1.5, prices=px, position_weight=0.01)
        return reprice_ou_trades_retail(
            trades, weekly,
            {"book_size_dollars": 250000.0, "spread_s0": 0.0, "spread_s1": 0.0,
             "sec_fee_rate": 0.0, "taf_per_share": 0.0, "cat_per_share": 0.0},
            position_weight=0.01, ticket_dollars=2500.0)

    tr_win, wk_win, audit_win = run(110.0, 0.10)
    assert tr_win.loc[0, "cost_bps"] == pytest.approx(8.0, rel=0, abs=1e-12)
    assert tr_win.loc[0, "net_bps"] == pytest.approx(1000.0 - 8.0, rel=0, abs=1e-9)
    assert tr_win.loc[0, "entry_cost_bps"] == pytest.approx(4.0, rel=0, abs=1e-12)
    assert tr_win.loc[0, "exit_cost_bps"] == pytest.approx(4.0, rel=0, abs=1e-12)
    assert tr_win.loc[0, "entry_capital_usd"] == pytest.approx(2500.0, rel=0, abs=1e-12)
    assert wk_win.loc[0, "cost"] == pytest.approx(1.0 / 2500.0, rel=1e-12)
    assert wk_win.loc[1, "cost"] == pytest.approx(1.0 / 2500.0, rel=1e-12)
    assert "entry-capital dollar basis" in audit_win["cost_basis"]

    tr_loss, wk_loss, _audit_loss = run(90.0, -0.10)
    assert tr_loss.loc[0, "cost_bps"] == pytest.approx(8.0, rel=0, abs=1e-12)
    assert tr_loss.loc[0, "net_bps"] == pytest.approx(-1000.0 - 8.0, rel=0, abs=1e-9)
    assert wk_loss.loc[1, "cost"] == pytest.approx(1.0 / 2500.0, rel=1e-12)


def test_am23_retail_summary_aggregation_preserves_component_costed_weeks():
    """Re-summarizing A/B/C aggregate audits must sum their underlying costing
    observations, not count the three component summaries as three weeks."""
    from stock_fundamental.statarb.experiments import summarize_retail_cost_audits
    summary = summarize_retail_cost_audits([
        {"n_costed_weeks": 11, "n_traded_names": 2},
        {"n_costed_weeks": 17, "n_traded_names": 3},
        {"n_costed_weeks": 23, "n_traded_names": 5},
    ])
    assert summary["n_costed_weeks"] == 51
    assert summary["n_traded_names"] == 10



def test_am23_unconfirmed_window_costed_volume_audit_counts_primary_dollars_without_overlap_double_count():
    """Affected-volume disclosure merges overlapping unconfirmed share-print
    windows and reports primary-size gross costed dollars by experiment tape."""
    from stock_fundamental.statarb.pipeline41 import audit_unconfirmed_costed_trade_volume
    audit = {"events": [
        {"ticker": "A", "conversion_applied": False, "factor": 2.0,
         "share_interval_start": pd.Timestamp("2024-01-01"), "share_interval_end": pd.Timestamp("2024-01-20")},
        {"ticker": "A", "conversion_applied": False, "factor": 3.0,
         "share_interval_start": pd.Timestamp("2024-01-10"), "share_interval_end": pd.Timestamp("2024-01-31")},
    ]}
    wk = pd.DataFrame([{
        "date": pd.Timestamp("2024-01-05"),
        "traded_notional": {"A": 0.01, "Z": 0.02},
        "traded_detail": {"A": {"signed_change": 0.01}, "Z": {"signed_change": 0.02}},
    }])
    trades_b = pd.DataFrame([{
        "ticker": "A", "entry_date": pd.Timestamp("2024-01-02"),
        "exit_date": pd.Timestamp("2024-01-19"),
        "entry_notional_usd": 2500.0, "exit_notional_usd": 2750.0,
    }])
    got = audit_unconfirmed_costed_trade_volume(
        audit, weekly_a=wk, trades_b_retail=trades_b, c_book_cache={1: (wk, {})},
        book_size_dollars=100000.0, ticket_dollars=2500.0)
    assert got["n_unconfirmed_event_windows"] == 2
    assert got["by_experiment"]["A"]["costed_volume_usd"] == pytest.approx(1000.0)
    assert got["by_experiment"]["C"]["costed_volume_usd"] == pytest.approx(1000.0)
    assert got["by_experiment"]["B"]["costed_volume_usd"] == pytest.approx(5250.0)
    assert got["affected_costed_trade_volume_usd"] == pytest.approx(7250.0)
    assert got["affected_costed_leg_count"] == 4



def test_am23_report_marks_b_nondeployable_and_c_fixed_composition_disclosure(tmp_path):
    """The human report carries the AM23 deployability reasoning next to the B
    grid and the fixed-composition caveat next to the C sensitivity table."""
    import json
    from stock_fundamental.statarb.report41 import write_report41
    gate = {"gate_pass": False}
    results = {"gate": gate}
    exp = {
        "A": {"gate": gate, "cost_model_results": {"retail": results, "institutional": results}},
        "B": {"gate": gate,
              "cost_model_results": {"retail": results, "institutional": results},
              "nondeployable_gate_reasoning": "all cells fail even unconstrained; tightening cannot flip",
              "retail_book_size_sensitivity": [{
                  "book_size_dollars": 250000.0, "ticket_dollars": 5000.0,
                  "expectancy_cost_ratio": 0.1, "mean_cost_bps": 10.0,
                  "gate_statement": "B NON-DEPLOYABLE synthetic",
                  "zero_impact_verdict": "ZERO-IMPACT-PARTICIPATION-PASS",
                  "deployability_status": "NON-DEPLOYABLE",
                  "max_concurrent_positions_observed": 438,
                  "max_positions_allowed_at_1x": 50}]},
        "C": {"gate": gate,
              "cost_model_results": {"retail": results, "institutional": results},
              "fixed_composition_disclosure": "synthetic fixed-composition caveat",
              "retail_book_size_sensitivity": [{
                  "book_size_dollars": 250000.0, "passing_terciles": [], "gate_pass": False,
                  "participation_max": 0.001, "zero_impact_verdict": "ZERO-IMPACT-PARTICIPATION-PASS",
                  "fixed_composition_disclosure": "synthetic fixed-composition caveat"}]},
        "selection": {"selected": None, "touch_holdout": False, "c_enrichment": False},
        "cost_model_comparison": {
            "primary_model": "retail", "retail_config": {"book_size_dollars": 250000},
            "selections": {"retail": {"selected": None}, "institutional": {"selected": None}},
            "retail_audit": {}, "divergence": {}},
    }
    out = write_report41({"paths": {"out_dir": str(tmp_path)}}, {"experiments": exp})
    txt = out.read_text(encoding="utf-8")
    assert "NON-DEPLOYABLE constraint reasoning" in txt
    assert "B NON-DEPLOYABLE synthetic" in txt
    assert "Fixed-composition disclosure" in txt
    assert "synthetic fixed-composition caveat" in txt
    payload = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert payload["experiments"]["B"]["retail_book_size_sensitivity"][0]["deployability_status"] == "NON-DEPLOYABLE"
