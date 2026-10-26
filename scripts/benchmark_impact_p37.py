"""P3.7 R6 — benchmark-impact study: P1.0 SIC basis vs P2.0
consolidated basis on the latest snapshot. Read-only; writes
docs/Devin_YYYYMMDD_P3_7_benchmark_impact.md."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import pandas as pd
from stock_fundamental.config.loader import load_app_config, load_ranking_config
from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.valuation.relative import add_valuation_relatives
from stock_fundamental.valuation import reasons as R

app = load_app_config()
ranking_cfg = load_ranking_config()
db = DuckDBManager(app.storage.database)
vcfg = app.valuation

snap = db.query_df(
    "SELECT MAX(analysis_date) d FROM ranking_results").iloc[0]["d"]
frame = db.query_df(
    "SELECT * FROM ranking_results WHERE analysis_date = ?", [str(snap)])

# P2.0 labels: latest eligible consolidated observation per ticker.
obs = db.query_df(
    "SELECT ticker, sector, industry, eligible, observed_at "
    "FROM classification_observations WHERE source='consolidated' "
    "QUALIFY row_number() OVER (PARTITION BY ticker ORDER BY "
    "observed_at DESC) = 1")
obs = obs[obs["eligible"] == True]  # noqa: E712
lab = obs.set_index("ticker")[["sector", "industry"]]
base = frame.join(lab.rename(columns={
    "sector": "p2_sector", "industry": "p2_industry"}), on="ticker")

rel_suffix = ("_median", "_observation_n", "_percentile",
              "_reliability", "_level", "_group")
drop = [c for c in base.columns
        if any(c.endswith(s) for s in rel_suffix)
        and ("_peer_group_" in c or "_industry_" in c)]
drop += ["valuation_score", "valuation_metric_coverage",
         "valuation_metric_count", "valuation_status",
         "valuation_relative_reasons"]
exp = base.drop(columns=[c for c in drop if c in base.columns]).copy()
exp["peer_group"] = exp["p2_industry"]
exp["sector"] = exp["p2_sector"]
exp = add_valuation_relatives(
    exp, vcfg.metrics, ranking_cfg.benchmark_reliability.bands,
    vcfg.min_benchmark_observations, vcfg.min_coverage)

def cov(df, col):
    ev = df[df["valuation_evaluated"] == True]  # noqa: E712
    return int(ev[col].notna().sum()), len(ev)

dim = "peer_group"
rows = []
for m in R.RELATIVE_METRIC_NAMES:
    cur_n, n_ev = cov(base, f"{m}_{dim}_percentile")
    exp_n, _ = cov(exp, f"{m}_{dim}_percentile")
    rows.append({"metric": m, "p1_n": cur_n, "p2_n": exp_n})

cur_score_n, n_ev = cov(base, "valuation_score")
exp_score_n, _ = cov(exp, "valuation_score")

j = base[["ticker", "valuation_score"]].rename(
    columns={"valuation_score": "p1"})
j = j.join(exp.set_index("ticker")["valuation_score"].rename("p2"),
           on="ticker")
both = j.dropna()
corr = both["p1"].corr(both["p2"]) if len(both) > 2 else float("nan")
top_moves = (both.assign(delta=(both["p2"] - both["p1"]).abs())
             .nlargest(10, "delta"))

def gsize(df):
    return (df[df["valuation_evaluated"] == True]  # noqa: E712
            .groupby("peer_group")["ticker"].count())
g1, g2 = gsize(base), gsize(exp)
ng1 = int((base["peer_group"].isna()
           | base["peer_group"].eq("Unknown")).sum())
ng2 = int((exp["peer_group"].isna()
           | exp["peer_group"].eq("Unknown")).sum())

doc = [
    f"# P3.7 Benchmark-Impact Study — P1.0 vs P2.0 basis ({snap})",
    "",
    "Read-only comparison of the benchmark group basis: existing SIC "
    "peer_group (P1.0) vs consolidated industry=peer_group (P2.0).",
    "",
    "## Coverage (evaluated rows)",
    "",
    "| metric | P1.0 n | P2.0 n |",
    "|---|---|---|",
]
for r in rows:
    doc.append(f"| {r['metric']} | {r['p1_n']} | {r['p2_n']} |")
doc += [
    f"| **valuation_score** | **{cur_score_n}/{n_ev}** "
    f"({cur_score_n/n_ev:.1%}) | **{exp_score_n}/{n_ev}** "
    f"({exp_score_n/n_ev:.1%}) |",
    "",
    "## NO_GROUP rows (evaluated)",
    f"- P1.0: {ng1}  ({ng1/n_ev:.1%})",
    f"- P2.0: {ng2}  ({ng2/n_ev:.1%})",
    "",
    "## Group-size distribution",
    f"- P1.0: {len(g1)} groups, median {g1.median():.0f}, "
    f"n<5: {(g1 < 5).sum()}",
    f"- P2.0: {len(g2)} groups, median {g2.median():.0f}, "
    f"n<5: {(g2 < 5).sum()}",
    "",
    "## Score agreement (names scored under both)",
    f"- n = {len(both)}; Pearson corr = {corr:.4f}",
    "",
    "## Largest issuer score movements |Δ| top 10",
    "",
    "| ticker | P1.0 | P2.0 | Δ |",
    "|---|---|---|---|",
]
for t, r in top_moves.iterrows():
    doc.append(f"| {t} | {r['p1']:.1f} | {r['p2']:.1f} | {r['delta']:.1f} |")

out = Path("docs/Devin_20261026_P3_7_benchmark_impact.md")
out.write_text("\n".join(doc), encoding="utf-8")
print(json.dumps({"p1_scored": cur_score_n, "p2_scored": exp_score_n,
                  "corr": round(float(corr), 4), "both": len(both),
                  "nogroup_p1": ng1, "nogroup_p2": ng2}))
