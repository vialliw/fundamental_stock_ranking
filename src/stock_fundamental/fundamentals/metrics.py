from __future__ import annotations

import logging
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from ..config.loader import load_app_config, load_ranking_config
from ..config.models import AppConfig
from ..storage.duckdb import DuckDBManager

logger = logging.getLogger(__name__)


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return np.nan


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

    def calculate(self) -> pd.DataFrame:
        pivot = self._pivot_yearly()
        if pivot.empty:
            logger.warning("No annual normalized facts found; cannot calculate metrics")
            return pd.DataFrame()

        rows: list[dict[str, Any]] = []
        for cik, grp in pivot.groupby("cik"):
            ticker = str(grp["ticker"].iloc[0])
            max_fy = int(grp["fy"].max())
            cur = grp[grp["fy"] == max_fy].iloc[0]
            prev_rows = grp[grp["fy"] == max_fy - 1]
            prev = prev_rows.iloc[0] if not prev_rows.empty else None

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

            # ROIC: NOPAT = OperatingIncome * (1 - effective_tax_rate); use 21% placeholder
            tax_rate = 0.21
            invested_capital = (total_debt + equity - cash) if pd.notna(total_debt) and pd.notna(equity) and pd.notna(cash) else np.nan
            nopat = operating_income * (1 - tax_rate) if pd.notna(operating_income) else np.nan
            roic = nopat / invested_capital if pd.notna(nopat) and pd.notna(invested_capital) and invested_capital else np.nan

            # Balance sheet
            net_debt = (total_debt - cash) if pd.notna(total_debt) and pd.notna(cash) else np.nan
            debt_to_equity = total_debt / equity if pd.notna(total_debt) and pd.notna(equity) and equity else np.nan
            current_ratio = current_assets / current_liabilities if pd.notna(current_assets) and pd.notna(current_liabilities) and current_liabilities else np.nan

            # EBITDA proxy: operating income (documented limitation)
            ebitda = operating_income if pd.notna(operating_income) and operating_income else np.nan
            net_debt_to_ebitda = net_debt / ebitda if pd.notna(net_debt) and pd.notna(ebitda) and ebitda else np.nan

            # Growth
            revenue_growth = revenue / revenue_prev - 1 if pd.notna(revenue) and pd.notna(revenue_prev) and revenue_prev else np.nan
            eps_growth = eps / eps_prev - 1 if pd.notna(eps) and pd.notna(eps_prev) and eps_prev and eps > 0 and eps_prev > 0 else np.nan
            fcf_growth = np.nan
            revenue_cagr = revenue_growth  # V1 simplification when only one prior year

            fcf_margin = fcf / revenue if pd.notna(fcf) and pd.notna(revenue) and revenue else np.nan
            ocf_to_net_income = ocf / net_income if pd.notna(ocf) and pd.notna(net_income) and net_income else np.nan
            share_dilution = diluted_shares / diluted_shares_prev - 1 if pd.notna(diluted_shares) and pd.notna(diluted_shares_prev) and diluted_shares_prev else np.nan

            # Stability (placeholder: more years needed for a robust estimate)
            revenue_growth_consistency = np.nan
            operating_margin_stability = np.nan
            fcf_consistency = np.nan

            # Latest available date
            cik_facts = self.facts[self.facts["cik"] == cik]
            latest_filing = cik_facts["available_date"].max()
            latest_fiscal_period = str(cur.get("fp", "")) if "fp" in cur.index else None

            rows.append(
                {
                    "cik": cik,
                    "ticker": ticker,
                    "company_name": "",  # filled later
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
        # Fetch company names
        companies = self.db.query_df("SELECT cik, company_name FROM companies")
        if not companies.empty:
            metrics = metrics.merge(companies, on="cik", how="left", suffixes=("", "_comp"))
            if "company_name_comp" in metrics.columns and "company_name" in metrics.columns:
                metrics["company_name"] = (
                    metrics["company_name"]
                    .replace("", np.nan)
                    .fillna(metrics["company_name_comp"])
                )
                metrics = metrics.drop(columns=["company_name_comp"])

        # Data quality: percentage of ranking factors with non-missing values
        ranking = load_ranking_config()
        all_factors = set(ranking.all_factor_names())
        present = [c for c in metrics.columns if c in all_factors]
        metrics["data_quality_score"] = (
            100.0 * metrics[present].notna().sum(axis=1) / len(present)
        )

        return metrics

    def store(self, metrics: pd.DataFrame, analysis_date: date | None = None) -> None:
        if metrics.empty:
            return
        today = analysis_date or date.today()
        rows: list[dict[str, Any]] = []
        for _, row in metrics.iterrows():
            for col in row.index:
                if col in ["cik", "ticker", "company_name", "available_date", "latest_fiscal_period", "latest_filing_date", "data_quality_score"]:
                    continue
                val = _to_float(row[col])
                if pd.notna(val):
                    rows.append(
                        {
                            "cik": row["cik"],
                            "ticker": row["ticker"],
                            "available_date": row["available_date"],
                            "period_end": row["available_date"],
                            "period_type": "annual",
                            "metric_name": col,
                            "metric_value": val,
                            "source_accn": None,
                        }
                    )
        self.db._con.execute("DELETE FROM fundamental_metrics WHERE TRUE")
        if rows:
            df = pd.DataFrame(rows)
            self.db._con.register("metrics_df", df)
            self.db._con.execute(
                """
                INSERT INTO fundamental_metrics
                SELECT cik, ticker, available_date, period_end, period_type, metric_name, metric_value, source_accn
                FROM metrics_df
                """
            )
            self.db._con.unregister("metrics_df")
