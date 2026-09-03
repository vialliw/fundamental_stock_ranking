import json

import pandas as pd

from stock_fundamental.config.loader import load_ranking_config
from stock_fundamental.ranking.flags import _compute_risk_score, add_flag_columns


def _cfg():
    return load_ranking_config()


def test_red_flag_details_structure():
    """red_flag_details is a list of dicts with code/severity/metric/value/threshold."""
    df = pd.DataFrame(
        {
            "ticker": ["A"],
            "fcf": [-1.2e6],
            "data_quality_score": [80.0],
        }
    )
    out = add_flag_columns(df, _cfg())
    details = json.loads(out.iloc[0]["red_flag_details"])
    assert isinstance(details, list)
    assert len(details) == 1
    entry = details[0]
    assert set(entry.keys()) == {"code", "severity", "metric", "value", "threshold"}
    assert entry["code"] == "NEGATIVE_FCF"
    assert entry["severity"] == "HIGH"
    assert entry["metric"] == "fcf"
    assert entry["threshold"] == 0.0


def test_risk_score_severity_weighted():
    """risk_score is the sum of severity weights for unique flag codes."""
    cfg = _cfg()
    rows = [
        # 1 CRITICAL flag (NEGATIVE_EQUITY) -> risk_score = 8
        {"ticker": "CRIT", "equity": [-5e6], "data_quality_score": [80.0]},
        # 2 HIGH flags (NEGATIVE_FCF + HIGH_LEVERAGE) -> risk_score = 4+4 = 8
        {
            "ticker": "TWO_HIGH",
            "fcf": [-1e6],
            "debt_to_equity": [3.0],
            "data_quality_score": [80.0],
        },
        # 1 MEDIUM flag (DILUTION) -> risk_score = 2
        {"ticker": "MED", "share_dilution": [0.10], "data_quality_score": [80.0]},
        # 1 LOW flag (LOW_DATA_CONFIDENCE) -> risk_score = 1
        {"ticker": "LOW", "data_quality_score": [20.0]},
        # No flags -> risk_score = 0
        {"ticker": "NONE", "data_quality_score": [80.0]},
    ]
    frames = [pd.DataFrame(r) for r in rows]
    df = pd.concat(frames, ignore_index=True)
    out = add_flag_columns(df, cfg)
    by_ticker = out.set_index("ticker")["risk_score"]
    assert int(by_ticker["CRIT"]) == 8
    assert int(by_ticker["TWO_HIGH"]) == 8
    assert int(by_ticker["MED"]) == 2
    assert int(by_ticker["LOW"]) == 1
    assert int(by_ticker["NONE"]) == 0


def test_risk_score_dedup():
    """risk_score deduplicates by flag code before summing severity weights.

    The current detection logic produces at most one entry per code per row,
    so duplicates cannot arise naturally. This test verifies the dedup logic
    directly by constructing a synthetic details list with a repeated code.
    """
    cfg = _cfg()
    # Synthetic details with NEGATIVE_FCF appearing twice.
    details = [
        {"code": "NEGATIVE_FCF", "severity": "HIGH", "metric": "fcf", "value": -1.0, "threshold": 0.0},
        {"code": "NEGATIVE_FCF", "severity": "HIGH", "metric": "fcf", "value": -2.0, "threshold": 0.0},
        {"code": "DILUTION", "severity": "MEDIUM", "metric": "share_dilution", "value": 0.1, "threshold": 0.05},
    ]
    score = _compute_risk_score(details, cfg.flags)
    # NEGATIVE_FCF (HIGH=4) counted once + DILUTION (MEDIUM=2) = 6
    assert score == 6


def test_positive_flags_unchanged():
    """positive_flags and positive_flag_count are still produced and have no severity."""
    df = pd.DataFrame(
        {
            "ticker": ["A"],
            "revenue_growth": [0.30],
            "data_quality_score": [80.0],
        }
    )
    out = add_flag_columns(df, _cfg())
    assert "positive_flags" in out.columns
    assert "positive_flag_count" in out.columns
    assert "HIGH_GROWTH" in out.iloc[0]["positive_flags"]
    assert int(out.iloc[0]["positive_flag_count"]) == 1
    # positive flags are signals of strength, not risk — no severity column.
    assert "positive_flag_details" not in out.columns


def test_red_flags_string_retained():
    """red_flags is still a semicolon-joined string of codes (backward compat)."""
    df = pd.DataFrame(
        {
            "ticker": ["A"],
            "fcf": [-1e6],
            "debt_to_equity": [3.0],
            "data_quality_score": [80.0],
        }
    )
    out = add_flag_columns(df, _cfg())
    red = out.iloc[0]["red_flags"]
    assert isinstance(red, str)
    codes = [c for c in red.split("; ") if c]
    assert "NEGATIVE_FCF" in codes
    assert "HIGH_LEVERAGE" in codes
    assert int(out.iloc[0]["red_flag_count"]) == 2


def test_add_flag_columns_requires_config():
    """add_flag_columns accepts the ranking config and uses it for severity lookup."""
    cfg = _cfg()
    # Override severity to verify it is actually consulted.
    cfg = cfg.model_copy(
        update={
            "flags": cfg.flags.model_copy(
                update={
                    "red_flag_severity": {
                        **cfg.flags.red_flag_severity,
                        "NEGATIVE_FCF": "CRITICAL",
                    }
                }
            )
        }
    )
    df = pd.DataFrame(
        {
            "ticker": ["A"],
            "fcf": [-1e6],
            "data_quality_score": [80.0],
        }
    )
    out = add_flag_columns(df, cfg)
    details = json.loads(out.iloc[0]["red_flag_details"])
    assert details[0]["severity"] == "CRITICAL"
    # CRITICAL weight is 8.
    assert int(out.iloc[0]["risk_score"]) == 8
