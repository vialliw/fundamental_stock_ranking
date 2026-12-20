"""Task-Scheduler launcher for the per-ticker fundamentals HTTP API.

Runs ``python -m stock_fundamental serve-api --host 127.0.0.1 --port 8000``
as a blocking subprocess and streams its output to
``data/output/api_server.log``. Idempotent: if something is already
listening on the port, exits 0 without starting a second server.

Registered as the ``FundamentalRanking-API`` scheduled task (AtLogOn
trigger, venv ``pythonw.exe`` — no console window, mirroring
``FundamentalRanking-Daily``) so the API survives reboots/logons
without manual intervention. The task's restart policy (3 restarts,
1-minute interval) covers server crashes; a reboot re-fires the
logon trigger.

Usage:
    python scripts/run_api_scheduled.py            # serve (blocking)
    python scripts/run_api_scheduled.py --check    # report port state only
"""

from __future__ import annotations

import argparse
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = REPO_ROOT / "data" / "output" / "api_server.log"
HOST = "127.0.0.1"
PORT = 8000


def _say(msg: str) -> None:
    """Log + print. Under pythonw (Task Scheduler, no console)
    sys.stdout is None — file logging must not depend on it."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")
    if sys.stdout is not None:
        print(msg)


def _listening() -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=2):
            return True
    except OSError:
        return False


def _server_python() -> str:
    """Console python sibling of the venv interpreter running this
    wrapper (pythonw under the task → python.exe for the server)."""
    sibling = Path(sys.executable).with_name("python.exe")
    return str(sibling) if sibling.exists() else sys.executable


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true",
                    help="report whether the API port is listening; do not serve")
    args = ap.parse_args()

    if _listening():
        _say(f"{HOST}:{PORT} already listening — API already running, exiting")
        return 0
    if args.check:
        _say(f"{HOST}:{PORT} not listening — API is down")
        return 1

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as log:
        log.write(f"\n===== api_server {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
        log.flush()
        # CREATE_NO_WINDOW: the server interpreter is console-subsystem
        # python.exe spawned from pythonw — without it Windows opens a
        # visible (unused: output is redirected to the log) console window.
        proc = subprocess.run(
            [_server_python(), "-m", "stock_fundamental", "serve-api",
             "--host", HOST, "--port", str(PORT)],
            cwd=REPO_ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        log.write(f"===== serve-api exited {proc.returncode} =====\n")
    _say(f"serve-api exited {proc.returncode}; log: {LOG_PATH}")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
