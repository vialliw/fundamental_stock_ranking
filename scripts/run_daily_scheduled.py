"""Task-Scheduler guard for the `daily` orchestrator.

The task fires every morning (after the prior US close has been
published), so this guard evaluates **yesterday**: runs
``python -m stock_fundamental.cli daily`` only when the previous
calendar day was a trading session on the configured exchange
calendar (``valuation.exchange_calendar``, currently ``XNYS`` via
``exchange_calendars`` — so weekends and market holidays skip, while
early-close days still run the next morning). Otherwise exits 0 quietly.

Usage:
    python scripts/run_daily_scheduled.py            # guard + run
    python scripts/run_daily_scheduled.py --check    # print decision only
    python scripts/run_daily_scheduled.py --check --date 2026-11-26
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = REPO_ROOT / "data" / "output" / "daily_task.log"


def _say(msg: str) -> None:
    """Log + print. Under pythonw (Task Scheduler, no console)
    sys.stdout is None — file logging must not depend on it."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")
    if sys.stdout is not None:
        print(msg)


def _trading_day(d: date) -> bool | None:
    """True/False when the calendar answers; None when unavailable."""
    try:
        from stock_fundamental.config.loader import load_app_config
        from stock_fundamental.valuation.calendar import session_close

        cal = load_app_config().valuation.exchange_calendar
        close = session_close(d, cal)
        return close is not None
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true",
                    help="print the trading-day decision; do not run")
    ap.add_argument("--date", type=str, default=None,
                    help="session date to evaluate YYYY-MM-DD (default: yesterday)")
    args = ap.parse_args()

    d = (
        datetime.strptime(args.date, "%Y-%m-%d").date()
        if args.date else date.today() - timedelta(days=1)
    )
    verdict = _trading_day(d)

    if args.check:
        _say(f"{d}: {'TRADING DAY' if verdict else 'NON-TRADING DAY'}"
             f"{'' if verdict is not None else ' (calendar lookup failed — would run anyway)'}")
        return 0

    if verdict is False:
        _say(f"{d}: non-trading day — skipping daily run")
        return 0
    if verdict is None:
        # Fail-open: a calendar outage must not starve the pipeline —
        # `daily` already treats stale data as a warning, not an error.
        _say(f"{d}: trading-day check unavailable — running anyway")

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as log:
        log.write(f"\n===== daily_task {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
        log.flush()
        proc = subprocess.run(
            [sys.executable, "-m", "stock_fundamental.cli", "daily"],
            cwd=REPO_ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        log.write(f"===== exit code {proc.returncode} =====\n")
        if proc.returncode == 0:
            log.write(f"\n===== longshort_report {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
            log.flush()
            subprocess.run(
                [sys.executable, "scripts/longshort_report.py",
                 "--quiet", "--publish"],
                cwd=REPO_ROOT,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
    _say(f"daily exited {proc.returncode}; log: {LOG_PATH}")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
