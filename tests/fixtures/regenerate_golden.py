from __future__ import annotations

import json
import os
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

# Make project importable when run from tests/fixtures
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from stock_fundamental.config.loader import load_app_config, load_ranking_config, load_xbrl_mapping
from stock_fundamental.fundamentals.metrics import MetricsEngine
from stock_fundamental.fundamentals.normalize import normalize_company_facts, normalize_mapped_facts
from stock_fundamental.fundamentals.periods import build_ttm
from stock_fundamental.ranking.scorer import score_universe
from stock_fundamental.storage.duckdb import DuckDBManager

FIXTURES_DIR = Path(__file__).parent


def _load_json(name: str) -> dict:
    with open(FIXTURES_DIR / name, "r", encoding="utf-8") as f:
        return json.load(f)


def _temp_db() -> DuckDBManager:
    tmp = FIXTURES_DIR / "_tmp_golden.duckdb"
    if tmp.exists():
        tmp.unlink()
    return DuckDBManager(tmp)


def generate_aapl_metrics() -> None:
    print("Generating golden_aapl_metrics.parquet")
    app = load_app_config()
    xbrl = load_xbrl_mapping()
    companyfacts = _load_json("aapl_companyfacts.json")

    db = _temp_db()
    db.insert_company(
        "AAPL",
        "0000320193",
        "Apple Inc.",
        "NMS",
        "3571",
        "Technology / Hardware",
        "Electronic Computers",
    )
    db.insert_raw_facts(normalize_company_facts("0000320193", "AAPL", companyfacts))
    db.insert_normalized_facts(normalize_mapped_facts("0000320193", "AAPL", companyfacts, xbrl))

    engine = MetricsEngine(db, app_config=app, analysis_date=date(2026, 8, 22))
    metrics = engine.calculate()
    metrics.to_parquet(FIXTURES_DIR / "golden_aapl_metrics.parquet", index=False)
    db.close()


def generate_ttm() -> None:
    print("Generating golden_ttm.parquet")
    base = date(2024, 1, 1)
    ciks = ["1", "2", "3"]
    metrics = ["revenue", "operating_income", "net_income"]
    rows = []
    for i, cik in enumerate(ciks):
        fy = 2024 + i
        for m in metrics:
            rows += [
                {"cik": cik, "ticker": cik, "metric_name": m, "fy": fy, "fp": "Q1", "form": "10-Q", "start_date": base, "end_date": date(fy, 3, 31), "filed": date(fy, 4, 30), "value": 10.0 + i},
                {"cik": cik, "ticker": cik, "metric_name": m, "fy": fy, "fp": "Q2", "form": "10-Q", "start_date": base, "end_date": date(fy, 6, 30), "filed": date(fy, 7, 30), "value": 25.0 + i},
                {"cik": cik, "ticker": cik, "metric_name": m, "fy": fy, "fp": "Q3", "form": "10-Q", "start_date": base, "end_date": date(fy, 9, 30), "filed": date(fy, 10, 30), "value": 40.0 + i},
                {"cik": cik, "ticker": cik, "metric_name": m, "fy": fy, "fp": "FY", "form": "10-K", "start_date": base, "end_date": date(fy, 12, 31), "filed": date(fy + 1, 1, 30), "value": 60.0 + i},
            ]
    facts = pd.DataFrame(rows)
    for c in ["start_date", "end_date", "filed"]:
        facts[c] = pd.to_datetime(facts[c], errors="coerce")

    results = []
    for cik in ciks:
        for metric in metrics:
            for as_of in [date(2025, 11, 15), date(2026, 8, 22)]:
                res = build_ttm(facts, cik, metric, as_of)
                if res is not None:
                    results.append(
                        {
                            "cik": cik,
                            "metric_name": metric,
                            "as_of_date": as_of,
                            **res,
                        }
                    )

    df = pd.DataFrame(results)
    df.to_parquet(FIXTURES_DIR / "golden_ttm.parquet", index=False)


def generate_score_universe() -> None:
    print("Generating golden_score_universe.parquet")
    np.random.seed(0)
    rows = []
    for i in range(10):
        rows.append(
            {
                "ticker": f"T{i:02d}",
                "cik": f"{i:010d}",
                "company_name": f"Company {i}",
                "revenue_growth": np.random.uniform(-0.2, 0.5),
                "revenue_cagr": np.random.uniform(-0.1, 0.4),
                "eps_growth": np.random.uniform(-0.3, 0.6),
                "fcf_growth": np.random.uniform(-0.4, 0.7),
                "gross_margin": np.random.uniform(0.2, 0.8),
                "operating_margin": np.random.uniform(0.05, 0.5),
                "net_margin": np.random.uniform(0.0, 0.3),
                "roa": np.random.uniform(0.0, 0.2),
                "roe": np.random.uniform(0.0, 0.3),
                "roic": np.random.uniform(0.0, 0.25),
                "fcf_margin": np.random.uniform(-0.05, 0.2),
                "ocf_to_net_income": np.random.uniform(0.5, 1.5),
                "current_ratio": np.random.uniform(0.8, 2.5),
                "debt_to_equity": np.random.uniform(0.0, 2.0),
                "net_debt_to_ebitda": np.random.uniform(-2.0, 5.0),
                "net_debt": np.random.uniform(-5, 50),
                "share_dilution": np.random.uniform(-0.05, 0.05),
                "revenue_growth_consistency": np.random.uniform(0, 100),
                "operating_margin_stability": np.random.uniform(0, 100),
                "fcf_consistency": np.random.uniform(0, 100),
                "data_quality_score": 80.0,
            }
        )
    metrics = pd.DataFrame(rows)
    ranking_cfg = load_ranking_config()
    results = score_universe(metrics, ranking_cfg, date(2026, 8, 22))
    results.to_parquet(FIXTURES_DIR / "golden_score_universe.parquet", index=False)


def main() -> None:
    generate_aapl_metrics()
    generate_ttm()
    generate_score_universe()
    print("Golden files regenerated in", FIXTURES_DIR)


if __name__ == "__main__":
    main()
