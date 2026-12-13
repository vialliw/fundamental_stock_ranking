"""P5-T4b: run lifecycle + versioning (R22-R27).

Lifecycle: running -> completed (only after required outputs + manifests
validate) | running -> failed | completed -> superseded (atomic, only when
the replacement itself passed publication validation) | legacy_unverified
(terminal — synthesized for pre-run-schema rows, never presented as
reproducible). Default readers select status='completed'.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import uuid
from datetime import date, datetime
from typing import Any

import pandas as pd

RUNNING, COMPLETED, FAILED, SUPERSEDED, LEGACY = (
    "running", "completed", "failed", "superseded", "legacy_unverified",
)


def fact_identity_key(row: pd.Series) -> str:
    """R31/R26 canonical fact identity + content digest material."""
    def s(v: Any) -> str:
        return "" if v is None or (isinstance(v, float) and pd.isna(v)) or pd.isna(v) else str(v)

    ident = "|".join(
        s(row.get(c))
        for c in ("cik", "concept", "metric_name", "unit", "accn",
                  "start_date", "end_date", "instant_date", "fy", "fp",
                  "form", "filed", "frame")
    )
    val = row.get("value")
    content = "" if val is None or pd.isna(val) else repr(float(val))
    return f"{ident}|sha:{hashlib.sha256(content.encode()).hexdigest()[:16]}"


def fact_keys_digest(keys: list[str]) -> str:
    """R26: sha256 over the canonically serialized, sorted identity list."""
    canon = "\n".join(sorted(keys))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


class RunManager:
    def __init__(self, db: Any) -> None:
        self.db = db

    def begin(
        self,
        analysis_date: date,
        methodology_version: str,
        *,
        source: str = "pipeline",
        git_commit: str | None = None,
        config_hash: str | None = None,
        xbrl_mapping_hash: str | None = None,
    ) -> str:
        run_id = str(uuid.uuid4())
        prior = self.latest_completed(analysis_date, methodology_version)
        self.db._con.execute(
            """
            INSERT INTO runs (run_id, analysis_date, methodology_version,
                status, started_at, supersedes_run_id, git_commit, config_hash,
                xbrl_mapping_hash, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [run_id, analysis_date, methodology_version, RUNNING,
             datetime.now(), prior, git_commit, config_hash,
             xbrl_mapping_hash, source],
        )
        return run_id

    def latest_completed(
        self, analysis_date: date, methodology_version: str | None = None
    ) -> str | None:
        q = ("SELECT run_id FROM runs WHERE analysis_date = ? "
             "AND status = 'completed'")
        params: list[Any] = [analysis_date]
        if methodology_version is not None:
            q += " AND methodology_version = ?"
            params.append(methodology_version)
        q += " ORDER BY completed_at DESC LIMIT 1"
        r = self.db._con.execute(q, params).fetchone()
        return r[0] if r else None

    def fail(self, run_id: str, error_summary: str) -> None:
        self.db._con.execute(
            "UPDATE runs SET status=?, error_summary=?, completed_at=? "
            "WHERE run_id=? AND status=?",
            [FAILED, str(error_summary)[:2000], datetime.now(), run_id, RUNNING],
        )

    def complete(
        self,
        run_id: str,
        *,
        manifest: dict[str, Any] | None = None,
        fact_keys: list[str] | None = None,
        universe: list[str] | None = None,
        reference: list[dict[str, Any]] | None = None,
        universe_hash: str | None = None,
        reference_distribution_hash: str | None = None,
        require: set[str] = frozenset({"metrics", "ranking"}),
    ) -> dict[str, Any]:
        """Validate outputs exist, persist manifest/universe/reference, then
        atomically mark completed + supersede the prior run (R23). `require`
        names outputs that must be non-empty: metrics|ranking|historical."""
        con = self.db._con
        run = con.execute(
            "SELECT run_id, analysis_date, methodology_version, status, "
            "supersedes_run_id FROM runs WHERE run_id = ?", [run_id]
        ).fetchone()
        if run is None:
            raise ValueError(f"unknown run {run_id}")
        if run[3] != RUNNING:
            raise ValueError(f"run {run_id} not running (status={run[3]})")

        counts = {
            t: con.execute(
                f"SELECT COUNT(*) FROM {tbl} WHERE run_id = ?", [run_id]
            ).fetchone()[0]
            for t, tbl in (
                ("metrics", "fundamental_metrics"),
                ("ranking", "ranking_results"),
                ("historical", "historical_scores"),
            )
            if t in require
        }
        if any(n == 0 for n in counts.values()):
            summary = " ".join(f"{k}={v}" for k, v in counts.items())
            self.fail(run_id, f"publication validation failed: {summary}")
            raise RuntimeError(
                f"run {run_id} failed publication validation ({summary})")

        manifest = dict(manifest or {})
        manifest.setdefault("run_id", run_id)
        manifest["fact_count_selected"] = len(fact_keys or [])
        if fact_keys:
            manifest["selected_fact_digest"] = fact_keys_digest(fact_keys)
        manifest_json = json.dumps(manifest, sort_keys=True, default=str)
        digest = hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()

        con.execute("BEGIN TRANSACTION")
        try:
            blob = gzip.compress("\n".join(sorted(fact_keys)).encode()) if fact_keys else None
            con.execute(
                "INSERT INTO run_manifest (run_id, manifest_json, digest, "
                "fact_keys_blob, computed_at) VALUES (?, ?, ?, ?, ?)",
                [run_id, manifest_json, digest, blob, datetime.now()],
            )
            if universe:
                con.register("univ_df", pd.DataFrame(
                    {"run_id": run_id, "ticker": universe}))
                con.execute("INSERT INTO run_universe SELECT * FROM univ_df")
                con.unregister("univ_df")
            if reference:
                con.register("ref_df", pd.DataFrame(
                    [{**r, "run_id": run_id} for r in reference]))
                con.execute(
                    "INSERT INTO run_reference SELECT run_id, factor, "
                    "\"lower\", \"upper\", reference_blob FROM ref_df")
                con.unregister("ref_df")
            con.execute(
                "UPDATE runs SET status=?, completed_at=?, fact_manifest_hash=?, "
                "universe_hash=COALESCE(?, universe_hash), "
                "reference_distribution_hash=COALESCE(?, reference_distribution_hash) "
                "WHERE run_id=?",
                [COMPLETED, datetime.now(), digest, universe_hash,
                 reference_distribution_hash, run_id],
            )
            # R23: supersede is atomic with completion — never mutates the old
            # run's stored outputs.
            if run[4]:
                con.execute(
                    "UPDATE runs SET status=? WHERE run_id=? AND status=?",
                    [SUPERSEDED, run[4], COMPLETED],
                )
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        return {"run_id": run_id, "digest": digest}

    def synthesize_legacy(
        self, analysis_date: date, methodology_version: str
    ) -> str:
        """R24: deterministic per-date synthesized run for pre-schema rows —
        terminal legacy_unverified status."""
        run_id = f"legacy-{analysis_date}-{methodology_version}"
        existing = self.db._con.execute(
            "SELECT 1 FROM runs WHERE run_id = ?", [run_id]).fetchone()
        if not existing:
            self.db._con.execute(
                """
                INSERT INTO runs (run_id, analysis_date, methodology_version,
                    status, started_at, completed_at, source)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [run_id, analysis_date, methodology_version, LEGACY,
                 datetime.now(), datetime.now(), "legacy_synthesis"],
            )
        return run_id
