---
name: check_daily_job
description: Report the last daily pipeline run — scheduled-task state, start/end/duration, per-step status, snapshot date, market data as-of, pending drain acks
argument-hint: "[--runs N] (optional; list last N run headers)"
allowed-tools:
  - exec
---

Report the health of the last `daily` job (scheduled `FundamentalRanking-Daily`
or manual `daily --date` runs — both log to the same file). Use whenever the
user asks how the last daily/nightly job went, when it ran, how long it took,
or whether market data is current.

## Procedure

1. Run the reporter (venv python):

   ```bash
   "C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\python.exe" \
       scripts/check_daily_job.py [--runs N]
   ```

2. Interpret the output:

   - **scheduled task** — `LastTaskResult` other than `0` means trouble
     (`1073807364` = terminated mid-run); `NumberOfMissedRuns` counts
     trigger-time misses.
   - **last run** — start/end/duration, `exit code`, per-step `ok/degraded`
     statuses from the summary block, `market data as-of` (should equal the
     last trading date — the task fires daily 06:00 and the guard evaluates
     yesterday's session), `classification as-of` (flight-server sync time).
   - **db state** — `max price_date` (matches market data as-of),
     `latest analysis` (snapshot date), `pending acks` (drain backlog;
     nonzero = invalidations queued for tonight).
   - Exit line absent or a `daily:` step header with no following summary →
     the run is still in progress or died mid-step; check the step that
     logged last (`steps seen`).

3. Normal ranges (post-F1 schedule): total ~60–80 min; prices ~30 min;
   metrics <1 min; rank+drain ~25–30 min; drain pending should be ~0 after
   a completed run. Report anomalies vs these.

## Manual fallback

If the script fails, the same facts come from raw sources:

- `data/output/daily_task.log` — last `===== daily_task <ts> =====` header
  (run start) through `===== exit code N =====`; step markers
  `===== daily: <step> =====`; summary block after `===== daily summary =====`.
- `data/output/daily_run_<run_id>.json` — per-step ok/degraded JSON.
- PowerShell:
  `Get-ScheduledTaskInfo -TaskName 'FundamentalRanking-Daily'` and
  `Get-ScheduledTask -TaskName 'FundamentalRanking-Daily'` (trigger: Daily
  06:00; guard = `scripts/run_daily_scheduled.py --check` evaluates
  yesterday's XNYS session).
