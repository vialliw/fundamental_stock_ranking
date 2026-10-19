"""Deterministic valuation TTM builder (P3.2 R2 — new code).

Distinct from P1's `build_ttm` (unchanged): canonicalizes source facts
per metric/fiscal-period role (max filed → deterministic accn → exact-
duplicate dedupe → same-precedence conflicts raise), derives YTD-diffed
quarters retaining every constituent's identity + value, and sorts
canonical quarters by fiscal identity/end_date — never input order.

Canonical quarter identity = (fy, fp, end_date) at minimum.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable

from ..fundamentals.periods import classify_period


class ValuationInputError(ValueError):
    """Corrupt selected input (a winning row exists but is unusable)."""


class ValuationComputationError(ValueError):
    """Finite validated inputs produced a non-finite/undefined result."""


def _present(v: Any) -> bool:
    """Non-None and non-NaN (pandas NULL leaks through `is not None`)."""
    if v is None:
        return False
    if isinstance(v, float) and v != v:
        return False
    try:
        import pandas as pd

        return not bool(pd.isna(v))
    except Exception:
        return True


def _as_date(v: Any) -> date | None:
    if v is None:
        return None
    if isinstance(v, date):
        return v
    try:
        import pandas as pd

        t = pd.to_datetime(v, errors="coerce")
        return None if pd.isna(t) else t.date()
    except Exception:
        return None


def _role_of(fact: dict[str, Any]) -> str | None:
    """Fiscal-period role for canonicalization."""
    ptype = classify_period(
        fact.get("form"), fact.get("fp"), fact.get("start_date"), fact.get("end_date")
    )
    fp = str(fact.get("fp") or "").upper()
    if ptype == "annual":
        return "annual"
    if ptype == "quarterly" and fp in ("Q1", "Q2", "Q3", "Q4"):
        return f"q_{fp.lower()}"
    if ptype == "ytd_q2":
        return "ytd_q2"
    if ptype == "ytd_q3":
        return "ytd_q3"
    if ptype == "quarterly":
        # quarterly duration but non-Q fp — infer slot from end_date
        return None
    return None


def _constituent(fact: dict[str, Any], component: str, value: float) -> dict[str, Any]:
    return {
        "component": component,
        "value": value,
        "concept": fact.get("concept"),
        "accn": fact.get("accn"),
        "form": fact.get("form"),
        "filed": _as_date(fact.get("filed")),
        "start_date": _as_date(fact.get("start_date")),
        "end_date": _as_date(fact.get("end_date")),
        "fy": fact.get("fy"),
        "fp": fact.get("fp"),
        "unit": fact.get("unit"),
    }


@dataclass
class CanonicalQuarter:
    fy: int
    fp: str
    end_date: date
    value: float
    constituents: list[dict[str, Any]] = field(default_factory=list)
    filed: Any = None

    @property
    def identity(self) -> tuple[int, str, date]:
        return (self.fy, self.fp, self.end_date)


_FP_ORDER = {"Q1": 1, "Q2": 2, "Q3": 3, "Q4": 4}


def _select_role_winner(
    facts: list[dict[str, Any]], metric: str, fy: int
) -> dict[str, Any] | None:
    """Canonicalize one role's facts: non-null identity → max filed →
    accn ordering → exact dup dedupe → same-precedence conflict raises."""
    candidates = [
        f
        for f in facts
        if _present(f.get("end_date"))
        and _present(f.get("fy"))
        and int(f["fy"]) == fy
    ]
    if not candidates:
        return None
    seen: set[tuple] = set()
    deduped: list[dict[str, Any]] = []
    for f in candidates:
        key = tuple(
            f.get(k)
            for k in (
                "concept", "unit", "value", "start_date", "end_date",
                "instant_date", "filed", "form", "accn", "frame", "fy", "fp",
            )
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(f)
    max_filed = max(f["filed"] for f in deduped if _present(f.get("filed")))
    top = [f for f in deduped if f.get("filed") == max_filed]
    top.sort(key=lambda f: str(f.get("accn") or ""))
    winner = top[0]
    for other in top[1:]:
        if other.get("value") != winner.get("value"):
            raise ValuationInputError(
                f"{metric} fy{fy}: conflicting values at identical "
                f"precedence ({other.get('accn')}={other.get('value')} vs "
                f"{winner.get('accn')}={winner.get('value')})"
            )
    return winner


def _require_value(winner: dict[str, Any], metric: str, fy: int) -> float:
    import math

    v = winner.get("value")
    if (
        not _present(v)
        or not isinstance(v, (int, float))
        or isinstance(v, bool)
        or not math.isfinite(v)
    ):
        raise ValuationInputError(
            f"{metric} fy{fy}: selected row value is corrupt ({v!r})"
        )
    return float(v)


def build_canonical_quarters(
    metric: str, facts: Iterable[dict[str, Any]]
) -> dict[tuple[int, str], CanonicalQuarter]:
    """All derivable canonical quarters for a metric.

    Keys are (fy, fp). Derived quarters (YTD-diffed / annual-Q4) keep
    every constituent source fact's identity + value.
    """
    facts = [f for f in facts if _present(f.get("filed"))]
    by_fy_role: dict[int, dict[str, list[dict[str, Any]]]] = {}
    for f in facts:
        fy_raw = f.get("fy")
        end = _as_date(f.get("end_date"))
        if not _present(fy_raw) or end is None:
            continue
        role = _role_of(f)
        if role is None:
            continue
        by_fy_role.setdefault(int(fy_raw), {}).setdefault(role, []).append(f)

    quarters: dict[tuple[int, str], CanonicalQuarter] = {}
    for fy, roles in by_fy_role.items():
        selected = {
            role: _select_role_winner(fs, metric, fy) for role, fs in roles.items()
        }
        # Q1
        q1 = selected.get("q_q1")
        q2q = selected.get("q_q2")
        q3q = selected.get("q_q3")
        q4q = selected.get("q_q4")
        ytd2 = selected.get("ytd_q2")
        ytd3 = selected.get("ytd_q3")
        annual = selected.get("annual")

        if q1 is not None:
            quarters[(fy, "Q1")] = CanonicalQuarter(
                fy, "Q1", _as_date(q1["end_date"]),
                _require_value(q1, metric, fy),
                [_constituent(q1, metric, _require_value(q1, metric, fy))],
                q1.get("filed"),
            )
        q2_val: CanonicalQuarter | None = None
        if q2q is not None:
            v = _require_value(q2q, metric, fy)
            q2_val = CanonicalQuarter(
                fy, "Q2", _as_date(q2q["end_date"]), v,
                [_constituent(q2q, metric, v)], q2q.get("filed"),
            )
        elif ytd2 is not None and q1 is not None:
            ytd_v = _require_value(ytd2, metric, fy)
            q1_v = _require_value(q1, metric, fy)
            v = ytd_v - q1_v
            q2_val = CanonicalQuarter(
                fy, "Q2", _as_date(ytd2["end_date"]), v,
                [
                    _constituent(ytd2, metric, ytd_v),
                    _constituent(q1, metric, q1_v),
                ],
                ytd2.get("filed"),
            )
        if q2_val is not None:
            quarters[(fy, "Q2")] = q2_val

        q3_val: CanonicalQuarter | None = None
        if q3q is not None:
            v = _require_value(q3q, metric, fy)
            q3_val = CanonicalQuarter(
                fy, "Q3", _as_date(q3q["end_date"]), v,
                [_constituent(q3q, metric, v)], q3q.get("filed"),
            )
        elif ytd3 is not None and ytd2 is not None:
            y3 = _require_value(ytd3, metric, fy)
            y2 = _require_value(ytd2, metric, fy)
            v = y3 - y2
            q3_val = CanonicalQuarter(
                fy, "Q3", _as_date(ytd3["end_date"]), v,
                [
                    _constituent(ytd3, metric, y3),
                    _constituent(ytd2, metric, y2),
                ],
                ytd3.get("filed"),
            )
        if q3_val is not None:
            quarters[(fy, "Q3")] = q3_val

        q4_val: CanonicalQuarter | None = None
        if q4q is not None:
            v = _require_value(q4q, metric, fy)
            q4_val = CanonicalQuarter(
                fy, "Q4", _as_date(q4q["end_date"]), v,
                [_constituent(q4q, metric, v)], q4q.get("filed"),
            )
        elif annual is not None and ytd3 is not None:
            a = _require_value(annual, metric, fy)
            y3 = _require_value(ytd3, metric, fy)
            v = a - y3
            q4_val = CanonicalQuarter(
                fy, "Q4", _as_date(annual["end_date"]), v,
                [
                    _constituent(annual, metric, a),
                    _constituent(ytd3, metric, y3),
                ],
                annual.get("filed"),
            )
        if q4_val is not None:
            quarters[(fy, "Q4")] = q4_val
    return quarters


def ordered_quarters(
    quarters: dict[tuple[int, str], CanonicalQuarter]
) -> list[CanonicalQuarter]:
    """Sorted by fiscal identity — (fy, fp order, end_date), never
    input order."""
    return sorted(
        quarters.values(),
        key=lambda q: (q.fy, _FP_ORDER.get(q.fp, 0), q.end_date),
    )


def ttm_window(
    quarters: dict[tuple[int, str], CanonicalQuarter]
) -> list[CanonicalQuarter] | None:
    """The last 4 canonical quarters, or None when fewer exist."""
    ordered = ordered_quarters(quarters)
    if len(ordered) < 4:
        return None
    return ordered[-4:]
