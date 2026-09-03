from __future__ import annotations

import pandas as pd

from ..config.models import RankingFullConfig

_GOOD_THRESHOLD = 70.0
_BAD_THRESHOLD = 40.0
_MAX_BULLETS = 5

_POSITIVE_FLAG_TEXT = {
    "HIGH_GROWTH": "High revenue growth",
    "HIGH_PROFITABILITY": "Strong profitability",
    "STRONG_CASH": "Strong cash generation",
    "LOW_DEBT": "Low debt",
    "BUYBACK": "Share buybacks",
    "HIGH_ROIC": "High ROIC",
}

_RED_FLAG_TEXT = {
    "NEGATIVE_FCF": "Negative free cash flow",
    "HIGH_LEVERAGE": "High leverage",
    "DILUTION": "Share dilution",
    "COLLAPSING_REVENUE": "Collapsing revenue",
    "NEGATIVE_EQUITY": "Negative equity",
    "LOW_DATA_CONFIDENCE": "Low data confidence",
}


def _humanize(name: str) -> str:
    return name.replace("_", " ").title()


def _good_lines(row: pd.Series, ranking_cfg: RankingFullConfig) -> list[str]:
    lines: list[str] = []

    for flag in str(row.get("positive_flags", "")).split("; "):
        if flag:
            lines.append(_POSITIVE_FLAG_TEXT.get(flag, _humanize(flag)))

    for group_name in ranking_cfg.groups:
        score = row.get(f"{group_name}_score")
        if pd.notna(score) and float(score) >= _GOOD_THRESHOLD:
            lines.append(f"Strong {_humanize(group_name)} (score {float(score):.1f})")

    if row.get("best_in_peer_group"):
        lines.append("Best in peer group")
    elif row.get("best_in_industry"):
        lines.append("Best in industry")

    bucket = row.get("fundamental_bucket")
    if bucket in {"TOP 1%", "TOP 5%", "TOP 10%"}:
        lines.append(f"{bucket} bucket")

    return lines[:_MAX_BULLETS]


def _bad_lines(row: pd.Series, ranking_cfg: RankingFullConfig) -> list[str]:
    lines: list[str] = []

    for flag in str(row.get("red_flags", "")).split("; "):
        if flag:
            lines.append(_RED_FLAG_TEXT.get(flag, _humanize(flag)))

    for group_name in ranking_cfg.groups:
        score = row.get(f"{group_name}_score")
        if pd.notna(score) and float(score) < _BAD_THRESHOLD:
            lines.append(f"Weak {_humanize(group_name)} (score {float(score):.1f})")
        elif pd.notna(score) and _BAD_THRESHOLD <= float(score) < _GOOD_THRESHOLD:
            lines.append(f"Moderate {_humanize(group_name)} (score {float(score):.1f})")

    dq = row.get("data_quality_score")
    if pd.notna(dq) and float(dq) < 50:
        lines.append(f"Low data quality ({float(dq):.0f})")

    risk = row.get("risk_status")
    if risk in {"CRITICAL", "HIGH_RISK", "CAUTION"}:
        lines.append(f"Risk status: {risk}")
    quality = row.get("quality_status")
    if quality in {"WEAK", "POOR"}:
        lines.append(f"Quality status: {quality}")

    return lines[:_MAX_BULLETS]


def add_explanation_columns(df: pd.DataFrame, ranking_cfg: RankingFullConfig) -> pd.DataFrame:
    df = df.copy()
    df["why_good"] = df.apply(lambda row: "; ".join(_good_lines(row, ranking_cfg)), axis=1)
    df["why_bad"] = df.apply(lambda row: "; ".join(_bad_lines(row, ranking_cfg)), axis=1)
    return df
