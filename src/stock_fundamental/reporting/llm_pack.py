from __future__ import annotations

import json
import logging
import re
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from ..config.loader import load_app_config, load_ranking_config
from ..config.models import AppConfig
from ..storage.duckdb import DuckDBManager

logger = logging.getLogger(__name__)

GROUP_SCORE_COLS = [
    "growth_score",
    "profitability_score",
    "cash_generation_score",
    "balance_sheet_score",
    "shareholder_quality_score",
    "stability_score",
]


def _sector_slug(sector: str) -> str:
    return re.sub(r"[^a-z0-9_-]", "_", sector.lower().strip())[:40] or "unknown"


def _load_prompts(path: Path | None = None) -> dict[str, str]:
    if path is None:
        path = Path(__file__).parent.parent.parent.parent / "config" / "llm_prompt.txt"
    if not path.exists():
        return _default_prompts()

    text = path.read_text(encoding="utf-8")
    blocks: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        m = re.match(r"^\[(\w+)\]\s*$", line.strip())
        if m:
            current = m.group(1)
            blocks[current] = []
        elif current is not None:
            blocks[current].append(line)

    return {k: "\n".join(v).strip() for k, v in blocks.items()}


def _default_prompts() -> dict[str, str]:
    return {
        "overall": (
            "You are an experienced equity analyst interpreting a point-in-time "
            "fundamental ranking of US equities. Please summarize the top and bottom "
            "ranked companies, highlight data quality issues, compare across sectors, "
            "and note the caveats (annual 10-K data, TTM approximations, missing XBRL concepts)."
        ),
        "sector": (
            "You are an experienced equity analyst comparing companies within the same sector. "
            "Please explain the top and bottom ranked companies in this sector, note common "
            "sector patterns, flag low data quality, and mention the caveats."
        ),
    }


def _company_record(row: pd.Series) -> dict[str, Any]:
    record = {
        "rank": int(row["rank"]),
        "ticker": row["ticker"],
        "company_name": row["company_name"],
        "cik": row["cik"],
        "industry": row.get("industry", ""),
        "composite_score": round(float(row["composite_score"]), 4),
        "data_quality_score": round(float(row["data_quality_score"]), 4),
        "growth_score": round(float(row["growth_score"]), 4),
        "profitability_score": round(float(row["profitability_score"]), 4),
        "cash_generation_score": round(float(row["cash_generation_score"]), 4),
        "balance_sheet_score": round(float(row["balance_sheet_score"]), 4),
        "shareholder_quality_score": round(float(row["shareholder_quality_score"]), 4),
        "stability_score": round(float(row["stability_score"]), 4),
        "latest_filing_date": str(row["latest_filing_date"]) if pd.notna(row.get("latest_filing_date")) else None,
    }

    present_groups = [c for c in GROUP_SCORE_COLS if c in row.index and pd.notna(row[c])]
    if present_groups:
        sorted_groups = sorted(
            present_groups,
            key=lambda c: float(row[c]),
            reverse=True,
        )
        record["strengths"] = sorted_groups[:3]
        record["weaknesses"] = sorted_groups[-3:][::-1]
    else:
        record["strengths"] = []
        record["weaknesses"] = []

    return record


def _ranking_weights() -> dict[str, float]:
    cfg = load_ranking_config()
    return {name: round(group.weight, 4) for name, group in cfg.groups.items()}


class LLMPackBuilder:
    def __init__(self, db: DuckDBManager, output_dir: Path, app_config: AppConfig) -> None:
        self.db = db
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.app = app_config
        self.prompts = _load_prompts()

    def _query_ranking(self, analysis_date: str) -> pd.DataFrame:
        sql = """
            SELECT *
            FROM ranking_results_default
            WHERE analysis_date = ?
            ORDER BY rank
        """
        return self.db.query_df(sql, [analysis_date])

    def _build_pack(self, df: pd.DataFrame, analysis_date: str, pack_type: str, sector: str | None = None) -> dict[str, Any]:
        prompt_key = "overall" if pack_type == "all" else "sector"
        return {
            "system_prompt": "You are an experienced equity analyst interpreting point-in-time fundamental rankings.",
            "user_prompt": self.prompts.get(prompt_key, self.prompts["overall"]),
            "metadata": {
                "analysis_date": analysis_date,
                "pack_type": pack_type,
                "sector": sector,
                "universe": df["ticker"].tolist() if not df.empty else [],
                "ranking_weights": _ranking_weights(),
                "max_companies": self.app.llm_pack.max_companies,
            },
            "companies": [_company_record(row) for _, row in df.iterrows()],
        }

    def _write_pack(self, pack: dict[str, Any], analysis_date: str, suffix: str) -> Path:
        path = self.output_dir / f"llm_pack_{analysis_date}_{suffix}.json"
        path.write_text(json.dumps(pack, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.info("Wrote %s", path)
        return path

    def build_all(self, analysis_date: str) -> dict[str, Path]:
        df = self._query_ranking(analysis_date)
        if df.empty:
            raise ValueError(f"No ranking found for {analysis_date}")

        paths: dict[str, Path] = {}
        max_companies = self.app.llm_pack.max_companies

        if self.app.llm_pack.include_all:
            top = df.head(max_companies)
            pack = self._build_pack(top, analysis_date, "all")
            paths["all"] = self._write_pack(pack, analysis_date, "all")

        for sector in sorted(df["sector"].fillna("Unknown").unique()):
            sector_df = df[df["sector"].fillna("Unknown") == sector].head(max_companies)
            pack = self._build_pack(sector_df, analysis_date, "sector", sector=sector)
            paths[_sector_slug(sector)] = self._write_pack(
                pack,
                analysis_date,
                _sector_slug(sector),
            )

        return paths


def build_llm_packs(
    db: DuckDBManager,
    analysis_date: str,
    output_dir: Path,
    app_config: AppConfig,
) -> dict[str, Path]:
    builder = LLMPackBuilder(db, output_dir, app_config)
    return builder.build_all(analysis_date)
