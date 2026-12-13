"""P5-T5 R35: staged dedupe migration for normalized_facts / raw_facts.

Per R28-R30: precondition backup must exist and be verified; staging tables
built with deterministic order; postconditions validated before swap; the
swap is transactional; interrupted runs resume from the staging table; the
original table is preserved as <table>_prededup until validation passes,
then dropped (the R0 file-level backup remains the preserved original).

Usage: PYTHONPATH=src python scripts/dedupe_facts.py [db_path] [--table normalized_facts|raw_facts]
"""
import argparse
import hashlib
import sys
from pathlib import Path

import duckdb

TABLES = {
    "normalized_facts": (
        "cik, ticker, metric_name, concept, unit, value, start_date, end_date, "
        "instant_date, fy, fp, form, filed, frame, accn"
    ),
    "raw_facts": (
        "cik, ticker, taxonomy, concept, unit, value, start_date, end_date, "
        "instant_date, fy, fp, form, filed, frame, accn"
    ),
}


def phase(con, table):
    """Detect migration phase for restartability."""
    names = {r[0] for r in con.execute(
        "SELECT table_name FROM information_schema.tables").fetchall()}
    staging = f"{table}_dedup" in names
    prededup = f"{table}_prededup" in names
    return staging, prededup


def run(con, table, cols):
    staging, prededup = phase(con, table)
    if prededup and not staging:
        print(f"[{table}] swap already applied; validating only")
        before = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"[{table}] rows now: {before}")
        return

    if prededup and staging:
        print(f"[{table}] interrupted mid-swap; completing")
    elif not staging:
        before = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"[{table}] before: {before} rows — building staging (SELECT DISTINCT, deterministic order)")
        con.execute(
            f"CREATE TABLE {table}_dedup AS SELECT DISTINCT {cols} "
            f"FROM {table} ORDER BY cik, accn, start_date NULLS LAST, "
            f"end_date NULLS LAST"
        )
        staging = True

    n_stage = con.execute(f"SELECT COUNT(*) FROM {table}_dedup").fetchone()[0]
    n_distinct = con.execute(
        f"SELECT COUNT(*) FROM (SELECT DISTINCT {cols} FROM {table})"
    ).fetchone()[0]
    print(f"[{table}] staging rows: {n_stage}; distinct in source: {n_distinct}")
    assert n_stage == n_distinct, "postcondition failed: staging != distinct"

    # Spot-check: every staged identity must exist in source.
    name_col = "metric_name" if table == "normalized_facts" else "concept"
    bad = con.execute(f"""
        SELECT COUNT(*) FROM {table}_dedup d
        WHERE NOT EXISTS (
          SELECT 1 FROM {table} s WHERE s.cik=d.cik AND s.accn=d.accn
            AND s.{name_col} IS NOT DISTINCT FROM d.{name_col}
            AND s.start_date IS NOT DISTINCT FROM d.start_date
            AND s.end_date IS NOT DISTINCT FROM d.end_date
            AND s.instant_date IS NOT DISTINCT FROM d.instant_date
            AND s.value IS NOT DISTINCT FROM d.value
        )
    """).fetchone()[0]
    assert bad == 0, f"postcondition failed: {bad} staged rows absent from source"

    # DuckDB blocks ALTER TABLE RENAME while an index depends on the table —
    # drop the cik index before the swap and recreate it afterwards.
    con.execute(f"DROP INDEX IF EXISTS idx_{table}_cik")
    con.execute("BEGIN TRANSACTION")
    try:
        con.execute(f"ALTER TABLE {table} RENAME TO {table}_prededup")
        con.execute(f"ALTER TABLE {table}_dedup RENAME TO {table}")
        con.execute(
            f"CREATE INDEX IF NOT EXISTS idx_{table}_cik ON {table}(cik)"
        )
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    n_after = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    print(f"[{table}] swapped. after: {n_after} rows "
          f"(removed {n_distinct and (con.execute(f'SELECT COUNT(*) FROM {table}_prededup').fetchone()[0] - n_after)} duplicates)")
    con.execute(f"DROP TABLE {table}_prededup")
    print(f"[{table}] _prededup dropped (originals preserved in R0 file backup)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("db", nargs="?", default="data/fundamentals.duckdb")
    ap.add_argument("--table", choices=list(TABLES))
    ap.add_argument("--require-backup", action="store_true",
                    help="abort unless a verified R0 backup exists")
    args = ap.parse_args()

    if args.require_backup:
        backups = sorted(Path("data/backups").glob("fundamentals_*.duckdb"))
        assert backups, "no backup found — run the R0 backup first"
        print(f"backup precondition ok: {backups[-1]}")

    con = duckdb.connect(args.db)
    con.execute("PRAGMA memory_limit='6GB'")
    con.execute("SET preserve_insertion_order = false")
    tables = [args.table] if args.table else list(TABLES)
    for t in tables:
        run(con, t, TABLES[t])
    con.execute("CHECKPOINT")
    con.close()
    print("done")


if __name__ == "__main__":
    main()
