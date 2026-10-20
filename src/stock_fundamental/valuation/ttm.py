"""Deterministic valuation TTM builder (P3.2 R2 — new code).

Distinct from P1's `build_ttm` (unchanged): canonicalizes source facts
per metric/fiscal-period role (max filed → deterministic accn → exact-
duplicate dedupe → same-precedence conflicts raise), derives YTD-diffed
quarters retaining every constituent's identity + value, and sorts
canonical quarters by fiscal identity/end_date — never input order.

Canonical quarter identity = (fy, fp, end_date) at minimum.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable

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
    """Normalize to a plain datetime.date — pandas Timestamp and
    datetime are date subclasses but carry time and mix badly with
    date arithmetic/comparisons."""
    if v is None:
        return None
    import pandas as pd

    if isinstance(v, pd.Timestamp):
        return None if pd.isna(v) else v.date()
    import datetime as _dt

    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        t = pd.to_datetime(v, errors="coerce")
        return None if pd.isna(t) else t.date()
    except Exception:
        return None


def _months_between(a: date, b: date) -> float:
    return (b.year - a.year) * 12 + (b.month - a.month) + (b.day - a.day) / 30.4375


def _shift_year(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # Feb 29 → Feb 28
        return d.replace(year=d.year + years, day=28)


def _duration_months(fact: dict[str, Any]) -> float | None:
    start = _as_date(fact.get("start_date"))
    end = _as_date(fact.get("end_date"))
    if start is None or end is None:
        return None
    return _months_between(start, end)


def _annual_duration(fact: dict[str, Any]) -> bool:
    """~12-month duration (10.5-13.5 months covers 52/53-week years
    and long transition years). classify_period alone trusts the fp
    stamp and mislabels 3-month 10-K facts as annual and 12-month
    Q-filing comparatives as ytd — duration is the only reliable
    period signal."""
    m = _duration_months(fact)
    return m is not None and 10.5 <= m <= 13.5


_ANNUAL_REPORT_FORMS = frozenset({"10-K", "10-K/A", "20-F", "40-F"})


def issuer_fye_dates(facts: Iterable[dict[str, Any]]) -> list[date]:
    """Sorted unique fiscal-year-end dates observed from annual-
    duration facts in ANNUAL-REPORT filings only. ~12-month TTM
    windows in 10-Qs (crossing fiscal boundaries) would otherwise
    inject quarter-end dates as false FYE anchors; the form gate
    keeps only real fiscal-year ends."""
    return sorted(
        {
            end
            for f in facts
            if _annual_duration(f)
            and str(f.get("form") or "").upper() in _ANNUAL_REPORT_FORMS
            and (end := _as_date(f.get("end_date"))) is not None
        }
    )


def _extended_fyes(fyes: list[date]) -> list[date]:
    """Observed FYEs plus ~12-month phantom anchors inside >~13-month
    gaps. A gap means an unobserved fiscal boundary (missing data or
    a transitional stub year); without anchors, that period's facts
    collapse into the next FYE's bucket. Phantoms step BACKWARD from
    the later observed FYE — the calendar in force when the gap
    closed (e.g. a Jul→Jan FYE change puts the stub end 12 months
    before the first January FYE, not 12 after the last July one)."""
    if len(fyes) < 2:
        return list(fyes)
    out: list[date] = [fyes[0]]
    for i in range(1, len(fyes)):
        prev, cur = fyes[i - 1], fyes[i]
        g = _months_between(prev, cur)
        n = int(math.floor((g - 1.0) / 12.0))
        for j in range(n, 0, -1):
            out.append(_shift_year(cur, -j))
        out.append(cur)
    return out


def _bucket_fye(
    end: date, fyes: list[date], tol_days: int = 5
) -> date | None:
    """The FYE that closes the fiscal year containing `end`: the
    smallest anchor >= end, with a few days of post-anchor drift
    tolerance — phantom/52-53-week FYE estimates can sit a day or two
    before the real period end, and an end that close after an FYE is
    that FYE's own closing quarter, never the next year."""
    i = bisect.bisect_left(fyes, end - timedelta(days=tol_days))
    return fyes[i] if i < len(fyes) else None


def _fy_label(end: date, fyes: list[date], fye_month: int | None) -> int:
    """Containing-fiscal-year label = index into the EXTENDED FYE
    sequence (observed + gap phantoms; monotonic with fiscal time;
    `fy - 1` = prior fiscal year). Indexing — not nxt.year — because
    two consecutive FYEs can share a calendar year (52/53-week filers
    whose FYE straddles Jan 1)."""
    if fyes:
        nxt = _bucket_fye(end, fyes)
        if nxt is not None:
            i = fyes.index(nxt)
            k = int(
                math.floor(max(0.0, _months_between(end, nxt)) / 12.0)
            )
            return i - k
        last = fyes[-1]
        k = max(1, math.ceil(_months_between(last, end) / 12.0))
        return len(fyes) - 1 + k
    return _fiscal_year(end, fye_month)


def _slot_of(end: date, fyes: list[date], fye_month: int | None) -> str | None:
    """Quarter slot (Q1..Q4) of `end` within its containing fiscal
    year — quarters-before-FYE distance, robust to 52/53-week drift
    and non-calendar FYEs."""
    if fyes:
        nxt = _bucket_fye(end, fyes)
        if nxt is None:
            last = fyes[-1]
            k = max(1, math.ceil(_months_between(last, end) / 12.0))
            nxt = _shift_year(last, k)
        elapsed = _months_between(end, nxt)
        idx = int(round(elapsed / 3.0))
        return f"Q{(3 - (idx % 4)) % 4 + 1}"
    m = fye_month or 12
    slots = {((m - 1 - 3 * i) % 12) + 1: f"Q{4 - i}" for i in range(4)}
    return slots.get(end.month)


def _role_of(
    fact: dict[str, Any],
    observed_fyes: list[date] | None = None,
    slot_fyes: list[date] | None = None,
    fye_month: int | None = None,
) -> str | None:
    """Fiscal-period role for canonicalization — duration-first.
    The SEC fp tag is the FILING's period and is unreliable on
    comparatives and non-calendar filers (a ~12-month comparative in
    a 10-Q is stamped ytd_q3, a 3-month 10-K fact is stamped annual).
    `observed_fyes` validates annual ends; `slot_fyes` (extended with
    gap phantoms) derives quarter slots; fp is the fallback when no
    slot can be derived."""
    m = _duration_months(fact)
    end = _as_date(fact.get("end_date"))
    if m is None or end is None:
        return None
    obs = observed_fyes or []
    sfy = slot_fyes if slot_fyes is not None else obs
    if 10.5 <= m <= 13.5:
        # a fiscal-year fact ends ON a fiscal year end — ~12-month TTM
        # windows in quarterly filings end mid-year and are not years
        if obs:
            i = bisect.bisect_left(obs, end)
            return "annual" if i < len(obs) and obs[i] == end else None
        return "annual"
    if 7.5 <= m < 10.5:
        # 9-month YTD must END at the Q3 slot — a stub/transitional
        # period ending on the FYE is not an H3 report
        slot = _slot_of(end, sfy, fye_month)
        return "ytd_q3" if slot in (None, "Q3") else None
    if 4.5 <= m < 7.5:
        slot = _slot_of(end, sfy, fye_month)
        return "ytd_q2" if slot in (None, "Q2") else None
    if 2.0 <= m < 3.4:
        # a fiscal quarter is ~13-14 weeks (~3.2mo); 3.4-4.5-month
        # periods are successor/emergence stubs, never quarters —
        # dropping them lets the true quarter claim the slot cleanly
        slot = _slot_of(end, sfy, fye_month)
        if slot is None:
            fp = str(fact.get("fp") or "").upper()
            slot = fp if fp in ("Q1", "Q2", "Q3", "Q4") else None
        return f"q_{slot.lower()}" if slot else None
    return None


def _issuer_fye_month(facts: Iterable[dict[str, Any]]) -> int | None:
    """Fiscal-year-end month inferred from annual-duration facts —
    fallback when no FYE anchors exist at all."""
    counts: dict[int, int] = {}
    for f in facts:
        if not _annual_duration(f) or str(
            f.get("form") or ""
        ).upper() not in _ANNUAL_REPORT_FORMS:
            continue
        end = _as_date(f.get("end_date"))
        counts[end.month] = counts.get(end.month, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]


def _fiscal_year(end: date, fye_month: int | None) -> int:
    """Month-based containing-FY fallback (no observed FYEs).
    52/53-week spill into the first week of the next month is
    attributed to the just-ended fiscal year."""
    m = fye_month or 12
    if end.month == (m % 12) + 1 and end.day <= 7:
        return end.year - 1
    return end.year + 1 if end.month > m else end.year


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
    candidates = [f for f in facts if _present(f.get("end_date"))]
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
                f"{winner.get('accn')}={winner.get('value')}); cell="
                f"{_cell_identity(other, winner)}"
            )
    return winner


def _cell_identity(a: dict[str, Any], b: dict[str, Any]) -> str:
    def _s(f: dict[str, Any]) -> str:
        return (
            f"accn={f.get('accn')} form={f.get('form')} "
            f"filed={f.get('filed')} period={f.get('start_date')}.."
            f"{f.get('end_date')} fp={f.get('fp')} value={f.get('value')}"
        )

    return f"[{_s(a)}] | [{_s(b)}]"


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
    metric: str,
    facts: Iterable[dict[str, Any]],
    fyes: list[date] | None = None,
) -> dict[tuple[int, str], CanonicalQuarter]:
    """All derivable canonical quarters for a metric.

    Keys are (fy, fp) where fy is the DERIVED containing-fiscal-year
    label (never the SEC filing-year tag). `fyes` = issuer-level
    observed fiscal-year-end anchors (see issuer_fye_dates); derived
    from this metric's own facts when not provided. Derived quarters
    (YTD-diffed / annual-Q4) keep every constituent source fact's
    identity + value.
    """
    facts = [
        f
        for f in facts
        if _present(f.get("filed")) and not f.get("_adjudicated_role")
    ]
    if fyes is None:
        fyes = issuer_fye_dates(facts)
    slot_fyes = _extended_fyes(fyes)
    fye_month = _issuer_fye_month(facts)
    by_fy_role: dict[int, dict[str, list[dict[str, Any]]]] = {}
    for f in facts:
        end = _as_date(f.get("end_date"))
        if end is None:
            continue
        role = _role_of(f, fyes, slot_fyes, fye_month)
        if role is None:
            continue
        fy = _fy_label(end, slot_fyes, fye_month)
        by_fy_role.setdefault(fy, {}).setdefault(role, []).append(f)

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
