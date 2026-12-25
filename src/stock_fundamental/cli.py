from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime
from math import ceil
from pathlib import Path
from typing import Any

import pandas as pd

from .config.loader import (
    load_app_config,
    load_ranking_config,
    load_screens_config,
    load_universe_config,
    load_xbrl_mapping,
)
from .fundamentals.metrics import MetricsEngine
from .fundamentals.normalize import normalize_company_facts, normalize_mapped_facts
from .validation.securities import validate_securities, SecuritiesValidationReport
from .validation.classification import validate_classification, ClassificationCoverageReport
from .validation.benchmarks import validate_benchmarks, BenchmarkValidationReport
from .validation.provenance import validate_provenance, ProvenanceValidationReport
from .validation.data_quality import (
    DataQualityReport,
    DataQualityValidationReport,
    build_data_quality_report,
    validate_data_quality,
)
from .ingestion.cloud_sync import (
    pull_database,
    pull_mappings,
    push_database,
    push_mappings,
    push_output,
    sync_facts,
)
from .ingestion.pipeline import ingest_tickers
from .ingestion.raw_store import RawStore
from .logging_config import setup_logging
from .ranking.momentum import add_momentum
from .ranking.quadrant import add_quadrant_columns
from .ranking.scorer import compute_frozen_reference, score_universe, store_ranking
from .ranking.historical import reconstruct_historical_scores
from .reporting.export import RankingExporter
from .storage.duckdb import DuckDBManager

logger = logging.getLogger(__name__)


def _cmd_validate_config(args: argparse.Namespace) -> int:
    app = load_app_config()
    universe = load_universe_config()
    ranking = load_ranking_config()
    xbrl = load_xbrl_mapping()
    print(f"Config valid: universe={universe.name}, tickers={len(universe.tickers)}, groups={len(ranking.groups)}")
    return 0


def _cmd_universe(args: argparse.Namespace) -> int:
    universe = load_universe_config()
    print(f"Universe: {universe.name}")
    for t in universe.tickers:
        print(t)
    return 0


def _cmd_ingest(args: argparse.Namespace) -> int:
    if args.ticker:
        tickers = [args.ticker]
    else:
        tickers = load_universe_config().effective_tickers
    results = ingest_tickers(tickers, force=args.force)
    for r in results:
        print(f"{r.ticker}\t{r.status}\t{r.duration_seconds}s" + (f"\t{r.error}" if r.error else ""))
    return 0


def _run_dedicated_normalizers(db: Any, store: Any, companies: pd.DataFrame, xbrl: Any) -> int:
    """R1: dispatch each dedicated-mode metric's normalizer exactly
    once per invocation, after raw-fact loading (raw_facts is the
    canonical source — works under any companyfacts_mode)."""
    from .valuation.normalize import normalize_shares_outstanding_db

    total = 0
    for metric_name, cfg in xbrl.metrics.items():
        if cfg.normalization_mode != "dedicated_all_explicit":
            continue
        if metric_name == "shares_outstanding":
            total += normalize_shares_outstanding_db(db, cfg)
        else:
            raise ValueError(
                f"normalization_mode='dedicated_all_explicit' has no "
                f"dedicated routine for metric {metric_name!r}"
            )
    return total


# ---- P5-T4b run-versioning helpers ---------------------------------------

def _git_commit() -> str | None:
    import subprocess
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=10,
            cwd=Path(__file__).resolve().parents[2],
        )
        return out.stdout.strip() or None
    except Exception:
        return None


def _hash_files(paths: list[Path]) -> str:
    import hashlib
    h = hashlib.sha256()
    for p in sorted(paths):
        if p.exists():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def _config_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "config"


def _config_hash() -> str:
    return _hash_files([
        _config_dir() / n
        for n in ("config.yaml", "ranking.yaml", "universe.yaml",
                  "issuer_classes.yaml", "sic_sectors.yaml")
    ])


def _xbrl_hash() -> str:
    return _hash_files([_config_dir() / "xbrl_mapping.yaml"])


def _reference_rows(metrics: pd.DataFrame, ranking_cfg: Any) -> list[dict[str, Any]]:
    """R25: per-factor winsorization bounds + a compact decile summary of the
    reference distribution actually used for scoring."""
    from .ranking.scorer import compute_frozen_reference
    if metrics.empty:
        return []
    ref = compute_frozen_reference(metrics, ranking_cfg)
    rows = []
    for factor, r in ref.items():
        arr = r["reference"]
        deciles = (
            [float(arr[int(i * (len(arr) - 1) / 10)]) for i in range(11)]
            if len(arr) else []
        )
        rows.append({
            "factor": factor,
            "lower": r["lower"],
            "upper": r["upper"],
            "reference_blob": json.dumps({"deciles": deciles, "n": int(len(arr))}),
        })
    return rows


def _valuation_merge(db: Any, results: pd.DataFrame, analysis_date: Any, app: Any, skip_valuation: bool, ranking_cfg: Any = None) -> pd.DataFrame:
    """R5: valuation payload merged immediately before store_ranking.
    Skip mode performs no market_prices check and no fact/price queries;
    it still emits explicit FALSE markers + NULL payload."""
    from .valuation.engine import (
        add_valuation,
        coerce_for_storage,
        skipped_valuation_frame,
    )
    from .valuation.relative import _empty_relative, add_valuation_relatives

    enabled = (
        not skip_valuation
        and app.valuation is not None
        and app.valuation.enabled
    )
    if not enabled:
        return coerce_for_storage(
            _empty_relative(
                add_valuation(results, skipped_valuation_frame(results["ticker"]))
            )
        )

    from .config.loader import DEFAULT_CONFIG_DIR
    from .valuation.consumer import (
        InvalidationConsumer,
        compute_valuation_with_registry,
    )
    from .valuation.governance import (
        GovernanceLoader,
        parse_fact_adjudications_yaml,
        parse_issuer_classes_yaml,
    )

    vcfg = app.valuation
    map_path = Path(vcfg.issuer_classes_path)
    if not map_path.is_absolute():
        map_path = DEFAULT_CONFIG_DIR.parent / map_path
    # atomic map-version activation for changed content (no-op when
    # identical), then drain both invalidation channels before computing
    loader = GovernanceLoader(db)
    loader.load(
        parse_issuer_classes_yaml(map_path), provenance_ref=str(map_path)
    )
    adj_path = Path(vcfg.fact_adjudications_path)
    if not adj_path.is_absolute():
        adj_path = DEFAULT_CONFIG_DIR.parent / adj_path
    loader.load_adjudications(
        parse_fact_adjudications_yaml(adj_path), provenance_ref=str(adj_path)
    )
    max_lag = (
        app.market_data.max_price_lag_days if app.market_data is not None else 7
    )
    InvalidationConsumer(
        db,
        vcfg.price_source,
        max_price_lag_days=max_lag,
        exchange_calendar=vcfg.exchange_calendar,
    ).consume()
    # P3.9: rank path routes through the registry overlay — the
    # certified class-binding registry governs equivalence for
    # issuers whose engine market_cap stays NULL. No-op when the
    # registry tables are empty (apply_registry_market_cap returns
    # the engine frame unchanged).
    vdf = compute_valuation_with_registry(
        db,
        analysis_date,
        vcfg.price_source,
        max_price_lag_days=max_lag,
        exchange_calendar=vcfg.exchange_calendar,
    )
    merged = add_valuation(results, vdf)
    # P3.3: relative valuation on the merged frame — declared-dimension
    # cheap percentiles, sufficiency gate, score/coverage fields. The
    # ranking package is untouched; P2.1 reliability bands are reused.
    if ranking_cfg is None:
        raise ValueError(
            "valuation relatives require ranking_cfg (benchmark "
            "reliability bands live on RankingFullConfig)"
        )
    bands = ranking_cfg.benchmark_reliability.bands
    merged = add_valuation_relatives(
        merged,
        vcfg.metrics,
        bands,
        vcfg.min_benchmark_observations,
        vcfg.min_coverage,
    )
    return coerce_for_storage(merged)


def _cmd_normalize(args: argparse.Namespace) -> int:
    app = load_app_config()
    xbrl = load_xbrl_mapping()
    store = RawStore(app.storage.raw_directory)
    db = DuckDBManager(app.storage.database)
    companies = db.query_df("SELECT cik, ticker, company_name FROM companies")
    total_raw = 0
    total_norm = 0
    for _, row in companies.iterrows():
        cik, ticker = row["cik"], row["ticker"]
        if not store.exists("companyfacts", cik):
            logger.warning("No companyfacts for %s", ticker)
            continue
        companyfacts = store.read("companyfacts", cik)
        raw_rows = normalize_company_facts(cik, ticker, companyfacts)
        norm_rows = normalize_mapped_facts(cik, ticker, companyfacts, xbrl)
        raw_stats = db.insert_raw_facts(raw_rows)
        norm_stats = db.insert_normalized_facts(norm_rows)
        total_raw += raw_stats["inserted"]
        total_norm += norm_stats["inserted"]
    total_norm += _run_dedicated_normalizers(db, store, companies, xbrl)
    db.close()
    print(f"Normalized {len(companies)} companies, {total_raw} raw facts, {total_norm} mapped facts")
    return 0


def _cmd_metrics(args: argparse.Namespace) -> int:
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    from .storage.runs import RunManager
    run_mgr = RunManager(db)
    run_id = run_mgr.begin(
        date.today(), "manual", source="metrics",
        git_commit=_git_commit(), config_hash=_config_hash(),
        xbrl_mapping_hash=_xbrl_hash())
    engine = MetricsEngine(db, app_config=app)
    metrics = engine.calculate()
    if metrics.empty:
        print("metrics: no metrics calculated")
        run_mgr.fail(run_id, "no metrics calculated")
        db.close()
        return 1
    engine.store(metrics, run_id=run_id)
    run_mgr.complete(run_id, fact_keys=engine.selected_fact_keys(),
                     require={"metrics"})
    db.close()
    print(f"metrics: {len(metrics)} companies, {len(metrics.columns)} metrics "
          f"(run {run_id})")
    return 0


def _cmd_rank(args: argparse.Namespace) -> int:
    app = load_app_config()
    ranking_cfg = load_ranking_config()
    db = DuckDBManager(app.storage.database)
    analysis_date = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else date.today()
    # `daily` injects the frame it already computed/persisted at this
    # date — recomputing MetricsEngine here would double the dominant cost.
    metrics = getattr(args, "_precomputed_metrics", None)
    if metrics is None:
        metrics = MetricsEngine(db, app_config=app, analysis_date=analysis_date).calculate()
    if metrics.empty:
        print("rank: no metrics available; run metrics first")
        db.close()
        return 1
    results = score_universe(metrics, ranking_cfg, analysis_date)

    # P1.2: read historical_scores for momentum, filtered by methodology_version
    # AND the eight canonical snapshot dates for analysis_date (Gate 1a + 1b)
    from .ranking.historical import snapshot_dates as _snapshot_dates

    expected_dates = _snapshot_dates(
        analysis_date, ranking_cfg.momentum.trajectory_anchors
    )
    placeholders = ", ".join(["?"] * len(expected_dates))
    historical_df = db.query_df(
        f"SELECT ticker, snapshot_date, composite_score, data_quality_score, "
        f"methodology_version, snapshot_observation_count "
        f"FROM historical_scores_default "
        f"WHERE methodology_version = ? AND snapshot_date IN ({placeholders}) "
        f"AND (score_type IS NULL OR score_type = 'comparability')",
        [ranking_cfg.methodology_version, *[str(d) for d in expected_dates]],
    )
    results = add_momentum(results, historical_df, ranking_cfg, analysis_date)
    results = add_quadrant_columns(results, ranking_cfg)
    results = _valuation_merge(
        db, results, analysis_date, app,
        getattr(args, "skip_valuation", False), ranking_cfg,
    )
    from .storage.runs import RunManager
    run_mgr = RunManager(db)
    run_id = getattr(args, "_run_id", None) or run_mgr.begin(
        analysis_date, ranking_cfg.methodology_version, source="rank",
        git_commit=_git_commit(), config_hash=_config_hash(),
        xbrl_mapping_hash=_xbrl_hash())
    store_ranking(db, results, analysis_date, run_id=run_id)

    # 5. validate: duplicate securities and benchmarks must be resolved
    sec_report = validate_securities(db, analysis_date)
    class_report = validate_classification(db, analysis_date)
    bench_report = validate_benchmarks(db, analysis_date)
    prov_report = validate_provenance(db, analysis_date)
    # P0.5: lightweight data-quality check (coverage + completeness only).
    dq_report = validate_data_quality(db, analysis_date, lightweight=True)
    print(sec_report.to_text())
    print(class_report.to_text())
    print(bench_report.to_text())
    print(prov_report.to_text())
    print(dq_report.to_text())
    if not (sec_report.is_valid and class_report.is_valid and bench_report.is_valid and prov_report.is_valid and dq_report.is_valid):
        run_mgr.fail(run_id, "validation failed")
        db.close()
        return 1

    run_mgr.complete(
        run_id,
        universe=sorted(results["ticker"].dropna().unique().tolist()),
        require={"ranking"})
    db.close()
    print(f"rank: {len(results)} companies ranked as of {analysis_date} "
          f"(run {run_id})")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    exporter = RankingExporter(db, app.storage.output_directory)
    if args.date:
        export_date = datetime.strptime(args.date, "%Y-%m-%d").date()
    else:
        # Default to the most recent ranking run
        latest = db.query_df("SELECT MAX(analysis_date) as latest FROM ranking_results_default").iloc[0]["latest"]
        if not latest or (hasattr(latest, "isna") and pd.isna(latest)):
            print("export: no ranking results; run rank first")
            db.close()
            return 1
        export_date = latest
    if hasattr(export_date, "strftime"):
        date_str = export_date.strftime("%Y-%m-%d")
    else:
        date_str = str(export_date)[:10]
    paths = exporter.export_all(date_str)
    if not paths:
        logger.warning("No outputs were generated for %s", date_str)
    print(f"export: ranking for {date_str} exported to {app.storage.output_directory}")
    db.close()
    return 0


def _cmd_screen(args: argparse.Namespace) -> int:
    from .ranking.screens import ScreeningEngine

    app = load_app_config()
    db = DuckDBManager(app.storage.database)

    if args.date:
        analysis_date = datetime.strptime(args.date, "%Y-%m-%d").date()
    else:
        latest = db.query_df(
            "SELECT MAX(analysis_date) AS latest FROM ranking_results_default"
        ).iloc[0]["latest"]
        if not latest or (hasattr(latest, "isna") and pd.isna(latest)):
            print("screen: no ranking results; run rank first")
            db.close()
            return 1
        analysis_date = latest if isinstance(latest, date) else latest.date()
    date_str = analysis_date.strftime("%Y-%m-%d")

    df = db.query_df(
        "SELECT * FROM ranking_results_default WHERE analysis_date = ?", [date_str]
    )
    if df.empty:
        print(f"screen: no ranking_results rows for {date_str}")
        db.close()
        return 1

    engine = ScreeningEngine(
        load_screens_config(), load_ranking_config(), app.valuation
    )

    only = None
    if args.only:
        only = {s.strip() for s in args.only.split(",") if s.strip()}
        unknown = only - set(engine.screen_names)
        if unknown:
            print(
                f"screen: unknown screen(s) {sorted(unknown)}; "
                f"valid: {sorted(engine.screen_names)}"
            )
            db.close()
            return 1

    results = {
        name: engine.apply_screen(df, name)
        for name in engine.screen_names
        if only is None or name in only
    }

    out_dir = Path(app.storage.output_directory) / "screen_results"
    out_dir.mkdir(parents=True, exist_ok=True)
    base_cols = [
        "ticker", "cik", "company_name", "sector", "industry", "peer_group",
        "composite_score", "data_quality_score", "quality_status",
        "risk_status", "analysis_date",
    ]
    for name, matched in results.items():
        cond_cols = [
            c.column
            for c in engine.screen(name).conditions
            if c.column not in base_cols
        ]
        cols = [c for c in base_cols + cond_cols if c in matched.columns]
        path = out_dir / f"screen_{name}_{date_str}.csv"
        matched[cols].to_csv(path, index=False, date_format="%Y-%m-%d")
        print(f"screen: {name}: {len(matched)} tickers -> {path}")

    summary = engine.screen_summary(results, len(df))
    summary_path = out_dir / f"screen_summary_{date_str}.csv"
    summary.to_csv(summary_path, index=False)
    print(f"screen: summary -> {summary_path}")
    if app.storage.prune_dated_outputs:
        from .reporting.housekeeping import prune_dated_outputs
        prune_dated_outputs(Path(app.storage.output_directory), analysis_date)
    db.close()
    return 0


def _cmd_stock_profile(args: argparse.Namespace) -> int:
    import sys as _sys

    from .ranking.reasons import build_reasons
    from .ranking.screens import ScreeningEngine
    from .reporting.profile import build_profile, render, screen_matches_for

    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    ticker = args.ticker.upper()

    if args.date:
        analysis_date = datetime.strptime(args.date, "%Y-%m-%d").date()
    else:
        latest = db.query_df(
            "SELECT MAX(analysis_date) AS latest FROM ranking_results_default"
        ).iloc[0]["latest"]
        if not latest or (hasattr(latest, "isna") and pd.isna(latest)):
            print("stock-profile: no ranking results; run rank first")
            db.close()
            return 1
        analysis_date = latest if isinstance(latest, date) else latest.date()
    date_str = analysis_date.strftime("%Y-%m-%d")

    df = db.query_df(
        "SELECT * FROM ranking_results_default WHERE analysis_date = ? AND ticker = ?",
        [date_str, ticker],
    )
    if df.empty:
        print(f"stock-profile: no ranking row for {ticker} on {date_str}")
        db.close()
        return 1

    engine = ScreeningEngine(
        load_screens_config(), load_ranking_config(), app.valuation
    )
    matches = screen_matches_for(df, engine)
    reasons = build_reasons(df.iloc[0], load_ranking_config())
    profile = build_profile(df.iloc[0], matches, reasons)
    rendered = render(profile, args.format)

    out_dir = Path(app.storage.output_directory)
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = "txt" if args.format == "text" else "json"
    path = out_dir / f"stock_profile_{ticker}_{date_str}.{ext}"
    path.write_text(rendered, encoding="utf-8")

    if args.format == "json":
        print(rendered)  # stdout: JSON document only (AC14)
        print(f"stock-profile: written to {path}", file=_sys.stderr)
    else:
        print(rendered)
        print(f"stock-profile: written to {path}")
    if app.storage.prune_dated_outputs:
        from .reporting.housekeeping import prune_dated_outputs
        prune_dated_outputs(Path(app.storage.output_directory), analysis_date)
    db.close()
    return 0


def _cmd_serve_api(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run(
        "stock_fundamental.api:app", host=args.host, port=args.port,
        reload=args.reload,
    )
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    analysis_date = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else None
    # P0.5: run all 5 validations and produce the unified DataQualityReport.
    report = build_data_quality_report(db, analysis_date)
    print(report.summary_line())
    print()
    print(report.to_text())
    db.close()
    return 0 if report.is_valid else 1


def _cmd_pipeline(args: argparse.Namespace) -> int:
    logger.info("Starting full pipeline")
    app = load_app_config()
    analysis_date = date.today()
    raw_dir = Path(app.storage.raw_directory)
    store = RawStore(raw_dir)

    # 0. Pull raw facts, mappings, and database from R2/S3 before ingestion
    if app.storage.companyfacts_mode == "r2" and app.storage.cloud.enabled:
        sync_facts(raw_dir, app.storage.cloud, "companyfacts", "pull")
    if app.storage.cloud.enabled:
        pull_mappings(raw_dir, app.storage.cloud)
        pull_database(Path(app.storage.database), app.storage.cloud)

    # 1. ingest (skip if using existing DB)
    if not getattr(args, "skip_ingest", False):
        tickers = load_universe_config().effective_tickers
        ingest_tickers(tickers)
    else:
        logger.info("Skipping ingest; using existing companies and normalized_facts")

    # 2. normalize
    xbrl = load_xbrl_mapping()
    db = DuckDBManager(app.storage.database)

    # Limit how much history is kept in DuckDB
    annual_years = app.analysis.annual_periods
    quarterly_years = int(ceil(app.analysis.quarterly_periods / 4))
    min_fy = analysis_date.year - max(annual_years, quarterly_years)

    def _within_lookback(row: dict[str, Any]) -> bool:
        fy = row.get("fy")
        if fy is None:
            return False
        try:
            return int(fy) >= min_fy
        except (TypeError, ValueError):
            return False

    companies = db.query_df("SELECT cik, ticker, company_name FROM companies")
    active_ciks = set(companies["cik"].unique())
    for _, row in companies.iterrows():
        cik, ticker = row["cik"], row["ticker"]
        if not store.exists("companyfacts", cik):
            continue
        companyfacts = store.read("companyfacts", cik)
        raw_rows = [r for r in normalize_company_facts(cik, ticker, companyfacts) if _within_lookback(r)]
        norm_rows = [r for r in normalize_mapped_facts(cik, ticker, companyfacts, xbrl) if _within_lookback(r)]
        db.insert_raw_facts(raw_rows)
        db.insert_normalized_facts(norm_rows)
    _run_dedicated_normalizers(db, store, companies, xbrl)

    # 2.5 P3.1 market-data stage — after universe/ingest (tickers known),
    # before metrics; isolated from SEC writes
    if not getattr(args, "skip_prices", False) and app.market_data is not None:
        from .marketdata.classify import EvidenceRegistry
        from .marketdata.runner import run_prices

        registry_path = (
            Path(__file__).resolve().parents[2]
            / "config" / "event_evidence.yaml"
        )
        registry = EvidenceRegistry.from_yaml(registry_path)
        tickers_all = [
            r[0] for r in db.execute(
                "SELECT ticker FROM companies ORDER BY ticker"
            ).fetchall()
        ]
        report = run_prices(
            db=db, config=app.market_data, tickers=tickers_all,
            start=date.today().replace(year=date.today().year - app.market_data.history_years),
            end=date.today(), registry=registry,
        )
        logger.info("prices stage: %s/%s covered", report["covered"], report["universe"])

    # 3. metrics
    company_count = db.query_df("SELECT COUNT(*) AS n FROM companies").iloc[0]["n"]
    if int(company_count) == 0:
        print("pipeline: companies table is empty; run without --skip-ingest first")
        db.close()
        return 1

    # P5-T4b: run lifecycle wraps the metrics+rank publication path.
    from .storage.runs import RunManager

    run_mgr = RunManager(db)
    ranking_cfg = load_ranking_config()
    run_id = run_mgr.begin(
        analysis_date,
        ranking_cfg.methodology_version,
        source="pipeline",
        git_commit=_git_commit(),
        config_hash=_config_hash(),
        xbrl_mapping_hash=_xbrl_hash(),
    )
    engine = MetricsEngine(db, app_config=app, analysis_date=analysis_date)
    metrics = engine.calculate()
    engine.store(metrics, analysis_date, run_id=run_id)

    # 4. rank
    results = score_universe(metrics, ranking_cfg, analysis_date)

    # P1.2: read historical_scores for momentum
    from .ranking.historical import snapshot_dates as _snapshot_dates

    expected_dates = _snapshot_dates(
        analysis_date, ranking_cfg.momentum.trajectory_anchors
    )
    placeholders = ", ".join(["?"] * len(expected_dates))
    historical_df = db.query_df(
        f"SELECT ticker, snapshot_date, composite_score, data_quality_score, "
        f"methodology_version, snapshot_observation_count "
        f"FROM historical_scores_default "
        f"WHERE methodology_version = ? AND snapshot_date IN ({placeholders}) "
        f"AND (score_type IS NULL OR score_type = 'comparability')",
        [ranking_cfg.methodology_version, *[str(d) for d in expected_dates]],
    )
    results = add_momentum(results, historical_df, ranking_cfg, analysis_date)
    results = add_quadrant_columns(results, ranking_cfg)
    results = _valuation_merge(
        db, results, analysis_date, app,
        getattr(args, "skip_valuation", False), ranking_cfg,
    )
    store_ranking(db, results, analysis_date, run_id=run_id)

    # 4.5 validate: duplicate securities and classification must be resolved
    sec_report = validate_securities(db, analysis_date)
    class_report = validate_classification(db, analysis_date)
    bench_report = validate_benchmarks(db, analysis_date)
    prov_report = validate_provenance(db, analysis_date)
    # P0.5: lightweight data-quality check (coverage + completeness only).
    dq_report = validate_data_quality(db, analysis_date, lightweight=True)
    unified = DataQualityReport(
        securities=sec_report,
        classification=class_report,
        benchmarks=bench_report,
        provenance=prov_report,
        data_quality=dq_report,
    )
    print(unified.summary_line())
    print()
    print(sec_report.to_text())
    print(class_report.to_text())
    print(bench_report.to_text())
    print(prov_report.to_text())
    print(dq_report.to_text())
    if not unified.is_valid:
        run_mgr.fail(run_id, "unified validation failed: " + unified.summary_line())
        db.close()
        return 1

    # P5-T4b R23/R25/R26: publication validation passed -> persist manifest,
    # universe, reference distribution; complete + atomically supersede.
    run_mgr.complete(
        run_id,
        manifest={
            "analysis_date": str(analysis_date),
            "fact_scope": "normalized_facts filed<=T fy>=min_fy (canonical winners)",
            "recoverable_inputs": {
                "facts": "normalized_facts + run_manifest.fact_keys_blob",
                "universe": "run_universe",
                "reference": "run_reference",
                "filings": "filings",
            },
        },
        fact_keys=engine.selected_fact_keys(),
        universe=sorted(metrics["ticker"].dropna().unique().tolist())
        if not metrics.empty else [],
        reference=_reference_rows(metrics, ranking_cfg),
    )

    # 5. export
    exporter = RankingExporter(db, app.storage.output_directory)
    paths = exporter.export_all(str(analysis_date))
    if not paths:
        logger.warning("No outputs were generated for %s", analysis_date)

    # 6. housekeeping: compact only — P5-T4a R17 removed all age-based
    # deletion of historical outputs from the normal pipeline path; intentional
    # deletion requires the explicit retention operator path (R18).
    db.housekeep()

    # 7. raw cache management
    # Remove stale CIKs not in the active universe
    store.cleanup_stale("companyfacts", active_ciks)
    store.cleanup_stale("submissions", active_ciks)

    # Push to R2 before deleting local files
    if app.storage.companyfacts_mode == "r2" and app.storage.cloud.enabled:
        sync_facts(raw_dir, app.storage.cloud, "companyfacts", "push")
    if app.storage.submissions_mode == "r2" and app.storage.cloud.enabled:
        sync_facts(raw_dir, app.storage.cloud, "submissions", "push")

    # Delete active local files if not in keep mode
    if app.storage.companyfacts_mode != "keep":
        for cik in active_ciks:
            store.delete("companyfacts", cik)
    if app.storage.submissions_mode != "keep":
        for cik in active_ciks:
            store.delete("submissions", cik)

    db.close()

    # 8. Push database, mappings, and outputs to R2/S3
    if app.storage.cloud.enabled:
        push_database(Path(app.storage.database), app.storage.cloud)
        push_mappings(raw_dir, app.storage.cloud)
        push_output(Path(app.storage.output_directory), app.storage.cloud)

    print(f"pipeline: completed for {analysis_date}")
    return 0


def _cmd_classification_import(args: argparse.Namespace) -> int:
    """P3.6: snapshot flight company_metadata into
    classification_observations (append-only batch)."""
    from .fundamentals.classification import import_observations
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    rep = import_observations(db)
    db.close()
    print(
        f"classification-import: {rep['inserted']} observations "
        f"(batch {rep['batch_id']}, {rep['source_detail']})"
        + (f"; unresolved identity: {rep['identity_unresolved']}"
           if rep["identity_unresolved"] else "")
    )
    return 0


def _cmd_classification_audit(args: argparse.Namespace) -> int:
    """P3.6: per-SIC audit/remediation queue + YAML additions."""
    from .fundamentals.classification import (
        apply_remediation, build_audit, load_equivalence)
    from .fundamentals.sector import DEFAULT_SIC_PATH
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    obs = db.latest_classification_observations()
    if obs.empty:
        print("classification-audit: no observations; run "
              "classification-import first")
        db.close()
        return 1
    audit = build_audit(db, obs, load_equivalence())
    out_dir = Path(app.storage.output_directory)
    out_dir.mkdir(parents=True, exist_ok=True)
    audit_path = out_dir / "classification_audit.csv"
    audit.to_csv(audit_path, index=False)
    rep = {"audit_path": str(audit_path), "sics": len(audit)}
    if args.apply:
        rem = apply_remediation(audit, DEFAULT_SIC_PATH, date.today())
        report_path = out_dir / "classification_remediation_report.json"
        report_path.write_text(json.dumps(rem, indent=2), encoding="utf-8")
        rep["remediation"] = rem
    print(json.dumps(rep, indent=2) if args.apply else
          f"classification-audit: {len(audit)} SICs -> {audit_path} "
          f"(pass --apply to write remediation entries)")
    db.close()
    return 0


def _cmd_classification_reconcile(args: argparse.Namespace) -> int:
    """P3.7: production-eligible reconciliation import — freezes raw
    finviz + raw yahoo + canonical + per-dimension winner."""
    from .fundamentals.classification import reconcile_import
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    rep = reconcile_import(
        db,
        delay_s=args.delay,
        limit=args.limit,
        progress=lambda i, n: print(f"  yf fetch {i}/{n}", flush=True),
    )
    db.close()
    print(json.dumps(rep, indent=2))
    return 0


def _cmd_classification_sync(args: argparse.Namespace) -> int:
    """Light daily sync of canonical company_metadata labels
    (user-directed; no per-provider reconciliation — the upstream
    consolidation is the evidenced basis)."""
    from .fundamentals.classification import sync_consolidated
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    try:
        rep = sync_consolidated(db)
    except Exception as exc:
        print(f"classification-sync: failed — {exc}")
        db.close()
        return 1
    db.close()
    print(f"classification-sync: {rep['inserted']} observations "
          f"(batch {rep['batch_id']}, {rep['eligible']} eligible, "
          f"{rep['source_detail']})")
    if rep["identity_unresolved"]:
        print(f"  identity unresolved: {rep['identity_unresolved']}")
    return 0


def _cmd_daily(args: argparse.Namespace) -> int:
    """Orchestrated daily run (P2.0 cadence): ingest → normalize → prices →
    classification-sync → reclassify → metrics → rank → export. Data staleness
    degrades to warnings with an as-of summary; only a missing
    snapshot is a hard failure (user directive — a working ranking
    beats a dead one)."""
    steps: list[tuple[str, int | None]] = []

    def _step(name: str, fn, **kw) -> bool:
        print(f"\n===== daily: {name} =====", flush=True)
        try:
            rc = fn(argparse.Namespace(**kw))
            steps.append((name, rc))
            if rc:
                print(f"daily: {name} returned {rc} — continuing "
                      f"(degraded)", flush=True)
            return rc == 0
        except Exception as exc:
            steps.append((name, -1))
            print(f"daily: {name} failed — {exc} (continuing)",
                  flush=True)
            return False

    version = load_ranking_config().methodology_version
    run_id = datetime.now().strftime("daily-%Y%m%dT%H%M%S")
    print(f"daily {run_id}: methodology_version={version}", flush=True)

    def _ingest_step(ns) -> int:
        app2 = load_app_config()
        raw_dir2 = Path(app2.storage.raw_directory)
        if app2.storage.cloud.enabled:
            try:
                if app2.storage.companyfacts_mode == "r2":
                    sync_facts(raw_dir2, app2.storage.cloud, "companyfacts", "pull")
                    sync_facts(raw_dir2, app2.storage.cloud, "submissions", "pull")
                pull_mappings(raw_dir2, app2.storage.cloud)
            except Exception as exc:
                print(f"ingest: R2 pull failed ({exc}) — continuing on local cache",
                      flush=True)
        results = ingest_tickers(load_universe_config().effective_tickers)
        counts: dict[str, int] = {}
        unmapped: list[str] = []
        failed: list[str] = []
        for r in results:
            counts[r.status] = counts.get(r.status, 0) + 1
            if r.status != "FAILED":
                continue
            if r.error and "not found in SEC mapping" in r.error:
                unmapped.append(r.ticker)
            else:
                failed.append(r.ticker)
        print(f"ingest: {counts} of {len(results)} tickers", flush=True)
        if unmapped:
            print(f"ingest: {len(unmapped)} universe tickers absent from SEC "
                  f"mapping (delisted/ETF — not degraded): "
                  f"{', '.join(unmapped[:20])}"
                  + (" ..." if len(unmapped) > 20 else ""), flush=True)
        if failed:
            print(f"ingest: FAILED tickers: {', '.join(failed[:20])}"
                  + (" ..." if len(failed) > 20 else ""), flush=True)
        if app2.storage.cloud.enabled and app2.storage.companyfacts_mode == "r2":
            try:
                sync_facts(raw_dir2, app2.storage.cloud, "companyfacts", "push")
                sync_facts(raw_dir2, app2.storage.cloud, "submissions", "push")
            except Exception as exc:
                print(f"ingest: R2 push failed ({exc}) — continuing", flush=True)
        return 1 if failed else 0

    # 0. SEC facts refresh — pull_database intentionally NOT done here:
    # overwriting the live DB with a (possibly older) R2 copy is too
    # dangerous for a daily step. Per-ticker companyfacts only re-download
    # when submissions show a newer 10-K/10-Q (_should_refresh_companyfacts).
    if not getattr(args, "skip_ingest", False):
        _step("ingest", _ingest_step)
        _step("normalize", _cmd_normalize)

    # ruling-pinned order: classification BEFORE metrics, because the
    # P2.0 metrics resolver consumes classification observations
    # 1. market prices (stale prices degrade valuation, never block)
    if not getattr(args, "skip_prices", False):
        _step("prices", _cmd_prices, ticker=None, start=None, end=None,
              max_tickers=None, revalidate=False)
    # 2. classification sync + label cache (flight down → old labels)
    if not getattr(args, "skip_classification", False):
        _step("classification-sync", _cmd_classification_sync)
        _step("reclassify", _cmd_reclassify)
    # 3+4. metrics computed ONCE at the snapshot date — the frame is
    # persisted to fundamental_metrics AND reused by rank (previously
    # rank rebuilt the engine a second time). P5-T4b: one shared run_id
    # spans both stores so the snapshot is a single coherent run.
    shared_metrics: dict[str, pd.DataFrame] = {}
    _shared: dict[str, Any] = {}
    _db_run = DuckDBManager(load_app_config().storage.database)
    from .storage.runs import RunManager
    _rm = RunManager(_db_run)
    _shared["run_id"] = _rm.begin(
        (datetime.strptime(args.date, "%Y-%m-%d").date()
         if getattr(args, "date", None) else date.today()),
        version, source="daily",
        git_commit=_git_commit(), config_hash=_config_hash(),
        xbrl_mapping_hash=_xbrl_hash())
    _db_run.close()

    def _metrics_step(ns) -> int:
        app2 = load_app_config()
        db2 = DuckDBManager(app2.storage.database)
        ad = (datetime.strptime(ns.date, "%Y-%m-%d").date()
              if getattr(ns, "date", None) else date.today())
        engine = MetricsEngine(db2, app_config=app2, analysis_date=ad)
        m = engine.calculate()
        if m.empty:
            print("metrics: no metrics calculated")
            db2.close()
            return 1
        engine.store(m, ad, run_id=_shared["run_id"])
        db2.close()
        shared_metrics["df"] = m
        print(f"metrics: {len(m)} companies, {len(m.columns)} metrics")
        return 0

    def _rank_step(ns) -> int:
        ns._precomputed_metrics = shared_metrics.get("df")
        ns._run_id = _shared["run_id"]
        return _cmd_rank(ns)

    _step("metrics", _metrics_step, date=args.date)
    _step("rank", _rank_step, date=args.date, skip_valuation=False)
    # 5. export latest snapshot
    _step("export", _cmd_export, date=args.date)

    # ---- as-of summary (ruling: run date vs data date explicit) ----
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    snap = db.query_df(
        "SELECT MAX(analysis_date) d, COUNT(*) n FROM ranking_results_default "
        "WHERE analysis_date = (SELECT MAX(analysis_date) FROM "
        "ranking_results WHERE methodology_version = ?)",
        [version])
    latest_price = db.query_df(
        "SELECT MAX(price_date) d FROM market_prices").iloc[0]["d"]
    latest_obs = db.query_df(
        "SELECT observed_at d, batch_id b FROM classification_observations "
        "QUALIFY row_number() OVER (ORDER BY observed_at DESC) = 1").iloc[0]
    metrics_rows = db.query_df(
        "SELECT COUNT(*) n FROM fundamental_metrics_default").iloc[0]["n"]
    facts_asof = db.query_df(
        "SELECT MAX(filed) d FROM normalized_facts").iloc[0]["d"]
    db.close()
    rows = int(snap.iloc[0]["n"]) if snap.iloc[0]["n"] else 0
    degraded = [n for n, rc in steps if rc not in (0, None)]
    summary = {
        "run_id": run_id,
        "methodology_version": version,
        "steps": {n: ("ok" if rc == 0 else f"rc={rc}")
                  for n, rc in steps},
        "snapshot_date": str(snap.iloc[0]["d"]),
        "snapshot_rows": rows,
        "market_data_asof": str(latest_price),
        "facts_asof": str(facts_asof),
        "classification_asof": str(latest_obs["d"]),
        "classification_batch": str(latest_obs["b"]),
        "metrics_store_rows": int(metrics_rows),
        "verdict": ("FAIL" if rows == 0
                    else ("WARNING" if degraded else "PASS")),
    }
    out_dir = Path(app.storage.output_directory)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / f"daily_run_{run_id}.json"
    summary_path.write_text(json.dumps(summary, indent=2))
    if app.storage.prune_dated_outputs and snap.iloc[0]["d"]:
        from .reporting.housekeeping import prune_dated_outputs
        prune_dated_outputs(
            out_dir, date.fromisoformat(str(snap.iloc[0]["d"])[:10])
        )
    print("\n===== daily summary =====")
    for name, rc in steps:
        status = "ok" if rc == 0 else ("FAILED" if rc == -1 else f"rc={rc}")
        print(f"  {name}: {status}")
    print(f"  snapshot: {summary['snapshot_date']} — {rows} rows ({version})")
    print(f"  market data as-of: {latest_price}")
    print(f"  facts as-of: {facts_asof}")
    print(f"  classification as-of: {latest_obs['d']} ({latest_obs['b']})")
    print(f"  metrics store rows: {metrics_rows}")
    print(f"  summary written: {summary_path}")
    if rows == 0:
        print("daily: NO snapshot produced — hard failure")
        return 1
    if degraded:
        print(f"daily: completed with degraded steps: {degraded}")
    else:
        print("daily: all steps ok")
    return 0


def _cmd_reclassify(args: argparse.Namespace) -> int:
    """P3.6/P3.7: refresh companies labels — consolidated canonical
    values under P2.0, SIC classify() output under P1.0."""
    from .config.loader import load_ranking_config
    from .fundamentals.classification import reclassify
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    if load_ranking_config().methodology_version == "P2.0":
        # latest batch across consolidated provenance sources
        # ('consolidated' recon epoch + 'upstream_consolidated' syncs)
        obs = db.query_df(
            "SELECT * FROM classification_observations "
            "WHERE source IN ('consolidated', 'upstream_consolidated') "
            "AND batch_id = (SELECT MAX(batch_id) FROM "
            "classification_observations WHERE source IN "
            "('consolidated', 'upstream_consolidated'))")
        obs = obs[obs["eligible"] == True][  # noqa: E712
            ["ticker", "sector", "industry"]]
        db._con.register("canon_df", obs)
        db._con.execute(
            "UPDATE companies c SET sector = o.sector, "
            "industry = o.industry, peer_group = o.industry "
            "FROM canon_df o WHERE c.ticker = o.ticker")
        n = db._con.execute(
            "SELECT COUNT(*) FROM companies c JOIN canon_df o "
            "ON c.ticker = o.ticker").fetchone()[0]
        db._con.unregister("canon_df")
        db.close()
        print(f"reclassify(p2): {n} companies carry canonical labels")
    else:
        changed = reclassify(db)
        db.close()
        print(f"reclassify: {changed}")
    return 0


def _cmd_statarb(args: argparse.Namespace) -> int:
    """P4.0/P4.1 stat-arb/CSER research module."""
    from .statarb.prices import load_config, load_or_fetch_panel
    cfg = load_config()
    step = args.step
    if step == "p41":
        from .statarb.pipeline41 import run_pipeline41
        steps = args.steps.split(",") if getattr(args, "steps", None) else None
        run_pipeline41(cfg, steps)
        return 0
    if step == "build-universe":
        from .statarb.universe import build_universe
        uni = build_universe(cfg, load_or_fetch_panel(cfg, refresh=args.refresh))
        print(f"universe: {len(uni)} (date,ticker) rows -> "
              f"{cfg['paths']['out_dir']}/{cfg['paths']['universe']}")
        return 0
    if step == "build-residuals":
        from .statarb.residuals import build_residuals
        r = build_residuals(cfg, load_or_fetch_panel(cfg, refresh=args.refresh))
        print(f"residuals: {len(r)} rows")
        return 0
    if step == "build-features":
        from .statarb.features import build_features
        f = build_features(cfg, load_or_fetch_panel(cfg, refresh=args.refresh))
        print(f"features: {len(f)} rows, {len(f.columns)-2} features")
        return 0
    if step == "build-labels":
        from .statarb.labels import build_labels
        labs = build_labels(cfg, load_or_fetch_panel(cfg, refresh=args.refresh))
        for h, df in labs.items():
            print(f"labels_{h}d: {len(df)} rows")
        return 0
    if step == "backtest" or step == "report":
        from .statarb.backtest import run_backtest
        horizons = [args.horizon] if args.horizon else cfg["labels"]["horizons"]
        results = {}
        for h in horizons:
            for m in ([args.model] if step == "backtest" else ["lgbm", "ridge"]):
                res = run_backtest(cfg, h, model=m)
                c = res["checks"]
                print(f"H{h} {m}: IC={c['ic_mean']:.4f} t={c['ic_tstat']:.2f} "
                      f"sharpe1x={c.get('sharpe_1x', float('nan')):.2f}")
                results[(h, m)] = res
        if step == "report":
            from .statarb.report import write_report
            out = write_report(cfg, results)
            print(f"report: {out}")
        return 0
    return 1


def _cmd_valuation_gate(args: argparse.Namespace) -> int:
    """P3.6/P3.5-OD4: measure-only activation-gate telemetry."""
    from .fundamentals.classification import measure_valuation_gate
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    rep = measure_valuation_gate(
        db, args.date, Path(app.storage.output_directory))
    if app.storage.prune_dated_outputs:
        from .reporting.housekeeping import prune_dated_outputs
        prune_dated_outputs(
            Path(app.storage.output_directory),
            date.fromisoformat(str(rep["snapshot"])[:10]),
        )
    db.close()
    print(f"valuation-gate {rep['snapshot']}: coverage={rep['coverage']:.1%} "
          f"NO_GROUP={rep['nogroup_share']:.1%} "
          f"sector_fails={sum(1 for s in rep['sector_buckets'] if not s['pass'])} "
          f"two_consecutive={rep['cond_d_two_consecutive']} "
          f"OD4={'PASS' if rep['od4_pass'] else 'FAIL'}")
    return 0


def _cmd_prices(args: argparse.Namespace) -> int:
    """P3.1: fetch + reconstruct + persist market prices.

    Fetch universe = companies table (R0.1). --ticker restricts to
    explicit symbols. --start/--end bound the window; --end exclusive
    on the provider side (mapped internally to end+1day).
    """
    from .marketdata.classify import EvidenceRegistry
    from .marketdata.runner import run_prices

    app = load_app_config()
    if app.market_data is None:
        print("prices: config lacks a market_data: section")
        return 1
    md = app.market_data
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )

    # CLI date validation pre-provider
    try:
        start = datetime.strptime(args.start, "%Y-%m-%d").date() if args.start else None
        end = datetime.strptime(args.end, "%Y-%m-%d").date() if args.end else None
    except ValueError:
        print("prices: dates must be ISO YYYY-MM-DD")
        return 1
    today = date.today()
    start = start or (today.replace(year=today.year - md.history_years))
    end = end or today
    if start > end:
        print("prices: --start must not exceed --end")
        return 1
    if end > today:
        print("prices: --end must not be in the future")
        return 1

    db = DuckDBManager(app.storage.database)
    if args.ticker:
        tickers = [t.strip().upper() for t in args.ticker]
    else:
        tickers = [
            r[0] for r in db.execute(
                "SELECT ticker FROM companies ORDER BY ticker"
            ).fetchall()
        ]
    if args.max_tickers:
        tickers = tickers[: args.max_tickers]

    registry_path = (
        Path(__file__).resolve().parents[2]
        / "config" / "event_evidence.yaml"
    )
    registry = EvidenceRegistry.from_yaml(registry_path)

    try:
        report = run_prices(
            db=db, config=md, tickers=tickers,
            start=start, end=end, registry=registry,
            revalidate_only=bool(getattr(args, "revalidate", False)),
        )
    except Exception as exc:
        print(f"prices: aborted — {exc}")
        db.close()
        return 1
    db.close()

    if "revalidated" in report:
        rc = report["revalidated"]
        print(f"prices --revalidate: {rc['tickers']} tickers / "
              f"{rc['rows']} rows recomputed")
        print(f"  reconstruction: {rc['valid']} VALID / "
              f"{rc['unavailable']} UNAVAILABLE")
        return 0

    print(f"prices: {report['covered']}/{report['universe']} tickers covered "
          f"({report['coverage_pct']:.1f}%)")
    print(f"  missing history: {len(report['missing_tickers'])}")
    print(f"  reconstruction: {report['reconstruction']['valid']} VALID / "
          f"{report['reconstruction']['unavailable']} UNAVAILABLE / "
          f"{report['reconstruction']['raw']} RAW")
    if report["reconstruction"]["unavailable_by_class"]:
        print("  unavailable by class:", report["reconstruction"]["unavailable_by_class"])
    return 0


def _cmd_ingest_bulk(args: argparse.Namespace) -> int:
    app = load_app_config()
    from stock_fundamental.ingestion.bulk import BulkSECProvider

    provider = BulkSECProvider(app)
    path = provider.ingest(args.year, args.quarter, Path(app.storage.raw_directory))
    print(f"ingest-bulk: downloaded and extracted {path}")
    return 0


def _cmd_historical(args: argparse.Namespace) -> int:
    """P1.1: reconstruct historical composite scores and store them.

    Generates current + 7 historical anchor snapshots relative to the
    supplied --date (default: today), freezes the reference distribution
    from that date's universe, and stores all 8 snapshots in the
    historical_scores table.

    P1.2: when --with-momentum is supplied, also runs the current rank
    flow (metrics -> score -> momentum -> quadrant) and stores the
    updated ranking_results with P1.2 momentum fields.
    """
    app = load_app_config()
    ranking_cfg = load_ranking_config()
    db = DuckDBManager(app.storage.database)
    analysis_date = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else date.today()

    score_type = getattr(args, "score_type", "comparability")
    metrics = None
    if score_type == "pit_strict":
        from .ranking.historical import reconstruct_pit_strict
        historical = reconstruct_pit_strict(
            db, analysis_date, ranking_cfg, app
        )
    else:
        # Freeze the reference distribution from the current universe (R2)
        metrics = MetricsEngine(db, app_config=app, analysis_date=analysis_date).calculate()
        if metrics.empty:
            print("historical: no metrics available for reference date; run metrics first")
            db.close()
            return 1
        frozen_ref = compute_frozen_reference(metrics, ranking_cfg)
        historical = reconstruct_historical_scores(
            db, analysis_date, ranking_cfg, app, frozen_ref
        )
    if historical.empty:
        print(f"historical: no historical scores produced for {analysis_date}")
        db.close()
        return 1

    from .storage.runs import RunManager
    run_mgr = RunManager(db)
    run_id = run_mgr.begin(
        analysis_date, ranking_cfg.methodology_version, source="historical",
        git_commit=_git_commit(), config_hash=_config_hash(),
        xbrl_mapping_hash=_xbrl_hash())
    db.store_historical_scores(historical, run_id=run_id)
    print(
        f"historical: {len(historical)} rows across "
        f"{historical['snapshot_date'].nunique()} snapshots stored for {analysis_date}"
    )

    # P1.2: optionally run momentum + quadrant + store ranking_results
    required = {"historical"}
    if getattr(args, "with_momentum", False):
        if metrics is None:
            metrics = MetricsEngine(
                db, app_config=app, analysis_date=analysis_date).calculate()
        results = score_universe(metrics, ranking_cfg, analysis_date)
        results = add_momentum(results, historical, ranking_cfg, analysis_date)
        results = add_quadrant_columns(results, ranking_cfg)
        results = _valuation_merge(
            db, results, analysis_date, app,
            getattr(args, "skip_valuation", False), ranking_cfg,
        )
        store_ranking(db, results, analysis_date, run_id=run_id)
        required.add("ranking")
        print(
            f"historical: momentum computed for {len(results)} tickers; "
            f"ranking_results updated for {analysis_date}"
        )

    run_mgr.complete(run_id, require=required)
    db.close()
    return 0


def _cmd_run_diff(args: argparse.Namespace) -> int:
    """P5-T4b R27: diff report between two runs of the same analysis_date."""
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    a, b = args.run_a, args.run_b

    rows = db.query_df(
        "SELECT run_id, analysis_date, methodology_version, status, "
        "started_at, completed_at, git_commit, config_hash, "
        "fact_manifest_hash FROM runs WHERE run_id IN (?, ?)", [a, b])
    if len(rows) != 2:
        print("ERROR: one or both run_ids not found", file=sys.stderr)
        db.close(); return 1
    ra = rows[rows["run_id"] == a].iloc[0]
    rb = rows[rows["run_id"] == b].iloc[0]
    print(f"run A: {a}  status={ra['status']}  date={ra['analysis_date']}  "
          f"method={ra['methodology_version']}  manifest={ra['fact_manifest_hash']}")
    print(f"run B: {b}  status={rb['status']}  date={rb['analysis_date']}  "
          f"method={rb['methodology_version']}  manifest={rb['fact_manifest_hash']}")
    if ra["analysis_date"] != rb["analysis_date"]:
        print("WARNING: analysis_dates differ — diff is informational only")

    # Universe membership delta
    ua = set(db.query_df("SELECT ticker FROM run_universe WHERE run_id=?", [a])["ticker"])
    ub = set(db.query_df("SELECT ticker FROM run_universe WHERE run_id=?", [b])["ticker"])
    print(f"\nuniverse: A={len(ua)} B={len(ub)}  +{len(ub - ua)} -{len(ua - ub)}")
    if ua - ub:
        print(f"  removed: {sorted(ua - ub)[:30]}")
    if ub - ua:
        print(f"  added:   {sorted(ub - ua)[:30]}")

    # Ranking deltas
    qa = db.query_df(
        "SELECT ticker, composite_score, rank FROM ranking_results "
        "WHERE run_id = ?", [a]).set_index("ticker")
    qb = db.query_df(
        "SELECT ticker, composite_score, rank FROM ranking_results "
        "WHERE run_id = ?", [b]).set_index("ticker")
    common = qa.index.intersection(qb.index)
    if len(common):
        merged = qa.loc[common].join(
            qb.loc[common], lsuffix="_a", rsuffix="_b")
        merged["d_score"] = merged["composite_score_b"] - merged["composite_score_a"]
        merged["d_rank"] = merged["rank_b"] - merged["rank_a"]
        changed = merged[(merged["d_score"].abs() > 1e-9) | (merged["d_rank"] != 0)]
        print(f"\nscores: {len(common)} common tickers, {len(changed)} changed")
        if len(changed):
            print(changed.sort_values("d_score", key=abs, ascending=False)
                  .head(30).to_string())
    else:
        print("\nscores: no common tickers")

    # Metric value deltas (materials for diagnosis)
    ma = db.query_df(
        "SELECT ticker, metric_name, metric_value FROM fundamental_metrics "
        "WHERE run_id = ?", [a])
    mb = db.query_df(
        "SELECT ticker, metric_name, metric_value FROM fundamental_metrics "
        "WHERE run_id = ?", [b])
    keys = ["ticker", "metric_name"]
    mm = ma.merge(mb, on=keys, suffixes=("_a", "_b"), how="outer", indicator=True)
    diff = mm[(mm["_merge"] != "both") |
              ((mm["metric_value_a"] - mm["metric_value_b"]).abs() > 1e-9)]
    print(f"\nmetrics: {len(mm)} row-pairs, {len(diff)} differing")
    if len(diff):
        print(diff.head(30).to_string())

    db.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="stock_fundamental", description="SEC fundamental data ranking CLI")
    sub = parser.add_subparsers(dest="command", help="Command to run")

    sub.add_parser("validate-config", help="Validate all configuration files")
    sub.add_parser("universe", help="Print configured universe")

    ingest = sub.add_parser("ingest", help="Ingest SEC data")
    ingest.add_argument("--ticker", type=str, default=None)
    ingest.add_argument("--force", action="store_true", default=False)

    sub.add_parser("normalize", help="Normalize raw facts")
    sub.add_parser("metrics", help="Calculate fundamental metrics")

    rank = sub.add_parser("rank", help="Calculate ranking")
    rank.add_argument("--date", type=str, default=None, help="Historical ranking as YYYY-MM-DD")
    rank.add_argument("--skip-valuation", action="store_true", default=False,
                      help="Skip the valuation stage; store explicit FALSE markers (P3.2)")

    export = sub.add_parser("export", help="Export ranking for a date")
    export.add_argument("--date", type=str, default=None, help="Export historical ranking as YYYY-MM-DD (default: latest)")

    screen = sub.add_parser("screen", help="Apply configured screens to a stored ranking snapshot (P2.2)")
    screen.add_argument("--date", type=str, default=None, help="Ranking date as YYYY-MM-DD (default: latest)")
    screen.add_argument("--only", type=str, default=None, help="Comma-separated screen names to run (default: all)")

    prof = sub.add_parser("stock-profile", help="Structured per-ticker profile from a stored ranking snapshot (P2.3)")
    prof.add_argument("--ticker", type=str, required=True, help="Ticker symbol")
    prof.add_argument("--date", type=str, default=None, help="Ranking date as YYYY-MM-DD (default: latest)")
    prof.add_argument("--format", type=str, choices=["text", "json"], default="text", help="Output format (default: text)")
    serve = sub.add_parser("serve-api",
                           help="Serve the per-ticker fundamentals HTTP API (FastAPI + uvicorn)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--reload", action="store_true",
                       help="uvicorn autoreload (dev only)")

    validate = sub.add_parser("validate", help="Validate securities identity and ranking output")
    validate.add_argument("--date", type=str, default=None, help="Validation date as YYYY-MM-DD (default: latest)")
    pipeline = sub.add_parser("pipeline", help="Run validate->ingest->normalize->metrics->rank->validate->export")
    pipeline.add_argument("--skip-ingest", action="store_true", default=False, help="Skip SEC ingest and use existing DB/cache")
    pipeline.add_argument("--skip-prices", action="store_true", default=False, help="Skip the market-data (P3.1) stage")
    pipeline.add_argument("--skip-valuation", action="store_true", default=False, help="Skip the valuation stage; store explicit FALSE markers (P3.2)")

    ingest_bulk = sub.add_parser("ingest-bulk", help="Download and extract a bulk SEC financial statements ZIP")
    ingest_bulk.add_argument("--year", type=int, required=True)
    ingest_bulk.add_argument("--quarter", type=int, required=True)

    historical = sub.add_parser("historical", help="Reconstruct historical composite scores (P1.1)")
    historical.add_argument("--date", type=str, default=None, help="Analysis date as YYYY-MM-DD (default: today)")
    historical.add_argument(
        "--with-momentum",
        action="store_true",
        default=False,
        help="Also run the rank flow (momentum + quadrant) and store ranking_results (P1.2)",
    )
    historical.add_argument("--skip-valuation", action="store_true", default=False,
                            help="Skip the valuation stage; store explicit FALSE markers (P3.2)")
    historical.add_argument(
        "--score-type", choices=["comparability", "pit_strict"],
        default="comparability",
        help="P5-T6 R41: comparability = frozen-reference series (default); "
             "pit_strict = membership@T universe + as-of cross-sectional "
             "reference (R39/R40)")

    prices = sub.add_parser("prices", help="Fetch market prices + reconstruct canonical closes (P3.1)")
    prices.add_argument("--start", type=str, default=None, help="Window start YYYY-MM-DD")
    prices.add_argument("--end", type=str, default=None, help="Window end YYYY-MM-DD (default: today)")
    prices.add_argument("--ticker", type=str, nargs="+", default=None, help="Restrict to symbols")
    prices.add_argument("--max-tickers", type=int, default=None, help="Cap the fetch universe")
    prices.add_argument("--revalidate", action="store_true", default=False,
                        help="Recompute factor sets/policy resolution for the window (idempotent)")

    sub.add_parser("classification-import",
                   help="Import flight yfinance classification snapshot (P3.6)")
    cl_audit = sub.add_parser("classification-audit",
                              help="Per-SIC audit/remediation queue (P3.6)")
    cl_audit.add_argument("--apply", action="store_true", default=False,
                          help="Write MECHANICAL_MAP entries to sic_sectors.yaml")
    cl_rec = sub.add_parser("classification-reconcile",
                            help="Production-eligible reconciliation import (P3.7)")
    cl_rec.add_argument("--delay", type=float, default=0.25,
                        help="Seconds between yf.info fetches")
    cl_rec.add_argument("--limit", type=int, default=None,
                        help="Cap tickers (smoke test)")
    sub.add_parser("classification-sync",
                   help="Daily canonical company_metadata sync (P3.7 light)")
    sub.add_parser("reclassify",
                   help="Refresh companies labels to current classify() (P3.6)")
    daily = sub.add_parser(
        "daily", help="Orchestrated daily run: ingest→normalize→prices→"
                      "classification-sync→reclassify→metrics→rank→export "
                      "(staleness = warning)")
    daily.add_argument("--date", type=str, default=None,
                       help="Analysis date YYYY-MM-DD (default: today)")
    daily.add_argument("--skip-ingest", action="store_true", default=False,
                       help="Skip SEC ingest + normalize (use existing facts)")
    daily.add_argument("--skip-prices", action="store_true", default=False,
                       help="Skip the prices refresh step")
    daily.add_argument("--skip-classification", action="store_true",
                       default=False,
                       help="Skip classification-sync and reclassify")
    gate = sub.add_parser("valuation-gate",
                          help="Measure-only OD4 activation telemetry (P3.6)")
    gate.add_argument("--date", type=str, default=None,
                      help="Snapshot date YYYY-MM-DD (default: latest)")
    sa = sub.add_parser(
        "statarb", help="P4.0 stat-arb/CSER research module "
                        "(build-universe|build-residuals|build-features|"
                        "build-labels|backtest|report|p41)")
    sa.add_argument("step", choices=[
        "build-universe", "build-residuals", "build-features",
        "build-labels", "backtest", "report", "p41"])
    sa.add_argument("--horizon", type=int, default=None,
                    help="Label horizon 5|20 (backtest; default: both)")
    sa.add_argument("--model", choices=["lgbm", "ridge"], default="lgbm")
    sa.add_argument("--refresh", action="store_true", default=False,
                    help="Re-pull the flight price panel before building")
    sa.add_argument("--steps", type=str, default=None,
                    help="p41: comma-separated subset of pipeline steps")

    rd = sub.add_parser("run-diff",
                        help="P5-T4b R27: compare two runs of the same analysis_date")
    rd.add_argument("run_a")
    rd.add_argument("run_b")

    return parser


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 1

    handlers = {
        "validate-config": _cmd_validate_config,
        "universe": _cmd_universe,
        "ingest": _cmd_ingest,
        "ingest-bulk": _cmd_ingest_bulk,
        "normalize": _cmd_normalize,
        "metrics": _cmd_metrics,
        "rank": _cmd_rank,
        "export": _cmd_export,
        "screen": _cmd_screen,
        "stock-profile": _cmd_stock_profile,
        "serve-api": _cmd_serve_api,
        "validate": _cmd_validate,
        "pipeline": _cmd_pipeline,
        "historical": _cmd_historical,
        "prices": _cmd_prices,
        "classification-import": _cmd_classification_import,
        "classification-audit": _cmd_classification_audit,
        "classification-reconcile": _cmd_classification_reconcile,
        "classification-sync": _cmd_classification_sync,
        "reclassify": _cmd_reclassify,
        "daily": _cmd_daily,
        "valuation-gate": _cmd_valuation_gate,
        "statarb": _cmd_statarb,
        "run-diff": _cmd_run_diff,
    }
    try:
        return handlers[args.command](args)
    except Exception as exc:
        logger.exception("CLI command failed")
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
