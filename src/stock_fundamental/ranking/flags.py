from __future__ import annotations

import pandas as pd


def _as_float(value) -> float | None:
    try:
        return float(pd.to_numeric(value, errors="coerce"))
    except (ValueError, TypeError):
        return None


def _red_flags(row: pd.Series) -> list[str]:
    flags: list[str] = []
    fcf = _as_float(row.get("fcf"))
    if fcf is not None and fcf < 0:
        flags.append("NEGATIVE_FCF")
    debt_to_equity = _as_float(row.get("debt_to_equity"))
    net_debt_to_ebitda = _as_float(row.get("net_debt_to_ebitda"))
    if (debt_to_equity is not None and debt_to_equity > 2.0) or (
        net_debt_to_ebitda is not None and net_debt_to_ebitda > 4.0
    ):
        flags.append("HIGH_LEVERAGE")
    share_dilution = _as_float(row.get("share_dilution"))
    if share_dilution is not None and share_dilution > 0.05:
        flags.append("DILUTION")
    revenue_growth = _as_float(row.get("revenue_growth"))
    if revenue_growth is not None and revenue_growth < -0.2:
        flags.append("COLLAPSING_REVENUE")
    equity = _as_float(row.get("equity"))
    if equity is not None and equity < 0:
        flags.append("NEGATIVE_EQUITY")
    data_quality_score = _as_float(row.get("data_quality_score"))
    if data_quality_score is not None and data_quality_score < 40:
        flags.append("LOW_DATA_CONFIDENCE")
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


def add_flag_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["red_flags"] = df.apply(_red_flags, axis=1)
    df["red_flag_count"] = df["red_flags"].apply(len)
    df["red_flags"] = df["red_flags"].apply(lambda x: "; ".join(x))

    df["positive_flags"] = df.apply(_positive_flags, axis=1)
    df["positive_flag_count"] = df["positive_flags"].apply(len)
    df["positive_flags"] = df["positive_flags"].apply(lambda x: "; ".join(x))

    return df
