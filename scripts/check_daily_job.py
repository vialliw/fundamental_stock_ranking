"""Report the most recent `daily` job run's status.

Parses data/output/daily_task.log for the last run block, then prints:
  - scheduled-task info (LastRunTime / LastTaskResult / missed runs)
  - run start / end / duration and exit code
  - per-step statuses and the summary fields (snapshot date,
    market data as-of, classification as-of, metrics rows)
  - quick DB probe: max price_date, latest analysis_date,
    pending invalidation-ack counts

Usage:
    python scripts/check_daily_job.py            # report last run
    python scripts/check_daily_job.py --runs 3   # also list recent runs
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = REPO_ROOT / "data" / "output" / "daily_task.log"
DB_PATH = REPO_ROOT / "data" / "fundamentals.duckdb"

_HEADER_RE = re.compile(
    r"^===== (?:daily_task|manual daily[^ ]*) .*?(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})"
)
_STEP_RE = re.compile(r"^===== daily: (\S+) =====")
_TS_RE = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")
_EXIT_RE = re.compile(r"^===== exit code (\d+) =====")


def _task_info() -> list[str]:
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-ScheduledTaskInfo -TaskName 'FundamentalRanking-Daily' | "
             "Select-Object LastRunTime,LastTaskResult,NumberOfMissedRuns | Format-List"],
            capture_output=True, text=True, timeout=20,
        )
        lines = [l.strip() for l in out.stdout.splitlines() if ":" in l]
        return lines or ["(scheduled-task info unavailable)"]
    except Exception as exc:  # noqa: BLE001
        return [f"(scheduled-task info unavailable: {exc})"]


def _runs(lines: list[str]) -> list[tuple[int, datetime]]:
    idx = []
    for i, line in enumerate(lines):
        m = _HEADER_RE.match(line)
        if m:
            idx.append((i, datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")))
    return idx


def _report(lines: list[str], start_i: int, start_ts: datetime) -> None:
    block = lines[start_i:]
    steps = [(_STEP_RE.match(l).group(1), i)
             for i, l in enumerate(block) if _STEP_RE.match(l)]
    exit_code = next((int(_EXIT_RE.match(l).group(1))
                      for l in reversed(block) if _EXIT_RE.match(l)), None)
    infos = [datetime.strptime(_TS_RE.search(l).group(1), "%Y-%m-%d %H:%M:%S")
             for l in block
             if l[:4].isdigit() and _TS_RE.search(l)]
    end_ts = infos[-1] if infos else None

    print(f"start:        {start_ts:%Y-%m-%d %H:%M:%S}")
    print(f"end:          {end_ts:%Y-%m-%d %H:%M:%S}" if end_ts else "end:          (no timestamps)")
    if end_ts:
        print(f"duration:     {end_ts - start_ts}")
    print(f"exit code:    {exit_code if exit_code is not None else '(running? — no exit line)'}")

    # per-step statuses from the summary block
    try:
        si = block.index("===== daily summary =====")
        for l in block[si + 1:]:
            s = l.strip()
            if not s or s.startswith("====="):
                break
            print(f"  {s}")
    except ValueError:
        print("  (no summary block — run may have died mid-step)")

    # step markers seen (covers silent phases like rank+drain)
    if steps:
        print("steps seen:   " + ", ".join(s for s, _ in steps))


def _db_probe() -> None:
    try:
        import duckdb
        con = duckdb.connect(str(DB_PATH), read_only=True)
        print("max price_date:  ", con.execute(
            "SELECT MAX(price_date) FROM market_prices").fetchone()[0])
        print("max fact filed:  ", con.execute(
            "SELECT MAX(filed) FROM normalized_facts").fetchone()[0])
        print("latest analysis: ", con.execute(
            "SELECT MAX(analysis_date) FROM ranking_results").fetchone()[0])
        for c in ("P3.1 v7", "P3.2 v7"):
            n = con.execute(
                "SELECT COUNT(*) FROM valuation_invalidation_acks "
                "WHERE consumer=? AND acknowledged_at IS NULL", [c]).fetchone()[0]
            print(f"pending acks {c}:", n)
        con.close()
    except Exception as exc:  # noqa: BLE001
        print(f"(db probe unavailable: {exc})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1,
                    help="number of recent run headers to list")
    args = ap.parse_args()

    print("== scheduled task ==")
    for l in _task_info():
        print(f"  {l}")

    if not LOG_PATH.exists():
        print(f"\nno log at {LOG_PATH}")
        return 1
    lines = LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
    runs = _runs(lines)
    if not runs:
        print("\nno run headers found in log")
        return 1

    if args.runs > 1:
        print("\n== recent runs ==")
        for _, ts in runs[-args.runs:]:
            print(f"  {ts:%Y-%m-%d %H:%M:%S}")

    start_i, start_ts = runs[-1]
    print("\n== last run ==")
    _report(lines, start_i, start_ts)

    print("\n== db state ==")
    _db_probe()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
