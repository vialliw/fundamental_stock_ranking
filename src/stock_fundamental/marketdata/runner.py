from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterable

import pandas as pd

from . import canonical
from .classify import EvidenceRegistry
from .events import MarketEventStore
from .provider import (
    PriceProvider,
    ProviderSystemicError,
    TickerFetchError,
    get_provider_class,
)
from .reconstruct import ReconstructionEngine
from .store import MarketPriceStore

logger = logging.getLogger(__name__)


class ProviderOutageError(RuntimeError):
    """Quantitative outage: consecutive-systemic probe or failure-rate
    abort per the frozen contract."""


def _price_status(last_date, asof: date, lag: int) -> str:
    if last_date is None or pd.isna(last_date):
        return "MISSING"
    return "STALE" if (asof - pd_to_date(last_date)).days > lag else "OK"


def run_prices(
    *,
    db,
    config,                       # MarketDataConfig
    tickers: Iterable[str],
    start: date,
    end: date,
    registry: EvidenceRegistry,
    clock: Callable[[], date] | None = None,
    provider: PriceProvider | None = None,
    revalidate_only: bool = False,
    fetch_workers: int | None = None,
) -> dict[str, Any]:
    """Fetch + reconstruct + persist prices for the universe.

    Implements the frozen outage contract (consecutive systemic abort,
    attempted/failed counting, rate abort after outage_min_attempts)
    and the reconstruction publication flow.
    """
    clock = clock or (lambda: date.today())
    md = config
    if provider is None:
        cls = get_provider_class(md.provider)
        provider = cls(
            requests_per_second=md.rate_limit.requests_per_second,
            max_retries=md.rate_limit.max_retries,
            backoff_seconds=md.rate_limit.backoff_seconds,
            timeout_s=md.provider_timeout_s,
            clock=clock,
        )
    source = provider.name

    # Build the reconstruction policy from config — the payload is
    # constructed from config values alone (governed input).
    policy_payload = canonical.policy_payload(
        provider=source,
        provider_version=provider.provider_version,
        reconstruction_version=md.reconstruction.reconstruction_version,
        qualified_classes=md.reconstruction.qualified_classes,
        classes={
            k: v.model_dump() for k, v in md.reconstruction.classes.items()
        },
        eligibility_rule_version=md.reconstruction.eligibility_rule_version,
    )
    policy_h, policy_bytes = canonical.policy_hash(policy_payload)
    engine = ReconstructionEngine(
        provider=source,
        provider_version=provider.provider_version,
        reconstruction_version=md.reconstruction.reconstruction_version,
        policy_payload=policy_payload,
        policy_hash=policy_h,
        qualified_classes=set(md.reconstruction.qualified_classes),
        eligibility_rule_version=md.reconstruction.eligibility_rule_version,
    )

    price_store = MarketPriceStore(db, active_source=source)
    event_store = MarketEventStore(db, registry)

    if revalidate_only:
        return revalidate(
            db=db, tickers=list(tickers), source=source,
            engine=engine, policy_h=policy_h, policy_bytes=policy_bytes,
            policy_payload=policy_payload,
            event_store=event_store, price_store=price_store,
        )

    # Policy store is ensured once per run (idempotent hash-identity).
    price_store.ensure_policy(
        {
            "reconstruction_policy_hash": policy_h,
            "reconstruction_policy_version": policy_payload["schema_version"],
            "canonical_payload": policy_bytes.decode("utf-8"),
            "created_at": datetime.utcnow(),
        }
    )

    attempted = 0
    failed = 0
    consecutive_systemic = 0
    covered: list[str] = []
    missing: list[str] = []
    rejected_total: dict[str, int] = {}
    recon_counts = {"VALID": 0, "UNAVAILABLE": 0, "RAW": 0}
    unavailable_by_class: dict[str, int] = {}
    factor_sets_new = 0
    ambiguous_tickers: list[str] = []
    # Per-run memoization for immutable-store existence checks —
    # identical pairs/hashes repeat thousands of times per ticker.
    seen_factor_sets: set[str] = set()
    seen_qualifications: set[tuple[str, str]] = set()

    # yfinance `end` is exclusive — the caller-facing `end` is an
    # inclusive window bound; map to end+1d for the provider call.
    fetch_end = end + timedelta(days=1)

    tickers = list(tickers)

    # Overlap window (calendar days) re-fetched past the last stored
    # date — absorbs provider corrections near the boundary while keeping
    # the tail fetch small.
    _DELTA_OVERLAP_DAYS = 14

    # Delta fetch: bound each ticker's fetch start by its stored coverage
    # instead of re-pulling the full history window every run. Only the
    # tail (last stored date minus overlap) is re-fetched — new bars are
    # reconstructed standalone from the *full* event corpus, and the
    # invalidation path below still repairs history on any event-corpus
    # change, so PIT parity and provenance are preserved. Tickers with no
    # stored rows fetch the complete window.
    coverage = price_store.price_coverage(tickers, end, source)
    last_dates = (
        {r["ticker"]: pd_to_date(r["last_date"]) for _, r in coverage.iterrows()}
        if not coverage.empty else {}
    )

    # Per-ticker effective fetch starts — precomputed so the network
    # fetches can run concurrently while delta-fetch semantics are
    # unchanged.
    eff_starts = [
        start if last_dates.get(t) is None
        else max(
            start, last_dates[t] - timedelta(days=_DELTA_OVERLAP_DAYS)
        )
        for t in tickers
    ]

    # Bounded fetch pool: ONLY provider.fetch_history runs on worker
    # threads. Results are collected strictly in ticker order into an
    # index-keyed dict (NOT as_completed order), so the processing loop
    # below — event ingest, reconstruction, single-writer persistence,
    # and the outage counters — runs serialized on the main thread in
    # deterministic order, identical to the serial path. A worker
    # Exception is captured during collection and re-raised at the same
    # control-flow point, keeping ProviderSystemicError /
    # TickerFetchError handling unchanged (non-Exception BaseExceptions
    # like KeyboardInterrupt propagate immediately instead). Because
    # every future is drained inside the `with` block, an outage abort
    # below never leaves fetches queued against a dead provider.
    # Pool width: the run_prices fetch_workers kwarg overrides the
    # market_data.fetch_workers config value (models.py bounds it to
    # [1, 16]; default 4).
    pool_workers = max(1, int(fetch_workers or md.fetch_workers))
    logger.info(
        "prices: fetch pool size %d for %d tickers",
        pool_workers, len(tickers),
    )
    fetched: dict[int, Any] = {}
    with ThreadPoolExecutor(
        max_workers=pool_workers, thread_name_prefix="price-fetch"
    ) as pool:
        futures = [
            pool.submit(provider.fetch_history, t, s, fetch_end)
            for t, s in zip(tickers, eff_starts)
        ]
        for fi, fut in enumerate(futures):
            try:
                fetched[fi] = fut.result()
            except Exception as exc:  # re-raised in ticker order
                fetched[fi] = exc
            # Non-Exception BaseExceptions (KeyboardInterrupt, SystemExit,
            # GeneratorExit) are NOT collected for the deferred re-raise:
            # they propagate out of this `with` block immediately, so a
            # main-thread Ctrl+C during a long fetch is not eaten until
            # the processing loop reaches that index. The executor's
            # __exit__ still runs shutdown(wait=True), draining in-flight
            # fetches before the interrupt continues up the stack.

    for i, ticker in enumerate(tickers, 1):
        entry = fetched[i - 1]
        try:
            if isinstance(entry, Exception):
                raise entry
            result = entry
        except ProviderSystemicError as exc:
            attempted += 1
            failed += 1
            consecutive_systemic += 1
            logger.warning("systemic provider error for %s: %s", ticker, exc)
            if consecutive_systemic >= md.outage_probe_n:
                raise ProviderOutageError(
                    f"{consecutive_systemic} consecutive systemic errors "
                    f"(probe={md.outage_probe_n}) — aborting"
                ) from exc
            _check_rate_abort(md, attempted, failed)
            continue
        except TickerFetchError as exc:
            attempted += 1
            failed += 1
            consecutive_systemic = 0
            logger.warning("ticker fetch failed for %s: %s", ticker, exc)
            _check_rate_abort(md, attempted, failed)
            continue
        attempted += 1
        consecutive_systemic = 0

        now = datetime.utcnow()
        cutoff = result.normalization_cutoff

        # 1. Event corpus intake (fail-closed) + stream-set diff
        summary = event_store.ingest_stream(
            ticker, source, result.events, now
        )
        if summary["ambiguous_correspondence"]:
            ambiguous_tickers.append(ticker)
        active_events = event_store.active_events(ticker, source)
        # normalize event rows for the engine (ex_date as date)
        for e in active_events:
            if not isinstance(e["ex_date"], date):
                e["ex_date"] = pd_to_date(e["ex_date"])

        # 1b. Dependency-closure invalidation (§3.6.7/R8): every event
        # change writes an immutable invalidation record with the frozen
        # conservative bounds AND triggers revalidation of the dependent
        # price rows (price leg: price_date < ex_date).
        if summary["changes"]:
            min_d, max_d = price_store.min_max_price_dates(ticker, source)
            if max_d is not None:
                for ch in summary["changes"]:
                    earliest_pre = None
                    for exd in ch["ex_dates"]:
                        pre = db.query_df(
                            "SELECT MIN(price_date) m FROM market_prices "
                            "WHERE ticker=? AND source=? AND price_date < ?",
                            [ticker, source, exd],
                        ).iloc[0]["m"]
                        if pre is not None and str(pre) != "NaT":
                            pre_d = pd_to_date(pre)
                            earliest_pre = (
                                pre_d
                                if earliest_pre is None or pre_d < earliest_pre
                                else earliest_pre
                            )
                    inv_start = (
                        earliest_pre
                        if earliest_pre is not None
                        else min(ch["ex_dates"])
                    )
                    inv_end = pd_to_date(max_d)
                    change_map = {
                        "added": "event_identity",
                        "removed": "event_identity",
                        "updated": "factor",
                    }
                    inv_id = (
                        f"{ticker}|{source}|{ch['event_lineage_id']}|"
                        f"{ch['kind']}|{now.isoformat()}"
                    )
                    price_store.record_invalidation(
                        invalidation_id=inv_id,
                        ticker=ticker, source=source,
                        dependency_change=change_map.get(
                            ch["kind"], "event_identity"
                        ),
                        dependency_ref=str(ch["event_lineage_id"]),
                        start=inv_start, end=inv_end,
                        recorded_at=now,
                    )
                # Revalidate dependent rows under the new event set:
                # recompute reconstruction over the closure and republish.
                affected = db.query_df(
                    "SELECT * FROM market_prices WHERE ticker=? AND "
                    "source=? ORDER BY price_date",
                    [ticker, source],
                ).to_dict("records")
                for row in affected:
                    d = pd_to_date(row["price_date"])
                    outcome = engine.compute(
                        ticker=ticker, price_date=d, source=source,
                        normalized_close=float(row["normalized_close"]),
                        events=active_events, cutoff=cutoff,
                        stored_close=(
                            float(row["close"])
                            if pd.notna(row["close"])
                            else None
                        ),
                    )
                    new_status = (
                        "VALID" if outcome.validation_result == "PASS"
                        else "UNAVAILABLE"
                    )
                    price_store.append_reconstruction_history(
                        {
                            "ticker": ticker, "price_date": d,
                            "source": source,
                            "provider_version": outcome.provider_version,
                            "reconstruction_version":
                                outcome.reconstruction_version,
                            "factor_set_hash": outcome.factor_set_hash,
                            "reconstruction_policy_version":
                                outcome.reconstruction_policy_version,
                            "reconstruction_policy_hash":
                                outcome.reconstruction_policy_hash,
                            "normalized_close": outcome.normalized_close,
                            "reconstruction_factor":
                                outcome.reconstruction_factor,
                            "factor_event_count":
                                outcome.factor_event_count,
                            "computed_close": outcome.computed_close,
                            "normalization_cutoff": cutoff,
                            "validation_result": outcome.validation_result,
                            "failure_stage": outcome.failure_stage,
                            "failure_reason": outcome.failure_reason,
                            "validation_evidence_ref":
                                outcome.validation_evidence_ref,
                            "computed_at": now,
                        }
                    )
                    if outcome.factor_set_hash:
                        price_store.ensure_factor_set(
                            {
                                "factor_set_hash": outcome.factor_set_hash,
                                "canonical_payload":
                                    outcome.factor_set_payload.decode("utf-8"),
                                "ticker": ticker, "source": source,
                                "provider_version": outcome.provider_version,
                                "reconstruction_version":
                                    outcome.reconstruction_version,
                                "normalization_cutoff": cutoff,
                                "created_at": now,
                            }
                        )
                        price_store.record_qualification(
                            outcome.factor_set_hash, policy_h,
                            outcome.qualification_result,
                            outcome.validation_evidence_ref, now,
                        )
                    db.execute(
                        "UPDATE market_prices SET close=?, "
                        "reconstruction_status=?, reconstruction_factor=?, "
                        "factor_event_count=?, factor_set_hash=?, "
                        "reconstruction_policy_hash=?, "
                        "reconstruction_policy_version=?, "
                        "normalization_cutoff=?, retrieved_at=? "
                        "WHERE ticker=? AND price_date=? AND source=?",
                        [
                            outcome.computed_close if new_status == "VALID"
                            else None,
                            new_status,
                            outcome.reconstruction_factor,
                            outcome.factor_event_count,
                            outcome.factor_set_hash,
                            outcome.reconstruction_policy_hash,
                            outcome.reconstruction_policy_version,
                            cutoff, now,
                            ticker, d, source,
                        ],
                    )

        if result.bars.empty:
            missing.append(ticker)
            continue

        # 2. Per-row reconstruction + persistence (batched per ticker —
        # per-row roundtrips are the dominant cost at universe scale)
        rows: list[dict[str, Any]] = []
        hist_rows: list[dict[str, Any]] = []
        for _, bar in result.bars.iterrows():
            d = bar["price_date"]
            # completed-bars-only: exclude the current provider trading
            # date unless provably final (conservative: exclude today)
            if d >= clock():
                continue
            outcome = engine.compute(
                ticker=ticker,
                price_date=d,
                source=source,
                normalized_close=float(bar["normalized_close"]),
                events=active_events,
                cutoff=cutoff,
            )
            hist_rows.append(
                {
                    "ticker": ticker, "price_date": d, "source": source,
                    "provider_version": outcome.provider_version,
                    "reconstruction_version": outcome.reconstruction_version,
                    "factor_set_hash": outcome.factor_set_hash,
                    "reconstruction_policy_version":
                        outcome.reconstruction_policy_version,
                    "reconstruction_policy_hash":
                        outcome.reconstruction_policy_hash,
                    "normalized_close": outcome.normalized_close,
                    "reconstruction_factor": outcome.reconstruction_factor,
                    "factor_event_count": outcome.factor_event_count,
                    "computed_close": outcome.computed_close,
                    "normalization_cutoff": cutoff,
                    "validation_result": outcome.validation_result,
                    "failure_stage": outcome.failure_stage,
                    "failure_reason": outcome.failure_reason,
                    "validation_evidence_ref":
                        outcome.validation_evidence_ref,
                    "computed_at": now,
                }
            )
            if outcome.factor_set_hash:
                if outcome.factor_set_hash not in seen_factor_sets:
                    price_store.ensure_factor_set(
                        {
                            "factor_set_hash": outcome.factor_set_hash,
                            "canonical_payload":
                                outcome.factor_set_payload.decode("utf-8"),
                            "ticker": ticker, "source": source,
                            "provider_version": outcome.provider_version,
                            "reconstruction_version":
                                outcome.reconstruction_version,
                            "normalization_cutoff": cutoff,
                            "created_at": now,
                        }
                    )
                    seen_factor_sets.add(outcome.factor_set_hash)
                pair = (outcome.factor_set_hash, policy_h)
                if pair not in seen_qualifications:
                    # Pair-level qualification is recorded for PASS
                    # *and* FAIL alike (immutable per (factor_set,
                    # policy)); same-pair same-result is a no-op, a
                    # conflict raises — the frozen invariant.
                    price_store.record_qualification(
                        outcome.factor_set_hash, policy_h,
                        outcome.qualification_result,
                        outcome.validation_evidence_ref, now,
                    )
                    seen_qualifications.add(pair)
                status = (
                    "VALID" if outcome.validation_result == "PASS"
                    else "UNAVAILABLE"
                )
            else:
                status = "UNAVAILABLE"
            if status == "UNAVAILABLE":
                for e in outcome.window_events:
                    c = e.get("canonical_event_class", "UNKNOWN")
                    unavailable_by_class[c] = (
                        unavailable_by_class.get(c, 0) + 1
                    )

            # Ambiguous stream-set correspondence is fail-closed: no
            # row for this ticker may publish VALID while lineage is
            # unresolved (R6/R13m).
            if summary["ambiguous_correspondence"] and status == "VALID":
                status = "UNAVAILABLE"
                unavailable_by_class["AMBIGUOUS_CORRESPONDENCE"] = (
                    unavailable_by_class.get("AMBIGUOUS_CORRESPONDENCE", 0) + 1
                )

            if status == "VALID":
                close_val = outcome.computed_close
                recon_counts["VALID"] += 1
            else:
                close_val = None
                recon_counts["UNAVAILABLE"] += 1

            rows.append(
                {
                    "ticker": ticker,
                    "price_date": d,
                    "close": close_val,
                    "normalized_close": float(bar["normalized_close"]),
                    "split_adj_close": None,
                    "adj_close": (
                        float(bar["adj_close"])
                        if bar.get("adj_close") is not None
                        and bar["adj_close"] == bar["adj_close"]
                        else None
                    ),
                    "volume": (
                        float(bar["volume"])
                        if bar.get("volume") is not None
                        and bar["volume"] == bar["volume"]
                        else None
                    ),
                    "price_currency": result.currency,
                    "close_basis": "RECONSTRUCTED_RAW",
                    "reconstruction_status": status,
                    "price_status": "OK",
                    "reconstruction_factor": outcome.reconstruction_factor,
                    "factor_event_count": outcome.factor_event_count,
                    "normalization_cutoff": cutoff,
                    "factor_set_hash": outcome.factor_set_hash,
                    "reconstruction_version":
                        outcome.reconstruction_version,
                    "reconstruction_policy_version":
                        outcome.reconstruction_policy_version,
                    "reconstruction_policy_hash":
                        outcome.reconstruction_policy_hash,
                    "source": source,
                    "provider_version": outcome.provider_version,
                    "provider_symbol": result.provider_symbol,
                    "retrieved_at": now,
                }
            )

        good, rejected = price_store.validate_rows(rows, start, end)
        for k, v in rejected.items():
            rejected_total[k] = rejected_total.get(k, 0) + v
        price_store.append_reconstruction_history_batch(hist_rows)
        # chunked upserts
        for j in range(0, len(good), md.upsert_chunk_rows):
            price_store.upsert_prices(good[j : j + md.upsert_chunk_rows])
        covered.append(ticker)

        if i % md.progress_every_tickers == 0:
            logger.info("prices: %d/%d tickers processed", i, len(tickers))

        _check_rate_abort(md, attempted, failed)

    coverage = price_store.price_coverage(covered, end)
    stale_n = 0
    if not coverage.empty:
        for _, r in coverage.iterrows():
            if _price_status(r["last_date"], end, md.max_price_lag_days) == "STALE":
                stale_n += 1

    report = {
        "universe": len(tickers),
        "attempted": attempted,
        "failed": failed,
        "covered": len(covered),
        "coverage_pct": (
            100.0 * len(covered) / len(tickers) if tickers else 0.0
        ),
        "missing_tickers": missing,
        "window": [start.isoformat(), end.isoformat()],
        "stale": stale_n,
        "rejected_rows": rejected_total,
        "reconstruction": {
            "valid": recon_counts["VALID"],
            "unavailable": recon_counts["UNAVAILABLE"],
            "raw": recon_counts["RAW"],
            "unavailable_by_class": unavailable_by_class,
            "ambiguous_correspondence_tickers": ambiguous_tickers,
        },
    }
    return report


def _check_rate_abort(md, attempted: int, failed: int) -> None:
    if (
        attempted >= md.outage_min_attempts
        and attempted > 0
        and failed / attempted > md.max_failure_rate
    ):
        raise ProviderOutageError(
            f"failure rate {failed}/{attempted} > {md.max_failure_rate} "
            f"after {attempted} attempts — aborting"
        )


def pd_to_date(v) -> date:
    # datetime and pandas.Timestamp -> plain date
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def revalidate(
    *,
    db,
    tickers: list[str],
    source: str,
    engine: ReconstructionEngine,
    policy_h: str,
    policy_bytes: bytes,
    policy_payload: dict[str, Any],
    event_store: MarketEventStore,
    price_store: MarketPriceStore,
) -> dict[str, Any]:
    """Recompute reconstruction over stored rows under the CURRENT event
    corpus + policy — the dependency-closure / --revalidate path (R8).

    Recomputes each stored row's reconstruction; updates
    ``reconstruction_status``/``close`` in place (identical values are a
    no-op). Never fabricates hashes; every computation appends history.
    Pair-level qualification records the eligibility result only —
    row-arithmetic consistency is not a factor-set/pair input.
    """
    # Policy store is ensured once — revalidate must be self-contained
    # so it can repopulate a rebuilt derivation state.
    now = datetime.utcnow()
    price_store.ensure_policy(
        {
            "reconstruction_policy_hash": policy_h,
            "reconstruction_policy_version":
                policy_payload["schema_version"],
            "canonical_payload": policy_bytes.decode("utf-8"),
            "created_at": now,
        }
    )
    counts = {"tickers": 0, "rows": 0, "valid": 0, "unavailable": 0}
    seen_factor_sets: set[str] = set()
    seen_qualifications: set[tuple[str, str]] = set()
    for i, ticker in enumerate(tickers, 1):
        rows = db.query_df(
            "SELECT * FROM market_prices WHERE ticker=? AND source=? "
            "ORDER BY price_date", [ticker, source],
        ).to_dict("records")
        if not rows:
            continue
        counts["tickers"] += 1
        active = event_store.active_events(ticker, source)
        for e in active:
            if not isinstance(e["ex_date"], date):
                e["ex_date"] = pd_to_date(e["ex_date"])
        hist_rows: list[dict[str, Any]] = []
        upd_rows: list[dict[str, Any]] = []
        for row in rows:
            d = pd_to_date(row["price_date"])
            if not pd.notna(row.get("normalized_close")):
                continue
            cutoff = (
                pd_to_date(row["normalization_cutoff"])
                if pd.notna(row.get("normalization_cutoff"))
                else d
            )
            outcome = engine.compute(
                ticker=ticker, price_date=d, source=source,
                normalized_close=float(row["normalized_close"]),
                events=active, cutoff=cutoff,
                stored_close=(
                    float(row["close"])
                    if pd.notna(row["close"])
                    else None
                ),
            )
            status = (
                "VALID" if outcome.validation_result == "PASS"
                else "UNAVAILABLE"
            )
            hist_rows.append(
                {
                    "ticker": ticker, "price_date": d, "source": source,
                    "provider_version": outcome.provider_version,
                    "reconstruction_version":
                        outcome.reconstruction_version,
                    "factor_set_hash": outcome.factor_set_hash,
                    "reconstruction_policy_version":
                        outcome.reconstruction_policy_version,
                    "reconstruction_policy_hash":
                        outcome.reconstruction_policy_hash,
                    "normalized_close": outcome.normalized_close,
                    "reconstruction_factor": outcome.reconstruction_factor,
                    "factor_event_count": outcome.factor_event_count,
                    "computed_close": outcome.computed_close,
                    "normalization_cutoff": cutoff,
                    "validation_result": outcome.validation_result,
                    "failure_stage": outcome.failure_stage,
                    "failure_reason": outcome.failure_reason,
                    "validation_evidence_ref":
                        outcome.validation_evidence_ref,
                    "computed_at": now,
                }
            )
            if outcome.factor_set_hash:
                if outcome.factor_set_hash not in seen_factor_sets:
                    price_store.ensure_factor_set(
                        {
                            "factor_set_hash": outcome.factor_set_hash,
                            "canonical_payload":
                                outcome.factor_set_payload.decode("utf-8"),
                            "ticker": ticker, "source": source,
                            "provider_version": outcome.provider_version,
                            "reconstruction_version":
                                outcome.reconstruction_version,
                            "normalization_cutoff": cutoff,
                            "created_at": now,
                        }
                    )
                    seen_factor_sets.add(outcome.factor_set_hash)
                pair = (outcome.factor_set_hash, policy_h)
                if pair not in seen_qualifications:
                    price_store.record_qualification(
                        outcome.factor_set_hash, policy_h,
                        outcome.qualification_result,
                        outcome.validation_evidence_ref, now,
                    )
                    seen_qualifications.add(pair)
            upd_rows.append(
                {
                    "ticker": ticker, "price_date": d, "source": source,
                    "close": (
                        outcome.computed_close
                        if status == "VALID" else None
                    ),
                    "reconstruction_status": status,
                    "reconstruction_factor": outcome.reconstruction_factor,
                    "factor_event_count": outcome.factor_event_count,
                    "factor_set_hash": outcome.factor_set_hash,
                    "reconstruction_policy_hash":
                        outcome.reconstruction_policy_hash,
                    "reconstruction_policy_version":
                        outcome.reconstruction_policy_version,
                    "retrieved_at": now,
                }
            )
            counts["rows"] += 1
            counts["valid" if status == "VALID" else "unavailable"] += 1
        price_store.append_reconstruction_history_batch(hist_rows)
        if upd_rows:
            # Single set-based update per ticker — per-row UPDATEs are
            # the dominant cost at universe scale.
            upd_df = pd.DataFrame(upd_rows)
            upd_df["price_date"] = pd.to_datetime(
                upd_df["price_date"]
            ).dt.date
            db._con.register("upd_df", upd_df)
            try:
                db._con.execute(
                    "UPDATE market_prices m SET "
                    "close=s.close, reconstruction_status="
                    "s.reconstruction_status, reconstruction_factor="
                    "s.reconstruction_factor, factor_event_count="
                    "s.factor_event_count, factor_set_hash="
                    "s.factor_set_hash, reconstruction_policy_hash="
                    "s.reconstruction_policy_hash, "
                    "reconstruction_policy_version="
                    "s.reconstruction_policy_version, retrieved_at="
                    "s.retrieved_at "
                    "FROM upd_df s WHERE m.ticker=s.ticker AND "
                    "m.price_date=s.price_date AND m.source=s.source"
                )
            finally:
                db._con.unregister("upd_df")
        if i % 100 == 0:
            logger.info("revalidate: %d/%d tickers processed", i,
                        len(tickers))
    return {"revalidated": counts}
