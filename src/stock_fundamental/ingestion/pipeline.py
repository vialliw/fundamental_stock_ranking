from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..config.loader import load_app_config
from ..sec.client import SECClient
from ..sec.mappings import TickerResolver
from ..storage.duckdb import DuckDBManager
from .filings import parse_recent_filings
from .raw_store import RawStore
from .validation import validate_companyfacts, validate_submissions

logger = logging.getLogger(__name__)


@dataclass
class IngestionResult:
    ticker: str
    cik: str | None
    status: str
    duration_seconds: float
    error: str | None = None


def _ingest_ticker(
    resolver: TickerResolver,
    client: SECClient,
    store: RawStore,
    db: DuckDBManager,
    ticker: str,
    force: bool,
) -> IngestionResult:
    start = time.monotonic()
    try:
        company = resolver.resolve(ticker, force=force)
        cik = company.cik

        if not store.exists("submissions", cik) or force:
            submissions = client.get_submissions(cik)
            validate_submissions(submissions, cik)
            store.write(
                "submissions",
                cik,
                submissions,
                url=client._cik_url(cik, "submissions"),
                http_status=200,
                cik=cik,
                ticker=ticker,
            )
        else:
            submissions = store.read("submissions", cik)

        name = submissions.get("name", "").upper()
        sic = str(submissions.get("sic", "") or "")
        if (
            not sic
            or sic == "0000"
            or "ETF" in name
            or "EXCHANGE TRADED FUND" in name
            or "ETN" in name
            or "SPDR" in name
        ):
            duration = round(time.monotonic() - start, 2)
            logger.info(
                "Skipping %s (non-operating/ETF)",
                ticker,
                extra={"ticker": ticker, "reason": "non-operating/ETF"},
            )
            return IngestionResult(ticker, cik, "SKIPPED", duration, "non-operating/ETF")

        if not store.exists("companyfacts", cik) or force:
            facts = client.get_companyfacts(cik)
            validate_companyfacts(facts, cik)
            store.write(
                "companyfacts",
                cik,
                facts,
                url=client._cik_url(cik, "companyfacts"),
                http_status=200,
                cik=cik,
                ticker=ticker,
            )

        db.insert_company(
            company.ticker,
            company.cik,
            company.company_name,
            company.exchange,
            company.sic,
            company.sector,
            company.industry,
        )
        filings = parse_recent_filings(cik, submissions)
        db.insert_filings(cik, filings)

        duration = round(time.monotonic() - start, 2)
        logger.info("Ingested %s", ticker, extra={"ticker": ticker, "cik": cik})
        return IngestionResult(ticker, cik, "SUCCESS", duration)
    except Exception as exc:
        duration = round(time.monotonic() - start, 2)
        error = f"{type(exc).__name__}: {exc}"
        logger.error(
            "Ingestion failed",
            extra={"ticker": ticker, "stage": "INGESTION", "error": error},
        )
        return IngestionResult(ticker, None, "FAILED", duration, error)


def ingest_tickers(tickers: list[str], force: bool = False) -> list[IngestionResult]:
    app = load_app_config()
    client = SECClient(app)
    store = RawStore(app.storage.raw_directory)
    resolver = TickerResolver(client, store)

    db = DuckDBManager(app.storage.database)
    results: list[IngestionResult] = []
    try:
        for ticker in tickers:
            result = _ingest_ticker(resolver, client, store, db, ticker, force)
            results.append(result)

        log_rows = [
            {
                "ticker": r.ticker,
                "cik": r.cik,
                "stage": "INGESTION",
                "status": r.status,
                "duration_seconds": r.duration_seconds,
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "error": r.error,
            }
            for r in results
        ]
        db.insert_ingestion_log(log_rows)
    finally:
        db.close()

    return results
