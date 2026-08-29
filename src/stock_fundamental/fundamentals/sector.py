from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

DEFAULT_SIC_PATH = Path(__file__).parent.parent.parent.parent / "config" / "sic_sectors.yaml"
DEFAULT_SIC_DESCRIPTIONS_PATH = (
    Path(__file__).parent.parent.parent.parent / "config" / "sic_descriptions.csv"
)


import re


def _load_config(path: Path | None = None) -> dict[str, Any]:
    config_path = path or DEFAULT_SIC_PATH
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _normalize_description(name: str | None) -> str | None:
    if not name:
        return None
    return re.sub(r"\s+", " ", name).strip()


def _load_sic_descriptions(path: Path | None = None) -> dict[str, str]:
    desc_path = path or DEFAULT_SIC_DESCRIPTIONS_PATH
    if not desc_path.exists():
        return {}
    descriptions: dict[str, str] = {}
    with open(desc_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            code = row.get("SIC4_cd", "")
            title = row.get("industry_title", "")
            if code and title:
                descriptions[code.lstrip("0") or "0"] = _normalize_description(title)
    return descriptions


class SectorClassifier:
    def __init__(self, path: Path | None = None) -> None:
        self._cfg = _load_config(path)
        self._ranges = self._cfg.get("ranges", [])
        self._sector_overrides = self._cfg.get("sector_overrides", {})
        self._industries = self._cfg.get("industries", {})
        self._peer_groups = self._cfg.get("peer_groups", {})
        self._descriptions = _load_sic_descriptions()

    def _description_key(self, sic: str) -> str:
        s = str(sic).strip()
        try:
            return str(int(s))
        except ValueError:
            return s

    def lookup_description(self, sic: str | None) -> str | None:
        if not sic:
            return None
        return self._descriptions.get(self._description_key(sic))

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

    def classify(self, sic: str | None) -> tuple[str, str, str]:
        """Return (investment_sector, investment_industry, peer_group) for a 4-digit SIC code."""
        if not sic:
            return "Unknown", "Unknown", "Unknown"
        s = str(sic).strip().zfill(4)
        try:
            code = int(s)
        except ValueError:
            return "Unknown", "Unknown", "Unknown"

        # Explicit sector override takes precedence over ranges
        sector = self._sector_overrides.get(s)

        # Sector from ranges
        if not sector:
            for rng in self._ranges:
                start = int(str(rng.get("start", "0000")).zfill(4))
                end = int(str(rng.get("end", "0000")).zfill(4))
                if start <= code <= end:
                    sector = rng.get("sector", "Unknown")
                    break

        if not sector:
            sector = "Unknown"

        # Investment industry and peer group come from the documented taxonomy only.
        # They never fall back to raw SIC descriptions.
        industry = _normalize_description(self._industries.get(s)) or "Unknown"
        peer_group = _normalize_description(self._peer_groups.get(s)) or "Unknown"

        return sector, industry, peer_group
