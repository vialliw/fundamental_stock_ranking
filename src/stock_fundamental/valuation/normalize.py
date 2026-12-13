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


def persist_shares_outstanding(
    db: Any, rows: list[dict[str, Any]], processed_ciks: set[str] | None = None
) -> int:
    """Delete + insert for metric_name='shares_outstanding' only, in one
    transaction. Any failure rolls the delete back with the insert.
    Delete scope = `processed_ciks` when given (ciks the caller processed,
    including those emitting zero rows), else the ciks present in `rows`."""
    con = db._con
    con.execute("BEGIN TRANSACTION")
    try:
        # P5-T7 R48: scoped per-cik delete — only the ciks the caller
        # processed are rebuilt; unrelated rows are never wiped.
        if processed_ciks is not None:
            ciks = sorted(processed_ciks)
        else:
            ciks = sorted({r.get("cik") for r in rows if r.get("cik")})
        if ciks:
            ph = ", ".join(["?"] * len(ciks))
            con.execute(
                f"DELETE FROM normalized_facts WHERE metric_name = ? "
                f"AND cik IN ({ph})",
                [SHARES_METRIC_NAME, *ciks],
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
    return persist_shares_outstanding(
        db, all_rows, processed_ciks=set(companies["cik"]))


def collect_shares_outstanding_rows_db(
    db: Any,
    concept_cfg: XBRLConceptConfig,
    metric_name: str = SHARES_METRIC_NAME,
    ciks: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Collect every raw_facts row for ALL configured concepts (the
    canonical raw store — identical facts to the companyfacts source,
    available regardless of companyfacts_mode). `ciks` optionally scopes
    the collection (R48 per-cik rebuild)."""
    frames = []
    cik_clause = ""
    if ciks:
        ph = ", ".join(["?"] * len(ciks))
        cik_clause = f" AND cik IN ({ph})"
    for candidate in concept_cfg.concepts:
        taxonomy, concept = _split_concept(candidate)
        params: list[Any] = [taxonomy, concept] + (list(ciks) if ciks else [])
        df = db.query_df(
            "SELECT cik, ticker, taxonomy, concept, unit, value, "
            "start_date, end_date, instant_date, fy, fp, form, filed, "
            "frame, accn FROM raw_facts WHERE taxonomy = ? AND concept = ?"
            + cik_clause,
            params,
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


def reconcile_shares_coverage(db: Any) -> dict[str, Any]:
    """P5-T7 R48: reconcile sec_shares_facts coverage against existing
    normalized shares rows BEFORE any canonical-source switch — gaps are
    documented, never assumed complete."""
    sec = db.query_df(
        "SELECT DISTINCT cik FROM sec_shares_facts WHERE eligible"
    )["cik"].tolist()
    norm = db.query_df(
        "SELECT DISTINCT cik FROM normalized_facts WHERE metric_name = ?",
        [SHARES_METRIC_NAME],
    )["cik"].tolist()
    sec_set, norm_set = set(sec), set(norm)
    gaps = sorted(norm_set - sec_set)
    return {
        "sec_shares_ciks": len(sec_set),
        "normalized_ciks": len(norm_set),
        "covered_by_sec": len(norm_set & sec_set),
        "coverage_pct": round(100.0 * len(norm_set & sec_set) / max(1, len(norm_set)), 1),
        "gap_ciks": gaps,
    }


def collect_shares_outstanding_rows_sec(
    db: Any, ciks: list[str]
) -> list[dict[str, Any]]:
    """sec_shares_facts-sourced rows (filing-level acquisition) for `ciks`.
    Column map: accession_number->accn, filing_date->filed; instant_date is
    the share-count period."""
    if not ciks:
        return []
    ph = ", ".join(["?"] * len(ciks))
    df = db.query_df(
        f"SELECT cik, ticker, accession_number AS accn, form, "
        f"filing_date AS filed, instant_date, value, unit, concept "
        f"FROM sec_shares_facts WHERE eligible AND cik IN ({ph})", ciks)
    if df.empty:
        return []
    df = df.assign(
        metric_name=SHARES_METRIC_NAME,
        start_date=None, end_date=None, fy=None, fp="FY", frame=None,
    )
    return df.to_dict("records")


def normalize_shares_outstanding_db(
    db: Any,
    concept_cfg: XBRLConceptConfig,
) -> int:
    """P5-T7 R48: reconcile sec_shares_facts coverage first — covered ciks
    use the filing-level acquisition source; gap ciks fall back to raw_facts
    (documented, not assumed complete). Per-cik scoped delete."""
    rec = reconcile_shares_coverage(db)
    logger.info(
        "shares coverage: sec_shares_facts covers %d/%d normalized ciks "
        "(%.1f%%); %d gap ciks stay on raw_facts",
        rec["covered_by_sec"], rec["normalized_ciks"], rec["coverage_pct"],
        len(rec["gap_ciks"]),
    )
    sec_ciks = set(db.query_df(
        "SELECT DISTINCT cik FROM sec_shares_facts WHERE eligible")["cik"])
    rows = collect_shares_outstanding_rows_sec(db, sorted(sec_ciks))
    rows += collect_shares_outstanding_rows_db(
        db, concept_cfg, ciks=rec["gap_ciks"])
    processed = sec_ciks | set(rec["gap_ciks"])
    return persist_shares_outstanding(db, rows, processed_ciks=processed)
