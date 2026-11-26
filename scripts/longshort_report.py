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
    python scripts/longshort_report.py --quiet         # file only, no dump
    python scripts/longshort_report.py --publish       # + git commit reports/ and push
"""

from __future__ import annotations

import argparse
import subprocess
from datetime import date
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "data" / "output"
PUBLISH_DIR = REPO_ROOT / "reports"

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


def _row(r, side: str) -> str:
    fl = r.red_flags if isinstance(r.red_flags, str) and r.red_flags else "-"
    val = f"{r.valuation_score:.0f}" if pd.notna(r.valuation_score) else "n/a"
    return (f"| {side} | {r.ticker} | {int(r['rank'])} | {r.composite_score:.1f} "
            f"| {r.confidence_adjusted_score:.1f} | {int(r.data_quality_score)} "
            f"| {r.investment_status} | {val} | {fl} |")


HDR = ("| side | ticker | rank | comp | adj | DQ | status | val | flags |\n"
       "|---|---|---|---|---|---|---|---|---|")

VAL_LONG_EXP = 20    # below -> long entry is expensive (ran up)
VAL_SHORT_CHEAP = 70  # above -> short screens cheap (value-trap risk)


def _val_note(r, side: str) -> str | None:
    if pd.isna(r.valuation_score):
        return None
    v = r.valuation_score
    if side == "long" and v < VAL_LONG_EXP:
        return (f"- val {v:.0f} — **expensive entry** (likely already ran "
                "up; fundamentals score is price-blind)\n")
    if side == "short" and v > VAL_SHORT_CHEAP:
        return (f"- val {v:.0f} — **screens cheap** (possible value trap; "
                "verify the weakness before shorting)\n")
    return None


GUIDE = (
    "\n### How to read this report\n"
    "- **comp / adj / rank** — fundamentals composite (SEC-filings driven, "
    "quarterly cadence). A price move does NOT change these — a candidate "
    "that rockets stays STRONG; check `val` before entry.\n"
    f"- **val** — valuation_score 0–100, higher = cheaper. Telemetry only "
    "(not in composite; pre-OD4 gate) — the price-sensitive escape valve.\n"
    f"  - LONG val <{VAL_LONG_EXP} → expensive entry (annotated below)\n"
    f"  - SHORT val >{VAL_SHORT_CHEAP} → possible value trap (annotated)\n"
    "- **flags** — NEGATIVE_FCF / DILUTION / HIGH_LEVERAGE / "
    "COLLAPSING_REVENUE\n"
    "- **Tiers** — STRONG long = GOOD + DQ≥70 + adj≥60; STRONG short = "
    "HIGH_RISK or flagged WEAK + comp≤40; one-sided signals reported "
    "deliberately per the asymmetric rule.\n"
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", type=str, default=None)
    ap.add_argument("--no-file", action="store_true")
    ap.add_argument("--quiet", action="store_true",
                    help="write the file only; do not dump the report")
    ap.add_argument("--publish", action="store_true",
                    help="also copy to reports/, git commit + push")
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
         GUIDE,
         f"\n## IDEAL pairs (STRONG long vs STRONG short, same industry): "
         f"{len(pairs)}\n"]
    for ind, n, _, _, b, w in pairs:
        L += [f"\n### {ind} (n={n})\n", HDR, "\n",
              _row(b, "LONG"), "\n", _row(w, "SHORT"), "\n",
              _val_note(b, "long") or "", _val_note(w, "short") or "",
              f"- long: {b.why_good}\n- short: {w.why_bad}\n"]
    L += ["\n## STRONG longs, FAIR counterparty (report anyway)\n"]
    for ind, n, _, st, b, w in one_long:
        L += [f"\n### {ind} (n={n})\n", HDR, "\n",
              _row(b, "LONG"), "\n", _row(w, f"SHORT ({st})"), "\n",
              _val_note(b, "long") or "", _val_note(w, "short") or ""]
    L += ["\n## STRONG shorts, FAIR counterparty (report anyway)\n"]
    for ind, n, lt, _, b, w in one_short:
        L += [f"\n### {ind} (n={n})\n", HDR, "\n",
              _row(w, "SHORT"), "\n", _row(b, f"LONG ({lt})"), "\n",
              _val_note(w, "short") or "", _val_note(b, "long") or ""]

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
    if not args.quiet:
        print(text)
    if not args.no_file:
        out = OUT_DIR / f"longshort_report_{asof}.md"
        out.write_text(text, encoding="utf-8")
        print(f"written: {out}")
    if args.publish:
        try:
            PUBLISH_DIR.mkdir(exist_ok=True)
            pub = PUBLISH_DIR / f"longshort_report_{asof}.md"
            pub.write_text(text, encoding="utf-8")
            _git("add", str(pub.relative_to(REPO_ROOT)))
            if _git("status", "--porcelain", "reports/").strip():
                _git("commit", "-m",
                     f"report: long/short candidates {asof} [auto]")
                _git("push")
                print(f"published: {pub}")
            else:
                print(f"published: {pub} unchanged (already committed)")
        except Exception as exc:  # noqa: BLE001
            print(f"publish failed (report still written locally): {exc}")
    return 0


def _git(*args: str) -> str:
    r = subprocess.run(["git", *args], cwd=REPO_ROOT,
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


if __name__ == "__main__":
    raise SystemExit(main())
