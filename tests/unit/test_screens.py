"""P2.2 — Screening engine tests (offline, pandas fixtures only)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from pydantic import ValidationError

from stock_fundamental.config.loader import (
    load_app_config,
    load_ranking_config,
    load_screens_config,
)
from stock_fundamental.config.models import (
    ScreenCondition,
    ScreensConfig,
    ValuationConfig,
)
from stock_fundamental.valuation.reasons import RELATIVE_METRIC_NAMES
from stock_fundamental.ranking.reliability import BenchmarkReliability
from stock_fundamental.ranking.screens import ScreeningEngine

# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

def _cfg_dict(conditions, logic="all") -> dict:
    return {"screens": {"TEST": {"description": "t", "logic": logic,
                                 "conditions": conditions}}}


def _engine(conditions, logic="all", ranking_cfg=None) -> ScreeningEngine:
    return ScreeningEngine(
        ScreensConfig.model_validate(_cfg_dict(conditions, logic)),
        ranking_cfg or load_ranking_config(),
    )


@pytest.fixture
def ranking_cfg():
    return load_ranking_config()


@pytest.fixture
def df() -> pd.DataFrame:
    """Small universe exercising every screen-relevant column."""
    return pd.DataFrame({
        "ticker": list("ABCDEFGH"),
        "composite_score": [80.0, 70.0, 55.0, 30.0, 65.0, 50.0, 90.0, np.nan],
        "data_quality_score": [75.0, 80.0, 90.0, 20.0, 65.0, 55.0, 85.0, np.nan],
        "confidence_multiplier": [1.0, 0.9, 0.8, 0.0, 0.7, 0.3, 1.0, np.nan],
        "quality_status": ["EXCELLENT", "EXCEPTIONAL", "GOOD", "POOR",
                           "AVERAGE", "WEAK", "EXCEPTIONAL", "INSUFFICIENT_DATA"],
        "quality_trend": ["IMPROVING", "STABLE", "IMPROVING", "DETERIORATING",
                          "IMPROVING", "DETERIORATING", "IMPROVING",
                          "INSUFFICIENT_HISTORY"],
        "risk_status": ["NORMAL", "CAUTION", "NORMAL", "CRITICAL",
                        "HIGH_RISK", "HIGH_RISK", "NORMAL", "INSUFFICIENT_DATA"],
        "fundamental_momentum": [4.0, 1.0, 6.0, -8.0, 2.0, -5.0, 7.0, np.nan],
        "quadrant": ["HIGH_QUALITY_IMPROVING", "HIGH_QUALITY_DETERIORATING",
                     "LOW_QUALITY_IMPROVING", "LOW_QUALITY_DETERIORATING",
                     "HIGH_QUALITY_IMPROVING", "LOW_QUALITY_DETERIORATING",
                     "HIGH_QUALITY_IMPROVING", "INSUFFICIENT_HISTORY"],
        "best_in_peer_group": [True, False, True, False, False, False, True, False],
        "peer_benchmark_reliability": ["STRONG", "GOOD", "MODERATE", "INVALID",
                                       "LOW", "GOOD", "STRONG", pd.NA],
        # F clears cheapness+observations+reliability but is WEAK — no row
        # meets the full VALUE_TRAP conjunction (zero-match preserved).
        "fcf_yield_peer_group_percentile": [80.0, np.nan, 30.0, np.nan,
                                            90.0, 95.0, np.nan, np.nan],
        "fcf_yield_peer_group_observation_n": [10, 10, 10, 10, 10, 10,
                                               10, pd.NA],
    })


# ---------------------------------------------------------------------------
# R5a/R5e — config model validation
# ---------------------------------------------------------------------------

class TestConfigModel:
    def test_scalar_and_list_values(self):
        c = ScreenCondition.model_validate(
            {"column": "composite_score", "op": ">=", "value": 75})
        assert c.value == 75
        c2 = ScreenCondition.model_validate(
            {"column": "quality_status", "op": "IN", "value": ["GOOD"]})
        assert c2.value == ["GOOD"]

    def test_equality_requires_scalar(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "composite_score", "op": "==",
                 "value": [1, 2]})

    def test_in_requires_list(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "quality_status", "op": "IN", "value": "GOOD"})

    def test_ordering_requires_scalar(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "composite_score", "op": ">=", "value": [75]})

    def test_value_and_value_from_mutually_exclusive(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "peer_benchmark_reliability", "op": ">=",
                 "value": "MODERATE",
                 "value_from": "benchmark_reliability.x"})

    def test_neither_value_nor_value_from_rejected(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "composite_score", "op": ">="})

    def test_value_from_only_with_ordering_op(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "peer_benchmark_reliability", "op": "IN",
                 "value_from": "benchmark_reliability.x"})

    def test_unknown_op_rejected(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "composite_score", "op": "LIKE", "value": 1})

    def test_numeric_column_rejects_string_ordering(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "composite_score", "op": ">=", "value": "GOOD"})

    def test_boolean_column_rejects_ordering_op(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "best_in_peer_group", "op": ">", "value": True})

    def test_boolean_column_rejects_non_bool_value(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "best_in_peer_group", "op": "==", "value": 1})

    def test_status_column_rejects_unknown_value(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "quality_status", "op": "==", "value": "EXCELENT"})

    def test_reliability_column_rejects_unknown_name(self):
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "peer_benchmark_reliability", "op": "==",
                 "value": "ULTRA"})

    def test_reliability_ordering_accepts_enum_name(self):
        c = ScreenCondition.model_validate(
            {"column": "peer_benchmark_reliability", "op": ">=",
             "value": "MODERATE"})
        assert c.value == "MODERATE"

    def test_screen_logic_enum(self):
        with pytest.raises(ValidationError):
            ScreensConfig.model_validate(_cfg_dict(
                [{"column": "composite_score", "op": ">=", "value": 1}],
                logic="xor"))

    def test_screens_config_requires_root_key(self):
        # Without the root "screens" key the mapping is not a ScreensConfig.
        with pytest.raises(ValidationError):
            ScreensConfig.model_validate(
                {"TEST": {"description": "t", "conditions": []}})


# ---------------------------------------------------------------------------
# R5k — canonical loader shape
# ---------------------------------------------------------------------------

class TestLoader:
    def test_loads_real_screens_yaml(self):
        cfg = load_screens_config()
        assert set(cfg.screens) == {
            "TOP_QUALITY", "BEST_IN_CLASS", "QUALITY_IMPROVING",
            "EMERGING_WINNERS", "QUALITY_WITH_RISK", "QUALITY_DETERIORATING",
            "FUNDAMENTALLY_BROKEN", "INSUFFICIENT_DATA", "VALUE_TRAP",
        }

    def test_canonical_root_key_shape(self, tmp_path: Path):
        path = tmp_path / "screens.yaml"
        path.write_text(yaml.dump(_cfg_dict(
            [{"column": "composite_score", "op": ">=", "value": 50}])))
        cfg = load_screens_config(path)
        assert "TEST" in cfg.screens

    def test_stripped_root_key_fails(self, tmp_path: Path):
        # A loader that strips "screens" must NOT be able to load this file.
        path = tmp_path / "screens.yaml"
        path.write_text(yaml.dump(
            {"TEST": {"description": "t",
                      "conditions": [{"column": "composite_score",
                                      "op": ">=", "value": 50}]}}))
        with pytest.raises(ValidationError):
            load_screens_config(path)

    def test_best_in_class_uses_value_from(self):
        cfg = load_screens_config()
        bic = cfg.screens["BEST_IN_CLASS"].conditions
        rel = [c for c in bic if c.column == "peer_benchmark_reliability"]
        assert len(rel) == 1
        assert rel[0].op == ">="
        assert rel[0].value_from == (
            "benchmark_reliability.min_reliability_for_best_in_class")
        assert rel[0].value is None


# ---------------------------------------------------------------------------
# R5b — basic operators
# ---------------------------------------------------------------------------

class TestOperators:
    def test_ge(self, df):
        eng = _engine([{"column": "composite_score", "op": ">=", "value": 70}])
        out = eng.apply_screen(df, "TEST")
        assert set(out.ticker) == {"A", "B", "G"}

    def test_lt(self, df):
        eng = _engine([{"column": "composite_score", "op": "<", "value": 40}])
        assert set(eng.apply_screen(df, "TEST").ticker) == {"D"}

    def test_eq(self, df):
        eng = _engine([{"column": "risk_status", "op": "==",
                        "value": "CRITICAL"}])
        assert set(eng.apply_screen(df, "TEST").ticker) == {"D"}

    def test_in(self, df):
        eng = _engine([{"column": "quality_status", "op": "IN",
                        "value": ["EXCELLENT", "EXCEPTIONAL"]}])
        assert set(eng.apply_screen(df, "TEST").ticker) == {"A", "B", "G"}

    def test_not_in(self, df):
        eng = _engine([{"column": "risk_status", "op": "NOT IN",
                        "value": ["CRITICAL", "HIGH_RISK"]}])
        # H's "INSUFFICIENT_DATA" is a real status value, not missing.
        assert set(eng.apply_screen(df, "TEST").ticker) == {
            "A", "B", "C", "G", "H"}

    def test_ne(self, df):
        eng = _engine([{"column": "risk_status", "op": "!=",
                        "value": "NORMAL"}])
        assert set(eng.apply_screen(df, "TEST").ticker) == {
            "B", "D", "E", "F", "H"}

    def test_boolean_eq(self, df):
        eng = _engine([{"column": "best_in_peer_group", "op": "==",
                        "value": True}])
        assert set(eng.apply_screen(df, "TEST").ticker) == {"A", "C", "G"}

    def test_unknown_screen_keyerror(self, df):
        eng = _engine([{"column": "composite_score", "op": ">=", "value": 0}])
        with pytest.raises(KeyError, match="unknown screen"):
            eng.apply_screen(df, "NOPE")


# ---------------------------------------------------------------------------
# R5d — logic: all vs any
# ---------------------------------------------------------------------------

class TestLogic:
    CONDS = [
        {"column": "composite_score", "op": ">=", "value": 80},
        {"column": "data_quality_score", "op": ">=", "value": 85},
    ]

    def test_all_and(self, df):
        eng = _engine(self.CONDS, logic="all")
        assert set(eng.apply_screen(df, "TEST").ticker) == {"G"}

    def test_any_or(self, df):
        eng = _engine(self.CONDS, logic="any")
        # A (score>=80), G (both), C (dq>=85)
        assert set(eng.apply_screen(df, "TEST").ticker) == {"A", "C", "G"}


# ---------------------------------------------------------------------------
# R5f — missing condition column fails fast
# ---------------------------------------------------------------------------

class TestMissingColumn:
    def test_keyerror_on_absent_column(self, df):
        eng = _engine([{"column": "nonexistent_col", "op": ">=",
                        "value": 1}])
        with pytest.raises(KeyError, match="nonexistent_col"):
            eng.apply_screen(df, "TEST")


# ---------------------------------------------------------------------------
# R5c — BEST_IN_CLASS ordinal reliability path (production path)
# ---------------------------------------------------------------------------

class TestBestInClass:
    def _engine(self, ranking_cfg) -> ScreeningEngine:
        return ScreeningEngine(
            load_screens_config(), ranking_cfg, load_app_config().valuation)

    def test_ordinal_threshold_not_lexical(self, df, ranking_cfg):
        # 'LOW' sorts lexically after 'MODERATE' but is ordinally below.
        out = self._engine(ranking_cfg).apply_screen(df, "BEST_IN_CLASS")
        # best_in_peer_group: A(STRONG), C(MODERATE), G(STRONG) — all pass.
        assert set(out.ticker) == {"A", "C", "G"}

    def test_raising_config_minimum_narrows(self, df, ranking_cfg):
        ranking_cfg.benchmark_reliability.min_reliability_for_best_in_class = (
            "STRONG")
        out = self._engine(ranking_cfg).apply_screen(df, "BEST_IN_CLASS")
        assert set(out.ticker) == {"A", "G"}  # C's MODERATE no longer passes

    def test_low_does_not_pass(self, df, ranking_cfg):
        df2 = df.copy()
        df2.loc[df2.ticker == "C", "peer_benchmark_reliability"] = "LOW"
        out = self._engine(ranking_cfg).apply_screen(df2, "BEST_IN_CLASS")
        assert set(out.ticker) == {"A", "G"}

    def test_missing_reliability_excluded(self, df, ranking_cfg):
        df2 = df.copy()
        df2.loc[df2.ticker == "C", "peer_benchmark_reliability"] = pd.NA
        out = self._engine(ranking_cfg).apply_screen(df2, "BEST_IN_CLASS")
        assert set(out.ticker) == {"A", "G"}

    def test_bad_value_from_path_fails_fast(self, df, ranking_cfg):
        # Resolution is eager at engine construction — bad path fails fast.
        with pytest.raises(ValueError, match="nonexistent_field"):
            _engine(
                [{"column": "peer_benchmark_reliability", "op": ">=",
                  "value_from": "benchmark_reliability.nonexistent_field"}],
                ranking_cfg=ranking_cfg)

    def test_ordinal_values_correct(self):
        assert int(BenchmarkReliability["MODERATE"]) > int(
            BenchmarkReliability["LOW"])
        assert int(BenchmarkReliability["STRONG"]) > int(
            BenchmarkReliability["GOOD"])


# ---------------------------------------------------------------------------
# R5i — missing-value safety under every operator
# ---------------------------------------------------------------------------

class TestMissingValueSafety:
    def test_nan_not_in_excluded(self):
        df = pd.DataFrame({"risk_status": ["NORMAL", np.nan, "CRITICAL"]})
        eng = _engine([{"column": "risk_status", "op": "NOT IN",
                        "value": ["CRITICAL", "HIGH_RISK"]}])
        assert len(eng.apply_screen(df, "TEST")) == 1

    def test_pdna_ne_excluded(self):
        df = pd.DataFrame(
            {"risk_status": pd.Series(["NORMAL", pd.NA], dtype="string")})
        eng = _engine([{"column": "risk_status", "op": "!=",
                        "value": "NORMAL"}])
        assert len(eng.apply_screen(df, "TEST")) == 0

    def test_pdna_reliability_not_in_excluded(self):
        df = pd.DataFrame({"peer_benchmark_reliability":
                           pd.Series(["STRONG", pd.NA], dtype="string")})
        eng = _engine([{"column": "peer_benchmark_reliability",
                        "op": "NOT IN", "value": ["INVALID", "LOW"]}])
        assert len(eng.apply_screen(df, "TEST")) == 1

    def test_nan_numeric_comparison_excluded(self):
        df = pd.DataFrame({"composite_score": [80.0, np.nan]})
        eng = _engine([{"column": "composite_score", "op": ">=",
                        "value": 50}])
        assert len(eng.apply_screen(df, "TEST")) == 1


# ---------------------------------------------------------------------------
# R5g/R5h — apply_all, overlapping screens, summary
# ---------------------------------------------------------------------------

class TestApplyAllAndSummary:
    def test_apply_all_returns_all_screens(self, df, ranking_cfg):
        eng = ScreeningEngine(
            load_screens_config(), ranking_cfg, load_app_config().valuation)
        results = eng.apply_all(df)
        assert set(results) == set(eng.screen_names)

    def test_screens_overlap_independently(self, df, ranking_cfg):
        eng = ScreeningEngine(
            load_screens_config(), ranking_cfg, load_app_config().valuation)
        results = eng.apply_all(df)
        # A is TOP_QUALITY and BEST_IN_CLASS — overlapping membership.
        assert "A" in set(results["TOP_QUALITY"].ticker)
        assert "A" in set(results["BEST_IN_CLASS"].ticker)

    def test_summary_counts_and_pct(self, df, ranking_cfg):
        eng = ScreeningEngine(
            load_screens_config(), ranking_cfg, load_app_config().valuation)
        results = eng.apply_all(df)
        summary = eng.screen_summary(results, len(df))
        assert list(summary.columns) == ["screen", "count", "pct_of_universe"]
        assert len(summary) == len(results)
        tq = summary.set_index("screen").loc["TOP_QUALITY"]
        assert tq["count"] == len(results["TOP_QUALITY"])
        assert tq["pct_of_universe"] == pytest.approx(
            100.0 * len(results["TOP_QUALITY"]) / len(df))

    def test_summary_zero_universe(self, df, ranking_cfg):
        eng = ScreeningEngine(
            load_screens_config(), ranking_cfg, load_app_config().valuation)
        summary = eng.screen_summary({"X": df.iloc[:0]}, 0)
        assert summary.iloc[0]["pct_of_universe"] == 0.0


# ---------------------------------------------------------------------------
# R5j — real screen definitions against fixture + INSUFFICIENT_DATA OR
# ---------------------------------------------------------------------------

class TestRealScreens:
    @pytest.fixture
    def results(self, df, ranking_cfg):
        return ScreeningEngine(
            load_screens_config(), ranking_cfg,
            load_app_config().valuation).apply_all(df)

    def test_top_quality(self, results):
        # >=75 comp, >=70 dq, risk not CRITICAL/HIGH_RISK -> A, G
        assert set(results["TOP_QUALITY"].ticker) == {"A", "G"}

    def test_quality_improving(self, results):
        # EXCELLENT/EXCEPTIONAL + IMPROVING -> A, G (B is STABLE)
        assert set(results["QUALITY_IMPROVING"].ticker) == {"A", "G"}

    def test_emerging_winners(self, results):
        # GOOD/AVERAGE + momentum>5 + improving quadrant -> C
        assert set(results["EMERGING_WINNERS"].ticker) == {"C"}

    def test_quality_with_risk(self, results):
        # comp>=65 + risk in HIGH_RISK/CAUTION -> B (E is comp=65 HIGH_RISK)
        assert set(results["QUALITY_WITH_RISK"].ticker) == {"B", "E"}

    def test_quality_deteriorating(self, results):
        # comp>=50 + DETERIORATING + momentum<-3 -> F
        assert set(results["QUALITY_DETERIORATING"].ticker) == {"F"}

    def test_fundamentally_broken(self, results):
        # comp<40 + CRITICAL + DETERIORATING -> D
        assert set(results["FUNDAMENTALLY_BROKEN"].ticker) == {"D"}

    def test_insufficient_data_or_left(self, results):
        # D has dq=20 < 30 -> matches left side of OR
        assert "D" in set(results["INSUFFICIENT_DATA"].ticker)

    def test_insufficient_data_or_right(self, df, ranking_cfg):
        # Row with dq>=30 but confidence_multiplier<0.5 -> right side only.
        df2 = df.copy()
        df2.loc[df2.ticker == "F", "data_quality_score"] = 35.0
        df2.loc[df2.ticker == "F", "confidence_multiplier"] = 0.4
        eng = ScreeningEngine(
            load_screens_config(), ranking_cfg, load_app_config().valuation)
        out = eng.apply_screen(df2, "INSUFFICIENT_DATA")
        assert "F" in set(out.ticker)

    def test_nan_row_not_in_any_data_screen(self, results):
        # H is all-NaN / INSUFFICIENT_* — must not leak into real screens.
        for name, res in results.items():
            if name == "INSUFFICIENT_DATA":
                continue
            assert "H" not in set(res.ticker), name


# ---------------------------------------------------------------------------
# R5h — no mutation of P1 fields
# ---------------------------------------------------------------------------

class TestNoMethodologyChange:
    def test_input_frame_unmodified(self, df, ranking_cfg):
        snapshot = df.copy(deep=True)
        eng = ScreeningEngine(
            load_screens_config(), ranking_cfg, load_app_config().valuation)
        eng.apply_all(df)
        pd.testing.assert_frame_equal(df, snapshot)

    def test_methodology_version_unchanged(self, ranking_cfg):
        # P3.7: deliberate activation to P2.0 (approved methodology
        # migration — consolidated classification adoption).
        assert ranking_cfg.methodology_version == "P2.0"


# ---------------------------------------------------------------------------
# R4 — CLI screen command (temp DB + temp output dir)
# ---------------------------------------------------------------------------

def _seed_db_and_patch_cli(df, tmp_path, monkeypatch):
    from stock_fundamental.config.loader import load_app_config
    from stock_fundamental.ranking.scorer import store_ranking
    from stock_fundamental.storage.duckdb import DuckDBManager
    from stock_fundamental import cli

    db_path = tmp_path / "t.duckdb"
    out_dir = tmp_path / "out"
    db = DuckDBManager(db_path)
    store_ranking(db, df.assign(
        analysis_date=date(2026, 8, 29),
        methodology_version="P1.0"), date(2026, 8, 29))
    db.close()

    app = load_app_config().model_copy(
        update={"storage": load_app_config().storage.model_copy(
            update={"database": db_path, "output_directory": out_dir})})
    monkeypatch.setattr(cli, "load_app_config", lambda: app)
    return out_dir


class TestCliScreen:
    def test_screen_command_writes_csvs(self, df, tmp_path, monkeypatch):
        from stock_fundamental import cli

        out_dir = _seed_db_and_patch_cli(df, tmp_path, monkeypatch)
        rc = cli.main(["screen", "--date", "2026-08-29"])
        assert rc == 0

        sr = out_dir / "screen_results"
        assert (sr / "screen_TOP_QUALITY_2026-08-29.csv").exists()
        assert (sr / "screen_summary_2026-08-29.csv").exists()
        tq = pd.read_csv(sr / "screen_TOP_QUALITY_2026-08-29.csv")
        assert set(tq.ticker) == {"A", "G"}
        summary = pd.read_csv(sr / "screen_summary_2026-08-29.csv")
        assert summary["count"].sum() >= 8  # overlapping membership

    def test_screen_only_subset(self, df, tmp_path, monkeypatch):
        from stock_fundamental import cli

        out_dir = _seed_db_and_patch_cli(df, tmp_path, monkeypatch)
        rc = cli.main(["screen", "--date", "2026-08-29",
                       "--only", "TOP_QUALITY"])
        assert rc == 0
        sr = out_dir / "screen_results"
        assert (sr / "screen_TOP_QUALITY_2026-08-29.csv").exists()
        assert not (sr / "screen_BEST_IN_CLASS_2026-08-29.csv").exists()


# ---------------------------------------------------------------------------
# P3.4 R5 — VALUE_TRAP: valuation.* roots, construction guards, masks
# ---------------------------------------------------------------------------

def _vcfg(dimension: str = "peer_group", **kw) -> ValuationConfig:
    """Minimal valid ValuationConfig; kw overrides model fields."""
    metrics = {
        m: {"direction": "lower_is_cheaper", "weight": 1.0,
            "dimension": dimension}
        for m in RELATIVE_METRIC_NAMES
    }
    metrics["fcf_yield"]["direction"] = "higher_is_cheaper"
    base = {"price_source": "yfinance", "issuer_classes_path": "x.yaml",
            "metrics": metrics}
    base.update(kw)
    return ValuationConfig.model_validate(base)


def _vt_cfg(name: str = "VT") -> ScreensConfig:
    return ScreensConfig.model_validate(
        {"screens": {name: {"description": "t", "logic": "all",
                            "conditions": [
        {"column": "fcf_yield_peer_group_percentile", "op": ">=", "value": 75},
        {"column": "fcf_yield_peer_group_observation_n", "op": ">=",
         "value_from": "valuation.min_benchmark_observations"},
        {"column": "peer_benchmark_reliability", "op": ">=",
         "value_from": "valuation.min_reliability_for_value_trap"},
        {"column": "quality_status", "op": "IN",
         "value": ["EXCEPTIONAL", "EXCELLENT", "GOOD"]},
        {"column": "quality_trend", "op": "==", "value": "DETERIORATING"},
    ]}}})


def _vt_row(**kw):
    """One fully qualifying VALUE_TRAP row; kw flips one condition."""
    row = {
        "ticker": "V",
        "fcf_yield_peer_group_percentile": 80.0,
        "fcf_yield_peer_group_observation_n": 10,
        "peer_benchmark_reliability": "MODERATE",
        "quality_status": "EXCEPTIONAL",
        "quality_trend": "DETERIORATING",
    }
    row.update(kw)
    return pd.DataFrame([row])


class TestValueTrapEngine:
    def test_valuation_root_resolves(self, ranking_cfg):
        eng = ScreeningEngine(_vt_cfg(), ranking_cfg, _vcfg())
        resolved = eng._resolved["VT"]
        assert resolved[0][0].column == "fcf_yield_peer_group_percentile"
        assert resolved[1][1] == 5
        assert resolved[2][1] == "MODERATE"

    def test_valuation_root_requires_cfg(self, ranking_cfg):
        with pytest.raises(ValueError, match="valuation config"):
            ScreeningEngine(_vt_cfg(), ranking_cfg, None)

    def test_unknown_valuation_path_fails(self, ranking_cfg):
        bad = ScreensConfig.model_validate(_cfg_dict([
            {"column": "fcf_yield_peer_group_observation_n", "op": ">=",
             "value_from": "valuation.min_benchmark_observations_ok"}]))
        with pytest.raises(ValueError, match="not found in config"):
            ScreeningEngine(bad, ranking_cfg, _vcfg())

    def test_resolved_non_member_reliability_rejected(self, ranking_cfg):
        # A config that bypassed its own validators still cannot arm a
        # reliability threshold with a non-member value (spec MF1).
        bad = _vcfg().model_copy(
            update={"min_reliability_for_value_trap": "SORTA_RELIABLE"})
        with pytest.raises(ValueError, match="SORTA_RELIABLE"):
            ScreeningEngine(_vt_cfg(), ranking_cfg, bad)

    def test_fcf_yield_dimension_mismatch_fails(self, ranking_cfg):
        with pytest.raises(ValueError, match="peer_group"):
            ScreeningEngine(_vt_cfg(), ranking_cfg,
                            _vcfg(dimension="industry"))

    def test_relative_family_column_requires_valuation_cfg(self, ranking_cfg):
        only_family = ScreensConfig.model_validate(_cfg_dict([
            {"column": "pe_ttm_peer_group_percentile", "op": ">=",
             "value": 50}]))
        with pytest.raises(ValueError, match="valuation config"):
            ScreeningEngine(only_family, ranking_cfg, None)
        ScreeningEngine(only_family, ranking_cfg, _vcfg())  # no raise

    def test_shipped_value_trap_zero_match(self, df, ranking_cfg):
        # Fixture deliberately has no fully-qualifying row: zero-match
        # calibration preserved, no threshold relaxation.
        eng = ScreeningEngine(
            load_screens_config(), ranking_cfg, load_app_config().valuation)
        assert eng.apply_screen(df, "VALUE_TRAP").empty

    def test_qualifying_row_matches(self, ranking_cfg):
        eng = ScreeningEngine(_vt_cfg(), ranking_cfg, _vcfg())
        assert eng.apply_all(_vt_row())["VT"].ticker.tolist() == ["V"]

    @pytest.mark.parametrize("override", [
        {"fcf_yield_peer_group_percentile": 74.99},          # below cheap
        {"fcf_yield_peer_group_percentile": np.nan},         # NULL closed
        {"fcf_yield_peer_group_observation_n": 4},           # obs < 5
        {"fcf_yield_peer_group_observation_n": pd.NA},       # NULL closed
        {"peer_benchmark_reliability": "LOW"},               # ordinal below
        {"peer_benchmark_reliability": "INVALID"},           # ordinal floor
        {"peer_benchmark_reliability": pd.NA},               # NULL closed
        {"quality_status": "AVERAGE"},                       # gate excludes
        {"quality_status": "WEAK"},
        {"quality_trend": "STABLE"},                         # must deteriorate
        {"quality_trend": "INSUFFICIENT_HISTORY"},
    ])
    def test_each_condition_fails_closed(self, ranking_cfg, override):
        eng = ScreeningEngine(_vt_cfg(), ranking_cfg, _vcfg())
        assert eng.apply_all(_vt_row(**override))["VT"].empty

    @pytest.mark.parametrize("qs", ["EXCEPTIONAL", "EXCELLENT", "GOOD"])
    def test_quality_gate_membership(self, ranking_cfg, qs):
        eng = ScreeningEngine(_vt_cfg(), ranking_cfg, _vcfg())
        assert eng.apply_all(_vt_row(quality_status=qs)
                             )["VT"].ticker.tolist() == ["V"]

    def test_ordinal_not_lexical(self, ranking_cfg):
        # 'LOW' > 'GOOD' lexically but LOW < GOOD ordinally: a LOW row
        # must fail a GOOD threshold (would pass under string compare).
        eng = ScreeningEngine(
            _vt_cfg(), ranking_cfg,
            _vcfg(min_reliability_for_value_trap="GOOD"))
        assert eng.apply_all(
            _vt_row(peer_benchmark_reliability="LOW"))["VT"].empty
        assert eng.apply_all(
            _vt_row(peer_benchmark_reliability="STRONG")
            )["VT"].ticker.tolist() == ["V"]


class TestValueTrapConfigModel:
    def test_other_root_rejected_on_reliability_col(self):
        # Load-time: value_from roots restricted to benchmark_reliability.*
        # / valuation.* — only enforced on *_benchmark_reliability columns.
        with pytest.raises(ValidationError):
            ScreenCondition.model_validate(
                {"column": "peer_benchmark_reliability", "op": ">=",
                 "value_from": "other_root.min_reliability"})

    def test_non_reliability_col_value_from_preserved(self):
        # Spec v3 R5.2: value_from on a non-reliability column still
        # resolves at engine time (existing behavior preserved); the
        # model does not restrict the path there.
        c = ScreenCondition.model_validate(
            {"column": "fcf_yield_peer_group_observation_n", "op": ">=",
             "value_from": "valuation.min_benchmark_observations"})
        assert c.value is None

    def test_resolved_int_on_reliability_col_fails_construction(
            self, ranking_cfg):
        # MF1: valuation.min_benchmark_observations resolves to int 5 —
        # legal path, illegal reliability threshold → construction fails.
        bad = ScreensConfig.model_validate(_cfg_dict([
            {"column": "peer_benchmark_reliability", "op": ">=",
             "value_from": "valuation.min_benchmark_observations"}]))
        with pytest.raises(ValueError, match="BenchmarkReliability"):
            ScreeningEngine(bad, ranking_cfg, _vcfg())

    def test_min_benchmark_obs_on_numeric_col_ok(self):
        c = ScreenCondition.model_validate(
            {"column": "fcf_yield_peer_group_observation_n", "op": ">=",
             "value_from": "valuation.min_benchmark_observations"})
        assert c.value_from == "valuation.min_benchmark_observations"

    def test_min_reliability_on_reliability_col_ok(self):
        c = ScreenCondition.model_validate(
            {"column": "peer_benchmark_reliability", "op": ">=",
             "value_from": "valuation.min_reliability_for_value_trap"})
        assert c.value_from == "valuation.min_reliability_for_value_trap"

    def test_shipped_value_trap_exact_conditions(self):
        sc = load_screens_config().screens["VALUE_TRAP"]
        got = [(c.column, c.op, c.value, c.value_from)
               for c in sc.conditions]
        assert got == [
            ("fcf_yield_peer_group_percentile", ">=", 75, None),
            ("fcf_yield_peer_group_observation_n", ">=", None,
             "valuation.min_benchmark_observations"),
            ("peer_benchmark_reliability", ">=", None,
             "valuation.min_reliability_for_value_trap"),
            ("quality_status", "IN",
             ["EXCEPTIONAL", "EXCELLENT", "GOOD"], None),
            ("quality_trend", "==", "DETERIORATING", None),
        ]

