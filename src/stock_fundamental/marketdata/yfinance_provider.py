from __future__ import annotations

import logging
import time
from datetime import date
from typing import Any, Callable

import pandas as pd

from ..sec.client import RateLimiter
from .provider import (
    PriceFetchResult,
    PriceSemantics,
    ProviderEvent,
    ProviderSystemicError,
    TickerFetchError,
)

logger = logging.getLogger(__name__)

# yfinance 1.7.0 exception classes we map into the provider-neutral
# taxonomy (R0.5). Resolved lazily at first fetch so importing this
# module never requires yfinance.
_NO_DATA_EXC_NAMES = frozenset(
    {
        "YFPricesMissingError",   # no price data for the window
        "YFTzMissingError",       # delisted/unknown: no timezone
        "YFTickerMissingError",
        "YFInvalidPeriodError",
    }
)


class YFinanceProvider:
    """yfinance adapter on the reconstruction path.

    Per R0.5, the pinned version (1.7.0) deprecates per-call
    ``raise_errors``; the operative error-visibility control is the
    process-global ``yf.config.debug.hide_exceptions``. The adapter
    forces ``hide_exceptions = False`` inside its boundary so that
    transport/HTTP/provider failures surface as exceptions instead of
    returning empty DataFrames that masquerade as no-data coverage.
    """

    name = "yfinance"
    reconstruction_version = "reconstruction-v1"

    semantics = PriceSemantics(
        close="reconstructed_raw",
        close_basis="RECONSTRUCTED_RAW",
        normalized_close="split_normalized",
        adj_close="total_return_adjusted",
    )

    def __init__(
        self,
        *,
        requests_per_second: float = 4.0,
        max_retries: int = 3,
        backoff_seconds: float = 2.0,
        timeout_s: float = 10.0,
        clock: Callable[[], date] | None = None,
        actions_lookahead_days: int = 0,
    ) -> None:
        self._limiter = RateLimiter(requests_per_second)
        self.max_retries = max_retries
        self.backoff = backoff_seconds
        self.timeout = timeout_s
        self._clock = clock or (lambda: date.today())
        self._provider_version: str | None = None

    @property
    def provider_version(self) -> str:
        if self._provider_version is None:
            import yfinance as yf

            self._provider_version = str(getattr(yf, "__version__", "unknown"))
        return self._provider_version

    # -- error mapping -----------------------------------------------------

    def _classify_error(self, exc: Exception, ticker: str) -> Exception:
        """Map a yfinance exception into the neutral taxonomy."""
        name = type(exc).__name__
        if name in _NO_DATA_EXC_NAMES:
            return TickerFetchError(f"{ticker}: no data ({name})")
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status is not None:
            if status in (401, 403) or status >= 500:
                return ProviderSystemicError(f"{ticker}: HTTP {status}")
            if status == 404:
                return TickerFetchError(f"{ticker}: HTTP 404 (unknown ticker)")
            if status == 429:
                return ProviderSystemicError(f"{ticker}: HTTP 429 rate-limit")
        module = type(exc).__module__ or ""
        if name in ("HTTPError", "ConnectionError", "Timeout",
                    "TimeoutError") or "curl_cffi" in module:
            # transport-level failure without usable status
            return ProviderSystemicError(f"{ticker}: transport error: {name}")
        return TickerFetchError(f"{ticker}: {name}: {exc}")

    def _history_once(self, ticker: str, start: date, end: date):
        import yfinance as yf

        yf.config.debug.hide_exceptions = False
        t = yf.Ticker(ticker)
        hist = t.history(
            start=start.isoformat(),
            end=end.isoformat(),
            interval="1d",
            auto_adjust=False,
            timeout=self.timeout,
        )
        actions = t.actions  # full event stream, unbounded by window
        meta = dict(getattr(t, "history_metadata", {}) or {})
        return t, hist, actions, meta

    def fetch_history(
        self, ticker: str, start: date, end: date
    ) -> PriceFetchResult:
        """Fetch normalized bars + full corporate-action stream.

        Returns an empty PriceFetchResult-equivalent? No — per the v4
        taxonomy a no-data outcome is a coverage event; this adapter
        surfaces it by returning a result with empty bars (the known
        no-data exception classes are normalized here, not raised).
        """
        attempts = self.max_retries + 1
        last_exc: Exception | None = None
        for attempt in range(attempts):
            self._limiter.acquire()
            try:
                t, hist, actions, meta = self._history_once(ticker, start, end)
                break
            except Exception as exc:  # noqa: BLE001 — mapped below
                mapped = self._classify_error(exc, ticker)
                # Known no-data outcomes: normalize to empty result.
                if isinstance(mapped, TickerFetchError) and any(
                    n in str(mapped) for n in _NO_DATA_EXC_NAMES
                ):
                    return PriceFetchResult(
                        bars=pd.DataFrame(),
                        events=[],
                        normalization_cutoff=self._clock(),
                        provider_symbol=ticker,
                        currency=None,
                        meta={"no_data": True},
                    )
                if isinstance(mapped, TickerFetchError):
                    raise mapped from exc
                last_exc = mapped
                if attempt < attempts - 1:
                    time.sleep(self.backoff * (2 ** attempt))
                    continue
                raise mapped from exc
        else:  # pragma: no cover — defensive
            raise ProviderSystemicError(str(last_exc))

        events: list[ProviderEvent] = []
        if actions is not None and not actions.empty:
            for ts, row in actions.iterrows():
                ex = ts.date() if hasattr(ts, "date") else ts
                split = row.get("Stock Splits", 0) or 0
                div = row.get("Dividends", 0) or 0
                if split:
                    events.append(
                        ProviderEvent(
                            ex_date=ex,
                            factor_raw=repr(float(split)),
                            provider_event_type="Stock Splits",
                        )
                    )
                elif div:
                    # Ordinary cash dividends enter the corpus as records;
                    # classification decides transforming vs excludable.
                    events.append(
                        ProviderEvent(
                            ex_date=ex,
                            factor_raw=repr(float(div)),
                            provider_event_type="Dividends",
                        )
                    )

        if hist is None or hist.empty:
            return PriceFetchResult(
                bars=pd.DataFrame(),
                events=events,
                normalization_cutoff=self._clock(),
                provider_symbol=str(meta.get("symbol", ticker)),
                currency=meta.get("currency"),
                meta=meta,
            )

        df = hist.copy()
        df.index = pd.to_datetime(df.index)
        bars = pd.DataFrame(
            {
                "price_date": [d.date() for d in df.index],
                "normalized_close": df["Close"].astype(float).values,
                "adj_close": (
                    df["Adj Close"].astype(float).values
                    if "Adj Close" in df.columns
                    else None
                ),
                "volume": (
                    df["Volume"].astype(float).values
                    if "Volume" in df.columns
                    else None
                ),
            }
        )
        # V = the provider's normalization basis: its latest emitted
        # session at retrieval (R0.6). For a window ending at/around
        # today the fetched bars already reach it; for a bounded
        # historical window a tail probe establishes it.
        max_bar = max(bars["price_date"])
        today = self._clock()
        if (today - max_bar).days <= 10:
            cutoff = max_bar
        else:
            self._limiter.acquire()
            try:
                tail = t.history(period="5d", interval="1d",
                                 auto_adjust=False, timeout=self.timeout)
            except Exception as exc:  # noqa: BLE001
                mapped = self._classify_error(exc, ticker)
                if isinstance(mapped, TickerFetchError):
                    # Delisted/quiet ticker: latest emitted session IS the
                    # last bar in the fetched window — that is V.
                    cutoff = max_bar
                else:
                    raise mapped from exc
            else:
                cutoff = (
                    max(d.date() for d in pd.to_datetime(tail.index))
                    if tail is not None and not tail.empty
                    else max_bar
                )
        return PriceFetchResult(
            bars=bars,
            events=events,
            normalization_cutoff=cutoff,
            provider_symbol=str(meta.get("symbol", ticker)),
            currency=meta.get("currency"),
            meta=meta,
        )
