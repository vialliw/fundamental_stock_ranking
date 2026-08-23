from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..config.models import CloudStorageConfig

logger = logging.getLogger(__name__)


def _run(cmd: list[str]) -> None:
    logger.debug("Running sync command: %s", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"sync command failed ({result.returncode}): {result.stderr or result.stdout}")


def _has_rclone() -> bool:
    return shutil.which("rclone") is not None


def _env_credentials() -> dict[str, str | None]:
    return {
        "rclone": None,
        "aws": None,
        "s3": None,
    }


def _remote_url(cfg: CloudStorageConfig, endpoint: str) -> str:
    if cfg.provider == "r2":
        return f"r2:{cfg.bucket}/{cfg.remote_path}/{endpoint}"
    return f"s3:{cfg.bucket}/{cfg.remote_path}/{endpoint}"


def _rclone_pull(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    remote = _remote_url(cfg, endpoint)
    _run(["rclone", "sync", remote, str(local_dir)])


def _rclone_push(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    remote = _remote_url(cfg, endpoint)
    _run(["rclone", "sync", str(local_dir), remote])


def _aws_pull(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    _run([
        "aws", "s3", "sync",
        f"s3://{cfg.bucket}/{cfg.remote_path}/{endpoint}",
        str(local_dir),
        "--endpoint-url", cfg.endpoint,
    ])


def _aws_push(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    _run([
        "aws", "s3", "sync",
        str(local_dir),
        f"s3://{cfg.bucket}/{cfg.remote_path}/{endpoint}",
        "--endpoint-url", cfg.endpoint,
    ])


def pull_endpoint(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    if not cfg.enabled:
        return
    if not cfg.bucket or not cfg.endpoint:
        raise ValueError("cloud sync enabled but bucket or endpoint not configured")
    if _has_rclone():
        _rclone_pull(cfg, endpoint, local_dir)
    else:
        _aws_pull(cfg, endpoint, local_dir)


def push_endpoint(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    if not cfg.enabled:
        return
    if not cfg.bucket or not cfg.endpoint:
        raise ValueError("cloud sync enabled but bucket or endpoint not configured")
    if _has_rclone():
        _rclone_push(cfg, endpoint, local_dir)
    else:
        _aws_push(cfg, endpoint, local_dir)


def sync_facts(store_dir: Path, cfg: CloudStorageConfig, endpoint: str, direction: str) -> None:
    local_dir = store_dir / endpoint
    local_dir.mkdir(parents=True, exist_ok=True)
    if direction == "pull":
        pull_endpoint(cfg, endpoint, local_dir)
    else:
        push_endpoint(cfg, endpoint, local_dir)
