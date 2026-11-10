"""PERF-T1: profile the rank/valuation phase bottleneck (investigate-only).

Reproduces the valuation half of `_valuation_merge` (cli.py) on a TEMP COPY
of data/fundamentals.duckdb. NEVER point --db at the production file in a
mode that writes (`detect` may INSERT catch-up events; `recompute` is
read-only). One heavy probe per invocation:

  detect     time governance verification + catch-up detection fallbacks
             (verify_snapshot_manifests / detect_diff_gaps /
             detect_uncovered_rows / verify_diff_completeness)
  recompute  profile ONE InvalidationConsumer._recompute call (the unit
             the P3.1 drain runs per (event, analysis_date)) — repeatable
             via --repeat / --ticker / --date
  engine     cProfile compute_valuation over the full 1125-ticker universe
  full       cProfile compute_valuation_with_registry (engine + overlay)
  overlay    engine frame once (unprofiled), then cProfile
             apply_registry_market_cap alone — marginal registry cost
  issuer     per-CIK timing sweep of registry.issuer_market_cap over every
             registry cik + a non-registry control group — mean/p95 and
             per-issuer query counts

Every mode wraps the DuckDB connection with a query counter so the report
can separate DuckDB time from Python time. Results print to stdout and are
written as JSON (+ .pstats for cProfile modes) under --out.

Usage:
    python scripts/profile_rank_phase.py --db %TEMP%/perf_rank/work.duckdb \
        --mode recompute --ticker ARWR --date 2026-11-06
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import pstats
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

PRICE_SOURCE = "yfinance"
CALENDAR = "XNYS"
MAX_LAG = 7


# ----------------------------------------------------------------- db shim


class CountingConn:
    """Wrap a duckdb connection: count execute() calls + elapsed time."""

    def __init__(self, con: Any) -> None:
        self._con = con
        self.queries = 0
        self.sql_time = 0.0
        self.slowest: list[tuple[float, str]] = []

    def execute(self, sql: str, params: Any = None) -> Any:
        self.queries += 1
        t0 = time.perf_counter()
        try:
            return self._con.execute(sql, params or [])
        finally:
            dt = time.perf_counter() - t0
            self.sql_time += dt
            self.slowest.append((dt, sql[:160].replace("\n", " ")))

    def __getattr__(self, k: str) -> Any:
        return getattr(self._con, k)


class CountingDB:
    """DuckDBManager-compatible facade over a CountingConn."""

    def __init__(self, path: str) -> None:
        self._con = CountingConn(duckdb.connect(path))

    def execute(self, sql: str, params: Any = None) -> Any:
        return self._con.execute(sql, params)

    def query_df(self, sql: str, params: Any = None) -> pd.DataFrame:
        return self._con.execute(sql, params or []).fetchdf()

    def close(self) -> None:
        self._con._con.close()


# ------------------------------------------------------------- profiling


def profile_call(fn, out_dir: Path, tag: str) -> dict[str, Any]:
    """Run fn under cProfile; dump pstats + top rows; return summary."""
    pr = cProfile.Profile()
    t0 = time.perf_counter()
    pr.enable()
    result = fn()
    pr.disable()
    wall = time.perf_counter() - t0
    pr.dump_stats(str(out_dir / f"{tag}.pstats"))
    buf = io.StringIO()
    st = pstats.Stats(pr, stream=buf)
    st.sort_stats("cumulative").print_stats(30)
    st.sort_stats("tottime").print_stats(30)
    txt = buf.getvalue()
    (out_dir / f"{tag}_profile.txt").write_text(txt)
    return {"wall_s": round(wall, 3), "result_rows": len(result) if hasattr(result, "__len__") else None}


def db_stats(db: CountingDB, top: int = 15) -> dict[str, Any]:
    slow = sorted(db._con.slowest, reverse=True)[:top]
    return {
        "query_count": db._con.queries,
        "sql_time_s": round(db._con.sql_time, 3),
        "slowest_queries": [
            {"s": round(s, 3), "sql": sql} for s, sql in slow
        ],
    }


def reset(db: CountingDB) -> None:
    db._con.queries = 0
    db._con.sql_time = 0.0
    db._con.slowest = []


# ------------------------------------------------------------------ modes


def mode_detect(db: CountingDB, out_dir: Path) -> dict[str, Any]:
    from stock_fundamental.valuation.consumer import (
        detect_diff_gaps,
        detect_uncovered_rows,
        verify_diff_completeness,
        verify_snapshot_manifests,
    )

    out: dict[str, Any] = {}
    t0 = time.perf_counter()
    verify_snapshot_manifests(db)
    out["verify_snapshot_manifests_s"] = round(time.perf_counter() - t0, 3)

    t0 = time.perf_counter()
    gap_events = detect_diff_gaps(db)
    out["detect_diff_gaps_s"] = round(time.perf_counter() - t0, 3)
    out["detect_diff_gaps_events"] = len(gap_events)

    t0 = time.perf_counter()
    uncov_events = detect_uncovered_rows(db)
    out["detect_uncovered_rows_s"] = round(time.perf_counter() - t0, 3)
    out["detect_uncovered_rows_events"] = len(uncov_events)

    versions = [
        int(r["map_version"])
        for r in db.query_df(
            "SELECT DISTINCT map_version FROM governance_snapshots"
        ).to_dict("records")
    ]
    t0 = time.perf_counter()
    for v in versions:
        verify_diff_completeness(db, v)
    out["verify_diff_completeness_s"] = round(time.perf_counter() - t0, 3)
    out.update(db_stats(db))
    return out


def mode_recompute(
    db: CountingDB, out_dir: Path, ticker: str, d: date, repeat: int
) -> dict[str, Any]:
    from stock_fundamental.valuation.consumer import InvalidationConsumer

    consumer = InvalidationConsumer(
        db, PRICE_SOURCE, max_price_lag_days=MAX_LAG, exchange_calendar=CALENDAR
    )
    runs = []
    for i in range(repeat):
        reset(db)
        stats = profile_call(
            lambda: consumer._recompute([ticker], d), out_dir, f"recompute_{ticker}_{d}_{i}"
        )
        stats.update(db_stats(db, top=8))
        runs.append(stats)
        print(f"  recompute[{i}] {ticker}@{d}: {stats['wall_s']}s, "
              f"{stats['query_count']} queries, sql={stats['sql_time_s']}s", flush=True)
    walls = [r["wall_s"] for r in runs]
    return {"runs": runs, "mean_wall_s": round(sum(walls) / len(walls), 3)}


def mode_engine(db: CountingDB, out_dir: Path, d: date) -> dict[str, Any]:
    from stock_fundamental.valuation.engine import compute_valuation

    stats = profile_call(
        lambda: compute_valuation(
            db, d, PRICE_SOURCE, max_price_lag_days=MAX_LAG,
            exchange_calendar=CALENDAR,
        ),
        out_dir, "engine_full",
    )
    stats.update(db_stats(db))
    return stats


def mode_full(db: CountingDB, out_dir: Path, d: date) -> dict[str, Any]:
    from stock_fundamental.valuation.consumer import compute_valuation_with_registry

    stats = profile_call(
        lambda: compute_valuation_with_registry(
            db, d, PRICE_SOURCE, max_price_lag_days=MAX_LAG,
            exchange_calendar=CALENDAR,
        ),
        out_dir, "full_registry",
    )
    stats.update(db_stats(db))
    return stats


def mode_overlay(db: CountingDB, out_dir: Path, d: date) -> dict[str, Any]:
    from stock_fundamental.marketdata.store import MarketPriceStore
    from stock_fundamental.valuation.consumer import apply_registry_market_cap
    from stock_fundamental.valuation.engine import compute_valuation

    t0 = time.perf_counter()
    vdf = compute_valuation(
        db, d, PRICE_SOURCE, max_price_lag_days=MAX_LAG,
        exchange_calendar=CALENDAR,
    )
    engine_s = time.perf_counter() - t0
    base = db_stats(db)
    reset(db)
    store = MarketPriceStore(db, PRICE_SOURCE)
    stats = profile_call(
        lambda: apply_registry_market_cap(
            db, vdf, d, PRICE_SOURCE,
            exchange_calendar=CALENDAR, price_store=store,
        ),
        out_dir, "overlay_only",
    )
    stats.update(db_stats(db))
    stats["engine_wall_s_unprofiled"] = round(engine_s, 3)
    stats["engine_queries"] = base["query_count"]
    stats["engine_sql_time_s"] = base["sql_time_s"]
    return stats


def mode_issuer(db: CountingDB, out_dir: Path, d: date) -> dict[str, Any]:
    from stock_fundamental.marketdata.store import MarketPriceStore
    from stock_fundamental.valuation import bindings as registry
    from stock_fundamental.valuation.calendar import session_close

    store = MarketPriceStore(db, PRICE_SOURCE)
    ciks = [
        str(r["cik"])
        for r in db.query_df(
            "SELECT DISTINCT cik FROM class_bindings"
        ).to_dict("records")
    ]
    close_ts = session_close(d, CALENDAR)
    # events for all candidate leg targets, prefetched once (mirrors
    # apply_registry_market_cap's events_for cache)
    targets = {
        str(r["target_ticker"])
        for r in db.query_df(
            "SELECT DISTINCT target_ticker FROM class_bindings "
            "WHERE target_ticker IS NOT NULL"
        ).to_dict("records")
    }
    ev_rows = db.query_df(
        "SELECT * FROM market_corporate_actions WHERE source = ?",
        [PRICE_SOURCE],
    ).to_dict("records")
    events_by: dict[str, list[dict[str, Any]]] = {t: [] for t in targets}
    for r in ev_rows:
        if r["ticker"] in events_by:
            events_by[r["ticker"]].append(r)

    per_issuer = []
    for cik in sorted(ciks):
        reset(db)
        t0 = time.perf_counter()
        res = registry.issuer_market_cap(
            db, cik, cutoff=close_ts, price_asof=d,
            valuation_currency="USD",
            price_row=lambda t: store.price_row_asof(t, d, PRICE_SOURCE),
            events_by_ticker=events_by,
        )
        wall = time.perf_counter() - t0
        per_issuer.append({
            "cik": cik,
            "wall_s": round(wall, 4),
            "queries": db._con.queries,
            "sql_s": round(db._con.sql_time, 4),
            "cap": res["market_cap"] is not None,
            "reason": res["reason"] if res["market_cap"] is None else "OK",
        })
        print(f"  cik={cik} wall={wall:.3f}s q={db._con.queries} "
              f"sql={db._con.sql_time:.3f}s -> {per_issuer[-1]['reason']}",
              flush=True)

    walls = sorted(p["wall_s"] for p in per_issuer)
    n = len(walls)
    summary = {
        "registry_ciks": n,
        "mean_s": round(sum(walls) / n, 4),
        "p50_s": walls[n // 2],
        "p95_s": walls[int(n * 0.95)],
        "max_s": walls[-1],
        "total_s": round(sum(walls), 3),
        "total_queries": sum(p["queries"] for p in per_issuer),
        "caps_computed": sum(1 for p in per_issuer if p["cap"]),
        "per_issuer": per_issuer,
    }
    return summary


def mode_control(db: CountingDB, out_dir: Path, d: date) -> dict[str, Any]:
    """Cost the overlay loop spends on a NON-registry issuer row — the
    per-row `continue` path in apply_registry_market_cap (should be ~0)."""
    from stock_fundamental.valuation.calendar import session_close

    reset(db)
    t0 = time.perf_counter()
    n = 0
    for _ in range(1000):
        close_ts = session_close(d, CALENDAR)
        n += 1
    wall = time.perf_counter() - t0
    return {
        "session_close_calls": n,
        "total_s": round(wall, 3),
        "per_call_ms": round(wall / n * 1000, 3),
        "queries": db._con.queries,
    }


# ------------------------------------------------------------------- main


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", required=True, help="path to temp-copy duckdb")
    ap.add_argument("--mode", required=True,
                    choices=["detect", "recompute", "engine", "full",
                             "overlay", "issuer", "control"])
    ap.add_argument("--ticker", default="ARWR")
    ap.add_argument("--date", default="2026-11-06")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    out_dir = Path(args.out or (Path(args.db).parent / "profile_out"))
    out_dir.mkdir(parents=True, exist_ok=True)
    d = date.fromisoformat(args.date)
    db = CountingDB(args.db)

    modes = {
        "detect": lambda: mode_detect(db, out_dir),
        "recompute": lambda: mode_recompute(db, out_dir, args.ticker, d, args.repeat),
        "engine": lambda: mode_engine(db, out_dir, d),
        "full": lambda: mode_full(db, out_dir, d),
        "overlay": lambda: mode_overlay(db, out_dir, d),
        "issuer": lambda: mode_issuer(db, out_dir, d),
        "control": lambda: mode_control(db, out_dir, d),
    }
    result = modes[args.mode]()
    result["mode"] = args.mode
    result["db"] = args.db
    result["date"] = str(d)
    out_path = out_dir / f"{args.mode}_{args.ticker if args.mode=='recompute' else ''}_result.json"
    out_path.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps(result, indent=2, default=str)[:4000])
    print(f"\nwrote {out_path}")
    db.close()


if __name__ == "__main__":
    main()
