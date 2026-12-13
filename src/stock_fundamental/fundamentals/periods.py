from __future__ import annotations

import logging
from datetime import date
from typing import Any, Literal

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

PeriodType = Literal[
    "annual", "quarterly", "ytd_q1", "ytd_q2", "ytd_q3", "instant", "unknown"
]


def _month_delta(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + (end.month - start.month)


def _to_date(value: Any) -> date | None:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return pd.to_datetime(value, errors="coerce").date()  # type: ignore[union-attr]
    except Exception:
        return None


def _vector_months(start: pd.Series, end: pd.Series) -> pd.Series:
    s = pd.to_datetime(start, errors="coerce")
    e = pd.to_datetime(end, errors="coerce")
    return (e.dt.year - s.dt.year) * 12 + (e.dt.month - s.dt.month)


def classify_period_vectorized(
    form: pd.Series,
    fp: pd.Series,
    start: pd.Series,
    end: pd.Series,
) -> pd.Series:
    """Vectorized period classification for a whole normalized-facts DataFrame."""
    form_u = pd.Series(form).fillna("").astype(str).str.upper().str.strip()
    fp_u = pd.Series(fp).fillna("").astype(str).str.upper().str.strip()
    months = _vector_months(start, end)

    annual_1 = (form_u == "10-K") & ((fp_u == "FY") | (fp_u == ""))
    q1 = (fp_u == "Q1") | ((months >= 0) & (months <= 4))
    q2 = (fp_u == "Q2") | ((months > 4) & (months <= 7))
    q3 = (fp_u == "Q3") | ((months > 7) & (months <= 10))
    annual_2 = (form_u == "10-K") | (months >= 11)

    q2_ytd = q2 & (months > 4)
    q3_ytd = q3 & (months > 4)
    q2_quarterly = q2 & (months <= 4)
    q3_quarterly = q3 & (months <= 4)
    unknown = months.isna()

    conditions = [
        annual_1,
        q1,
        q2_quarterly,
        q2_ytd,
        q3_quarterly,
        q3_ytd,
        annual_2,
        unknown,
    ]
    choices = ["annual", "quarterly", "quarterly", "ytd_q2", "quarterly", "ytd_q3", "annual", "unknown"]
    return pd.Series(np.select(conditions, choices, default="quarterly"), index=form.index)


def classify_period(form: str | None, fp: str | None, start: Any, end: Any) -> PeriodType:
    """Classify a fact as annual, quarterly, or YTD based on form/fp and duration."""
    form = str(form).upper() if pd.notna(form) and form else ""
    fp = str(fp).upper() if pd.notna(fp) and fp else ""

    if form == "10-K" and (fp in ("FY", "") or not fp):
        return "annual"

    start_d = _to_date(start)
    end_d = _to_date(end)
    months = _month_delta(start_d, end_d) if start_d and end_d else None

    if fp == "Q1" or (months is not None and 0 <= months <= 4):
        return "quarterly"
    if fp == "Q2" or (months is not None and 5 <= months <= 7):
        # Q2 can be the 3-month Q2 or the 6-month YTD; we check below
        if months is not None and months <= 4:
            return "quarterly"
        return "ytd_q2"
    if fp == "Q3" or (months is not None and 8 <= months <= 10):
        if months is not None and months <= 4:
            return "quarterly"
        return "ytd_q3"
    if form == "10-K" or (months is not None and months >= 11):
        return "annual"
    if months is None:
        return "unknown"
    return "quarterly"


def derive_quarter(q_ytd: float | None, prev_ytd: float | None) -> float | None:
    """Derive a single quarter from a YTD value and the previous YTD (or Q1)."""
    if q_ytd is None:
        return None
    if prev_ytd is None:
        return q_ytd
    return q_ytd - prev_ytd


def _latest_fact(df: pd.DataFrame, fy: int, condition: pd.Series) -> pd.Series | None:
    rows = df[(df["fy"] == fy) & condition].sort_values("filed")
    return rows.iloc[-1] if not rows.empty else None


def _build_fiscal_quarters(df: pd.DataFrame, fy: int) -> list[dict[str, Any]]:
    """Build all actual quarters that can be derived for a fiscal year."""
    q1 = _latest_fact(df, fy, (df["period_type"] == "quarterly") & (df["fp"] == "Q1"))
    q2_fact = _latest_fact(df, fy, (df["period_type"] == "ytd_q2") | ((df["period_type"] == "quarterly") & (df["fp"] == "Q2")))
    q3_fact = _latest_fact(df, fy, (df["period_type"] == "ytd_q3") | ((df["period_type"] == "quarterly") & (df["fp"] == "Q3")))
    q4_fact = _latest_fact(df, fy, (df["period_type"] == "quarterly") & (df["fp"] == "Q4"))
    fy_annual = _latest_fact(df, fy, df["period_type"] == "annual")

    quarters: list[dict[str, Any]] = []
    if q1 is None:
        return quarters

    q1_val = q1["value"]
    quarters.append({"value": q1_val, "end_date": q1["end_date"], "filed": q1["filed"], "fy": fy, "fp": "Q1"})

    q2_val: float | None = None
    if q2_fact is not None:
        if q2_fact["period_type"] == "quarterly":
            q2_val = q2_fact["value"]
        else:
            q2_val = derive_quarter(q2_fact["value"], q1_val)
    if q2_val is not None:
        quarters.append({"value": q2_val, "end_date": q2_fact["end_date"], "filed": q2_fact["filed"], "fy": fy, "fp": "Q2"})

    q3_val: float | None = None
    if q3_fact is not None:
        if q3_fact["period_type"] == "quarterly":
            q3_val = q3_fact["value"]
        else:
            q2_for_q3 = q2_fact["value"] if q2_fact is not None and q2_fact["period_type"] == "ytd_q2" else None
            q3_val = derive_quarter(q3_fact["value"], q2_for_q3)
    if q3_val is not None:
        quarters.append({"value": q3_val, "end_date": q3_fact["end_date"], "filed": q3_fact["filed"], "fy": fy, "fp": "Q3"})

    q4_val: float | None = None
    if q4_fact is not None and q4_fact["period_type"] == "quarterly":
        q4_val = q4_fact["value"]
    elif fy_annual is not None and q3_fact is not None and q3_fact["period_type"] == "ytd_q3":
        q4_val = derive_quarter(fy_annual["value"], q3_fact["value"])
    if q4_val is not None:
        end = q4_fact["end_date"] if q4_fact is not None and q4_fact["period_type"] == "quarterly" else fy_annual["end_date"]
        filed = q4_fact["filed"] if q4_fact is not None and q4_fact["period_type"] == "quarterly" else fy_annual["filed"]
        quarters.append({"value": q4_val, "end_date": end, "filed": filed, "fy": fy, "fp": "Q4"})

    return quarters


def build_ttm(
    facts: pd.DataFrame,
    cik: str,
    metric_name: str,
    as_of_date: date,
) -> dict[str, Any] | None:
    """Build a trailing-twelve-month value from Q1/Q2 YTD/Q3 YTD/FY facts."""
    as_of = pd.Timestamp(as_of_date)
    df = facts[
        (facts["cik"] == cik)
        & (facts["metric_name"] == metric_name)
    ].copy()
    for col in ["filed", "start_date", "end_date"]:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")
    df = df[df["filed"] <= as_of]
    df["fy"] = pd.to_numeric(df["fy"], errors="coerce")
    df = df.dropna(subset=["fy"])
    if df.empty:
        return None

    if "period_type" not in df.columns:
        df["period_type"] = classify_period_vectorized(
            df["form"], df["fp"], df["start_date"], df["end_date"]
        )

    quarters: list[dict[str, Any]] = []
    for fy in sorted(df["fy"].unique(), reverse=True):
        qtrs = _build_fiscal_quarters(df, int(fy))
        if qtrs:
            quarters.extend(qtrs)

    if len(quarters) < 4:
        return None

    # Take the last 4 fiscal quarters by end_date
    qdf = pd.DataFrame(quarters)
    qdf = qdf.sort_values("end_date", ascending=False).head(4)
    ttm_value = float(qdf["value"].sum())
    latest_filed = qdf["filed"].max()
    latest_fy = int(qdf["fy"].iloc[0])

    return {
        "value": ttm_value,
        "filed": latest_filed,
        "fy": latest_fy,
        "period_end": qdf["end_date"].iloc[0],
        # P0.4 provenance markers (DEC-010): TTM is a composite; no fabricated accn.
        "source_accn": None,
        "source_form": "TTM",
        "period_type": "ttm",
        # P5-T7 R47: the four component quarters (component-level provenance
        # for metric_components persistence).
        "components": qdf[
            [c for c in ("accn", "filed", "end_date", "value", "fy")
             if c in qdf.columns]
        ].to_dict("records"),
    }
