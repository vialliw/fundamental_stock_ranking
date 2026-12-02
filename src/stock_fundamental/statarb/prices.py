"""P4.0 price panel — flight `daily_close` consumer (read-only).

Contract: docs/DATA_SERVICE_API.md — ticket {"sql": <one SELECT>}, OHLCV
total-return adjusted; RawClose = unadjusted traded close (PIT-stable).
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd
import pyarrow.flight as flight
import yaml


def load_config(path: str | Path = "config/statarb.yaml") -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)["statarb"]


def _flight_query(sql: str, host: str, port: int, timeout: float = 300.0) -> pd.DataFrame:
    client = flight.FlightClient(f"grpc://{host}:{port}")
    client.wait_for_available(timeout=10)
    ticket = flight.Ticket(json.dumps({"sql": sql}).encode("utf-8"))
    reader = client.do_get(ticket, options=flight.FlightCallOptions(timeout=timeout))
    df = reader.read_all().to_pandas()
    df["Date"] = pd.to_datetime(df["Date"])
    return df


def fetch_price_panel(cfg: dict, tickers: list[str]) -> pd.DataFrame:
    """Full daily OHLCV for tickers + market factor from flight daily_close."""
    fl = cfg["flight"]
    tickers = sorted(set(tickers) | {fl["market_ticker"]})
    in_list = ",".join(f"'{t}'" for t in tickers)
    sql = (
        "SELECT Date, Ticker, Open, Close, RawClose, Volume "
        f"FROM daily_close WHERE Ticker IN ({in_list}) "
        f"AND Date >= '{fl['history_start']}' ORDER BY Date, Ticker"
    )
    return _flight_query(sql, fl["host"], fl["port"])


def load_or_fetch_panel(cfg: dict, refresh: bool = False) -> pd.DataFrame:
    """Cached price panel under out_dir; refresh=True re-pulls from flight."""
    out = Path(cfg["paths"]["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    cache = out / cfg["paths"]["price_cache"]
    if cache.exists() and not refresh:
        return pd.read_parquet(cache)
    con = duckdb.connect("data/fundamentals.duckdb", read_only=True)
    tickers = [r[0] for r in con.execute(
        "SELECT DISTINCT ticker FROM market_prices").fetchall()]
    con.close()
    df = fetch_price_panel(cfg, tickers)
    df.to_parquet(cache, index=False)
    return df


def pivot(df: pd.DataFrame, col: str) -> pd.DataFrame:
    """(Date × Ticker) matrix for a price column."""
    return df.pivot(index="Date", columns="Ticker", values=col).sort_index()
