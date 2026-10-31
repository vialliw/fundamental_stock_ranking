"""Dated-output pruning (storage.prune_dated_outputs): only files strictly
older than the just-written date are removed; undated and same-or-newer
files are never touched."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from stock_fundamental.reporting.housekeeping import (
    _embedded_date,
    prune_dated_outputs,
)

REF = date(2026, 10, 28)


def _seed(root: Path, names: list[str]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for n in names:
        (root / n).write_text("x", encoding="utf-8")


def test_removes_strictly_older_across_families(tmp_path):
    _seed(
        tmp_path,
        [
            "ranking_2026-10-20.csv",
            "ranking_2026-10-28.csv",
            "ranking_2026-10-28.parquet",
            "ranking_2026-10-28.json",
            "llm_pack_2026-08-29_all.json",
            "llm_pack_2026-10-28_unknown.json",
            "stock_profile_AAL_2026-10-20.txt",
            "stock_profile_QLYS_2026-10-28.json",
            "valuation_gate_20261027.md",
            "valuation_gate_20261027.json",
            "valuation_gate_20261028.md",
            "daily_run_daily-20261027T230446.json",
            "daily_run_daily-20261028T230446.json",
        ],
    )
    _seed(
        tmp_path / "screen_results",
        [
            "screen_TOP_QUALITY_2026-08-29.csv",
            "screen_TOP_QUALITY_2026-10-28.csv",
            "screen_summary_2026-10-28.csv",
        ],
    )

    removed = prune_dated_outputs(tmp_path, REF)

    assert removed == 7
    remaining = {p.name for p in tmp_path.rglob("*") if p.is_file()}
    assert remaining == {
        "ranking_2026-10-28.csv",
        "ranking_2026-10-28.parquet",
        "ranking_2026-10-28.json",
        "llm_pack_2026-10-28_unknown.json",
        "stock_profile_QLYS_2026-10-28.json",
        "valuation_gate_20261028.md",
        "daily_run_daily-20261028T230446.json",
        "screen_TOP_QUALITY_2026-10-28.csv",
        "screen_summary_2026-10-28.csv",
    }


def test_undated_and_newer_files_never_removed(tmp_path):
    _seed(
        tmp_path,
        [
            "ranking_latest.csv",
            "fundamentals_latest.parquet",
            "benchmarks_latest.parquet",
            "historical_scores.parquet",
            "classification_audit.csv",
            "classification_remediation_report.json",
            "conflict_census.csv",
            "ranking_2026-12-31.csv",  # newer than reference: kept
        ],
    )
    assert prune_dated_outputs(tmp_path, REF) == 0
    assert len(list(tmp_path.iterdir())) == 8


def test_missing_or_empty_dir_is_noop(tmp_path):
    assert prune_dated_outputs(tmp_path / "nope", REF) == 0
    assert prune_dated_outputs(tmp_path, REF) == 0


def test_embedded_date_parsing():
    cases = {
        "ranking_2026-10-28.parquet": date(2026, 10, 28),
        "llm_pack_2026-10-28_all.json": date(2026, 10, 28),
        "screen_VALUE_TRAP_2026-10-20.csv": date(2026, 10, 20),
        "screen_summary_2026-10-20.csv": date(2026, 10, 20),
        "stock_profile_SNDK_2026-08-29.json": date(2026, 8, 29),
        "valuation_gate_20261027.md": date(2026, 10, 27),
        "daily_run_daily-20261028T230446.json": date(2026, 10, 28),
    }
    for name, expected in cases.items():
        assert _embedded_date(name) == expected, name
    for name in (
        "ranking_latest.csv",
        "fundamentals_latest.parquet",
        "conflict_census.csv",
        "p31_fullrun.log",
        "README.md",
    ):
        assert _embedded_date(name) is None, name
