from __future__ import annotations

import logging
from typing import Any

from ..config.models import XBRLMapping

logger = logging.getLogger(__name__)


def _clean_value(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _coerce_date(value: Any) -> str | None:
    if not value or value in ("", None, "null", "None"):
        return None
    s = str(value)
    # Expect ISO-8601 date strings
    return s[:10] if len(s) >= 10 else s


def _split_concept(ref: str) -> tuple[str, str]:
    if ":" in ref:
        tax, concept = ref.split(":", 1)
        return tax, concept
    return "us-gaap", ref


def _is_annual_fact(f: dict[str, Any]) -> bool:
    return f.get("form") == "10-K" or f.get("fp") == "FY"


def _facts_for_concept(
    facts_root: dict[str, Any],
    taxonomy: str,
    concept: str,
) -> list[tuple[str, list[dict[str, Any]]]] | None:
    """Return (unit, facts) pairs for a raw concept, or None if missing."""
    if taxonomy not in facts_root:
        return None
    tax_concepts = facts_root[taxonomy]
    if not isinstance(tax_concepts, dict) or concept not in tax_concepts:
        return None
    body = tax_concepts[concept]
    if not isinstance(body, dict):
        return None
    return list(body.get("units", {}).items())


def _collect_concept_rows(
    cik: str,
    ticker: str,
    metric_name: str,
    taxonomy: str,
    concept: str,
    units_facts: list[tuple[str, list[dict[str, Any]]]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for unit, facts in units_facts:
        for f in facts or []:
            if not isinstance(f, dict):
                continue
            val = _clean_value(f.get("val"))
            if val is None:
                continue
            start = _coerce_date(f.get("start"))
            end = _coerce_date(f.get("end"))
            instant = end if start is None else None
            rows.append(
                {
                    "cik": cik,
                    "ticker": ticker,
                    "metric_name": metric_name,
                    "concept": f"{taxonomy}:{concept}",
                    "unit": unit,
                    "value": val,
                    "start_date": start,
                    "end_date": end,
                    "instant_date": instant,
                    "fy": f.get("fy"),
                    "fp": f.get("fp"),
                    "form": f.get("form"),
                    "filed": _coerce_date(f.get("filed")),
                    "frame": f.get("frame"),
                    "accn": f.get("accn"),
                }
            )
    return rows


def _find_fallback_concept(
    facts_root: dict[str, Any],
    keywords: list[str],
) -> tuple[str, str, list[tuple[str, list[dict[str, Any]]]]] | None:
    """Search raw taxonomies for a concept whose name contains a keyword.

    Returns the (taxonomy, concept, units_facts) with the most annual facts.
    """
    # Prefer us-gaap, then dei, then any other in a stable order
    tax_order = ["us-gaap", "dei"]
    tax_order += [t for t in facts_root.keys() if t not in tax_order]

    best: tuple[str, str, list[tuple[str, list[dict[str, Any]]]], int] | None = None
    for taxonomy in tax_order:
        tax_concepts = facts_root.get(taxonomy)
        if not isinstance(tax_concepts, dict):
            continue
        for concept in tax_concepts:
            if not any(kw in concept for kw in keywords):
                continue
            units_facts = _facts_for_concept(facts_root, taxonomy, concept)
            if not units_facts:
                continue
            annual_count = sum(
                1
                for _, facts in units_facts
                for f in facts
                if _is_annual_fact(f)
            )
            if best is None or annual_count > best[3]:
                best = (taxonomy, concept, units_facts, annual_count)

    if best is None:
        return None
    return best[0], best[1], best[2]


def normalize_company_facts(cik: str, ticker: str, companyfacts: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten the full companyfacts tree into raw_facts rows."""
    rows: list[dict[str, Any]] = []
    for taxonomy, concepts in companyfacts.get("facts", {}).items():
        if not isinstance(concepts, dict):
            continue
        for concept, body in concepts.items():
            if not isinstance(body, dict):
                continue
            for unit, facts in body.get("units", {}).items():
                for f in facts or []:
                    if not isinstance(f, dict):
                        continue
                    val = _clean_value(f.get("val"))
                    if val is None:
                        continue
                    start = _coerce_date(f.get("start"))
                    end = _coerce_date(f.get("end"))
                    instant = end if start is None else None
                    rows.append(
                        {
                            "cik": cik,
                            "ticker": ticker,
                            "taxonomy": taxonomy,
                            "concept": concept,
                            "unit": unit,
                            "value": val,
                            "start_date": start,
                            "end_date": end,
                            "instant_date": instant,
                            "fy": f.get("fy"),
                            "fp": f.get("fp"),
                            "form": f.get("form"),
                            "filed": _coerce_date(f.get("filed")),
                            "frame": f.get("frame"),
                            "accn": f.get("accn"),
                        }
                    )
    return rows


def normalize_mapped_facts(
    cik: str,
    ticker: str,
    companyfacts: dict[str, Any],
    xbrl_mapping: XBRLMapping,
) -> list[dict[str, Any]]:
    """Select canonical concept candidates for each mapped metric."""
    rows: list[dict[str, Any]] = []
    facts_root = companyfacts.get("facts", {})

    for metric_name, concept_cfg in xbrl_mapping.metrics.items():
        if concept_cfg.normalization_mode != "first_match":
            # Dedicated-mode metrics are emitted only by their own
            # normalization routine (P3.2 R1 dispatch contract).
            continue
        selected = False

        # 1. Try the explicit concept list in order
        for candidate in concept_cfg.concepts:
            taxonomy, concept = _split_concept(candidate)
            units_facts = _facts_for_concept(facts_root, taxonomy, concept)
            if units_facts is None:
                continue
            rows.extend(_collect_concept_rows(cik, ticker, metric_name, taxonomy, concept, units_facts))
            selected = True
            break

        # 2. If no explicit concept, fall back to keyword search
        if not selected and concept_cfg.fallback_keywords:
            fallback = _find_fallback_concept(facts_root, concept_cfg.fallback_keywords)
            if fallback is not None:
                taxonomy, concept, units_facts = fallback
                logger.info(
                    "Fallback concept used for %s/%s: %s:%s",
                    ticker,
                    metric_name,
                    taxonomy,
                    concept,
                )
                rows.extend(_collect_concept_rows(cik, ticker, metric_name, taxonomy, concept, units_facts))
                selected = True

        if not selected:
            logger.info("No mapped concept found for %s/%s", ticker, metric_name)

    return rows
