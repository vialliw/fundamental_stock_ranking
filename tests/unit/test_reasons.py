"""P2.4 — reason-code derivation tests (offline pandas fixtures)."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.ranking.reasons import (
    REASON_VOCABULARY,
    Reason,
    build_reasons,
)


def _row_dict(**over) -> dict:
    """Complete reason-derivation input row (persisted-field scalars)."""
    d = {
        "positive_flags": "HIGH_GROWTH; HIGH_PROFITABILITY",
        "red_flags": "DILUTION; LOW_DATA_CONFIDENCE",
        "red_flag_details": (
            '[{"code": "DILUTION", "severity": "MEDIUM", '
            '"metric": "share_dilution", "value": 0.069, '
            '"threshold": 0.05}, '
            '{"code": "LOW_DATA_CONFIDENCE", "severity": "LOW", '
            '"metric": "data_quality_score", "value": 30.0, '
            '"threshold": 40}]'),
        "best_in_peer_group": True,
        "best_in_industry": False,
        "fundamental_bucket": "TOP 5%",
        "peer_group": "Application Software",
        "peer_group_rank_n": np.int64(69),
        "peer_benchmark_reliability": "STRONG",
        "industry": "Software",
        "industry_rank_n": np.int64(76),
        "industry_benchmark_reliability": "STRONG",
        "quality_trend": "IMPROVING",
        "fundamental_momentum": np.float64(5.24),
        "quadrant": "HIGH_QUALITY_IMPROVING",
        "composite_score": np.float64(74.1),
        "quality_status": "EXCELLENT",
        "risk_status": "NORMAL",
    }
    d.update(over)
    return d


@pytest.fixture
def row() -> pd.Series:
    return pd.Series(_row_dict())


@pytest.fixture
def cfg():
    return load_ranking_config()


def _codes(reasons: list[Reason]) -> list[str]:
    return [r.code for r in reasons]


# ---------------------------------------------------------------------------
# R5a — vocabulary conformance
# ---------------------------------------------------------------------------

class TestVocabulary:
    def test_all_codes_in_vocabulary(self, row, cfg):
        for r in build_reasons(row, cfg):
            assert r.code in REASON_VOCABULARY

    def test_out_of_vocab_flag_raises(self, row, cfg):
        row = row.copy()
        row["positive_flags"] = "MADE_UP_FLAG"
        with pytest.raises(ValueError, match="MADE_UP_FLAG"):
            build_reasons(row, cfg)

    def test_out_of_vocab_red_flag_raises(self, row, cfg):
        row = row.copy()
        row["red_flags"] = "SHARE_DILUTION"  # not the stored code
        row["red_flag_details"] = "[]"
        with pytest.raises(ValueError, match="SHARE_DILUTION"):
            build_reasons(row, cfg)


# ---------------------------------------------------------------------------
# R5b — happy path: codes, order, structure
# ---------------------------------------------------------------------------

class TestHappyPath:
    def test_expected_codes_in_order(self, row, cfg):
        assert _codes(build_reasons(row, cfg)) == [
            "HIGH_GROWTH", "HIGH_PROFITABILITY",
            "BEST_PEER_GROUP", "TOP_BUCKET",
            "IMPROVING_MOMENTUM", "HIGH_QUALITY_IMPROVING",
            "DILUTION", "LOW_DATA_CONFIDENCE",
        ]

    def test_reasons_are_structured(self, row, cfg):
        for r in build_reasons(row, cfg):
            assert isinstance(r, Reason)
            assert r.code and r.text and r.kind in (
                "positive", "negative", "neutral")

    def test_flag_text_from_explain_tables(self, row, cfg):
        reasons = build_reasons(row, cfg)
        assert reasons[0].text == "High revenue growth"
        assert reasons[1].text == "Strong profitability"
        by = {r.code: r for r in reasons}
        assert by["DILUTION"].text == "Share dilution"
        assert by["LOW_DATA_CONFIDENCE"].text == "Low data confidence"


# ---------------------------------------------------------------------------
# R5c — leader lines + invariants
# ---------------------------------------------------------------------------

class TestLeaders:
    def test_best_peer_group_text(self, row, cfg):
        r = {r.code: r for r in build_reasons(row, cfg)}["BEST_PEER_GROUP"]
        assert r.text == ("Best in peer group (n=69, "
                          "STRONG reliability)")
        assert r.benchmark_n == 69 and r.reliability == "STRONG"
        assert r.kind == "positive"

    def test_low_reliability_caution_ordinal(self, row, cfg):
        # LOW(1) < MODERATE(2) ordinally even though lexically LOW > MODERATE
        row = row.copy()
        row["peer_benchmark_reliability"] = "LOW"
        r = {r.code: r for r in build_reasons(row, cfg)}["BEST_PEER_GROUP"]
        assert "use with caution" in r.text

    def test_no_caution_at_min(self, row, cfg):
        row = row.copy()
        row["peer_benchmark_reliability"] = "MODERATE"  # == configured min
        r = {r.code: r for r in build_reasons(row, cfg)}["BEST_PEER_GROUP"]
        assert "use with caution" not in r.text

    def test_unknown_group_leader_raises(self, row, cfg):
        row = row.copy()
        row["peer_group"] = "Unknown"
        row["peer_group_rank_n"] = pd.NA
        row["peer_benchmark_reliability"] = "INVALID"
        with pytest.raises(ValueError, match="contract violation"):
            build_reasons(row, cfg)

    def test_missing_rank_n_leader_raises(self, row, cfg):
        row = row.copy()
        row["peer_group_rank_n"] = pd.NA
        with pytest.raises(ValueError, match="contract violation"):
            build_reasons(row, cfg)

    def test_bad_leader_reliability_raises(self, row, cfg):
        for bad in (None, "ULTRA"):
            row = row.copy()
            row["peer_benchmark_reliability"] = bad
            with pytest.raises(ValueError, match="contract violation"):
                build_reasons(row, cfg)

    def test_best_in_industry(self, row, cfg):
        row = row.copy()
        row["best_in_peer_group"] = False
        row["best_in_industry"] = True
        r = {r.code: r for r in build_reasons(row, cfg)}["BEST_INDUSTRY"]
        assert r.text == ("Best in industry (n=76, STRONG reliability)")

    def test_unknown_industry_leader_raises(self, row, cfg):
        row = row.copy()
        row["best_in_industry"] = True
        row["industry"] = "Unknown"
        with pytest.raises(ValueError, match="contract violation"):
            build_reasons(row, cfg)


# ---------------------------------------------------------------------------
# R5d — momentum
# ---------------------------------------------------------------------------

class TestMomentum:
    def test_improving(self, row, cfg):
        r = {r.code: r for r in
             build_reasons(row, cfg)}["IMPROVING_MOMENTUM"]
        assert r.text == ("Improving fundamentals "
                          "(momentum +5.2, trend IMPROVING)")
        assert r.value == pytest.approx(5.24)
        assert r.kind == "positive"

    def test_deteriorating(self, row, cfg):
        row = row.copy()
        row["quality_trend"] = "DETERIORATING"
        row["fundamental_momentum"] = -3.1
        r = {r.code: r for r in
             build_reasons(row, cfg)}["DETERIORATING_MOMENTUM"]
        assert r.text == ("Deteriorating fundamentals "
                          "(momentum -3.1, trend DETERIORATING)")
        assert r.kind == "negative"

    def test_stable_emits_nothing(self, row, cfg):
        row = row.copy()
        row["quality_trend"] = "STABLE"
        codes = _codes(build_reasons(row, cfg))
        assert "IMPROVING_MOMENTUM" not in codes
        assert "DETERIORATING_MOMENTUM" not in codes
        assert "INSUFFICIENT_HISTORY" not in codes

    def test_insufficient_history_neutral(self, row, cfg):
        row = row.copy()
        row["quality_trend"] = "INSUFFICIENT_HISTORY"
        row["fundamental_momentum"] = np.nan
        row["quadrant"] = "INSUFFICIENT_HISTORY"
        reasons = build_reasons(row, cfg)
        r = {r.code: r for r in reasons}["INSUFFICIENT_HISTORY"]
        assert r.kind == "neutral"
        assert r.text == "Insufficient history for momentum assessment"
        assert _codes(reasons).count("INSUFFICIENT_HISTORY") == 1

    def test_nan_momentum_na_in_text(self, row, cfg):
        row = row.copy()
        row["fundamental_momentum"] = np.nan
        r = {r.code: r for r in
             build_reasons(row, cfg)}["IMPROVING_MOMENTUM"]
        assert "momentum N/A" in r.text
        assert r.value is None

    def test_unknown_trend_raises(self, row, cfg):
        row = row.copy()
        row["quality_trend"] = "ACCELERATING"
        with pytest.raises(ValueError, match="contract violation"):
            build_reasons(row, cfg)

    def test_null_trend_no_reason(self, row, cfg):
        row = row.copy()
        row["quality_trend"] = None
        codes = _codes(build_reasons(row, cfg))
        assert "IMPROVING_MOMENTUM" not in codes


# ---------------------------------------------------------------------------
# R5e — categorical validation
# ---------------------------------------------------------------------------

class TestCategoricalValidation:
    @pytest.mark.parametrize("col,val", [
        ("quadrant", "UNKNOWN"),
        ("risk_status", "SEVERE"),
        ("quality_status", "AMAZING"),
    ])
    def test_unrecognized_categorical_raises(self, row, cfg, col, val):
        row = row.copy()
        row[col] = val
        with pytest.raises(ValueError, match="contract violation"):
            build_reasons(row, cfg)

    @pytest.mark.parametrize("col,val", [
        ("quadrant", pd.NA),
        ("risk_status", pd.NA),
        ("quality_status", pd.NA),
    ])
    def test_null_categorical_no_reason(self, row, cfg, col, val):
        row = row.copy()
        row[col] = val
        build_reasons(row, cfg)  # no raise


# ---------------------------------------------------------------------------
# R5f — quadrant
# ---------------------------------------------------------------------------

class TestQuadrant:
    @pytest.mark.parametrize("q,kind,word,traj", [
        ("HIGH_QUALITY_IMPROVING", "positive", "strong", "improving"),
        ("HIGH_QUALITY_DETERIORATING", "neutral", "strong", "deteriorating"),
        ("LOW_QUALITY_IMPROVING", "neutral", "weak", "improving"),
        ("LOW_QUALITY_DETERIORATING", "negative", "weak", "deteriorating"),
    ])
    def test_named_quadrants(self, row, cfg, q, kind, word, traj):
        row = row.copy()
        row["quadrant"] = q
        r = {r.code: r for r in build_reasons(row, cfg)}[q]
        assert r.kind == kind
        assert r.value == pytest.approx(74.1)
        assert r.text == (f"{q}: {word} fundamentals (score 74.1) "
                          f"and {traj} trajectory (momentum +5.2)")


# ---------------------------------------------------------------------------
# R5g — red_flag_details enrichment + consistency
# ---------------------------------------------------------------------------

class TestRedFlagDetails:
    def test_enrichment_fields(self, row, cfg):
        r = {r.code: r for r in build_reasons(row, cfg)}["DILUTION"]
        assert r.severity == "MEDIUM"
        assert r.metric == "share_dilution"
        assert r.value == pytest.approx(0.069)
        assert r.threshold == pytest.approx(0.05)
        d = r.to_dict()
        assert d["severity"] == "MEDIUM" and d["metric"] == "share_dilution"

    @pytest.mark.parametrize("v", [None, "[]"])
    def test_no_details_unenriched(self, row, cfg, v):
        row = row.copy()
        row["red_flag_details"] = v
        r = {r.code: r for r in build_reasons(row, cfg)}["DILUTION"]
        assert r.severity is None and r.metric is None

    def test_malformed_json_raises(self, row, cfg):
        row = row.copy()
        row["red_flag_details"] = "{not json"
        with pytest.raises(ValueError, match="contract violation"):
            build_reasons(row, cfg)

    def test_duplicate_detail_code_raises(self, row, cfg):
        row = row.copy()
        row["red_flag_details"] = (
            '[{"code": "DILUTION"}, {"code": "DILUTION"}]')
        with pytest.raises(ValueError, match="duplicate"):
            build_reasons(row, cfg)

    def test_detail_not_in_flags_raises(self, row, cfg):
        row = row.copy()
        row["red_flag_details"] = '[{"code": "NEGATIVE_FCF"}]'
        with pytest.raises(ValueError, match="absent from red_flags"):
            build_reasons(row, cfg)

    def test_flag_without_detail_allowed(self, row, cfg):
        row = row.copy()
        row["red_flag_details"] = (
            '[{"code": "DILUTION", "severity": "MEDIUM", '
            '"metric": "share_dilution", "value": 0.069, '
            '"threshold": 0.05}]')
        r = {r.code: r for r in
             build_reasons(row, cfg)}["LOW_DATA_CONFIDENCE"]
        assert r.severity is None

    def test_absent_column_keyerror(self, row, cfg):
        row = row.drop(labels=["red_flag_details"])
        with pytest.raises(KeyError, match="red_flag_details"):
            build_reasons(row, cfg)

    def test_to_dict_only_serializes_fields(self, row, cfg):
        r = build_reasons(row, cfg)[0]
        assert set(r.to_dict()) == {
            "code", "text", "kind", "value", "benchmark_n",
            "reliability", "severity", "metric", "threshold"}


# ---------------------------------------------------------------------------
# R5h — statuses
# ---------------------------------------------------------------------------

class TestStatuses:
    @pytest.mark.parametrize("risk,code", [
        ("CRITICAL", "CRITICAL_RISK"), ("HIGH_RISK", "HIGH_RISK")])
    def test_risk_codes(self, row, cfg, risk, code):
        row = row.copy()
        row["risk_status"] = risk
        r = {r.code: r for r in build_reasons(row, cfg)}[code]
        assert r.text == f"Risk status: {risk}"
        assert r.kind == "negative"

    @pytest.mark.parametrize("q", ["WEAK", "POOR"])
    def test_weak_quality(self, row, cfg, q):
        row = row.copy()
        row["quality_status"] = q
        r = {r.code: r for r in build_reasons(row, cfg)}["WEAK_QUALITY"]
        assert r.text == f"Quality status: {q}"

    @pytest.mark.parametrize("v", [
        "NORMAL", "CAUTION", "INSUFFICIENT_DATA"])
    def test_non_triggering_risk(self, row, cfg, v):
        row = row.copy()
        row["risk_status"] = v
        codes = _codes(build_reasons(row, cfg))
        assert "CRITICAL_RISK" not in codes and "HIGH_RISK" not in codes


# ---------------------------------------------------------------------------
# R5i — text/JSON rendering via the profile
# ---------------------------------------------------------------------------

class TestRendering:
    def test_reasons_block_text(self, row, cfg):
        from stock_fundamental.reporting.profile import to_text
        p = _profile(row, cfg)
        t = to_text(p)
        assert "REASONS" in t
        assert "BEST_PEER_GROUP: Best in peer group (n=69, STRONG reliability)" in t
        assert t.index("EXPLANATION") < t.index("REASONS")

    def test_reasons_json_array(self, row, cfg):
        from stock_fundamental.reporting.profile import to_json
        j = to_json(_profile(row, cfg))
        s = json.dumps(j)  # native types, no encoder
        assert '"reasons"' in s
        r0 = j["reasons"][0]
        assert r0["code"] == "HIGH_GROWTH"
        assert isinstance(r0["benchmark_n"], (int, type(None)))

    def test_empty_reasons(self, cfg):
        row = pd.Series(_row_dict(
            positive_flags="", red_flags="", red_flag_details="[]",
            best_in_peer_group=False, fundamental_bucket="MID",
            quality_trend="STABLE", quadrant=pd.NA,
            risk_status="NORMAL", quality_status="GOOD"))
        from stock_fundamental.reporting.profile import to_text, to_json
        p = _profile(row, cfg)
        assert p.reasons == []
        assert "(none)" in to_text(p).split("REASONS")[1]
        assert to_json(p)["reasons"] == []


def _profile(row: pd.Series, cfg):
    from stock_fundamental.reporting.profile import build_profile
    from .test_profile import _row_dict as _prow

    base = _prow()           # full profile row
    base.update(row.to_dict())  # overlay reason inputs
    return build_profile(pd.Series(base), [], build_reasons(row, cfg))


# ---------------------------------------------------------------------------
# R5j — no recompute; input unmodified
# ---------------------------------------------------------------------------

class TestNoRecompute:
    def test_no_explain_or_scorer_calls(self, row, cfg, monkeypatch):
        from stock_fundamental.ranking import explain
        monkeypatch.setattr(
            explain, "add_explanation_columns",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError()))
        build_reasons(row, cfg)

    def test_input_row_unmodified(self, row, cfg):
        snapshot = row.copy(deep=True)
        reasons = build_reasons(row, cfg)
        _ = [r.to_dict() for r in reasons]
        pd.testing.assert_series_equal(row, snapshot)


# ---------------------------------------------------------------------------
# R5k — CLI regression (stock-profile carries reasons)
# ---------------------------------------------------------------------------

class TestCliReasons:
    def test_json_cli_contains_reasons(self, tmp_path, monkeypatch, capsys):
        from .test_profile import _row_dict as _prow, _seed_cli
        from stock_fundamental import cli

        frame = pd.DataFrame([_prow()])
        import datetime as _dt
        frame["analysis_date"] = _dt.date(2026, 8, 29)
        _seed_cli(frame, tmp_path, monkeypatch)
        rc = cli.main(["stock-profile", "--ticker", "DUOL",
                       "--date", "2026-08-29", "--format", "json"])
        assert rc == 0
        doc = json.loads(capsys.readouterr().out)
        assert isinstance(doc["reasons"], list)
        assert "BEST_PEER_GROUP" in [r["code"] for r in doc["reasons"]]
