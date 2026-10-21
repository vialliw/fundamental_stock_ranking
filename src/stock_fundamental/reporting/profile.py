"""P2.3 — per-ticker stock profile (presentation layer only).

Builds a `StockProfile` from ONE persisted `ranking_results` row plus the
matching P2.2 screen names, and renders it as text or JSON.

Contracts (task spec `docs/tasks/P2.3_stock_profile.md`, approved v4):

- The dataclass holds **Python-native values only** — `analysis_date` is an
  ISO `YYYY-MM-DD` string, rank/n are `int`, numerics are `float`, missing
  values are `None` — so `json.dumps(to_json())` needs no custom encoder.
- Group percentiles are the ONLY derived values:
  `100 * (n - rank + 1) / n` from persisted `{group}_rank`/`{group}_rank_n`;
  `Unknown`/missing groups -> None; invalid pairs (n<1 or rank outside
  [1, n]) raise as snapshot-invariant violations.
- Reliability is a computed persisted value, never missing: `Unknown` groups
  must persist "INVALID" (rendered verbatim); NULL/unparseable reliability
  or a non-"INVALID" value on an Unknown group raises (persisted-data
  contract violation) — never silently repaired.
- `why_good`/`why_bad` are read verbatim; absent column or NULL raises —
  the profile never recomputes explanations.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from ..ranking.reasons import Reason
from ..ranking.reliability import BenchmarkReliability
from ..valuation.reasons import (
    RELATIVE_METRIC_NAMES,
    parse_reasons,
    parse_relative_reasons,
)

_GROUP_RANK_COLS = ("sector", "industry", "peer_group")
_FACTOR_GROUPS = (
    "growth", "profitability", "cash_generation",
    "balance_sheet", "shareholder_quality", "stability",
)
_FACTOR_LABELS = {
    "growth": "Growth",
    "profitability": "Profitability",
    "cash_generation": "Cash Generation",
    "balance_sheet": "Balance Sheet",
    "shareholder_quality": "Shareholder Quality",
    "stability": "Stability",
}


def _flt(row: pd.Series, col: str) -> float | None:
    v = row[col]
    return None if pd.isna(v) else float(v)


def _int(row: pd.Series, col: str) -> int | None:
    v = row[col]
    return None if pd.isna(v) else int(v)


def _str(row: pd.Series, col: str) -> str | None:
    v = row[col]
    return None if pd.isna(v) else str(v)


def _iso(row: pd.Series, col: str) -> str | None:
    v = row[col]
    if pd.isna(v):
        return None
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    return str(v)[:10]


def _flags(row: pd.Series, col: str) -> list[str]:
    v = row[col]
    if pd.isna(v) or not str(v).strip():
        return []
    return [f for f in str(v).split("; ") if f]


def _group_pct(row: pd.Series, col: str) -> tuple[float | None, int | None, int | None]:
    rank, n = _int(row, f"{col}_rank"), _int(row, f"{col}_rank_n")
    group = _str(row, col)
    if group is None or group == "Unknown" or rank is None or n is None:
        return None, rank, n
    if n < 1 or not (1 <= rank <= n):
        raise ValueError(
            f"snapshot invariant violation: {col}_rank={rank}, {col}_rank_n={n}"
        )
    return 100.0 * (n - rank + 1) / n, rank, n


def _reliability(row: pd.Series, group_col: str, rel_col: str) -> str:
    group, rel = _str(row, group_col), _str(row, rel_col)
    if group is None or group == "Unknown":
        if rel != "INVALID":
            raise ValueError(
                f"persisted-data contract violation: {group_col}="
                f"{group!r} requires {rel_col}='INVALID', got {rel!r}"
            )
        return "INVALID"
    if rel is None or rel not in BenchmarkReliability.__members__:
        raise ValueError(
            f"persisted-data contract violation: {rel_col}={rel!r} is not a "
            f"valid BenchmarkReliability name for group {group!r}"
        )
    return rel


def _valuation_metric(row: pd.Series, metric: str) -> dict[str, Any]:
    """Per-metric valuation display: absolute value + populated family.

    The displayed dimension derives from persisted row state — the
    family whose ``{metric}_{dim}_level`` is non-NULL — never from
    current config (P3.4 spec v3 R3): a ``valuation.metrics`` dimension
    change after a snapshot was persisted cannot redirect a historical
    profile onto the wrong (NULL) family. Both families populated is a
    snapshot-invariant violation; both NULL renders all-None fields.
    """
    populated = [
        d
        for d in ("peer_group", "industry")
        if not pd.isna(row[f"{metric}_{d}_level"])
    ]
    if len(populated) > 1:
        raise ValueError(
            f"snapshot invariant violation: {metric} has both "
            "dimension families populated"
        )
    entry: dict[str, Any] = {
        "value": _flt(row, metric),
        "cheap_percentile": None,
        "reliability": None,
        "dimension": None,
        "group": None,
    }
    if not populated:
        return entry
    d = populated[0]
    entry["dimension"] = d
    entry["group"] = _str(row, f"{metric}_{d}_group")
    entry["reliability"] = _reliability(
        row, f"{metric}_{d}_group", f"{metric}_{d}_reliability"
    )
    entry["cheap_percentile"] = _flt(row, f"{metric}_{d}_percentile")
    return entry


@dataclass(frozen=True)
class StockProfile:
    ticker: str
    company_name: str | None
    analysis_date: str | None
    methodology_version: str

    overall_percentile: float | None
    sector_percentile: float | None
    sector_rank: int | None
    sector_rank_n: int | None
    industry_percentile: float | None
    industry_rank: int | None
    industry_rank_n: int | None
    peer_percentile: float | None
    peer_rank: int | None
    peer_rank_n: int | None
    quality_status: str | None

    factors: dict[str, float | None] = field(default_factory=dict)

    fundamental_momentum: float | None = None
    quality_trend: str | None = None
    quadrant: str | None = None
    slope: float | None = None
    momentum_confidence: float | None = None

    data_quality_score: float | None = None
    risk_status: str | None = None
    red_flags: list[str] = field(default_factory=list)
    positive_flags: list[str] = field(default_factory=list)

    sector: str | None = None
    industry: str | None = None
    peer_group: str | None = None
    sector_benchmark_reliability: str = "INVALID"
    industry_benchmark_reliability: str = "INVALID"
    peer_benchmark_reliability: str = "INVALID"

    screen_matches: list[str] = field(default_factory=list)

    why_good: str = ""
    why_bad: str = ""
    reasons: list[Reason] = field(default_factory=list)

    valuation_status: str | None = None
    valuation_score: float | None = None
    valuation_metric_coverage: float | None = None
    valuation_metric_count: int | None = None
    market_cap: float | None = None
    enterprise_value: float | None = None
    valuation_metrics: dict[str, dict[str, Any]] = field(
        default_factory=dict
    )
    valuation_missing_reasons: str | None = None
    valuation_relative_reasons: str | None = None


def build_profile(
    row: pd.Series,
    screen_matches: list[str],
    reasons: list[Reason] | None = None,
) -> StockProfile:
    for required in ("why_good", "why_bad"):
        if required not in row.index:
            raise KeyError(f"required persisted column missing: {required}")
        if pd.isna(row[required]):
            raise ValueError(
                f"persisted-data contract violation: {required} is NULL"
            )

    def _grp(col: str):
        return _group_pct(row, col)

    sp, sr, sn = _grp("sector")
    ip, ir, in_ = _grp("industry")
    pp, pr, pn = _grp("peer_group")

    return StockProfile(
        ticker=str(row["ticker"]),
        company_name=_str(row, "company_name"),
        analysis_date=_iso(row, "analysis_date"),
        methodology_version=str(row["methodology_version"]),
        overall_percentile=_flt(row, "fundamental_percentile"),
        sector_percentile=sp, sector_rank=sr, sector_rank_n=sn,
        industry_percentile=ip, industry_rank=ir, industry_rank_n=in_,
        peer_percentile=pp, peer_rank=pr, peer_rank_n=pn,
        quality_status=_str(row, "quality_status"),
        factors={g: _flt(row, f"{g}_score") for g in _FACTOR_GROUPS},
        fundamental_momentum=_flt(row, "fundamental_momentum"),
        quality_trend=_str(row, "quality_trend"),
        quadrant=_str(row, "quadrant"),
        slope=_flt(row, "slope"),
        momentum_confidence=_flt(row, "momentum_confidence"),
        data_quality_score=_flt(row, "data_quality_score"),
        risk_status=_str(row, "risk_status"),
        red_flags=_flags(row, "red_flags"),
        positive_flags=_flags(row, "positive_flags"),
        sector=_str(row, "sector"),
        industry=_str(row, "industry"),
        peer_group=_str(row, "peer_group"),
        sector_benchmark_reliability=_reliability(
            row, "sector", "sector_benchmark_reliability"),
        industry_benchmark_reliability=_reliability(
            row, "industry", "industry_benchmark_reliability"),
        peer_benchmark_reliability=_reliability(
            row, "peer_group", "peer_benchmark_reliability"),
        screen_matches=list(screen_matches),
        why_good=str(row["why_good"]),
        why_bad=str(row["why_bad"]),
        reasons=list(reasons) if reasons is not None else [],
        valuation_status=_str(row, "valuation_status"),
        valuation_score=_flt(row, "valuation_score"),
        valuation_metric_coverage=_flt(row, "valuation_metric_coverage"),
        valuation_metric_count=_int(row, "valuation_metric_count"),
        market_cap=_flt(row, "market_cap"),
        enterprise_value=_flt(row, "enterprise_value"),
        valuation_metrics={
            m: _valuation_metric(row, m) for m in RELATIVE_METRIC_NAMES
        },
        valuation_missing_reasons=_str(row, "valuation_missing_reasons"),
        valuation_relative_reasons=_str(row, "valuation_relative_reasons"),
    )


def screen_matches_for(row_df: pd.DataFrame, engine) -> list[str]:
    """Screen names (config order) whose result contains the single row."""
    return [
        name for name, res in engine.apply_all(row_df).items() if len(res)
    ]


def _num(v: float | None) -> str:
    return "N/A" if v is None else f"{v:.1f}"


def _reasons_block(p: StockProfile) -> str:
    if not p.reasons:
        return "  (none)"
    return "\n".join(f"  {r.code}: {r.text}" for r in p.reasons)


def _multiples_block(p: StockProfile) -> str:
    if not p.valuation_metrics:
        return "    (none)"
    lines = []
    for m, e in p.valuation_metrics.items():
        grp = e["group"] or "N/A"
        rel = e["reliability"] or "N/A"
        lines.append(
            f"    {m}: {_num(e['value'])}  cheap_pct {_num(e['cheap_percentile'])}"
            f"  {rel} ({grp})"
        )
    return "\n".join(lines)


def _valuation_block(p: StockProfile) -> str:
    count = (
        str(p.valuation_metric_count)
        if p.valuation_metric_count is not None
        else "N/A"
    )
    return f"""VALUATION
  Status: {p.valuation_status or 'N/A'}
  Score: {_num(p.valuation_score)}  Coverage: {_num(p.valuation_metric_coverage)}  Metrics: {count}
  Market Cap: {_num(p.market_cap)}  Enterprise Value: {_num(p.enterprise_value)}
  Multiples (0=expensive .. 100=cheap):
{_multiples_block(p)}
  Missing reasons: {p.valuation_missing_reasons or '(none)'}
  Relative reasons: {p.valuation_relative_reasons or '(none)'}"""


def _rank_suffix(rank: int | None, n: int | None) -> str:
    if rank is None or n is None:
        return ""
    return f" (rank {rank} of {n})"


def to_text(p: StockProfile) -> str:
    name = f" — {p.company_name}" if p.company_name else ""
    return f"""Ticker: {p.ticker}{name}
Date: {p.analysis_date or 'N/A'}
Methodology: {p.methodology_version}

QUALITY
  Overall percentile: {_num(p.overall_percentile)}
  Sector percentile: {_num(p.sector_percentile)}{_rank_suffix(p.sector_rank, p.sector_rank_n)}
  Industry percentile: {_num(p.industry_percentile)}{_rank_suffix(p.industry_rank, p.industry_rank_n)}
  Peer percentile: {_num(p.peer_percentile)}{_rank_suffix(p.peer_rank, p.peer_rank_n)}
  Quality status: {p.quality_status or 'N/A'}

FACTORS
  Growth: {_num(p.factors.get('growth'))}
  Profitability: {_num(p.factors.get('profitability'))}
  Cash Generation: {_num(p.factors.get('cash_generation'))}
  Balance Sheet: {_num(p.factors.get('balance_sheet'))}
  Shareholder Quality: {_num(p.factors.get('shareholder_quality'))}
  Stability: {_num(p.factors.get('stability'))}

MOMENTUM
  Fundamental Momentum: {_num(p.fundamental_momentum)}
  Quality Trend: {p.quality_trend or 'N/A'}
  Quadrant: {p.quadrant or 'N/A'}
  Slope: {_num(p.slope)}
  Momentum Confidence: {_num(p.momentum_confidence)}

RISK
  Data Quality: {_num(p.data_quality_score)}
  Risk Status: {p.risk_status or 'N/A'}
  Red Flags: {len(p.red_flags)}
  Positive Flags: {len(p.positive_flags)}

CLASSIFICATION
  Sector: {p.sector or 'N/A'}
  Industry: {p.industry or 'N/A'}
  Peer Group: {p.peer_group or 'N/A'}
  Sector Benchmark Reliability: {p.sector_benchmark_reliability}
  Industry Benchmark Reliability: {p.industry_benchmark_reliability}
  Peer Benchmark Reliability: {p.peer_benchmark_reliability}

{_valuation_block(p)}

SCREENS
  Matches: {', '.join(p.screen_matches) if p.screen_matches else '(none)'}

EXPLANATION
  Why good: {p.why_good or '(none)'}
  Why bad: {p.why_bad or '(none)'}

REASONS
{_reasons_block(p)}"""


def to_json(p: StockProfile) -> dict[str, Any]:
    return {
        "ticker": p.ticker,
        "company_name": p.company_name,
        "analysis_date": p.analysis_date,
        "methodology_version": p.methodology_version,
        "quality": {
            "overall_percentile": p.overall_percentile,
            "sector_percentile": p.sector_percentile,
            "sector_rank": p.sector_rank,
            "sector_rank_n": p.sector_rank_n,
            "industry_percentile": p.industry_percentile,
            "industry_rank": p.industry_rank,
            "industry_rank_n": p.industry_rank_n,
            "peer_percentile": p.peer_percentile,
            "peer_rank": p.peer_rank,
            "peer_rank_n": p.peer_rank_n,
            "quality_status": p.quality_status,
        },
        "factors": dict(p.factors),
        "momentum": {
            "fundamental_momentum": p.fundamental_momentum,
            "quality_trend": p.quality_trend,
            "quadrant": p.quadrant,
            "slope": p.slope,
            "momentum_confidence": p.momentum_confidence,
        },
        "risk": {
            "data_quality_score": p.data_quality_score,
            "risk_status": p.risk_status,
            "red_flags": list(p.red_flags),
            "positive_flags": list(p.positive_flags),
        },
        "classification": {
            "sector": p.sector,
            "industry": p.industry,
            "peer_group": p.peer_group,
            "sector_benchmark_reliability": p.sector_benchmark_reliability,
            "industry_benchmark_reliability": p.industry_benchmark_reliability,
            "peer_benchmark_reliability": p.peer_benchmark_reliability,
        },
        "valuation": {
            "status": p.valuation_status,
            "score": p.valuation_score,
            "coverage": p.valuation_metric_coverage,
            "metric_count": p.valuation_metric_count,
            "market_cap": p.market_cap,
            "enterprise_value": p.enterprise_value,
            "metrics": p.valuation_metrics,
            "missing_reasons": (
                parse_reasons(p.valuation_missing_reasons)
                if p.valuation_missing_reasons is not None
                else None
            ),
            "relative_reasons": (
                parse_relative_reasons(p.valuation_relative_reasons)
                if p.valuation_relative_reasons is not None
                else None
            ),
        },
        "screens": {"matches": list(p.screen_matches)},
        "explanation": {"why_good": p.why_good, "why_bad": p.why_bad},
        "reasons": [r.to_dict() for r in p.reasons],
    }


def render(p: StockProfile, fmt: str) -> str:
    if fmt == "json":
        return json.dumps(to_json(p), indent=2)
    return to_text(p)
