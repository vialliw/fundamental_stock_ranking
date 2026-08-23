import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from stock_fundamental.config.models import CloudStorageConfig
from stock_fundamental.ingestion import cloud_sync


@pytest.fixture
def r2_cfg() -> CloudStorageConfig:
    return CloudStorageConfig(
        enabled=True,
        provider="r2",
        bucket="my-bucket",
        remote_path="test-rank",
        endpoint="https://fake.r2.cloudflarestorage.com",
    )


def test_sync_facts_uses_rclone(monkeypatch, tmp_path: Path, r2_cfg: CloudStorageConfig):
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs: Any) -> SimpleNamespace:
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(cloud_sync, "_has_rclone", lambda: True)

    cloud_sync.sync_facts(tmp_path, r2_cfg, "companyfacts", "pull")
    assert calls
    assert calls[0][0] == "rclone"
    assert "r2:my-bucket/test-rank/companyfacts" in calls[0]
    assert str(tmp_path / "companyfacts") in calls[0]


def test_push_database_uses_rclone(monkeypatch, tmp_path: Path, r2_cfg: CloudStorageConfig):
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs: Any) -> SimpleNamespace:
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(cloud_sync, "_has_rclone", lambda: True)

    db_path = tmp_path / "fundamentals.duckdb"
    db_path.write_text("fake db")
    cloud_sync.push_database(db_path, r2_cfg)
    assert any("r2:my-bucket/test-rank/fundamentals.duckdb" in arg for cmd in calls for arg in cmd)


def test_pull_database_skips_when_remote_missing(monkeypatch, tmp_path: Path, r2_cfg: CloudStorageConfig):
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs: Any) -> SimpleNamespace:
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(cloud_sync, "_has_rclone", lambda: True)

    db_path = tmp_path / "fundamentals.duckdb"
    cloud_sync.pull_database(db_path, r2_cfg)
    # Should have called rclone ls to check existence; not rclone copyto
    assert all("copyto" not in c for c in calls)
