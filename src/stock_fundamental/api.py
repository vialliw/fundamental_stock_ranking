"""HTTP API — per-ticker fundamental summary from persisted snapshots.

Serves the same ``StockProfile`` document as ``stock-profile --format json``
over HTTP, so the Streamlit charting app (or any HTTP client) can fetch the
summarized fundamentals for one ticker.

Concurrency contract (DuckDB single-file lock):

- Every request opens its own **read-only** connection and closes it before
  responding. A persistent connection is never held — an idle reader would
  block the ``daily`` pipeline's exclusive write lock.
- While ``daily`` (or any writer) holds the lock, connects fail with
  ``duckdb.IOException`` ("Could not set lock") — mapped to **503** with a
  ``Retry-After`` hint rather than 500, because the condition is transient.

Run: ``python -m stock_fundamental serve-api`` or
``uvicorn stock_fundamental.api:app``.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
from fastapi import FastAPI, HTTPException, Path as ApiPath, Query, Response

from .config.loader import (
    load_app_config,
    load_ranking_config,
    load_screens_config,
)
from .ranking.reasons import build_reasons
from .ranking.screens import ScreeningEngine
from .reporting.profile import (
    build_profile,
    render,
    screen_matches_for,
    to_json,
)

logger = logging.getLogger(__name__)

_DB_ENV = "STOCK_FUNDAMENTAL_API_DB"
_TICKER_RE = r"^[A-Za-z0-9.\-]{1,12}$"


def _connect_ro(db_path: Path) -> duckdb.DuckDBPyConnection:
    """Open a short-lived read-only connection; map lock/missing to 503."""
    try:
        return duckdb.connect(str(db_path), read_only=True)
    except duckdb.IOException as exc:
        # Not found, or the daily writer holds the exclusive lock.
        raise HTTPException(
            status_code=503,
            detail=f"fundamentals database unavailable: {exc}",
            headers={"Retry-After": "300"},
        ) from exc


def create_app(database: Path | str | None = None) -> FastAPI:
    """Build the API app. ``database`` overrides the configured DB path
    (tests, alternate snapshots); default is ``app.storage.database`` from
    config.yaml, overridable via the STOCK_FUNDAMENTAL_API_DB env var."""
    app_cfg = load_app_config()
    ranking_cfg = load_ranking_config()
    screens_cfg = load_screens_config()
    engine = ScreeningEngine(screens_cfg, ranking_cfg, app_cfg.valuation)

    if database is not None:
        db_path = Path(database)
    elif os.environ.get(_DB_ENV):
        db_path = Path(os.environ[_DB_ENV])
    else:
        db_path = Path(app_cfg.storage.database)

    app = FastAPI(
        title="stock-fundamental API",
        version="0.1.0",
        summary="Per-ticker summarized fundamentals from point-in-time "
                "ranking snapshots.",
    )

    def _query_df(sql: str, params: list[Any]):
        con = _connect_ro(db_path)
        try:
            return con.execute(sql, params).fetchdf()
        finally:
            con.close()

    def _latest_date() -> date | None:
        df = _query_df(
            "SELECT MAX(analysis_date) AS latest FROM ranking_results_default",
            [],
        )
        latest = df.iloc[0]["latest"]
        if latest is None or (hasattr(latest, "isna") and pd.isna(latest)):
            return None
        return latest if isinstance(latest, date) else latest.date()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/v1/fundamentals/{ticker}/dates")
    def analysis_dates(
        ticker: str = ApiPath(pattern=_TICKER_RE),
    ) -> dict[str, Any]:
        df = _query_df(
            "SELECT DISTINCT analysis_date FROM ranking_results_default "
            "WHERE ticker = ? ORDER BY 1",
            [ticker.upper()],
        )
        dates = [
            d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)[:10]
            for d in df["analysis_date"].tolist()
        ]
        return {"ticker": ticker.upper(), "dates": dates}

    @app.get("/api/v1/fundamentals/{ticker}")
    def fundamentals(
        response: Response,
        ticker: str = ApiPath(pattern=_TICKER_RE),
        date_: date | None = Query(default=None, alias="date"),
        format: str = Query(default="json", pattern="^(json|text)$"),
    ) -> Any:
        ticker = ticker.upper()
        analysis_date = date_ or _latest_date()
        if analysis_date is None:
            raise HTTPException(
                status_code=503,
                detail="no ranking results persisted; run the daily pipeline",
                headers={"Retry-After": "300"},
            )
        date_str = analysis_date.strftime("%Y-%m-%d")

        df = _query_df(
            "SELECT * FROM ranking_results_default "
            "WHERE analysis_date = ? AND ticker = ?",
            [date_str, ticker],
        )
        if df.empty:
            raise HTTPException(
                status_code=404,
                detail=f"no ranking row for {ticker} on {date_str}",
            )

        try:
            matches = screen_matches_for(df, engine)
            reasons = build_reasons(df.iloc[0], ranking_cfg)
            profile = build_profile(df.iloc[0], matches, reasons)
        except (KeyError, ValueError) as exc:
            # Persisted-data contract violation — a server-side data problem,
            # not a client error; never leak internals beyond the message.
            logger.exception("profile contract violation for %s", ticker)
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        if format == "text":
            return Response(
                content=render(profile, "text"), media_type="text/plain"
            )
        # to_json() is all Python-native — let FastAPI serialize it.
        response.headers["X-Analysis-Date"] = date_str
        return to_json(profile)

    return app


app = create_app()
