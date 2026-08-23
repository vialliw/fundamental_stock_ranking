from stock_fundamental.config.loader import (
    load_app_config,
    load_ranking_config,
    load_universe_config,
    load_xbrl_mapping,
)


def test_load_app_config():
    cfg = load_app_config()
    assert cfg.sec.user_agent
    assert cfg.storage.database
    assert 0.0 < cfg.ranking.winsorize_percentiles.lower < cfg.ranking.winsorize_percentiles.upper < 1.0
    assert cfg.storage.companyfacts_mode in ("temporary", "keep", "r2")
    assert cfg.storage.submissions_mode in ("temporary", "keep", "r2")


def test_load_universe_config():
    cfg = load_universe_config()
    assert cfg.tickers
    assert all(t == t.upper() for t in cfg.tickers)


def test_universe_effective_tickers():
    from stock_fundamental.config.models import UniverseConfig

    cfg = UniverseConfig(name="test", tickers=["A", "B", "C"], exclude=["b", ""])
    assert cfg.effective_tickers == ["A", "C"]


def test_load_ranking_config():
    cfg = load_ranking_config()
    assert cfg.groups
    assert round(sum(g.weight for g in cfg.groups.values()), 4) == 1.0


def test_load_xbrl_mapping():
    cfg = load_xbrl_mapping()
    assert "revenue" in cfg.metrics
    assert len(cfg.metrics["revenue"].concepts) > 0
