"""Sector deep-dive report v0.3 — implements the external-review executable
spec (rev/fsr_sector_report_v1_advices.md, "Sector Deep-Dive Report —
Executable Specification v0.3").

Inputs : data/output/ranking_<date>.parquet  (scores, fundamentals, valuation)
         data/fundamentals.duckdb            (market_prices, fundamental_metrics)
Outputs: data/output/sector_report_v03_<date>/   (tables + manifest)
         docs/reports/sector_analysis_semis_healthcare_<date>_v03.md

Deterministic: identical inputs -> identical outputs (sorted exports).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]

SEMI_INDUSTRIES = {"Semiconductors", "Semiconductor Equipment & Materials"}
HEALTHCARE_SECTOR = "Healthcare"
BIOTECH_INDUSTRY = "Biotechnology"

# Spec thresholds (Section 2)
RET_INFLATED = 0.50
EXCESS_INFLATED_PP = 0.20
RET_EXTREME = 1.00
EXCESS_EXTREME_PP = 0.40
THIN_OM, THIN_FCF = 0.10, 0.05
STRONG_PROFIT, WEAK_PROFIT = 70.0, 40.0
LEVERAGE_NDE = 3.0
PE_EXPENSIVE, EVEBITDA_EXPENSIVE = 40.0, 25.0
FCF_STABLE_DROP_PP = 0.05
DQ_SCREEN, DQ_CANDIDATE = 50.0, 60.0
MIN_PEER_N = 8
MIN_RETURN_OBS_1Y = 200          # sessions needed for a valid 1y return
MIN_PAIR_OVERLAP = 126           # daily-return overlap for pair correlation
PAIR_CORR_FLOOR = 0.4
STALE_SESSION_LIMIT = 10         # trading sessions w/o price -> stale
TRADING_SESSIONS_1Y = 252


# ---------------------------------------------------------------- load ------

def load_ranking(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    if df.duplicated(["ticker", "analysis_date"]).any():
        raise SystemExit("FAIL: duplicated ticker/snapshot rows in ranking")
    return df


def load_prices(db_path: Path, tickers: list[str]) -> pd.DataFrame:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        ph = ",".join("?" * len(tickers))
        px = con.execute(
            f"""
            SELECT ticker, price_date,
                   COALESCE(adj_close, split_adj_close, close) AS px,
                   close_basis, price_status, reconstruction_status,
                   reconstruction_version
            FROM market_prices
            WHERE ticker IN ({ph}) AND source = 'yfinance'
            ORDER BY ticker, price_date
            """,
            tickers,
        ).fetchdf()
        recon = con.execute(
            "SELECT DISTINCT reconstruction_version, reconstruction_policy_version "
            "FROM market_prices WHERE reconstruction_version IS NOT NULL LIMIT 5"
        ).fetchdf()
    finally:
        con.close()
    px["price_date"] = pd.to_datetime(px["price_date"])
    return px, recon


def load_fcf_history(db_path: Path, tickers: list[str],
                     cutoff: pd.Timestamp) -> pd.DataFrame:
    """Annual FCF margins derived from normalized_facts (PIT by filed date).

    The metrics store holds only TTM rows; annual history is rebuilt from
    normalized OCF/CapEx/revenue facts with ~1yr durations, latest-filed
    value per (ticker, metric, period_end) <= cutoff. FCF convention matches
    metrics.py: fcf = ocf + capex when capex < 0 else ocf - capex.
    Returns ticker x {end_date, fy_margin}.
    """
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        ph = ",".join("?" * len(tickers))
        df = con.execute(
            f"""
            SELECT ticker, metric_name, value, start_date, end_date, filed
            FROM normalized_facts
            WHERE ticker IN ({ph})
              AND metric_name IN ('operating_cash_flow', 'capital_expenditure',
                                  'revenue')
              AND start_date IS NOT NULL AND end_date IS NOT NULL
              AND filed <= ?
            """,
            [*tickers, cutoff.date()],
        ).fetchdf()
    finally:
        con.close()
    if df.empty:
        return pd.DataFrame(columns=["ticker", "end_date", "fy_margin"])
    for c in ["start_date", "end_date", "filed"]:
        df[c] = pd.to_datetime(df[c])
    dur = (df.end_date - df.start_date).dt.days
    df = df[(dur >= 300) & (dur <= 400)]  # ~1 fiscal year
    df = (df.sort_values("filed")
            .groupby(["ticker", "metric_name", "end_date"], as_index=False)
            .last())  # latest filed <= cutoff per period
    wide = df.pivot_table(index=["ticker", "end_date"], columns="metric_name",
                          values="value", aggfunc="last").reset_index()
    ocf = wide.get("operating_cash_flow")
    capex = wide.get("capital_expenditure")
    rev = wide.get("revenue")
    if ocf is None or rev is None:
        return pd.DataFrame(columns=["ticker", "end_date", "fy_margin"])
    capex = capex if capex is not None else pd.Series(np.nan, index=wide.index)
    fcf = np.where(capex.notna(),
                   np.where(capex < 0, ocf + capex, ocf - capex), np.nan)
    wide["fy_margin"] = np.where((rev > 0) & pd.notna(fcf), fcf / rev, np.nan)
    return wide[["ticker", "end_date", "fy_margin"]].dropna(
        subset=["fy_margin"]).sort_values(["ticker", "end_date"])


# ------------------------------------------------------- derived metrics ----

def compute_returns(px: pd.DataFrame, ref_date: pd.Timestamp) -> pd.DataFrame:
    """Per-ticker: last close <= ref_date, close ~252 sessions earlier,
    return_1y, sessions since last price."""
    rows = []
    for tic, g in px.groupby("ticker"):
        g = g.sort_values("price_date")
        valid = g[g.px.notna() & (g.px > 0) & (g.price_date <= ref_date)]
        if valid.empty:
            rows.append({"ticker": tic, "return_1y": np.nan,
                         "last_px_date": None, "age_sessions": np.nan,
                         "obs_1y": 0})
            continue
        last = valid.iloc[-1]
        age = len(g[(g.price_date > last.price_date) & (g.price_date <= ref_date)])
        win = valid[valid.price_date <= last.price_date]
        past = win.iloc[-(TRADING_SESSIONS_1Y + 1)] if len(win) > TRADING_SESSIONS_1Y else (
            win.iloc[0] if len(win) > 1 else None)
        ret = (last.px / past.px - 1.0) if past is not None and past.px else np.nan
        obs = min(len(win) - 1, TRADING_SESSIONS_1Y)
        rows.append({"ticker": tic, "return_1y": ret,
                     "last_px_date": last.price_date,
                     "age_sessions": age, "obs_1y": obs})
    return pd.DataFrame(rows)


def daily_returns(px: pd.DataFrame, ref_date: pd.Timestamp) -> pd.DataFrame:
    """ticker x date daily pct returns (last 260 sessions window + buffer)."""
    frames = []
    for tic, g in px.groupby("ticker"):
        g = g.sort_values("price_date")
        g = g[g.px.notna() & (g.px > 0) & (g.price_date <= ref_date)]
        if len(g) < 30:
            continue
        r = g.set_index("price_date")["px"].pct_change()
        frames.append(r.iloc[-(TRADING_SESSIONS_1Y + 20):].rename(tic))
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, axis=1)


def fcf_stability(hist: pd.DataFrame) -> pd.DataFrame:
    """Per-ticker FCF stability class from >=3 annual PIT observations."""
    rows = []
    for tic, g in hist.groupby("ticker"):
        vals = g.sort_values("end_date")["fy_margin"].tolist()
        n = len(vals)
        if n >= 3:
            last3 = vals[-3:]
            if all(v > 0 for v in last3) and last3[-1] >= last3[0] - FCF_STABLE_DROP_PP:
                cls = "FCF_STABLE"
            elif (last3[-1] <= last3[0] - FCF_STABLE_DROP_PP
                  or (n >= 2 and vals[-1] < 0 and vals[-2] < 0)):
                cls = "FCF_DETERIORATING"
            else:
                cls = "FCF_MIXED"
        elif n >= 2 and vals[-1] < 0 and vals[-2] < 0:
            cls = "FCF_DETERIORATING"
        else:
            cls = "UNKNOWN"      # absence of 3 observations is UNKNOWN, not unstable
        rows.append({"ticker": tic, "fcf_stability_class": cls, "fcf_annual_n": n})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------- main ----

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="ranking analysis_date")
    ap.add_argument("--ranking", default=None)
    ap.add_argument("--db", default=str(PROJECT / "data" / "fundamentals.duckdb"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--report", default=None)
    args = ap.parse_args()

    ranking_path = Path(args.ranking) if args.ranking else (
        PROJECT / "data" / "output" / f"ranking_{args.date}.parquet")
    out_dir = Path(args.out) if args.out else (
        PROJECT / "data" / "output" / f"sector_report_v03_{args.date}")
    report_path = Path(args.report) if args.report else (
        PROJECT / "docs" / "reports"
        / f"sector_analysis_semis_healthcare_{args.date}_v03.md")
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    # ---- 1. freeze + load --------------------------------------------------
    rk = load_ranking(ranking_path)
    asof = pd.to_datetime(rk["analysis_date"].iloc[0])
    if str(asof.date()) != args.date:
        raise SystemExit(f"FAIL: ranking analysis_date {asof.date()} != --date {args.date}")

    semis = rk[(rk.sector == "Technology") & rk.industry.isin(SEMI_INDUSTRIES)].copy()
    hcare = rk[rk.sector == HEALTHCARE_SECTOR].copy()
    universe = pd.concat([semis.assign(sector_group="SEMI"),
                          hcare.assign(sector_group="HCARE")]
                         ).reset_index(drop=True)
    tickers = sorted(universe.ticker.unique())

    px, recon = load_prices(Path(args.db), tickers)
    ref_date = px.price_date.max()
    if ref_date > asof:
        raise SystemExit(f"FAIL: price data beyond cutoff ({ref_date} > {asof})")
    fcf_hist = load_fcf_history(Path(args.db), tickers, asof)

    # future-data sanity
    bad = px[px.price_date > asof]
    if len(bad):
        raise SystemExit("FAIL: future prices used")

    # ---- 2. returns / excess ----------------------------------------------
    rets = compute_returns(px, ref_date)
    dr = daily_returns(px, ref_date)
    mkt_daily = dr.mean(axis=1)  # equal-weight universe proxy

    def beta_to(tic):
        if tic not in dr.columns:
            return np.nan
        j = dr[[tic]].join(mkt_daily.rename("m")).dropna()
        if len(j) < MIN_PAIR_OVERLAP:
            return np.nan
        return float(np.cov(j[tic], j["m"])[0, 1] / np.var(j["m"]))

    universe = universe.merge(rets, on="ticker", how="left")
    universe["beta"] = universe.ticker.map(beta_to)
    valid_ret = (universe.return_1y.notna()
                 & (universe.obs_1y >= MIN_RETURN_OBS_1Y)).fillna(False).astype(bool)

    for lvl, col in [("sector", "sector"), ("industry", "industry"),
                     ("peer_group", "peer_group")]:
        bench = (universe[valid_ret].groupby(col).return_1y
                 .agg(["mean", "count"]).rename(columns={
                     "mean": f"{lvl}_bench_ret", "count": f"{lvl}_bench_n"}))
        universe = universe.merge(bench, left_on=col, right_index=True, how="left")
        universe[f"{lvl}_excess_1y"] = universe.return_1y - universe[f"{lvl}_bench_ret"]
        universe.loc[universe[f"{lvl}_bench_n"].fillna(0) < MIN_PEER_N,
                     f"{lvl}_excess_1y"] = np.nan  # suppress peer-relative

    def _b(s: pd.Series) -> pd.Series:
        """Coerce nullable boolean comparison to plain bool (NA -> False)."""
        return s.fillna(False).astype(bool)

    # ---- 3. indicators -----------------------------------------------------
    u = universe
    u["inflated_proxy"] = _b((u.return_1y >= RET_INFLATED) & (u.industry_excess_1y >= EXCESS_INFLATED_PP))
    u["extreme_inflation_proxy"] = _b((u.return_1y >= RET_EXTREME) & (u.industry_excess_1y >= EXCESS_EXTREME_PP))
    u["thin_margin"] = _b((u.operating_margin < THIN_OM) | (u.fcf_margin < THIN_FCF))
    u["failing_margin"] = _b((u.operating_margin < 0) | (u.fcf_margin < 0))
    u["fcf_positive"] = _b(u.fcf_margin > 0)
    ebitda_ok = _b(u.ebitda_ttm > 0)
    u["high_leverage"] = _b((ebitda_ok & (u.net_debt_to_ebitda > LEVERAGE_NDE))
                            | u.red_flags.fillna("").str.contains("HIGH_LEVERAGE"))

    stab = fcf_stability(fcf_hist)
    u = u.merge(stab, on="ticker", how="left")
    u["fcf_stability_class"] = u.fcf_stability_class.fillna("UNKNOWN")
    u["fcf_annual_n"] = u.fcf_annual_n.fillna(0).astype(int)

    def _v(x):
        """NaN-safe scalar for arithmetic (missing -> 0.0 contribution)."""
        return float(x) if pd.notna(x) else 0.0

    # flags parsed
    def parse_flags(s):
        try:
            return json.loads(s) if isinstance(s, str) and s else []
        except json.JSONDecodeError:
            return []
    u["_fl"] = u.red_flag_details.map(parse_flags)
    u["n_crit_flags"] = u._fl.map(lambda L: sum(1 for f in L if f.get("severity") == "CRITICAL"))
    u["n_high_flags"] = u._fl.map(lambda L: sum(1 for f in L if f.get("severity") == "HIGH"))
    u["n_med_flags"] = u._fl.map(lambda L: sum(1 for f in L if f.get("severity") == "MEDIUM"))
    u["flag_codes"] = u.red_flags.fillna("")
    u["has_neg_equity"] = _b(u.flag_codes.str.contains("NEGATIVE_EQUITY"))

    # valuation evidence (PIT columns from parquet)
    u["pe_valid"] = _b(u.pe_ttm.notna() & (u.pe_ttm > 0) & np.isfinite(u.pe_ttm))
    u["eve_valid"] = _b(u.ev_ebitda.notna() & (u.ev_ebitda > 0)
                        & np.isfinite(u.ev_ebitda) & (u.ebitda_ttm > 0))
    u["valuation_valid"] = _b(u.valuation_status.isin(["OK", "PARTIAL"])
                              & (u.price_status == "OK"))
    u["valuation_expensive"] = _b((u.pe_valid & (u.pe_ttm >= PE_EXPENSIVE))
                                  | (u.eve_valid & (u.ev_ebitda >= EVEBITDA_EXPENSIVE)))
    # Industry valuation medians: governed parquet medians first; when absent
    # (common in exports without the relatives pass), fall back to a median
    # computed over this report's own industry cohort (n>=8 required either way).
    for metric, med_col, n_col, valid in [
            ("pe_ttm", "pe_ttm_industry_median", "pe_ttm_industry_observation_n", "pe_valid"),
            ("ev_ebitda", "ev_ebitda_industry_median", "ev_ebitda_industry_observation_n", "eve_valid")]:
        gov_ok = u[n_col].fillna(0) >= MIN_PEER_N
        u[f"{metric}_med"] = u[med_col].where(gov_ok)
        u[f"{metric}_med_src"] = np.where(u[f"{metric}_med"].notna(), "GOVERNED", "")
        coh = (u[u[valid]].groupby("industry")[metric]
               .agg(["median", "count"]))
        coh = coh[coh["count"] >= MIN_PEER_N]["median"]
        miss = u[f"{metric}_med"].isna() & u.industry.isin(coh.index)
        u.loc[miss, f"{metric}_med"] = u.loc[miss, "industry"].map(coh)
        u.loc[miss, f"{metric}_med_src"] = "COHORT"
    # ratio validity statuses (external-review P0: denominator diagnostics)
    u["pe_status"] = np.select(
        [u.pe_ttm.isna(), ~u.pe_valid],
        ["MISSING", "NOT_MEANINGFUL"], default="VALID")
    u["nde_status"] = np.select(
        [u.net_debt_to_ebitda.isna(), ~_b(u.ebitda_ttm > 0)],
        ["MISSING", "UNSTABLE_DENOMINATOR"], default="VALID")
    u["fcf_margin_status"] = np.select(
        [u.fcf_margin.isna(), u.fcf_margin.abs() > 1.0,
         ~_b(u.revenue > 1e6)],
        ["MISSING", "UNSTABLE_DENOMINATOR", "NOT_MEANINGFUL"], default="VALID")

    pe_med_ok = u["pe_ttm_med"].notna()
    eve_med_ok = u["ev_ebitda_med"].notna()
    u["val_vs_ind"] = np.where(
        pe_med_ok & u.pe_valid & _b(u.pe_ttm <= u.pe_ttm_med),
        "BELOW_MEDIAN",
        np.where(eve_med_ok & u.eve_valid
                 & _b(u.ev_ebitda <= u.ev_ebitda_med),
                 "BELOW_MEDIAN",
                 np.where((pe_med_ok & u.pe_valid) | (eve_med_ok & u.eve_valid),
                          "ABOVE_MEDIAN", "INCOMPARABLE")))

    # ---- 4. inflation classification (Section 2 tail) ----------------------
    earn_growth_pos = _b((u.eps_growth_ttm_pct > 0) | (u.eps_growth > 0)
                         | (u.revenue_growth > 0))
    price_expansion = u.inflated_proxy | u.extreme_inflation_proxy
    # No historical multiple snapshots exist -> CONFIRMED_MULTIPLE_EXPANSION
    # is unreachable; evidence stored, class marked judgment-required.
    conds = [
        ~valid_ret,
        price_expansion & (u.profitability_score >= STRONG_PROFIT) & u.fcf_positive & earn_growth_pos,
        price_expansion,
        ~price_expansion & valid_ret,
    ]
    vals = ["UNKNOWN", "EARNINGS_BACKED_RUNUP", "PRICE_RUNUP_ONLY", "NO_INFLATION_EVIDENCE"]
    u["inflation_class"] = np.select(conds, vals, default="UNKNOWN")

    # ---- 5. gates (Section 3) ----------------------------------------------
    excl: list[dict] = []

    def ledger(tic, reason, metric, asof_d, fix):
        excl.append({"ticker": tic, "reason_code": reason,
                     "affected_metric": metric, "source_asof": str(asof_d),
                     "required_remediation": fix})

    u["g1_eligible"] = _b(u.data_quality_score >= DQ_SCREEN)
    u["g1_val_reason"] = ""
    u.loc[~u.g1_eligible, "g1_reason"] = "DQ_BELOW_50"
    _nv = ~u.valuation_valid
    u.loc[_nv & (u.price_status == "STALE"), "g1_val_reason"] = "STALE_PRICE"
    u.loc[_nv & (u.price_status != "STALE"), "g1_val_reason"] = "VALUATION_UNAVAILABLE"

    # material accounting anomaly (Gate 3): impossible FCF margin magnitude
    # (denominator artifact) — flag + manual review, never silently used.
    u["accounting_anomaly"] = _b(u.fcf_margin.abs() > 1.0)

    # Gate 2 — special cases
    first_px = px.groupby("ticker").price_date.min()
    u["recent_listing"] = _b((u.obs_1y < MIN_RETURN_OBS_1Y) |
        u.ticker.map(first_px).gt(ref_date - pd.Timedelta(days=330)).fillna(False))
    u["pre_revenue"] = _b(u.revenue.isna() | (u.revenue <= 1e6))
    # binary-event biotech: industry label alone over-catches profitable
    # commercial names (EXEL/REGN/VRTX are not binary-outcome). Require the
    # industry plus an unprofitable/pre-revenue/unknown-profitability profile.
    u["biotech_binary"] = _b(
        u.industry.eq(BIOTECH_INDUSTRY)
        & (u.pre_revenue | _b(u.fcf_margin < 0)
           | _b(u.profitability_score < 40) | u.profitability_score.isna()))
    u["special_case"] = _b(u.biotech_binary | u.has_neg_equity | u.pre_revenue
                           | u.recent_listing)
    u["special_case_reason"] = np.select(
        [u.biotech_binary, u.has_neg_equity, u.pre_revenue, u.recent_listing],
        ["BINARY_BIOTECH", "NEGATIVE_EQUITY", "PRE_REVENUE", "RECENT_LISTING"],
        default="")

    ess_missing = _b(u.return_1y.isna()
                     | (u.operating_margin.isna() & u.fcf_margin.isna()))
    for _, r in u.iterrows():
        if not r.g1_eligible:
            ledger(r.ticker, "DQ_BELOW_50", "data_quality_score", r.analysis_date,
                   "improve filing coverage")
        if r.price_status == "STALE":
            ledger(r.ticker, "STALE_PRICE", "price", r.price_asof_date,
                   "re-fetch provider prices")
        if r.valuation_status == "UNAVAILABLE":
            ledger(r.ticker, "VALUATION_UNAVAILABLE", "valuation",
                   r.analysis_date, "restore market_cap binding/coverage")
        if r.special_case:
            ledger(r.ticker, f"SPECIAL_CASE:{r.special_case_reason}",
                   "comparability", r.analysis_date, "manual review only")
        if ess_missing[r.name]:
            ledger(r.ticker, "ESSENTIAL_EVIDENCE_MISSING",
                   "return_1y or margins", r.analysis_date,
                   "restore price/fundamental coverage before classification")
        if r.has_neg_equity:
            ledger(r.ticker, "RATIO_INVALID:NEGATIVE_EQUITY", "roe,debt_to_equity",
                   r.analysis_date, "exclude ratio evidence")
        if pd.notna(r.net_debt_to_ebitda) and not (r.ebitda_ttm > 0):
            ledger(r.ticker, "RATIO_INVALID:NONPOSITIVE_EBITDA", "net_debt_to_ebitda",
                   r.analysis_date, "mark economically invalid")
        if r.pe_valid and r.profitability_score >= 65 and _v(r.fcf_margin) > 0.15 \
                and r.pe_ttm >= PE_EXPENSIVE * 2:
            ledger(r.ticker, "SUSPECT:EARNINGS_TROUGH_PE", "pe_ttm",
                   r.analysis_date, "use normalized earnings / EV-based multiple")
        if r.accounting_anomaly:
            ledger(r.ticker, "ANOMALY:FCF_MARGIN_RANGE", "fcf_margin",
                   r.analysis_date, "manual review — denominator artifact")

    # Gate 3 — fundamental quality
    no_crit = u.n_crit_flags == 0
    u["long_quality"] = _b((u.data_quality_score >= DQ_CANDIDATE)
                           & (u.profitability_score >= 65)
                           & (u.cash_generation_score >= 60)
                           & u.fcf_positive & no_crit
                           & ~u.accounting_anomaly)
    u["short_fundamental"] = _b(
        (u.data_quality_score >= DQ_CANDIDATE)
        & ((u.profitability_score < WEAK_PROFIT) | u.failing_margin
           | (u.fcf_stability_class == "FCF_DETERIORATING"))
        & ((u.n_high_flags > 0) | u.high_leverage | (u.profitability_score < 30)))

    # ---- 6. deterministic tiers (Section 4) --------------------------------
    inflation_ev = u.inflation_class.isin(["PRICE_RUNUP_ONLY", "EARNINGS_BACKED_RUNUP"])

    def semi_tier(r):
        if (not r.g1_eligible) or r.special_case or ess_missing[r.name] \
                or r.price_status == "STALE" \
                or (not r.valuation_valid and pd.isna(r.return_1y)):
            return "S-X"
        if inflation_ev[r.name] and (r.thin_margin or r.failing_margin) \
                and (r.profitability_score < WEAK_PROFIT or _v(r.fcf_margin) < 0):
            return "S-C"
        if inflation_ev[r.name] and r.profitability_score >= 65 and r.fcf_positive:
            return "S-B"
        if (not inflation_ev[r.name]) and r.profitability_score >= 60 \
                and r.fcf_positive and r.val_vs_ind == "BELOW_MEDIAN":
            return "S-A"
        return "S-D"

    def hcare_tier(r):
        if (r.special_case or (not r.g1_eligible) or ess_missing[r.name]
                or r.price_status == "STALE"):
            return "H-X"
        if (r.fcf_stability_class == "FCF_STABLE" and r.profitability_score >= 65
                and r.data_quality_score >= DQ_CANDIDATE
                and r.n_crit_flags == 0 and r.n_high_flags == 0):
            return "H-A"
        if (r.fcf_stability_class == "FCF_DETERIORATING"
                and (r.high_leverage or r.profitability_score < WEAK_PROFIT)):
            return "H-C"
        if r.fcf_positive and r.profitability_score >= 60 \
                and r.fcf_stability_class == "UNKNOWN":
            return "H-B"
        return "H-D"

    u["tier"] = np.where(
        u.sector_group == "SEMI",
        u.apply(semi_tier, axis=1),
        u.apply(hcare_tier, axis=1))

    # ---- 7. candidate screen (Section 5.3) ---------------------------------
    LONG_TIERS = {"S-A", "H-A", "H-B"}
    SHORT_TIERS = {"S-C", "H-C"}
    u["side"] = np.select(
        [u.tier.isin(LONG_TIERS) & u.long_quality,
         u.tier.isin(SHORT_TIERS) & u.short_fundamental],
        ["LONG", "SHORT"], default="")
    # Gate 4: valuation-driven shorts need valuation vulnerability;
    # else FUNDAMENTAL_WEAKNESS_ONLY
    u["valuation_vulnerable"] = _b(u.inflated_proxy | u.extreme_inflation_proxy
        | u.valuation_expensive | (u.val_vs_ind == "ABOVE_MEDIAN"))
    u.loc[(u.side == "SHORT") & ~u.valuation_vulnerable, "side"] = ""
    u.loc[u.tier.isin(SHORT_TIERS) & u.short_fundamental & ~u.valuation_vulnerable,
          "short_note"] = "FUNDAMENTAL_WEAKNESS_ONLY"
    # Gate 5: tradability — no borrow data in-house
    u["tradability_status"] = "TRADABILITY_UNVERIFIED"
    def _judgment(r):
        parts = []
        if r.inflation_class == "PRICE_RUNUP_ONLY":
            parts.append("multiple expansion unconfirmed")
        if r.accounting_anomaly:
            parts.append("FCF margin anomaly")
        if r.tradability_status == "TRADABILITY_UNVERIFIED":
            parts.append("tradability unverified")
        return "; ".join(parts)
    u["judgment_required"] = u.apply(_judgment, axis=1)

    def evidence(r, kind):
        sup, con = [], []
        if kind == "LONG":
            if r.profitability_score >= 70: sup.append(f"profit {r.profitability_score:.0f}")
            if r.fcf_positive: sup.append(f"FCF margin {r.fcf_margin:.0%}")
            if r.pe_valid and r.val_vs_ind == "BELOW_MEDIAN":
                sup.append(f"P/E {r.pe_ttm:.1f} < industry median")
            if r.high_leverage: con.append(f"ND/EBITDA {r.net_debt_to_ebitda:.1f}x")
            if r.valuation_expensive: con.append("multiple-rich vs sector")
            if r.fcf_stability_class == "UNKNOWN": con.append("FCF stability unproven")
        else:
            if r.return_1y and r.return_1y >= 0.5: sup.append(f"1y +{r.return_1y:.0%}")
            if r.failing_margin: sup.append("failing margin")
            elif r.thin_margin: sup.append("thin margin")
            if r.high_leverage: sup.append(f"ND/EBITDA {r.net_debt_to_ebitda:.1f}x")
            if r.profitability_score and r.profitability_score >= 60:
                con.append(f"profit score {r.profitability_score:.0f} not weak")
            if r.fcf_positive: con.append("FCF still positive")
        return "; ".join(sup), "; ".join(con)

    cand = u[u.side != ""].copy()
    ev = cand.apply(lambda r: evidence(r, r.side), axis=1)
    cand["supporting_evidence"] = [e[0] for e in ev]
    cand["contradicting_evidence"] = [e[1] for e in ev]
    cand["candidate_score"] = np.nan  # spec: NULL until calibrated

    tier_order = {"S-A": 0, "H-A": 1, "H-B": 2, "S-C": 0, "H-C": 1}
    cand["_t"] = cand.tier.map(tier_order)
    cand["_s"] = np.where(cand.side == "LONG",
                          -cand.confidence_adjusted_score,
                          cand.confidence_adjusted_score)
    cand = cand.sort_values(["side", "_t", "_s", "data_quality_score", "ticker"],
                            ascending=[True, True, True, False, True])

    CAND_COLS = ["ticker", "sector", "industry", "side", "tier",
                 "candidate_score", "composite_score", "confidence_adjusted_score",
                 "data_quality_score", "profitability_score", "cash_generation_score",
                 "return_1y", "industry_excess_1y", "pe_ttm", "ev_ebitda",
                 "fcf_margin", "operating_margin", "net_debt_to_ebitda",
                 "flag_codes", "supporting_evidence", "contradicting_evidence",
                 "valuation_status", "tradability_status", "judgment_required"]

    # ---- 8. pairs (Section 5.4) --------------------------------------------
    longs = cand[cand.side == "LONG"]
    shorts = cand[cand.side == "SHORT"]
    pair_rows = []
    pid = 0
    for lg in longs.itertuples():
        for sh in shorts.itertuples():
            same_sub = lg.peer_group == sh.peer_group
            same_ind = lg.industry == sh.industry
            if not (same_sub or same_ind):
                rej = "different industry"
            elif not ((_v(lg.profitability_score) - _v(sh.profitability_score)) >= 20
                      or (pd.notna(lg.fcf_margin) and pd.notna(sh.fcf_margin)
                          and (lg.fcf_margin - sh.fcf_margin) >= FCF_STABLE_DROP_PP)):
                rej = "gap below minimum (profit<20 AND fcf_margin<5pp)"
            else:
                rej = None
            overlap = corr = np.nan
            if rej is None and lg.ticker in dr.columns and sh.ticker in dr.columns:
                j = dr[[lg.ticker, sh.ticker]].dropna()
                overlap = len(j)
                if overlap >= MIN_PAIR_OVERLAP:
                    corr = float(j.corr().iloc[0, 1])
                else:
                    rej = f"insufficient overlap ({overlap}<{MIN_PAIR_OVERLAP})"
            if rej is None:
                status = "RESEARCH" if corr >= PAIR_CORR_FLOOR else "REVIEW_REQUIRED"
                if corr < PAIR_CORR_FLOOR:
                    rej = f"correlation {corr:.2f} < {PAIR_CORR_FLOOR} (directional idea only)"
            else:
                status = "REJECTED"
            pid += 1
            hedge = (lg.beta / sh.beta) if (pd.notna(lg.beta) and pd.notna(sh.beta)
                                          and sh.beta > 0) else np.nan
            pair_rows.append({
                "pair_id": f"P{pid:03d}",
                "long_ticker": lg.ticker, "short_ticker": sh.ticker,
                "industry_match": "subindustry" if same_sub else ("industry" if same_ind else "sector"),
                "thesis_type": "valuation spread" if (lg.val_vs_ind == "BELOW_MEDIAN"
                                 and sh.valuation_expensive) else
                               ("FCF spread" if ((lg.fcf_margin or 0) - (sh.fcf_margin or 0)) >= 0.05
                                else "profitability spread"),
                "long_tier": lg.tier, "short_tier": sh.tier,
                "profitability_gap": (lg.profitability_score or 0) - (sh.profitability_score or 0),
                "fcf_margin_gap_pp": (_v(lg.fcf_margin) - _v(sh.fcf_margin)) * 100,
                "valuation_gap": np.nan if not (lg.pe_valid and sh.pe_valid)
                                 else sh.pe_ttm - lg.pe_ttm,
                "return_spread_1y": (lg.return_1y or 0) - (sh.return_1y or 0),
                "price_corr_252d": corr,
                "beta_long": lg.beta, "beta_short": sh.beta,
                "proposed_hedge_ratio": hedge,
                "borrow_status": "UNVERIFIED",
                "event_risk": "UNKNOWN (no event calendar in store)",
                "pair_status": status,
                "rejection_reason": rej or "",
                "evidence_strength": abs(_v(lg.profitability_score) - _v(sh.profitability_score))
                                     + abs(_v(lg.fcf_margin) - _v(sh.fcf_margin)) * 100,
            })
    pairs = pd.DataFrame(pair_rows)
    if len(pairs):
        pairs["_im"] = pairs.industry_match.map({"subindustry": 0, "industry": 1, "sector": 2})
        pairs = pairs.sort_values(
            ["pair_status", "_im", "evidence_strength", "price_corr_252d",
             "long_ticker", "short_ticker"],
            ascending=[True, True, False, False, True, True])

    # same-ticker-both-sides sanity
    both = set(cand[cand.side == "LONG"].ticker) & set(cand[cand.side == "SHORT"].ticker)
    if both:
        raise SystemExit(f"FAIL: same ticker on both sides: {both}")

    # ---- 9. coverage / inventory / exports ---------------------------------
    u["excluded"] = _b((~u.g1_eligible) | u.special_case)
    u["return_valid"] = _b(u.return_1y.notna() & (u.obs_1y >= MIN_RETURN_OBS_1Y))
    cov = (u.groupby(["sector_group", "industry"])
           .agg(universe_n=("ticker", "count"),
                dq_eligible_n=("g1_eligible", "sum"),
                valuation_valid_n=("valuation_valid", "sum"),
                return_valid_n=("return_valid", "sum"),
                fcf_history_valid_n=("fcf_annual_n", lambda s: (s >= 3).sum()),
                special_case_n=("special_case", "sum"),
                excluded_n=("excluded", "sum"))
           .reset_index())

    INV_COLS = ["ticker", "company_name", "sector", "industry", "peer_group",
                "rank", "composite_score", "confidence_adjusted_score",
                "data_quality_score", "quality_status", "risk_status",
                "profitability_score", "growth_score", "cash_generation_score",
                "balance_sheet_score", "shareholder_quality_score", "stability_score",
                "return_1y", "sector_excess_1y", "industry_excess_1y",
                "market_cap", "pe_ttm", "ev_ebitda", "fcf_yield", "valuation_status",
                "revenue_growth", "operating_margin", "net_margin", "fcf_margin",
                "fcf_growth", "roic", "net_debt_to_ebitda",
                "n_crit_flags", "n_high_flags", "n_med_flags", "flag_codes",
                "inflation_class", "fcf_stability_class", "tier",
                "exclusion_reason", "tradability_status", "judgment_required",
                "pe_status", "nde_status", "fcf_margin_status", "side"]
    u["exclusion_reason"] = np.where(u.special_case, u.special_case_reason,
                                     np.where(~u.g1_eligible, "DQ_BELOW_50", ""))
    inv = u.rename(columns={"peer_group": "subindustry"}).copy()
    inv_cols_final = [c if c != "peer_group" else "subindustry" for c in INV_COLS]
    inventory = inv[inv_cols_final].sort_values(
        ["sector", "industry", "tier", "confidence_adjusted_score"],
        ascending=[True, True, True, False])

    excl_df = pd.DataFrame(excl, columns=["ticker", "reason_code", "affected_metric",
                                          "source_asof", "required_remediation"])

    cand[CAND_COLS].to_csv(out_dir / "candidate_screen.csv", index=False)
    pairs.drop(columns=["_im"], errors="ignore").to_csv(
        out_dir / "pair_candidates.csv", index=False)
    cov.to_csv(out_dir / "sector_coverage.csv", index=False)
    excl_df.to_csv(out_dir / "exclusion_ledger.csv", index=False)
    inventory.to_parquet(out_dir / "sector_inventory.parquet", index=False)

    # external-review P0/P1 traceability artifacts
    GATE_COLS = ["ticker", "sector", "industry", "g1_eligible", "special_case",
                 "special_case_reason", "accounting_anomaly", "long_quality",
                 "short_fundamental", "valuation_vulnerable", "side", "tier",
                 "exclusion_reason", "tradability_status", "judgment_required"]
    u[GATE_COLS].sort_values("ticker").to_csv(
        out_dir / "candidate_gate_trace.csv", index=False)
    if len(fcf_hist):
        (fcf_hist.merge(u[["ticker", "fcf_stability_class"]], on="ticker",
                        how="left")
                 .to_csv(out_dir / "fcf_history_evidence.csv", index=False))

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "methodology": "sector_deep_dive_spec_v0.3 (external review)",
        "ranking_methodology_version": str(rk.methodology_version.iloc[0])
            if "methodology_version" in rk else "P2.0",
        "spec_source": "rev/fsr_sector_report_v1_advices.md",
        "spec_sha256": None,  # filled by caller env if needed
        "asof_date": str(asof.date()),
        "price_ref_date": str(ref_date.date()),
        "price_source": "yfinance",
        "price_basis": "adj_close|split_adj_close|close coalesce",
        "price_reconstruction_versions": recon.to_dict("records"),
        "inputs": {"ranking": str(ranking_path), "duckdb": str(args.db)},
        "rows": {"universe": len(u), "semis": len(semis), "healthcare": len(hcare),
                 "candidates": len(cand), "pairs_evaluated": len(pairs),
                 "exclusions": len(excl_df)},
        "missing_field_counts": {
            c: int(u[c].isna().sum()) for c in
            ["return_1y", "pe_ttm", "ev_ebitda", "fcf_margin", "operating_margin",
             "net_debt_to_ebitda", "beta"]},
        "valuation_median_sources": {
            "pe_ttm": u.pe_ttm_med_src.value_counts().to_dict(),
            "ev_ebitda": u.ev_ebitda_med_src.value_counts().to_dict()},
        "known_limitations": [
            "CONFIRMED_MULTIPLE_EXPANSION unreachable: no historical multiple "
            "snapshots -> PRICE_RUNUP_ONLY carries judgment_required",
            "industry valuation medians: governed parquet medians used where "
            "present; else report-cohort medians (n>=8) tagged COHORT",
            "no borrow/locate data -> all candidates TRADABILITY_UNVERIFIED",
            "no event calendar -> pair event_risk UNKNOWN",
            "universe survivorship: current ~1125 names only; no historical "
            "performance claims",
            "scores static-quality only (INSUFFICIENT_HISTORY, momentum n<4)",
        ],
    }
    (out_dir / "report_manifest.json").write_text(json.dumps(manifest, indent=2))

    # ---- 10. markdown report ------------------------------------------------
    write_report(report_path, out_dir, u, cand, pairs, cov, excl_df, manifest,
                 asof, ref_date)
    print(f"OK: artifacts -> {out_dir}")
    print(f"OK: report    -> {report_path}")
    print(f"universe={len(u)} candidates={len(cand)} pairs={len(pairs)} "
          f"exclusions={len(excl_df)}")


# ------------------------------------------------------------- reporting ----

def _fmt_pct(x):
    return "—" if pd.isna(x) else f"{x:+.0%}"


def _fmt(x, d=1):
    return "—" if pd.isna(x) else f"{x:.{d}f}"


def _tbl(df: pd.DataFrame, cols: list[tuple[str, str]]) -> str:
    hdr = "| " + " | ".join(h for h, _ in cols) + " |"
    sep = "|" + "|".join("---" for _ in cols) + "|"
    rows = ["| " + " | ".join(str(fn(r)) for _, fn in cols) + " |"
            for r in df.itertuples()]
    return "\n".join([hdr, sep, *rows])


def write_report(path, out_dir, u, cand, pairs, cov, excl, manifest,
                 asof, ref_date):
    L = []
    L.append("# Sector Deep-Dive v0.3: Semiconductors & Healthcare "
             "— Long/Short Candidates")
    L.append("")
    L.append(f"**Date:** {datetime.now().date()} · **Spec:** external-review "
             "executable spec v0.3 (ChatGPT) · "
             f"**Source:** ranking_{asof.date()}.parquet + market_prices "
             f"(ref {ref_date.date()})")
    L.append("")
    L.append("**Method:** deterministic gates/tiers per spec; industry-relative "
             "returns replace absolute-1y as the inflation proxy; PIT-eligible "
             "FCF history for stability classes; pairs carry correlation/beta/"
             "hedge diagnostics. **Candidate discovery tool, not a validated "
             "strategy — not investment advice.**")
    L.append("")
    L.append("---")
    L.append("")
    L.append("## 0. Coverage & data audit")
    L.append("")
    L.append(_tbl(cov, [
        ("Sector", lambda r: r.sector_group),
        ("Industry", lambda r: r.industry),
        ("N", lambda r: r.universe_n),
        ("DQ≥50", lambda r: int(r.dq_eligible_n)),
        ("Val", lambda r: int(r.valuation_valid_n)),
        ("Ret", lambda r: int(r.return_valid_n)),
        ("FCFhist≥3", lambda r: int(r.fcf_history_valid_n)),
        ("Special", lambda r: int(r.special_case_n)),
    ]))
    L.append("")
    L.append(f"Exclusion ledger: **{len(excl)} entries** "
             f"({excl.reason_code.str.split(':').str[0].value_counts().to_dict()})"
             " — see exclusion_ledger.csv.")
    L.append("")

    for sg, title, note in [
        ("SEMI", "1. Semiconductors — de-rating map (industry-relative)",
         "Inflation = 1y return ≥50% AND ≥20pp above industry equal-weight "
         "benchmark (extreme: ≥100% / ≥40pp). Multiple expansion is "
         "**unconfirmed** — no historical multiple snapshots (PRICE_RUNUP_ONLY "
         "carries judgment flags)."),
        ("HCARE", "2. Healthcare — FCF stability lens",
         "FCF_STABLE requires ≥3 PIT annual FCF margins all >0 with latest "
         "within 5pp of earliest. Insufficient history = UNKNOWN, never "
         "UNSTABLE.")]:
        sub = u[u.sector_group == sg]
        L.append(f"## {title}")
        L.append("")
        L.append(f"*{note}*")
        L.append("")
        tiers = (["S-X", "S-C", "S-B", "S-A", "S-D"] if sg == "SEMI"
                 else ["H-X", "H-A", "H-B", "H-C", "H-D"])
        names = {"S-X": "Exclusions / insufficient evidence",
                 "S-C": "**PRIMARY SHORT-RESEARCH POOL** — inflated + thin/failing margins",
                 "S-B": "Inflated but earnings-backed",
                 "S-A": "Long-research pool — no inflation, quality, ≤ industry median",
                 "S-D": "Mixed / inconclusive",
                 "H-X": "Special-case review",
                 "H-A": "FCF-stable compounder pool (longs)",
                 "H-B": "Positive FCF, quality, stability unproven",
                 "H-C": "**SHORT-RESEARCH POOL** — FCF deteriorating + leverage/weak profit",
                 "H-D": "Mixed / inconclusive"}
        for t in tiers:
            grp = sub[sub.tier == t]
            if grp.empty:
                continue
            L.append(f"### {t} — {names[t]} ({len(grp)})")
            L.append("")
            L.append(_tbl(grp, [
                ("Ticker", lambda r: r.ticker),
                ("1y", lambda r: _fmt_pct(r.return_1y)),
                ("IndEx", lambda r: _fmt_pct(r.industry_excess_1y)),
                ("P/E", lambda r: _fmt(r.pe_ttm)),
                ("EV/E", lambda r: _fmt(r.ev_ebitda)),
                ("FCFm", lambda r: _fmt_pct(r.fcf_margin)),
                ("Prof", lambda r: _fmt(r.profitability_score, 0)),
                ("ND/E", lambda r: _fmt(r.net_debt_to_ebitda)),
                ("Flags", lambda r: int(r.n_high_flags + r.n_crit_flags)),
                ("InflClass", lambda r: r.inflation_class[:24]),
            ]))
            L.append("")
        L.append("")

    L.append("## 3. Candidate screen (all gates applied)")
    L.append("")
    L.append("Sorted deterministically (tier → confidence-adj score → DQ → "
             "ticker). `candidate_score` is NULL by spec until calibrated. "
             "ALL rows TRADABILITY_UNVERIFIED (no borrow/locate data).")
    L.append("")
    for side in ["LONG", "SHORT"]:
        sc = cand[cand.side == side]
        if sc.empty:
            continue
        L.append(f"### {side} ({len(sc)})")
        L.append("")
        L.append(_tbl(sc, [
            ("Ticker", lambda r: r.ticker),
            ("Tier", lambda r: r.tier),
            ("1y", lambda r: _fmt_pct(r.return_1y)),
            ("P/E", lambda r: _fmt(r.pe_ttm)),
            ("FCFm", lambda r: _fmt_pct(r.fcf_margin)),
            ("Prof", lambda r: _fmt(r.profitability_score, 0)),
            ("Supporting", lambda r: r.supporting_evidence or "—"),
            ("Contradicting", lambda r: r.contradicting_evidence or "—"),
        ]))
        L.append("")
    fwo = u[u.short_note.notna() & (u.short_note != "")]
    if len(fwo):
        L.append("**FUNDAMENTAL_WEAKNESS_ONLY (not valuation shorts):** "
                 + ", ".join(fwo.ticker.tolist()))
        L.append("")

    L.append("## 4. Pair proposals")
    L.append("")
    if len(pairs):
        pub = pairs[pairs.pair_status == "RESEARCH"].head(3)
        if pub.empty:
            pub = pairs.head(3)
            L.append("*No pair cleared the 0.4 correlation hedge floor; top "
                     "evaluated shown as REVIEW_REQUIRED directional ideas.*")
        else:
            L.append("Published shortlist (max 3, correlation ≥ 0.4 hedge "
                     "floor):")
        L.append("")
        L.append(_tbl(pub, [
            ("Pair", lambda r: f"{r.long_ticker}/{r.short_ticker}"),
            ("Match", lambda r: r.industry_match),
            ("Thesis", lambda r: r.thesis_type),
            ("ProfGap", lambda r: _fmt(r.profitability_gap, 0)),
            ("FCFgap", lambda r: f"{r.fcf_margin_gap_pp:+.1f}pp"),
            ("RetSprd", lambda r: _fmt_pct(r.return_spread_1y)),
            ("Corr", lambda r: _fmt(r.price_corr_252d, 2)),
            ("βL/βS", lambda r: f"{_fmt(r.beta_long,2)}/{_fmt(r.beta_short,2)}"),
            ("Hedge", lambda r: _fmt(r.proposed_hedge_ratio, 2)),
        ]))
        L.append("")
        L.append(f"All {len(pairs)} evaluated combinations + rejection reasons "
                 "→ pair_candidates.csv. Correlation floor is a heuristic, "
                 "not cointegration; borrow/locate UNVERIFIED for every pair.")
    else:
        L.append("No eligible long×short pairs in shared industry/subindustry.")
    L.append("")

    L.append("## 5. External review interpretation (ChatGPT)")
    L.append("")
    L.append("Verdict on this output: **CONDITIONAL PASS** — candidate discovery "
             "is useful; the strongest output is the relative fundamental "
             "comparison, not the proposed short trades. (Full review: "
             "`rev/fsr_sector_report_v2_advices.md`.)")
    L.append("")
    L.append("| Research purpose | Priority names | Confidence |")
    L.append("|---|---|---|")
    L.append("| Semiconductor quality/value | QCOM, NXPI, ADI | Moderate |")
    L.append("| Semiconductor earnings-backed strength | MU, TXN | Moderate |")
    L.append("| Semiconductor short hypotheses | MXL, SLAB | Low–moderate |")
    L.append("| Healthcare quality | RMD, EXEL, DXCM | Moderate |")
    L.append("| Healthcare quality/price divergence | DOCS, ZTS | Moderate, "
             "pending price/valuation audit |")
    L.append("| Healthcare deterioration | BAX | Low–moderate |")
    L.append("| Relative-quality pair | ADI/STM | Research only |")
    L.append("")
    L.append("**Contested evidence (review-required, not directional):** "
             "ABBV (weakness may reflect historical FCF path, not current "
             "cash failure — reconcile before short treatment); MOH "
             "(insurer cash flows need sector-specific rules); XRAY/TFX "
             "(ND/EBITDA denominators may be near-zero EBITDA — see "
             "nde_status); OSCR (FCF margin anomaly — quarantined via "
             "accounting_anomaly).")
    L.append("")
    L.append("Must-fix for v0.4 (her priority order): **P0** ratio "
             "integrity — numerator/denominator/status columns "
             "(pe_status, nde_status, fcf_margin_status added here); **P0** "
             "candidate-gate traceability (candidate_gate_trace.csv); "
             "**P1** FCF stability provenance (fcf_history_evidence.csv); "
             "**P1** return reconstruction audit for extreme returns "
             "(MRNA +979%, BSX −57%, DOCS −49% flagged for price-basis "
             "validation); **P2** sector-specific economic rules.")
    L.append("")
    L.append("## 6. Data notes & caveats")
    L.append("")
    for x in manifest["known_limitations"]:
        L.append(f"- {x}")
    L.append("- Scores are static-quality only: every ticker "
             "INSUFFICIENT_HISTORY (momentum needs ≥4 PIT quarterly "
             "observations); no trend overlay.")
    L.append(f"- Price basis: yfinance {manifest['price_basis']}; ref date "
             f"{ref_date.date()}; STALE tickers excluded from valuation "
             "conclusions.")
    L.append("- Known anomalies retained as directional only (e.g., extreme "
             "negative FCF margins = denominator artifacts).")
    L.append("")
    L.append(f"*Artifacts: `{out_dir}` "
             "— sector_inventory.parquet, sector_coverage.csv, "
             "exclusion_ledger.csv, candidate_screen.csv, pair_candidates.csv, "
             "candidate_gate_trace.csv, fcf_history_evidence.csv, "
             "report_manifest.json.*")

    path.write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
