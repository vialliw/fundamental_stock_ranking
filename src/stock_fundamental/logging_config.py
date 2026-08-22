import logging
import sys
from typing import Any


class StructuredFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        extras = " ".join(f"{k}={v!r}" for k, v in record.__dict__.items() if k in {"ticker", "cik", "stage", "error"})
        base = f"{record.asctime} {record.levelname} {record.getMessage()}" if hasattr(record, "asctime") else f"{record.levelname} {record.getMessage()}"
        if extras:
            return f"{base} [{extras}]"
        return base


def setup_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stderr)
    fmt = "%(asctime)s %(levelname)s %(message)s"
    if handler.stream.isatty():
        fmt = "%(asctime)s %(levelname)s %(message)s"
    handler.setFormatter(logging.Formatter(fmt))
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers = [handler]
