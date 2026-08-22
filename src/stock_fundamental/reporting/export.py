from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd

from ..config.loader import load_app_config
from ..config.models import AppConfig
from ..storage.duckdb import DuckDBManager
from .llm_pack import build_llm_packs

logger = logging.getLogger(__name__)


class RankingExporter:
    def __init__(self, db: DuckDBManager, output_dir: Path) -> None:
        self.db = db
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def latest_to_csv(self, analysis_date: str) -> Path:
        sql = """
            SELECT *
            FROM ranking_results
            WHERE analysis_date = ?
            ORDER BY rank
        """
        df = self.db.query_df(sql, [analysis_date])
        if df.empty:
            raise ValueError(f"No ranking found for {analysis_date}")
        path = self.output_dir / f"ranking_{analysis_date}.csv"
        df.to_csv(path, index=False)
        logger.info("Wrote %s", path)
        return path

    def latest_to_parquet(self, analysis_date: str) -> Path:
        sql = """
            SELECT *
            FROM ranking_results
            WHERE analysis_date = ?
            ORDER BY rank
        """
        df = self.db.query_df(sql, [analysis_date])
        if df.empty:
            raise ValueError(f"No ranking found for {analysis_date}")
        path = self.output_dir / f"ranking_{analysis_date}.parquet"
        df.to_parquet(path, index=False)
        logger.info("Wrote %s", path)
        return path

    def latest_to_json(self, analysis_date: str) -> Path:
        sql = """
            SELECT *
            FROM ranking_results
            WHERE analysis_date = ?
            ORDER BY rank
        """
        df = self.db.query_df(sql, [analysis_date])
        if df.empty:
            raise ValueError(f"No ranking found for {analysis_date}")
        path = self.output_dir / f"ranking_{analysis_date}.json"
        records = df.to_dict(orient="records")
        for rec in records:
            for k, v in rec.items():
                if isinstance(v, pd.Timestamp):
                    rec[k] = v.isoformat()
        path.write_text(json.dumps(records, indent=2), encoding="utf-8")
        logger.info("Wrote %s", path)
        return path

    def export_all(self, analysis_date: str) -> dict[str, Path]:
        app = load_app_config()
        paths: dict[str, Path] = {
            "csv": self.latest_to_csv(analysis_date),
            "parquet": self.latest_to_parquet(analysis_date),
            "json": self.latest_to_json(analysis_date),
        }
        llm_paths = build_llm_packs(self.db, analysis_date, self.output_dir, app)
        paths.update({f"llm_{k}": v for k, v in llm_paths.items()})
        return paths
