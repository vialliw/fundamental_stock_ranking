"""P5-T2 impact scan: quantify stored metric rows whose winning fact changes
under the new canonical-window selection (R9-R12) vs the old last-by-filed.

Read-only against production. The authoritative FY end uses modal end_date
with tie->latest (report_date refinement applied in code, not replicated in
this scan -- ties are rare and the scan is directional evidence).
"""
import sys

import duckdb

DB = sys.argv[1] if len(sys.argv) > 1 else "data/fundamentals.duckdb"
MIN_D, MAX_D = 300, 380

CTE = f"""
WITH dur AS (
  SELECT DISTINCT n.cik, n.ticker, n.metric_name, n.accn,
         n.start_date, n.end_date, n.fy, n.form, n.filed, n.value,
         f.acceptance_datetime
  FROM normalized_facts n
  LEFT JOIN filings f
    ON f.cik = n.cik AND f.accession_number = n.accn
  WHERE n.fp = 'FY' AND n.start_date IS NOT NULL AND n.end_date IS NOT NULL
),
inw AS (
  SELECT * FROM dur WHERE (end_date - start_date) BETWEEN {MIN_D} AND {MAX_D}
),
pop AS (
  SELECT cik, fy, end_date, COUNT(*) AS cnt FROM inw GROUP BY 1, 2, 3
),
auth AS (
  SELECT cik, fy, end_date AS auth_end
  FROM (SELECT cik, fy, end_date,
               ROW_NUMBER() OVER (PARTITION BY cik, fy
                                  ORDER BY cnt DESC, end_date DESC) AS rn
        FROM pop) WHERE rn = 1
),
cand AS (
  SELECT d.*,
         ROW_NUMBER() OVER (
           PARTITION BY d.cik, d.ticker, d.metric_name, d.fy
           ORDER BY d.start_date ASC, d.filed DESC,
                    d.acceptance_datetime DESC NULLS LAST, d.accn DESC) AS rn
  FROM inw d JOIN auth a
    ON d.cik = a.cik AND d.fy = a.fy AND d.end_date = a.auth_end
),
newwin AS (SELECT * FROM cand WHERE rn = 1),
stored AS (
  SELECT m.cik, m.ticker, m.fy, m.metric_name, m.metric_value, m.source_accn
  FROM fundamental_metrics m
  WHERE m.analysis_date = (SELECT MAX(analysis_date) FROM fundamental_metrics)
    AND m.period_type = 'annual' AND m.fy IS NOT NULL
)
"""

JOIN = """
FROM stored s JOIN newwin w
  ON s.cik = w.cik AND s.ticker = w.ticker
 AND s.metric_name = w.metric_name AND s.fy = w.fy
"""

con = duckdb.connect(DB, read_only=True)
print("comparing stored annual metrics vs new canonical-window winners...")
rows_compared, value_changes, source_changes = con.execute(
    CTE + """
SELECT COUNT(*),
       SUM(CASE WHEN s.metric_value IS DISTINCT FROM w.value THEN 1 ELSE 0 END),
       SUM(CASE WHEN s.source_accn IS DISTINCT FROM w.accn THEN 1 ELSE 0 END)
""" + JOIN
).fetchone()
print(f"stored annual rows compared: {rows_compared}")
print(f"rows where metric_value changes: {value_changes}")
print(f"rows where source_accn changes:  {source_changes}")

print("\ntop tickers by changed metric_value:")
for r in con.execute(
    CTE + """
SELECT s.ticker, COUNT(*) AS changed
""" + JOIN + """
WHERE s.metric_value IS DISTINCT FROM w.value
GROUP BY 1 ORDER BY changed DESC LIMIT 15
"""
).fetchall():
    print(f"  {r[0]:8s} {r[1]}")

print("\nADTN check (fy=2024):")
for r in con.execute(
    CTE + """
SELECT s.metric_name, s.metric_value AS stored, w.value AS new_value,
       s.source_accn AS stored_accn, w.accn AS new_accn,
       w.start_date, w.end_date
""" + JOIN + """
WHERE s.ticker = 'ADTN' AND s.fy = 2024
  AND s.metric_name IN ('revenue','net_income','operating_income')
ORDER BY s.metric_name
"""
).fetchall():
    print(f"  {r}")
con.close()
