"""Sector deep-dive report v0.4 — implements the Gemini executable spec
(rev/gemini_sector_report_v1_advices.md). Reuses the v0.3 data plumbing;
replaces gates/eligibility/pair rules with Gemini's definitions.

Outputs: data/output/sector_report_v04_<date>/  + docs/reports/..._v04.md
"""

from __future__ import annotations

import argparse, json, sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sector_report_v03 import (PROJECT, SEMI_INDUSTRIES, HEALTHCARE_SECTOR,
                               BIOTECH_INDUSTRY, load_ranking, load_prices,
                               load_fcf_history, compute_returns,
                               daily_returns, fcf_stability, _fmt, _fmt_pct,
                               _tbl)

QMAP = {"EXCEPTIONAL": 4, "EXCELLENT": 3, "GOOD": 2, "AVERAGE": 1,
        "WEAK": 0, "POOR": 0, "INSUFFICIENT_DATA": -1}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--ranking", default=None)
    ap.add_argument("--db", default=str(PROJECT / "data" / "fundamentals.duckdb"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--report", default=None)
    args = ap.parse_args()

    ranking_path = Path(args.ranking) if args.ranking else (
        PROJECT / "data" / "output" / f"ranking_{args.date}.parquet")
    out_dir = Path(args.out) if args.out else (
        PROJECT / "data" / "output" / f"sector_report_v04_{args.date}")
    report_path = Path(args.report) if args.report else (
        PROJECT / "docs" / "reports"
        / f"sector_analysis_semis_healthcare_{args.date}_v04.md")
    out_dir.mkdir(parents=True, exist_ok=True)

    rk = load_ranking(ranking_path)
    asof = pd.to_datetime(rk["analysis_date"].iloc[0])
    semis = rk[(rk.sector == "Technology") & rk.industry.isin(SEMI_INDUSTRIES)]
    hcare = rk[rk.sector == HEALTHCARE_SECTOR]
    u = pd.concat([semis.assign(sector_group="SEMI"),
                   hcare.assign(sector_group="HCARE")]).reset_index(drop=True)
    tickers = sorted(u.ticker.unique())

    px, recon = load_prices(Path(args.db), tickers)
    ref_date = px.price_date.max()
    fcf_hist = load_fcf_history(Path(args.db), tickers, asof)

    rets = compute_returns(px, ref_date)
    dr = daily_returns(px, ref_date)
    mkt = dr.mean(axis=1)
    u = u.merge(rets, on="ticker", how="left")

    def _b(s): return s.fillna(False).astype(bool)
    def _v(x): return float(x) if pd.notna(x) else 0.0

    def beta_to(t):
        if t not in dr.columns: return np.nan
        j = dr[[t]].join(mkt.rename("m")).dropna()
        return float(np.cov(j[t], j["m"])[0, 1] / np.var(j["m"])) if len(j) >= 126 else np.nan

    def vol60(t):
        if t not in dr.columns: return np.nan
        r = dr[t].dropna().iloc[-60:]
        return float(r.std() * np.sqrt(252)) if len(r) >= 30 else np.nan

    u["beta"] = u.ticker.map(beta_to)
    u["vol60"] = u.ticker.map(vol60)
    u["q_tier"] = u.quality_status.map(QMAP).fillna(-1).astype(int)

    stab = fcf_stability(fcf_hist)
    u = u.merge(stab, on="ticker", how="left")
    u["fcf_stability_class"] = u.fcf_stability_class.fillna("UNKNOWN")
    u["fcf_annual_n"] = u.fcf_annual_n.fillna(0).astype(int)

    flags = u.red_flags.fillna("")
    u["f_lev"] = flags.str.contains("HIGH_LEVERAGE")
    u["f_rev"] = flags.str.contains("COLLAPSING_REVENUE")
    u["f_fcf"] = flags.str.contains("NEGATIVE_FCF")
    u["f_dil"] = flags.str.contains("DILUTION")
    u["f_neq"] = flags.str.contains("NEGATIVE_EQUITY")
    u["f_ldc"] = flags.str.contains("LOW_DATA_CONFIDENCE")
    u["f_crit"] = flags.str.contains("NEGATIVE_EQUITY")

    # cohort medians/percentiles for missing governed values
    for m in ["roic", "revenue_growth", "gross_margin", "fcf_growth",
              "share_dilution", "operating_margin_stability"]:
        med = u.groupby("industry")[m].transform("median")
        u[f"{m}_ind_med"] = med
        u[f"{m}_ind_pct"] = u.groupby("industry")[m].rank(pct=True)
    # sector bottom-25 / top-20 helpers
    u["fcf_growth_bot25"] = u.groupby("sector_group")["fcf_growth"].transform(
        lambda s: s <= s.quantile(0.25))
    u["dil_top20"] = u.groupby("sector_group")["share_dilution"].transform(
        lambda s: s >= s.quantile(0.80))
    # valuation percentiles: governed first, cohort fallback
    for m, pc in [("ev_sales", "ev_sales_industry_percentile"),
                  ("pe_ttm", "pe_ttm_industry_percentile"),
                  ("ev_ebitda", "ev_ebitda_industry_percentile"),
                  ("p_fcf", "p_fcf_industry_percentile")]:
        gov = u[pc] if pc in u else pd.Series(np.nan, index=u.index)
        coh = u.groupby("industry")[m].rank(pct=True) * 100
        n = u.groupby("industry")[m].transform("count")
        u[f"{m}_pct_used"] = gov.where(gov.notna(),
                                      coh.where(n >= 8)).fillna(np.nan)

    # ---------- Step 1 hard gates ----------
    reasons = []
    def gate(tic, stage, reason):
        reasons.append({"ticker": tic, "sector": "", "exclusion_stage": stage,
                        "exclusion_reason": reason})
    u["g1"] = _b((u.data_quality_score >= 50) & (u.quality_status != "WEAK"))
    u["g2_flags"] = ~_b(u.f_neq | u.f_ldc)
    u["g3_price"] = _b((u.price_status == "OK") & (u.price_lag_days.fillna(0) <= 3))
    u["g4_cap"] = _b(u.market_cap >= 250e6)
    u["eligible"] = _b(u.g1 & u.g2_flags & u.g3_price & u.g4_cap)

    for _, r in u.iterrows():
        sec = r.sector_group
        if not r.g1:
            gate(r.ticker, "STEP_1_HARD_GATE",
                 f"DQ={r.data_quality_score:.0f}/QSTATUS={r.quality_status}")
        if not r.g2_flags:
            gate(r.ticker, "STEP_1_HARD_GATE",
                 "FLAG:" + ";".join(c for c, f in
                 [("NEGATIVE_EQUITY", r.f_neq), ("LOW_DATA_CONFIDENCE", r.f_ldc)] if f))
        if not r.g3_price:
            gate(r.ticker, "STEP_1_HARD_GATE",
                 f"PRICE_STATUS={r.price_status}/LAG={r.price_lag_days}")
        if not r.g4_cap:
            gate(r.ticker, "STEP_1_HARD_GATE",
                 f"MARKET_CAP={'NaN' if pd.isna(r.market_cap) else int(r.market_cap)}")
    for rr in reasons:
        rr["sector"] = u.set_index("ticker").loc[rr["ticker"], "sector_group"] \
            if rr["ticker"] in set(u.ticker) else ""

    # negative-EBITDA leverage override (Gemini trap 2)
    u["nde_effective"] = np.where(
        _b(u.ebitda_ttm > 0), u.net_debt_to_ebitda,
        np.where(_b(u.revenue > 0), u.net_debt / u.revenue, np.nan))
    u["neg_ebitda_flag"] = _b(u.ebitda_ttm <= 0) & _b(u.net_debt > 0)
    # healthcare FCF denominator guard (trap 3)
    u["fcf_trusted"] = ~_b((u.sector_group == "HCARE") & (u.revenue <= 50e6))
    u["fcfm_eff"] = u.fcf_margin.where(u.fcf_trusted)

    # ---------- Step 2 eligibility ----------
    fcf_stable_ok = _b((u.fcf_consistency >= 0.70)
                       | (u.fcf_stability_class == "FCF_STABLE"))
    om_stab_top40 = _b(u.operating_margin_stability_ind_pct >= 0.60)
    u["long_elig"] = _b(u.eligible
        & (u.composite_score >= 70)
        & u.quality_status.isin(["EXCEPTIONAL", "EXCELLENT", "GOOD"])
        & fcf_stable_ok & _b(u.fcfm_eff > 0.10)
        & _b(u.roic >= u.roic_ind_med) & om_stab_top40
        & _b(u.nde_effective < 2.5) & ~u.f_lev)

    u["short_score_or_flags"] = _b((u.composite_score <= 35)
        | u.f_lev | u.f_rev | u.f_fcf | u.f_dil)
    u["short_fcf"] = _b((u.fcfm_eff < 0) | u.fcf_growth_bot25)
    u["short_bs"] = _b(u.dil_top20 | (u.nde_effective > 4.5) | u.neg_ebitda_flag)
    u["short_elig"] = _b(u.eligible & u.short_score_or_flags
                         & (u.short_fcf | u.short_bs))

    # inflation / de-rating signals
    u["inflated"] = _b(((u.ev_sales_pct_used > 80) | (u.pe_ttm_pct_used > 80))
        & _b(u.revenue_growth < u.revenue_growth_ind_med)
        & _b(u.gross_margin < u.gross_margin_ind_med))
    u["derated"] = _b(((u.ev_ebitda_pct_used < 35) | (u.p_fcf_pct_used < 35))
        & _b(u.roic > 0.12) & _b(u.fcfm_eff > 0))

    def thesis(r):
        if r.inflated: return "INFLATED_VALUATION"
        if r.neg_ebitda_flag or (r.short_bs and r.nde_effective > 4.5):
            return "DEBT_DILUTION"
        if r.f_fcf or r.short_fcf: return "FCF_COLLAPSE"
        return "DEBT_DILUTION" if r.short_bs else "FCF_COLLAPSE"
    u["primary_short_thesis"] = np.where(u.short_elig,
                                         u.apply(thesis, axis=1), "")

    # ---------- Step 3 pairs ----------
    longs = u[u.long_elig]; shorts = u[u.short_elig]
    rows = []
    for lg in longs.itertuples():
        for sh in shorts.itertuples():
            if lg.industry != sh.industry and lg.peer_group != sh.peer_group:
                rej = "STEP_3_NO_PEER_MATCH"; continue
            rej = None
            if (lg.composite_score - sh.composite_score) < 30:
                rej = "composite gap <30"
            elif (_v(lg.fcfm_eff) - _v(sh.fcfm_eff)) < 0.12:
                rej = "fcf_margin gap <12%"
            elif (lg.q_tier - sh.q_tier) < 2:
                rej = "quality_status gap <2 tiers"
            corr = np.nan
            if rej is None and lg.ticker in dr.columns and sh.ticker in dr.columns:
                j = dr[[lg.ticker, sh.ticker]].dropna()
                if len(j) >= 126:
                    corr = float(j.corr().iloc[0, 1])
                    if corr < 0.50: rej = f"corr {corr:.2f}<0.50"
                else:
                    rej = f"overlap {len(j)}<126"
            elif rej is None:
                rej = "no return series"
            if rej is not None:
                gate(lg.ticker, "STEP_3_NO_PEER_MATCH", f"pair {lg.ticker}/{sh.ticker}: {rej}")
                continue
            hedge_vol = (sh.vol60 / lg.vol60) if (pd.notna(lg.vol60) and pd.notna(sh.vol60) and lg.vol60 > 0) else np.nan
            hedge_beta = (lg.beta / sh.beta) if (pd.notna(lg.beta) and pd.notna(sh.beta) and sh.beta > 0) else np.nan
            rows.append({
                "pair_id": f"P{len(rows)+1:02d}",
                "long_ticker": lg.ticker, "short_ticker": sh.ticker,
                "industry": lg.industry,
                "factor_score_gap": lg.composite_score - sh.composite_score,
                "fcf_margin_gap": (_v(lg.fcfm_eff) - _v(sh.fcfm_eff)) * 100,
                "valuation_gap": np.nan,
                "return_correlation_1y": corr,
                "beta_ratio": hedge_beta,
                "suggested_hedge_ratio": hedge_vol,
                "quality_gap": lg.q_tier - sh.q_tier,
                "short_thesis": sh.primary_short_thesis})
    pairs = pd.DataFrame(rows)

    # ---------- outputs ----------
    LC = ["ticker", "company_name", "industry", "composite_score",
          "confidence_adjusted_score", "fcfm_eff", "fcf_consistency", "roic",
          "ev_ebitda", "ev_ebitda_pct_used", "industry_excess_1y", "risk_status",
          "inflated", "derated", "judgment_flag"]
    SC = ["ticker", "company_name", "industry", "composite_score", "fcfm_eff",
          "share_dilution", "nde_effective", "neg_ebitda_flag", "pe_ttm",
          "revenue_growth", "primary_short_thesis", "risk_status",
          "judgment_flag"]

    # judgment flags (Step 4)
    u["judgment_flag"] = np.select(
        [_b(u.ocf_to_net_income > 2.5) & _b(u.share_dilution > 0.03),
         u.inflated, _b(u.sector_group == "HCARE") & ~u.fcf_trusted],
        ["SBC-driven OCF/NI — inspect", "cyclical P/E check — verify not peak earnings",
         "FCF margin untrusted (rev<=$50M) — clinical vs structural"],
        default="")

    u["industry_excess_1y"] = u.return_1y - u.groupby("industry")[
        "return_1y"].transform("mean")

    ldf = u[u.long_elig].sort_values(
        ["confidence_adjusted_score", "ticker"], ascending=[False, True])
    sdf = u[u.short_elig].sort_values(
        ["composite_score", "ticker"], ascending=[True, True])

    ldf[LC].rename(columns={"fcfm_eff": "fcf_margin",
                            "ev_ebitda_pct_used": "ev_ebitda_peer_pct",
                            "industry_excess_1y": "1y_excess_return"}).to_csv(
        out_dir / "long_candidates.csv", index=False)
    sdf[SC].rename(columns={"fcfm_eff": "fcf_margin",
                            "nde_effective": "net_debt_to_ebitda"}).to_csv(
        out_dir / "short_candidates.csv", index=False)
    pairs.to_csv(out_dir / "recommended_pairs.csv", index=False)
    pd.DataFrame(reasons, columns=["ticker", "sector", "exclusion_stage",
                                   "exclusion_reason"]).to_csv(
        out_dir / "exclusion_audit_log.csv", index=False)
    u.to_parquet(out_dir / "sector_inventory.parquet", index=False)

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "methodology": "gemini_sector_deep_dive_spec_v0.4",
        "spec_source": "rev/gemini_sector_report_v1_advices.md",
        "asof_date": str(asof.date()), "price_ref_date": str(ref_date.date()),
        "inputs": {"ranking": str(ranking_path), "duckdb": str(args.db)},
        "rows": {"universe": len(u), "eligible": int(u.eligible.sum()),
                 "longs": len(ldf), "shorts": len(sdf),
                 "pairs": len(pairs), "exclusions": len(reasons)},
        "gates": "DQ>=50 & !WEAK; no NEG_EQUITY/LOW_DATA_CONFIDENCE; "
                 "price OK & lag<=3; market_cap>=250M",
        "long_rule": "composite>=70 & Q in EXC/EXCL/GOOD & fcf_consistency>=.70 "
                     "or FCF_STABLE & fcf_margin>10% & roic>=ind_med & "
                     "om_stab top40% & nde<2.5 & no HIGH_LEVERAGE",
        "short_rule": "(composite<=35 or flag LEV/REV/FCF/DIL) & (fcf_margin<0 "
                      "or fcf_growth bot25 or dil top20 or nde>4.5 or negEBITDA+nd>0)",
        "pair_rule": "same industry/peer_group; gaps comp>=30 & fcfm>=12% & "
                     "qtier>=2; corr>=0.50 over >=126d; vol/beta hedge ratios",
        "limitations": ["no borrow/locate -> pairs are research constructs",
                        "no event calendar; gross_margin trend proxied by "
                        "level vs industry median (no history)",
                        "peer n<8 -> cohort percentiles suppressed to NaN",
                        "scores static-quality only (INSUFFICIENT_HISTORY)"]}
    (out_dir / "report_manifest.json").write_text(json.dumps(manifest, indent=2))

    # ---------- markdown ----------
    L = ["# Sector Deep-Dive v0.4: Semiconductors & Healthcare — Gemini spec",
         "",
         f"**Date:** {datetime.now().date()} · **Spec:** external review "
         "(Gemini) · **Source:** ranking_" + str(asof.date()) +
         f".parquet + market_prices (ref {ref_date.date()})",
         "",
         "**Method:** Gemini's deterministic spec — hard gates (DQ≥50, no "
         "NEG_EQUITY/LOW_DATA_CONFIDENCE flags, fresh price, cap≥$250M) → "
         "factor+valuation eligibility → same-industry pair matching "
         "(corr≥0.50). **Research screen, not a validated strategy.**",
         "", "---", "",
         f"## 1. Gates — universe {len(u)} → eligible {int(u.eligible.sum())}",
         "",
         f"Gate failures: {len(reasons)} logged to exclusion_audit_log.csv. "
         "Rules: DQ≥50 & quality≠WEAK; no NEGATIVE_EQUITY/LOW_DATA_CONFIDENCE; "
         "price OK & lag≤3d; market_cap≥$250M.", ""]
    L.append(f"## 2. Long candidates ({len(ldf)})")
    L.append("")
    if len(ldf):
        L.append(_tbl(ldf, [
            ("Tkr", lambda r: r.ticker), ("Score", lambda r: _fmt(r.composite_score, 0)),
            ("CAdj", lambda r: _fmt(r.confidence_adjusted_score, 0)),
            ("FCFm", lambda r: _fmt_pct(r.fcfm_eff)),
            ("FCFcons", lambda r: _fmt(r.fcf_consistency, 2)),
            ("ROIC", lambda r: _fmt_pct(r.roic)),
            ("EV/E", lambda r: _fmt(r.ev_ebitda)),
            ("EVpct", lambda r: _fmt(r.ev_ebitda_pct_used, 0)),
            ("IndEx1y", lambda r: _fmt_pct(r.industry_excess_1y)),
            ("Note", lambda r: r.judgment_flag or "—")]))
    L.append("")
    L.append(f"## 3. Short candidates ({len(sdf)})")
    L.append("")
    if len(sdf):
        L.append(_tbl(sdf, [
            ("Tkr", lambda r: r.ticker), ("Score", lambda r: _fmt(r.composite_score, 0)),
            ("Thesis", lambda r: r.primary_short_thesis),
            ("FCFm", lambda r: _fmt_pct(r.fcfm_eff)),
            ("Dil", lambda r: _fmt_pct(r.share_dilution)),
            ("ND/E*", lambda r: _fmt(r.nde_effective)),
            ("P/E", lambda r: _fmt(r.pe_ttm)),
            ("RevG", lambda r: _fmt_pct(r.revenue_growth)),
            ("Flags", lambda r: r.red_flags or "—"),
            ("Note", lambda r: r.judgment_flag or "—")]))
    L.append("")
    L.append(f"## 4. Recommended pairs ({len(pairs)})")
    L.append("")
    if len(pairs):
        L.append(_tbl(pairs, [
            ("Pair", lambda r: f"{r.long_ticker}/{r.short_ticker}"),
            ("Industry", lambda r: str(r.industry)[:28]),
            ("ScGap", lambda r: _fmt(r.factor_score_gap, 0)),
            ("FCFgap", lambda r: f"{r.fcf_margin_gap:+.1f}pp"),
            ("Corr", lambda r: _fmt(r.return_correlation_1y, 2)),
            ("βratio", lambda r: _fmt(r.beta_ratio, 2)),
            ("Hedge", lambda r: _fmt(r.suggested_hedge_ratio, 2)),
            ("Thesis", lambda r: r.short_thesis)]))
    else:
        L.append("No pairs cleared all deterministic rules "
                 "(same industry + gaps + corr≥0.50).")
    L.append("")
    L.append("## 5. Gemini scope boundaries")
    L.append("")
    for x in manifest["limitations"]:
        L.append(f"- {x}")
    L.append(f"- Artifacts: `{out_dir}` — long_candidates.csv, "
             "short_candidates.csv, recommended_pairs.csv, "
             "exclusion_audit_log.csv, sector_inventory.parquet, "
             "report_manifest.json.")
    report_path.write_text("\n".join(L), encoding="utf-8")
    print(f"OK {out_dir}\nOK {report_path}\neligible={int(u.eligible.sum())} "
          f"longs={len(ldf)} shorts={len(sdf)} pairs={len(pairs)} excl={len(reasons)}")


if __name__ == "__main__":
    sys.exit(main())
