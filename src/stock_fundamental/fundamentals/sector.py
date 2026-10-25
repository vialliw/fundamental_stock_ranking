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


def _entry_name_effective(value: Any) -> tuple[str | None, Any]:
    """Normalize a mapping entry: scalar name (effective -inf) or
    {name, effective_from} dict (P3.6 effective-dated entries)."""
    if isinstance(value, dict):
        return value.get("name"), value.get("effective_from")
    return value, None


class SectorClassifier:
    def __init__(self, path: Path | None = None) -> None:
        self._cfg = _load_config(path)
        self._ranges = self._cfg.get("ranges", [])
        self._sector_overrides = self._cfg.get("sector_overrides", {})
        self._industries = self._cfg.get("industries", {})
        self._peer_groups = self._cfg.get("peer_groups", {})
        self._descriptions = _load_sic_descriptions()

    @staticmethod
    def _visible(value: Any, as_of: Any) -> bool:
        """An entry is visible at as_of when effective_from <= as_of;
        legacy scalar entries (effective_from=None) are always visible.
        as_of=None means 'latest' — all entries visible."""
        if as_of is None:
            return True
        _, eff = _entry_name_effective(value)
        if eff is None:
            return True
        return str(eff) <= str(as_of)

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

    def lookup_peer_group(self, sic: str | None, as_of: Any = None) -> str | None:
        if not sic:
            return None
        s = str(sic).strip().zfill(4)
        value = self._peer_groups.get(s)
        if not self._visible(value, as_of):
            return None
        return _normalize_description(_entry_name_effective(value)[0])

    def lookup_industry(self, sic: str | None, as_of: Any = None) -> str | None:
        if not sic:
            return None
        s = str(sic).strip().zfill(4)
        value = self._industries.get(s)
        if not self._visible(value, as_of):
            return None
        return _normalize_description(_entry_name_effective(value)[0])

    def classify(self, sic: str | None, as_of: Any = None) -> tuple[str, str, str]:
        """Return (investment_sector, investment_industry, peer_group) for a 4-digit SIC code.

        ``as_of`` (a date or YYYY-MM-DD string) resolves effective-dated
        entries: an entry whose ``effective_from`` is after ``as_of`` is
        invisible, so queries at older dates reproduce the prior
        classification. ``as_of=None`` means latest — all entries apply.
        """
        if not sic:
            return "Unknown", "Unknown", "Unknown"
        s = str(sic).strip().zfill(4)
        try:
            code = int(s)
        except ValueError:
            return "Unknown", "Unknown", "Unknown"

        # Explicit sector override takes precedence over ranges
        sector_v = self._sector_overrides.get(s)
        sector = _entry_name_effective(sector_v)[0] if self._visible(sector_v, as_of) else None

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
        industry = self.lookup_industry(s, as_of) or "Unknown"
        peer_group = self.lookup_peer_group(s, as_of) or "Unknown"

        return sector, industry, peer_group
