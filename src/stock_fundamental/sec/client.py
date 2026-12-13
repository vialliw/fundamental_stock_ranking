from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)


class RateLimiter:
    """Simple per-process token-bucket-like rate limiter."""

    def __init__(self, requests_per_second: float):
        self.min_interval = 1.0 / requests_per_second if requests_per_second > 0.0 else 0.0
        self._last_request = 0.0
        self._lock = threading.Lock()

    def acquire(self) -> None:
        # The lock is held across the sleep so acquire() calls are
        # serialized: requests stay spaced min_interval apart globally
        # even when several worker threads share one limiter instance
        # (e.g. the market-data fetch pool). Without it the read-
        # modify-write on _last_request races and the effective rate
        # scales with the worker count.
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_request
            if elapsed < self.min_interval:
                time.sleep(self.min_interval - elapsed)
            self._last_request = time.monotonic()


class SECClient:
    """Thin, retry-aware client for data.sec.gov and supporting SEC files."""

    def __init__(self, app_config: Any) -> None:
        self.app = app_config
        self.base = app_config.sec.base_url.rstrip("/")
        self.archives = app_config.sec.archives_url.rstrip("/")
        self.user_agent = app_config.sec.user_agent
        self.timeout = app_config.sec.timeout_seconds
        self.max_retries = app_config.sec.rate_limit.max_retries
        self.backoff = app_config.sec.rate_limit.backoff_seconds
        self._limiter = RateLimiter(app_config.sec.rate_limit.requests_per_second)
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": self.user_agent})

    def _get(self, url: str, **kwargs: Any) -> bytes:
        for attempt in range(self.max_retries + 1):
            self._limiter.acquire()
            try:
                resp = self._session.get(url, timeout=self.timeout, **kwargs)
            except (requests.Timeout, requests.ConnectionError) as exc:
                if attempt == self.max_retries:
                    raise
                _backoff(attempt, self.backoff)
                continue

            if resp.status_code == 429:
                logger.warning("HTTP 429 for %s (attempt %d)", url, attempt + 1)
                if attempt == self.max_retries:
                    resp.raise_for_status()
                _backoff(attempt, self.backoff)
                continue

            if 500 <= resp.status_code < 600:
                logger.warning("HTTP %d for %s (attempt %d)", resp.status_code, url, attempt + 1)
                if attempt == self.max_retries:
                    resp.raise_for_status()
                _backoff(attempt, self.backoff)
                continue

            if resp.status_code == 404:
                raise FileNotFoundError(f"SEC 404: {url}")
            if resp.status_code == 403:
                raise PermissionError(f"SEC 403: {url}")

            resp.raise_for_status()
            return resp.content

        raise requests.HTTPError(f"Max retries exceeded for {url}")

    def download_file(self, url: str, dest: str) -> str:
        """Stream a file from url to dest and return the path."""
        for attempt in range(self.max_retries + 1):
            self._limiter.acquire()
            try:
                with self._session.get(url, timeout=self.timeout, stream=True) as resp:
                    resp.raise_for_status()
                    with open(dest, "wb") as f:
                        for chunk in resp.iter_content(chunk_size=8192):
                            if chunk:
                                f.write(chunk)
                    return dest
            except (requests.Timeout, requests.ConnectionError) as exc:
                if attempt == self.max_retries:
                    raise
                _backoff(attempt, self.backoff)
                continue
            except requests.HTTPError as exc:
                if exc.response is not None and 500 <= exc.response.status_code < 600:
                    logger.warning("HTTP %d for %s (attempt %d)", exc.response.status_code, url, attempt + 1)
                    if attempt == self.max_retries:
                        raise
                    _backoff(attempt, self.backoff)
                    continue
                raise
        raise requests.HTTPError(f"Max retries exceeded for {url}")

    def get_json(self, url: str) -> Any:
        raw = self._get(url)
        return json.loads(raw)

    def get_bytes(self, url: str) -> bytes:
        """Rate-limited raw-bytes GET (filing-level documents)."""
        return self._get(url)

    def _cik_url(self, cik: str, endpoint: str) -> str:
        cik_padded = cik.zfill(10)
        if endpoint == "submissions":
            return f"{self.base}/submissions/CIK{cik_padded}.json"
        if endpoint == "companyfacts":
            return f"{self.base}/api/xbrl/companyfacts/CIK{cik_padded}.json"
        raise ValueError(f"unknown endpoint {endpoint}")

    def get_submissions(self, cik: str) -> dict:
        url = self._cik_url(cik, "submissions")
        logger.info("Downloading submissions", extra={"cik": cik, "url": url})
        return self.get_json(url)

    def get_submissions_aux(self, cik: str, filename: str) -> dict:
        """Fetch an auxiliary submissions file listed under filings.files."""
        url = f"{self.base}/submissions/{filename}"
        logger.info("Downloading aux submissions", extra={"cik": cik, "url": url})
        return self.get_json(url)

    def get_companyfacts(self, cik: str) -> dict:
        url = self._cik_url(cik, "companyfacts")
        logger.info("Downloading companyfacts", extra={"cik": cik, "url": url})
        return self.get_json(url)

    def get_companyconcept(self, cik: str, taxonomy: str, concept: str) -> dict:
        cik_padded = cik.zfill(10)
        url = f"{self.base}/api/xbrl/companyconcept/CIK{cik_padded}/{taxonomy}/{concept}/json"
        logger.info("Downloading companyconcept", extra={"cik": cik, "url": url})
        return self.get_json(url)

    def get_ticker_cik_mapping(self) -> dict[str, str]:
        url = "https://www.sec.gov/files/company_tickers.json"
        data = self.get_json(url)
        mapping: dict[str, str] = {}
        for entry in data.values():
            ticker = str(entry["ticker"]).strip().upper()
            cik = str(entry["cik_str"]).zfill(10)
            mapping[ticker] = cik
        return mapping


def _backoff(attempt: int, base: float) -> None:
    seconds = base * (2 ** attempt)
    logger.info("Backing off for %.2fs before retry", seconds)
    time.sleep(seconds)
