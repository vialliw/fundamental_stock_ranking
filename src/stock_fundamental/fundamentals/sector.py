from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

DEFAULT_SIC_PATH = Path(__file__).parent.parent.parent.parent / "config" / "sic_sectors.yaml"


import re


def _load_config(path: Path | None = None) -> dict[str, Any]:
    config_path = path or DEFAULT_SIC_PATH
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _normalize_description(name: str | None) -> str | None:
    if not name:
        return None
    return re.sub(r"\s+", " ", name).strip()


class SectorClassifier:
    def __init__(self, path: Path | None = None) -> None:
        self._cfg = _load_config(path)
        self._ranges = self._cfg.get("ranges", [])
        self._industries = self._cfg.get("industries", {})
        self._peer_groups = self._cfg.get("peer_groups", {})

    def lookup_peer_group(self, sic: str | None) -> str | None:
        if not sic:
            return None
        s = str(sic).strip().zfill(4)
        return _normalize_description(self._peer_groups.get(s))

    def lookup_industry(self, sic: str | None) -> str | None:
        if not sic:
            return None
        s = str(sic).strip().zfill(4)
        return _normalize_description(self._industries.get(s))

    def classify(self, sic: str | None) -> tuple[str, str]:
        """Return (sector, industry) for a 4-digit SIC code."""
        if not sic:
            return "Unknown", "Unknown"
        s = str(sic).strip().zfill(4)
        try:
            code = int(s)
        except ValueError:
            return "Unknown", f"SIC {sic}"

        # Industry description
        industry = self._industries.get(s)
        if not industry:
            industry = f"SIC {s}"

        # Sector from ranges
        for rng in self._ranges:
            start = int(str(rng.get("start", "0000")).zfill(4))
            end = int(str(rng.get("end", "0000")).zfill(4))
            if start <= code <= end:
                return rng.get("sector", "Unknown"), industry

        return "Unknown", industry
