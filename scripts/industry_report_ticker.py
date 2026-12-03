"""Cohort report for the group containing a given ticker.

Resolves the ticker's peer_group (falling back to industry) from the latest
ranking snapshot, then emits a markdown report on that group — cohort
overview, member detail, ticker spotlight, strategy context — plus
intermediate parquets. The report is about the ticker's own group, not the
broad sector; sector is context only.

Usage:
    python scripts/sector_report_ticker.py --ticker MSM [--date 2026-12-03]

Outputs:
    docs/reports/sector_analysis_<sector>_<date>.md
    data/output/sector_report_<sector>_<date>/  (intermediates + manifest)

Exit codes: 0 ok, 2 ticker not in universe, 3 no ranking snapshot found.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sector_report_v03 import (PROJECT, load_ranking, load_prices,
                               load_fcf_history, compute_returns,
                               daily_returns)


def latest_ranking_path() -> Path | None:
    cands = sorted((PROJECT / "data" / "output").glob("ranking_*.parquet"))
    return cands[-1] if cands else None


def pct(x, d=1):
    return '—' if pd.isna(x) else f'{x*100:.{d}f}%'


def num(x, d=1):
    return '—' if pd.isna(x) else f'{x:.{d}f}'


def slug(s: str) -> str:
    return s.lower().replace(' & ', '_').replace(' ', '_').replace('/', '_')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--date", default=None, help="ranking date; default = latest snapshot")
    ap.add_argument("--db", default=str(PROJECT / "data" / "fundamentals.duckdb"))
    args = ap.parse_args()
    ticker = args.ticker.upper().strip()

    ranking_path = (PROJECT / "data" / "output" / f"ranking_{args.date}.parquet"
                    if args.date else latest_ranking_path())
    if ranking_path is None or not ranking_path.exists():
        print("FAIL: no ranking snapshot found under data/output/", file=sys.stderr)
        return 3
    rk = load_ranking(ranking_path)
    date = args.date or ranking_path.stem.replace("ranking_", "")

    row = rk[rk.ticker == ticker]
    if row.empty:
        # distinguish "never ingested" from "ingested but unranked"
        con = duckdb.connect(args.db, read_only=True)
        try:
            c = con.execute(
                "SELECT company_name, active FROM companies WHERE ticker=?",
                [ticker]).fetchall()
            npx = con.execute(
                "SELECT count(*) FROM market_prices WHERE ticker=?", [ticker]
            ).fetchone()[0]
        finally:
            con.close()
        if not c:
            print(f"NOT_IN_UNIVERSE: {ticker} is not in the universe — no companies "
                  f"row and no price history. It was never ingested; adding it "
                  f"requires a watchlist/ingestion change.")
        else:
            name, active = c[0]
            print(f"NOT_IN_UNIVERSE: {ticker} ({name}) is registered "
                  f"(active={active}, {npx} price rows) but is not in the latest "
                  f"ranking snapshot — filtered out by universe eligibility "
                  f"(liquidity/data-completeness) or inactive.")
        return 2

    row = row.iloc[0]
    sector = row.sector if pd.notna(row.sector) else "Unknown"
    industry = row.industry if pd.notna(row.industry) else sector
    peer_group = row.peer_group if pd.notna(row.peer_group) else industry

    sec = rk[rk.sector == sector].copy()
    pg = rk[rk.peer_group == peer_group].copy()
    if len(pg) < 3:  # degenerate peer group — fall back to industry
        pg = rk[rk.industry == industry].copy()
        peer_group = industry
    tickers = sorted(pg.ticker)

    px, _ = load_prices(Path(args.db), tickers)
    ref = px.price_date.max()
    rets = compute_returns(px, ref).set_index('ticker')
    dr = daily_returns(px, ref)
    fcf = load_fcf_history(Path(args.db), tickers,
                           pd.to_datetime(rk.analysis_date.iloc[0]))

    out_dir = PROJECT / "data" / "output" / f"group_report_{slug(peer_group)}_{date}"
    out_dir.mkdir(parents=True, exist_ok=True)
    sec.to_parquet(out_dir / "sector_rows.parquet")
    pg.to_parquet(out_dir / "peer_rows.parquet")
    rets.to_parquet(out_dir / "returns.parquet")
    dr.to_parquet(out_dir / "daily_returns.parquet")
    fcf.to_parquet(out_dir / "fcf_history.parquet")

    # equal-weight universe benchmark (~1y)
    pxu, _ = load_prices(Path(args.db), sorted(rk.ticker.unique()))
    pxu = pxu.sort_values(['ticker', 'price_date'])
    cut = pxu.price_date.max() - pd.Timedelta(days=365)
    p0 = pxu[pxu.price_date <= cut].groupby('ticker').tail(1).set_index('ticker').px
    last = pxu.groupby('ticker').px.last()
    ew = (last / p0 - 1)
    ew_med = float(ew.median())
    json.dump({'ref': str(pxu.price_date.max().date()), 'n': int(ew.notna().sum()),
               'ew_median': ew_med},
              open(out_dir / 'ew_benchmark.json', 'w'))

    pgi = pg.set_index('ticker')
    L = []
    A = L.append
    A('# Group Analysis — %s (sector: %s)' % (peer_group, sector))
    A('')
    A(f'**As-of:** {date} (prices through {ref.date()})  ·  **Universe:** '
      f'{len(rk)} ranked names  ·  **Sector:** {sector} ({len(sec)} names)  ·  '
      f'**Peer group:** {peer_group} ({len(pg)} names)  ·  **Focus:** {ticker}')
    A('')
    A('> Generated from the PIT ranking snapshot + reconstructed yfinance price '
      'history. Descriptive analytics only — no certified edge claims.')
    A('')

    A(f'## 1. {peer_group} group overview')
    A('')
    A(f'- Median composite score: **{pg.composite_score.median():.1f}** '
      f'(sector {sector} median {sec.composite_score.median():.1f} · '
      f'universe median {rk.composite_score.median():.1f})')
    A(f'- Score dispersion: p25 {pg.composite_score.quantile(.25):.1f} / '
      f'p75 {pg.composite_score.quantile(.75):.1f} '
      f'(range {pg.composite_score.min():.1f}–{pg.composite_score.max():.1f})')
    A(f'- Names in top universe quintile (rank ≤{len(rk)//5}): '
      f'**{(pg["rank"] <= len(rk)//5).sum()}** of {len(pg)}')
    A(f'- Names in bottom quintile (rank >{len(rk)-len(rk)//5}): '
      f'**{(pg["rank"] > len(rk)-len(rk)//5).sum()}**')
    A(f'- Sector context: {sector} has {len(sec)} names across '
      f'{sec.industry.nunique()} industries; {peer_group} is '
      f'{len(pg)} of them ({len(pg)/len(sec):.0%} of sector).')
    A('')
    A('### How this group ranks within its sector')
    A('')
    A('| Industry | n | med score | best name (rank) | weakest name (rank) |')
    A('|---|---:|---:|---|---|')
    for ind, g in sec.groupby('industry'):
        b = g.loc[g.composite_score.idxmax()]
        w = g.loc[g.composite_score.idxmin()]
        mark = ' **←**' if ind == industry else ''
        A(f'| {ind}{mark} | {len(g)} | {g.composite_score.median():.1f} | '
          f'{b.ticker} ({b["rank"]:.0f}) | {w.ticker} ({w["rank"]:.0f}) |')
    A('')

    A(f'## 2. {peer_group} members — ranking detail')
    A('')
    A('| Ticker | Rank | Comp | PG rk | Bucket | Status | Grw | Prof | Cash | '
      'Bal | Stab | DQ |')
    A('|---|---:|---:|---:|---|---|---:|---:|---:|---:|---:|---:|')
    for t in pgi.sort_values('rank').index:
        r = pgi.loc[t]
        mark = ' **←**' if t == ticker else ''
        A(f"| {t}{mark} | {r['rank']:.0f} | {r.composite_score:.1f} | "
          f"{r.peer_group_rank:.0f}/{r.peer_group_count:.0f} | "
          f"{r.fundamental_bucket} | {r.investment_status} | "
          f"{num(r.growth_score,0)} | {num(r.profitability_score,0)} | "
          f"{num(r.cash_generation_score,0)} | {num(r.balance_sheet_score,0)} | "
          f"{num(r.stability_score,0)} | {num(r.data_quality_score,0)} |")
    A('')

    A('## 3. Fundamentals — key metrics')
    A('')
    A('| Ticker | Rev growth | Op margin | Net margin | ROIC | FCF margin | '
      'ND/EBITDA | Cur ratio | Dilution |')
    A('|---|---:|---:|---:|---:|---:|---:|---:|---:|')
    for t in pgi.sort_values('rank').index:
        r = pgi.loc[t]
        A(f"| {t} | {pct(r.revenue_growth)} | {pct(r.operating_margin)} | "
          f"{pct(r.net_margin)} | {pct(r.roic)} | {pct(r.fcf_margin)} | "
          f"{num(r.net_debt_to_ebitda)} | {num(r.current_ratio)} | "
          f"{pct(r.share_dilution)} |")
    A('')
    med = pg[['revenue_growth', 'operating_margin', 'net_margin', 'roic',
              'fcf_margin', 'net_debt_to_ebitda', 'current_ratio',
              'share_dilution']].median()
    A(f"**Group medians:** rev growth {pct(med.revenue_growth)}, op margin "
      f"{pct(med.operating_margin)}, net margin {pct(med.net_margin)}, ROIC "
      f"{pct(med.roic)}, FCF margin {pct(med.fcf_margin)}, ND/EBITDA "
      f"{num(med.net_debt_to_ebitda)}, dilution {pct(med.share_dilution)}")
    A('')
    A('_Note: `share_dilution` is unadjusted share-count growth — splits read '
      'as dilution spikes; check for stock splits before interpreting large '
      'positive values._')
    A('')

    A(f'## 4. Price performance (12-month total return, through {ref.date()}; '
      'benchmark = equal-weight universe median)')
    A('')
    A('| Ticker | 1y return | vs EW universe |')
    A('|---|---:|---:|')
    for t, rr in rets.loc[pgi.index].sort_values('return_1y',
                                                ascending=False).iterrows():
        A(f'| {t} | {pct(rr.return_1y)} | {pct(rr.return_1y - ew_med)} |')
    A(f'| **EW universe median** | {pct(ew_med)} | — |')
    A('')
    ann_vol = dr.std() * np.sqrt(252)
    grp_med = dr.median(axis=1)
    A('| Ticker | Ann. vol | Corr vs group-median |')
    A('|---|---:|---:|')
    for t in pgi.index:
        if t in dr.columns:
            A(f'| {t} | {pct(ann_vol[t])} | {dr[t].corr(grp_med):.2f} |')
    A('')

    if len(fcf):
        A('## 5. FCF margin history (annual, latest-filed ≤ snapshot)')
        A('')
        A('| Ticker | Years | Median FCF margin | Latest | Trend (last−first) |')
        A('|---|---:|---:|---:|---:|')
        for t in pgi.index:
            h = fcf[fcf.ticker == t].sort_values('end_date')
            if len(h) == 0:
                A(f'| {t} | 0 | — | — | — |')
                continue
            A(f'| {t} | {len(h)} | {pct(h.fy_margin.median())} | '
              f'{pct(h.fy_margin.iloc[-1])} | '
              f'{pct(h.fy_margin.iloc[-1] - h.fy_margin.iloc[0])} |')
        A('')

    m = pgi.loc[ticker]
    A(f'## 6. {ticker} spotlight')
    A('')
    A(f"- **Rank:** {m['rank']:.0f}/{len(rk)} overall · "
      f"{m.peer_group_rank:.0f}/{m.peer_group_count:.0f} peer group · "
      f"{m.sector_rank:.0f}/{m.sector_count:.0f} sector · bucket "
      f"{m.fundamental_bucket} · status {m.investment_status}")
    A(f"- **Score card:** composite {m.composite_score:.1f} | growth "
      f"{num(m.growth_score,0)} | profitability {num(m.profitability_score,0)} "
      f"| cash-gen {num(m.cash_generation_score,0)} | balance "
      f"{num(m.balance_sheet_score,0)} | stability {num(m.stability_score,0)}")
    A(f"- **Fundamentals:** rev growth {pct(m.revenue_growth)} · op margin "
      f"{pct(m.operating_margin)} · ROIC {pct(m.roic)} · FCF margin "
      f"{pct(m.fcf_margin)} · ND/EBITDA {num(m.net_debt_to_ebitda)}")
    if ticker in rets.index and pd.notna(rets.loc[ticker, 'return_1y']):
        r1 = rets.loc[ticker, 'return_1y']
        A(f"- **1y price:** {pct(r1)} ({pct(r1 - ew_med)} vs EW universe median)")
    wf = m.get('why_good'); wb = m.get('why_bad')
    A(f"- **Why good:** {wf if isinstance(wf,str) and wf else '—'}")
    A(f"- **Why bad:** {wb if isinstance(wb,str) and wb else '—'}")
    rf = m.get('red_flags'); pf = m.get('positive_flags')
    A(f"- **Flags:** red={rf if isinstance(rf,str) and rf else 'none'} · "
      f"positive={pf if isinstance(pf,str) and pf else 'none'}")
    A('')

    A('## 7. Strategy context (P4.x certified findings)')
    A('')
    n_top = len(rk) // 10
    n_bot = len(rk) - len(rk) // 10
    top_names = pgi[pgi['rank'] <= n_top]
    bot_names = pgi[pgi['rank'] > n_bot]
    best = pgi['rank'].min(); worst = pgi['rank'].max()
    A(f'- Top-decile membership: {len(top_names)} names '
      f'(best = {pgi["rank"].idxmin()} at rank {best:.0f}); bottom-decile: '
      f'{len(bot_names)} names (worst = {pgi["rank"].idxmax()} at {worst:.0f}). '
      'Mid-book names carry only small residual weights in the certified '
      'weekly book.')
    A(f'- {ticker} rank {m["rank"]:.0f}: '
      + ('top-decile — concentrated-long candidate.' if m["rank"] <= n_top else
         'bottom-decile — concentrated-short candidate.' if m["rank"] > n_bot else
         'mid-book — not a concentrated-book candidate in either direction.'))
    A('')

    A('## Caveats')
    A('')
    A('- Composite scores are the fundamental-quality ranking (P2.0 snapshot), '
      'not the statarb prediction score; the two orderings differ.')
    A('- All metrics are point-in-time as filed; sector medians are '
      'equal-weight.')
    A('- Descriptive only — per certified P4.x results, no configuration has '
      'demonstrated statistically-certified positive economics; treat rank '
      'positions as information, not signals.')

    report_path = (PROJECT / "docs" / "reports"
                   / f"group_analysis_{slug(peer_group)}_{date}.md")
    report_path.parent.mkdir(exist_ok=True)
    report_path.write_text('\n'.join(L) + '\n', encoding='utf-8')

    json.dump({'ticker': ticker, 'sector': sector, 'industry': industry,
               'peer_group': peer_group, 'date': date, 'ref_price_date':
               str(ref.date()), 'n_sector': len(sec), 'n_peers': len(pg),
               'report': str(report_path)},
              open(out_dir / 'manifest.json', 'w'), indent=1)
    print(f"OK: {ticker} → {sector} / {peer_group} ({len(pg)} peers) — "
          f"{report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
