"""Filing-level iXBRL shares-fact acquisition (P3.8-I2).

Recovery channel for the bucket-(a) population: SEC ``companyfacts`` /
``companyconcept`` bulk APIs drop member-dimensioned facts wholesale, so
the per-class cover-page share counts never reach ``raw_facts``. The
facts exist inside the filing-level iXBRL primary document bound to
``us-gaap:StatementClassOfStockAxis`` / ``ifrs-full:ClassesOfShareCapitalAxis``
members (PoM: docs/tasks/P3.8_pom_report.md).

This module provides:

- the eligible-form fallback ladder + candidate selection
  (periodic report -> 8-K/6-K -> registration exhibits),
- the iXBRL extraction (``ix:nonFraction``/``ix:nonNumeric`` name-matched
  on dei:EntityCommonStockSharesOutstanding +
  us-gaap:CommonStockSharesOutstanding; ``contextRef`` resolved to
  instant/duration + ``xbrldi:explicitMember`` dims; ``unitRef`` ->
  ``xbrli:measure``; ``scale``/``sign``/``format`` applied),
- the member -> security-class decode (common classes vs non-common
  members like Warrants/Preference/Founder vs conversion-evidence
  members like brka:EquivalentClassAMember),
- PIT gating (``filed <= cutoff``) and the per-ticker
  ACQUIRED/UNRESOLVED outcome.

Persistence lives in ``storage.duckdb`` (``sec_shares_facts`` /
``sec_shares_acquisition_runs``); this module is pure acquisition —
no valuation-engine wiring (engine consumption is P38-I3).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date, datetime
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- concepts

TARGET_CONCEPTS: frozenset[str] = frozenset(
    {
        "EntityCommonStockSharesOutstanding",  # dei
        "CommonStockSharesOutstanding",  # us-gaap
    }
)

# ---------------------------------------------------------------- ladder

# Fallback ladder per PoM §6: periodic report -> current reports ->
# registration exhibits -> stays-NULL.
PERIODIC_FORMS: frozenset[str] = frozenset(
    {"10-K", "10-Q", "20-F", "40-F", "10-K/A", "10-Q/A", "20-F/A", "40-F/A"}
)
CURRENT_FORMS: frozenset[str] = frozenset({"8-K", "8-K/A", "6-K", "6-K/A"})
REGISTRATION_FORMS: frozenset[str] = frozenset(
    {"S-1", "S-1/A", "F-1", "F-1/A", "424B4", "424B3", "S-3", "F-3", "S-4", "F-4"}
)
_FORM_TIER = (
    {f: 0 for f in PERIODIC_FORMS}
    | {f: 1 for f in CURRENT_FORMS}
    | {f: 2 for f in REGISTRATION_FORMS}
)
ELIGIBLE_FORMS: frozenset[str] = PERIODIC_FORMS | CURRENT_FORMS | REGISTRATION_FORMS

# Bound per-ticker doc fetches (~1 submissions + up to this many primary docs).
MAX_FILING_TRIES = 6


def _local(qname: str | None) -> str:
    """Local part of a possibly prefixed/namespaced name (case preserved)."""
    if not qname:
        return ""
    s = str(qname)
    if "}" in s:
        s = s.rsplit("}", 1)[-1]
    if ":" in s:
        s = s.rsplit(":", 1)[-1]
    return s


def _tokens(local: str) -> list[str]:
    """CamelCase-tokenize a member/axis local name.

    Uppercase runs stay whole (acronyms: "NYSE" -> ["NYSE"]); a lone
    letter followed by a bare digit run is then merged so letter+digit
    class tokens stay intact ("B1" -> ["B1"], not ["B","1"]).
    """
    raw = re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|[0-9]+", local)
    out: list[str] = []
    i = 0
    while i < len(raw):
        if (
            i + 1 < len(raw)
            and re.fullmatch(r"[A-Z]", raw[i])
            and re.fullmatch(r"[0-9]+", raw[i + 1])
        ):
            out.append(raw[i] + raw[i + 1])
            i += 2
        else:
            out.append(raw[i])
            i += 1
    return out


# ------------------------------------------------------------- member decode

# Members carrying these tokens are NOT common-share counts — the
# FOX/FOXA defect class (founder/warrant/preference facts must never be
# bound as common shares). Strong tokens win over common-evidence tokens.
_STRONG_NON_COMMON: frozenset[str] = frozenset(
    {
        "warrant", "warrants", "preference", "preferred", "founder",
        "sponsor", "earnout", "option", "options", "convertible",
        "debt", "bond", "bonds", "award", "awards", "depositary",
        "depository", "right", "rights", "treasury", "restricted",
        "unvested", "tracking", "redeemable", "fractional", "escrow",
        "contingent", "note", "notes", "obligation", "receivable",
        "liability", "puttable", "callable", "derivative", "swap",
        "noncontrolling", "minority", "adr", "ads", "repurchase",
        "buyback", "program", "plan", "authorized", "unissued",
        "reserved",
    }
)
# Conversion-equivalence members (e.g. brka:EquivalentClassAMember):
# evidence of a conversion ratio, never a share count of an outstanding
# class.
_CONVERSION_TOKENS: frozenset[str] = frozenset(
    {
        "equivalent", "equivalence", "conversion", "asconverted",
        "ifconverted", "exchangeable", "assuming",
    }
)
# Evidence that the member names a common/economic share class.
_COMMON_EVIDENCE: frozenset[str] = frozenset(
    {
        "common", "ordinary", "class", "share", "shares", "stock",
        "voting", "nonvoting", "capital", "certificate",
    }
)
# Weak tokens: a member that is ONLY weak-tokened (no common evidence)
# is ambiguous -> fail closed as non-common.
_WEAK_NON_COMMON: frozenset[str] = frozenset(
    {"unit", "units", "interest", "partnership", "settled", "remaining"}
)
# Members on non-class axes that still name the parent/issuer aggregate
# (e.g. srt:ParentCompanyMember on srt:ConsolidatedEntitiesAxis).
_AGGREGATE_MEMBERS: frozenset[str] = frozenset(
    {
        "parentcompanymember", "parentmember", "consolidatedgroupmember",
        "entitydomain", "domain",
    }
)

DISPOSITION_COMMON = "COMMON"
DISPOSITION_NON_COMMON = "NON_COMMON"
DISPOSITION_CONVERSION = "CONVERSION"
DISPOSITION_UNKNOWN = "UNKNOWN"
DISPOSITION_AGGREGATE = "AGGREGATE"


def is_class_axis(axis: str | None) -> bool:
    """True when the axis names a share-class dimension.

    Covers us-gaap:StatementClassOfStockAxis,
    ifrs-full:ClassesOfShareCapitalAxis, and issuer-extension axes whose
    local name combines a class token with stock/share/capital.
    """
    local = _local(axis).lower()
    return "class" in local and (
        "stock" in local or "share" in local or "capital" in local
    )


def _class_tokens(tokens: list[str]) -> list[str]:
    """Extract single-letter(+digits) class tokens, e.g. A, B, B1, B2."""
    return [t for t in tokens if re.fullmatch(r"[A-Z][0-9]*", t)]


def decode_member(member: str | None) -> dict[str, Any]:
    """Decode an explicitMember qname into a class disposition.

    Returns {member, disposition, class_id, reason}:
      - COMMON + class_id CLASS_<X> (per-class), COMMON (generic), or
        COMBINED:<X+Y+Z> (multi-class combined member — still common,
        recorded at group granularity per PoM V-member drift).
      - NON_COMMON — warrants/preference/founder/etc. (excluded).
      - CONVERSION — equivalent/as-converted members (evidence only).
      - UNKNOWN — unrecognized member on a class axis (fail closed).
    """
    local = _local(member)
    tokens = _tokens(local)
    lower = {t.lower() for t in tokens}
    result: dict[str, Any] = {
        "member": member,
        "disposition": DISPOSITION_UNKNOWN,
        "class_id": None,
        "reason": "unrecognized_member",
    }

    if lower & _STRONG_NON_COMMON:
        result["disposition"] = DISPOSITION_NON_COMMON
        result["reason"] = "non_common_member"
        return result
    if lower & _CONVERSION_TOKENS:
        result["disposition"] = DISPOSITION_CONVERSION
        result["reason"] = "conversion_equivalence_member"
        return result
    if not (lower & _COMMON_EVIDENCE):
        if lower & _WEAK_NON_COMMON:
            result["disposition"] = DISPOSITION_NON_COMMON
            result["reason"] = "non_common_member"
        # else stays UNKNOWN (fail closed)
        return result

    classes = _class_tokens(tokens)
    result["disposition"] = DISPOSITION_COMMON
    if len(classes) == 1:
        result["class_id"] = f"CLASS_{classes[0]}"
        result["reason"] = None
    elif len(classes) > 1:
        result["class_id"] = "COMBINED:" + "+".join(classes)
        result["reason"] = "combined_class_member"
    else:
        # e.g. OrdinarySharesMember / CommonStockMember — common, no
        # lettered class token.
        result["class_id"] = (
            "ORDINARY" if "ordinary" in lower else "COMMON"
        )
        result["reason"] = None
    return result


def _is_aggregate_member(member: str | None) -> bool:
    local = _local(member)
    if local.lower() in _AGGREGATE_MEMBERS:
        return True
    tokens = {t.lower() for t in _tokens(local)}
    return "parent" in tokens or bool(
        tokens and tokens <= {"consolidated", "group", "member"}
    )


_CLASS_LETTER_RE = re.compile(r"^CLASS_([A-Z][0-9]*)$")


def member_class_letters(member_class: str | None) -> frozenset[str]:
    """Class letters bound by a decoded ``member_class`` token.

    ``CLASS_A`` -> ``{"A"}``; ``COMBINED:B1+B2+B3`` ->
    ``{"B1", "B2", "B3"}`` (a group member spanning several classes);
    ``COMMON`` / ``ORDINARY`` / unknown -> ``frozenset()`` — generic
    members carry no class letter and can never letter-bind a governed
    economic class. Engine-side class binding (P38-I3, spec O2) uses
    this to match decoded members to governed class letters; a member
    with zero or several letters can never prove a single-class binding.
    """
    if not isinstance(member_class, str) or not member_class:
        return frozenset()
    if member_class.startswith("COMBINED:"):
        return frozenset(
            t for t in member_class.split(":", 1)[1].split("+") if t
        )
    m = _CLASS_LETTER_RE.match(member_class)
    return frozenset({m.group(1)}) if m else frozenset()


# --------------------------------------------------------- iXBRL extraction

_IX_FACT_TAGS = frozenset({"nonfraction", "nonnumeric"})


def _parse_ix_number(
    text: str | None, fmt: str | None, sign: str | None, scale: int
) -> float | None:
    """Apply iXBRL text -> numeric transform (dot-decimal formats,
    comma-stripped, scale/sign applied)."""
    if text is None:
        return None
    t = text.strip()
    if t == "":
        return None
    fmt_local = _local(fmt).lower()
    if t in {"—", "–", "-"}:
        # ixt:zerodash transforms a dash to 0; under other formats the
        # dash is not a number and the fact is dropped (never fabricated).
        return 0.0 if fmt_local == "zerodash" else None
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg = True
        t = t[1:-1]
    t = (
        t.replace(",", "")
        .replace(" ", "")
        .replace(" ", "")
        .replace(" ", "")
        .strip()
    )
    if t.startswith("-"):
        neg = True
        t = t[1:]
    if t.startswith("+"):
        t = t[1:]
    if not re.fullmatch(r"\d*\.?\d+", t):
        return None
    try:
        val = float(t)
    except ValueError:
        return None
    if neg or (sign or "").strip() == "-":
        val = -val
    try:
        val *= 10 ** int(scale)
    except (TypeError, ValueError):
        pass
    return val


def _iter_facts(root: Any) -> Any:
    for el in root.iter():
        tag = el.tag
        if not isinstance(tag, str):
            continue
        if _local(tag).lower() in _IX_FACT_TAGS:
            yield el


def _index_by_id(root: Any, local_name: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for el in root.iter():
        tag = el.tag
        if not isinstance(tag, str):
            continue
        if _local(tag).lower() == local_name:
            el_id = el.get("id")
            if el_id:
                out[el_id] = el
    return out


def _context_info(ctx: Any | None) -> dict[str, Any]:
    """instant/duration dates + segment dims + entity identifier."""
    info: dict[str, Any] = {
        "instant": None,
        "start": None,
        "end": None,
        "dims": [],
        "entity": None,
    }
    if ctx is None:
        return info
    for child in ctx.iter():
        local = _local(child.tag).lower()
        if local == "instant":
            info["instant"] = (child.text or "").strip() or None
        elif local == "startdate":
            info["start"] = (child.text or "").strip() or None
        elif local == "enddate":
            info["end"] = (child.text or "").strip() or None
        elif local == "explicitmember":
            info["dims"].append(
                {
                    "axis": child.get("dimension"),
                    "member": (child.text or "").strip(),
                }
            )
        elif local == "identifier":
            info["entity"] = (child.text or "").strip() or None
    return info


def _unit_measure(unit: Any | None) -> str | None:
    if unit is None:
        return None
    for child in unit.iter():
        if _local(child.tag).lower() == "measure":
            return (child.text or "").strip() or None
    return None


def _scale_value(attr: str | None) -> int:
    try:
        return int(attr) if attr not in (None, "") else 0
    except (TypeError, ValueError):
        return 0


def classify_fact(
    dims: list[dict[str, str]],
    *,
    unit_is_shares: bool,
    is_instant: bool,
    value_parseable: bool,
    entity_ok: bool,
) -> dict[str, Any]:
    """Decide fact eligibility + class-axis member decode.

    Returns {eligible, axis, member, member_class, member_disposition,
    extra_dims, exclusion_reason}.
    """
    out: dict[str, Any] = {
        "eligible": False,
        "axis": None,
        "member": None,
        "member_class": None,
        "member_disposition": None,
        "extra_dims": dims,
        "exclusion_reason": None,
    }
    if not entity_ok:
        out["exclusion_reason"] = "entity_mismatch"
        return out
    if not unit_is_shares:
        out["exclusion_reason"] = "non_shares_unit"
        return out
    if not is_instant:
        out["exclusion_reason"] = "duration_fact"
        return out
    if not value_parseable:
        out["exclusion_reason"] = "unparseable_value"
        return out

    class_dims = [d for d in dims if is_class_axis(d.get("axis"))]
    extra = [d for d in dims if not is_class_axis(d.get("axis"))]
    out["extra_dims"] = extra

    if class_dims:
        decoded = [decode_member(d.get("member")) for d in class_dims]
        # prefer a COMMON class member when several class dims exist
        common = next(
            (x for x in decoded if x["disposition"] == DISPOSITION_COMMON),
            None,
        )
        pick = common or decoded[0]
        out["axis"] = next(
            (
                d["axis"]
                for d, x in zip(class_dims, decoded)
                if x is pick
            ),
            class_dims[0]["axis"],
        )
        out["member"] = pick["member"]
        out["member_class"] = pick["class_id"]
        out["member_disposition"] = pick["disposition"]
        if pick["disposition"] == DISPOSITION_COMMON:
            out["eligible"] = True
        else:
            out["exclusion_reason"] = pick["reason"]
        return out

    # no class-axis dim: dimensionless or non-class dims only
    if not dims:
        out["member_disposition"] = DISPOSITION_AGGREGATE
        out["eligible"] = True
        return out
    if all(_is_aggregate_member(d.get("member")) for d in extra):
        out["member_disposition"] = DISPOSITION_AGGREGATE
        out["eligible"] = True
        return out
    out["member_disposition"] = DISPOSITION_UNKNOWN
    out["exclusion_reason"] = "non_aggregate_dims"
    return out


def fact_id_for(row: dict[str, Any]) -> str:
    """Deterministic content-derived fact id (idempotent re-runs).

    Identical extracted content hashes identically, so a second pass
    over the same immutable filing yields the same fact_id and the
    append-only store dedupes (first-write-wins).
    """
    payload = {
        k: (str(row.get(k)) if row.get(k) is not None else None)
        for k in (
            "ticker",
            "cik",
            "accession_number",
            "concept",
            "context_ref",
            "member",
            "axis",
            "value",
            "instant_date",
            "start_date",
            "end_date",
            "raw_text",
            "scale",
            "sign",
            "extra_dims",
        )
    }
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def extract_share_facts(
    doc_bytes: bytes,
    *,
    ticker: str,
    cik: str,
    accession_number: str,
    form: str | None,
    filing_date: str | None,
    report_date: str | None,
    acceptance_datetime: str | None,
    primary_document: str | None,
    source_url: str,
    source_sha256: str,
    acquired_at: str,
    batch_id: str,
    cutoff_date: str,
) -> list[dict[str, Any]]:
    """Parse a filing-level iXBRL document and return extracted share
    facts (eligible + excluded-with-reason rows alike, for audit)."""
    from lxml import etree

    parser = etree.XMLParser(recover=True, huge_tree=True)
    root = etree.fromstring(doc_bytes, parser=parser)
    if root is None:
        return []

    contexts = _index_by_id(root, "context")
    units = _index_by_id(root, "unit")

    cik_norm = str(int(str(cik))) if str(cik).isdigit() else str(cik)
    filed_d = str(filing_date)[:10] if filing_date else None
    pit = bool(filed_d and filed_d <= str(cutoff_date)[:10])

    rows: list[dict[str, Any]] = []
    for ordinal, el in enumerate(_iter_facts(root)):
        name = el.get("name") or ""
        if _local(name) not in TARGET_CONCEPTS:
            continue
        taxonomy = name.split(":", 1)[0] if ":" in name else None
        ctx_ref = el.get("contextRef") or el.get("contextref")
        unit_ref = el.get("unitRef") or el.get("unitref")
        ctx_el = contexts.get(ctx_ref) if ctx_ref else None
        ctx_found = ctx_el is not None
        ctx = _context_info(ctx_el)
        measure = _unit_measure(units.get(unit_ref))
        unit_local = _local(measure).lower() or _local(unit_ref).lower()
        sign = el.get("sign")
        scale = _scale_value(el.get("scale"))
        raw_text = "".join(el.itertext()) if hasattr(el, "itertext") else el.text
        value = _parse_ix_number(raw_text, el.get("format"), sign, scale)
        instant = ctx["instant"]
        is_instant = instant is not None and ctx["start"] is None

        ent = ctx["entity"]
        entity_ok = True
        if ent:
            digits = re.sub(r"\D", "", ent)
            entity_ok = (
                digits.lstrip("0") == cik_norm.lstrip("0")
                or digits == cik_norm
            )

        cls = classify_fact(
            ctx["dims"],
            unit_is_shares=(unit_local == "shares"),
            is_instant=is_instant,
            value_parseable=value is not None,
            entity_ok=entity_ok and ctx_found,
        )
        if not ctx_found and cls["exclusion_reason"] == "entity_mismatch":
            cls["exclusion_reason"] = "context_unresolved"

        row: dict[str, Any] = {
            "ticker": ticker,
            "cik": cik,
            "accession_number": accession_number,
            "form": form,
            "filing_date": filed_d,
            "report_date": str(report_date)[:10] if report_date else None,
            "acceptance_datetime": (
                str(acceptance_datetime) if acceptance_datetime else None
            ),
            "primary_document": primary_document,
            "source_url": source_url,
            "source_sha256": source_sha256,
            "concept": name,
            "taxonomy": taxonomy,
            "unit": unit_local or None,
            "value": value,
            "raw_text": (raw_text or "").strip() or None,
            "scale": scale,
            "sign": sign,
            "decimals": el.get("decimals"),
            "context_ref": ctx_ref,
            "instant_date": instant,
            "start_date": ctx["start"],
            "end_date": ctx["end"],
            "axis": cls["axis"],
            "member": cls["member"],
            "extra_dims": json.dumps(cls["extra_dims"], sort_keys=True),
            "member_class": cls["member_class"],
            "member_disposition": cls["member_disposition"],
            "eligible": bool(cls["eligible"]),
            "exclusion_reason": cls["exclusion_reason"],
            "entity_cik": ent,
            "batch_id": batch_id,
            "acquired_at": acquired_at,
            "pit_eligible": pit,
            "cutoff_date": str(cutoff_date)[:10],
        }
        # a PIT-ineligible filing's facts are stored but never eligible
        # for the cutoff verdict — they enter only with their own
        # filing availability (R4).
        row["eligible"] = row["eligible"] and pit
        row["pit_ineligible_source"] = not pit
        if not pit and row["exclusion_reason"] is None:
            row["exclusion_reason"] = "post_cutoff_filing"
        row["fact_id"] = fact_id_for(row)
        rows.append(row)
    return rows


# ------------------------------------------------------ candidate selection


def candidate_filings(
    submissions: dict[str, Any],
    cik: str,
    cutoff: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build the fallback-ladder candidate list.

    Returns (pre_cutoff_candidates, post_cutoff_candidates), each sorted
    by (form tier, filingDate desc): periodic reports first, then
    8-K/6-K, then registration exhibits — most recent first inside a
    tier.
    """
    from ..ingestion.filings import parse_recent_filings

    # the live submissions API nests `recent` under `filings`;
    # parse_recent_filings reads the legacy top-level key — normalize
    # either shape.
    norm = dict(submissions)
    if "recent" not in norm and isinstance(norm.get("filings"), dict):
        norm["recent"] = norm["filings"].get("recent") or {}
    filings = [
        f
        for f in parse_recent_filings(cik, norm)
        if f.get("form") in ELIGIBLE_FORMS and f.get("filing_date")
    ]
    pre = [f for f in filings if f["filing_date"] <= cutoff]
    post = [f for f in filings if f["filing_date"] > cutoff]

    def _key(f: dict[str, Any]) -> tuple[int, str]:
        return (_FORM_TIER.get(f["form"], 9), _neg_date(f["filing_date"]))

    pre.sort(key=_key)
    post.sort(key=_key)
    return pre, post


def _neg_date(d: str) -> str:
    # invert an ISO date so ascending sort = most recent first
    return "".join(chr(255 - ord(c)) for c in d)


def primary_document_url(
    archives_base: str, cik: str, filing: dict[str, Any]
) -> str | None:
    """Archives URL of the filing's primary iXBRL document."""
    doc = filing.get("primary_document")
    if not doc:
        return None
    accn_nodash = str(filing["accession_number"]).replace("-", "")
    return (
        f"{archives_base.rstrip('/')}/edgar/data/"
        f"{int(str(cik))}/{accn_nodash}/{doc}"
    )


def index_url(archives_base: str, cik: str, filing: dict[str, Any]) -> str:
    accn_nodash = str(filing["accession_number"]).replace("-", "")
    return (
        f"{archives_base.rstrip('/')}/edgar/data/"
        f"{int(str(cik))}/{accn_nodash}/index.json"
    )


def pick_primary_from_index(index: dict[str, Any]) -> str | None:
    """Choose the primary htm/html document from an index.json payload."""
    items = (index.get("directory") or {}).get("item") or []
    htm = [
        i.get("name")
        for i in items
        if isinstance(i.get("name"), str)
        and i["name"].lower().endswith((".htm", ".html"))
        and not i["name"].lower().endswith(("index.htm", "index.html"))
    ]
    return htm[0] if htm else None


# ------------------------------------------------------------- acquisition


def acquire_issuer(
    client: Any,
    *,
    ticker: str,
    cik: str,
    submissions: dict[str, Any],
    cutoff: str,
    batch_id: str,
    acquired_at: str,
    max_filings: int = MAX_FILING_TRIES,
) -> dict[str, Any]:
    """Walk the fallback ladder for one ticker.

    Stops at the first PIT-eligible filing carrying >=1 eligible share
    fact. Returns {ticker, cik, outcome, reason, facts, manifest_rows,
    filings_tried} — filings_tried holds the full parsed submissions
    dicts (incl. acceptance_datetime/report_date/primary_document) so
    callers can upsert complete filings-table provenance.
    """
    pre, post = candidate_filings(submissions, cik, cutoff)
    facts: list[dict[str, Any]] = []
    manifest_rows: list[dict[str, Any]] = []
    tried: list[dict[str, Any]] = []
    reason: str | None = None
    winning: dict[str, Any] | None = None

    if not pre and not post:
        reason = "no_eligible_filings"

    for filing in pre[:max_filings]:
        # retain the full parsed submissions dict — downstream filings
        # upsert needs acceptance_datetime/report_date/primary_document
        tried.append(filing)
        url = primary_document_url(client.archives, cik, filing)
        doc_bytes: bytes | None = None
        doc_name = filing.get("primary_document")
        fetch_error: str | None = None
        if url is None:
            # primaryDocument missing — fall back to the filing index
            try:
                idx = client.get_json(index_url(client.archives, cik, filing))
                doc_name = pick_primary_from_index(idx)
                if doc_name:
                    accn_nodash = filing["accession_number"].replace("-", "")
                    url = (
                        f"{client.archives.rstrip('/')}/edgar/data/"
                        f"{int(str(cik))}/{accn_nodash}/{doc_name}"
                    )
            except Exception as exc:  # noqa: BLE001 — recorded, ladder continues
                fetch_error = f"index_fetch:{type(exc).__name__}"
        if url is not None and doc_bytes is None:
            try:
                doc_bytes = client.get_bytes(url)
            except Exception as exc:  # noqa: BLE001 — recorded, ladder continues
                fetch_error = f"doc_fetch:{type(exc).__name__}"
        if doc_bytes is None:
            manifest_rows.append(
                _manifest_row(
                    ticker=ticker,
                    cik=cik,
                    filing=filing,
                    url=url,
                    doc_name=doc_name,
                    sha=None,
                    acquired_at=acquired_at,
                    cutoff=cutoff,
                    facts_total=0,
                    facts_eligible=0,
                    error=fetch_error or "no_primary_document",
                )
            )
            continue
        sha = hashlib.sha256(doc_bytes).hexdigest()
        try:
            rows = extract_share_facts(
                doc_bytes,
                ticker=ticker,
                cik=cik,
                accession_number=filing["accession_number"],
                form=filing["form"],
                filing_date=filing["filing_date"],
                report_date=filing.get("report_date"),
                acceptance_datetime=filing.get("acceptance_datetime"),
                primary_document=doc_name,
                source_url=url,
                source_sha256=sha,
                acquired_at=acquired_at,
                batch_id=batch_id,
                cutoff_date=cutoff,
            )
        except Exception as exc:  # noqa: BLE001 — parse failure recorded
            manifest_rows.append(
                _manifest_row(
                    ticker=ticker,
                    cik=cik,
                    filing=filing,
                    url=url,
                    doc_name=doc_name,
                    sha=sha,
                    acquired_at=acquired_at,
                    cutoff=cutoff,
                    facts_total=0,
                    facts_eligible=0,
                    error=f"parse:{type(exc).__name__}",
                )
            )
            continue
        eligible = [r for r in rows if r["eligible"]]
        facts.extend(rows)
        manifest_rows.append(
            _manifest_row(
                ticker=ticker,
                cik=cik,
                filing=filing,
                url=url,
                doc_name=doc_name,
                sha=sha,
                acquired_at=acquired_at,
                cutoff=cutoff,
                facts_total=len(rows),
                facts_eligible=len(eligible),
                error=None,
            )
        )
        if eligible:
            winning = filing
            break

    if winning is None and reason is None:
        if not tried:
            reason = "no_pre_cutoff_filings"
        elif not facts:
            reason = "no_share_facts_in_filings"
        else:
            reason = "all_facts_ineligible"

    outcome = "ACQUIRED" if winning is not None else "UNRESOLVED"
    return {
        "ticker": ticker,
        "cik": cik,
        "outcome": outcome,
        "reason": reason,
        "facts": facts,
        "manifest_rows": manifest_rows,
        "filings_tried": tried,
        "winning_filing": winning,
    }


def _manifest_row(
    *,
    ticker: str,
    cik: str,
    filing: dict[str, Any],
    url: str | None,
    doc_name: str | None,
    sha: str | None,
    acquired_at: str,
    cutoff: str,
    facts_total: int,
    facts_eligible: int,
    error: str | None,
) -> dict[str, Any]:
    filed = filing.get("filing_date")
    return {
        "ticker": ticker,
        "cik": cik,
        "accession_number": filing.get("accession_number"),
        "form": filing.get("form"),
        "filing_date": filed,
        "report_date": filing.get("report_date"),
        "acceptance_datetime": filing.get("acceptance_datetime"),
        "primary_document": doc_name,
        "source_url": url,
        "source_sha256": sha,
        "acquired_at": acquired_at,
        "pit_eligible": bool(filed and filed <= cutoff),
        "facts_extracted": facts_total,
        "facts_eligible": facts_eligible,
        "error": error,
    }
