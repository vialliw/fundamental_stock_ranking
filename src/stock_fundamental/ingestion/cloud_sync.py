from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from ..config.models import CloudStorageConfig

logger = logging.getLogger(__name__)


def _run(cmd: list[str], check: bool = True) -> str:
    logger.debug("Running sync command: %s", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise RuntimeError(f"sync command failed ({result.returncode}): {result.stderr or result.stdout}")
    return result.stdout


def _has_rclone() -> bool:
    return shutil.which("rclone") is not None


def _remote_dir_url(cfg: CloudStorageConfig, endpoint: str) -> str:
    if cfg.provider == "r2":
        return f"r2:{cfg.bucket}/{cfg.remote_path}/{endpoint}"
    return f"s3:{cfg.bucket}/{cfg.remote_path}/{endpoint}"


def _remote_file_url(cfg: CloudStorageConfig, filename: str) -> str:
    if cfg.provider == "r2":
        return f"r2:{cfg.bucket}/{cfg.remote_path}/{filename}"
    return f"s3://{cfg.bucket}/{cfg.remote_path}/{filename}"


def _rclone_file_exists(cfg: CloudStorageConfig, filename: str) -> bool:
    """Check if a single file exists on the remote by listing the parent directory."""
    parent = _remote_dir_url(cfg, "")
    try:
        listing = _run(["rclone", "ls", "--s3-no-check-bucket", parent])
    except RuntimeError:
        return False
    return any(filename in line for line in listing.splitlines())


def _aws_file_exists(cfg: CloudStorageConfig, filename: str) -> bool:
    parent = _remote_file_url(cfg, filename).rsplit("/", 1)[0]
    try:
        listing = _run(["aws", "s3", "ls", parent, "--endpoint-url", cfg.endpoint])
    except RuntimeError:
        return False
    return any(line.rstrip().endswith(filename) for line in listing.splitlines())


def _file_exists(cfg: CloudStorageConfig, filename: str) -> bool:
    if _has_rclone():
        return _rclone_file_exists(cfg, filename)
    return _aws_file_exists(cfg, filename)


def _rclone_pull_dir(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    remote = _remote_dir_url(cfg, endpoint)
    _run(["rclone", "sync", "--s3-no-check-bucket", remote, str(local_dir)])


def _rclone_push_dir(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    remote = _remote_dir_url(cfg, endpoint)
    _run(["rclone", "sync", "--s3-no-check-bucket", str(local_dir), remote])


def _rclone_pull_file(cfg: CloudStorageConfig, filename: str, local_path: Path) -> None:
    remote = _remote_file_url(cfg, filename)
    _run(["rclone", "copyto", "--s3-no-check-bucket", remote, str(local_path)])


def _rclone_push_file(cfg: CloudStorageConfig, local_path: Path, filename: str) -> None:
    remote = _remote_file_url(cfg, filename)
    _run(["rclone", "copyto", "--s3-no-check-bucket", str(local_path), remote])


def _aws_pull_dir(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    _run([
        "aws", "s3", "sync",
        f"s3://{cfg.bucket}/{cfg.remote_path}/{endpoint}",
        str(local_dir),
        "--endpoint-url", cfg.endpoint,
    ])


def _aws_push_dir(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    _run([
        "aws", "s3", "sync",
        str(local_dir),
        f"s3://{cfg.bucket}/{cfg.remote_path}/{endpoint}",
        "--endpoint-url", cfg.endpoint,
    ])


def _aws_pull_file(cfg: CloudStorageConfig, filename: str, local_path: Path) -> None:
    _run([
        "aws", "s3", "cp",
        _remote_file_url(cfg, filename),
        str(local_path),
        "--endpoint-url", cfg.endpoint,
    ])


def _aws_push_file(cfg: CloudStorageConfig, local_path: Path, filename: str) -> None:
    _run([
        "aws", "s3", "cp",
        str(local_path),
        _remote_file_url(cfg, filename),
        "--endpoint-url", cfg.endpoint,
    ])


def _pull_dir(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    if not cfg.enabled:
        return
    if not cfg.bucket or not cfg.endpoint:
        raise ValueError("cloud sync enabled but bucket or endpoint not configured")
    local_dir.mkdir(parents=True, exist_ok=True)
    if _has_rclone():
        _rclone_pull_dir(cfg, endpoint, local_dir)
    else:
        _aws_pull_dir(cfg, endpoint, local_dir)


def _push_dir(cfg: CloudStorageConfig, endpoint: str, local_dir: Path) -> None:
    if not cfg.enabled:
        return
    if not cfg.bucket or not cfg.endpoint:
        raise ValueError("cloud sync enabled but bucket or endpoint not configured")
    if _has_rclone():
        _rclone_push_dir(cfg, endpoint, local_dir)
    else:
        _aws_push_dir(cfg, endpoint, local_dir)


def _pull_file(cfg: CloudStorageConfig, filename: str, local_path: Path) -> None:
    if not cfg.enabled:
        return
    if not cfg.bucket or not cfg.endpoint:
        raise ValueError("cloud sync enabled but bucket or endpoint not configured")
    local_path.parent.mkdir(parents=True, exist_ok=True)
    if _has_rclone():
        _rclone_pull_file(cfg, filename, local_path)
    else:
        _aws_pull_file(cfg, filename, local_path)


def _push_file(cfg: CloudStorageConfig, local_path: Path, filename: str) -> None:
    if not cfg.enabled:
        return
    if not cfg.bucket or not cfg.endpoint:
        raise ValueError("cloud sync enabled but bucket or endpoint not configured")
    if _has_rclone():
        _rclone_push_file(cfg, local_path, filename)
    else:
        _aws_push_file(cfg, local_path, filename)


def sync_facts(store_dir: Path, cfg: CloudStorageConfig, endpoint: str, direction: str) -> None:
    """Pull or push a raw endpoint directory (companyfacts, submissions, mappings)."""
    local_dir = store_dir / endpoint
    if direction == "pull":
        _pull_dir(cfg, endpoint, local_dir)
    else:
        _push_dir(cfg, endpoint, local_dir)


def pull_database(database_path: Path, cfg: CloudStorageConfig) -> None:
    """Download fundamentals.duckdb from R2 if it exists."""
    if not cfg.enabled or not cfg.sync_database:
        return
    if _file_exists(cfg, "fundamentals.duckdb"):
        logger.info("Pulling fundamentals.duckdb from R2")
        _pull_file(cfg, "fundamentals.duckdb", database_path)
    else:
        logger.info("No fundamentals.duckdb found in R2; a new one will be created")


def push_database(database_path: Path, cfg: CloudStorageConfig) -> None:
    """Upload fundamentals.duckdb to R2."""
    if not cfg.enabled or not cfg.sync_database:
        return
    if not database_path.exists():
        logger.warning("Local fundamentals.duckdb not found; skipping push")
        return
    logger.info("Pushing fundamentals.duckdb to R2")
    _push_file(cfg, database_path, "fundamentals.duckdb")


def pull_mappings(raw_dir: Path, cfg: CloudStorageConfig) -> None:
    """Pull the raw/mappings directory from R2."""
    if not cfg.enabled:
        return
    sync_facts(raw_dir, cfg, "mappings", "pull")


def push_mappings(raw_dir: Path, cfg: CloudStorageConfig) -> None:
    """Push the raw/mappings directory to R2."""
    if not cfg.enabled:
        return
    sync_facts(raw_dir, cfg, "mappings", "push")


def push_output(output_dir: Path, cfg: CloudStorageConfig) -> None:
    """Push the output directory to R2."""
    if not cfg.enabled or not cfg.sync_output:
        return
    if not output_dir.exists():
        return
    _push_dir(cfg, "output", output_dir)
