from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from ..fundamentals.sector import SectorClassifier, _normalize_description
from .client import SECClient

logger = logging.getLogger(__name__)


@dataclass
class Company:
    ticker: str
    cik: str
    company_name: str
    exchange: str | None
    sic: str | None
    sector: str | None = None
    industry: str | None = None
    peer_group: str | None = None


class TickerResolver:
    """Resolve tickers to zero-padded CIKs and minimal company metadata."""

    def __init__(self, client: SECClient, store: Any) -> None:
        self.client = client
        self.store = store

    def _load_mapping(self) -> dict[str, str]:
        if not self.store.exists("mappings", "ticker_cik"):
            raw = self.client.get_json("https://www.sec.gov/files/company_tickers.json")
            self.store.write(
                "mappings",
                "ticker_cik",
                raw,
                url="https://www.sec.gov/files/company_tickers.json",
                http_status=200,
            )
            logger.info("Downloaded ticker/CIK mapping")
        else:
            raw = self.store.read("mappings", "ticker_cik")

        mapping: dict[str, str] = {}
        for entry in raw.values():
            if not isinstance(entry, dict):
                continue
            ticker = str(entry.get("ticker", "")).strip().upper()
            cik = str(entry.get("cik_str", "")).zfill(10)
            if ticker and cik:
                mapping[ticker] = cik
        return mapping

    def resolve(self, ticker: str, force: bool = False) -> Company:
        mapping = self._load_mapping()
        upper = ticker.upper().strip()
        if upper not in mapping:
            raise ValueError(f"Ticker {ticker} not found in SEC mapping")
        cik = mapping[upper]

        if not self.store.exists("submissions", cik) or force:
            submissions = self.client.get_submissions(cik)
            self.store.write(
                "submissions",
                cik,
                submissions,
                url=self.client._cik_url(cik, "submissions"),
                http_status=200,
                cik=cik,
                ticker=upper,
            )
        else:
            submissions = self.store.read("submissions", cik)

        company_name = submissions.get("name", "")
        exchanges = submissions.get("exchanges")
        exchange = exchanges[0] if isinstance(exchanges, list) and exchanges else None
        sic = str(submissions.get("sic", "")) or None

        classifier = SectorClassifier()
        sector, fallback_industry = classifier.classify(sic)

        # Priority: YAML override > SEC sicDescription > SIC dictionary > SIC code fallback
        yaml_industry = classifier.lookup_industry(sic)
        sic_description = _normalize_description(submissions.get("sicDescription"))
        industry = (
            yaml_industry
            or sic_description
            or classifier.lookup_description(sic)
            or fallback_industry
        )

        # Peer group is the most granular; fall back to industry when not defined
        peer_group = classifier.lookup_peer_group(sic) or industry

        return Company(
            ticker=upper,
            cik=cik,
            company_name=company_name,
            exchange=exchange,
            sic=sic,
            sector=sector,
            industry=industry,
            peer_group=peer_group,
        )
