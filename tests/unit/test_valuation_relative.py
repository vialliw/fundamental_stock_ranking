"""P3.3 relative-valuation tests — fake frames; no network, no live DB."""
from __future__ import annotations

import pandas as pd
import pytest

from stock_fundamental.config.models import (
    BenchmarkReliabilityBandsConfig,
    ValuationConfig,
    ValuationMetricConfig,
)
from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.valuation import reasons as R
from stock_fundamental.valuation.canonical import canonical_json
from stock_fundamental.valuation.relative import (
    RELATIVE_COLUMNS,
    _empty_relative,
    add_valuation_relatives,
)

_BANDS = BenchmarkReliabilityBandsConfig()
_MIN_OBS = 5
_MIN_COV = 0.5


def _metrics_cfg(**overrides) -> dict[str, ValuationMetricConfig]:
    cfg = {}
    for m in R.RELATIVE_METRIC_NAMES:
        direction = (
            "higher_is_cheaper" if m == "fcf_yield" else "lower_is_cheaper"
        )
        cfg[m] = ValuationMetricConfig(
            direction=overrides.get(f"{m}.direction", direction),
            weight=overrides.get(f"{m}.weight", 1.0),
            dimension=overrides.get(f"{m}.dimension", "peer_group"),
        )
    return cfg


def _valuation_config(**kw) -> ValuationConfig:
    base = dict(
        price_source="yfinance",
        issuer_classes_path="config/issuer_classes.yaml",
        metrics=_metrics_cfg(),
    )
    base.update(kw)
    return ValuationConfig(**base)


def _frame(rows: list[dict]) -> pd.DataFrame:
    """Merged results frame: defaults evaluated + all metrics NULL."""
    recs = []
    for r in rows:
        rec = {"valuation_evaluated": True}
        for m in R.RELATIVE_METRIC_NAMES:
            rec[m] = None
        rec.update(r)
        recs.append(rec)
    return pd.DataFrame(recs)


def _rel(df: pd.DataFrame, metrics=None, min_obs=_MIN_OBS, min_cov=_MIN_COV):
    return add_valuation_relatives(
        df, metrics or _metrics_cfg(), _BANDS, min_obs, min_cov
    )


class TestRelativeConfig:
    def test_frozen_key_set_missing(self):
        metrics = _metrics_cfg()
        del metrics["peg"]
        with pytest.raises(ValueError, match="exactly"):
            _valuation_config(metrics=metrics)

    def test_frozen_key_set_extra(self):
        metrics = _metrics_cfg()
        metrics["market_cap"] = ValuationMetricConfig(
            direction="lower_is_cheaper", weight=1.0, dimension="peer_group"
        )
        with pytest.raises(ValueError, match="exactly"):
            _valuation_config(metrics=metrics)

    def test_bad_direction(self):
        with pytest.raises(ValueError):
            _valuation_config(
                metrics=_metrics_cfg(**{"pe_ttm.direction": "sideways"})
            )

    def test_bad_dimension(self):
        with pytest.raises(ValueError):
            _valuation_config(
                metrics=_metrics_cfg(**{"pe_ttm.dimension": "sector"})
            )

    def test_bad_weight(self):
        with pytest.raises(ValueError):
            _valuation_config(metrics=_metrics_cfg(**{"pe_ttm.weight": 0.0}))

    def test_bad_min_coverage(self):
        for bad in (0.0, 1.5):
            with pytest.raises(ValueError):
                _valuation_config(min_coverage=bad)

    def test_bad_min_benchmark_observations(self):
        with pytest.raises(ValueError):
            _valuation_config(min_benchmark_observations=0)

    def test_bad_reliability_name(self):
        with pytest.raises(ValueError):
            _valuation_config(min_reliability_for_value_trap="VERY_STRONG")

    def test_shipped_config_valid(self):
        cfg = _valuation_config()
        assert set(cfg.metrics) == set(R.RELATIVE_METRIC_NAMES)
        assert cfg.min_coverage == 0.5


class TestRelativeReasonsVocabulary:
    def test_absolute_channel_rejects_relative_reasons(self):
        for bad in (R.NO_GROUP, R.INSUFFICIENT_BENCHMARK):
            with pytest.raises(ValueError):
                R.reasons_payload({"pe_ttm": bad})
            with pytest.raises(ValueError):
                R.parse_reasons(canonical_json({"pe_ttm": bad}))

    def test_relative_channel_roundtrip(self):
        payload = R.relative_reasons_payload(
            {
                "pe_ttm_peer_group": R.NO_GROUP,
                "peg_industry": R.INSUFFICIENT_BENCHMARK,
            }
        )
        obj = R.parse_relative_reasons(payload)
        assert obj == {
            "pe_ttm_peer_group": R.NO_GROUP,
            "peg_industry": R.INSUFFICIENT_BENCHMARK,
        }

    def test_relative_channel_rejects_absolute_reason(self):
        with pytest.raises(ValueError):
            R.relative_reasons_payload(
                {"pe_ttm_peer_group": R.MISSING_DENOMINATOR}
            )

    def test_relative_key_validation(self):
        with pytest.raises(ValueError):
            R.relative_reasons_payload(
                {"marketcap_peer_group": R.NO_GROUP}
            )
        with pytest.raises(ValueError):
            R.relative_reasons_payload({"pe_ttm_sector": R.NO_GROUP})


class TestRelativePercentiles:
    def test_lower_is_cheaper_orientation(self):
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A", "pe_ttm": v}
                for i, v in enumerate((5, 10, 15, 20, 25, 30, 35))
            ]
        )
        out = _rel(df)
        col = out.set_index("ticker")["pe_ttm_peer_group_percentile"]
        # n=7: cheapest (pe=5) -> 100 - 100/7 (SF5: not literal 100)
        assert col["T0"] == pytest.approx(100 - 100 / 7)
        assert col["T6"] == pytest.approx(0.0)
        assert col.is_monotonic_decreasing

    def test_higher_is_cheaper_orientation(self):
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A", "fcf_yield": v}
                for i, v in enumerate(
                    (0.10, 0.09, 0.08, 0.07, 0.06, 0.05, 0.04)
                )
            ]
        )
        out = _rel(df)
        col = out.set_index("ticker")["fcf_yield_peer_group_percentile"]
        assert col["T0"] == pytest.approx(100.0)
        assert col["T6"] == pytest.approx(100 / 7)

    def test_exact_formula_and_ties(self):
        df = _frame(
            [
                {"ticker": t, "peer_group": "G", "pe_ttm": v}
                for t, v in (
                    ("A", 10.0), ("B", 10.0), ("C", 20.0),
                    ("D", 30.0), ("E", 40.0),
                )
            ]
        )
        out = _rel(df)
        col = out.set_index("ticker")["pe_ttm_peer_group_percentile"]
        # average-rank pct for the tied pair = 1.5/5*100=30 -> cheap 70
        assert col["A"] == col["B"] == pytest.approx(70.0)
        assert col["E"] == pytest.approx(0.0)

    def test_sufficiency_gate(self):
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A", "pe_ttm": float(i)}
                for i in range(1, 5)  # 4 members < min_obs=5
            ]
        )
        out = _rel(df)
        assert out["pe_ttm_peer_group_percentile"].isna().all()
        assert (out["pe_ttm_peer_group_observation_n"] == 4).all()
        reasons = out["valuation_relative_reasons"].map(
            R.parse_relative_reasons
        )
        assert reasons.map(lambda d: d.get("pe_ttm_peer_group")).eq(
            R.INSUFFICIENT_BENCHMARK
        ).all()

    def test_at_threshold_computes(self):
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A", "pe_ttm": float(i)}
                for i in range(1, 6)  # exactly 5 members
            ]
        )
        out = _rel(df)
        assert out["pe_ttm_peer_group_percentile"].notna().all()

    def test_no_group_precedence(self):
        # Unknown dimension -> NO_GROUP even when obs_n would be < min
        df = _frame(
            [{"ticker": "T0", "peer_group": "Unknown", "pe_ttm": 9.0}]
            + [
                {"ticker": f"T{i}", "peer_group": "A", "pe_ttm": float(i)}
                for i in range(1, 6)
            ]
        )
        out = _rel(df)
        row = out.set_index("ticker").loc["T0"]
        assert pd.isna(row["pe_ttm_peer_group_percentile"])
        assert row["pe_ttm_peer_group_level"] == "NONE"
        assert pd.isna(row["pe_ttm_peer_group_observation_n"])
        reasons = R.parse_relative_reasons(row["valuation_relative_reasons"])
        assert reasons["pe_ttm_peer_group"] == R.NO_GROUP

    def test_reasons_disjoint_from_missing_channel(self):
        # metric NULL -> absent from relative reasons (absolute channel
        # documents it); metric valid + gated -> present
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A",
                 "pe_ttm": float(i) if i < 4 else None,
                 "ev_sales": float(i)}
                for i in range(6)
            ]
        )
        out = _rel(df)
        for _, row in out.iterrows():
            rr = R.parse_relative_reasons(row["valuation_relative_reasons"])
            if pd.isna(row["pe_ttm"]):
                assert "pe_ttm_peer_group" not in rr
            else:
                assert "pe_ttm_peer_group" in rr

    def test_reliability_bands_boundaries(self):
        # obs_n=4 -> LOW; 7 -> MODERATE; 15 -> GOOD; 25 -> STRONG
        for n, expected in (
            (4, "LOW"), (7, "MODERATE"), (15, "GOOD"), (25, "STRONG")
        ):
            df = _frame(
                [
                    {"ticker": f"T{i}", "peer_group": "A",
                     "pe_ttm": float(i)}
                    for i in range(n)
                ]
            )
            out = _rel(df)
            assert (
                out["pe_ttm_peer_group_reliability"] == expected
            ).all(), n

    def test_reliability_on_observation_not_population(self):
        # 25 members, only 4 valid -> obs_n=4 -> LOW + gated NULL pct
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A",
                 "pe_ttm": float(i) if i < 4 else None}
                for i in range(25)
            ]
        )
        out = _rel(df)
        assert (out["pe_ttm_peer_group_observation_n"] == 4).all()
        assert (out["pe_ttm_peer_group_reliability"] == "LOW").all()
        assert out["pe_ttm_peer_group_percentile"].isna().all()

    def test_median_exact(self):
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A", "pe_ttm": v}
                for i, v in enumerate((3.0, 9.0, 21.0, 12.0, 15.0))
            ]
        )
        out = _rel(df)
        assert (out["pe_ttm_peer_group_median"] == 12.0).all()
        df2 = _frame([{"ticker": "T0", "peer_group": None, "pe_ttm": 5.0}])
        out2 = _rel(df2)
        assert pd.isna(out2["pe_ttm_peer_group_median"].iloc[0])


class TestRelativeScore:
    def test_weighted_mean(self):
        metrics = _metrics_cfg(**{"pe_ttm.weight": 2.0})
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A",
                 "pe_ttm": 10.0 * (i + 1), "ev_sales": float(i + 1),
                 "p_fcf": float(i + 1), "ev_ebitda": float(i + 1),
                 "fcf_yield": 0.01 * (i + 1), "peg": float(i + 1)}
                for i in range(6)
            ]
        )
        out = _rel(df, metrics=metrics)
        row = out.iloc[0]
        pcts = [
            row[f"{m}_peer_group_percentile"]
            for m in R.RELATIVE_METRIC_NAMES
        ]
        expected = (2.0 * pcts[0] + sum(pcts[1:])) / 7.0
        assert row["valuation_score"] == pytest.approx(expected)

    def test_insufficient_excluded_but_counted(self):
        # metric valid but gated: +1 to metric_count, +0 to coverage
        # weight and score support (MF2 semantics)
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A",
                 "pe_ttm": float(i + 1), "ev_sales": float(i + 1),
                 "p_fcf": float(i + 1), "ev_ebitda": float(i + 1),
                 "fcf_yield": 0.01 * (i + 1), "peg": float(i + 1)}
                for i in range(4)
            ]
        )
        # group A has 4 members -> every metric gated (obs_n=4 < 5)
        out = _rel(df)
        row = out.iloc[0]
        assert row["valuation_metric_count"] == 6
        assert row["valuation_metric_coverage"] == 0.0
        assert pd.isna(row["valuation_score"])
        assert row["valuation_status"] == "UNAVAILABLE"

    def test_coverage_null_below_min(self):
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A",
                 "pe_ttm": float(i + 1), "ev_sales": float(i + 1)}
                for i in range(6)
            ]
        )
        out = _rel(df)
        assert out["valuation_metric_coverage"].iloc[0] == pytest.approx(
            2 / 6
        )
        assert out["valuation_score"].isna().all()
        assert (out["valuation_status"] == "UNAVAILABLE").all()

    def test_coverage_not_scaled_into_score(self):
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A",
                 "pe_ttm": float(i + 1), "ev_sales": float(i + 1),
                 "p_fcf": float(i + 1)}
                for i in range(6)
            ]
        )
        out = _rel(df, min_cov=0.4)
        row = out.iloc[0]
        pcts = [
            row["pe_ttm_peer_group_percentile"],
            row["ev_sales_peer_group_percentile"],
            row["p_fcf_peer_group_percentile"],
        ]
        assert row["valuation_score"] == pytest.approx(sum(pcts) / 3)
        assert row["valuation_metric_coverage"] == pytest.approx(0.5)

    def test_status_transitions(self):
        full = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A",
                 "pe_ttm": float(i + 1), "ev_sales": float(i + 1),
                 "p_fcf": float(i + 1), "ev_ebitda": float(i + 1),
                 "fcf_yield": 0.01 * (i + 1), "peg": float(i + 1)}
                for i in range(6)
            ]
        )
        assert (_rel(full)["valuation_status"] == "OK").all()
        partial = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A",
                 "pe_ttm": float(i + 1), "ev_sales": float(i + 1),
                 "p_fcf": float(i + 1)}
                for i in range(6)
            ]
        )
        assert (_rel(partial, min_cov=0.4)["valuation_status"] == "PARTIAL").all()
        unav = _frame([{"ticker": "T0", "peer_group": "A", "pe_ttm": 1.0}])
        assert _rel(unav)["valuation_status"].iloc[0] == "UNAVAILABLE"

    def test_skipped_rows_null(self):
        df = _frame(
            [{"ticker": "T0", "peer_group": "A",
              "valuation_evaluated": False}]
        )
        out = _rel(df)
        row = out.iloc[0]
        assert pd.isna(row["valuation_score"])
        assert pd.isna(row["valuation_metric_count"])
        assert pd.isna(row["valuation_status"])
        assert pd.isna(row["valuation_relative_reasons"])

    def test_no_cross_dimension_fallback(self):
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A", "industry": "I",
                 "pe_ttm": float(i + 1)}
                for i in range(4)
            ]
        )
        out = _rel(df)
        assert out["pe_ttm_peer_group_percentile"].isna().all()
        assert out["pe_ttm_industry_percentile"].isna().all()
        assert out["pe_ttm_industry_median"].isna().all()
        reasons = out["valuation_relative_reasons"].map(
            R.parse_relative_reasons
        )
        assert reasons.map(
            lambda d: d.get("pe_ttm_peer_group")
        ).eq(R.INSUFFICIENT_BENCHMARK).all()
        assert "pe_ttm_industry" not in reasons.iloc[0]

    def test_industry_dimension_populated_when_declared(self):
        metrics = _metrics_cfg(**{"pe_ttm.dimension": "industry"})
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A", "industry": "I",
                 "pe_ttm": float(i + 1)}
                for i in range(6)
            ]
        )
        out = _rel(df, metrics=metrics)
        assert out["pe_ttm_industry_percentile"].notna().all()
        assert out["pe_ttm_peer_group_percentile"].isna().all()

    def test_non_mutation(self):
        df = _frame(
            [
                {"ticker": "A", "peer_group": "G", "pe_ttm": 1.0,
                 "composite_score": 88.5, "rank": 1},
                {"ticker": "B", "peer_group": "G", "pe_ttm": 2.0,
                 "composite_score": 71.0, "rank": 2},
            ]
        )
        pre = df.copy(deep=True)
        out = _rel(df)
        for col in pre.columns:
            assert out[col].reset_index(drop=True).equals(
                pre[col].reset_index(drop=True)
            ), col

    def test_determinism_row_order(self):
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A",
                 "pe_ttm": float(i + 1)}
                for i in range(8)
            ]
        )
        out1 = _rel(df)
        out2 = _rel(df.sample(frac=1.0, random_state=7))
        for col in RELATIVE_COLUMNS:
            s1 = out1.set_index("ticker")[col].astype(str).sort_index()
            s2 = out2.set_index("ticker")[col].astype(str).sort_index()
            assert s1.equals(s2), col

    def test_empty_relative_emits_full_null_set(self):
        df = _frame([{"ticker": "T0", "peer_group": "A"}])
        out = _empty_relative(df)
        for col in RELATIVE_COLUMNS:
            assert out[col].isna().all(), col

    def test_reasons_json_canonical_and_empty_clean(self):
        df = _frame(
            [
                {"ticker": f"T{i}", "peer_group": "A",
                 "pe_ttm": float(i + 1), "ev_sales": float(i + 1),
                 "p_fcf": float(i + 1), "ev_ebitda": float(i + 1),
                 "fcf_yield": 0.01 * (i + 1), "peg": float(i + 1)}
                for i in range(6)
            ]
        )
        out = _rel(df)
        assert (out["valuation_relative_reasons"] == "{}").all()


class TestRelativeSchema:
    def test_both_dimension_families_declared(self, tmp_path):
        db = DuckDBManager(tmp_path / "s.duckdb")
        cols = {
            r["column_name"]
            for r in db.query_df(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name='ranking_results'"
            ).to_dict("records")
        }
        for col in RELATIVE_COLUMNS:
            assert col in cols, col
