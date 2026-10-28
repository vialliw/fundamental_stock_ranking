from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from .models import (
    AppConfig,
    RankingFullConfig,
    ScreensConfig,
    UniverseConfig,
    XBRLMapping,
)

DEFAULT_CONFIG_DIR = Path(__file__).parent.parent.parent.parent / "config"


def _load_yaml(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a YAML mapping")
    return data


def load_app_config(path: Path | None = None) -> AppConfig:
    if path is None:
        path = Path(os.environ.get("STOCK_FUNDAMENTAL_CONFIG", DEFAULT_CONFIG_DIR / "config.yaml"))
    data = _load_yaml(path)
    app = AppConfig.model_validate(data)
    # the database path must resolve against the repo root, not the
    # caller's cwd — a relative path opened from another directory
    # silently creates a fresh empty DB (observed: `prices` run from
    # src/ produced a stray src/data/fundamentals.duckdb with 0 rows)
    dbp = Path(app.storage.database)
    if not dbp.is_absolute():
        object.__setattr__(app.storage, "database", DEFAULT_CONFIG_DIR.parent / dbp)
    if app.valuation is not None:
        # the issuer map must exist, parse, and pass integrity checks at
        # config load (R4); relative paths resolve against the repo root
        from ..valuation.governance import parse_issuer_classes_yaml

        p = Path(app.valuation.issuer_classes_path)
        if not p.is_absolute():
            p = DEFAULT_CONFIG_DIR.parent / p
        parse_issuer_classes_yaml(p)
    return app


def load_universe_config(path: Path | None = None) -> UniverseConfig:
    path = path or (DEFAULT_CONFIG_DIR / "universe.yaml")
    data = _load_yaml(path)
    return UniverseConfig.model_validate(data.get("universe", data))


def load_ranking_config(path: Path | None = None) -> RankingFullConfig:
    path = path or (DEFAULT_CONFIG_DIR / "ranking.yaml")
    data = _load_yaml(path)
    return RankingFullConfig.model_validate(data.get("ranking", data))


def load_xbrl_mapping(path: Path | None = None) -> XBRLMapping:
    path = path or (DEFAULT_CONFIG_DIR / "xbrl_mapping.yaml")
    data = _load_yaml(path)
    return XBRLMapping.model_validate(data)


def load_screens_config(path: Path | None = None) -> ScreensConfig:
    path = path or (DEFAULT_CONFIG_DIR / "screens.yaml")
    data = _load_yaml(path)
    return ScreensConfig.model_validate(data)
