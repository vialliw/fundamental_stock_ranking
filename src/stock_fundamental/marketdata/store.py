from __future__ import annotations

import logging
import math
from datetime import date, datetime
from typing import Any, Iterable

import pandas as pd

logger = logging.getLogger(__name__)


class RowValidationError(Exception):
    """Batch-level structural failure (absent required column etc.)."""


class MarketPriceStore:
    """market_prices canonical cache + immutable reconstruction stores."""

    REQUIRED_COLS = {
        "ticker", "price_date", "close_basis", "price_status", "source",
        "provider_version", "retrieved_at",
    }

    def __init__(self, db, active_source: str) -> None:
        self.db = db
        self.active_source = active_source

    # -- row-domain validation (frozen expectations) -----------------------

    def validate_rows(
        self,
        rows: list[dict[str, Any]],
        window_start: date,
        window_end: date,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """Validate a normalized batch pre-upsert. Rejected rows are
        counted by reason, never coerced. Structural problems raise."""
        rejected: dict[str, int] = {
            "missing_close": 0,
            "non_finite_close": 0,
            "non_positive_close": 0,
            "misdated_row": 0,
            "duplicate_key": 0,
            "malformed_optional": 0,
            "state_matrix_violation": 0,
        }
        required = {"ticker", "price_date", "source"}
        seen_keys: set[tuple] = set()
        good: list[dict[str, Any]] = []
        for r in rows:
            if not required.issubset(r.keys()):
                raise RowValidationError(
                    f"absent required column in {set(r.keys())}"
                )
            key = (r["ticker"], r["price_date"], r["source"])
            if key in seen_keys:
                rejected["duplicate_key"] += 1
                continue
            seen_keys.add(key)
            d = r["price_date"]
            if not isinstance(d, date) or d < window_start or d > window_end:
                rejected["misdated_row"] += 1
                continue
            close = r.get("close")
            if close is None:
                if r.get("reconstruction_status") == "UNAVAILABLE":
                    pass  # NULL close is legal only in UNAVAILABLE
                else:
                    rejected["missing_close"] += 1
                    continue
            elif not isinstance(close, (int, float)) or isinstance(close, bool):
                rejected["non_finite_close"] += 1
                continue
            elif not math.isfinite(close):
                rejected["non_finite_close"] += 1
                continue
            elif close <= 0:
                rejected["non_positive_close"] += 1
                continue
            # state matrix: UNAVAILABLE => close must be NULL
            if (
                r.get("close_basis") == "RECONSTRUCTED_RAW"
                and r.get("reconstruction_status") == "UNAVAILABLE"
                and close is not None
            ):
                rejected["state_matrix_violation"] += 1
                continue
            # VALID => current factor-set hash + policy hash +
            # policy version must be present (never a VALID row
            # without its identity chain)
            if r.get("reconstruction_status") == "VALID":
                if (
                    not r.get("factor_set_hash")
                    or not r.get("reconstruction_policy_hash")
                    or not r.get("reconstruction_policy_version")
                ):
                    rejected["state_matrix_violation"] += 1
                    continue
            if r.get("close_basis") == "RAW":
                # NULL-on-RAW: every reconstruction-specific field NULL
                recon_fields = (
                    "normalized_close", "reconstruction_factor",
                    "factor_event_count", "factor_set_hash",
                    "reconstruction_version",
                    "reconstruction_policy_version",
                    "reconstruction_policy_hash", "normalization_cutoff",
                )
                if any(r.get(f) is not None for f in recon_fields):
                    rejected["state_matrix_violation"] += 1
                    continue
            good.append(r)
        return good, rejected

    # -- market_prices persistence ------------------------------------------

    def upsert_prices(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        df = pd.DataFrame(rows)
        self.db._con.register("mp_df", df)
        self.db._con.execute(
            """
            INSERT OR REPLACE INTO market_prices
            (ticker, price_date, close, normalized_close, split_adj_close,
             adj_close, volume, price_currency, close_basis,
             reconstruction_status, price_status, reconstruction_factor,
             factor_event_count, normalization_cutoff, factor_set_hash,
             reconstruction_version, reconstruction_policy_version,
             reconstruction_policy_hash, source, provider_version,
             provider_symbol, retrieved_at)
            SELECT ticker, price_date, close, normalized_close,
                   split_adj_close, adj_close, volume, price_currency,
                   close_basis, reconstruction_status, price_status,
                   reconstruction_factor, factor_event_count,
                   normalization_cutoff, factor_set_hash,
                   reconstruction_version, reconstruction_policy_version,
                   reconstruction_policy_hash, source, provider_version,
                   provider_symbol, retrieved_at::TIMESTAMP
            FROM mp_df
            """
        )
        self.db._con.unregister("mp_df")
        return len(df)

    def price_row_asof(
        self, ticker: str, asof: date, source: str | None = None
    ) -> dict[str, Any] | None:
        """PIT contract: row at MAX(price_date <= asof) for the given
        (or configured canonical) source only."""
        src = source or self.active_source
        df = self.db.query_df(
            "SELECT * FROM market_prices WHERE ticker = ? AND source = ? "
            "AND price_date <= ? ORDER BY price_date DESC LIMIT 1",
            [ticker, src, asof],
        )
        return None if df.empty else df.iloc[0].to_dict()

    def price_rows_asof(
        self,
        tickers: Iterable[str],
        asof: date,
        source: str | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Set-based PIT contract: ONE query returning the latest
        market_prices row per ticker at MAX(price_date <= asof) for the
        given (or configured canonical) source.

        Row selection is identical to price_row_asof — same WHERE
        (ticker, source, price_date <= asof; NULL price_date excluded by
        the <= predicate), same "latest price_date" ordering. Ties
        cannot differ: (ticker, price_date, source) is the PRIMARY KEY,
        so each ticker partition has at most one row per price_date and
        row_number() ORDER BY price_date DESC picks the same single
        candidate LIMIT 1 would. A ticker with no qualifying row is
        absent from the mapping (same as price_row_asof -> None)."""
        src = source or self.active_source
        tickers = list(tickers)
        if not tickers:
            return {}
        placeholders = ", ".join(["?"] * len(tickers))
        df = self.db.query_df(
            f"SELECT * FROM market_prices WHERE ticker IN ({placeholders}) "
            f"AND source = ? AND price_date <= ? "
            f"QUALIFY row_number() OVER ("
            f"PARTITION BY ticker ORDER BY price_date DESC) = 1",
            [*tickers, src, asof],
        )
        return {r["ticker"]: r for r in df.to_dict("records")}

    def price_coverage(
        self, tickers: Iterable[str], end: date, source: str | None = None
    ) -> pd.DataFrame:
        src = source or self.active_source
        tickers = list(tickers)
        if not tickers:
            return pd.DataFrame(
                columns=["ticker", "first_date", "last_date", "rows"]
            )
        placeholders = ", ".join(["?"] * len(tickers))
        return self.db.query_df(
            f"SELECT ticker, MIN(price_date) AS first_date, "
            f"MAX(price_date) AS last_date, COUNT(*) AS rows "
            f"FROM market_prices WHERE source = ? AND ticker IN "
            f"({placeholders}) AND price_date <= ? GROUP BY ticker",
            [src, *tickers, end],
        )

    # -- immutable stores ---------------------------------------------------

    def ensure_factor_set(self, row: dict[str, Any]) -> str:
        """INSERT-ONLY; re-encounter requires byte-for-byte equality."""
        h = row["factor_set_hash"]
        existing = self.db.query_df(
            "SELECT canonical_payload FROM market_factor_sets "
            "WHERE factor_set_hash = ?", [h]
        )
        if existing.empty:
            self.db.execute(
                "INSERT INTO market_factor_sets (factor_set_hash, "
                "canonical_payload, ticker, source, provider_version, "
                "reconstruction_version, normalization_cutoff, created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                [
                    h, row["canonical_payload"], row["ticker"],
                    row["source"], row["provider_version"],
                    row["reconstruction_version"],
                    row["normalization_cutoff"], row["created_at"],
                ],
            )
        else:
            stored = existing.iloc[0]["canonical_payload"]
            if stored != row["canonical_payload"]:
                raise ValueError(
                    f"factor_set_hash {h} payload mismatch — invariant "
                    "failure (hash collision or payload drift)"
                )
        return h

    def ensure_policy(self, row: dict[str, Any]) -> str:
        h = row["reconstruction_policy_hash"]
        existing = self.db.query_df(
            "SELECT canonical_payload FROM market_reconstruction_policies "
            "WHERE reconstruction_policy_hash = ?", [h]
        )
        if existing.empty:
            self.db.execute(
                "INSERT INTO market_reconstruction_policies "
                "(reconstruction_policy_hash, reconstruction_policy_version, "
                "canonical_payload, created_at) VALUES (?,?,?,?)",
                [
                    h, row["reconstruction_policy_version"],
                    row["canonical_payload"], row["created_at"],
                ],
            )
        else:
            if existing.iloc[0]["canonical_payload"] != row["canonical_payload"]:
                raise ValueError(
                    f"policy hash {h} payload mismatch — invariant failure"
                )
        return h

    def record_qualification(
        self,
        factor_set_hash: str,
        policy_hash: str,
        result: str,
        evidence_ref: str,
        validated_at: datetime,
    ) -> None:
        existing = self.db.query_df(
            "SELECT validation_result FROM "
            "reconstruction_qualification_history WHERE factor_set_hash=? "
            "AND reconstruction_policy_hash=?",
            [factor_set_hash, policy_hash],
        )
        if not existing.empty:
            if existing.iloc[0]["validation_result"] != result:
                raise ValueError(
                    "qualification pair result changed without a hash "
                    "change — a validity-affecting dependency must have "
                    "changed the hash"
                )
            return  # same-pair same-result is a no-op
        self.db.execute(
            "INSERT INTO reconstruction_qualification_history "
            "(factor_set_hash, reconstruction_policy_hash, "
            "validation_result, validation_evidence_ref, validated_at) "
            "VALUES (?,?,?,?,?)",
            [factor_set_hash, policy_hash, result, evidence_ref,
             validated_at],
        )

    def has_pass_qualification(
        self, factor_set_hash: str, policy_hash: str
    ) -> bool:
        df = self.db.query_df(
            "SELECT 1 FROM reconstruction_qualification_history WHERE "
            "factor_set_hash=? AND reconstruction_policy_hash=? AND "
            "validation_result='PASS'",
            [factor_set_hash, policy_hash],
        )
        return not df.empty

    def append_reconstruction_history_batch(
        self, rows: list[dict[str, Any]]
    ) -> None:
        """Batched variant — one INSERT for a ticker's rows (the full
        universe run is otherwise dominated by per-row roundtrips)."""
        if not rows:
            return
        df = pd.DataFrame(rows)
        self.db._con.register("hist_df", df)
        self.db._con.execute(
            """INSERT INTO market_price_reconstruction_history
               SELECT ticker, price_date, source, provider_version,
                      reconstruction_version, factor_set_hash,
                      reconstruction_policy_version,
                      reconstruction_policy_hash, normalized_close,
                      reconstruction_factor, factor_event_count,
                      computed_close, normalization_cutoff,
                      validation_result, failure_stage, failure_reason,
                      validation_evidence_ref, computed_at
               FROM hist_df"""
        )
        self.db._con.unregister("hist_df")

    def append_reconstruction_history(self, row: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT INTO market_price_reconstruction_history
               (ticker, price_date, source, provider_version,
                reconstruction_version, factor_set_hash,
                reconstruction_policy_version, reconstruction_policy_hash,
                normalized_close, reconstruction_factor,
                factor_event_count, computed_close, normalization_cutoff,
                validation_result, failure_stage, failure_reason,
                validation_evidence_ref, computed_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                row["ticker"], row["price_date"], row["source"],
                row["provider_version"], row["reconstruction_version"],
                row["factor_set_hash"], row["reconstruction_policy_version"],
                row["reconstruction_policy_hash"], row["normalized_close"],
                row["reconstruction_factor"], row["factor_event_count"],
                row["computed_close"], row["normalization_cutoff"],
                row["validation_result"], row["failure_stage"],
                row["failure_reason"], row["validation_evidence_ref"],
                row["computed_at"],
            ],
        )

    def record_invalidation(
        self,
        *,
        invalidation_id: str,
        ticker: str,
        source: str,
        dependency_change: str,
        dependency_ref: str,
        start: date,
        end: date,
        recorded_at: datetime,
    ) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO valuation_invalidation_events "
            "(invalidation_id, ticker, source, dependency_change, "
            "dependency_ref, affected_price_date_start, "
            "affected_price_date_end, recorded_at) VALUES (?,?,?,?,?,?,?,?)",
            [invalidation_id, ticker, source, dependency_change,
             dependency_ref, start, end, recorded_at],
        )

    def existing_price_row(
        self, ticker: str, price_date: date, source: str
    ) -> dict[str, Any] | None:
        df = self.db.query_df(
            "SELECT * FROM market_prices WHERE ticker=? AND price_date=? "
            "AND source=?", [ticker, price_date, source],
        )
        return None if df.empty else df.iloc[0].to_dict()

    def price_rows_for_ticker(
        self, ticker: str, source: str
    ) -> list[dict[str, Any]]:
        df = self.db.query_df(
            "SELECT * FROM market_prices WHERE ticker=? AND source=? "
            "ORDER BY price_date",
            [ticker, source],
        )
        return df.to_dict("records") if not df.empty else []

    def min_max_price_dates(
        self, ticker: str, source: str
    ) -> tuple[date | None, date | None]:
        df = self.db.query_df(
            "SELECT MIN(price_date) a, MAX(price_date) b FROM "
            "market_prices WHERE ticker=? AND source=?",
            [ticker, source],
        )
        if df.empty:
            return None, None
        a, b = df.iloc[0]["a"], df.iloc[0]["b"]
        if pd.isna(a) or pd.isna(b):
            return None, None
        return a, b
