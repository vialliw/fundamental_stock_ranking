# P5 R0 scratch-restore verification
generated: 2026-12-14T20:28:25.431823+00:00
restore command: cp data/backups/fundamentals_20261213_preP5.duckdb -> C:/Users/user/AppData/Local/Temp/p5_scratch_restore.duckdb
restored sha256: 72d7ed5a53842102354f8dd256591f3a04d1314d0d6574cb99e0df19e3f78eca (== source and backup checksums)

table row counts on restored scratch DB (pre-migration state):
  normalized_facts: 9,528,815
  raw_facts: 83,544,565
  filings: 93
  fundamental_metrics: 450,248
  ranking_results: 30,377
  historical_scores: 8,805
  companies: 1,133
  distinct metric analysis_dates: 24