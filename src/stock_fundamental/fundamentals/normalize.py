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
        selected = False
        for candidate in concept_cfg.concepts:
            taxonomy, concept = _split_concept(candidate)
            if taxonomy not in facts_root or concept not in facts_root[taxonomy]:
                continue
            body = facts_root[taxonomy][concept]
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
            selected = True
            break
        if not selected:
            logger.info("No mapped concept found for %s/%s", ticker, metric_name)
    return rows
