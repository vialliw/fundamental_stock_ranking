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


def test_classify_returns_investment_taxonomy():
    """classify returns investment_sector, investment_industry, peer_group."""
    classifier = SectorClassifier()
    sector, industry, peer_group = classifier.classify("7372")
    assert sector == "Technology"
    assert industry == "Software"
    assert peer_group == "Application Software"


def test_classify_required_categories():
    """Coverage for the required example SICs."""
    classifier = SectorClassifier()
    cases = {
        "7372": ("Technology", "Software"),
        "3674": ("Technology", "Semiconductors"),
        "3826": ("Technology", "Laboratory Instruments"),
        "6022": ("Financials", "Banks"),
        "6331": ("Financials", "Insurance"),
        "2834": ("Healthcare", "Pharmaceuticals"),
        "2836": ("Healthcare", "Biotechnology"),
        "5812": ("Consumer Discretionary", "Restaurants"),
        "3533": ("Industrials", "Industrial Machinery"),
        "1311": ("Energy", "Oil & Gas Exploration"),
        "2821": ("Materials", "Chemicals"),
        "4911": ("Utilities", "Electric Utilities"),
        "6500": ("Real Estate", "REITs"),
        "3663": ("Technology", "Communications Equipment"),
    }
    for sic, (expected_sector, expected_industry) in cases.items():
        sector, industry, peer_group = classifier.classify(sic)
        assert sector == expected_sector, f"{sic} sector expected {expected_sector}, got {sector}"
        assert industry == expected_industry, f"{sic} industry expected {expected_industry}, got {industry}"
        assert peer_group != "Unknown", f"{sic} peer_group should be mapped"


def test_classify_unknown_is_explicit():
    """Invalid or unmapped SICs are Unknown, not SIC code strings."""
    classifier = SectorClassifier()
    sector, industry, peer_group = classifier.classify("0000")
    assert sector == "Unknown"
    assert industry == "Unknown"
    assert peer_group == "Unknown"
    assert "SIC 0000" not in (sector, industry, peer_group)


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
