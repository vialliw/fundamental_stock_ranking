from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

logger = logging.getLogger(__name__)


class DuckDBManager:
    def __init__(self, database_path: Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._con = duckdb.connect(str(self.database_path))
        self._ensure_schema()

    def close(self) -> None:
        self._con.close()

    def __enter__(self) -> "DuckDBManager":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _ensure_schema(self) -> None:
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS companies (
                ticker TEXT PRIMARY KEY,
                cik TEXT NOT NULL,
                company_name TEXT,
                exchange TEXT,
                sic TEXT,
                sector TEXT,
                industry TEXT,
                active BOOLEAN DEFAULT TRUE
            )
            """
        )
        self._con.execute("ALTER TABLE companies ADD COLUMN IF NOT EXISTS sector TEXT")
        self._con.execute("ALTER TABLE companies ADD COLUMN IF NOT EXISTS industry TEXT")

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS filings (
                cik TEXT,
                accession_number TEXT,
                form TEXT,
                filing_date DATE,
                report_date DATE,
                acceptance_datetime TIMESTAMP,
                primary_document TEXT,
                is_amendment BOOLEAN,
                PRIMARY KEY (cik, accession_number)
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS raw_facts (
                cik TEXT,
                ticker TEXT,
                taxonomy TEXT,
                concept TEXT,
                unit TEXT,
                value DOUBLE,
                start_date DATE,
                end_date DATE,
                instant_date DATE,
                fy INTEGER,
                fp TEXT,
                form TEXT,
                filed DATE,
                frame TEXT,
                accn TEXT
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS normalized_facts (
                cik TEXT,
                ticker TEXT,
                metric_name TEXT,
                concept TEXT,
                unit TEXT,
                value DOUBLE,
                start_date DATE,
                end_date DATE,
                instant_date DATE,
                fy INTEGER,
                fp TEXT,
                form TEXT,
                filed DATE,
                frame TEXT,
                accn TEXT
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS fundamental_metrics (
                cik TEXT,
                ticker TEXT,
                analysis_date DATE,
                available_date DATE,
                period_end DATE,
                period_type TEXT,
                metric_name TEXT,
                metric_value DOUBLE,
                source_accn TEXT
            )
            """
        )
        self._con.execute("ALTER TABLE fundamental_metrics ADD COLUMN IF NOT EXISTS analysis_date DATE")

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS factor_scores (
                analysis_date DATE,
                ticker TEXT,
                factor_name TEXT,
                factor_value DOUBLE,
                score DOUBLE
            )
            """
        )

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS ranking_results (
                analysis_date DATE,
                rank INTEGER,
                ticker TEXT,
                company_name TEXT,
                cik TEXT,
                sector TEXT,
                industry TEXT,
                composite_score DOUBLE,
                data_quality_score DOUBLE,
                growth_score DOUBLE,
                profitability_score DOUBLE,
                cash_generation_score DOUBLE,
                balance_sheet_score DOUBLE,
                shareholder_quality_score DOUBLE,
                stability_score DOUBLE,
                latest_filing_date DATE,
                latest_fiscal_period TEXT
            )
            """
        )
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS sector TEXT")
        self._con.execute("ALTER TABLE ranking_results ADD COLUMN IF NOT EXISTS industry TEXT")

        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS ingestion_log (
                ticker TEXT,
                cik TEXT,
                stage TEXT,
                status TEXT,
                duration_seconds DOUBLE,
                retrieved_at TIMESTAMP,
                error TEXT
            )
            """
        )

    def insert_company(self, ticker: str, cik: str, name: str, exchange: str | None, sic: str | None, sector: str | None = None, industry: str | None = None) -> None:
        self._con.execute(
            """
            INSERT OR REPLACE INTO companies (ticker, cik, company_name, exchange, sic, sector, industry, active)
            VALUES (?, ?, ?, ?, ?, ?, ?, TRUE)
            """,
            [ticker, cik, name, exchange, sic, sector, industry],
        )

    def insert_filings(self, cik: str, filings: list[dict[str, Any]]) -> None:
        if not filings:
            return
        df = pd.DataFrame(filings)
        df["cik"] = cik
        self._con.register("filings_df", df)
        self._con.execute(
            """
            INSERT OR REPLACE INTO filings
            SELECT cik, accession_number, form, filing_date::DATE, report_date::DATE,
                   acceptance_datetime::TIMESTAMP, primary_document, is_amendment
            FROM filings_df
            """
        )
        self._con.unregister("filings_df")

    def insert_ingestion_log(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        df = pd.DataFrame(rows)
        self._con.register("log_df", df)
        self._con.execute(
            """
            INSERT INTO ingestion_log
            SELECT ticker, cik, stage, status, duration_seconds,
                   retrieved_at::TIMESTAMP, error
            FROM log_df
            """
        )
        self._con.unregister("log_df")

    def insert_normalized_facts(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        df = pd.DataFrame(rows)
        for col in ["start_date", "end_date", "instant_date", "filed"]:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col], errors="coerce").dt.date
        self._con.register("norm_df", df)
        self._con.execute(
            """
            INSERT INTO normalized_facts
            SELECT cik, ticker, metric_name, concept, unit, value,
                   start_date, end_date, instant_date, fy, fp, form, filed, frame, accn
            FROM norm_df
            """
        )
        self._con.unregister("norm_df")

    def insert_raw_facts(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        df = pd.DataFrame(rows)
        for col in ["start_date", "end_date", "instant_date", "filed"]:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col], errors="coerce").dt.date
        self._con.register("facts_df", df)
        self._con.execute(
            """
            INSERT INTO raw_facts
            SELECT cik, ticker, taxonomy, concept, unit, value,
                   start_date, end_date, instant_date, fy, fp, form, filed, frame, accn
            FROM facts_df
            """
        )
        self._con.unregister("facts_df")

    def execute(self, sql: str, params: list[Any] | None = None) -> Any:
        return self._con.execute(sql, params or [])

    def query_df(self, sql: str, params: list[Any] | None = None) -> pd.DataFrame:
        return self._con.execute(sql, params or []).fetchdf()
