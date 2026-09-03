from __future__ import annotations

import json

import pandas as pd

from ..config.models import RankingFullConfig


def _as_float(value) -> float | None:
    try:
        return float(pd.to_numeric(value, errors="coerce"))
    except (ValueError, TypeError):
        return None


def _red_flags(row: pd.Series) -> list[dict]:
    """Detect red flags. Returns a list of dicts with code/metric/value/threshold.

    The DETECTION conditions are unchanged from the original implementation;
    only the OUTPUT format changed from list[str] to list[dict].
    """
    flags: list[dict] = []

    fcf = _as_float(row.get("fcf"))
    if fcf is not None and fcf < 0:
        flags.append({"code": "NEGATIVE_FCF", "metric": "fcf", "value": fcf, "threshold": 0.0})

    debt_to_equity = _as_float(row.get("debt_to_equity"))
    net_debt_to_ebitda = _as_float(row.get("net_debt_to_ebitda"))
    if (debt_to_equity is not None and debt_to_equity > 2.0) or (
        net_debt_to_ebitda is not None and net_debt_to_ebitda > 4.0
    ):
        # Report the metric that triggered the flag (prefer debt_to_equity).
        if debt_to_equity is not None and debt_to_equity > 2.0:
            flags.append({
                "code": "HIGH_LEVERAGE",
                "metric": "debt_to_equity",
                "value": debt_to_equity,
                "threshold": 2.0,
            })
        else:
            flags.append({
                "code": "HIGH_LEVERAGE",
                "metric": "net_debt_to_ebitda",
                "value": net_debt_to_ebitda,
                "threshold": 4.0,
            })

    share_dilution = _as_float(row.get("share_dilution"))
    if share_dilution is not None and share_dilution > 0.05:
        flags.append({
            "code": "DILUTION",
            "metric": "share_dilution",
            "value": share_dilution,
            "threshold": 0.05,
        })

    revenue_growth = _as_float(row.get("revenue_growth"))
    if revenue_growth is not None and revenue_growth < -0.2:
        flags.append({
            "code": "COLLAPSING_REVENUE",
            "metric": "revenue_growth",
            "value": revenue_growth,
            "threshold": -0.2,
        })

    equity = _as_float(row.get("equity"))
    if equity is not None and equity < 0:
        flags.append({"code": "NEGATIVE_EQUITY", "metric": "equity", "value": equity, "threshold": 0.0})

    data_quality_score = _as_float(row.get("data_quality_score"))
    if data_quality_score is not None and data_quality_score < 40:
        flags.append({
            "code": "LOW_DATA_CONFIDENCE",
            "metric": "data_quality_score",
            "value": data_quality_score,
            "threshold": 40,
        })

    return flags


def _positive_flags(row: pd.Series) -> list[str]:
    flags: list[str] = []
    revenue_growth = _as_float(row.get("revenue_growth"))
    if revenue_growth is not None and revenue_growth > 0.2:
        flags.append("HIGH_GROWTH")
    profitability_score = _as_float(row.get("profitability_score"))
    if profitability_score is not None and profitability_score > 80:
        flags.append("HIGH_PROFITABILITY")
    cash_generation_score = _as_float(row.get("cash_generation_score"))
    if cash_generation_score is not None and cash_generation_score > 80:
        flags.append("STRONG_CASH")
    debt_to_equity = _as_float(row.get("debt_to_equity"))
    if debt_to_equity is not None and debt_to_equity < 0.5:
        flags.append("LOW_DEBT")
    share_dilution = _as_float(row.get("share_dilution"))
    if share_dilution is not None and share_dilution < 0:
        flags.append("BUYBACK")
    roic = _as_float(row.get("roic"))
    if roic is not None and roic > 0.15:
        flags.append("HIGH_ROIC")
    return flags


def _compute_risk_score(details: list[dict], flag_cfg) -> int:
    """Sum severity weights for UNIQUE red-flag codes (deduplicate by code)."""
    severity_weights = flag_cfg.severity_weights
    seen_codes: set[str] = set()
    score = 0
    for d in details:
        code = d.get("code")
        if code in seen_codes:
            continue
        seen_codes.add(code)
        severity = d.get("severity", "LOW")
        score += int(severity_weights.get(severity, 0))
    return score


def add_flag_columns(
    df: pd.DataFrame,
    ranking_cfg: RankingFullConfig,
) -> pd.DataFrame:
    df = df.copy()

    # Detect red flags as structured dicts.
    raw_red = df.apply(_red_flags, axis=1)

    # Attach severity to each detail entry and build the JSON-serializable list.
    severity_map = ranking_cfg.flags.red_flag_severity
    detailed = []
    codes_per_row: list[list[str]] = []
    for entries in raw_red:
        row_details = []
        codes: list[str] = []
        for entry in entries:
            code = entry["code"]
            codes.append(code)
            row_details.append({
                "code": code,
                "severity": severity_map.get(code, "LOW"),
                "metric": entry["metric"],
                "value": entry["value"],
                "threshold": entry["threshold"],
            })
        detailed.append(row_details)
        codes_per_row.append(codes)

    # red_flag_details stored as JSON string (TEXT) for DuckDB storage.
    df["red_flag_details"] = [json.dumps(d) for d in detailed]

    # risk_score: severity-weighted, deduplicated by flag code.
    df["risk_score"] = [
        _compute_risk_score(d, ranking_cfg.flags) for d in detailed
    ]

    # Backward-compatible red_flags string + count.
    df["red_flag_count"] = [len(c) for c in codes_per_row]
    df["red_flags"] = ["; ".join(c) for c in codes_per_row]

    # Positive flags unchanged.
    positive = df.apply(_positive_flags, axis=1)
    df["positive_flag_count"] = positive.apply(len)
    df["positive_flags"] = positive.apply(lambda x: "; ".join(x))

    return df
