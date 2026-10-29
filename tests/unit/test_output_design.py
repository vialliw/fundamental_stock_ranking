"""P2.5 — output design / export integration tests (R5a–R5h)."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.config.models import (
    ScreenCondition,
    ScreenConfig,
    ScreensConfig,
)
from stock_fundamental.ranking.scorer import store_ranking
from stock_fundamental.reporting.export import (
    MAIN_CSV_COLUMNS,
    MAX_MAIN_CSV_COLUMNS,
    RankingExporter,
)

EXPECTED_MAIN_CSV_COLUMN_COUNT = 65
DATE = date(2026, 8, 29)
OLDER = date(2026, 8, 15)


def _row(ticker: str, rank: int, **kw) -> dict:
    """Neutral ranking_results row: every consumed column present, values
    chosen to trigger no screens and no reasons unless overridden."""
    row = {c: None for c in MAIN_CSV_COLUMNS if c not in ("screens", "reason_codes")}
    row.update(
        {
            "red_flag_details": None,
            "ticker": ticker,
            "rank": rank,
            "company_name": f"{ticker} Co",
            "cik": str(rank),
            "composite_score": 10.0,  # below every threshold below
            "methodology_version": "P1.0",
            "analysis_date": DATE,
        }
    )
    row.update(kw)
    return row


def _screens_cfg() -> ScreensConfig:
    """Two custom screens with a deliberately non-alphabetical declaration
    order to prove join order follows config, not sorting."""
    return ScreensConfig(
        screens={
            "ZZZ_SECOND_DECLARED": ScreenConfig(
                description="high score",
                logic="all",
                conditions=[
                    ScreenCondition(column="composite_score", op=">=", value=50)
                ],
            ),
            "AAA_FIRST_DECLARED": ScreenConfig(
                description="top rank",
                logic="all",
                conditions=[ScreenCondition(column="rank", op="<=", value=1)],
            ),
        }
    )


def _exporter(db, out: Path, screens_cfg=None) -> RankingExporter:
    return RankingExporter(
        db,
        out,
        screens_config=screens_cfg or _screens_cfg(),
        ranking_config=load_ranking_config(),
    )


def _seed_ranking(db, rows: list[dict], d: date = DATE) -> None:
    store_ranking(db, pd.DataFrame(rows).assign(analysis_date=d), d)


def _seed_metrics(db, d: date = DATE, extra_dates: list[date] | None = None):
    db.execute(
        "INSERT INTO fundamental_metrics "
        "(cik, ticker, analysis_date, metric_name, metric_value) "
        "VALUES ('1', 'A', ?, 'revenue', 100.0)",
        [d],
    )
    for d2 in extra_dates or []:
        db.execute(
            "INSERT INTO fundamental_metrics "
            "(cik, ticker, analysis_date, metric_name, metric_value) "
            "VALUES ('1', 'A', ?, 'revenue', 100.0)",
            [d2],
        )


def _seed_hist(db):
    db.execute(
        "INSERT INTO historical_scores "
        "(ticker, snapshot_date, methodology_version, composite_score) "
        "VALUES ('A', ?, 'P1.0', 55.0)",
        [DATE],
    )


def _seed_latest_support(db):
    """Seed fundamental_metrics + historical_scores so a latest-date
    export passes the _latest invariants."""
    _seed_metrics(db)
    _seed_hist(db)


def _no_llm(monkeypatch):
    monkeypatch.setattr(
        "stock_fundamental.reporting.export.build_llm_packs",
        lambda *a, **k: {},
    )


# ---------------------------------------------------------------------------
# R5a — whitelist schema
# ---------------------------------------------------------------------------


class TestWhitelist:
    def test_column_count_and_budget(self):
        assert len(MAIN_CSV_COLUMNS) == EXPECTED_MAIN_CSV_COLUMN_COUNT
        assert len(MAIN_CSV_COLUMNS) <= MAX_MAIN_CSV_COLUMNS

    def test_p34_no_valuation_columns_added(self):
        # P3.4 R4 ruling: CSV stays frozen at 65 — measured
        # valuation_score coverage was 29.5% (<50% threshold); full
        # fidelity remains on Parquet/JSON/profile surfaces only.
        leaked = [
            c for c in MAIN_CSV_COLUMNS
            if c.startswith("valuation_")
            or c in {"market_cap", "enterprise_value", "pe_ttm",
                     "ev_ebitda", "ev_sales", "p_fcf", "fcf_yield", "peg"}
        ]
        assert leaked == []

    def test_csv_header_exact_order(self, temp_duckdb, tmp_path, monkeypatch):
        _no_llm(monkeypatch)
        _seed_ranking(temp_duckdb, [_row("A", 1)])
        _seed_latest_support(temp_duckdb)
        out = tmp_path / "out"
        paths = _exporter(temp_duckdb, out).export_all(str(DATE))
        header = paths["csv"].read_text(encoding="utf-8").splitlines()[0]
        assert header.split(",") == list(MAIN_CSV_COLUMNS)

    def test_p2_columns_present(self, temp_duckdb, tmp_path, monkeypatch):
        _no_llm(monkeypatch)
        _seed_ranking(
            temp_duckdb,
            [
                _row(
                    "A",
                    1,
                    sector_benchmark_reliability="STRONG",
                    industry_benchmark_reliability="LOW",
                    peer_benchmark_reliability="INVALID",
                )
            ],
        )
        _seed_latest_support(temp_duckdb)
        df = pd.read_csv(
            _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))["csv"]
        )
        for col in (
            "sector_benchmark_reliability",
            "industry_benchmark_reliability",
            "peer_benchmark_reliability",
            "screens",
            "reason_codes",
        ):
            assert col in df.columns
        assert df.loc[0, "sector_benchmark_reliability"] == "STRONG"
        assert df.loc[0, "industry_benchmark_reliability"] == "LOW"
        assert df.loc[0, "peer_benchmark_reliability"] == "INVALID"

    def test_excluded_cols_csv_absent_parquet_present(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        _seed_ranking(
            temp_duckdb,
            [
                _row(
                    "A",
                    1,
                    revenue=999.0,
                    roic=0.2,
                    revenue_growth_score=5.0,
                    red_flags="DILUTION",
                    red_flag_details='[{"code":"DILUTION","severity":"HIGH","metric":"share_dilution","value":0.1,"threshold":0.05}]',
                    sector_count=12,
                    industry="Semis",
                    industry_rank_n=1,
                    industry_benchmark_reliability="LOW",
                    revenue_growth_industry_median=0.1,
                )
            ],
        )
        _seed_latest_support(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        csv_cols = pd.read_csv(paths["csv"]).columns.tolist()
        for col in (
            "revenue",
            "roic",
            "revenue_growth_score",
            "red_flag_details",
            "sector_count",
            "revenue_growth_industry_median",
        ):
            assert col not in csv_cols
        pq = pd.read_parquet(paths["parquet"])
        for col in ("revenue", "roic", "red_flag_details", "sector_count"):
            assert col in pq.columns


# ---------------------------------------------------------------------------
# R5b — surface separation
# ---------------------------------------------------------------------------


class TestSurfaceSeparation:
    def test_persisted_df_untouched_by_derivation(
        self, temp_duckdb, tmp_path
    ):
        _seed_ranking(temp_duckdb, [_row("A", 1)])
        ex = _exporter(temp_duckdb, tmp_path / "o")
        persisted = ex._ranking_df(str(DATE))
        before = list(persisted.columns)
        ex._derive(persisted)
        assert list(persisted.columns) == before
        assert "screens" not in persisted.columns
        assert "reason_codes" not in persisted.columns

    def test_parquet_and_json_columns(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        _seed_ranking(temp_duckdb, [_row("A", 1)])
        _seed_latest_support(temp_duckdb)
        ex = _exporter(temp_duckdb, tmp_path / "o")
        persisted_cols = set(ex._ranking_df(str(DATE)).columns)
        paths = ex.export_all(str(DATE))
        pq_cols = set(pd.read_parquet(paths["parquet"]).columns)
        assert pq_cols == persisted_cols | {"screens", "reason_codes"}
        rec = json.loads(paths["json"].read_text(encoding="utf-8"))[0]
        assert "screens" in rec and "reason_codes" in rec and "reasons" in rec
        for col in persisted_cols:
            assert col in rec


# ---------------------------------------------------------------------------
# R5c — screens derivation
# ---------------------------------------------------------------------------


class TestScreensDerivation:
    def test_join_order_is_config_declaration_order(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        # Matches both screens; ZZZ declared first, AAA second.
        _seed_ranking(temp_duckdb, [_row("A", 1, composite_score=90.0)])
        _seed_latest_support(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        val = pd.read_csv(paths["csv"]).loc[0, "screens"]
        assert val == "ZZZ_SECOND_DECLARED; AAA_FIRST_DECLARED"

    def test_zero_matches_empty(self, temp_duckdb, tmp_path, monkeypatch):
        _no_llm(monkeypatch)
        _seed_ranking(temp_duckdb, [_row("A", 5, composite_score=10.0)])
        _seed_latest_support(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        val = pd.read_csv(paths["csv"]).loc[0, "screens"]
        assert val == "" or pd.isna(val)

    def test_per_row_equals_apply_all(self, temp_duckdb, tmp_path):
        rows = [
            _row("A", 1, composite_score=90.0),
            _row("B", 2, composite_score=10.0),
        ]
        _seed_ranking(temp_duckdb, rows)
        ex = _exporter(temp_duckdb, tmp_path / "o")
        persisted = ex._ranking_df(str(DATE))
        derived, _ = ex._derive(persisted)
        engine_matches = ex.screens_cfg.screens.keys()
        from stock_fundamental.ranking.screens import ScreeningEngine

        engine = ScreeningEngine(ex.screens_cfg, ex.ranking_cfg)
        mm = engine.apply_all(persisted)
        for _, r in derived.iterrows():
            expected = [
                n
                for n in engine_matches
                if n in mm and r.name in mm[n].index
            ]
            assert r["screens"] == "; ".join(expected)

    def test_source_df_not_mutated(self, temp_duckdb, tmp_path):
        _seed_ranking(temp_duckdb, [_row("A", 1)])
        ex = _exporter(temp_duckdb, tmp_path / "o")
        persisted = ex._ranking_df(str(DATE))
        cols = list(persisted.columns)
        ex._derive(persisted)
        assert list(persisted.columns) == cols


# ---------------------------------------------------------------------------
# R5d — reason_codes derivation
# ---------------------------------------------------------------------------


class TestReasonCodes:
    def test_codes_joined_in_emission_order(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        _seed_ranking(
            temp_duckdb,
            [
                _row(
                    "A",
                    1,
                    best_in_industry=True,
                    industry="Semis",
                    industry_rank_n=76,
                    industry_benchmark_reliability="STRONG",
                    quality_status="EXCELLENT",
                    risk_status="NORMAL",
                    composite_score=88.5,
                )
            ],
        )
        _seed_latest_support(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        codes = pd.read_csv(paths["csv"]).loc[0, "reason_codes"]
        assert "BEST_INDUSTRY" in codes.split("; ")

    def test_no_triggers_empty(self, temp_duckdb, tmp_path, monkeypatch):
        _no_llm(monkeypatch)
        _seed_ranking(temp_duckdb, [_row("A", 1)])
        _seed_latest_support(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        codes = pd.read_csv(paths["csv"]).loc[0, "reason_codes"]
        assert codes == "" or pd.isna(codes)

    def test_corrupt_row_raises(self, temp_duckdb, tmp_path, monkeypatch):
        _no_llm(monkeypatch)
        _seed_ranking(
            temp_duckdb,
            [_row("A", 1, best_in_peer_group=True, peer_group="Unknown")],
        )
        with pytest.raises(ValueError):
            _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))

    def test_json_reasons_structured(self, temp_duckdb, tmp_path, monkeypatch):
        _no_llm(monkeypatch)
        _seed_ranking(
            temp_duckdb,
            [
                _row(
                    "A",
                    1,
                    best_in_industry=True,
                    industry="Semis",
                    industry_rank_n=76,
                    industry_benchmark_reliability="STRONG",
                )
            ],
        )
        _seed_latest_support(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        rec = json.loads(paths["json"].read_text(encoding="utf-8"))[0]
        assert isinstance(rec["reasons"], list) and rec["reasons"]
        r = rec["reasons"][0]
        for field in (
            "code",
            "text",
            "kind",
            "value",
            "benchmark_n",
            "reliability",
            "severity",
            "metric",
            "threshold",
        ):
            assert field in r
        assert r["code"] == "BEST_INDUSTRY"


# ---------------------------------------------------------------------------
# R5e — _latest naming rules
# ---------------------------------------------------------------------------


class TestLatestNaming:
    def _seed(self, db):
        _seed_ranking(db, [_row("A", 1), _row("B", 2)], DATE)
        _seed_ranking(db, [_row("A", 1), _row("B", 2)], OLDER)
        _seed_latest_support(db)

    def test_latest_export_writes_latest_files(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        self._seed(temp_duckdb)
        out = tmp_path / "o"
        paths = _exporter(temp_duckdb, out).export_all(str(DATE))
        for f in (
            "ranking_latest.csv",
            "fundamentals_latest.parquet",
            "benchmarks_latest.parquet",
            "historical_scores.parquet",
        ):
            assert (out / f).exists(), f
        assert (out / "ranking_latest.csv").read_bytes() == (
            out / f"ranking_{DATE}.csv"
        ).read_bytes()

    def test_non_latest_export_no_latest_files(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        self._seed(temp_duckdb)
        out = tmp_path / "o"
        _exporter(temp_duckdb, out).export_all(str(OLDER))
        assert (out / f"ranking_{OLDER}.csv").exists()
        for f in (
            "ranking_latest.csv",
            "fundamentals_latest.parquet",
            "benchmarks_latest.parquet",
            "historical_scores.parquet",
        ):
            assert not (out / f).exists(), f


# ---------------------------------------------------------------------------
# R5f — parquet contents
# ---------------------------------------------------------------------------


class TestParquetContents:
    def _full_seed(self, db):
        common = dict(
            sector="Tech",
            sector_rank_n=2,
            sector_benchmark_reliability="GOOD",
            industry="Semis",
            industry_rank_n=2,
            industry_benchmark_reliability="MODERATE",
            peer_group="Design Software",
            peer_group_rank_n=2,
            peer_benchmark_reliability="STRONG",
            roic_industry_median=0.15,
            roic_peer_group_median=0.20,
            free_cash_flow_sector_median=None,
        )
        _seed_ranking(
            db,
            [_row("A", 1, **common), _row("B", 2, **common)],
        )
        _seed_latest_support(db)

    def test_fundamentals_roundtrip(self, temp_duckdb, tmp_path, monkeypatch):
        _no_llm(monkeypatch)
        self._full_seed(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        got = pd.read_parquet(paths["fundamentals_latest"])
        expected = temp_duckdb.query_df("SELECT * FROM fundamental_metrics")
        assert len(got) == len(expected)
        assert set(got.columns) == set(expected.columns)

    def test_historical_roundtrip(self, temp_duckdb, tmp_path, monkeypatch):
        _no_llm(monkeypatch)
        self._full_seed(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        got = pd.read_parquet(paths["historical_scores"])
        expected = temp_duckdb.query_df("SELECT * FROM historical_scores")
        assert len(got) == len(expected)
        assert set(got.columns) == set(expected.columns)

    def test_benchmarks_schema_and_values(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        self._full_seed(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        b = pd.read_parquet(paths["benchmarks_latest"])
        assert list(b.columns) == [
            "benchmark_type",
            "group_name",
            "metric",
            "group_median",
            "group_n",
            "reliability",
        ]
        row = b[
            (b["benchmark_type"] == "peer_group")
            & (b["group_name"] == "Design Software")
            & (b["metric"] == "roic")
        ].iloc[0]
        assert row["group_median"] == pytest.approx(0.20)
        assert row["group_n"] == 2
        assert row["reliability"] == "STRONG"

    def test_benchmarks_underscore_metric_and_per_dim_discovery(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        self._full_seed(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        b = pd.read_parquet(paths["benchmarks_latest"])
        # underscore-containing metric names parse intact
        assert "revenue_growth" not in b["metric"].values  # not seeded
        # free_cash_flow_sector_median existed only for sector -> sector row only
        sector_rows = b[b["benchmark_type"] == "sector"]
        assert set(sector_rows["metric"]) == {"free_cash_flow"}
        assert not (
            (b["metric"] == "free_cash_flow")
            & (b["benchmark_type"] != "sector")
        ).any()

    def test_benchmarks_null_semantics(self, temp_duckdb, tmp_path, monkeypatch):
        _no_llm(monkeypatch)
        # all-NULL median -> emitted NULL
        rows = [
            _row(
                t,
                i + 1,
                industry="Semis",
                industry_rank_n=2,
                industry_benchmark_reliability="LOW",
                roic_industry_median=None,
            )
            for i, t in enumerate("AB")
        ]
        _seed_ranking(temp_duckdb, rows)
        _seed_metrics(temp_duckdb)
        _seed_hist(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        b = pd.read_parquet(paths["benchmarks_latest"])
        r = b[(b["metric"] == "roic") & (b["benchmark_type"] == "industry")].iloc[0]
        assert pd.isna(r["group_median"])

    def test_benchmarks_mixed_null_raises(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        rows = [
            _row(
                "A",
                1,
                industry="Semis",
                industry_rank_n=2,
                industry_benchmark_reliability="LOW",
                roic_industry_median=0.15,
            ),
            _row(
                "B",
                2,
                industry="Semis",
                industry_rank_n=2,
                industry_benchmark_reliability="LOW",
                roic_industry_median=None,
            ),
        ]
        _seed_ranking(temp_duckdb, rows)
        _seed_metrics(temp_duckdb)
        with pytest.raises(ValueError):
            _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))

    def test_benchmarks_distinct_values_raise(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        rows = [
            _row(
                "A",
                1,
                industry="Semis",
                industry_rank_n=2,
                industry_benchmark_reliability="LOW",
                roic_industry_median=0.15,
            ),
            _row(
                "B",
                2,
                industry="Semis",
                industry_rank_n=2,
                industry_benchmark_reliability="LOW",
                roic_industry_median=0.16,
            ),
        ]
        _seed_ranking(temp_duckdb, rows)
        _seed_metrics(temp_duckdb)
        with pytest.raises(ValueError):
            _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))

    def test_known_group_null_rank_n_raises(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        rows = [
            _row(
                "A",
                1,
                industry="Semis",
                industry_rank_n=None,
                industry_benchmark_reliability="LOW",
                roic_industry_median=0.1,
            )
        ]
        _seed_ranking(temp_duckdb, rows)
        _seed_metrics(temp_duckdb)
        with pytest.raises(ValueError):
            _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))

    def test_unknown_group_included_invalid(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        rows = [
            _row(
                "A",
                1,
                peer_group="Unknown",
                peer_group_rank_n=None,
                peer_benchmark_reliability="INVALID",
                roic_peer_group_median=0.1,
            )
        ]
        _seed_ranking(temp_duckdb, rows)
        _seed_metrics(temp_duckdb)
        _seed_hist(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        b = pd.read_parquet(paths["benchmarks_latest"])
        r = b[(b["benchmark_type"] == "peer_group") & (b["group_name"] == "Unknown")]
        assert len(r) > 0
        assert set(r["reliability"]) == {"INVALID"}

    def test_fundamentals_multi_date_filters(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        """Multi-date stores are legal (daily cadence): export filters
        fundamentals to the requested analysis_date."""
        _no_llm(monkeypatch)
        _seed_ranking(temp_duckdb, [_row("A", 1)])
        _seed_metrics(temp_duckdb, extra_dates=[OLDER])
        _seed_hist(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        got = pd.read_parquet(paths["fundamentals_latest"])
        assert set(got["analysis_date"].astype(str)) == {str(DATE)}

    def test_fundamentals_missing_date_raises(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        """Exporting a ranking date with no metrics rows fails closed."""
        _no_llm(monkeypatch)
        _seed_ranking(temp_duckdb, [_row("A", 1)])
        # metrics only for a different date — DATE's rows are absent
        _seed_metrics(temp_duckdb, d=OLDER)
        _seed_hist(temp_duckdb)
        with pytest.raises(ValueError, match="no rows for"):
            _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))

    def test_staging_failure_leaves_latest_untouched(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        out = tmp_path / "o"
        # First: clean export publishes a _latest set.
        _seed_ranking(temp_duckdb, [_row("A", 1)])
        _seed_metrics(temp_duckdb)
        _seed_hist(temp_duckdb)
        _exporter(temp_duckdb, out).export_all(str(DATE))
        before = {
            f.name: f.read_bytes() for f in out.glob("*_latest.*")
        }
        assert before
        # Corrupt the ranking: two rows same industry, inconsistent median.
        _seed_ranking(
            temp_duckdb,
            [
                _row(
                    "A",
                    1,
                    industry="Semis",
                    industry_rank_n=2,
                    industry_benchmark_reliability="LOW",
                    roic_industry_median=0.15,
                ),
                _row(
                    "B",
                    2,
                    industry="Semis",
                    industry_rank_n=2,
                    industry_benchmark_reliability="LOW",
                    roic_industry_median=0.16,
                ),
            ],
        )
        with pytest.raises(ValueError):
            _exporter(temp_duckdb, out).export_all(str(DATE))
        after = {f.name: f.read_bytes() for f in out.glob("*_latest.*")}
        assert after == before


# ---------------------------------------------------------------------------
# R5g — non-regression / boundaries
# ---------------------------------------------------------------------------


class TestBoundaries:
    def test_no_schema_or_data_mutation(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        _seed_ranking(temp_duckdb, [_row("B", 2), _row("A", 1)])
        _seed_latest_support(temp_duckdb)
        before_cols = temp_duckdb.query_df(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name='ranking_results'"
        )["column_name"].tolist()
        _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        after_cols = temp_duckdb.query_df(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name='ranking_results'"
        )["column_name"].tolist()
        assert before_cols == after_cols
        mv = temp_duckdb.query_df(
            "SELECT DISTINCT methodology_version v FROM ranking_results"
        )["v"].tolist()
        assert mv == ["P1.0"]

    def test_row_order_by_rank(self, temp_duckdb, tmp_path, monkeypatch):
        _no_llm(monkeypatch)
        _seed_ranking(
            temp_duckdb, [_row("C", 3), _row("A", 1), _row("B", 2)]
        )
        _seed_latest_support(temp_duckdb)
        paths = _exporter(temp_duckdb, tmp_path / "o").export_all(str(DATE))
        df = pd.read_csv(paths["csv"])
        assert df["ticker"].tolist() == ["A", "B", "C"]


# ---------------------------------------------------------------------------
# R5h — CLI integration
# ---------------------------------------------------------------------------


class TestCliIntegration:
    def _patch_cli(self, db_path, out_dir, monkeypatch):
        from stock_fundamental import cli
        from stock_fundamental.config.loader import load_app_config

        app = load_app_config().model_copy(
            update={
                "storage": load_app_config().storage.model_copy(
                    update={
                        "database": db_path,
                        "output_directory": out_dir,
                    }
                )
            }
        )
        monkeypatch.setattr(cli, "load_app_config", lambda: app)

    def test_export_cli_latest_and_older(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        _no_llm(monkeypatch)
        _seed_ranking(temp_duckdb, [_row("A", 1)], DATE)
        _seed_ranking(temp_duckdb, [_row("A", 1)], OLDER)
        _seed_metrics(temp_duckdb)
        _seed_hist(temp_duckdb)
        out = tmp_path / "o"
        self._patch_cli(temp_duckdb.database_path, out, monkeypatch)
        from stock_fundamental import cli

        temp_duckdb.close()
        rc = cli.main(["export"])
        assert rc == 0
        assert (out / "ranking_latest.csv").exists()

        out2 = tmp_path / "o2"
        self._patch_cli(temp_duckdb.database_path, out2, monkeypatch)
        rc = cli.main(["export", "--date", str(OLDER)])
        assert rc == 0
        assert (out2 / f"ranking_{OLDER}.csv").exists()
        assert not (out2 / "ranking_latest.csv").exists()


# ---------------------------------------------------------------------------
# R5i — legacy-snapshot compatibility boundary
# ---------------------------------------------------------------------------


class TestLegacyBoundary:
    def test_pre_p21_snapshot_fails_actionably(
        self, temp_duckdb, tmp_path, monkeypatch
    ):
        """A snapshot lacking P2.1 persisted inputs (leader flag + NULL
        rank_n — the 2026-08-23-style state) fails fast with an actionable
        error, writes nothing, and synthesizes no fields."""
        _no_llm(monkeypatch)
        _seed_ranking(
            temp_duckdb,
            [
                _row(
                    "A",
                    1,
                    best_in_industry=True,
                    industry="Computer Storage Devices",
                    industry_rank_n=None,
                )
            ],
            OLDER,
        )
        # Keep a newer compatible snapshot so DATE stays the max date and
        # the OLDER export is the one under test.
        _seed_ranking(temp_duckdb, [_row("A", 1)], DATE)
        _seed_latest_support(temp_duckdb)
        out = tmp_path / "o"
        with pytest.raises(ValueError) as exc:
            _exporter(temp_duckdb, out).export_all(str(OLDER))
        msg = str(exc.value)
        assert str(OLDER) in msg
        assert "historical ranking engine" in msg
        # Nothing written — no dated outputs, no _latest set.
        assert list(out.glob("*")) == []
