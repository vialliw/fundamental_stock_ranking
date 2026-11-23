"""compute_valuation + add_valuation (P3.2 R2/R5c).

One row per `companies` ticker; pure function of (db, analysis_date,
price_source) with injectable seams for tests. Canonical P3.1 price
selection via price_row_asof; every operand gated by the price-session
availability rule; unit/currency eligibility BEFORE precedence;
share-basis roll-forward through CONFIRMED share-unit events;
issuer-level market cap via the curated class map.
"""

from __future__ import annotations

import logging
import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterable

import pandas as pd

from ..sec.filing_shares import member_class_letters
from . import reasons as R
from .calendar import session_close
from .canonical import canonical_json, fact_identity_hash
from .governance import (
    ADJ_ACTION_EXCLUDE,
    all_adjudications,
    applicable_adjudication,
    applicable_adr_ratio,
    current_bindings,
    current_class_map,
    issuer_classes_by_issuer,
)
from .ttm import (
    ValuationComputationError,
    ValuationInputError,
    build_canonical_quarters,
    issuer_fye_dates,
    ttm_window,
)

logger = logging.getLogger(__name__)

FLOW_METRICS = (
    "revenue",
    "net_income",
    "operating_income",
    "depreciation_amortization",
    "operating_cash_flow",
    "capital_expenditure",
    "eps_diluted",
)
STOCK_METRICS = ("shares_outstanding", "cash", "total_debt")

# concept priority for shares selection: dei before us-gaap
_SHARES_CONCEPT_PRIORITY = {
    "dei:EntityCommonStockSharesOutstanding": 0,
    "us-gaap:CommonStockSharesOutstanding": 1,
}

# share-unit-affecting canonical classes that carry a definitional or
# required share multiplier (SPINOFF_DISTRIBUTION does not change the
# parent's share count and is excluded; UNKNOWN/unqualified fail closed)
_DEFINITIONAL_SHARE_FACTOR_CLASSES = frozenset({"FORWARD_SPLIT", "REVERSE_SPLIT"})
_FACTOR_REQUIRED_CLASSES = frozenset({"STOCK_DISTRIBUTION", "OTHER"})

PAYLOAD_COLUMNS: tuple[str, ...] = (
    "valuation_evaluated",
    "raw_close_asof",
    "price_asof_date",
    "price_lag_days",
    "price_status",
    "price_source",
    "price_source_version",
    "price_retrieved_at",
    "price_provider_symbol",
    "price_currency",
    "price_currency_basis",
    "price_close_basis",
    "price_reconstruction_status",
    "price_factor_set_hash",
    "price_reconstruction_policy_hash",
    "price_availability_rule",
    "valuation_currency",
    "market_cap_currency",
    "shares_outstanding_asof",
    "shares_outstanding_instant_date",
    "shares_outstanding_filed",
    "shares_outstanding_concept",
    "shares_outstanding_accn",
    "shares_outstanding_unit",
    "shares_on_price_basis",
    "share_roll_factor",
    "share_roll_event_count",
    "cash_asof",
    "cash_instant_date",
    "cash_filed",
    "cash_concept",
    "cash_accn",
    "cash_unit",
    "total_debt_asof",
    "total_debt_instant_date",
    "total_debt_filed",
    "total_debt_concept",
    "total_debt_accn",
    "total_debt_unit",
    "revenue_ttm",
    "net_income_ttm",
    "ebitda_ttm",
    "fcf_ttm",
    "diluted_eps_ttm_current",
    "diluted_eps_ttm_prior",
    "eps_growth_ttm_pct",
    "market_cap",
    "enterprise_value",
    "pe_ttm",
    "ev_ebitda",
    "ev_sales",
    "p_fcf",
    "fcf_yield",
    "peg",
    "market_cap_components",
    "valuation_ttm_provenance",
    "valuation_missing_reasons",
)

_TTM_PROV_KEYS = (
    "revenue_ttm",
    "net_income_ttm",
    "ebitda_ttm",
    "fcf_ttm",
    "eps_growth_ttm_pct",
)


def _isna(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and v != v:
        return True
    try:
        return bool(pd.isna(v))
    except Exception:
        return False


def _d(v: Any) -> date | None:
    if _isna(v):
        return None
    if isinstance(v, datetime):
        return v.date()  # pandas Timestamp and datetime both carry time
    if isinstance(v, date):
        return v
    try:
        return pd.to_datetime(v).date()
    except Exception:
        return None


class ValuationInfraError(RuntimeError):
    """Missing market_prices infrastructure or config failure."""


def _price_fields_missing(price_source: str) -> dict[str, Any]:
    return {
        "raw_close_asof": None,
        "price_asof_date": None,
        "price_lag_days": None,
        "price_status": "MISSING",
        "price_source": price_source,
        "price_source_version": None,
        "price_retrieved_at": None,
        "price_provider_symbol": None,
        "price_currency": None,
        "price_currency_basis": None,
        "price_close_basis": None,
        "price_reconstruction_status": None,
        "price_factor_set_hash": None,
        "price_reconstruction_policy_hash": None,
        "price_availability_rule": None,
        "valuation_currency": None,
        "market_cap_currency": None,
    }


def _empty_row() -> dict[str, Any]:
    return {c: None for c in PAYLOAD_COLUMNS}


def _fact_available(
    fact: dict[str, Any],
    price_asof: date,
    close_ts: datetime | None,
    acceptance: dict[str, Any],
) -> bool:
    """Session-anchored availability: TIMESTAMP branch when the fact's
    accn carries acceptance_datetime, else strict filed < session."""
    accn = fact.get("accn")
    accepted = acceptance.get(accn) if accn is not None else None
    if accepted is not None and not _isna(accepted):
        if close_ts is None:
            # cannot evaluate timestamp publicity -> conservative rule
            filed = _d(fact.get("filed"))
            return filed is not None and filed < price_asof
        return accepted <= close_ts
    filed = _d(fact.get("filed"))
    return filed is not None and filed < price_asof


def _uses_timestamp_branch(fact: dict[str, Any], acceptance: dict[str, Any]) -> bool:
    accn = fact.get("accn")
    return accn is not None and not _isna(acceptance.get(accn))


def _select_stock_winner(
    facts: list[dict[str, Any]],
    concept_priority: dict[str, int] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """STOCK precedence: max instant -> max filed -> concept priority ->
    accn; returns (top_precedence_rows, ordered_winners)."""
    if not facts:
        return [], []
    max_instant = max(_d(f["instant_date"]) for f in facts)
    tier = [f for f in facts if _d(f["instant_date"]) == max_instant]
    max_filed = max(_d(f["filed"]) for f in tier)
    tier = [f for f in tier if _d(f["filed"]) == max_filed]
    if concept_priority:
        best_concept = min(
            concept_priority.get(f.get("concept"), len(concept_priority))
            for f in tier
        )
        tier = [
            f for f in tier
            if concept_priority.get(f.get("concept"), len(concept_priority))
            == best_concept
        ]
    tier.sort(key=lambda f: str(f.get("accn") or ""))
    return tier, tier


def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _resolve_share_ambiguity(
    winners: list[dict[str, Any]],
    ticker_class: str | None,
    bindings_by_hash: dict[str, str],
) -> dict[str, Any] | None:
    """Same-precedence distinct values resolve only via complete
    bindings attribution to the ticker's mapped class."""
    distinct = {f["value"] for f in winners}
    if len(distinct) <= 1:
        return winners[0]
    if ticker_class is None:
        return None
    bound: dict[str, str] = {}
    for f in winners:
        cls = bindings_by_hash.get(fact_identity_hash(f))
        if cls is None:
            return None  # partial attribution stays ambiguous
        bound[fact_identity_hash(f)] = cls
    for f in winners:
        if bound[fact_identity_hash(f)] == ticker_class:
            return f
    return None


# ------------------------------------------------------- P38-I3 sec shares
# Filing-level sec_shares_facts carry the member->security-class decode
# that companyfacts drops. Only COMMON-disposition rows may bind a class;
# AGGREGATE (dimensionless ECS) is an issuer total — never class-bound —
# and NON_COMMON/CONVERSION/UNKNOWN rows are acquisition-time exclusions.
# Every row is reshaped onto the normalized-fact keys (accn / filed /
# instant_date) so the session-anchored availability rule and the
# normalized-fact precedence apply unchanged (spec §3.4 + O2).

_ECID_CLASS_LETTER_RE = re.compile(r"-CLASS-([A-Z][0-9]*)$")
_CLASS_ID_RE = re.compile(r"^CLASS_([A-Z][0-9]*)$")


def _economic_class_letter(economic_class_id: Any) -> str | None:
    """Class letter of a governed economic_class_id.

    ``FOX-CLASS-A`` -> ``'A'``; ``ZILLOW-CLASS-C`` -> ``'C'``;
    test-style ``CLASS_A`` -> ``'A'``; ADS/role ids -> None.
    """
    if not isinstance(economic_class_id, str) or not economic_class_id:
        return None
    m = _ECID_CLASS_LETTER_RE.search(economic_class_id)
    if m:
        return m.group(1)
    m = _CLASS_ID_RE.match(economic_class_id)
    return m.group(1) if m else None


def _sec_fact_row(r: dict[str, Any]) -> dict[str, Any] | None:
    """Reshape a sec_shares_facts row onto the fact keys the selection /
    availability machinery consumes; rows that can never bind a class
    are dropped (eligible=FALSE, non-COMMON disposition, no
    member_class). Accepts table-shaped (accession_number, filing_date)
    and fact-shaped (accn, filed) inputs."""
    if r.get("eligible") is False:
        return None
    disp = r.get("member_disposition")
    if not _isna(disp) and disp != "COMMON":
        return None
    mc = r.get("member_class")
    if mc is None or _isna(mc):
        return None
    accn = r.get("accn")
    if _isna(accn):
        accn = r.get("accession_number")
    filed = r.get("filed")
    if _isna(filed):
        filed = r.get("filing_date")
    return {
        "ticker": r.get("ticker"),
        "cik": r.get("cik"),
        "accn": accn,
        "concept": r.get("concept"),
        "unit": r.get("unit"),
        "value": r.get("value"),
        "instant_date": r.get("instant_date"),
        "filed": filed,
        "member_class": mc,
    }


def _sec_class_winners(
    rows: list[dict[str, Any]],
    price_asof: date,
    avail: Any,
) -> dict[str, dict[str, Any]]:
    """member_class -> winning fact under the §3.4 contract.

    Per class: instant_date <= price_asof, shares unit, finite
    non-negative value, session-anchored filing availability
    (filings.acceptance_datetime TIMESTAMP branch when present, else
    strict filed < price_asof), then the existing normalized-fact
    precedence (max instant -> max filed -> dei/CSSO concept priority ->
    accn). Conflicting distinct values at identical precedence fail
    closed — the class stays unbound rather than guessing."""
    by_class: dict[str, list[dict[str, Any]]] = {}
    for f in rows:
        inst = _d(f.get("instant_date"))
        if inst is None or inst > price_asof:
            continue
        if f.get("unit") != "shares":
            continue
        v = f.get("value")
        if not _finite(v) or v < 0:
            continue
        if not avail(f):
            continue
        by_class.setdefault(f["member_class"], []).append(f)
    out: dict[str, dict[str, Any]] = {}
    for mc, pool in by_class.items():
        winners, _ = _select_stock_winner(pool, _SHARES_CONCEPT_PRIORITY)
        if winners and len({f["value"] for f in winners}) == 1:
            out[mc] = winners[0]
    return out


def _sec_universe_conflict(classes: dict[str, Any]) -> bool:
    """True when the member-class universe is internally ambiguous: a
    COMBINED member overlapping standalone class members cannot be
    summed without double-counting the overlapping classes (V-style
    member-granularity drift)."""
    seen: set[str] = set()
    for mc in classes:
        letters = member_class_letters(mc)
        if seen & letters:
            return True
        seen |= letters
    return False


def _sec_issuer_winners(
    members: list[dict[str, Any]],
    sec_by_ticker: dict[str, list[dict[str, Any]]],
    price_asof: date,
    avail: Any,
) -> dict[str, dict[str, Any]]:
    """Issuer-wide member_class winners: union of the governed issuer's
    member tickers' rows (sibling tickers carry the same class facts
    tagged to each listing)."""
    rows: list[dict[str, Any]] = []
    for m in members:
        rows.extend(sec_by_ticker.get(m["ticker"], []))
    return _sec_class_winners(rows, price_asof, avail)


def _sec_single_class_winner(
    *,
    mapping: dict[str, Any] | None,
    members: list[dict[str, Any]],
    sec_classes: dict[str, dict[str, Any]],
    sec_conflict: bool,
    sibling_listed: int,
) -> dict[str, Any] | None:
    """O2 binding for the single-class market-cap path.

    The issuer's proven class universe must reduce to exactly one
    security class the ticker prices:
      - unmapped ticker: exactly one member_class AND no other listed
        ticker on the same CIK (a preferred/ETF sibling must not
        inherit the issuer's common count — binding unprovable);
      - governed single ORDINARY member: exactly one member_class whose
        letter equals the governed class letter.
    Anything else is an unproven binding -> NULL (never a guessed
    count)."""
    if not sec_classes or sec_conflict:
        return None
    if mapping is None:
        if sibling_listed > 1 or len(sec_classes) != 1:
            return None
        return next(iter(sec_classes.values()))
    letter = (
        _economic_class_letter(members[0]["economic_class_id"])
        if members
        else None
    )
    if letter is None or len(sec_classes) != 1:
        return None
    mc, winner = next(iter(sec_classes.items()))
    return winner if member_class_letters(mc) == frozenset({letter}) else None


def _roll_shares(
    base_shares: float,
    instant_date: date,
    price_asof: date,
    events: list[dict[str, Any]],
) -> tuple[Decimal | None, int, list[str], str | None]:
    """Roll the share count onto the price basis through CONFIRMED
    share-unit events in (instant_date, price_asof_date].

    Returns (factor, event_count, lineage_ids, fail_reason)."""
    factor = Decimal("1")
    count = 0
    lineage: list[str] = []
    for ev in sorted(events, key=lambda e: (e["ex_date"], str(e.get("event_lineage_id") or ""))):
        ex = _d(ev.get("ex_date"))
        if ex is None or not (instant_date < ex <= price_asof):
            continue
        count += 1
        lineage.append(str(ev.get("event_lineage_id") or ""))
        cls = ev.get("canonical_event_class")
        status = ev.get("classification_status")
        parse_status = ev.get("factor_parse_status")
        if status != "CONFIRMED" or parse_status == "UNREPRESENTABLE":
            return None, count, lineage, "UNPROVEN_EVENT"
        if cls in _DEFINITIONAL_SHARE_FACTOR_CLASSES:
            f = ev.get("capital_adjustment_factor_decimal")
            if f is None or _isna(f):
                return None, count, lineage, "MISSING_SHARE_FACTOR"
            factor *= Decimal(str(f))
        elif cls == "SPINOFF_DISTRIBUTION":
            # does not change the parent's share count
            continue
        else:
            # STOCK_DISTRIBUTION / OTHER / unqualified classes require a
            # persisted CONFIRMED share_count_factor
            sf = ev.get("share_count_factor")
            if (
                ev.get("share_factor_status") != "CONFIRMED"
                or sf is None
                or _isna(sf)
            ):
                return None, count, lineage, "MISSING_SHARE_FACTOR"
            factor *= Decimal(str(sf))
    return factor, count, lineage, None


def compute_valuation(
    db: Any,
    analysis_date: date,
    price_source: str,
    *,
    max_price_lag_days: int | None = None,
    exchange_calendar: str = "XNYS",
    price_store: Any | None = None,
    facts: pd.DataFrame | None = None,
    sec_shares_facts: pd.DataFrame | Iterable[dict[str, Any]] | None = None,
    events_by_ticker: dict[str, list[dict[str, Any]]] | None = None,
    class_map: dict[str, dict[str, Any]] | None = None,
    issuers: dict[str, list[dict[str, Any]]] | None = None,
    bindings: list[dict[str, Any]] | None = None,
    adjudications: Any | None = None,
    tickers: Iterable[str] | None = None,
) -> pd.DataFrame:
    """Absolute valuation for every companies ticker at analysis_date."""
    if price_store is None:
        from ..marketdata.store import MarketPriceStore

        price_store = MarketPriceStore(db, price_source)
    # market_prices infra check
    try:
        db.execute("SELECT 1 FROM market_prices LIMIT 1")
    except Exception as exc:
        raise ValuationInfraError(
            "valuation requires market_prices; run `prices` first "
            f"(missing market_prices table: {exc})"
        ) from exc

    if max_price_lag_days is None:
        max_price_lag_days = 7

    D = analysis_date

    companies = db.query_df("SELECT ticker, cik FROM companies")
    ticker_to_cik = {r["ticker"]: r["cik"] for r in companies.to_dict("records")}
    cik_to_tickers: dict[str, set[str]] = {}
    for _r in companies.to_dict("records"):
        cik_to_tickers.setdefault(str(_r["cik"]), set()).add(_r["ticker"])
    subset = tickers is not None
    if subset:
        want = set(tickers)
        companies = companies[companies["ticker"].isin(want)]
    tickers = list(companies["ticker"])

    # Governance loads are hoisted ahead of the batch stage: a subset
    # call needs class_map/issuers to size the member-ticker union.
    if class_map is None:
        try:
            class_map = current_class_map(db)
            issuers = issuer_classes_by_issuer(db)
            bindings = current_bindings(db)
        except Exception:
            class_map, issuers, bindings = {}, {}, []
    bindings_by_hash = {
        b["fact_identity_hash"]: b["economic_class_id"] for b in (bindings or [])
    }

    # --- subset load bound --------------------------------------------
    # Drain calls arrive with a small ticker set; batch loads stay set-
    # based but are bounded to the member-ticker union: resolved tickers
    # plus every class sibling the multi-class legs read through
    # by_ticker_metric / sec_by_ticker / events_by_ticker.
    _ft: list[str] = []
    _tph = ""
    if subset:
        _filter = set(tickers)
        for _t in tickers:
            _map = (class_map or {}).get(_t)
            if _map is None:
                continue
            for _m in (issuers or {}).get(_map["issuer_key"], []):
                if _m.get("ticker") is not None:
                    _filter.add(_m["ticker"])
        _ft = sorted(_filter)
        _tph = (
            " AND ticker IN (" + ", ".join("?" * len(_ft)) + ")"
            if _ft
            else " AND 1=0"
        )

    # --- batch fact load (no per-ticker queries) ----------------------
    needed = STOCK_METRICS + FLOW_METRICS
    if facts is None:
        ph = ", ".join("?" * len(needed))
        facts = db.query_df(
            f"SELECT ticker, metric_name, concept, unit, value, start_date, "
            f"end_date, instant_date, fy, fp, form, filed, frame, accn, cik "
            f"FROM normalized_facts WHERE metric_name IN ({ph}){_tph}",
            list(needed) + _ft,
        )
    _FACT_COLS = [
        "ticker", "metric_name", "concept", "unit", "value", "start_date",
        "end_date", "instant_date", "fy", "fp", "form", "filed", "frame",
        "accn", "cik",
    ]
    if facts.empty:
        facts = pd.DataFrame(columns=_FACT_COLS)
    for c in _FACT_COLS:
        if c not in facts.columns:
            facts = facts.assign(**{c: None})
    if "taxonomy" not in facts.columns:
        # normalized_facts stores prefixed concepts (dei:X); taxonomy is
        # the prefix for fact-identity hashing
        facts = facts.assign(
            taxonomy=facts["concept"].map(
                lambda c: str(c).split(":", 1)[0]
                if isinstance(c, str) and ":" in c
                else None
            )
        )

    # --- P38-I3: filing-level sec_shares_facts (member-class bound) ---
    # Recovery channel for the member-dimensioned ECS/CSSO facts that
    # companyfacts drops; they feed the market_cap chain only through
    # the O2 class-binding rules below.
    if sec_shares_facts is None:
        try:
            sec_shares_facts = db.query_df(
                "SELECT ticker, cik, accession_number AS accn, concept, "
                "unit, value, instant_date, filing_date AS filed, "
                "member_class FROM sec_shares_facts "
                "WHERE eligible AND member_disposition = 'COMMON' "
                "AND unit = 'shares'" + _tph,
                _ft,
            )
        except Exception:
            sec_shares_facts = pd.DataFrame()
    _sec_rows: list[dict[str, Any]] = []
    if sec_shares_facts is not None:
        _records = (
            sec_shares_facts.to_dict("records")
            if hasattr(sec_shares_facts, "to_dict")
            else list(sec_shares_facts)
        )
        for _r in _records:
            fr = _sec_fact_row(_r)
            if fr is not None:
                _sec_rows.append(fr)
    sec_by_ticker: dict[str, list[dict[str, Any]]] = {}
    for _r in _sec_rows:
        sec_by_ticker.setdefault(_r["ticker"], []).append(_r)

    # accn -> acceptance_datetime for the TIMESTAMP branch
    accns = facts["accn"].dropna().unique().tolist() if not facts.empty else []
    accns += [r["accn"] for r in _sec_rows if r.get("accn") is not None]
    accns = sorted(set(accns))
    acceptance: dict[str, Any] = {}
    if accns:
        ph = ", ".join("?" * len(accns))
        try:
            acc_df = db.query_df(
                f"SELECT accession_number, acceptance_datetime FROM filings "
                f"WHERE accession_number IN ({ph})",
                accns,
            )
            for _, r in acc_df.iterrows():
                ts = r["acceptance_datetime"]
                if _isna(ts):
                    continue
                t = pd.to_datetime(ts)
                if t.tzinfo is None:
                    t = t.tz_localize("UTC")
                acceptance[r["accession_number"]] = t.to_pydatetime()
        except Exception:
            acceptance = {}

    if events_by_ticker is None:
        events_by_ticker = {}
        for r in db.query_df(
            "SELECT * FROM market_corporate_actions WHERE source = ?" + _tph,
            [price_source] + _ft,
        ).to_dict("records"):
            events_by_ticker.setdefault(r["ticker"], []).append(r)

    # curated fact adjudications keyed by fact_identity_hash — PIT-
    # applied per price_asof session downstream
    if adjudications is None:
        try:
            adj_by_hash = all_adjudications(db)
        except Exception:
            adj_by_hash = {}
    elif isinstance(adjudications, dict):
        adj_by_hash = adjudications
    else:
        adj_by_hash = {}
        for a in adjudications:
            adj_by_hash.setdefault(a["fact_identity_hash"], []).append(a)

    # facts grouped per ticker
    facts = facts.copy()
    facts["filed_d"] = facts["filed"].map(_d)
    facts["instant_d"] = facts["instant_date"].map(_d)
    facts["end_d"] = facts["end_date"].map(_d)
    by_ticker_metric: dict[str, dict[str, list[dict]]] = {}
    for t, grp in facts.groupby("ticker"):
        by_ticker_metric[t] = {
            m: g.to_dict("records") for m, g in grp.groupby("metric_name")
        }

    # --- batch PIT price rows (one set-based query) -----------------
    # Latest market_prices row per ticker at price_date <= D for the
    # canonical source — identical row selection to price_row_asof; a
    # missing ticker yields the same None downstream. The fetch set
    # covers every companies ticker plus issuer component classes
    # (multi-class market-cap legs price through the same lookup).
    # Injected stores without the batch method keep the per-ticker
    # path so the test seam is unchanged.
    if hasattr(price_store, "price_rows_asof"):
        if subset:
            _want = set(_filter)
        else:
            _want = set(tickers)
            for _members in (issuers or {}).values():
                for _m in _members:
                    if _m.get("ticker") is not None:
                        _want.add(_m["ticker"])
        _price_row = price_store.price_rows_asof(
            sorted(_want), D, price_source
        ).get
    else:
        def _price_row(t: str) -> dict[str, Any] | None:
            return price_store.price_row_asof(t, D, price_source)

    rows: list[dict[str, Any]] = []
    for ticker in tickers:
        rec = _empty_row()
        rec["valuation_evaluated"] = True
        ticker_facts = by_ticker_metric.get(ticker, {})

        # ---------------- price selection ---------------------------
        price_row = _price_row(ticker)
        reasons: dict[str, str] = {}
        price_asof: date | None = None
        price_currency: str | None = None
        price_ok = False
        currency_ok = False
        stale = False
        if price_row is None:
            rec.update(_price_fields_missing(price_source))
            for m in R.METRIC_NAMES:
                reasons[m] = R.MISSING_PRICE
        else:
            price_asof = _d(price_row.get("price_date"))
            rec["price_asof_date"] = price_asof
            rec["price_lag_days"] = (D - price_asof).days
            rec["price_source"] = price_source
            rec["price_source_version"] = price_row.get("provider_version")
            rec["price_retrieved_at"] = price_row.get("retrieved_at")
            rec["price_provider_symbol"] = price_row.get("provider_symbol") or ticker
            rec["price_close_basis"] = price_row.get("close_basis")
            rec["price_reconstruction_status"] = price_row.get(
                "reconstruction_status"
            )
            rec["price_factor_set_hash"] = price_row.get("factor_set_hash")
            rec["price_reconstruction_policy_hash"] = price_row.get(
                "reconstruction_policy_hash"
            )
            price_currency = (
                None if _isna(price_row.get("price_currency"))
                else price_row.get("price_currency")
            )
            if price_currency is not None:
                rec["price_currency"] = price_currency
                rec["price_currency_basis"] = "ROW"
                rec["valuation_currency"] = price_currency

            # reconstruction state matrix (fail fast on violations)
            cb = price_row.get("close_basis")
            rs = price_row.get("reconstruction_status")
            close = price_row.get("close")
            if cb == "RECONSTRUCTED_RAW":
                if _isna(rs):
                    raise ValuationInputError(
                        f"{ticker}@{price_asof}: RECONSTRUCTED_RAW row "
                        "with NULL reconstruction_status"
                    )
                if rs == "VALID" and (
                    _isna(close)
                    or _isna(rec["price_factor_set_hash"])
                    or _isna(rec["price_reconstruction_policy_hash"])
                ):
                    raise ValuationInputError(
                        f"{ticker}@{price_asof}: VALID reconstruction "
                        "row missing close/hash chain"
                    )
                if rs == "UNAVAILABLE" and not _isna(close):
                    raise ValuationInputError(
                        f"{ticker}@{price_asof}: UNAVAILABLE row with "
                        "non-NULL close"
                    )
            elif cb == "RAW":
                if not _isna(rs) and rs != "NOT_REQUIRED":
                    raise ValuationInputError(
                        f"{ticker}@{price_asof}: RAW row with "
                        f"reconstruction_status={rs!r}"
                    )
            else:
                raise ValuationInputError(
                    f"{ticker}@{price_asof}: unknown close_basis {cb!r}"
                )

            stale = rec["price_lag_days"] > max_price_lag_days
            if stale:
                rec["price_status"] = "STALE"
                rec["raw_close_asof"] = (
                    None if _isna(close) else float(close)
                )
                for m in R.METRIC_NAMES:
                    reasons[m] = R.STALE_PRICE
            else:
                rec["price_status"] = "OK"
                rec["raw_close_asof"] = (
                    None if _isna(close) else float(close)
                )
                if rs == "UNAVAILABLE":
                    for m in R.METRIC_NAMES:
                        reasons[m] = R.RECONSTRUCTION_UNAVAILABLE
                else:
                    price_ok = True
                    currency_ok = price_currency is not None
                    if not currency_ok:
                        for m in R.METRIC_NAMES:
                            reasons[m] = R.INCOMPATIBLE_CURRENCY

        # ---------------- operand selection -------------------------
        operand_error: str | None = None
        share_selection: dict[str, Any] | None = None
        stock_selections: dict[str, dict[str, Any] | None] = {}
        stock_exists_foreign: dict[str, bool] = {}
        flow_facts: dict[str, list[dict[str, Any]]] = {}
        flow_exists_foreign: dict[str, bool] = {}
        eps_facts: list[dict[str, Any]] = []
        eps_exists_foreign = False
        used_timestamp = False
        share_roll: tuple[Decimal | None, int, list[str], str | None] = (
            Decimal("1"), 0, [], None
        )

        if price_ok:
            close_ts = session_close(price_asof, exchange_calendar)

            def _avail(f: dict[str, Any]) -> bool:
                nonlocal used_timestamp
                if _uses_timestamp_branch(f, acceptance):
                    used_timestamp = True
                return _fact_available(f, price_asof, close_ts, acceptance)

            # STOCK facts: instant <= price_asof + session rule
            for metric in STOCK_METRICS:
                pool = [
                    f for f in ticker_facts.get(metric, [])
                    if f["instant_d"] is not None
                    and f["instant_d"] <= price_asof
                    and _avail(f)
                ]
                if metric == "shares_outstanding":
                    eligible = [f for f in pool if f.get("unit") == "shares"]
                    stock_exists_foreign[metric] = bool(
                        pool and not eligible
                    )
                else:
                    eligible = [
                        f for f in pool
                        if price_currency is not None
                        and f.get("unit") == price_currency
                    ]
                    stock_exists_foreign[metric] = bool(
                        pool and not eligible
                        and any(
                            isinstance(f.get("unit"), str)
                            and "/" not in str(f["unit"])
                            and f["unit"] != "shares"
                            for f in pool
                        )
                    )
                winners, _ = _select_stock_winner(
                    eligible,
                    _SHARES_CONCEPT_PRIORITY if metric == "shares_outstanding" else None,
                )
                if metric == "shares_outstanding":
                    if winners:
                        mapping = (class_map or {}).get(ticker)
                        cls = mapping["economic_class_id"] if mapping else None
                        winner = _resolve_share_ambiguity(
                            winners, cls, bindings_by_hash
                        )
                        share_selection = winner
                        if winner is None:
                            operand_error = "SHARE_AMBIGUITY"
                    stock_selections[metric] = share_selection
                else:
                    if winners:
                        distinct = {f["value"] for f in winners}
                        if len(distinct) > 1:
                            raise ValuationInputError(
                                f"{ticker}: {metric} conflicting values at "
                                "identical precedence"
                            )
                        stock_selections[metric] = winners[0]
                    else:
                        stock_selections[metric] = None

            # FLOW facts: end_date <= D + session rule + unit filter
            for metric in FLOW_METRICS:
                pool = [
                    f for f in ticker_facts.get(metric, [])
                    if f["end_d"] is not None
                    and f["end_d"] <= D
                    and _avail(f)
                ]
                if metric == "eps_diluted":
                    need = (
                        f"{price_currency}/shares" if price_currency else None
                    )
                    elig = [f for f in pool if need and f.get("unit") == need]
                    eps_facts = elig
                    eps_exists_foreign = bool(
                        pool and not elig
                        and any(str(f.get("unit") or "").endswith("/shares") for f in pool)
                    )
                else:
                    elig = [
                        f for f in pool
                        if price_currency is not None
                        and f.get("unit") == price_currency
                    ]
                    flow_facts[metric] = elig
                    flow_exists_foreign[metric] = bool(
                        pool and not elig
                        and any(
                            isinstance(f.get("unit"), str)
                            and "/" not in str(f["unit"])
                            and str(f.get("unit")) != "shares"
                            for f in pool
                        )
                    )

            # curated fact adjudications — PIT-gated dispositions.
            # EXCLUDE removes the fact from the metric pool entirely;
            # ROLE_OVERRIDE keeps the fact for audit but marks it for
            # exclusion from the four-quarter grid (source fy/fp/end
            # identity never rewritten). Unadjudicated equal-precedence
            # conflicts still raise.
            adjudicated: list[dict[str, Any]] = []
            if adj_by_hash:

                def _apply_adj(pool: list[dict]) -> list[dict]:
                    kept = []
                    for f in pool:
                        adj = applicable_adjudication(
                            adj_by_hash.get(fact_identity_hash(f)),
                            price_asof,
                            close_ts,
                        )
                        if adj is None:
                            kept.append(f)
                            continue
                        if adj["action"] == ADJ_ACTION_EXCLUDE:
                            adjudicated.append({"fact": f, "adjudication": adj})
                            continue
                        f2 = dict(f)
                        f2["_adjudicated_role"] = adj["role_override"]
                        adjudicated.append({"fact": f2, "adjudication": adj})
                        kept.append(f2)
                    return kept

                for m in list(flow_facts):
                    flow_facts[m] = _apply_adj(flow_facts[m])
                eps_facts = _apply_adj(eps_facts)

            # --- P38-I3: member-class-bound SEC shares resolution -----
            # PIT + normalized precedence per member_class; AGGREGATE /
            # NON_COMMON rows never reach this pool. Class binding is
            # proven only per the O2 rules applied in the market_cap
            # block (single-class issuer, governed same-session
            # multi-class sum, or ADR underlying); anything else is an
            # unproven binding -> NULL + MISSING_DENOMINATOR.
            sec_classes = _sec_class_winners(
                sec_by_ticker.get(ticker, []), price_asof, _avail
            )
            sec_conflict = _sec_universe_conflict(sec_classes)

            rec["price_availability_rule"] = (
                "TIMESTAMP" if used_timestamp else "CONSERVATIVE_DATE"
            )

            # shares provenance + roll-forward
            if share_selection is not None:
                rec["shares_outstanding_asof"] = share_selection["value"]
                if not _finite(share_selection["value"]):
                    raise ValuationInputError(
                        f"{ticker}: shares_outstanding winner value corrupt"
                    )
                rec["shares_outstanding_instant_date"] = _d(
                    share_selection["instant_date"]
                )
                rec["shares_outstanding_filed"] = _d(share_selection["filed"])
                rec["shares_outstanding_concept"] = share_selection["concept"]
                rec["shares_outstanding_accn"] = share_selection["accn"]
                rec["shares_outstanding_unit"] = share_selection["unit"]
                share_roll = _roll_shares(
                    float(share_selection["value"]),
                    rec["shares_outstanding_instant_date"],
                    price_asof,
                    events_by_ticker.get(ticker, []),
                )
                if share_roll[0] is not None:
                    rec["share_roll_factor"] = float(share_roll[0])
                    rec["share_roll_event_count"] = share_roll[1]
                    rec["shares_on_price_basis"] = float(
                        Decimal(str(share_selection["value"])) * share_roll[0]
                    )
                else:
                    rec["share_roll_event_count"] = share_roll[1]
            for metric in ("cash", "total_debt"):
                w = stock_selections.get(metric)
                if w is not None:
                    if not _finite(w["value"]):
                        raise ValuationInputError(
                            f"{ticker}: {metric} winner value corrupt"
                        )
                    rec[f"{metric}_asof"] = float(w["value"])
                    rec[f"{metric}_instant_date"] = _d(w["instant_date"])
                    rec[f"{metric}_filed"] = _d(w["filed"])
                    rec[f"{metric}_concept"] = w["concept"]
                    rec[f"{metric}_accn"] = w["accn"]
                    rec[f"{metric}_unit"] = w["unit"]

        # ---------------- issuer-level market cap ---------------------
        market_cap: float | None = None
        cap_reason: str | None = None
        components: list[dict[str, Any]] | None = None
        if price_ok:
            if operand_error == "SHARE_AMBIGUITY":
                cap_reason = R.MISSING_DENOMINATOR
            elif share_roll[0] is None and share_selection is not None:
                cap_reason = R.MISSING_DENOMINATOR
            elif (
                share_selection is None
                and operand_error is None
                and not sec_classes
            ):
                cap_reason = R.MISSING_DENOMINATOR
            elif not currency_ok:
                cap_reason = R.INCOMPATIBLE_CURRENCY
            else:
                mapping = (class_map or {}).get(ticker)
                members = (
                    (issuers or {}).get(mapping["issuer_key"], [])
                    if mapping is not None
                    else []
                )
                if mapping is None or (
                    mapping["instrument_role"] == "ORDINARY"
                    and len(members) == 1
                ):
                    # -------------- single-class issuer ---------------
                    if share_selection is not None:
                        market_cap = float(
                            Decimal(str(rec["raw_close_asof"]))
                            * Decimal(str(rec["shares_on_price_basis"]))
                        )
                        rec["market_cap_currency"] = price_currency
                    else:
                        # P38-I3: class-bound count from sec_shares_facts.
                        # O2: only a proven single-class binding may feed
                        # the listed price — anything else stays NULL.
                        winner = _sec_single_class_winner(
                            mapping=mapping,
                            members=members,
                            sec_classes=sec_classes,
                            sec_conflict=sec_conflict,
                            sibling_listed=len(
                                cik_to_tickers.get(
                                    str(ticker_to_cik.get(ticker)),
                                    {ticker},
                                )
                            ),
                        )
                        if winner is None:
                            cap_reason = R.MISSING_DENOMINATOR
                        else:
                            s_roll = _roll_shares(
                                float(winner["value"]),
                                _d(winner["instant_date"]),
                                price_asof,
                                events_by_ticker.get(ticker, []),
                            )
                            if s_roll[0] is None:
                                cap_reason = R.MISSING_DENOMINATOR
                            else:
                                basis = Decimal(str(winner["value"])) * s_roll[0]
                                rec["shares_outstanding_asof"] = winner["value"]
                                rec["shares_outstanding_instant_date"] = _d(
                                    winner["instant_date"]
                                )
                                rec["shares_outstanding_filed"] = _d(
                                    winner["filed"]
                                )
                                rec["shares_outstanding_concept"] = winner[
                                    "concept"
                                ]
                                rec["shares_outstanding_accn"] = winner["accn"]
                                rec["shares_outstanding_unit"] = winner["unit"]
                                rec["share_roll_factor"] = float(s_roll[0])
                                rec["share_roll_event_count"] = s_roll[1]
                                rec["shares_on_price_basis"] = float(basis)
                                market_cap = float(
                                    Decimal(str(rec["raw_close_asof"])) * basis
                                )
                                rec["market_cap_currency"] = price_currency
                elif mapping["instrument_role"] == "ADR":
                    ratio = applicable_adr_ratio(
                        db, ticker, price_asof, close_ts
                    )
                    if ratio is None:
                        cap_reason = R.MISSING_DENOMINATOR
                    else:
                        basis_dec: Decimal | None = None
                        adr_legs: list[dict[str, Any]] = []
                        if share_selection is not None:
                            basis_dec = Decimal(
                                str(rec["shares_on_price_basis"])
                            )
                        elif sec_classes and not sec_conflict:
                            # P38-I3: the ADR substitutes for the issuer's
                            # ordinary share capital — the underlying count
                            # is the sum of every common member_class on the
                            # cover-page set (the dimensionless-ECS total
                            # the concept defines), each rolled onto the
                            # price basis through CONFIRMED events.
                            total = Decimal("0")
                            roll_events = 0
                            ok = True
                            for mc, w in sorted(sec_classes.items()):
                                rl = _roll_shares(
                                    float(w["value"]),
                                    _d(w["instant_date"]),
                                    price_asof,
                                    events_by_ticker.get(ticker, []),
                                )
                                if rl[0] is None:
                                    ok = False
                                    break
                                roll_events += rl[1]
                                sh = Decimal(str(w["value"])) * rl[0]
                                total += sh
                                adr_legs.append(
                                    {
                                        "member_class": mc,
                                        "shares": float(w["value"]),
                                        "rolled_shares": float(sh),
                                        "instant_date": str(
                                            _d(w["instant_date"])
                                        ),
                                        "accn": w.get("accn"),
                                    }
                                )
                            if ok:
                                basis_dec = total
                                rec["shares_on_price_basis"] = float(total)
                                rec["share_roll_event_count"] = roll_events
                        if basis_dec is None:
                            cap_reason = R.MISSING_DENOMINATOR
                        else:
                            r = Decimal(str(ratio["ratio"]))
                            market_cap = float(
                                Decimal(str(rec["raw_close_asof"]))
                                * basis_dec
                                / r
                            )
                            leg = {
                                "class_ticker": ticker,
                                "economic_class_id": mapping["economic_class_id"],
                                "role": "ADR",
                                "price": float(rec["raw_close_asof"]),
                                "shares": float(basis_dec),
                                "currency": price_currency,
                                "adr_ratio": float(r),
                                "adr_effective_date": str(ratio["effective_date"]),
                            }
                            if adr_legs:
                                leg["shares_source"] = "sec_shares_facts"
                                leg["share_legs"] = adr_legs
                            components = [leg]
                            rec["market_cap_currency"] = price_currency
                else:
                    # multi-class ordinary issuer: sum over component
                    # classes — every class priced on the SAME session.
                    issuer_sec = _sec_issuer_winners(
                        members, sec_by_ticker, price_asof, _avail
                    )
                    issuer_conflict = _sec_universe_conflict(issuer_sec)
                    governed_letters = {
                        m["economic_class_id"]: _economic_class_letter(
                            m["economic_class_id"]
                        )
                        for m in members
                    }
                    letter_set = {
                        l for l in governed_letters.values() if l is not None
                    }
                    comp_list: list[dict[str, Any]] = []
                    cap_sum = Decimal("0")
                    failed: str | None = None
                    if issuer_conflict:
                        failed = R.MISSING_DENOMINATOR
                    else:
                        # O2 completeness: every disclosed member_class must
                        # bind exactly one governed class letter — a generic
                        # member (COMMON/ORDINARY) or an ungoverned letter is
                        # an economically relevant class with no priced
                        # listing -> the issuer sum is unproven.
                        for mc in issuer_sec:
                            letters = member_class_letters(mc)
                            if len(letters) != 1 or not letters <= letter_set:
                                failed = R.MISSING_DENOMINATOR
                                break
                    if failed is None:
                        for m in members:
                            c_ticker = m["ticker"]
                            prow = (
                                _price_row(c_ticker)
                                if c_ticker != ticker
                                else price_row
                            )
                            if (
                                prow is None
                                or _d(prow.get("price_date")) != price_asof
                                or _isna(prow.get("close"))
                            ):
                                failed = R.MISSING_DENOMINATOR
                                break
                            pcur = None if _isna(prow.get("price_currency")) else prow["price_currency"]
                            if pcur != price_currency:
                                failed = R.INCOMPATIBLE_CURRENCY
                                break
                            # per-class share count: a fact PROVABLY bound to
                            # this leg's class — a curated fact binding or a
                            # member->class decode match. An unbound
                            # dimensionless fact can never serve a specific
                            # class leg (Q4: the FOX/FOXA shares=1.0 defect —
                            # one undifferentiated fact bound to two classes).
                            c_facts = [
                                f for f in by_ticker_metric.get(c_ticker, {}).get(
                                    "shares_outstanding", []
                                )
                                if f["instant_d"] is not None
                                and f["instant_d"] <= price_asof
                                and f.get("unit") == "shares"
                                and _avail(f)
                            ]
                            winners, _ = _select_stock_winner(
                                c_facts, _SHARES_CONCEPT_PRIORITY
                            )
                            bound_fact = (
                                _resolve_share_ambiguity(
                                    winners,
                                    m["economic_class_id"],
                                    bindings_by_hash,
                                )
                                if winners
                                else None
                            )
                            if bound_fact is not None and (
                                bindings_by_hash.get(
                                    fact_identity_hash(bound_fact)
                                )
                                != m["economic_class_id"]
                            ):
                                bound_fact = None
                            bound_source = "normalized_facts"
                            bound_member: str | None = None
                            if bound_fact is None:
                                letter = governed_letters[
                                    m["economic_class_id"]
                                ]
                                if letter is not None:
                                    for mc, w in issuer_sec.items():
                                        if member_class_letters(
                                            mc
                                        ) == frozenset({letter}):
                                            bound_fact = w
                                            bound_member = mc
                                            bound_source = "sec_shares_facts"
                                            break
                            if bound_fact is None:
                                failed = R.MISSING_DENOMINATOR
                                break
                            c_roll = _roll_shares(
                                float(bound_fact["value"]),
                                _d(bound_fact["instant_date"]),
                                price_asof,
                                events_by_ticker.get(c_ticker, []),
                            )
                            if c_roll[0] is None:
                                failed = R.MISSING_DENOMINATOR
                                break
                            c_shares = Decimal(str(bound_fact["value"])) * c_roll[0]
                            leg: dict[str, Any] = {
                                "class_ticker": c_ticker,
                                "economic_class_id": m["economic_class_id"],
                                "role": m["instrument_role"],
                                "price": float(prow["close"]),
                                "shares": float(c_shares),
                                "currency": pcur,
                                "shares_source": bound_source,
                            }
                            if bound_member is not None:
                                leg["member_class"] = bound_member
                                leg["fact_accn"] = bound_fact.get("accn")
                            comp_list.append(leg)
                            cap_sum += Decimal(str(prow["close"])) * c_shares
                    if failed is not None:
                        cap_reason = failed
                    else:
                        market_cap = float(cap_sum)
                        components = comp_list
                        rec["market_cap_currency"] = price_currency

        if price_ok:
            rec["market_cap"] = market_cap
            if market_cap is None and cap_reason is None and not currency_ok:
                cap_reason = R.INCOMPATIBLE_CURRENCY
            if components:
                rec["market_cap_components"] = canonical_json(components)

        # ---------------- TTM denominators ----------------------------
        ttm_prov: dict[str, Any] = {k: {"value": None} for k in _TTM_PROV_KEYS}
        denominators: dict[str, float | None] = {}
        den_reasons: dict[str, str] = {}
        if price_ok:
            issuer_fyes = issuer_fye_dates(
                [
                    f
                    for lst in flow_facts.values()
                    for f in lst
                    if not f.get("_adjudicated_role")
                ]
                + [f for f in eps_facts if not f.get("_adjudicated_role")]
            )

            def _simple_ttm(metric: str) -> tuple[float | None, list | None, Any]:
                qs = build_canonical_quarters(
                    metric, flow_facts.get(metric, []), fyes=issuer_fyes
                )
                window = ttm_window(qs)
                if window is None:
                    return None, None, qs
                return sum(q.value for q in window), window, qs

            for metric, key in (
                ("revenue", "revenue_ttm"),
                ("net_income", "net_income_ttm"),
            ):
                val, window, _ = _simple_ttm(metric)
                if val is None:
                    den_reasons[key] = (
                        R.INCOMPATIBLE_CURRENCY
                        if flow_exists_foreign.get(metric)
                        else R.MISSING_DENOMINATOR
                    )
                else:
                    if not _finite(val):
                        raise ValuationComputationError(f"{key} non-finite")
                    denominators[key] = val
                    ttm_prov[key] = {
                        "value": val,
                        "period_end": str(window[-1].end_date),
                        "quarters": [f"{q.fy}{q.fp}" for q in window],
                        "constituents": [c for q in window for c in q.constituents],
                    }

            for pair, key in (
                (("operating_income", "depreciation_amortization"), "ebitda_ttm"),
                (("operating_cash_flow", "capital_expenditure"), "fcf_ttm"),
            ):
                qa = build_canonical_quarters(pair[0], flow_facts.get(pair[0], []), fyes=issuer_fyes)
                qb = build_canonical_quarters(pair[1], flow_facts.get(pair[1], []), fyes=issuer_fyes)
                wa, wb = ttm_window(qa), ttm_window(qb)
                comp_prov: dict[str, Any] = {}
                if wa is not None:
                    comp_prov[pair[0]] = {
                        "value": sum(q.value for q in wa),
                        "constituents": [c for q in wa for c in q.constituents],
                    }
                if wb is not None:
                    comp_prov[pair[1]] = {
                        "value": sum(q.value for q in wb),
                        "constituents": [c for q in wb for c in q.constituents],
                    }
                aligned = (
                    wa is not None and wb is not None
                    and [q.identity for q in wa] == [q.identity for q in wb]
                )
                foreign = (
                    flow_exists_foreign.get(pair[0])
                    or flow_exists_foreign.get(pair[1])
                )
                if not aligned:
                    den_reasons[key] = (
                        R.INCOMPATIBLE_CURRENCY if foreign else R.MISSING_DENOMINATOR
                    )
                    ttm_prov[key] = {"value": None, **({"components": comp_prov} if comp_prov else {})}
                else:
                    if key == "ebitda_ttm":
                        val = sum(q.value for q in wa) + sum(q.value for q in wb)
                    else:
                        val = sum(q.value for q in wa) - sum(q.value for q in wb)
                    if not _finite(val):
                        raise ValuationComputationError(f"{key} non-finite")
                    denominators[key] = val
                    ttm_prov[key] = {
                        "value": val,
                        "quarter_set": [f"{q.fy}{q.fp}" for q in wa],
                        "components": comp_prov,
                    }

            # EPS current/prior for PEG
            eps_q = build_canonical_quarters("diluted_eps", eps_facts, fyes=issuer_fyes)
            eps_window = ttm_window(eps_q)
            eps_cur = eps_prior = None
            if eps_window is not None:
                eps_cur = sum(q.value for q in eps_window)
                prior_qs = []
                for q in eps_window:
                    pq = eps_q.get((q.fy - 1, q.fp))
                    if pq is None:
                        prior_qs = None
                        break
                    prior_qs.append(pq)
                if prior_qs is not None:
                    eps_prior = sum(q.value for q in prior_qs)
            denominators["diluted_eps_ttm_current"] = eps_cur
            denominators["diluted_eps_ttm_prior"] = eps_prior
            if eps_cur is None or eps_prior is None:
                den_reasons["eps_growth_ttm_pct"] = (
                    R.INCOMPATIBLE_CURRENCY
                    if eps_exists_foreign
                    else R.MISSING_DENOMINATOR
                )
            elif eps_prior <= 0 or eps_cur <= 0:
                denominators["eps_growth_ttm_pct"] = None
                den_reasons["eps_growth_ttm_pct"] = R.NON_POSITIVE_DENOMINATOR
            else:
                growth = 100.0 * (eps_cur / eps_prior - 1.0)
                if not _finite(growth):
                    raise ValuationComputationError("eps_growth non-finite")
                denominators["eps_growth_ttm_pct"] = growth
                ttm_prov["eps_growth_ttm_pct"] = {
                    "value": growth,
                    "current": {
                        "value": eps_cur,
                        "quarters": [f"{q.fy}{q.fp}" for q in eps_window],
                        "constituents": [c for q in eps_window for c in q.constituents],
                    },
                    "prior": {
                        "value": eps_prior,
                        "quarters": [
                            f"{eps_q[(q.fy - 1, q.fp)].fy}{eps_q[(q.fy - 1, q.fp)].fp}"
                            for q in eps_window
                            if (q.fy - 1, q.fp) in eps_q
                        ],
                        "constituents": [
                            c
                            for q in eps_window
                            for c in eps_q[(q.fy - 1, q.fp)].constituents
                        ]
                        if all((q.fy - 1, q.fp) in eps_q for q in eps_window)
                        else [],
                    },
                }
            if denominators["diluted_eps_ttm_current"] is not None:
                rec["diluted_eps_ttm_current"] = denominators["diluted_eps_ttm_current"]
            if denominators["diluted_eps_ttm_prior"] is not None:
                rec["diluted_eps_ttm_prior"] = denominators["diluted_eps_ttm_prior"]
            if denominators.get("eps_growth_ttm_pct") is not None:
                rec["eps_growth_ttm_pct"] = denominators["eps_growth_ttm_pct"]

            for k in ("revenue_ttm", "net_income_ttm", "ebitda_ttm", "fcf_ttm"):
                if denominators.get(k) is not None:
                    rec[k] = denominators[k]

        # ---------------- the eight metrics ---------------------------
        if price_ok:
            # market_cap
            if market_cap is None:
                reasons["market_cap"] = cap_reason or R.MISSING_DENOMINATOR
            # enterprise_value
            if market_cap is None:
                reasons["enterprise_value"] = reasons["market_cap"]
            elif rec.get("cash_asof") is None or rec.get("total_debt_asof") is None:
                reasons["enterprise_value"] = (
                    R.INCOMPATIBLE_CURRENCY
                    if (
                        stock_exists_foreign.get("cash")
                        or stock_exists_foreign.get("total_debt")
                    )
                    else R.MISSING_DENOMINATOR
                )
            else:
                ev = market_cap + rec["total_debt_asof"] - rec["cash_asof"]
                if not _finite(ev):
                    raise ValuationComputationError("enterprise_value non-finite")
                rec["enterprise_value"] = ev
            ev_val = rec.get("enterprise_value")

            def _ratio(key: str, num: float | None, num_reason: str,
                       den: float | None, den_key: str) -> float | None:
                if num is None:
                    reasons[key] = num_reason
                    return None
                if den is None:
                    reasons[key] = den_reasons.get(den_key, R.MISSING_DENOMINATOR)
                    return None
                if den <= 0:
                    reasons[key] = R.NON_POSITIVE_DENOMINATOR
                    return None
                out = num / den
                if not _finite(out):
                    raise ValuationComputationError(f"{key} non-finite")
                return out

            cap_reason_ = reasons.get("market_cap", R.MISSING_DENOMINATOR)
            ev_reason_ = reasons.get("enterprise_value", R.MISSING_DENOMINATOR)
            rec["pe_ttm"] = _ratio(
                "pe_ttm", market_cap, cap_reason_,
                denominators.get("net_income_ttm"), "net_income_ttm",
            )
            rec["ev_ebitda"] = _ratio(
                "ev_ebitda", ev_val, ev_reason_,
                denominators.get("ebitda_ttm"), "ebitda_ttm",
            )
            rec["ev_sales"] = _ratio(
                "ev_sales", ev_val, ev_reason_,
                denominators.get("revenue_ttm"), "revenue_ttm",
            )
            rec["p_fcf"] = _ratio(
                "p_fcf", market_cap, cap_reason_,
                denominators.get("fcf_ttm"), "fcf_ttm",
            )
            # fcf_yield denominator is market_cap itself
            if market_cap is None:
                reasons["fcf_yield"] = cap_reason_
            elif market_cap <= 0:
                reasons["fcf_yield"] = R.NON_POSITIVE_DENOMINATOR
            else:
                fcf = denominators.get("fcf_ttm")
                if fcf is None:
                    reasons["fcf_yield"] = den_reasons.get(
                        "fcf_ttm", R.MISSING_DENOMINATOR
                    )
                else:
                    rec["fcf_yield"] = fcf / market_cap
            # peg
            if rec.get("pe_ttm") is None:
                reasons["peg"] = reasons["pe_ttm"]
            else:
                growth = denominators.get("eps_growth_ttm_pct")
                if growth is None:
                    reasons["peg"] = den_reasons.get(
                        "eps_growth_ttm_pct", R.MISSING_DENOMINATOR
                    )
                elif growth <= 0:
                    reasons["peg"] = R.NON_POSITIVE_DENOMINATOR
                else:
                    out = rec["pe_ttm"] / growth
                    if not _finite(out):
                        raise ValuationComputationError("peg non-finite")
                    rec["peg"] = out

        if price_ok and adjudicated:
            ttm_prov["adjudicated"] = [
                {
                    "fact_identity_hash": fact_identity_hash(a["fact"]),
                    "action": a["adjudication"]["action"],
                    "role_override": a["adjudication"].get("role_override"),
                    "reason_code": a["adjudication"]["reason_code"],
                    "revision_seq": int(a["adjudication"]["revision_seq"]),
                }
                for a in adjudicated
            ]

        rec["valuation_missing_reasons"] = R.reasons_payload(reasons)
        rec["valuation_ttm_provenance"] = (
            canonical_json(ttm_prov) if price_ok else None
        )
        rec["ticker"] = ticker
        rows.append(rec)

    df = pd.DataFrame(rows, columns=["ticker"] + list(PAYLOAD_COLUMNS))
    return df


# ---------------------------------------------------------------- merge


def add_valuation(ranking_df: pd.DataFrame, valuation_df: pd.DataFrame) -> pd.DataFrame:
    """R5c strict merge contract."""
    if "ticker" not in ranking_df.columns or "ticker" not in valuation_df.columns:
        raise KeyError("ticker required in both frames")
    if ranking_df["ticker"].isna().any() or ranking_df["ticker"].duplicated().any():
        raise ValueError("ranking ticker must be non-null and unique")
    if valuation_df["ticker"].isna().any() or valuation_df["ticker"].duplicated().any():
        raise ValueError("valuation ticker must be non-null and unique")
    shared = set(ranking_df.columns) & set(valuation_df.columns)
    if shared != {"ticker"}:
        raise ValueError(
            f"column collision on merge: {sorted(shared - {'ticker'})}"
        )
    required = {"ticker"} | set(PAYLOAD_COLUMNS)
    missing = required - set(valuation_df.columns)
    extra = set(valuation_df.columns) - required
    if missing or extra:
        raise ValueError(
            f"valuation_df columns mismatch: missing={sorted(missing)} "
            f"extra={sorted(extra)}"
        )
    if valuation_df["valuation_evaluated"].eq(True).any():
        missing_tickers = set(ranking_df["ticker"]) - set(valuation_df["ticker"])
        if missing_tickers:
            raise ValueError(
                f"ranked tickers missing from valuation_df: "
                f"{sorted(missing_tickers)[:10]}"
            )
    preserved = ranking_df.copy(deep=True)
    merged = ranking_df.merge(
        valuation_df, on="ticker", how="left", validate="one_to_one", sort=False
    )
    for col in ranking_df.columns:
        # merge resets to a RangeIndex; the contract is value-order
        # preservation, so compare values positionally (a scattered
        # upstream index is restored verbatim below)
        a = preserved[col].reset_index(drop=True)
        b = merged[col].reset_index(drop=True)
        if not b.equals(a):
            raise ValueError(f"merge mutated existing column {col!r}")
    merged.index = ranking_df.index
    return merged


def skipped_valuation_frame(tickers: Iterable[str]) -> pd.DataFrame:
    """valuation_evaluated=FALSE marker rows (all payload NULL)."""
    rows = []
    for t in tickers:
        rec = _empty_row()
        rec["valuation_evaluated"] = False
        rec["ticker"] = t
        rows.append(rec)
    return pd.DataFrame(rows, columns=["ticker"] + list(PAYLOAD_COLUMNS))


# payload dtypes for durable storage: pandas NaN must persist as SQL
# NULL — nullable Float64/Int64/datetime64 map NaN/NaT -> NULL through
# DuckDB's frame registration; str/JSON columns keep object dtype with
# None -> NULL.
_FLOAT64_PAYLOAD: tuple[str, ...] = (
    "raw_close_asof",
    "shares_outstanding_asof",
    "shares_on_price_basis",
    "share_roll_factor",
    "cash_asof",
    "total_debt_asof",
    "revenue_ttm",
    "net_income_ttm",
    "ebitda_ttm",
    "fcf_ttm",
    "diluted_eps_ttm_current",
    "diluted_eps_ttm_prior",
    "eps_growth_ttm_pct",
    "market_cap",
    "enterprise_value",
    "pe_ttm",
    "ev_ebitda",
    "ev_sales",
    "p_fcf",
    "fcf_yield",
    "peg",
)
_INT64_PAYLOAD: tuple[str, ...] = ("price_lag_days", "share_roll_event_count")
_DATE_PAYLOAD: tuple[str, ...] = (
    "price_asof_date",
    "shares_outstanding_instant_date",
    "shares_outstanding_filed",
    "cash_instant_date",
    "cash_filed",
    "total_debt_instant_date",
    "total_debt_filed",
)
_TS_PAYLOAD: tuple[str, ...] = ("price_retrieved_at",)


def coerce_for_storage(df: pd.DataFrame) -> pd.DataFrame:
    """Cast the P3.2 payload columns to nullable dtypes so missing
    values persist as SQL NULL (not NaN / 'nan')."""
    out = df.copy()
    for c in _FLOAT64_PAYLOAD:
        if c in out.columns:
            out[c] = pd.to_numeric(out[c], errors="coerce").astype("Float64")
    for c in _INT64_PAYLOAD:
        if c in out.columns:
            out[c] = pd.to_numeric(out[c], errors="coerce").astype("Int64")
    for c in _DATE_PAYLOAD + _TS_PAYLOAD:
        if c in out.columns:
            out[c] = pd.to_datetime(out[c], errors="coerce")
    if "valuation_evaluated" in out.columns:
        out["valuation_evaluated"] = out["valuation_evaluated"].astype("boolean")
    for c in PAYLOAD_COLUMNS:
        if c in out.columns and out[c].dtype == object:
            out[c] = out[c].where(pd.notna(out[c]), None)
    # P3.3 relative columns — same NULL-fidelity discipline
    from .relative import RELATIVE_COLUMNS

    for c in RELATIVE_COLUMNS:
        if c not in out.columns:
            continue
        if c.endswith(("_median", "_percentile")) or c in (
            "valuation_score",
            "valuation_metric_coverage",
        ):
            out[c] = pd.to_numeric(out[c], errors="coerce").astype("Float64")
        elif c.endswith("_observation_n") or c == "valuation_metric_count":
            out[c] = pd.to_numeric(out[c], errors="coerce").astype("Int64")
        else:
            out[c] = out[c].where(pd.notna(out[c]), None)
    return out
