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


def _latest_filing_date(submissions: dict[str, Any]) -> str | None:
    """Return the latest 10-K or 10-Q filing date from a SEC submissions object."""
    recent = submissions.get("recent", {})
    forms = recent.get("form", [])
    dates = recent.get("filingDate", [])
    if not forms or not dates:
        return None
    target_forms = {"10-K", "10-Q"}
    targets = [d for f, d in zip(forms, dates) if f in target_forms]
    return max(targets) if targets else None


def _latest_filed_companyfacts(companyfacts: dict[str, Any]) -> str | None:
    """Return the latest 'filed' date across all units in a SEC companyfacts object."""
    facts = companyfacts.get("facts", {})
    filed_dates: list[str] = []
    for taxonomy in facts.values():
        for concept in taxonomy.values():
            units = concept.get("units", {})
            for unit_values in units.values():
                for dp in unit_values:
                    if "filed" in dp:
                        filed_dates.append(dp["filed"])
    return max(filed_dates) if filed_dates else None


def _should_refresh_companyfacts(
    submissions: dict[str, Any],
    cached_facts: dict[str, Any] | None,
    force: bool,
) -> bool:
    if force or cached_facts is None:
        return True
    latest_filing = _latest_filing_date(submissions)
    latest_filed = _latest_filed_companyfacts(cached_facts)
    if not latest_filing or not latest_filed:
        return True
    return latest_filing > latest_filed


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

        # Always refresh submissions so we can detect new filings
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

        # Only refresh companyfacts if a newer 10-K/10-Q is available or cache is missing
        cached_facts = store.read("companyfacts", cik) if store.exists("companyfacts", cik) else None
        if _should_refresh_companyfacts(submissions, cached_facts, force):
            logger.info("Refreshing companyfacts for %s (newer filings detected or missing)", cik)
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
            company.peer_group,
            sic_description=company.sic_description,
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
