from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, Protocol

import pandas as pd


@dataclass(frozen=True)
class PriceSemantics:
    """Declared adjustment basis of each emitted price field."""

    close: Literal["raw", "reconstructed_raw"]
    close_basis: Literal["RAW", "RECONSTRUCTED_RAW"]
    normalized_close: Literal["split_normalized"] | None = None
    split_adj_close: Literal["split_adjusted"] | None = None
    adj_close: Literal["split_adjusted", "total_return_adjusted"] | None = None


@dataclass(frozen=True)
class ProviderEvent:
    """One corporate-action record as emitted by the provider stream."""

    ex_date: date
    factor_raw: str            # provider-exact text, retained verbatim
    provider_event_type: str   # e.g. "Stock Splits" / "Dividends"


@dataclass
class PriceFetchResult:
    """Normalized provider output crossing the adapter boundary.

    `bars` rows carry: price_date, normalized_close, adj_close, volume.
    `events` carries the corporate-action stream fetched to the provider
    normalization horizon V (never bounded by the price window's end).
    """
    bars: pd.DataFrame
    events: list[ProviderEvent]
    normalization_cutoff: date          # V actually used
    provider_symbol: str
    currency: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


class ProviderSystemicError(RuntimeError):
    """Demonstrably systemic provider condition (auth/session/service/
    network outage), where detectable by the adapter."""


class TickerFetchError(Exception):
    """Ticker-specific fetch/normalization failure."""


class PriceProvider(Protocol):
    name: str
    semantics: PriceSemantics
    provider_version: str          # provider release/version at retrieval
    reconstruction_version: str    # adapter reconstruction contract version

    def fetch_history(
        self, ticker: str, start: date, end: date
    ) -> PriceFetchResult: ...


_PROVIDER_REGISTRY: dict[str, type] = {}


def register_provider(name: str, cls: type) -> None:
    _PROVIDER_REGISTRY[name] = cls


def registered_provider_names() -> list[str]:
    return sorted(_PROVIDER_REGISTRY)


def get_provider_class(name: str) -> type:
    if name not in _PROVIDER_REGISTRY:
        raise KeyError(f"unregistered price provider: {name}")
    return _PROVIDER_REGISTRY[name]


def _register_builtin() -> None:
    # Lazy import so yfinance is not required for non-price code paths.
    from .yfinance_provider import YFinanceProvider

    register_provider(YFinanceProvider.name, YFinanceProvider)


_register_builtin()
