from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class RawStore:
    """Immutable-style local cache for SEC raw responses."""

    def __init__(self, raw_dir: Path) -> None:
        self.raw_dir = Path(raw_dir)
        for sub in ["submissions", "companyfacts", "mappings"]:
            (self.raw_dir / sub).mkdir(parents=True, exist_ok=True)

    def _path(self, endpoint: str, key: str) -> Path:
        return self.raw_dir / endpoint / f"{key}.json"

    def _meta_path(self, endpoint: str, key: str) -> Path:
        return self.raw_dir / endpoint / f"{key}.json.meta"

    def exists(self, endpoint: str, key: str) -> bool:
        return self._path(endpoint, key).exists()

    def write(
        self,
        endpoint: str,
        key: str,
        data: Any,
        url: str,
        http_status: int,
        cik: str | None = None,
        ticker: str | None = None,
    ) -> dict[str, Any]:
        path = self._path(endpoint, key)
        content = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        path.write_bytes(content)

        meta = {
            "source": "sec",
            "url": url,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "http_status": http_status,
            "content_hash": hashlib.sha256(content).hexdigest(),
            "endpoint": endpoint,
            "key": key,
            "cik": cik,
            "ticker": ticker,
        }
        self._meta_path(endpoint, key).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return meta

    def read(self, endpoint: str, key: str) -> Any:
        return json.loads(self._path(endpoint, key).read_text(encoding="utf-8"))

    def read_meta(self, endpoint: str, key: str) -> dict[str, Any]:
        return json.loads(self._meta_path(endpoint, key).read_text(encoding="utf-8"))

    def delete(self, endpoint: str, key: str) -> None:
        path = self._path(endpoint, key)
        if path.exists():
            path.unlink()
        meta = self._meta_path(endpoint, key)
        if meta.exists():
            meta.unlink()

    def list_keys(self, endpoint: str) -> list[str]:
        d = self.raw_dir / endpoint
        if not d.exists():
            return []
        return [p.stem for p in d.iterdir() if p.is_file() and p.suffix == ".json" and not p.name.endswith(".meta")]

    def cleanup_stale(self, endpoint: str, keep_keys: set[str]) -> list[str]:
        """Remove files for endpoint whose key is not in keep_keys. Returns deleted keys."""
        deleted: list[str] = []
        for key in self.list_keys(endpoint):
            if key not in keep_keys:
                self.delete(endpoint, key)
                deleted.append(key)
        return deleted
