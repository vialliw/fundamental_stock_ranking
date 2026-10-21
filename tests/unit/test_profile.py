"""P2.3 — Stock profile tests (offline, pandas/temp-DuckDB fixtures)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from stock_fundamental.config.loader import (
    load_app_config,
    load_ranking_config,
    load_screens_config,
)
from stock_fundamental.ranking.screens import ScreeningEngine
from stock_fundamental.reporting.profile import (
    build_profile,
    render,
    screen_matches_for,
    to_json,
    to_text,
)
from stock_fundamental.valuation.reasons import (
    RELATIVE_DIMENSIONS,
    RELATIVE_METRIC_NAMES,
)


def _row_dict(**over) -> dict:
    """Complete ranking_results row with realistic DuckDB/pandas scalars."""
    d = {
        "ticker": "DUOL",
        "company_name": "Duolingo, Inc.",
        "analysis_date": pd.Timestamp("2026-08-29"),
        "methodology_version": "P1.0",
        "composite_score": np.float64(74.1),
        "fundamental_percentile": np.float64(99.1),
        "quality_status": "EXCEPTIONAL",
        "growth_score": np.float64(73.8),
        "profitability_score": np.float64(92.3),
        "cash_generation_score": np.float64(57.5),
        "balance_sheet_score": np.float64(81.0),
        "shareholder_quality_score": np.float64(11.4),
        "stability_score": np.float64(39.6),
        "fundamental_momentum": np.float64(22.67),
        "quality_trend": "IMPROVING",
        "quadrant": "HIGH_QUALITY_IMPROVING",
        "slope": np.float64(1.83),
        "momentum_confidence": np.float64(0.33),
        "confidence_multiplier": np.float64(1.0),
        "data_quality_score": np.float64(88.0),
        "risk_status": "NORMAL",
        "red_flags": "DILUTION; LOW_DATA_CONFIDENCE",
        "red_flag_details": (
            '[{"code": "DILUTION", "severity": "MEDIUM", '
            '"metric": "share_dilution", "value": 0.069, '
            '"threshold": 0.05}]'),
        "positive_flags": "HIGH_GROWTH; HIGH_ROIC; LOW_DEBT; BUYBACK",
        "sector": "Technology",
        "industry": "Software",
        "peer_group": "Education Tech",
        "sector_rank": np.int64(2),
        "sector_rank_n": np.int64(40),
        "industry_rank": np.int64(3),
        "industry_rank_n": np.int64(27),
        "peer_group_rank": np.int64(1),
        "peer_group_rank_n": np.int64(12),
        "sector_benchmark_reliability": "STRONG",
        "industry_benchmark_reliability": "GOOD",
        "peer_benchmark_reliability": "MODERATE",
        "best_in_peer_group": True,
        "best_in_industry": False,
        "fundamental_bucket": "TOP 5%",
        "why_good": "High revenue growth; Strong profitability (score 92.3)",
        "why_bad": "Share dilution; Weak Shareholder Quality (score 11.4)",
        # P3.4: persisted valuation columns — NULL payload (skipped /
        # legacy row state) is the fixture default; tests override.
        "market_cap": None,
        "enterprise_value": None,
        "valuation_score": None,
        "valuation_metric_coverage": None,
        "valuation_metric_count": None,
        "valuation_status": None,
        "valuation_missing_reasons": None,
        "valuation_relative_reasons": None,
    }
    for m in RELATIVE_METRIC_NAMES:
        d[m] = None
        for dim in RELATIVE_DIMENSIONS:
            for suffix in (
                "median", "percentile", "observation_n",
                "reliability", "level", "group",
            ):
                d[f"{m}_{dim}_{suffix}"] = None
    d.update(over)
    return d


@pytest.fixture
def row() -> pd.Series:
    return pd.Series(_row_dict())


@pytest.fixture
def engine() -> ScreeningEngine:
    return ScreeningEngine(
        load_screens_config(), load_ranking_config(),
        load_app_config().valuation)


def _profile(row: pd.Series, matches=None):
    return build_profile(row, matches if matches is not None else [])


# ---------------------------------------------------------------------------
# R5a — builder happy path
# ---------------------------------------------------------------------------

class TestBuilder:
    def test_all_fields_populated(self, row):
        p = _profile(row, ["TOP_QUALITY"])
        assert p.ticker == "DUOL"
        assert p.company_name == "Duolingo, Inc."
        assert p.analysis_date == "2026-08-29"
        assert p.methodology_version == "P1.0"
        assert p.overall_percentile == pytest.approx(99.1)
        assert p.quality_status == "EXCEPTIONAL"
        assert p.factors["profitability"] == pytest.approx(92.3)
        assert p.screen_matches == ["TOP_QUALITY"]

    def test_group_percentile_formula(self, row):
        p = _profile(row)
        # 100*(n-rank+1)/n: sector 2/40 -> 97.5; industry 3/27 -> 92.59;
        # peer 1/12 -> 100.0
        assert p.sector_percentile == pytest.approx(97.5)
        assert p.industry_percentile == pytest.approx(100.0 * 25 / 27)
        assert p.peer_percentile == pytest.approx(100.0)
        assert (p.sector_rank, p.sector_rank_n) == (2, 40)

    def test_rank_n_invariant_violation_raises(self, row):
        row = row.copy()
        row["sector_rank"] = 8
        row["sector_rank_n"] = 5
        with pytest.raises(ValueError, match="invariant"):
            _profile(row)

    def test_zero_n_raises(self, row):
        row = row.copy()
        row["sector_rank_n"] = 0
        with pytest.raises(ValueError, match="invariant"):
            _profile(row)


# ---------------------------------------------------------------------------
# R5b — Unknown group / reliability contract (AC24)
# ---------------------------------------------------------------------------

class TestReliabilityContract:
    def _unknown(self, row, rel="INVALID"):
        row = row.copy()
        row["peer_group"] = "Unknown"
        row["peer_group_rank"] = pd.NA
        row["peer_group_rank_n"] = pd.NA
        row["peer_benchmark_reliability"] = rel
        row["best_in_peer_group"] = False
        return row

    def test_unknown_peer_percentile_na_reliability_invalid(self, row):
        p = _profile(self._unknown(row))
        assert p.peer_percentile is None
        assert p.peer_benchmark_reliability == "INVALID"
        assert "Peer percentile: N/A" in to_text(p)
        assert "Peer Benchmark Reliability: INVALID" in to_text(p)
        j = to_json(p)
        assert j["quality"]["peer_percentile"] is None
        assert j["classification"]["peer_benchmark_reliability"] == "INVALID"

    def test_unknown_group_non_invalid_reliability_raises(self, row):
        with pytest.raises(ValueError, match="contract violation"):
            _profile(self._unknown(row, rel="STRONG"))

    def test_known_group_null_reliability_raises(self, row):
        row = row.copy()
        row["peer_benchmark_reliability"] = None
        with pytest.raises(ValueError, match="contract violation"):
            _profile(row)

    def test_known_group_unparseable_reliability_raises(self, row):
        row = row.copy()
        row["peer_benchmark_reliability"] = "ULTRA"
        with pytest.raises(ValueError, match="contract violation"):
            _profile(row)


# ---------------------------------------------------------------------------
# R5c — missing momentum / statuses render verbatim
# ---------------------------------------------------------------------------

class TestMissingMomentum:
    def test_nan_momentum_na(self, row):
        row = row.copy()
        for c in ("fundamental_momentum", "slope", "momentum_confidence"):
            row[c] = np.nan
        row["quality_trend"] = "INSUFFICIENT_HISTORY"
        row["quadrant"] = "INSUFFICIENT_HISTORY"
        p = _profile(row)
        assert p.fundamental_momentum is None
        t = to_text(p)
        assert "Fundamental Momentum: N/A" in t
        assert "Quality Trend: INSUFFICIENT_HISTORY" in t
        j = to_json(p)
        assert j["momentum"]["fundamental_momentum"] is None
        assert j["momentum"]["quality_trend"] == "INSUFFICIENT_HISTORY"


# ---------------------------------------------------------------------------
# R5d — flags, counts, empty lists
# ---------------------------------------------------------------------------

class TestFlagsAndEmpties:
    def test_flags_split_and_counts(self, row):
        p = _profile(row)
        assert p.red_flags == ["DILUTION", "LOW_DATA_CONFIDENCE"]
        assert len(p.positive_flags) == 4
        assert "Red Flags: 2" in to_text(p)
        assert "Positive Flags: 4" in to_text(p)

    @pytest.mark.parametrize("v", ["", np.nan])
    def test_empty_flags(self, row, v):
        row = row.copy()
        row["red_flags"] = v
        row["positive_flags"] = v
        p = _profile(row)
        assert p.red_flags == [] and p.positive_flags == []
        assert "Red Flags: 0" in to_text(p)
        j = to_json(p)
        assert j["risk"]["red_flags"] == []

    def test_empty_screens(self, row):
        p = _profile(row, [])
        assert "Matches: (none)" in to_text(p)
        assert to_json(p)["screens"]["matches"] == []


# ---------------------------------------------------------------------------
# R5e — single-row screen membership == full-frame membership
# ---------------------------------------------------------------------------

class TestScreenMembership:
    def _frame(self, row):
        """Small universe around `row` exercising screen predicates."""
        other = _row_dict(
            ticker="X", composite_score=30.0, data_quality_score=20.0,
            confidence_multiplier=0.0, quality_status="POOR",
            risk_status="CRITICAL", quality_trend="DETERIORATING",
            fundamental_momentum=-8.0, quadrant="LOW_QUALITY_DETERIORATING",
            best_in_peer_group=False, peer_benchmark_reliability="INVALID",
            peer_group="Other", peer_group_rank=pd.NA,
            peer_group_rank_n=pd.NA,
        )
        return pd.DataFrame([_row_dict(), other])

    def test_single_row_membership_equals_full_frame(self, row, engine):
        full = self._frame(row)
        one = full.iloc[[0]]
        full_matches = {
            n for n, r in engine.apply_all(full).items()
            if "DUOL" in set(r.ticker)
        }
        assert set(screen_matches_for(one, engine)) == full_matches

    def test_membership_content(self, engine):
        p = _profile(pd.Series(_row_dict()),
                     screen_matches_for(pd.DataFrame([_row_dict()]), engine))
        # composite 74.1 <75 -> no TOP_QUALITY; MODERATE peer rel + best ->
        # BEST_IN_CLASS; EXCEPTIONAL + IMPROVING -> QUALITY_IMPROVING
        assert p.screen_matches == ["BEST_IN_CLASS", "QUALITY_IMPROVING"]


# ---------------------------------------------------------------------------
# R5f — text format
# ---------------------------------------------------------------------------

class TestTextFormat:
    def test_section_order_and_labels(self, row):
        t = to_text(_profile(row, ["BEST_IN_CLASS"]))
        order = ["Ticker:", "Date:", "Methodology:", "QUALITY", "FACTORS",
                 "MOMENTUM", "RISK", "CLASSIFICATION", "SCREENS",
                 "EXPLANATION"]
        pos = [t.index(k) for k in order]
        assert pos == sorted(pos)
        assert "Methodology: P1.0" in t
        assert "Sector percentile: 97.5 (rank 2 of 40)" in t
        assert "Matches: BEST_IN_CLASS" in t

    def test_no_nan_leaks(self, row):
        row = row.copy()
        row["slope"] = np.nan
        t = to_text(_profile(row))
        assert "nan" not in t.lower()
        assert "Slope: N/A" in t


# ---------------------------------------------------------------------------
# R5g — JSON native-type contract
# ---------------------------------------------------------------------------

class TestJsonFormat:
    def test_json_roundtrip_native_scalars(self, row):
        p = _profile(row, ["BEST_IN_CLASS"])
        j = to_json(p)
        s = json.dumps(j)  # no custom encoder
        back = json.loads(s)
        assert back["analysis_date"] == "2026-08-29"
        assert back["methodology_version"] == "P1.0"
        assert isinstance(back["quality"]["sector_rank"], int)
        assert isinstance(back["quality"]["sector_percentile"], float)
        assert "NaN" not in s

    def test_missing_values_are_null(self, row):
        row = row.copy()
        row["peer_group"] = "Unknown"
        row["peer_group_rank"] = pd.NA
        row["peer_group_rank_n"] = pd.NA
        row["peer_benchmark_reliability"] = "INVALID"
        j = to_json(_profile(row))
        assert j["quality"]["peer_rank"] is None
        assert j["quality"]["peer_rank_n"] is None
        assert j["quality"]["peer_percentile"] is None


# ---------------------------------------------------------------------------
# R5h — explanation source: persisted verbatim, fail fast, no recompute
# ---------------------------------------------------------------------------

class TestExplanation:
    def test_verbatim(self, row):
        p = _profile(row)
        assert p.why_good == ("High revenue growth; "
                              "Strong profitability (score 92.3)")

    def test_absent_column_raises(self, row):
        row = row.drop(labels=["why_good"])
        with pytest.raises(KeyError, match="why_good"):
            _profile(row)

    def test_null_value_raises(self, row):
        row = row.copy()
        row["why_bad"] = None
        with pytest.raises(ValueError, match="why_bad"):
            _profile(row)

    def test_empty_string_renders_none(self, row):
        row = row.copy()
        row["why_good"] = ""
        t = to_text(_profile(row))
        assert "Why good: (none)" in t
        assert to_json(_profile(row))["explanation"]["why_good"] == ""

    def test_no_explain_recompute_path(self, row, monkeypatch):
        from stock_fundamental.ranking import explain
        monkeypatch.setattr(
            explain, "add_explanation_columns",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
        _profile(row)  # must not touch explain.py


# ---------------------------------------------------------------------------
# R5j — no mutation; stored methodology echoed
# ---------------------------------------------------------------------------

class TestNoMethodologyChange:
    def test_input_row_unmodified(self, row):
        snapshot = row.copy(deep=True)
        p = _profile(row, ["BEST_IN_CLASS"])
        to_text(p)
        to_json(p)
        pd.testing.assert_series_equal(row, snapshot)

    def test_methodology_version_echoed_not_constant(self, row):
        row = row.copy()
        row["methodology_version"] = "SENTINEL_9"
        p = _profile(row)
        assert "Methodology: SENTINEL_9" in to_text(p)
        assert to_json(p)["methodology_version"] == "SENTINEL_9"


# ---------------------------------------------------------------------------
# R5i — CLI end-to-end (temp DuckDB + patched config)
# ---------------------------------------------------------------------------

def _seed_cli(df, tmp_path, monkeypatch):
    from stock_fundamental.config.loader import load_app_config
    from stock_fundamental.ranking.scorer import store_ranking
    from stock_fundamental.storage.duckdb import DuckDBManager
    from stock_fundamental import cli

    db_path = tmp_path / "t.duckdb"
    out_dir = tmp_path / "out"
    db = DuckDBManager(db_path)
    store_ranking(db, df, date(2026, 8, 29))
    db.close()

    app = load_app_config().model_copy(
        update={"storage": load_app_config().storage.model_copy(
            update={"database": db_path, "output_directory": out_dir})})
    monkeypatch.setattr(cli, "load_app_config", lambda: app)
    return out_dir


class TestCli:
    def _frame(self):
        return pd.DataFrame([_row_dict()]).assign(
            analysis_date=date(2026, 8, 29))

    def test_text_writes_file_and_prints(self, tmp_path, monkeypatch, capsys):
        from stock_fundamental import cli

        out_dir = _seed_cli(self._frame(), tmp_path, monkeypatch)
        rc = cli.main(
            ["stock-profile", "--ticker", "DUOL", "--date", "2026-08-29"])
        assert rc == 0
        path = out_dir / "stock_profile_DUOL_2026-08-29.txt"
        assert path.exists()
        out = capsys.readouterr().out
        assert "QUALITY" in out and "Methodology: P1.0" in out
        assert path.read_text() == out.split("stock-profile: written")[0].rstrip()

    def test_json_stdout_pure(self, tmp_path, monkeypatch, capsys):
        from stock_fundamental import cli

        out_dir = _seed_cli(self._frame(), tmp_path, monkeypatch)
        rc = cli.main(["stock-profile", "--ticker", "duol",
                       "--date", "2026-08-29", "--format", "json"])
        assert rc == 0
        cap = capsys.readouterr()
        doc = json.loads(cap.out)  # stdout parses directly (AC14)
        assert doc["ticker"] == "DUOL"
        assert "written to" not in cap.out.lower()
        assert "written to" in cap.err.lower()
        assert (out_dir / "stock_profile_DUOL_2026-08-29.json").exists()

    def test_unknown_ticker_exit_1_no_file(self, tmp_path, monkeypatch):
        from stock_fundamental import cli

        out_dir = _seed_cli(self._frame(), tmp_path, monkeypatch)
        rc = cli.main(["stock-profile", "--ticker", "NOPE",
                       "--date", "2026-08-29"])
        assert rc == 1
        assert not list(out_dir.glob("stock_profile_NOPE*"))


# ---------------------------------------------------------------------------
# P3.4 — VALUATION profile block: persisted-state dimension selection (R3)
# ---------------------------------------------------------------------------

def _val_payload_row(**over):
    """Evaluated PARTIAL row: peer_group family populated for pe_ttm."""
    d = _row_dict(
        market_cap=np.float64(2.1e9),
        enterprise_value=np.float64(2.5e9),
        pe_ttm=np.float64(21.0),
        pe_ttm_peer_group_median=np.float64(25.0),
        pe_ttm_peer_group_percentile=np.float64(62.0),
        pe_ttm_peer_group_observation_n=np.int64(12),
        pe_ttm_peer_group_reliability="STRONG",
        pe_ttm_peer_group_level="PEER_GROUP",
        pe_ttm_peer_group_group="Education Tech",
        fcf_yield=np.float64(0.041),
        fcf_yield_peer_group_level="NONE",
        fcf_yield_peer_group_group="Unknown",
        fcf_yield_peer_group_reliability="INVALID",
        fcf_yield_peer_group_observation_n=np.int64(3),
        valuation_score=np.float64(62.0),
        valuation_metric_coverage=np.float64(0.55),
        valuation_metric_count=np.int64(6),
        valuation_status="PARTIAL",
        valuation_missing_reasons='{"peg": "MISSING_DENOMINATOR"}',
        valuation_relative_reasons=(
            '{"ev_sales_peer_group": "INSUFFICIENT_BENCHMARK"}'),
    )
    d.update(over)
    return pd.Series(d)


class TestValuationBlock:
    def test_json_exposes_populated_family(self):
        p = _profile(_val_payload_row())
        doc = to_json(p)
        v = doc["valuation"]
        assert v["status"] == "PARTIAL"
        assert v["score"] == pytest.approx(62.0)
        assert v["coverage"] == pytest.approx(0.55)
        assert v["metric_count"] == 6
        assert v["market_cap"] == pytest.approx(2.1e9)
        assert v["enterprise_value"] == pytest.approx(2.5e9)
        pe = v["metrics"]["pe_ttm"]
        assert pe["value"] == pytest.approx(21.0)
        assert pe["cheap_percentile"] == pytest.approx(62.0)
        assert pe["reliability"] == "STRONG"
        assert pe["dimension"] == "peer_group"
        assert pe["group"] == "Education Tech"
        # NONE level: family populated but unusable — INVALID reliability.
        fcf = v["metrics"]["fcf_yield"]
        assert fcf["reliability"] == "INVALID"
        assert fcf["group"] == "Unknown"
        assert v["missing_reasons"] == {"peg": "MISSING_DENOMINATOR"}
        assert v["relative_reasons"] == {
            "ev_sales_peer_group": "INSUFFICIENT_BENCHMARK"}

    def test_skipped_row_renders_nulls(self, row):
        # Fixture default: every valuation field NULL (skipped/legacy).
        p = _profile(row)
        doc = to_json(p)
        v = doc["valuation"]
        assert v["status"] is None and v["score"] is None
        assert v["market_cap"] is None
        for entry in v["metrics"].values():
            assert entry["value"] is None
            assert entry["cheap_percentile"] is None
            assert entry["reliability"] is None
            assert entry["dimension"] is None
        assert v["missing_reasons"] is None
        assert v["relative_reasons"] is None

    def test_dimension_derived_from_row_not_config(self):
        # Industry family populated on the persisted row even though the
        # shipped config declares peer_group — historical rows must not be
        # redirected by current config (spec v3 R3).
        r = _val_payload_row(
            pe_ttm_peer_group_level=None,
            pe_ttm_peer_group_percentile=None,
            pe_ttm_peer_group_observation_n=None,
            pe_ttm_peer_group_reliability=None,
            pe_ttm_peer_group_group=None,
            pe_ttm_peer_group_median=None,
            pe_ttm_industry_level="INDUSTRY",
            pe_ttm_industry_percentile=np.float64(71.0),
            pe_ttm_industry_observation_n=np.int64(30),
            pe_ttm_industry_reliability="GOOD",
            pe_ttm_industry_group="Software",
            pe_ttm_industry_median=np.float64(30.0),
        )
        pe = to_json(_profile(r))["valuation"]["metrics"]["pe_ttm"]
        assert pe["dimension"] == "industry"
        assert pe["cheap_percentile"] == pytest.approx(71.0)
        assert pe["reliability"] == "GOOD"
        assert pe["group"] == "Software"

    def test_both_families_populated_fails(self):
        r = _val_payload_row(pe_ttm_industry_level="INDUSTRY")
        with pytest.raises(ValueError, match="both.*dimension families"):
            _profile(r)

    def test_unavailable_evaluated_row_keeps_values(self):
        # UNAVAILABLE = score NULL but absolute values/percentiles persist.
        r = _val_payload_row(valuation_status="UNAVAILABLE",
                             valuation_score=None)
        doc = to_json(_profile(r))
        assert doc["valuation"]["status"] == "UNAVAILABLE"
        assert doc["valuation"]["score"] is None
        pe = doc["valuation"]["metrics"]["pe_ttm"]
        assert pe["value"] == pytest.approx(21.0)
        assert pe["cheap_percentile"] == pytest.approx(62.0)

    def test_grouped_row_unparseable_reliability_fails(self):
        r = _val_payload_row(pe_ttm_peer_group_reliability="KINDA_GOOD")
        with pytest.raises(ValueError):
            _profile(r)

    def test_absent_valuation_columns_keyerror(self, row):
        bad = row.drop(index=["valuation_status"])
        with pytest.raises(KeyError):
            _profile(bad)

    def test_bad_missing_reasons_payload_fails(self):
        r = _val_payload_row(valuation_missing_reasons='{"peg": "BOGUS"}')
        with pytest.raises(ValueError):
            to_json(_profile(r))

    def test_text_block(self):
        text = to_text(_profile(_val_payload_row()))
        assert "VALUATION" in text
        assert "Status: PARTIAL" in text
        assert "pe_ttm:" in text
        assert "cheap_pct" in text

    def test_text_block_null_row(self, row):
        text = to_text(_profile(row))
        assert "VALUATION" in text
        assert "Status: N/A" in text

    def test_value_trap_in_derived_membership(self, engine):
        # Derived membership channel: a fully-qualifying row lists
        # VALUE_TRAP in screens (no new reason vocabulary).
        r = _row_dict(
            quality_status="EXCEPTIONAL",
            quality_trend="DETERIORATING",
            fcf_yield_peer_group_percentile=np.float64(80.0),
            fcf_yield_peer_group_observation_n=np.int64(10),
            peer_benchmark_reliability="MODERATE",
        )
        matches = screen_matches_for(pd.DataFrame([r]), engine)
        assert "VALUE_TRAP" in matches
