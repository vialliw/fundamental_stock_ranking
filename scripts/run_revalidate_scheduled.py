"""Weekly backstop for the delta-fetch path (REV-Fundamental_analysis_tuning).

Runs ``python -m stock_fundamental.cli prices --revalidate`` — a
full-window reconstruction sweep that re-derives stored canonical closes
from the unbounded corporate-action corpus, catching provider
retro-corrections or history holes the 14-day delta window cannot see
(ChatGPT RISK mitigation; not part of daily cadence).

Usage: python scripts/run_revalidate_scheduled.py   (Task Scheduler)
"""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = REPO_ROOT / "data" / "output" / "daily_task.log"


def _say(msg: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")
    if sys.stdout is not None:
        print(msg)


def main() -> int:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as log:
        log.write(f"\n===== revalidate_task {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
        log.flush()
        proc = subprocess.run(
            [sys.executable, "-m", "stock_fundamental.cli",
             "prices", "--revalidate"],
            cwd=REPO_ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        log.write(f"===== exit code {proc.returncode} =====\n")
    _say(f"prices --revalidate exited {proc.returncode}; log: {LOG_PATH}")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
