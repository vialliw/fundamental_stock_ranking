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

    def _load_facts(self) -> pd.DataFrame:
        df = self.db.query_df("SELECT * FROM normalized_facts")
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
        annual_years = self.app.analysis.annual_periods
        quarterly_years = int(ceil(self.app.analysis.quarterly_periods / 4))
        min_fy = self.analysis_date.year - max(annual_years, quarterly_years)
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
        last = annual.groupby(["cik", "ticker", "metric_name", "fy"], as_index=False).last()
        pivot = last.pivot_table(
            index=["cik", "ticker", "fy"],
            columns="metric_name",
            values="value",
            aggfunc="last",
        ).reset_index()
        return pivot

    def _latest_annual_filed(self, cik: str, max_fy: int) -> pd.Timestamp | None:
        annual = self.facts[
            (self.facts["cik"] == cik)
            & (self.facts["fy"] == max_fy)
            & (self.facts["metric_name"] == "revenue")
            & ((self.facts["form"] == "10-K") | (self.facts["fp"] == "FY"))
        ]
        if annual.empty:
            return None
        return pd.to_datetime(annual["filed"].max())

    def _build_ttm(self, cik: str, metric_name: str) -> dict[str, Any] | None:
        return build_ttm(self.facts, cik, metric_name, self.analysis_date)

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
                    ttm_rev_prev = build_ttm(self.facts, cik, "revenue", prev_date.date())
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
            cik_facts = self.facts[self.facts["cik"] == cik]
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
                }
            )

        metrics = pd.DataFrame(rows)
        # Fetch company names and sector/industry/peer labels.
        # Merge on ticker because companies may contain multiple share classes
        # (different tickers) for the same cik.
        companies = self.db.query_df("SELECT cik, ticker, company_name, sector, industry, peer_group FROM companies")
        if not companies.empty:
            # Keep only the metadata columns we need; cik is already in metrics.
            companies = companies[["ticker", "company_name", "sector", "industry", "peer_group"]]
            metrics = metrics.merge(companies, on="ticker", how="left", suffixes=("", "_comp"))
            if "company_name_comp" in metrics.columns and "company_name" in metrics.columns:
                metrics["company_name"] = (
                    metrics["company_name"]
                    .replace("", np.nan)
                    .fillna(metrics["company_name_comp"])
                )
                metrics = metrics.drop(columns=["company_name_comp"])
            if "sector" not in metrics.columns:
                metrics["sector"] = "Unknown"
            if "industry" not in metrics.columns:
                metrics["industry"] = "Unknown"
            if "peer_group" not in metrics.columns:
                metrics["peer_group"] = "Unknown"
            else:
                metrics["peer_group"] = metrics["peer_group"].fillna("Unknown")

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
            "sector",
            "industry",
            "peer_group",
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

        self.db._con.execute("DELETE FROM fundamental_metrics WHERE analysis_date = ?", [today])
        self.db._con.register("metrics_df", long)
        self.db._con.execute(
            """
            INSERT INTO fundamental_metrics
                (cik, ticker, analysis_date, available_date, period_end, period_type, metric_name, metric_value, source_accn)
            SELECT cik, ticker, analysis_date, available_date, period_end, period_type, metric_name, metric_value, source_accn
            FROM metrics_df
            """
        )
        self.db._con.unregister("metrics_df")
