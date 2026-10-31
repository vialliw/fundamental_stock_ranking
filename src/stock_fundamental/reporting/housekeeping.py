"""Dated-output retention — keep only the latest set.

When ``storage.prune_dated_outputs`` is enabled, each output-writing
command prunes dated artifacts whose embedded date is *strictly older*
than the date it just wrote. Under the normal daily cadence that means
``output/`` retains only the newest set; files dated the same or newer
are never touched, so a deliberate ``export --date <older>`` can never
destroy newer artifacts.

Pruning is filename-based and per pattern family — only the known dated
output shapes below are candidates; undated files (``ranking_latest.csv``,
``fundamentals_latest.parquet``, ``classification_audit.csv``, ...) are
never removed. Local-only: R2 output sync is upload-only, so previously
pushed copies are not deleted remotely.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# (pattern, strptime format) — group 1 captures the embedded date.
_DATED_FILE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^ranking_(\d{4}-\d{2}-\d{2})\.(?:csv|parquet|json)$"), "%Y-%m-%d"),
    (re.compile(r"^llm_pack_(\d{4}-\d{2}-\d{2})_.+\.json$"), "%Y-%m-%d"),
    (re.compile(r"^screen_.+_(\d{4}-\d{2}-\d{2})\.csv$"), "%Y-%m-%d"),
    (re.compile(r"^stock_profile_.+_(\d{4}-\d{2}-\d{2})\.(?:txt|json)$"), "%Y-%m-%d"),
    (re.compile(r"^valuation_gate_(\d{8})\.(?:md|json)$"), "%Y%m%d"),
    (re.compile(r"^daily_run_.+-(\d{8}T\d{6})\.json$"), "%Y%m%dT%H%M%S"),
)


def _embedded_date(name: str) -> date | None:
    for pattern, fmt in _DATED_FILE_PATTERNS:
        m = pattern.match(name)
        if m:
            return datetime.strptime(m.group(1), fmt).date()
    return None


def prune_dated_outputs(output_dir: Path, reference: date) -> int:
    """Delete known dated output files older than ``reference``.

    Scans ``output_dir`` recursively (covers ``screen_results/``) and
    removes files matching a dated pattern whose embedded date is
    strictly before ``reference``. Returns the number of files removed.
    """
    if not output_dir.is_dir():
        return 0
    removed = 0
    for path in output_dir.rglob("*"):
        if not path.is_file():
            continue
        embedded = _embedded_date(path.name)
        if embedded is not None and embedded < reference:
            try:
                path.unlink()
                removed += 1
                logger.info("prune: removed %s", path)
            except OSError as exc:
                logger.warning("prune: could not remove %s (%s)", path, exc)
    return removed
