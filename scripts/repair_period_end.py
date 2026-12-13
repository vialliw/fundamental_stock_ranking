"""P5-T3 R16: repair stored fundamental_metrics.period_end via complete fact
identity join against SELECT DISTINCT normalized_facts.

Identity for raw-named metrics:
    (cik, accn=source_accn, metric_name, fy, concept, unit, start_date,
     end_date/instant_date, value=metric_value)
Identity for derived metrics:
    the same tuple with metric_name mapped to the primary input metric and
    value dropped (derived values never equal fact values).

Rows matching !=1 DISTINCT identity stay unrepaired and are individually
reported. TTM rows (source_accn IS NULL) cannot be identity-repaired and are
reported as a separate class.
"""
import argparse
import sys

import duckdb

ap = argparse.ArgumentParser()
ap.add_argument("db", nargs="?", default="data/fundamentals.duckdb")
ap.add_argument("--all", action="store_true",
                help="repair every snapshot, not just the latest analysis_date")
args = ap.parse_args()
DB = args.db

# Output metric -> primary raw input metric (mirrors metric_input_map in
# fundamentals/metrics.py; derived metrics only — raw names join directly).
DERIVED_INPUT = {
    "gross_margin": "revenue", "operating_margin": "revenue",
    "net_margin": "revenue", "roa": "net_income", "roe": "net_income",
    "roic": "operating_income", "fcf": "operating_cash_flow",
    "fcf_margin": "revenue", "ocf_to_net_income": "operating_cash_flow",
    "net_debt": "total_debt", "debt_to_equity": "total_debt",
    "current_ratio": "current_assets", "net_debt_to_ebitda": "total_debt",
    "revenue_growth": "revenue", "revenue_cagr": "revenue",
    "eps_growth": "eps_diluted", "fcf_growth": "operating_cash_flow",
    "share_dilution": "diluted_shares",
    "revenue_growth_consistency": "revenue",
    "operating_margin_stability": "operating_income",
    "fcf_consistency": "operating_cash_flow",
    "eps": "eps_diluted", "ebitda": "ebitda", "historical_years": "revenue",
}

con = duckdb.connect(DB)
con.execute("PRAGMA memory_limit='4GB'")

# Latest analysis_date only by default; pass --all to repair every snapshot.
date_filter = "" if args.all else (
    "AND m.analysis_date = (SELECT MAX(analysis_date) FROM fundamental_metrics)"
)

con.execute(f"""
CREATE OR REPLACE TEMP TABLE stored AS
SELECT rowid, cik, ticker, analysis_date, metric_name, metric_value,
       source_accn, fy, period_type
FROM fundamental_metrics m
WHERE source_accn IS NOT NULL {date_filter}
""")

# Candidates: stored metric name is itself a fact metric (raw) OR maps to a
# primary input via the derived map.
pairs = " UNION ALL ".join(
    f"SELECT '{k}' AS out_name, '{v}' AS inp_name" for k, v in DERIVED_INPUT.items()
)
con.execute(f"CREATE OR REPLACE TEMP TABLE derived_map AS {pairs}")

con.execute("""
CREATE OR REPLACE TEMP TABLE resolved AS
SELECT s.rowid, s.cik, s.analysis_date,
       COALESCE(d.inp_name, s.metric_name) AS inp_metric,
       s.source_accn, s.fy,
       -- raw metrics additionally match on value
       (d.inp_name IS NULL) AS is_raw,
       s.metric_value, s.metric_name
FROM stored s LEFT JOIN derived_map d ON d.out_name = s.metric_name
""")

# Distinct fact identities per stored row. Value equality for raw metrics is
# checked against the fact value (float compare with small tolerance).
con.execute("""
CREATE OR REPLACE TEMP TABLE matches AS
SELECT r.rowid, r.analysis_date,
       COALESCE(n.end_date, n.instant_date) AS fact_end,
       COUNT(*) OVER (PARTITION BY r.rowid, r.analysis_date) AS n_matches
FROM resolved r
JOIN (
    SELECT DISTINCT cik, accn, metric_name, fy, concept, unit,
           start_date, end_date, instant_date, value
    FROM normalized_facts
) n
  ON n.cik = r.cik AND n.accn = r.source_accn
 AND n.metric_name = r.inp_metric AND n.fy = r.fy
WHERE r.is_raw = false OR abs(n.value - r.metric_value) < 0.01
""")

repaired = con.execute("""
SELECT COUNT(*) FROM (
  SELECT rowid, analysis_date, fact_end FROM matches WHERE n_matches = 1
)""").fetchone()[0]

con.execute("""
UPDATE fundamental_metrics m
SET period_end = (
    SELECT fact_end FROM matches
    WHERE matches.rowid = m.rowid AND matches.analysis_date = m.analysis_date
      AND n_matches = 1
)
WHERE EXISTS (
    SELECT 1 FROM matches
    WHERE matches.rowid = m.rowid AND matches.analysis_date = m.analysis_date
      AND n_matches = 1
)
""")

ambiguous = con.execute("""
SELECT s.cik, s.ticker, s.metric_name, s.fy, s.source_accn, COUNT(*) AS n
FROM stored s JOIN matches m ON m.rowid = s.rowid AND m.analysis_date = s.analysis_date
WHERE m.n_matches > 1
GROUP BY 1,2,3,4,5 ORDER BY 1,3""").fetchall()

unmatched = con.execute("""
SELECT s.cik, s.ticker, s.metric_name, s.fy, s.source_accn
FROM stored s
WHERE NOT EXISTS (
  SELECT 1 FROM matches m WHERE m.rowid = s.rowid AND m.analysis_date = s.analysis_date
)""").fetchall()

ttm_count = con.execute(f"""
SELECT COUNT(*) FROM fundamental_metrics m
WHERE period_type = 'ttm' AND source_accn IS NULL {date_filter}
""").fetchone()[0]

print(f"repaired rows (unique identity): {repaired}")
print(f"ambiguous rows (multi-identity, unrepaired): {len(ambiguous)}")
print(f"unmatched rows (no identity, unrepaired): {len(unmatched)}")
print(f"ttm rows without accn (unrepairable by identity join): {ttm_count}")
if ambiguous:
    print("\n-- ambiguous sample --")
    for r in ambiguous[:20]:
        print(" ", r)
if unmatched:
    print("\n-- unmatched sample --")
    for r in unmatched[:20]:
        print(" ", r)
con.close()
