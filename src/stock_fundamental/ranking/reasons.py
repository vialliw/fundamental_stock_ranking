"""P2.4 — machine-readable reason codes (derived, never persisted).

`build_reasons` is a pure function of one persisted `ranking_results`
row: every emitted ``Reason`` is determined by stored fields only —
no metrics, scoring, status, momentum, or reliability recomputation.
Internal representation stays structured (`list[Reason]`); flattening
to semicolon-separated codes is reserved for a future CSV column
(P2.5 output design) — see P2 spec §12 req 6.

Contracts (task spec ``docs/tasks/P2.4_explainability_extensions.md``,
approved v3):

- Every emitted ``code`` is in :data:`REASON_VOCABULARY`; a persisted
  flag code outside the vocabulary raises.
- Leader invariants: ``best_in_*`` with a missing/``Unknown`` group or
  missing ``*_rank_n`` raises — a persisted contradiction, not a
  cautionary leader. Leader reliability must be a valid
  ``BenchmarkReliability`` name (ordinal compare, never lexical).
- Categorical drift protection: persisted ``quality_status``,
  ``risk_status``, ``quality_trend``, ``quadrant`` values outside the
  verified vocabularies raise; valid non-triggering values emit
  nothing; ``NULL``/``NaN`` in a present column is legitimate absence.
- Absent required column -> ``KeyError`` (distinct from NULL value).
- ``red_flag_details``: absent column -> ``KeyError``; NULL/``"[]"`` ->
  no enrichment; malformed JSON, duplicate codes, or codes absent from
  ``red_flags`` -> raise.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pandas as pd

from ..config.models import RankingFullConfig
from .explain import _POSITIVE_FLAG_TEXT, _RED_FLAG_TEXT, _humanize
from .reliability import BenchmarkReliability

REASON_VOCABULARY = frozenset({
    "HIGH_PROFITABILITY", "HIGH_GROWTH", "STRONG_CASH", "LOW_DEBT",
    "BUYBACK", "HIGH_ROIC",
    "BEST_PEER_GROUP", "BEST_INDUSTRY", "TOP_BUCKET",
    "IMPROVING_MOMENTUM", "DETERIORATING_MOMENTUM",
    "HIGH_QUALITY_IMPROVING", "HIGH_QUALITY_DETERIORATING",
    "LOW_QUALITY_IMPROVING", "LOW_QUALITY_DETERIORATING",
    "INSUFFICIENT_HISTORY",
    "NEGATIVE_FCF", "HIGH_LEVERAGE", "DILUTION", "COLLAPSING_REVENUE",
    "NEGATIVE_EQUITY", "LOW_DATA_CONFIDENCE",
    "CRITICAL_RISK", "HIGH_RISK", "WEAK_QUALITY",
})

_TOP_BUCKETS = frozenset({"TOP 1%", "TOP 5%", "TOP 10%"})

_QUALITY_TREND_VOCAB = frozenset({
    "IMPROVING", "STABLE", "DETERIORATING", "INSUFFICIENT_HISTORY"})
_QUADRANT_VOCAB = frozenset({
    "HIGH_QUALITY_IMPROVING", "HIGH_QUALITY_DETERIORATING",
    "LOW_QUALITY_IMPROVING", "LOW_QUALITY_DETERIORATING",
    "INSUFFICIENT_HISTORY"})
_RISK_STATUS_VOCAB = frozenset({
    "CRITICAL", "HIGH_RISK", "CAUTION", "NORMAL", "INSUFFICIENT_DATA"})
_QUALITY_STATUS_VOCAB = frozenset({
    "EXCEPTIONAL", "EXCELLENT", "GOOD", "AVERAGE",
    "WEAK", "POOR", "INSUFFICIENT_DATA"})

_REQUIRED_COLUMNS = (
    "positive_flags", "red_flags", "red_flag_details",
    "best_in_peer_group", "best_in_industry", "fundamental_bucket",
    "peer_group", "peer_group_rank_n", "peer_benchmark_reliability",
    "industry", "industry_rank_n", "industry_benchmark_reliability",
    "quality_trend", "fundamental_momentum", "quadrant",
    "composite_score", "quality_status", "risk_status",
)


@dataclass(frozen=True)
class Reason:
    """One structured reason. All fields Python-native or None."""

    code: str
    text: str
    kind: str                      # "positive" | "negative" | "neutral"
    value: float | None = None
    benchmark_n: int | None = None
    reliability: str | None = None
    # red-flag context (populated only from persisted red_flag_details)
    severity: str | None = None
    metric: str | None = None
    threshold: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the dataclass — never synthesize absent state."""
        return {
            "code": self.code,
            "text": self.text,
            "kind": self.kind,
            "value": self.value,
            "benchmark_n": self.benchmark_n,
            "reliability": self.reliability,
            "severity": self.severity,
            "metric": self.metric,
            "threshold": self.threshold,
        }


def _f(v) -> float | None:
    return None if pd.isna(v) else float(v)


def _i(v) -> int | None:
    return None if pd.isna(v) else int(v)


def _s(v) -> str | None:
    return None if pd.isna(v) else str(v)


def _flags(v) -> list[str]:
    if pd.isna(v) or not str(v).strip():
        return []
    return [f for f in str(v).split("; ") if f]


def _require(row: pd.Series, col: str) -> None:
    if col not in row.index:
        raise KeyError(f"required persisted column missing: {col}")


def _cat(row: pd.Series, col: str, vocab: frozenset) -> str | None:
    """NULL/NaN in a present column -> None; unknown value -> raise."""
    v = _s(row[col])
    if v is None:
        return None
    if v not in vocab:
        raise ValueError(
            f"persisted-data contract violation: {col}={v!r} not in "
            f"the verified vocabulary {sorted(vocab)}"
        )
    return v


def _momentum_text(prefix: str, trend: str, momentum: float | None) -> str:
    m = "N/A" if momentum is None else f"{momentum:+.1f}"
    return f"{prefix} (momentum {m}, trend {trend})"


def _leader_reason(
    row: pd.Series,
    flag_col: str,
    group_col: str,
    rank_n_col: str,
    rel_col: str,
    code: str,
    label: str,
    min_rel: BenchmarkReliability,
) -> Reason | None:
    flag = row[flag_col]
    if pd.isna(flag) or not flag:
        return None
    group = _s(row[group_col])
    n = _i(row[rank_n_col])
    if group is None or group == "Unknown" or n is None:
        raise ValueError(
            f"persisted-data contract violation: {flag_col}=True "
            f"with {group_col}={group!r}, {rank_n_col}={n!r} — an "
            f"impossible leader state, not a low-confidence leader"
        )
    rel = _s(row[rel_col])
    if rel is None or rel not in BenchmarkReliability.__members__:
        raise ValueError(
            f"persisted-data contract violation: {rel_col}={rel!r} is "
            f"not a valid BenchmarkReliability name for a {code} reason"
        )
    text = f"Best in {label} (n={n}, {rel} reliability)"
    if BenchmarkReliability[rel] < min_rel:
        text += " — use with caution"
    return Reason(code=code, text=text, kind="positive",
                  benchmark_n=n, reliability=rel)


def _red_flag_details(row: pd.Series, red_codes: set[str]) -> dict[str, dict]:
    raw = row["red_flag_details"]
    if pd.isna(raw):
        return {}
    try:
        details = json.loads(raw) if isinstance(raw, str) else raw
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(
            f"persisted-data contract violation: red_flag_details is "
            f"not parseable JSON: {raw!r}"
        ) from exc
    if not isinstance(details, list):
        raise ValueError(
            f"persisted-data contract violation: red_flag_details is "
            f"not a JSON array: {raw!r}"
        )
    by_code: dict[str, dict] = {}
    for d in details:
        code = d.get("code")
        if code in by_code:
            raise ValueError(
                f"persisted-data contract violation: duplicate "
                f"red_flag_details code {code!r}"
            )
        if code not in red_codes:
            raise ValueError(
                f"persisted-data contract violation: red_flag_details "
                f"code {code!r} absent from red_flags {sorted(red_codes)}"
            )
        by_code[code] = d
    return by_code


def build_reasons(
    row: pd.Series, ranking_cfg: RankingFullConfig
) -> list[Reason]:
    """Derive the ordered reason list for one persisted ranking row."""
    for col in _REQUIRED_COLUMNS:
        _require(row, col)

    min_rel = BenchmarkReliability[
        ranking_cfg.benchmark_reliability.min_reliability_for_best_in_class
    ]
    reasons: list[Reason] = []
    seen: set[str] = set()

    def emit(r: Reason) -> None:
        if r.code not in seen:
            seen.add(r.code)
            reasons.append(r)

    # 1. Positive flags (persisted order).
    for code in _flags(row["positive_flags"]):
        if code not in REASON_VOCABULARY:
            raise ValueError(
                f"persisted-data contract violation: positive flag "
                f"{code!r} not in REASON_VOCABULARY"
            )
        emit(Reason(code=code,
                    text=_POSITIVE_FLAG_TEXT.get(code, _humanize(code)),
                    kind="positive"))

    # 2. Leader fields + top bucket.
    for flag_col, group_col, rel_col, code, label in (
        ("best_in_peer_group", "peer_group",
         "peer_benchmark_reliability", "BEST_PEER_GROUP", "peer group"),
        ("best_in_industry", "industry",
         "industry_benchmark_reliability", "BEST_INDUSTRY", "industry"),
    ):
        r = _leader_reason(row, flag_col, group_col,
                           f"{group_col}_rank_n", rel_col,
                           code, label, min_rel)
        if r is not None:
            emit(r)
    bucket = _s(row["fundamental_bucket"])
    if bucket in _TOP_BUCKETS:
        emit(Reason(code="TOP_BUCKET", text=f"{bucket} bucket",
                    kind="positive"))

    # 3. Momentum (quality_trend drives the code; momentum is context).
    trend = _cat(row, "quality_trend", _QUALITY_TREND_VOCAB)
    momentum = _f(row["fundamental_momentum"])
    if trend == "IMPROVING":
        emit(Reason(code="IMPROVING_MOMENTUM", kind="positive",
                    value=momentum,
                    text=_momentum_text("Improving fundamentals",
                                        trend, momentum)))
    elif trend == "DETERIORATING":
        emit(Reason(code="DETERIORATING_MOMENTUM", kind="negative",
                    value=momentum,
                    text=_momentum_text("Deteriorating fundamentals",
                                        trend, momentum)))
    elif trend == "INSUFFICIENT_HISTORY":
        emit(Reason(code="INSUFFICIENT_HISTORY", kind="neutral",
                    text="Insufficient history for momentum assessment"))

    # 4. Quadrant (code = persisted quadrant value).
    quadrant = _cat(row, "quadrant", _QUADRANT_VOCAB)
    if quadrant == "INSUFFICIENT_HISTORY":
        emit(Reason(code="INSUFFICIENT_HISTORY", kind="neutral",
                    text="Insufficient history for momentum assessment"))
    elif quadrant is not None:
        quality_word = ("strong" if quadrant.startswith("HIGH_QUALITY")
                        else "weak")
        traj = ("improving" if quadrant.endswith("IMPROVING")
                else "deteriorating")
        score = _f(row["composite_score"])
        score_s = "N/A" if score is None else f"{score:.1f}"
        m_s = "N/A" if momentum is None else f"{momentum:+.1f}"
        kind = ("positive" if quadrant == "HIGH_QUALITY_IMPROVING"
                else "negative" if quadrant == "LOW_QUALITY_DETERIORATING"
                else "neutral")
        emit(Reason(code=quadrant, kind=kind, value=score,
                    text=(f"{quadrant}: {quality_word} fundamentals "
                          f"(score {score_s}) and {traj} trajectory "
                          f"(momentum {m_s})")))

    # 5. Red flags (persisted order) + red_flag_details enrichment.
    red_codes = _flags(row["red_flags"])
    details = _red_flag_details(row, set(red_codes))
    for code in red_codes:
        if code not in REASON_VOCABULARY:
            raise ValueError(
                f"persisted-data contract violation: red flag "
                f"{code!r} not in REASON_VOCABULARY"
            )
        d = details.get(code, {})
        emit(Reason(code=code,
                    text=_RED_FLAG_TEXT.get(code, _humanize(code)),
                    kind="negative",
                    value=_f(d.get("value")),
                    severity=_s(d.get("severity")),
                    metric=_s(d.get("metric")),
                    threshold=_f(d.get("threshold"))))

    # 6. Statuses.
    risk = _cat(row, "risk_status", _RISK_STATUS_VOCAB)
    if risk == "CRITICAL":
        emit(Reason(code="CRITICAL_RISK", kind="negative",
                    text="Risk status: CRITICAL"))
    elif risk == "HIGH_RISK":
        emit(Reason(code="HIGH_RISK", kind="negative",
                    text="Risk status: HIGH_RISK"))
    quality = _cat(row, "quality_status", _QUALITY_STATUS_VOCAB)
    if quality in {"WEAK", "POOR"}:
        emit(Reason(code="WEAK_QUALITY", kind="negative",
                    text=f"Quality status: {quality}"))

    return reasons
