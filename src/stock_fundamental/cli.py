from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config.loader import (
    load_app_config,
    load_ranking_config,
    load_universe_config,
    load_xbrl_mapping,
)
from .logging_config import setup_logging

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
    logger.warning("ingest command not yet implemented")
    print("ingest: not implemented yet")
    return 0


def _cmd_normalize(args: argparse.Namespace) -> int:
    logger.warning("normalize command not yet implemented")
    print("normalize: not implemented yet")
    return 0


def _cmd_metrics(args: argparse.Namespace) -> int:
    logger.warning("metrics command not yet implemented")
    print("metrics: not implemented yet")
    return 0


def _cmd_rank(args: argparse.Namespace) -> int:
    logger.warning("rank command not yet implemented")
    print("rank: not implemented yet")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    logger.warning("export command not yet implemented")
    print("export: not implemented yet")
    return 0


def _cmd_pipeline(args: argparse.Namespace) -> int:
    logger.warning("pipeline command not yet implemented")
    print("pipeline: not implemented yet")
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

    sub.add_parser("export", help="Export latest ranking")
    sub.add_parser("pipeline", help="Run validate->ingest->normalize->metrics->rank->export")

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
        "normalize": _cmd_normalize,
        "metrics": _cmd_metrics,
        "rank": _cmd_rank,
        "export": _cmd_export,
        "pipeline": _cmd_pipeline,
    }
    try:
        return handlers[args.command](args)
    except Exception as exc:
        logger.exception("CLI command failed")
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
