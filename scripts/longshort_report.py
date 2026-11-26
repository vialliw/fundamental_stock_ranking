"""Long/short candidate report — routine screen, draft v1.

Reads the latest (or --date) ranking_*.parquet and emits a markdown
report pairing a LONG leader with a SHORT laggard inside each industry
with n>=MIN_N tickers passing the data-quality gate.

Tiers (tune below):
  LONG_STRONG : GOOD status, DQ>=70, conf-adjusted >=60
  LONG_FAIR   : DQ>=50, conf-adjusted >=50
  SHORT_STRONG: HIGH_RISK (or WEAK carrying a red flag), DQ>=50,
                composite <=40
  SHORT_FAIR  : WEAK, DQ>=50, composite <=50

Pairing rule (per user spec): a STRONG side is always reported even
when its counterparty is only FAIR (ONE-SIDED); IDEAL = both STRONG.
Unpaired universe standouts are listed separately.

Usage:
    python scripts/longshort_report.py                 # latest parquet
    python scripts/longshort_report.py --date 2026-11-25
    python scripts/longshort_report.py --no-file       # stdout only
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "data" / "output"

DQ_GATE = 50
MIN_N = 3

LONG_STRONG = dict(status="GOOD", dq=70, adj=60.0)
LONG_FAIR = dict(dq=DQ_GATE, adj=50.0)
SHORT_STRONG = dict(dq=DQ_GATE, comp=40.0)
SHORT_FAIR = dict(dq=DQ_GATE, comp=50.0)

COLS = ["ticker", "industry", "rank", "composite_score",
        "confidence_adjusted_score", "data_quality_score",
        "investment_status", "valuation_score", "red_flags",
        "market_cap", "why_good", "why_bad"]


def _latest_parquet() -> Path:
    files = sorted(OUT_DIR.glob("ranking_*.parquet"))
    if not files:
        raise SystemExit(f"no ranking_*.parquet in {OUT_DIR}")
    return files[-1]


def _tier_long(r) -> str:
    if (r.investment_status == LONG_STRONG["status"]
            and r.data_quality_score >= LONG_STRONG["dq"]
            and r.confidence_adjusted_score >= LONG_STRONG["adj"]):
        return "STRONG"
    if (r.data_quality_score >= LONG_FAIR["dq"]
            and r.confidence_adjusted_score >= LONG_FAIR["adj"]):
        return "FAIR"
    return "NONE"


def _tier_short(r) -> str:
    flagged = isinstance(r.red_flags, str) and bool(r.red_flags)
    if (r.data_quality_score >= SHORT_STRONG["dq"]
            and r.composite_score <= SHORT_STRONG["comp"]
            and (r.investment_status == "HIGH_RISK"
                 or (r.investment_status == "WEAK" and flagged))):
        return "STRONG"
    if (r.data_quality_score >= SHORT_FAIR["dq"]
            and r.composite_score <= SHORT_FAIR["comp"]
            and r.investment_status == "WEAK"):
        return "FAIR"
    return "NONE"


def _row(r) -> str:
    fl = r.red_flags if isinstance(r.red_flags, str) and r.red_flags else "-"
    val = f"{r.valuation_score:.0f}" if pd.notna(r.valuation_score) else "n/a"
    return (f"| {r.ticker} | {int(r['rank'])} | {r.composite_score:.1f} "
            f"| {r.confidence_adjusted_score:.1f} | {int(r.data_quality_score)} "
            f"| {r.investment_status} | {val} | {fl} |")


HDR = ("| ticker | rank | comp | adj | DQ | status | val | flags |\n"
       "|---|---|---|---|---|---|---|---|")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", type=str, default=None)
    ap.add_argument("--no-file", action="store_true")
    args = ap.parse_args()

    path = (OUT_DIR / f"ranking_{args.date}.parquet"
            if args.date else _latest_parquet())
    df = pd.read_parquet(path)[COLS]
    asof = path.stem.replace("ranking_", "")

    pairs, one_long, one_short = [], [], []
    for ind, g in df.groupby("industry"):
        ok = g[g.data_quality_score >= DQ_GATE]
        if len(ok) < MIN_N:
            continue
        best = ok.loc[ok.confidence_adjusted_score.idxmax()]
        worst = ok.loc[ok.composite_score.idxmin()]
        lt, st = _tier_long(best), _tier_short(worst)
        entry = (ind, len(ok), lt, st, best, worst)
        if lt == "STRONG" and st == "STRONG":
            pairs.append(entry)
        elif lt == "STRONG":
            one_long.append(entry)
        elif st == "STRONG":
            one_short.append(entry)

    key = lambda e: -e[4].confidence_adjusted_score if e[2] == "STRONG" \
        else e[5].composite_score
    pairs.sort(key=lambda e: -e[4].confidence_adjusted_score)
    one_long.sort(key=lambda e: -e[4].confidence_adjusted_score)
    one_short.sort(key=lambda e: e[5].composite_score)

    L = [f"# Long/Short candidate report — {asof}\n",
         f"_Source: `{path.name}` — {len(df)} tickers; DQ gate {DQ_GATE}; "
         f"industries with n>={MIN_N}_\n",
         f"\n## IDEAL pairs (STRONG long vs STRONG short, same industry): "
         f"{len(pairs)}\n"]
    for ind, n, _, _, b, w in pairs:
        L += [f"\n### {ind} (n={n})\n", HDR, "\n",
              "**LONG**  \n", _row(b), "\n", "**SHORT**  \n", _row(w), "\n",
              f"- long: {b.why_good}\n- short: {w.why_bad}\n"]
    L += ["\n## STRONG longs, FAIR counterparty (report anyway)\n"]
    for ind, n, _, st, b, w in one_long:
        L += [f"\n### {ind} (n={n})\n", HDR, "\n",
              "**LONG**  \n", _row(b), "\n",
              f"**SHORT ({st})**  \n", _row(w), "\n"]
    L += ["\n## STRONG shorts, FAIR counterparty (report anyway)\n"]
    for ind, n, lt, _, b, w in one_short:
        L += [f"\n### {ind} (n={n})\n", HDR, "\n",
              "**SHORT**  \n", _row(w), "\n",
              f"**LONG ({lt})**  \n", _row(b), "\n"]

    rel = df[df.data_quality_score >= DQ_GATE]
    L += ["\n## Universe standouts (any industry)\n\n",
          "**Top 5 adjusted:** "
          + ", ".join(f"{r.ticker} {r.confidence_adjusted_score:.0f}"
                      for r in rel.nlargest(5, "confidence_adjusted_score").itertuples())
          + "\n\n**Bottom 5 composite:** "
          + ", ".join(f"{r.ticker} {r.composite_score:.0f}"
                      for r in rel.nsmallest(5, "composite_score").itertuples())
          + "\n\n_Method: leader/laggard by confidence_adjusted_score / "
            "composite_score inside each industry after the DQ gate. "
            "val = valuation_score (telemetry only). Flags: NEGATIVE_FCF / "
            "DILUTION / HIGH_LEVERAGE / COLLAPSING_REVENUE._\n"]

    text = "".join(L)
    print(text)
    if not args.no_file:
        out = OUT_DIR / f"longshort_report_{asof}.md"
        out.write_text(text, encoding="utf-8")
        print(f"\nwritten: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
