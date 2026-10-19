"""Dedicated shares_outstanding normalization (P3.2 R1).

For `normalization_mode = "dedicated_all_explicit"` metrics the generic
first-match path never emits rows — this routine collects ALL
configured concepts per company, canonicalizes exact source-fact
duplicates on the complete R1 identity, and persists via delete +
insert for `metric_name='shares_outstanding'` only, in one
transaction (rollback restores prior rows; no other metric touched).
"""

from __future__ import annotations

import logging
from typing import Any

import pandas as pd

from ..config.models import XBRLConceptConfig
from ..fundamentals.normalize import _collect_concept_rows, _split_concept

logger = logging.getLogger(__name__)

SHARES_METRIC_NAME = "shares_outstanding"

# Complete R1 source-fact identity for exact-duplicate canonicalization.
_IDENTITY_COLS: tuple[str, ...] = (
    "cik",
    "ticker",
    "concept",
    "unit",
    "value",
    "start_date",
    "end_date",
    "instant_date",
    "filed",
    "form",
    "accn",
    "frame",
    "fy",
    "fp",
)


def collect_shares_outstanding_rows(
    cik: str,
    ticker: str,
    companyfacts: dict[str, Any],
    concept_cfg: XBRLConceptConfig,
    metric_name: str = SHARES_METRIC_NAME,
) -> list[dict[str, Any]]:
    """Collect every fact for ALL configured concepts (no first-match,
    no fallback), canonicalized on the full R1 identity."""
    facts_root = companyfacts.get("facts", {})
    rows: list[dict[str, Any]] = []
    for candidate in concept_cfg.concepts:
        taxonomy, concept = _split_concept(candidate)
        from ..fundamentals.normalize import _facts_for_concept

        units_facts = _facts_for_concept(facts_root, taxonomy, concept)
        if units_facts is None:
            continue
        rows.extend(
            _collect_concept_rows(
                cik, ticker, metric_name, taxonomy, concept, units_facts
            )
        )

    seen: set[tuple] = set()
    deduped: list[dict[str, Any]] = []
    for r in rows:
        key = tuple(r.get(k) for k in _IDENTITY_COLS)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)
    return deduped


def persist_shares_outstanding(db: Any, rows: list[dict[str, Any]]) -> int:
    """Delete + insert for metric_name='shares_outstanding' only, in one
    transaction. Any failure rolls the delete back with the insert."""
    con = db._con
    con.execute("BEGIN TRANSACTION")
    try:
        con.execute(
            "DELETE FROM normalized_facts WHERE metric_name = ?",
            [SHARES_METRIC_NAME],
        )
        if rows:
            df = pd.DataFrame(rows)
            for col in ("start_date", "end_date", "instant_date", "filed"):
                df[col] = pd.to_datetime(df[col], errors="coerce").dt.date
            con.register("shares_df", df)
            con.execute(
                """
                INSERT INTO normalized_facts
                SELECT cik, ticker, metric_name, concept, unit, value,
                       start_date, end_date, instant_date, fy, fp, form,
                       filed, frame, accn
                FROM shares_df
                """
            )
            con.unregister("shares_df")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return len(rows)


def normalize_shares_outstanding(
    db: Any,
    raw_store: Any,
    companies: pd.DataFrame,
    concept_cfg: XBRLConceptConfig,
    keep_row: Any | None = None,
) -> int:
    """Re-derive all shares_outstanding rows for the universe and
    persist them atomically. `keep_row` optionally filters emitted
    rows (e.g. the pipeline lookback window)."""
    all_rows: list[dict[str, Any]] = []
    for _, row in companies.iterrows():
        cik, ticker = row["cik"], row["ticker"]
        if not raw_store.exists("companyfacts", cik):
            continue
        companyfacts = raw_store.read("companyfacts", cik)
        rows = collect_shares_outstanding_rows(
            cik, ticker, companyfacts, concept_cfg
        )
        if keep_row is not None:
            rows = [r for r in rows if keep_row(r)]
        all_rows.extend(rows)
    return persist_shares_outstanding(db, all_rows)


def collect_shares_outstanding_rows_db(
    db: Any,
    concept_cfg: XBRLConceptConfig,
    metric_name: str = SHARES_METRIC_NAME,
) -> list[dict[str, Any]]:
    """Collect every raw_facts row for ALL configured concepts (the
    canonical raw store — identical facts to the companyfacts source,
    available regardless of companyfacts_mode)."""
    frames = []
    for candidate in concept_cfg.concepts:
        taxonomy, concept = _split_concept(candidate)
        df = db.query_df(
            "SELECT cik, ticker, taxonomy, concept, unit, value, "
            "start_date, end_date, instant_date, fy, fp, form, filed, "
            "frame, accn FROM raw_facts WHERE taxonomy = ? AND concept = ?",
            [taxonomy, concept],
        )
        if df.empty:
            continue
        df = df.assign(
            metric_name=metric_name,
            concept=f"{taxonomy}:{concept}",
        )
        frames.append(df)
    if not frames:
        return []
    rows = pd.concat(frames, ignore_index=True).to_dict("records")
    seen: set[tuple] = set()
    deduped: list[dict[str, Any]] = []
    for r in rows:
        key = tuple(r.get(k) for k in _IDENTITY_COLS)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)
    return deduped


def normalize_shares_outstanding_db(
    db: Any,
    concept_cfg: XBRLConceptConfig,
) -> int:
    """raw_facts-sourced dedicated normalization (production path —
    runs after insert_raw_facts, under any companyfacts_mode)."""
    rows = collect_shares_outstanding_rows_db(db, concept_cfg)
    return persist_shares_outstanding(db, rows)
