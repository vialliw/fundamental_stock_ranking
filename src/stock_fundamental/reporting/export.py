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

    def _ranking_df(self, analysis_date: str) -> pd.DataFrame | None:
        sql = """
            SELECT *
            FROM ranking_results
            WHERE analysis_date = ?
            ORDER BY rank
        """
        df = self.db.query_df(sql, [analysis_date])
        if df.empty:
            logger.warning("No ranking found for %s", analysis_date)
            return None
        return df

    def latest_to_csv(self, analysis_date: str) -> Path | None:
        df = self._ranking_df(analysis_date)
        if df is None:
            return None
        path = self.output_dir / f"ranking_{analysis_date}.csv"
        df_safe = df.copy()
        for col in df_safe.columns:
            if df_safe[col].dtype == "object" or str(df_safe[col].dtype) == "object":
                df_safe[col] = df_safe[col].apply(
                    lambda x: json.dumps(x) if isinstance(x, (dict, list)) else x
                )
        df_safe.to_csv(path, index=False, date_format="%Y-%m-%d")
        logger.info("Wrote %s", path)
        return path

    def latest_to_parquet(self, analysis_date: str) -> Path | None:
        df = self._ranking_df(analysis_date)
        if df is None:
            return None
        path = self.output_dir / f"ranking_{analysis_date}.parquet"
        df.to_parquet(path, index=False)
        logger.info("Wrote %s", path)
        return path

    def latest_to_json(self, analysis_date: str) -> Path | None:
        df = self._ranking_df(analysis_date)
        if df is None:
            return None
        path = self.output_dir / f"ranking_{analysis_date}.json"
        records = df.to_dict(orient="records")
        for rec in records:
            for k, v in rec.items():
                if pd.isna(v):
                    rec[k] = None
                elif isinstance(v, (pd.Timestamp, pd.Timedelta)):
                    rec[k] = v.isoformat()
                elif hasattr(v, "isoformat"):
                    rec[k] = v.isoformat()
        path.write_text(json.dumps(records, indent=2, default=str), encoding="utf-8")
        logger.info("Wrote %s", path)
        return path

    def export_all(self, analysis_date: str) -> dict[str, Path]:
        app = load_app_config()
        paths: dict[str, Path] = {}

        for name, fn in [
            ("csv", self.latest_to_csv),
            ("parquet", self.latest_to_parquet),
            ("json", self.latest_to_json),
        ]:
            try:
                path = fn(analysis_date)
                if path is not None:
                    paths[name] = path
            except Exception:
                logger.exception("Failed to export %s for %s", name, analysis_date)

        try:
            llm_paths = build_llm_packs(self.db, analysis_date, self.output_dir, app)
            paths.update({f"llm_{k}": v for k, v in llm_paths.items()})
        except Exception:
            logger.exception("Failed to build LLM packs for %s", analysis_date)

        return paths
