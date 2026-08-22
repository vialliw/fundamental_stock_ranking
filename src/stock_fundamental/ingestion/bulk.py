from __future__ import annotations

import logging
import zipfile
from pathlib import Path

from ..config.models import AppConfig
from ..sec.client import SECClient

logger = logging.getLogger(__name__)

BULK_URL = "https://www.sec.gov/files/dera/data/financial-statement-data-sets/{year}q{quarter}.zip"
EXPECTED_FILES = ["sub.tsv", "num.tsv", "tag.tsv", "pre.tsv"]


class BulkSECProvider:
    def __init__(self, app_config: AppConfig, client: SECClient | None = None) -> None:
        self.app = app_config
        self.client = client or SECClient(app_config)

    def _url(self, year: int, quarter: int) -> str:
        return BULK_URL.format(year=year, quarter=quarter)

    def _dest_dir(self, raw_dir: Path) -> Path:
        return Path(raw_dir) / "sec" / "bulk"

    def _zip_path(self, year: int, quarter: int, raw_dir: Path) -> Path:
        return self._dest_dir(raw_dir) / f"{year}q{quarter}.zip"

    def _extract_dir(self, year: int, quarter: int, raw_dir: Path) -> Path:
        return self._dest_dir(raw_dir) / f"{year}q{quarter}"

    def download(self, year: int, quarter: int, raw_dir: Path) -> Path:
        zip_path = self._zip_path(year, quarter, raw_dir)
        if zip_path.exists():
            logger.info("Bulk ZIP already exists: %s", zip_path)
            return zip_path

        zip_path.parent.mkdir(parents=True, exist_ok=True)
        url = self._url(year, quarter)
        logger.info("Downloading bulk SEC data: %s", url)
        self.client.download_file(url, str(zip_path))
        logger.info("Saved to %s", zip_path)
        return zip_path

    def extract(self, year: int, quarter: int, raw_dir: Path) -> Path:
        extract_dir = self._extract_dir(year, quarter, raw_dir)
        zip_path = self._zip_path(year, quarter, raw_dir)

        if extract_dir.exists() and all((extract_dir / f).exists() for f in EXPECTED_FILES):
            logger.info("Bulk files already extracted: %s", extract_dir)
            return extract_dir

        extract_dir.mkdir(parents=True, exist_ok=True)
        logger.info("Extracting %s to %s", zip_path, extract_dir)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_dir)
        return extract_dir

    def validate(self, year: int, quarter: int, raw_dir: Path) -> bool:
        extract_dir = self._extract_dir(year, quarter, raw_dir)
        return all((extract_dir / f).exists() for f in EXPECTED_FILES)

    def ingest(self, year: int, quarter: int, raw_dir: Path) -> Path:
        self.download(year, quarter, raw_dir)
        extract_dir = self.extract(year, quarter, raw_dir)
        if not self.validate(year, quarter, raw_dir):
            raise RuntimeError(f"Bulk extract is missing expected files in {extract_dir}")
        return extract_dir
