"""Task-Scheduler entry for the weekly deep SEC facts refresh (backstop).

The `daily` orchestrator already runs an incremental ingest + normalize;
this weekly pass re-downloads every companyfacts payload (`ingest --force`)
so silent cache/R2 drift or SEC-side updates can't accumulate. Logs to
data/output/ingest_task.log (separate from daily_task.log so
check_daily_job.py's run parsing is unaffected).

Usage:
    python scripts/run_ingest_scheduled.py            # forced full refresh
    python scripts/run_ingest_scheduled.py --no-force # incremental only
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = REPO_ROOT / "data" / "output" / "ingest_task.log"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-force", action="store_true",
                    help="incremental ingest (skip --force)")
    args = ap.parse_args()

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    rc = 0
    with LOG_PATH.open("a", encoding="utf-8") as log:
        log.write(f"\n===== ingest_task {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
        log.flush()
        cmd = [sys.executable, "-m", "stock_fundamental.cli", "ingest"]
        if not args.no_force:
            cmd.append("--force")
        proc = subprocess.run(cmd, cwd=REPO_ROOT, stdout=log,
                              stderr=subprocess.STDOUT)
        log.write(f"===== ingest exit code {proc.returncode} =====\n")
        rc = proc.returncode
        if proc.returncode == 0:
            proc = subprocess.run(
                [sys.executable, "-m", "stock_fundamental.cli", "normalize"],
                cwd=REPO_ROOT, stdout=log, stderr=subprocess.STDOUT)
            log.write(f"===== normalize exit code {proc.returncode} =====\n")
            rc = proc.returncode
        else:
            log.write("ingest failed — skipping normalize\n")
    if sys.stdout is not None:
        print(f"ingest_task exited {rc}; log: {LOG_PATH}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
