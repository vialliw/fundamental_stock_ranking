---
name: gen_industry_report_of
description: Generate an analysis report for the group containing a given ticker — its peer group/industry cohort (group overview, member detail, ticker spotlight, strategy context)
argument-hint: "<TICKER> (required, e.g. MSM)"
allowed-tools:
  - exec
---

Generate an analysis report for the **group** containing `<TICKER>` — its
peer-group/industry cohort, not necessarily the whole sector. Use whenever the
user asks for a sector/peer-group/industry report on a ticker, e.g.
`/gen_industry_report_of MSM` or "generate the sector report for AAPL".

## Procedure

1. Run the generator (venv python), passing the ticker argument verbatim:

   ```bash
   "C:\Users\user\.devin\venvs\fundamental_stock_ranking\Scripts\python.exe" \
       scripts/industry_report_ticker.py --ticker <TICKER>
   ```

   Optional `--date YYYY-MM-DD` pins a specific ranking snapshot; default is
   the latest `data/output/ranking_*.parquet`.

2. Interpret the exit code:

   - **0 / `OK:`** — report written to
     `docs/reports/group_analysis_<peer_group>_<date>.md`; intermediates under
     `data/output/group_report_<peer_group>_<date>/`. Read the report,
     summarize the headline findings for the user (group standing vs sector,
     member table, the ticker's own rank/fundamentals/flags, strategy
     context), and give the file path.
   - **2 / `NOT_IN_UNIVERSE:`** — the ticker is not in the ranked universe.
     Tell the user exactly what the script reports: either never ingested (no
     companies row, no prices — requires a watchlist/ingestion change) or
     registered but filtered out of the current snapshot (liquidity /
     data-completeness eligibility, or inactive). Do NOT fabricate a report.
   - **3** — no ranking snapshot exists at all; the daily `rank` step must run
     first (`scripts/check_daily_job.py` for pipeline status).

3. After a successful run, commit the report:

   ```bash
   git add docs/reports/ && git commit -q -m "report: <peer_group> group analysis <date> (<ticker>)"
   ```

## Notes

- Group resolution: `peer_group` column → falls back to `industry` when the
  peer group has <3 names. The report's subject is that cohort; the broad
  sector appears only as context (a "how this group ranks within its sector"
  table marking the cohort's industry with `←`).
- The focus ticker is marked `←` in the member table.
- `share_dilution` is unadjusted share-count growth — stock splits read as
  spikes (e.g. FAST 2:1 2024 → ~100%); the report footnotes this.
- Benchmark is the equal-weight universe median (no SPY in the price store).
- Descriptive only — per certified P4.x results, no configuration has
  demonstrated statistically-certified positive economics.
