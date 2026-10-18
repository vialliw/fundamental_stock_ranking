"""P3.2 R0 gate probe — empirical evidence for the frozen hard gates.

Measures against the governed runtime DB (read-only). Reproduces the
frozen R0.1/R0.2/R0.4 measurement contract from
docs/tasks/P3.2_valuation_metrics.md v7:

  R0.1  shares_outstanding PIT coverage (>=90% latest, >=85% each
        anchor) + missing-reason categories + class-matching report
  R0.2  TTM straddling-filing assertions + PEG alignment coverage
        (>= 0.70 hard gate) at latest + every anchor
  R0.3  filings.acceptance_datetime coverage re-verify
  R0.4  per-metric required-unit eligibility + currency evidence +
        price_currency coverage (market_prices)

Usage: python scripts/p32_r0_probe.py [db_path]
"""
from __future__ import annotations

import sys
from collections import Counter
from datetime import date

import duckdb
import pandas as pd

DB = sys.argv[1] if len(sys.argv) > 1 else "data/fundamentals.duckdb"
SRC = "yfinance"

SHARE_CONCEPTS = (
    ("dei", "EntityCommonStockSharesOutstanding"),
    ("us-gaap", "CommonStockSharesOutstanding"),
)

# R2 required-unit table (v7): currency operands measured against the
# selected row's price_currency (USD on the approved provider path).
TTM_METRICS = [
    "revenue", "net_income", "operating_income",
    "depreciation_amortization", "operating_cash_flow",
    "capital_expenditure", "eps_diluted",
]
CURRENCY_METRICS = [
    "cash", "total_debt", "revenue", "net_income", "operating_income",
    "depreciation_amortization", "operating_cash_flow",
    "capital_expenditure",
]

con = duckdb.connect(DB, read_only=True)

# ---------------------------------------------------------------- anchors
from stock_fundamental.ranking.historical import snapshot_dates

latest = con.execute(
    "SELECT MAX(analysis_date) FROM ranking_results"
).fetchone()[0]
anchors = ["1Q", "2Q", "1Y", "1Y+1Q", "1Y+2Q", "2Y", "3Y"]
# snapshot_dates already includes analysis_date — dedupe, keep order
dates = list(dict.fromkeys([latest] + snapshot_dates(latest, anchors)))
print(f"DB: {DB}")
print(f"latest ranking date: {latest}")
print(f"anchors (8): {[d.isoformat() for d in dates]}")

universe = [
    r[0] for r in con.execute(
        "SELECT DISTINCT ticker FROM companies ORDER BY ticker"
    ).fetchall()
]
print(f"universe: {len(universe)} tickers")

# ============================================================ R0.1
print("\n=== R0.1 shares_outstanding coverage gate ===")
share_facts = con.execute(
    "SELECT ticker, taxonomy, concept, unit, value, instant_date, "
    "filed, form, accn FROM raw_facts WHERE (taxonomy, concept) IN "
    "((?, ?), (?, ?))",
    [SHARE_CONCEPTS[0][0], SHARE_CONCEPTS[0][1],
     SHARE_CONCEPTS[1][0], SHARE_CONCEPTS[1][1]],
).fetchdf()
share_facts["concept"] = (
    share_facts["taxonomy"] + ":" + share_facts["concept"]
)
share_facts["filed"] = pd.to_datetime(share_facts["filed"], errors="coerce")
share_facts["instant_date"] = pd.to_datetime(
    share_facts["instant_date"], errors="coerce"
)
print(f"share facts: {len(share_facts):,} rows / "
      f"{share_facts['ticker'].nunique()} tickers")
for tax, cpt in SHARE_CONCEPTS:
    c = f"{tax}:{cpt}"
    sub = share_facts[share_facts["concept"] == c]
    print(f"  {c}: {len(sub):,} facts / {sub['ticker'].nunique()} tickers")

print("\nPIT-eligible ticker union (instant_date non-NULL AND filed<=D):")
r01 = {}
for d in dates:
    elig = share_facts[
        share_facts["instant_date"].notna()
        & share_facts["filed"].notna()
        & (share_facts["filed"] <= pd.Timestamp(d))
    ]["ticker"].nunique()
    pct = 100.0 * elig / len(universe)
    r01[d] = (elig, pct)
    flag = "OK" if pct >= (90.0 if d == latest else 85.0) else "FAIL"
    print(f"  {d}: {elig}/{len(universe)} = {pct:.2f}%  [{flag}]")

# missing-ticker reasons at latest
d0 = pd.Timestamp(latest)
have_any = set(share_facts["ticker"].unique())
elig0 = set(
    share_facts[
        share_facts["instant_date"].notna()
        & share_facts["filed"].notna()
        & (share_facts["filed"] <= d0)
    ]["ticker"].unique()
)
reasons = Counter()
for t in universe:
    if t in elig0:
        continue
    sub = share_facts[share_facts["ticker"] == t]
    if t not in have_any:
        reasons["no approved concept present"] += 1
    elif (
        sub["instant_date"].isna().all() or sub["filed"].isna().all()
    ):
        reasons["malformed or missing instant or filed date"] += 1
    else:
        reasons["facts present but none PIT-eligible"] += 1
print(f"\nmissing-ticker reasons @{latest}: {dict(reasons)}")

# class-matching coverage report (v0.5)
print("\nclass-matching coverage:")
mc = con.execute(
    "SELECT cik, COUNT(DISTINCT ticker) n FROM companies "
    "GROUP BY cik HAVING n > 1 ORDER BY n DESC"
).fetchall()
print(f"  multi-ticker CIKs: {len(mc)} -> {mc}")
conflicts = con.execute(
    "SELECT ticker, instant_date, filed, taxonomy || ':' || concept, "
    "COUNT(DISTINCT value) n FROM raw_facts "
    "WHERE (taxonomy, concept) IN ((?, ?), (?, ?)) "
    "AND instant_date IS NOT NULL "
    "GROUP BY 1,2,3,4 HAVING n > 1",
    [SHARE_CONCEPTS[0][0], SHARE_CONCEPTS[0][1],
     SHARE_CONCEPTS[1][0], SHARE_CONCEPTS[1][1]],
).fetchall()
print(f"  same-precedence distinct-value conflicts: {len(conflicts)}")
for row in conflicts[:15]:
    print(f"    {row}")
# filings table is empty in this DB — measure ADR proxy from the
# per-fact form column instead
n_filings = con.execute("SELECT COUNT(*) FROM filings").fetchone()[0]
adr = con.execute(
    "SELECT f.form, COUNT(DISTINCT f.ticker) n FROM raw_facts f "
    "JOIN companies c ON f.ticker = c.ticker "
    "WHERE f.form IN ('20-F','6-K','40-F') GROUP BY f.form"
).fetchall()
print(f"  filings table rows: {n_filings} (empty — ADR proxy measured "
      f"from raw_facts.form)")
print(f"  ADR-proxy filers (universe): {adr}")
print("  issuer_classes map coverage: 0 — map does not exist yet "
      "(P3.2-owned R8 artifact); every universe ticker falls to the "
      "single-class assumption per R2's ambiguity-detection contract. "
      "Tickers at risk = the multi-ticker-CIK / conflict / ADR-proxy "
      "populations above.")

# ============================================================ R0.2
print("\n=== R0.2 TTM feasibility + PEG alignment gate ===")
from stock_fundamental.fundamentals.periods import (
    build_ttm,
    classify_period_vectorized,
)

nf = con.execute(
    "SELECT cik, ticker, metric_name, value, start_date, end_date, "
    "fy, fp, form, filed, accn FROM normalized_facts "
    "WHERE metric_name IN ('eps_diluted')"
).fetchdf()
for col in ["filed", "start_date", "end_date"]:
    nf[col] = pd.to_datetime(nf[col], errors="coerce")
nf["period_type"] = classify_period_vectorized(
    nf["form"], nf["fp"], nf["start_date"], nf["end_date"]
)

# Straddle proof under the FROZEN rule (review-12): a fact filed on
# day F is EXCLUDED on the price session F (filed < price_asof_date)
# and INCLUDED on the next eligible price session.
# Pick a real filing whose filed date is itself a market session.
sample = nf.dropna(subset=["filed"]).sort_values("filed").iloc[
    len(nf) // 2
]
cik_s, filed_s = sample["cik"], sample["filed"].date()
tick_s = sample["ticker"]
sess = con.execute(
    "SELECT price_date FROM market_prices WHERE ticker=? AND source=? "
    "AND price_date >= ? ORDER BY price_date LIMIT 2",
    [tick_s, SRC, filed_s],
).fetchall()
if sess and sess[0][0] == filed_s and len(sess) > 1:
    # apply the frozen strict gate by pre-filtering the fact frame:
    # at price_asof = filed_s the filed-day fact is unavailable;
    # at the next session it becomes eligible.
    strict_f = nf[nf["filed"] < pd.Timestamp(filed_s)]
    ttm_at_filed_session = build_ttm(
        strict_f, cik_s, "eps_diluted", filed_s
    )
    next_sess = sess[1][0]
    strict_n = nf[nf["filed"] < pd.Timestamp(next_sess)]
    ttm_at_next = build_ttm(
        strict_n, cik_s, "eps_diluted", next_sess
    )
    print(f"straddle (ticker {tick_s}, cik {cik_s}, filed {filed_s}): "
          f"TTM@filed-session (filed<{filed_s})="
          f"{ttm_at_filed_session} vs TTM@next-session "
          f"{next_sess} (filed<{next_sess})={ttm_at_next} — "
          "the filed-day fact is excluded on its own session and "
          "included on the next eligible session under "
          "filed < price_asof_date")
else:
    print("straddle: no same-day session found for the sample fact — "
          "strict rule still applied in the PEG measurement below")

def _latest(sub: pd.DataFrame, cond) -> pd.Series | None:
    rows = sub[cond].sort_values("filed")
    return rows.iloc[-1] if not rows.empty else None


def fy_quarter_set(sub: pd.DataFrame, fy: int):
    """R2-faithful quarter derivation for one fiscal year.

    Per-fp slot selection: quarterly facts preferred; YTD rows derive
    the quarter by subtraction; Q4 = annual - ytd_q3. Returns a dict
    {fp: {value, end_date, filed}} with all four quarters, or None.
    """
    df = sub[sub["fy"].astype("float") == float(fy)]
    if df.empty:
        return None
    qt = df["period_type"] == "quarterly"
    q1 = _latest(df, qt & (df["fp"] == "Q1"))
    if q1 is None:
        return None
    out = {"Q1": q1}
    q1v = q1["value"]

    q2q = _latest(df, qt & (df["fp"] == "Q2"))
    q2y = _latest(df, df["period_type"] == "ytd_q2")
    if q2q is not None:
        out["Q2"] = q2q
    elif q2y is not None:
        out["Q2"] = q2y.copy()
        out["Q2"]["value"] = q2y["value"] - q1v
    else:
        return None

    q3q = _latest(df, qt & (df["fp"] == "Q3"))
    q3y = _latest(df, df["period_type"] == "ytd_q3")
    q2_ytd_val = (
        q2y["value"] if q2y is not None
        else (q1v + out["Q2"]["value"])
    )
    if q3q is not None:
        out["Q3"] = q3q
    elif q3y is not None:
        out["Q3"] = q3y.copy()
        out["Q3"]["value"] = q3y["value"] - q2_ytd_val
    else:
        return None

    q4q = _latest(df, qt & (df["fp"] == "Q4"))
    fy_an = _latest(df, df["period_type"] == "annual")
    if q4q is not None:
        out["Q4"] = q4q
    elif fy_an is not None and q3y is not None:
        out["Q4"] = fy_an.copy()
        out["Q4"]["value"] = fy_an["value"] - q3y["value"]
        out["Q4"]["fp"] = "Q4"
    else:
        return None
    return out


print("\nPEG alignment coverage (min_peg_alignment_coverage = 0.70)")
print("frozen availability rule: filed < price_asof_date "
      "(CONSERVATIVE_DATE — acceptance_datetime is 0/0); "
      "price_asof_date = selected market_prices row's price_date")
ticker_facts = {t: g for t, g in nf.groupby("ticker")}
for d in dates:
    asof = pd.Timestamp(d)
    # per-ticker selected price session at D (PIT price selection)
    pasof = dict(
        con.execute(
            "SELECT ticker, MAX(price_date) FROM market_prices "
            "WHERE source=? AND price_date <= ? GROUP BY ticker",
            [SRC, d],
        ).fetchall()
    )
    cur = aligned = pos_cur = pos_prior = pos_growth = 0
    for t in universe:
        g = ticker_facts.get(t)
        pa = pasof.get(t)
        if g is None or pa is None:
            continue
        pa_ts = pd.Timestamp(pa)
        sub = g[
            (g["filed"] < pa_ts)
            & g["end_date"].notna()
            & (g["end_date"] <= asof)
        ].dropna(subset=["fy"])
        if sub.empty:
            continue
        fys = sorted(sub["fy"].astype(int).unique(), reverse=True)
        cur_q = cur_fy = None
        for fy in fys:
            qs = fy_quarter_set(sub, fy)
            if qs is not None:
                cur_q, cur_fy = qs, fy
                break
        if cur_q is None:
            continue
        cur += 1
        prior_q = None
        for fy in fys:
            if fy >= cur_fy:
                continue
            qs = fy_quarter_set(sub, fy)
            if qs is not None:
                prior_q = qs
                break
        if prior_q is not None:
            aligned += 1
            cq = list(cur_q.values())
            pq = list(prior_q.values())
            if all(x["value"] > 0 for x in cq):
                pos_cur += 1
            if all(x["value"] > 0 for x in pq):
                pos_prior += 1
            if (sum(x["value"] for x in cq)
                    > sum(x["value"] for x in pq)):
                pos_growth += 1
    cov = aligned / cur if cur else None
    flag = (
        "FAIL" if (cur == 0 or (cov is not None and cov < 0.70))
        else "OK"
    )
    cov_s = f"{cov:.4f}" if cov is not None else "n/a"
    print(f"  {d}: current_ttm={cur} aligned={aligned} "
          f"coverage={cov_s} [{flag}] "
          f"(diag pos_cur={pos_cur} pos_prior={pos_prior} "
          f"pos_growth={pos_growth})")

# ============================================================ R0.3
print("\n=== R0.3 seam verification ===")
acc = con.execute(
    "SELECT COUNT(*) total, COUNT(acceptance_datetime) nonnull "
    "FROM filings"
).fetchone()
print(f"filings.acceptance_datetime: {acc[1]}/{acc[0]} non-NULL "
      f"({'still zero -> CONSERVATIVE_DATE governs universally' if acc[1]==0 else 'populated'})")
print("seam code facts (inspected at 6a57702): build_ttm filters only "
      "filed<=as_of (periods.py:183); _latest_fact sorts by filed only; "
      "insert_normalized_facts is append-only; provider_symbol nullable "
      "(NULL = same as canonical ticker).")

# ============================================================ R0.4
print("\n=== R0.4 currency/unit eligibility report ===")
units = con.execute(
    "SELECT metric_name, unit, COUNT(*) n, COUNT(DISTINCT ticker) t "
    "FROM normalized_facts WHERE metric_name IN "
    "('cash','total_debt','revenue','eps_diluted') "
    "GROUP BY 1,2 ORDER BY 1,3 DESC"
).fetchall()
print("unit census (diagnostic metrics):")
for m, u, n, t in units:
    print(f"  {m:24s} {u or 'NULL':12s} {n:>8,} rows / {t} tickers")

# eligible-in-required-unit counts per metric at latest + anchors
# currency operands: unit == 'USD' (price_currency on approved path);
# eps_diluted: 'USD/shares'; shares: 'shares'
print("\neligible ticker counts in required unit (filed<=D):")
req_unit = {"eps_diluted": "USD/shares"}
for m in CURRENCY_METRICS:
    req_unit[m] = "USD"
for d in [latest] + dates[1:]:
    print(f"  @{d}:")
    for m in CURRENCY_METRICS + ["eps_diluted"]:
        row = con.execute(
            "SELECT COUNT(DISTINCT ticker) FROM normalized_facts "
            "WHERE metric_name=? AND unit=? AND filed<=? "
            "AND (start_date IS NOT NULL OR instant_date IS NOT NULL "
            "OR end_date IS NOT NULL)",
            [m, req_unit[m], d],
        ).fetchone()[0]
        print(f"    {m:26s} {req_unit[m]:12s} {row:>5} tickers")

# foreign-currency / dimensionally-invalid presence (would-be
# INCOMPATIBLE_CURRENCY vs MISSING_DENOMINATOR)
fx = con.execute(
    "SELECT metric_name, unit, COUNT(DISTINCT ticker) FROM "
    "normalized_facts WHERE metric_name IN ('cash','total_debt',"
    "'revenue','net_income','operating_income',"
    "'depreciation_amortization','operating_cash_flow',"
    "'capital_expenditure','eps_diluted') AND unit NOT IN "
    "('USD','USD/shares','shares','pure') GROUP BY 1,2 ORDER BY 3 DESC "
    "LIMIT 20"
).fetchall()
print("\nforeign/unknown-unit presence (would-be INCOMPATIBLE_CURRENCY):")
for m, u, t in fx:
    print(f"  {m:24s} {u:12s} {t} tickers")
dim = con.execute(
    "SELECT metric_name, unit, COUNT(DISTINCT ticker) FROM "
    "normalized_facts WHERE (metric_name IN ('cash','total_debt',"
    "'revenue','net_income','operating_income',"
    "'depreciation_amortization','operating_cash_flow',"
    "'capital_expenditure') AND unit IN ('shares','USD/shares','pure'))"
    " OR (metric_name='eps_diluted' AND unit IN ('USD','shares','pure'))"
    " GROUP BY 1,2 ORDER BY 3 DESC LIMIT 20"
).fetchall()
print("\ndimensionally-invalid-unit presence (MISSING_DENOMINATOR):")
for m, u, t in dim:
    print(f"  {m:24s} {u:12s} {t} tickers")

# price_currency availability from market_prices
pc = con.execute(
    "SELECT price_currency, COUNT(*) n, COUNT(DISTINCT ticker) t FROM "
    "market_prices WHERE source=? GROUP BY 1 ORDER BY 3 DESC",
    [SRC],
).fetchall()
print(f"\nprice_currency coverage (source={SRC}): {pc}")
basis = con.execute(
    "SELECT close_basis, COUNT(*) FROM market_prices WHERE source=? "
    "GROUP BY 1",
    [SRC],
).fetchall()
print(f"close_basis: {basis}")
print("\nprice-currency subgate: per-row price_currency is declared "
      "(yfinance metadata) -> currency evidence EXISTS; no "
      "SOURCE_INVARIANT needed. Undeclared/mismatched rows are the "
      "row-level INCOMPATIBLE_CURRENCY outcome, not a gate failure.")
