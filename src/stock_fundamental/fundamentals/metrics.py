from __future__ import annotations

import logging
from datetime import date
from math import ceil
from typing import Any

import numpy as np
import pandas as pd

from ..config.loader import load_app_config, load_ranking_config
from ..config.models import AppConfig
from ..storage.duckdb import DuckDBManager
from .periods import build_ttm, classify_period_vectorized

logger = logging.getLogger(__name__)


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return np.nan


def _consistency_score(values: list[float]) -> float:
    """Return 0-100 score from coefficient of variation. Higher = more stable."""
    s = pd.Series(values, dtype=float).dropna()
    if len(s) < 3:
        return np.nan
    mean = s.mean()
    std = s.std(ddof=0)
    if pd.isna(mean) or pd.isna(std):
        return np.nan
    if mean == 0:
        return np.nan
    cv = std / abs(mean)
    return max(0.0, 100.0 * (1 - cv))


def _growth_consistency(values: list[float]) -> float:
    """Return 0-100 score from consistency of year-over-year growth."""
    s = pd.Series(values, dtype=float).dropna()
    if len(s) < 4:
        return np.nan
    growth = [(s.iloc[i] / s.iloc[i - 1]) - 1 for i in range(1, len(s)) if s.iloc[i - 1] > 0 and s.iloc[i - 1] != 0]
    if len(growth) < 3:
        return np.nan
    gs = pd.Series(growth)
    mean = gs.mean()
    std = gs.std(ddof=0)
    if mean == 0:
        return np.nan
    cv = std / abs(mean)
    return max(0.0, 100.0 * (1 - cv))


class MetricsEngine:
    def __init__(
        self,
        db: DuckDBManager,
        app_config: AppConfig | None = None,
        analysis_date: date | None = None,
    ) -> None:
        self.db = db
        if app_config is None:
            app_config = load_app_config()
        self.app = app_config
        self.analysis_date = analysis_date or date.today()
        self.facts = self._load_facts()
        # Per-company slices precomputed once — the per-company loop below
        # otherwise re-scans the whole facts frame several times per ticker
        # (staleness check, TTM builds, provenance lookup). Views, not copies.
        self._facts_by_cik = (
            dict(tuple(self.facts.groupby("cik"))) if not self.facts.empty else {}
        )

    def _load_facts(self) -> pd.DataFrame:
        # Push point-in-time and lookback filters into SQL so we only load the
        # relevant slice into pandas (same selection semantics, less memory).
        # Select only the columns consumed downstream to reduce memory pressure.
        annual_years = self.app.analysis.annual_periods
        quarterly_years = int(ceil(self.app.analysis.quarterly_periods / 4))
        min_fy = self.analysis_date.year - max(annual_years, quarterly_years)
        df = self.db.query_df(
            """
            SELECT cik, ticker, metric_name, concept, unit, value,
                   start_date, end_date, instant_date, fy, fp, form, filed, frame, accn
            FROM normalized_facts
            WHERE filed <= ? AND fy >= ?
            """,
            [str(self.analysis_date), min_fy],
        )
        if df.empty:
            return df
        for c in ["start_date", "end_date", "instant_date", "filed"]:
            if c in df.columns:
                df[c] = pd.to_datetime(df[c], errors="coerce")
        df["period_end"] = df["end_date"].fillna(df["instant_date"])
        df["available_date"] = df["filed"]
        # Point-in-time: only facts available as of the analysis date
        df = df[df["available_date"] <= pd.to_datetime(self.analysis_date)]
        # Limit to the configured lookback window
        df = df[df["fy"] >= min_fy]
        # Pre-compute period type once for the whole fact table
        df["period_type"] = classify_period_vectorized(
            df["form"], df["fp"], df["start_date"], df["end_date"]
        )
        return df

    def _pivot_yearly(self) -> pd.DataFrame:
        df = self.facts.copy()
        annual = df[(df["form"] == "10-K") | (df["fp"] == "FY")].copy()
        if annual.empty:
            return pd.DataFrame()
        annual = annual.sort_values(["cik", "ticker", "metric_name", "fy", "filed"])
        # "last by filed" selection: the winning fact per (cik, ticker, metric, fy)
        # is the last row after sorting by filed. Carry value AND its provenance
        # (accn/form/filed) from the SAME winning row so source matches value
        # exactly (R1). Do NOT introduce a different selection rule.
        last = annual.groupby(["cik", "ticker", "metric_name", "fy"], as_index=False).last()
        pivot = last.pivot_table(
            index=["cik", "ticker", "fy"],
            columns="metric_name",
            values="value",
            aggfunc="last",
        ).reset_index()
        # Parallel pivots for provenance, using the same winning-row `last` frame.
        # P0.4-fix D2: carry fp from the same winning row (DEC-009/AC7). fy is
        # already the pivot index, so it does not need a separate source pivot
        # (using fy as both index and values causes a duplicate-column error).
        for src_col, out_col in [
            ("accn", "source_accn"),
            ("form", "source_form"),
            ("filed", "source_filing_date"),
            ("fp", "source_fp"),
        ]:
            src_pivot = last.pivot_table(
                index=["cik", "ticker", "fy"],
                columns="metric_name",
                values=src_col,
                aggfunc="last",
            ).reset_index()
            # Rename metric columns to {metric}_{out_col} to avoid collisions
            src_pivot = src_pivot.rename(
                columns={c: f"{c}_{out_col}" for c in src_pivot.columns if c not in ("cik", "ticker", "fy")}
            )
            pivot = pivot.merge(src_pivot, on=["cik", "ticker", "fy"], how="left")
        return pivot

    def _latest_annual_filed(self, cik: str, max_fy: int) -> pd.Timestamp | None:
        facts = self._facts_by_cik.get(cik)
        if facts is None:
            return None
        annual = facts[
            (facts["fy"] == max_fy)
            & (facts["metric_name"] == "revenue")
            & ((facts["form"] == "10-K") | (facts["fp"] == "FY"))
        ]
        if annual.empty:
            return None
        return pd.to_datetime(annual["filed"].max())

    def _build_ttm(self, cik: str, metric_name: str) -> dict[str, Any] | None:
        facts = self._facts_by_cik.get(cik)
        if facts is None:
            return None
        return build_ttm(facts, cik, metric_name, self.analysis_date)

    def _should_use_ttm(self, cik: str, max_fy: int) -> bool:
        latest_filed = self._latest_annual_filed(cik, max_fy)
        if latest_filed is None:
            return False
        staleness = pd.to_datetime(self.analysis_date) - latest_filed
        return staleness >= pd.Timedelta(days=183)

    def calculate(self) -> pd.DataFrame:
        pivot = self._pivot_yearly()
        if pivot.empty:
            logger.warning("No annual normalized facts found; cannot calculate metrics")
            return pd.DataFrame()

        rows: list[dict[str, Any]] = []
        sources_rows: list[dict[str, Any]] = []
        for (cik, ticker), grp in pivot.groupby(["cik", "ticker"]):
            ticker = str(ticker)
            max_fy = int(grp["fy"].max())
            cur = grp[grp["fy"] == max_fy].iloc[0]
            prev_rows = grp[grp["fy"] == max_fy - 1]
            prev = prev_rows.iloc[0] if not prev_rows.empty else None

            historical_years = int(grp["fy"].nunique())
            min_hist = self.app.analysis.min_historical_years

            def get(row: pd.Series | None, col: str) -> float:
                if row is None:
                    return np.nan
                return _to_float(row.get(col, np.nan))

            def get_source(row: pd.Series | None, metric: str) -> dict[str, Any]:
                """Return the provenance {accn, form, filing_date, fy, fp} for the
                winning fact of `metric` from a pivot row. The pivot carries
                {metric}_source_accn/_source_form/_source_filing_date/_source_fp
                columns produced by _pivot_yearly from the same winning row as
                the value (R1). fy comes from the pivot index (the winning fact's
                fiscal year). Returns all-None if unavailable."""
                empty = {"accn": None, "form": None, "filing_date": None, "fy": None, "fp": None}
                if row is None:
                    return empty
                accn = row.get(f"{metric}_source_accn", None)
                form = row.get(f"{metric}_source_form", None)
                filed = row.get(f"{metric}_source_filing_date", None)
                fp = row.get(f"{metric}_source_fp", None)
                # fy is the pivot index fy = the winning fact's fiscal year.
                fy = row.get("fy", None)
                return {
                    "accn": accn if pd.notna(accn) else None,
                    "form": form if pd.notna(form) else None,
                    "filing_date": filed if pd.notna(filed) else None,
                    "fy": int(fy) if pd.notna(fy) else None,
                    "fp": fp if pd.notna(fp) else None,
                }

            # Per-output-metric provenance map: metric_name -> source dict.
            # For annual metrics the source is the winning fact's accn/form/filed
            # carried through the pivot (R1). Derived ratios inherit the source of
            # their primary input (the income-statement line on the same FY row,
            # which comes from the same 10-K filing). TTM-overridden metrics get
            # the TTM composite marker (DEC-010).
            sources: dict[str, dict[str, Any]] = {}

            revenue = get(cur, "revenue")
            revenue_prev = get(prev, "revenue")
            gross_profit = get(cur, "gross_profit")
            operating_income = get(cur, "operating_income")
            net_income = get(cur, "net_income")
            eps = get(cur, "eps_diluted")
            eps_prev = get(prev, "eps_diluted")
            total_assets = get(cur, "total_assets")
            equity = get(cur, "equity")
            cash = get(cur, "cash")
            total_debt = get(cur, "total_debt")
            ocf = get(cur, "operating_cash_flow")
            capex = get(cur, "capital_expenditure")
            diluted_shares = get(cur, "diluted_shares")
            diluted_shares_prev = get(prev, "diluted_shares")
            current_assets = get(cur, "current_assets")
            current_liabilities = get(cur, "current_liabilities")
            income_tax = get(cur, "income_tax")
            income_before_tax = get(cur, "income_before_tax")
            depreciation_amortization = get(cur, "depreciation_amortization")

            # Capture annual provenance for each raw input metric from the cur row.
            annual_sources: dict[str, dict[str, Any]] = {}
            for m in [
                "revenue", "gross_profit", "operating_income", "net_income",
                "eps_diluted", "total_assets", "equity", "cash", "total_debt",
                "operating_cash_flow", "capital_expenditure", "diluted_shares",
                "current_assets", "current_liabilities", "income_tax",
                "income_before_tax", "depreciation_amortization",
            ]:
                annual_sources[m] = get_source(cur, m)

            # Use TTM when the latest 10-K is more than 6 months stale
            use_ttm = self._should_use_ttm(cik, max_fy)
            if use_ttm:
                ttm_revenue = self._build_ttm(cik, "revenue")
                ttm_oi = self._build_ttm(cik, "operating_income")
                ttm_ni = self._build_ttm(cik, "net_income")
                ttm_ocf = self._build_ttm(cik, "operating_cash_flow")
                ttm_capex = self._build_ttm(cik, "capital_expenditure")
                if ttm_revenue is not None:
                    revenue = ttm_revenue["value"]
                    # Previous-year TTM for YoY growth
                    prev_date = pd.to_datetime(self.analysis_date) - pd.DateOffset(years=1)
                    ttm_rev_prev = build_ttm(
                        self._facts_by_cik.get(cik, self.facts.iloc[:0]),
                        cik, "revenue", prev_date.date(),
                    )
                    revenue_prev = ttm_rev_prev["value"] if ttm_rev_prev is not None else np.nan
                if ttm_oi is not None:
                    operating_income = ttm_oi["value"]
                if ttm_ni is not None:
                    net_income = ttm_ni["value"]
                if ttm_ocf is not None:
                    ocf = ttm_ocf["value"]
                if ttm_capex is not None:
                    capex = ttm_capex["value"]

            # Free cash flow: if CapEx is negative (cash outflow), add it to OCF
            if pd.notna(capex):
                if capex < 0:
                    fcf = ocf + capex
                else:
                    fcf = ocf - capex
            else:
                fcf = np.nan

            fcf_prev = np.nan  # not available without previous OCF/CAPEX

            # Margins and returns
            gross_margin = gross_profit / revenue if pd.notna(gross_profit) and pd.notna(revenue) and revenue else np.nan
            operating_margin = operating_income / revenue if pd.notna(operating_income) and pd.notna(revenue) and revenue else np.nan
            net_margin = net_income / revenue if pd.notna(net_income) and pd.notna(revenue) and revenue else np.nan
            roa = net_income / total_assets if pd.notna(net_income) and pd.notna(total_assets) and total_assets else np.nan
            roe = net_income / equity if pd.notna(net_income) and pd.notna(equity) and equity else np.nan

            # Effective tax rate: data-driven if available, otherwise 21% placeholder
            if (
                pd.notna(income_tax)
                and pd.notna(income_before_tax)
                and income_before_tax > 0
                and income_tax >= 0
            ):
                effective_tax_rate = income_tax / income_before_tax
                if 0.0 < effective_tax_rate < 1.0:
                    tax_rate = effective_tax_rate
                else:
                    tax_rate = 0.21
            else:
                tax_rate = 0.21

            # ROIC: NOPAT = OperatingIncome * (1 - effective_tax_rate)
            invested_capital = (total_debt + equity - cash) if pd.notna(total_debt) and pd.notna(equity) and pd.notna(cash) else np.nan
            nopat = operating_income * (1 - tax_rate) if pd.notna(operating_income) else np.nan
            roic = nopat / invested_capital if pd.notna(nopat) and pd.notna(invested_capital) and invested_capital else np.nan

            # Balance sheet
            net_debt = (total_debt - cash) if pd.notna(total_debt) and pd.notna(cash) else np.nan
            debt_to_equity = total_debt / equity if pd.notna(total_debt) and pd.notna(equity) and equity else np.nan
            current_ratio = current_assets / current_liabilities if pd.notna(current_assets) and pd.notna(current_liabilities) and current_liabilities else np.nan

            # EBITDA: operating income + D&A when available; otherwise operating income alone
            if pd.notna(operating_income) and pd.notna(depreciation_amortization):
                ebitda = operating_income + depreciation_amortization
            else:
                ebitda = operating_income if pd.notna(operating_income) else np.nan
            net_debt_to_ebitda = net_debt / ebitda if pd.notna(net_debt) and pd.notna(ebitda) and ebitda else np.nan

            # Growth
            revenue_growth = revenue / revenue_prev - 1 if pd.notna(revenue) and pd.notna(revenue_prev) and revenue_prev else np.nan
            eps_growth = eps / eps_prev - 1 if pd.notna(eps) and pd.notna(eps_prev) and eps_prev and eps > 0 and eps_prev > 0 else np.nan
            fcf_growth = np.nan

            # CAGR over min_historical_years if available; otherwise use the longest span
            target_fy = max_fy - min_hist
            target_rows = grp[grp["fy"] == target_fy]
            if not target_rows.empty:
                revenue_ago = _to_float(target_rows.iloc[-1]["revenue"])
                cagr_years = min_hist
            else:
                min_fy = int(grp["fy"].min())
                min_rows = grp[grp["fy"] == min_fy]
                revenue_ago = _to_float(min_rows.iloc[-1]["revenue"]) if not min_rows.empty else np.nan
                cagr_years = max_fy - min_fy

            if (
                not use_ttm
                and pd.notna(revenue)
                and pd.notna(revenue_ago)
                and revenue > 0
                and revenue_ago > 0
                and cagr_years > 0
            ):
                revenue_cagr = (revenue / revenue_ago) ** (1 / cagr_years) - 1
            else:
                revenue_cagr = np.nan

            fcf_margin = fcf / revenue if pd.notna(fcf) and pd.notna(revenue) and revenue else np.nan
            ocf_to_net_income = ocf / net_income if pd.notna(ocf) and pd.notna(net_income) and net_income else np.nan
            share_dilution = diluted_shares / diluted_shares_prev - 1 if pd.notna(diluted_shares) and pd.notna(diluted_shares_prev) and diluted_shares_prev else np.nan

            # Multi-year stability using all available annual data
            yearly_revenue: list[float] = []
            yearly_op_margin: list[float] = []
            yearly_fcf_margin: list[float] = []
            for fy_val in sorted(grp["fy"].unique()):
                fy_row = grp[grp["fy"] == fy_val].iloc[-1]
                fy_rev = _to_float(fy_row.get("revenue"))
                fy_op = _to_float(fy_row.get("operating_income"))
                fy_ocf = _to_float(fy_row.get("operating_cash_flow"))
                fy_capex = _to_float(fy_row.get("capital_expenditure"))
                if pd.notna(fy_rev) and fy_rev > 0:
                    yearly_revenue.append(fy_rev)
                    if pd.notna(fy_op):
                        yearly_op_margin.append(fy_op / fy_rev)
                    if pd.notna(fy_ocf):
                        if pd.notna(fy_capex):
                            fy_fcf = fy_ocf + fy_capex if fy_capex < 0 else fy_ocf - fy_capex
                        else:
                            fy_fcf = fy_ocf
                        yearly_fcf_margin.append(fy_fcf / fy_rev)

            revenue_growth_consistency = _growth_consistency(yearly_revenue)
            operating_margin_stability = _consistency_score(yearly_op_margin)
            fcf_consistency = _consistency_score(yearly_fcf_margin)

            # Latest available date and fiscal-period label
            cik_facts = self._facts_by_cik.get(cik, self.facts.iloc[:0])
            latest_filing = cik_facts["available_date"].max()

            if use_ttm:
                period_facts = cik_facts[cik_facts.get("fp", "") != "FY"]
                if not period_facts.empty:
                    max_end = period_facts["end_date"].max()
                    period_rows = period_facts[period_facts["end_date"] == max_end]
                    if not period_rows.empty:
                        fp = str(period_rows.iloc[0].get("fp", "")) if pd.notna(period_rows.iloc[0].get("fp")) else ""
                        fy = int(period_rows.iloc[0]["fy"]) if pd.notna(period_rows.iloc[0].get("fy")) else max_fy
                        latest_fiscal_period = f"TTM {fp} FY{fy}" if fp else f"TTM FY{max_fy}"
                    else:
                        latest_fiscal_period = f"TTM FY{max_fy}"
                else:
                    latest_fiscal_period = f"TTM FY{max_fy}"
            else:
                latest_fiscal_period = f"FY{max_fy}"

            # --- Build per-output-metric provenance (R2) ---
            # TTM composite source marker (DEC-010): no fabricated accn.
            # P0.4-fix D2: fp='TTM'; fy = latest quarter's fy (convention per D2).
            ttm_source = {"accn": None, "form": "TTM", "filing_date": None, "fy": None, "fp": "TTM"}
            if use_ttm:
                # source_filing_date for TTM = latest-filed quarter's filed date.
                # All TTM metrics share the latest-filed quarter among those built.
                ttm_filed_candidates = []
                ttm_fy_candidates = []
                for ttm_res in (ttm_revenue, ttm_oi, ttm_ni, ttm_ocf, ttm_capex):
                    if ttm_res is not None and pd.notna(ttm_res.get("filed")):
                        ttm_filed_candidates.append(pd.to_datetime(ttm_res["filed"]))
                        ttm_fy_candidates.append(ttm_res.get("fy"))
                if ttm_filed_candidates:
                    max_filed = max(ttm_filed_candidates)
                    ttm_source["filing_date"] = max_filed
                    # fy = the latest-filed quarter's fy (build_ttm returns the
                    # latest quarter's fy; all TTM metrics share the same latest
                    # quarter). Use the fy from the result with the latest filed
                    # date for consistency with source_filing_date (D2/DEC-010).
                    max_idx = ttm_filed_candidates.index(max_filed)
                    ttm_source["fy"] = ttm_fy_candidates[max_idx]

            # Map each output metric to its source. Raw metrics inherit the
            # annual source of their input fact; TTM-overridden metrics get the
            # TTM marker. Derived ratios inherit the source of their primary
            # income-statement / balance-sheet input (same FY 10-K filing).
            def src_for(metric: str) -> dict[str, Any]:
                return annual_sources.get(metric, {"accn": None, "form": None, "filing_date": None, "fy": None, "fp": None})

            # TTM overrides: these metrics were replaced by TTM values above.
            ttm_metrics = set()
            if use_ttm:
                if ttm_revenue is not None:
                    ttm_metrics.add("revenue")
                if ttm_oi is not None:
                    ttm_metrics.add("operating_income")
                if ttm_ni is not None:
                    ttm_metrics.add("net_income")
                if ttm_ocf is not None:
                    ttm_metrics.add("operating_cash_flow")
                if ttm_capex is not None:
                    ttm_metrics.add("capital_expenditure")

            # Output metric -> primary input metric for source attribution.
            # Ratios derive from the numerator/denominator on the same FY row,
            # so they share that 10-K's accn/form/filed.
            metric_input_map = {
                "revenue": "revenue",
                "gross_profit": "gross_profit",
                "operating_income": "operating_income",
                "net_income": "net_income",
                "eps_diluted": "eps_diluted",
                "total_assets": "total_assets",
                "equity": "equity",
                "cash": "cash",
                "total_debt": "total_debt",
                "operating_cash_flow": "operating_cash_flow",
                "capital_expenditure": "capital_expenditure",
                "diluted_shares": "diluted_shares",
                "current_assets": "current_assets",
                "current_liabilities": "current_liabilities",
                "income_tax": "income_tax",
                "income_before_tax": "income_before_tax",
                "depreciation_amortization": "depreciation_amortization",
                "gross_margin": "revenue",
                "operating_margin": "revenue",
                "net_margin": "revenue",
                "roa": "net_income",
                "roe": "net_income",
                "roic": "operating_income",
                "fcf": "operating_cash_flow",
                "fcf_margin": "revenue",
                "ocf_to_net_income": "operating_cash_flow",
                "net_debt": "total_debt",
                "debt_to_equity": "total_debt",
                "current_ratio": "current_assets",
                "net_debt_to_ebitda": "total_debt",
                "revenue_growth": "revenue",
                "revenue_cagr": "revenue",
                "eps_growth": "eps_diluted",
                "fcf_growth": "operating_cash_flow",
                "share_dilution": "diluted_shares",
                "revenue_growth_consistency": "revenue",
                "operating_margin_stability": "operating_income",
                "fcf_consistency": "operating_cash_flow",
            }

            # Consistency/stability metrics are computed from multi-year annual
            # pivot rows (not TTM), so they keep annual provenance even when TTM
            # is used for the headline metrics.
            annual_only_metrics = {
                "revenue_growth_consistency",
                "operating_margin_stability",
                "fcf_consistency",
                "revenue_cagr",
            }

            def latest_annual_source(metric: str) -> dict[str, Any]:
                """Find the latest fiscal year (in the pivot group) where `metric`
                has a non-null value, and return that fact's provenance. Used for
                multi-year consistency metrics whose source is not tied to a
                single fiscal year."""
                empty = {"accn": None, "form": None, "filing_date": None, "fy": None, "fp": None}
                for fy_val in sorted(grp["fy"].unique(), reverse=True):
                    s = get_source(grp[grp["fy"] == fy_val].iloc[0], metric)
                    if s.get("accn") is not None or s.get("form") is not None:
                        return s
                return empty

            sources: dict[str, dict[str, Any]] = {}
            for out_metric, inp_metric in metric_input_map.items():
                # If the output metric OR its primary input was TTM-overridden,
                # the derived metric is also TTM-sourced (DEC-010) — unless the
                # metric is explicitly annual-only (computed from annual history).
                if out_metric in annual_only_metrics:
                    # Consistency metrics span multiple years; attribute to the
                    # latest fiscal year that actually has the input metric.
                    sources[out_metric] = latest_annual_source(inp_metric)
                elif out_metric in ttm_metrics or inp_metric in ttm_metrics:
                    sources[out_metric] = ttm_source
                else:
                    sources[out_metric] = src_for(inp_metric)

            # Per-ticker primary source (R4): the filing that sourced the most
            # non-null metrics for this ticker; ties broken by latest filing_date.
            source_counter: dict[tuple, int] = {}
            source_filed: dict[tuple, Any] = {}
            for m, s in sources.items():
                accn = s.get("accn")
                form = s.get("form")
                filed = s.get("filing_date")
                # Only count metrics that actually have a value (checked later via
                # the metric value); here we count all attributed sources. The
                # primary-source selection below is restricted to metrics with
                # non-null values by checking the local variable.
                if m in ttm_metrics:
                    # TTM metrics: count under the TTM marker key.
                    key = (None, "TTM", filed)
                else:
                    key = (accn, form, filed)
                if accn is None and form is None:
                    continue
                source_counter[key] = source_counter.get(key, 0) + 1
                if filed is not None and pd.notna(filed):
                    fd = pd.to_datetime(filed)
                    if key not in source_filed or fd > source_filed[key]:
                        source_filed[key] = fd

            primary_key = None
            if source_counter:
                # Pick the key with the most metrics; tie-break by latest filing_date.
                primary_key = max(
                    source_counter.keys(),
                    key=lambda k: (source_counter[k], source_filed.get(k, pd.Timestamp.min)),
                )
            if primary_key is not None:
                primary_accn, primary_form, primary_filed = primary_key
            else:
                # No annual/TTM source attributed (e.g. all metrics NaN).
                primary_accn, primary_form, primary_filed = None, None, None

            rows.append(
                {
                    "cik": cik,
                    "ticker": ticker,
                    "company_name": "",  # filled later
                    "historical_years": historical_years,
                    "revenue": revenue,
                    "revenue_growth": revenue_growth,
                    "revenue_cagr": revenue_cagr,
                    "eps_growth": eps_growth,
                    "gross_margin": gross_margin,
                    "operating_margin": operating_margin,
                    "net_margin": net_margin,
                    "roa": roa,
                    "roe": roe,
                    "roic": roic,
                    "fcf": fcf,
                    "fcf_growth": fcf_growth,
                    "fcf_margin": fcf_margin,
                    "ocf_to_net_income": ocf_to_net_income,
                    "cash": cash,
                    "total_debt": total_debt,
                    "net_debt": net_debt,
                    "debt_to_equity": debt_to_equity,
                    "current_ratio": current_ratio,
                    "net_debt_to_ebitda": net_debt_to_ebitda,
                    "share_dilution": share_dilution,
                    "revenue_growth_consistency": revenue_growth_consistency,
                    "operating_margin_stability": operating_margin_stability,
                    "fcf_consistency": fcf_consistency,
                    "available_date": latest_filing,
                    "latest_fiscal_period": latest_fiscal_period,
                    "latest_filing_date": latest_filing,
                    "primary_source_accn": primary_accn,
                    "primary_source_form": primary_form,
                    "primary_source_filing_date": primary_filed,
                }
            )
            # Collect per-metric provenance rows for the long table (R2).
            for out_metric, s in sources.items():
                # Only emit a source row if the metric value is non-null.
                val = locals().get(out_metric, np.nan)
                if pd.isna(val):
                    continue
                # P0.4-fix D1: period_type must follow source_form — if the
                # metric's source_form is 'TTM' (raw TTM or a derived ratio whose
                # primary input was TTM-overridden), period_type must be 'ttm'.
                # This is a metadata-only label fix; it does NOT change which
                # facts are selected or the metric value (no-silent-change rule).
                sources_rows.append(
                    {
                        "cik": cik,
                        "ticker": ticker,
                        "metric_name": out_metric,
                        "source_accn": s.get("accn"),
                        "source_form": s.get("form"),
                        "source_filing_date": s.get("filing_date"),
                        "period_type": "ttm" if s.get("form") == "TTM" else "annual",
                        "fy": s.get("fy"),
                        "fp": s.get("fp"),
                    }
                )

        metrics = pd.DataFrame(rows)
        # Fetch company names and sector/industry/peer labels.
        # Merge on ticker because companies may contain multiple share classes
        # (different tickers) for the same cik.
        companies = self.db.query_df("SELECT cik, ticker, company_name, sic, sic_description FROM companies")
        if not companies.empty:
            # Keep only the metadata columns we need; cik is already in metrics.
            companies = companies[["ticker", "company_name", "sic", "sic_description"]]
            metrics = metrics.merge(companies, on="ticker", how="left", suffixes=("", "_comp"))
            if "company_name_comp" in metrics.columns and "company_name" in metrics.columns:
                metrics["company_name"] = (
                    metrics["company_name"]
                    .replace("", np.nan)
                    .fillna(metrics["company_name_comp"])
                )
                metrics = metrics.drop(columns=["company_name_comp"])
            for col in ("sic", "sic_description"):
                if col not in metrics.columns:
                    metrics[col] = "Unknown"
                else:
                    metrics[col] = metrics[col].fillna("Unknown")

        # P3.6/P3.7: labels resolve by methodology_version — P2.0 uses
        # the consolidated ticker-based observation resolver (latest
        # eligible observation ≤ analysis_date, fail-closed on
        # ineligible); P1.0 uses the effective-dated SIC classifier.
        # Either way: labels are never read from the timeless companies
        # cache for production resolution.
        ranking_cfg = load_ranking_config()
        if getattr(ranking_cfg, "methodology_version", "P1.0") == "P2.0":
            from .classification import p2_labels
            _map = p2_labels(self.db, metrics["ticker"].tolist(),
                             self.analysis_date)
            metrics["sector"] = metrics["ticker"].map(
                lambda t: _map.get(t, ("Unknown", "Unknown"))[0])
            metrics["industry"] = metrics["ticker"].map(
                lambda t: _map.get(t, ("Unknown", "Unknown"))[1])
            metrics["peer_group"] = metrics["industry"]
        else:
            from .sector import SectorClassifier
            clf = SectorClassifier()
            if "sic" in metrics.columns:
                resolved = metrics["sic"].apply(
                    lambda s: clf.classify(s, as_of=self.analysis_date))
                metrics["sector"] = resolved.str[0]
                metrics["industry"] = resolved.str[1]
                metrics["peer_group"] = resolved.str[2]
            else:
                metrics["sector"] = "Unknown"
                metrics["industry"] = "Unknown"
                metrics["peer_group"] = "Unknown"

        # Data quality: percentage of ranking factors with non-missing values,
        # then adjusted downward for shorter-than-desired histories
        ranking = load_ranking_config()
        all_factors = set(ranking.all_factor_names())
        present = [c for c in metrics.columns if c in all_factors]
        metrics["data_quality_score"] = (
            100.0 * metrics[present].notna().sum(axis=1) / len(present)
        )
        min_hist = self.app.analysis.min_historical_years
        if "historical_years" in metrics.columns:
            history_factor = (
                metrics["historical_years"].clip(upper=min_hist) / min_hist
            )
            metrics["data_quality_score"] = metrics["data_quality_score"] * history_factor

        # Attach per-metric provenance for store() to persist (R2). Carried via
        # DataFrame.attrs as a list of dicts (not a DataFrame, to avoid ambiguous
        # truth-value errors when pandas compares attrs during concat/merge).
        metrics.attrs["_metric_sources"] = sources_rows
        return metrics

    def store(self, metrics: pd.DataFrame, analysis_date: date | None = None) -> None:
        if metrics.empty:
            return
        today = analysis_date or date.today()
        exclude = {
            "cik",
            "ticker",
            "company_name",
            "available_date",
            "latest_fiscal_period",
            "latest_filing_date",
            "data_quality_score",
            "sic",
            "sic_description",
            "sector",
            "industry",
            "peer_group",
            # Per-ticker provenance summary (R4) — not per-metric; persisted on
            # ranking_results via store_ranking, not in the long metrics table.
            "primary_source_accn",
            "primary_source_form",
            "primary_source_filing_date",
            # historical_years is a metadata count, not a filing-sourced metric;
            # exclude it from the long metrics table (no filing provenance applies).
            "historical_years",
        }
        value_vars = [c for c in metrics.columns if c not in exclude]
        long = metrics.melt(
            id_vars=["cik", "ticker", "available_date"],
            value_vars=value_vars,
            var_name="metric_name",
            value_name="metric_value",
        )
        long = long[long["metric_value"].notna()].copy()
        if long.empty:
            return
        long["metric_value"] = long["metric_value"].apply(_to_float)
        long = long[long["metric_value"].notna()]
        long["analysis_date"] = today
        long["period_end"] = long["available_date"]
        long["period_type"] = "annual"
        long["source_accn"] = None
        long["source_form"] = None
        long["source_filing_date"] = None
        # P0.4-fix D2: fy/fp defaults (overridden by per-metric provenance merge).
        long["fy"] = None
        long["fp"] = None

        # Merge per-metric provenance (R2) carried via attrs from calculate().
        metric_sources = metrics.attrs.get("_metric_sources")
        if metric_sources:
            ms = pd.DataFrame(metric_sources)
            if "source_filing_date" in ms.columns:
                ms["source_filing_date"] = pd.to_datetime(ms["source_filing_date"], errors="coerce")
            # P0.4-fix D2: include fy/fp in the provenance merge.
            merge_cols = ["ticker", "metric_name", "source_accn", "source_form",
                          "source_filing_date", "period_type", "fy", "fp"]
            long = long.merge(
                ms[merge_cols],
                on=["ticker", "metric_name"],
                how="left",
                suffixes=("", "_src"),
            )
            # Apply the source values (override the defaults set above).
            for col in ("source_accn", "source_form", "source_filing_date", "period_type", "fy", "fp"):
                src_col = f"{col}_src"
                if src_col in long.columns:
                    long[col] = long[src_col]
                    long = long.drop(columns=[src_col])

        self.db._con.execute("DELETE FROM fundamental_metrics WHERE analysis_date = ?", [today])
        self.db._con.register("metrics_df", long)
        self.db._con.execute(
            """
            INSERT INTO fundamental_metrics
                (cik, ticker, analysis_date, available_date, period_end, period_type, metric_name, metric_value, source_accn, source_form, source_filing_date, fy, fp)
            SELECT cik, ticker, analysis_date, available_date, period_end, period_type, metric_name, metric_value, source_accn, source_form, source_filing_date, fy, fp
            FROM metrics_df
            """
        )
        self.db._con.unregister("metrics_df")
