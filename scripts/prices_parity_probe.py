"""Delta-vs-full-window parity probe for market prices (PERF-T5).

External review followup to the delta-fetch change in
``marketdata.runner.run_prices`` (each ticker now fetches only
``max(global_start, last_stored_date - 14d)`` instead of the full
history window). This probe proves — or disproves — end-to-end parity:
the final ``market_prices`` state produced by the delta path must be
identical to a clean full-window rebuild for canonical closes,
``reconstruction_status``, ``factor_set_hash`` and PIT-visible fields.

Method
------
1. ``data/fundamentals.duckdb`` is copied (with its ``.wal`` sibling) to
   a temp dir — the production DB is NEVER opened read-write or mutated.
   DuckDB is single-writer: if the source is locked (Flight Server /
   daily load running) the probe fails fast with a clear message.
2. A representative ticker set is selected from the baseline copy:
   a ticker with a split in ``market_corporate_actions``, a
   dividend-heavy name, a recently-listed (sparse history) name, and a
   ticker with UNAVAILABLE reconstruction rows. ``--tickers`` overrides.
3. The runner is executed twice on two identical copies:
   (a) DELTA  — current code path: each ticker re-fetches only
       ``max(start, last_d - 14d)``; retained history is untouched.
   (b) FULL   — full-window equivalent: ``market_prices`` coverage for
       the probe tickers is wiped first, so ``last_d is None`` and
       ``eff_start == start`` (the global ``history_years`` window) for
       every ticker — a clean rebuild of the identical stored corpus.
   Both runs receive the SAME provider data (default: a deterministic
   replay of the stored bars + stored corporate-action corpus, no
   network; ``--live`` switches to the real configured provider).
4. ``market_prices`` is compared keyed on (ticker, price_date, source):
   close, normalized_close, split_adj_close, adj_close, price_status,
   reconstruction_status, close_basis, reconstruction_factor,
   factor_set_hash, reconstruction_policy_hash must be identical.
   ``market_price_reconstruction_history`` outcomes are compared as
   sets (every outcome the full rebuild produced must exist in the
   delta copy's history); ``fundamental_metrics`` row counts per
   ticker are compared as a copy-integrity sanity check.
5. A divergence report goes to stdout and
   ``data/output/prices_parity_report.json``.

Known-limit boundaries (asserted in tests/unit/test_parity_probe.py):
a hole behind ``last_d - 14d`` is never re-served on the delta path, and
a confirmed event-factor revision flips dependent rows to UNAVAILABLE
in delta while a full rebuild re-publishes them VALID — both are flagged
as divergences (the weekly ``prices --revalidate`` backstop is the
repair channel), not silently accepted.

Exit codes: 0 = parity, 1 = divergence found, 2 = infrastructure
failure (locked/missing DB, bad config).
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterable

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
try:  # allow running from a checkout without installing the package
    import stock_fundamental  # noqa: F401
except ImportError:  # pragma: no cover
    sys.path.insert(0, str(REPO_ROOT / "src"))

import duckdb  # noqa: E402

from stock_fundamental.config.loader import load_app_config  # noqa: E402
from stock_fundamental.marketdata.classify import (  # noqa: E402
    EvidenceRegistry,
)
from stock_fundamental.marketdata.provider import (  # noqa: E402
    PriceFetchResult,
    PriceSemantics,
    ProviderEvent,
)
from stock_fundamental.marketdata.runner import run_prices  # noqa: E402
from stock_fundamental.storage.duckdb import DuckDBManager  # noqa: E402

logger = logging.getLogger(__name__)

DEFAULT_DB = REPO_ROOT / "data" / "fundamentals.duckdb"
DEFAULT_REPORT = REPO_ROOT / "data" / "output" / "prices_parity_report.json"
EVENT_EVIDENCE = REPO_ROOT / "config" / "event_evidence.yaml"

PRICE_KEY = ["ticker", "price_date", "source"]

# Columns that must be identical for parity (per the review request).
COMPARE_COLS = [
    "close",
    "normalized_close",
    "split_adj_close",
    "adj_close",
    "price_status",
    "reconstruction_status",
    "close_basis",
    "reconstruction_factor",
    "factor_set_hash",
    "reconstruction_policy_hash",
]

# Extra columns reported for reviewer visibility but not gated on —
# normalization_cutoff legitimately advances when the provider's
# normalization horizon V moves (such rows are bucketed v_drift).
INFO_COLS = [
    "normalization_cutoff",
    "reconstruction_version",
    "provider_version",
    "factor_event_count",
    "volume",
    "provider_symbol",
    "price_currency",
]

HIST_OUTCOME_COLS = [
    "ticker",
    "price_date",
    "source",
    "factor_set_hash",
    "reconstruction_factor",
    "computed_close",
    "validation_result",
    "failure_stage",
    "failure_reason",
    "normalized_close",
    "normalization_cutoff",
]

# Heuristic pool for the "dividend-heavy" representative — names whose
# adj_close carries a dense dividend stream. Falls back to the
# longest-history ticker in coverage.
DIVIDEND_CANDIDATES = [
    "O", "MAIN", "STAG", "KO", "PEP", "JNJ", "PG", "MO", "PM",
    "T", "VZ", "XOM", "CVX", "MMM", "ABBV", "AGNC", "NLY", "PFE",
]


class ProbeError(RuntimeError):
    """Infrastructure failure — never a parity verdict."""


# ---------------------------------------------------------------- db copy


def assert_db_openable(db_path: Path) -> dict[str, Any]:
    """Open the source read-only. DuckDB is single-writer: if another
    process (Flight Server, daily load) holds the DB this fails — and a
    file copy under an active writer could capture a torn state, so the
    probe refuses to run rather than compare garbage."""
    db_path = Path(db_path)
    if not db_path.exists():
        raise ProbeError(f"database not found: {db_path}")
    try:
        con = duckdb.connect(str(db_path), read_only=True)
    except Exception as exc:
        raise ProbeError(
            f"cannot open {db_path} read-only — the database is locked "
            "by another process (DuckDB is single-writer). Close the "
            "Flight Server / daily-load process and retry. "
            f"({exc})"
        ) from exc
    try:
        info: dict[str, Any] = {}
        try:
            info["market_prices_rows"] = int(
                con.execute("SELECT COUNT(*) FROM market_prices").fetchone()[0]
            )
        except Exception:
            info["market_prices_rows"] = None
        return info
    finally:
        con.close()


def copy_db(src: Path, dst: Path) -> None:
    """Byte-copy the database file and its WAL sibling (WAL-mode DuckDB
    keeps committed-but-uncheckpointed pages there; skipping it would
    silently lose the newest rows)."""
    src = Path(src)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    for suffix_src, suffix_dst in (
        (src, dst),
        (src.with_suffix(src.suffix + ".wal"), dst.with_suffix(dst.suffix + ".wal")),
    ):
        if not suffix_src.exists():
            continue
        try:
            shutil.copy2(suffix_src, suffix_dst)
        except PermissionError as exc:
            raise ProbeError(
                f"cannot copy {suffix_src} — file locked by another "
                "process. Close the writer and retry. "
                f"({exc})"
            ) from exc


# ------------------------------------------------------- replay provider


class StoredReplayProvider:
    """Deterministic network-free provider: re-serves the *stored* bars
    and the *stored* active corporate-action corpus captured from the
    baseline copy. Emulates the real adapter contract — fetch_history
    returns bars in [start, end) — so the runner's delta logic decides
    which dates are re-requested, exactly as in production.

    normalization_cutoff replays each ticker's stored mode-V (the
    horizon most stored factor sets were built under); V is part of the
    factor-set payload, so replaying it keeps unchanged inputs producing
    unchanged hashes — the parity property under test. With --live the
    real provider's current V is used and legitimate V-drift is
    reported as divergence instead of hidden.
    """

    semantics = PriceSemantics(
        close="reconstructed_raw",
        close_basis="RECONSTRUCTED_RAW",
        normalized_close="split_normalized",
    )

    def __init__(self, snapshot: dict[str, dict[str, Any]], source: str):
        self._snap = snapshot
        self.name = source
        # provider_version enters policy/factor payloads — replay the
        # stored one so identical inputs produce identical hashes.
        versions = {
            s["provider_version"] for s in snapshot.values() if s.get("provider_version")
        }
        self.provider_version = sorted(versions)[0] if versions else "replay"
        self.reconstruction_version = "reconstruction-v1"
        self.calls: list[tuple[str, date, date]] = []

    def fetch_history(self, ticker: str, start: date, end: date) -> PriceFetchResult:
        self.calls.append((ticker, start, end))
        s = self._snap.get(ticker)
        if s is None:
            return PriceFetchResult(
                bars=pd.DataFrame(
                    columns=["price_date", "normalized_close", "adj_close", "volume"]
                ),
                events=[],
                normalization_cutoff=start,
                provider_symbol=ticker,
                currency=None,
            )
        bars = s["bars"]
        if not bars.empty:
            mask = (bars["price_date"] >= start) & (bars["price_date"] < end)
            bars = bars.loc[mask].reset_index(drop=True)
        return PriceFetchResult(
            bars=bars,
            events=list(s["events"]),
            normalization_cutoff=s["cutoff"],
            provider_symbol=s["provider_symbol"] or ticker,
            currency=s["currency"],
        )


def snapshot_replay_data(
    db, tickers: Iterable[str], source: str
) -> dict[str, dict[str, Any]]:
    """Capture the stored stream the replay provider will re-serve:
    bars (price_date, normalized_close, adj_close, volume), the active
    corporate-action corpus re-emitted as ProviderEvents, and the modal
    normalization cutoff per ticker."""
    snap: dict[str, dict[str, Any]] = {}
    for ticker in tickers:
        bars_df = db.query_df(
            "SELECT price_date, normalized_close, adj_close, volume, "
            "provider_symbol, price_currency, provider_version, "
            "normalization_cutoff FROM market_prices "
            "WHERE ticker=? AND source=? ORDER BY price_date",
            [ticker, source],
        )
        bars = pd.DataFrame(
            {
                "price_date": [
                    _to_date(d) for d in bars_df["price_date"].tolist()
                ],
                "normalized_close": bars_df["normalized_close"].tolist(),
                "adj_close": bars_df["adj_close"].tolist(),
                "volume": bars_df["volume"].tolist(),
            }
        )
        cutoffs = [
            _to_date(c)
            for c in bars_df["normalization_cutoff"].tolist()
            if pd.notna(c)
        ]
        cutoff = _mode(cutoffs) if cutoffs else date.today()
        versions = [
            v for v in bars_df["provider_version"].tolist() if pd.notna(v)
        ]
        symbols = [
            v for v in bars_df["provider_symbol"].tolist() if pd.notna(v)
        ]
        currencies = [
            v for v in bars_df["price_currency"].tolist() if pd.notna(v)
        ]
        ev_df = db.query_df(
            "SELECT ex_date, capital_adjustment_factor_raw, "
            "provider_event_type FROM market_corporate_actions "
            "WHERE ticker=? AND source=? ORDER BY ex_date",
            [ticker, source],
        )
        events = [
            ProviderEvent(
                ex_date=_to_date(r["ex_date"]),
                factor_raw=str(r["capital_adjustment_factor_raw"]),
                provider_event_type=str(r["provider_event_type"]),
            )
            for _, r in ev_df.iterrows()
        ]
        snap[ticker] = {
            "bars": bars,
            "events": events,
            "cutoff": cutoff,
            "provider_symbol": _mode(symbols) if symbols else ticker,
            "currency": _mode(currencies) if currencies else None,
            "provider_version": _mode(versions) if versions else "replay",
        }
    return snap


# ------------------------------------------------------ ticker selection


def select_representative_tickers(
    db, source: str, per_role: int = 1
) -> dict[str, list[str]]:
    """Pick the representative set from the baseline copy:
    - a ticker with a split in market_corporate_actions (richest corpus)
    - a dividend-heavy name (dense total-return adj_close history)
    - a recently-listed name (sparse history; MIN(price_date) latest)
    - a ticker with the most UNAVAILABLE reconstruction rows
    """
    roles: dict[str, list[str]] = {}

    def add(t: str, role: str) -> None:
        roles.setdefault(t, [])
        if role not in roles[t]:
            roles[t].append(role)

    try:
        df = db.query_df(
            "SELECT ticker FROM market_corporate_actions WHERE source=? "
            "AND canonical_event_class IN ('FORWARD_SPLIT','REVERSE_SPLIT') "
            "GROUP BY ticker ORDER BY COUNT(*) DESC, ticker LIMIT ?",
            [source, per_role],
        )
        for t in df["ticker"].tolist():
            add(t, "split_event")
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("split-ticker selection failed: %s", exc)

    try:
        covered = set(
            db.query_df(
                "SELECT DISTINCT ticker FROM market_prices WHERE source=?",
                [source],
            )["ticker"].tolist()
        )
        for cand in DIVIDEND_CANDIDATES:
            if cand in covered:
                add(cand, "dividend_heavy")
                break
        else:
            df = db.query_df(
                "SELECT ticker FROM market_prices WHERE source=? "
                "GROUP BY ticker ORDER BY COUNT(*) DESC, ticker LIMIT 1",
                [source],
            )
            if not df.empty:
                add(df.iloc[0]["ticker"], "dividend_heavy_fallback_longest_history")
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("dividend-ticker selection failed: %s", exc)

    try:
        df = db.query_df(
            "SELECT ticker, MIN(price_date) f FROM market_prices "
            "WHERE source=? GROUP BY ticker HAVING COUNT(*) >= 10 "
            "ORDER BY f DESC, ticker LIMIT ?",
            [source, per_role],
        )
        for t in df["ticker"].tolist():
            add(t, "recently_listed")
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("recent-listing selection failed: %s", exc)

    try:
        df = db.query_df(
            "SELECT ticker FROM market_prices WHERE source=? AND "
            "reconstruction_status='UNAVAILABLE' GROUP BY ticker "
            "ORDER BY COUNT(*) DESC, ticker LIMIT ?",
            [source, per_role],
        )
        for t in df["ticker"].tolist():
            add(t, "unavailable_rows")
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("unavailable-ticker selection failed: %s", exc)

    return roles


# ------------------------------------------------------------- run phase


def prepare_full_reference(db, tickers: Iterable[str], source: str) -> None:
    """Wipe stored price coverage + reconstruction history for the probe
    tickers in the FULL copy. With ``last_d is None`` the runner's delta
    formula degenerates to ``eff_start == start`` — the global
    ``history_years`` window — yielding the clean full-window rebuild
    the delta output is compared against. The event corpus is kept
    (it is a fetch input, not fetch output)."""
    tickers = list(tickers)
    if not tickers:
        return
    placeholders = ", ".join(["?"] * len(tickers))
    db.execute(
        f"DELETE FROM market_prices WHERE source=? AND ticker IN ({placeholders})",
        [source, *tickers],
    )
    db.execute(
        "DELETE FROM market_price_reconstruction_history "
        f"WHERE source=? AND ticker IN ({placeholders})",
        [source, *tickers],
    )


def run_parity_probe(
    *,
    db_path: Path,
    config,
    registry: EvidenceRegistry,
    tickers: list[str] | None = None,
    asof: date | None = None,
    provider=None,
    use_live: bool = False,
    workdir: Path | None = None,
    select_per_role: int = 1,
) -> dict[str, Any]:
    """Execute the two-run parity experiment on temp copies of
    ``db_path``. Returns the report dict; never mutates the source DB."""
    asof = asof or date.today()
    start = asof.replace(year=asof.year - config.history_years)
    clock: Callable[[], date] = lambda: asof

    source_info = assert_db_openable(db_path)

    own_workdir = workdir is None
    workdir = Path(workdir or tempfile.mkdtemp(prefix="prices_parity_"))
    workdir.mkdir(parents=True, exist_ok=True)
    delta_path = workdir / "parity_delta.duckdb"
    full_path = workdir / "parity_full.duckdb"
    copy_db(db_path, delta_path)
    copy_db(db_path, full_path)

    db_a = DuckDBManager(delta_path)
    db_b = DuckDBManager(full_path)
    try:
        source_row = db_a.query_df(
            "SELECT source, COUNT(*) n FROM market_prices "
            "GROUP BY source ORDER BY n DESC LIMIT 1"
        )
        if source_row.empty:
            raise ProbeError(
                f"{db_path} has no market_prices rows — nothing to probe"
            )
        source = str(source_row.iloc[0]["source"])

        if tickers:
            ticker_list = [t.strip().upper() for t in tickers if t.strip()]
            roles = {t: ["explicit"] for t in ticker_list}
        else:
            roles = select_representative_tickers(db_a, source, select_per_role)
            ticker_list = sorted(roles)
        if not ticker_list:
            raise ProbeError("no probe tickers selected")

        if provider is None and not use_live:
            provider = StoredReplayProvider(
                snapshot_replay_data(db_a, ticker_list, source), source
            )
        # use_live: provider stays None -> run_prices builds the
        # configured provider (real network path, opt-in).

        # (b) FULL reference: wipe coverage -> eff_start == start for all.
        prepare_full_reference(db_b, ticker_list, source)

        report_delta = run_prices(
            db=db_a, config=config, tickers=ticker_list,
            start=start, end=asof, registry=registry,
            clock=clock, provider=provider,
        )
        report_full = run_prices(
            db=db_b, config=config, tickers=ticker_list,
            start=start, end=asof, registry=registry,
            clock=clock, provider=provider,
        )

        comparison = compare_dbs(db_a, db_b, ticker_list, source)
    finally:
        db_a.close()
        db_b.close()
        if own_workdir:
            shutil.rmtree(workdir, ignore_errors=True)

    report = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "db": str(db_path),
        "source": source,
        "mode": (
            "live" if use_live
            else "replay" if isinstance(provider, StoredReplayProvider)
            else "injected"
        ),
        "asof": asof.isoformat(),
        "window": [start.isoformat(), asof.isoformat()],
        "tickers": ticker_list,
        "ticker_roles": roles,
        "source_baseline": source_info,
        "run_reports": {"delta": report_delta, "full": report_full},
        **comparison,
    }
    report["parity"] = (
        not report["divergences"]
        and not report["missing_in_delta"]
        and not report["missing_in_full"]
        and report["history"]["outcome_subset_ok"]
        and report["history"]["keys_subset_ok"]
        and not report["fundamental_metrics_mismatch"]
    )
    return report


# --------------------------------------------------------- compare phase


def _price_frame(db, tickers: list[str], source: str) -> pd.DataFrame:
    cols = PRICE_KEY + COMPARE_COLS + INFO_COLS + ["retrieved_at"]
    if not tickers:
        return pd.DataFrame(columns=cols)
    placeholders = ", ".join(["?"] * len(tickers))
    df = db.query_df(
        f"SELECT {', '.join(cols)} FROM market_prices "
        f"WHERE source=? AND ticker IN ({placeholders})",
        [source, *tickers],
    )
    if df.empty:
        return pd.DataFrame(columns=cols)
    df["price_date"] = df["price_date"].map(_to_date).map(lambda d: d.isoformat())
    return df


def _history_frame(db, tickers: list[str], source: str) -> pd.DataFrame:
    if not tickers:
        return pd.DataFrame(columns=HIST_OUTCOME_COLS)
    placeholders = ", ".join(["?"] * len(tickers))
    df = db.query_df(
        f"SELECT {', '.join(HIST_OUTCOME_COLS)} "
        "FROM market_price_reconstruction_history "
        f"WHERE source=? AND ticker IN ({placeholders})",
        [source, *tickers],
    )
    if df.empty:
        return pd.DataFrame(columns=HIST_OUTCOME_COLS)
    df["price_date"] = df["price_date"].map(_to_date).map(lambda d: d.isoformat())
    df["normalization_cutoff"] = df["normalization_cutoff"].map(
        lambda c: _to_date(c).isoformat() if pd.notna(c) else None
    )
    return df


def _metric_counts(db, tickers: list[str]) -> dict[str, int]:
    if not tickers:
        return {}
    placeholders = ", ".join(["?"] * len(tickers))
    df = db.query_df(
        "SELECT ticker, COUNT(*) n FROM fundamental_metrics "
        f"WHERE ticker IN ({placeholders}) GROUP BY ticker",
        tickers,
    )
    return {str(r["ticker"]): int(r["n"]) for _, r in df.iterrows()}


def _cells_differ(a, b) -> bool:
    """Null-safe cell equality — NaN/None == NaN/None."""
    a_nan = a is None or (isinstance(a, float) and math.isnan(a))
    b_nan = b is None or (isinstance(b, float) and math.isnan(b))
    if a_nan or b_nan:
        return not (a_nan and b_nan)
    return a != b


def compare_dbs(
    db_a, db_b, tickers: list[str], source: str
) -> dict[str, Any]:
    """Compare DELTA copy (db_a) vs FULL-rebuild copy (db_b)."""
    fa = _price_frame(db_a, tickers, source)
    fb = _price_frame(db_b, tickers, source)
    fa = fa.set_index(PRICE_KEY).sort_index()
    fb = fb.set_index(PRICE_KEY).sort_index()

    missing_in_delta = [
        {"ticker": k[0], "price_date": k[1], "source": k[2]}
        for k in fb.index.difference(fa.index)
    ]
    missing_in_full = [
        {"ticker": k[0], "price_date": k[1], "source": k[2]}
        for k in fa.index.difference(fb.index)
    ]

    divergences: list[dict[str, Any]] = []
    secondary: list[dict[str, Any]] = []
    common = fa.index.intersection(fb.index)
    for key in common:
        ra, rb = fa.loc[key], fb.loc[key]
        for col in COMPARE_COLS:
            if _cells_differ(ra[col], rb[col]):
                divergences.append(
                    {
                        "ticker": key[0],
                        "price_date": key[1],
                        "source": key[2],
                        "column": col,
                        "delta_value": _jsonable(ra[col]),
                        "full_value": _jsonable(rb[col]),
                    }
                )
        for col in INFO_COLS:
            if _cells_differ(ra[col], rb[col]):
                secondary.append(
                    {
                        "ticker": key[0],
                        "price_date": key[1],
                        "source": key[2],
                        "column": col,
                        "delta_value": _jsonable(ra[col]),
                        "full_value": _jsonable(rb[col]),
                    }
                )

    ha = _history_frame(db_a, tickers, source)
    hb = _history_frame(db_b, tickers, source)
    outcomes_a = {
        tuple(_jsonable(v) for v in row)
        for row in ha[HIST_OUTCOME_COLS].itertuples(index=False, name=None)
    }
    outcomes_b = {
        tuple(_jsonable(v) for v in row)
        for row in hb[HIST_OUTCOME_COLS].itertuples(index=False, name=None)
    }
    keys_a = set(zip(ha["ticker"], ha["price_date"], ha["source"]))
    keys_b = set(zip(hb["ticker"], hb["price_date"], hb["source"]))
    history = {
        "rows_delta": int(len(ha)),
        "rows_full": int(len(hb)),
        "distinct_outcomes_delta": len(outcomes_a),
        "distinct_outcomes_full": len(outcomes_b),
        "outcome_subset_ok": outcomes_b <= outcomes_a,
        "keys_subset_ok": keys_b <= keys_a,
        "outcomes_only_in_full": len(outcomes_b - outcomes_a),
        "keys_only_in_full": sorted(
            {"ticker": k[0], "price_date": k[1], "source": k[2]}
            for k in keys_b - keys_a
        )[:200],
    }

    metrics_a = _metric_counts(db_a, tickers)
    metrics_b = _metric_counts(db_b, tickers)
    metrics_mismatch = {
        t: {"delta": metrics_a.get(t, 0), "full": metrics_b.get(t, 0)}
        for t in set(metrics_a) | set(metrics_b)
        if metrics_a.get(t, 0) != metrics_b.get(t, 0)
    }

    return {
        "rows_compared": int(len(common)),
        "divergences": divergences,
        "divergence_counts": _counts_by(divergences),
        "secondary_divergences": secondary,
        "secondary_counts": _counts_by(secondary),
        "missing_in_delta": missing_in_delta,
        "missing_in_full": missing_in_full,
        "history": history,
        "fundamental_metrics_counts": {"delta": metrics_a, "full": metrics_b},
        "fundamental_metrics_mismatch": metrics_mismatch,
    }


def _counts_by(divergences: list[dict[str, Any]]) -> dict[str, Any]:
    by_col: dict[str, int] = {}
    by_ticker: dict[str, int] = {}
    for d in divergences:
        by_col[d["column"]] = by_col.get(d["column"], 0) + 1
        by_ticker[d["ticker"]] = by_ticker.get(d["ticker"], 0) + 1
    return {"by_column": by_col, "by_ticker": by_ticker}


# --------------------------------------------------------------- helpers


def _to_date(v) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def _mode(values: list) -> Any:
    best, best_n = None, -1
    for v in values:
        n = values.count(v)
        if n > best_n:
            best, best_n = v, n
    return best


def _jsonable(v):
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    if hasattr(v, "item"):  # numpy scalars
        try:
            return v.item()
        except Exception:
            pass
    if not isinstance(v, (list, dict, tuple, set)):
        try:
            if pd.isna(v):
                return None
        except (TypeError, ValueError):
            pass
    return v


def _print_report(report: dict[str, Any], out=sys.stdout) -> None:
    p = lambda *a: print(*a, file=out)
    p("=" * 72)
    p("PRICES PARITY PROBE — delta-fetch vs full-window rebuild")
    p(f"  db: {report['db']}   mode: {report['mode']}   source: {report['source']}")
    p(f"  window: {report['window'][0]} .. {report['window'][1]}  (asof {report['asof']})")
    p(f"  tickers: {', '.join(report['tickers'])}")
    for t, r in sorted(report["ticker_roles"].items()):
        p(f"    {t}: {', '.join(r)}")
    rd, rf = report["run_reports"]["delta"], report["run_reports"]["full"]
    p(f"  delta run: covered={rd['covered']}/{rd['universe']} "
      f"valid={rd['reconstruction']['valid']} unavail={rd['reconstruction']['unavailable']}")
    p(f"  full  run: covered={rf['covered']}/{rf['universe']} "
      f"valid={rf['reconstruction']['valid']} unavail={rf['reconstruction']['unavailable']}")
    p("-" * 72)
    p(f"rows compared (common keys): {report['rows_compared']}")
    p(f"hard divergences: {len(report['divergences'])} "
      f"{report['divergence_counts']['by_column']}")
    p(f"  by ticker: {report['divergence_counts']['by_ticker']}")
    p(f"missing in delta copy: {len(report['missing_in_delta'])}")
    p(f"missing in full  copy: {len(report['missing_in_full'])}")
    h = report["history"]
    p(f"reconstruction history: delta_rows={h['rows_delta']} full_rows={h['rows_full']} "
      f"outcome_subset_ok={h['outcome_subset_ok']} keys_subset_ok={h['keys_subset_ok']} "
      f"(outcomes only in full: {h['outcomes_only_in_full']})")
    p(f"secondary (info) divergences: {len(report['secondary_divergences'])} "
      f"{report['secondary_counts']['by_column']}")
    p(f"fundamental_metrics mismatches: {len(report['fundamental_metrics_mismatch'])}")
    if report["divergences"] or report["missing_in_delta"] or report["missing_in_full"]:
        p("-" * 72)
        p(f"{'ticker':<8} {'price_date':<12} {'column':<28} {'delta':>20} {'full':>20}")
        shown = 0
        for d in report["divergences"]:
            if shown >= 40:
                p(f"  ... {len(report['divergences']) - shown} more")
                break
            p(f"{d['ticker']:<8} {d['price_date']:<12} {d['column']:<28} "
              f"{str(d['delta_value']):>20} {str(d['full_value']):>20}")
            shown += 1
        for m in report["missing_in_delta"][:20]:
            p(f"{m['ticker']:<8} {m['price_date']:<12} {'<row absent in delta>':<28}")
        for m in report["missing_in_full"][:20]:
            p(f"{m['ticker']:<8} {m['price_date']:<12} {'<row absent in full>':<28}")
    p("=" * 72)
    p("VERDICT: " + ("PARITY — delta output identical to full rebuild"
                    if report["parity"] else "DIVERGENCE — see report above"))
    p("=" * 72)


# -------------------------------------------------------------------- cli


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Delta-vs-full-window prices parity probe "
                    "(runs on temp copies; never touches the source DB)."
    )
    ap.add_argument("--db", default=str(DEFAULT_DB),
                    help="source DuckDB path (default: config storage.database)")
    ap.add_argument("--tickers", default=None,
                    help="comma-separated tickers; overrides representative selection")
    ap.add_argument("--per-role", type=int, default=1,
                    help="tickers per representative role (default 1)")
    ap.add_argument("--live", action="store_true",
                    help="use the real configured provider (network). "
                         "Default replays stored bars+events (deterministic).")
    ap.add_argument("--asof", default=None,
                    help="YYYY-MM-DD run date (default: today)")
    ap.add_argument("--output", default=str(DEFAULT_REPORT),
                    help="JSON report path")
    ap.add_argument("--keep-temp", action="store_true",
                    help="keep the temp DB copies for inspection")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        app = load_app_config()
    except Exception as exc:
        print(f"probe: config load failed — {exc}")
        return 2
    if app.market_data is None:
        print("probe: config lacks a market_data: section")
        return 2

    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = (REPO_ROOT / db_path).resolve()

    try:
        asof = (
            datetime.strptime(args.asof, "%Y-%m-%d").date()
            if args.asof else date.today()
        )
    except ValueError:
        print("probe: --asof must be ISO YYYY-MM-DD")
        return 2

    registry = EvidenceRegistry.from_yaml(EVENT_EVIDENCE)
    tickers = (
        [t.strip().upper() for t in args.tickers.split(",")]
        if args.tickers else None
    )

    workdir = None
    if args.keep_temp:
        workdir = Path(tempfile.mkdtemp(prefix="prices_parity_"))
        print(f"probe: temp copies under {workdir}")

    try:
        report = run_parity_probe(
            db_path=db_path, config=app.market_data, registry=registry,
            tickers=tickers, asof=asof, use_live=args.live,
            workdir=workdir, select_per_role=args.per_role,
        )
    except ProbeError as exc:
        print(f"probe: {exc}")
        return 2
    except Exception as exc:  # infra failure must not masquerade as divergence
        logger.exception("probe failed")
        print(f"probe: run failed — {exc}")
        return 2

    _print_report(report)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report, indent=2, default=str), encoding="utf-8"
    )
    print(f"report written: {out_path}")
    return 0 if report["parity"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
