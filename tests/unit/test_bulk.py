import zipfile
from pathlib import Path
from unittest.mock import MagicMock

from stock_fundamental.config.loader import load_app_config
from stock_fundamental.ingestion.bulk import BulkSECProvider, EXPECTED_FILES


def _make_fake_zip(dest: Path) -> None:
    with zipfile.ZipFile(dest, "w") as zf:
        for name in EXPECTED_FILES:
            zf.writestr(name, "mock\tdata\n")


def test_ingest_bulk(tmp_path: Path) -> None:
    app = load_app_config()
    client = MagicMock()

    # Pre-create a fake zip; the mock download just copies it to the requested dest
    fake_zip = tmp_path / "fake.zip"
    _make_fake_zip(fake_zip)

    def _download_copy(url: str, dest: str) -> str:
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "wb") as out:
            out.write(fake_zip.read_bytes())
        return dest

    client.download_file.side_effect = _download_copy
    provider = BulkSECProvider(app, client=client)

    extract_dir = provider.ingest(2024, 3, tmp_path)
    assert extract_dir.exists()
    for name in EXPECTED_FILES:
        assert (extract_dir / name).exists()
