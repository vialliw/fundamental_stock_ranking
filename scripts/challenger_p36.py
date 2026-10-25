"""P3.6 R6 — read-only challenger study: Yahoo industry as benchmark
group vs the existing SIC-derived peer_group. Zero production effect —
reads persisted ranking_results + classification_observations only,
writes docs/Devin_YYYYMMDD_P3_6_challenger.md."""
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

snap = db.query_df("SELECT MAX(analysis_date) d FROM ranking_results").iloc[0]["d"]
frame = db.query_df(
    "SELECT * FROM ranking_results WHERE analysis_date = ?", [str(snap)])
obs = db.latest_classification_observations()
meta = obs.set_index("ticker")[["industry", "sector"]].rename(
    columns={"industry": "yf_industry", "sector": "yf_sector"})
base = frame.join(meta, on="ticker")

# Experimental: Yahoo industry as the benchmark dimension.
exp = base.copy()
exp["peer_group"] = exp["yf_industry"]
# Strip already-computed relative columns — the step's mutation guard
# requires them absent (challenger recomputes from absolute metrics).
rel_suffix = ("_median", "_observation_n", "_percentile",
              "_reliability", "_level", "_group")
drop = [c for c in exp.columns
        if any(c.endswith(s) for s in rel_suffix)
        and ("_peer_group_" in c or "_industry_" in c)]
drop += ["valuation_score", "valuation_metric_coverage",
         "valuation_metric_count", "valuation_status",
         "valuation_relative_reasons"]
exp = exp.drop(columns=[c for c in drop if c in exp.columns])
exp = add_valuation_relatives(
    exp, vcfg.metrics, ranking_cfg.benchmark_reliability.bands,
    vcfg.min_benchmark_observations, vcfg.min_coverage)

dim = "peer_group"
metrics = list(R.RELATIVE_METRIC_NAMES)


def cov(df, col):
    ev = df[df["valuation_evaluated"] == True] if "valuation_evaluated" in df else df
    return int(ev[col].notna().sum()), len(ev)


rows = []
for m in metrics:
    cur_n, n_ev = cov(base, f"{m}_{dim}_percentile")
    exp_n, _ = cov(exp, f"{m}_{dim}_percentile")
    rows.append({"metric": m, "current_pct": cur_n, "yahoo_pct": exp_n})

cur_score_n, n_ev = cov(base, "valuation_score")
exp_score_n, _ = cov(exp, "valuation_score")

# overlap correlation on names scored under both
j = base[["ticker", "valuation_score"]].rename(columns={"valuation_score": "cur"})
j = j.join(exp.set_index("ticker")["valuation_score"].rename("yahoo"), on="ticker")
both = j.dropna()
corr = both["cur"].corr(both["yahoo"]) if len(both) > 2 else float("nan")

# group size distribution under each basis
def gsize(df, label_col):
    return (df[df["valuation_evaluated"] == True]
            .groupby(label_col)["ticker"].count())
cur_g = gsize(base, "peer_group")
exp_g = gsize(exp, "peer_group")

ng_cur = (base["peer_group"].isna() | base["peer_group"].eq("Unknown")).sum()
ng_exp = (exp["peer_group"].isna() | exp["peer_group"].eq("Unknown")).sum()

doc = [
    f"# P3.6 Challenger Study — Yahoo industry vs SIC peer_group ({snap})",
    "",
    "**Read-only evidence artifact — zero production effect.** Per spec v3 "
    "R6: informs a possible future methodology gate only.",
    "",
    "## Coverage (evaluated rows)",
    "",
    "| metric | current peer_group n | yahoo industry n |",
    "|---|---|---|",
]
for r in rows:
    doc.append(f"| {r['metric']} | {r['current_pct']} | {r['yahoo_pct']} |")
doc += [
    f"| **valuation_score** | **{cur_score_n}/{n_ev}** "
    f"({cur_score_n/n_ev:.1%}) | **{exp_score_n}/{n_ev}** "
    f"({exp_score_n/n_ev:.1%}) |",
    "",
    "## NO_GROUP rows (evaluated)",
    f"- current peer_group basis: {ng_cur}",
    f"- yahoo industry basis: {ng_exp}",
    "",
    "## Group-size distribution",
    f"- current: {len(cur_g)} groups, median size "
    f"{cur_g.median():.0f}, groups n<5: {(cur_g < 5).sum()}",
    f"- yahoo: {len(exp_g)} groups, median size "
    f"{exp_g.median():.0f}, groups n<5: {(exp_g < 5).sum()}",
    "",
    "## Score agreement (names scored under both bases)",
    f"- n = {len(both)}; Pearson corr(valuation_score) = {corr:.4f}",
]
out = Path("docs/Devin_20261025_P3_6_challenger.md")
out.write_text("\n".join(doc), encoding="utf-8")
print(json.dumps({"scored_current": cur_score_n, "scored_yahoo": exp_score_n,
                  "corr": round(float(corr), 4), "both": len(both)}))
