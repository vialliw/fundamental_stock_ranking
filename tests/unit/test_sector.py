from pathlib import Path
import tempfile

from stock_fundamental.fundamentals.sector import SectorClassifier, _normalize_description


def test_normalize_description():
    assert _normalize_description("  FIRE,   MARINE  ") == "FIRE, MARINE"
    assert _normalize_description(None) is None
    assert _normalize_description("") is None


def test_lookup_industry_yaml_override():
    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "sic.yaml"
        cfg_path.write_text("industries:\n  '3571': Electronic Computers\nranges: []\n")
        classifier = SectorClassifier(cfg_path)
        assert classifier.lookup_industry("3571") == "Electronic Computers"


def test_lookup_industry_missing():
    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "sic.yaml"
        cfg_path.write_text("industries: {}\nranges: []\n")
        classifier = SectorClassifier(cfg_path)
        assert classifier.lookup_industry("9999") is None


def test_classify_uses_sic_description():
    """classify falls back to the bundled SIC description dictionary."""
    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "sic.yaml"
        cfg_path.write_text("industries: {}\nranges: []\n")
        classifier = SectorClassifier(cfg_path)
        sector, industry = classifier.classify("6331")
        assert "FIRE, MARINE & CASUALTY INSURANCE" in industry


def test_lookup_peer_group():
    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "sic.yaml"
        cfg_path.write_text(
            "industries: {}\n"
            "peer_groups:\n  '7372': Application Software\n"
            "ranges: []\n"
        )
        classifier = SectorClassifier(cfg_path)
        assert classifier.lookup_peer_group("7372") == "Application Software"


def test_lookup_peer_group_missing():
    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "sic.yaml"
        cfg_path.write_text("industries: {}\npeer_groups: {}\nranges: []\n")
        classifier = SectorClassifier(cfg_path)
        assert classifier.lookup_peer_group("9999") is None


def test_lookup_description():
    classifier = SectorClassifier()
    assert "ELECTRONIC COMPUTERS" in (classifier.lookup_description("3571") or "")


def test_lookup_description_with_leading_zeros():
    classifier = SectorClassifier()
    assert "AGRICULTURAL SERVICES" in (classifier.lookup_description("0700") or "")
