"""P4.0 R3 — point-in-time fundamentals regime engine.

Builds per-(ticker, metric) effective-dated value timelines from
`normalized_facts` under the spec's fact-selection contract (v5-C17, v6-C18,
v6-C26): latest-filed wins per fiscal period; YTD cumulative facts differenced
to discrete quarters (Q_i = YTD_i - YTD_{i-1}; Q4 = FY - YTD_9M); amendments
matched by (ticker, fy, period bounds) so the latest filing supersedes; NULL
never carried across a gap.
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

DB_PATH = "data/fundamentals.duckdb"

_Q = (80, 110)        # discrete-quarter duration bounds (days)
_YTD6 = (160, 200)
_YTD9 = (250, 290)
_FY = (330, 400)


def load_facts(concept_map: dict[str, list[str]], tickers: list[str]) -> pd.DataFrame:
    """Pull normalized_facts rows for the fact_map concepts + tickers.

    fact_map: our-metric-name -> [concept, ...] (config order = precedence).
    """
    concepts = sorted({c for cs in concept_map.values() for c in cs})
    metric_of = {c: m for m, cs in concept_map.items() for c in cs}
    con = duckdb.connect(DB_PATH, read_only=True)
    df = con.execute(
        """SELECT ticker, metric_name AS concept, value, start_date, end_date,
                  instant_date, fy, fp, filed, unit
           FROM normalized_facts
           WHERE metric_name IN (SELECT * FROM unnest(?))
             AND ticker IN (SELECT * FROM unnest(?))""",
        [concepts, tickers],
    ).df()
    con.close()
    df["metric"] = df["concept"].map(metric_of)
    for c in ["start_date", "end_date", "instant_date", "filed"]:
        df[c] = pd.to_datetime(df[c], errors="coerce")
    df["dur"] = (df["end_date"] - df["start_date"]).dt.days
    df = df.dropna(subset=["value"])
    return df


def _bucket(dur: float) -> str | None:
    if _Q[0] <= dur <= _Q[1]:
        return "q"
    if _YTD6[0] <= dur <= _YTD6[1]:
        return "ytd6"
    if _YTD9[0] <= dur <= _YTD9[1]:
        return "ytd9"
    if _FY[0] <= dur <= _FY[1]:
        return "fy"
    return None


def _period_winners(f: pd.DataFrame) -> pd.DataFrame:
    """Per (ticker, start_date, end_date): winning value = latest-filed;
    known_date = earliest `filed` among facts carrying that winning value
    (comparative re-disclosures in later filings must NOT reset knowledge)."""
    s = f.sort_values("filed")
    key = ["ticker", "start_date", "end_date"]
    win = s.groupby(key, as_index=False).last()
    first = (s.merge(win[key + ["value"]], on=key + ["value"])
             .groupby(key, as_index=False)
             .agg(known_date=("filed", "min")))
    return win[key + ["value", "bucket"]].merge(first, on=key)


def discrete_quarters(facts: pd.DataFrame, metric: str) -> pd.DataFrame:
    """(ticker, quarter_end, value, known_date) from a metric's facts.

    Prefers direct ~90d discrete facts; derives Q2/Q3/Q4 by YTD differencing
    within the same fiscal year (grouped by shared start_date) when absent.
    """
    f = facts[(facts["metric"] == metric) & facts["start_date"].notna()
              & facts["end_date"].notna()].copy()
    f["bucket"] = f["dur"].map(_bucket)
    f = f[f["bucket"].notna()]
    if f.empty:
        return pd.DataFrame(columns=["ticker", "quarter_end", "value", "known_date"])

    w = _period_winners(f)
    q = w[w["bucket"] == "q"].rename(columns={"end_date": "quarter_end"})
    y6 = w[w["bucket"] == "ytd6"].set_index(["ticker", "start_date"])
    y9 = w[w["bucket"] == "ytd9"].set_index(["ticker", "start_date"])
    fy = w[w["bucket"] == "fy"].set_index(["ticker", "start_date"])

    rows = [q[["ticker", "quarter_end", "value", "known_date"]].assign(src=0)]

    for ytd_a, ytd_b in ((y6, y9), (y9, fy)):
        j = ytd_b.join(ytd_a, lsuffix="_b", rsuffix="_a", how="inner")
        if j.empty:
            continue
        rows.append(pd.DataFrame({
            "ticker": j.index.get_level_values("ticker"),
            "quarter_end": j["end_date_b"],
            "value": j["value_b"] - j["value_a"],
            "known_date": np.maximum(j["known_date_b"], j["known_date_a"]),
            "src": 1,
        }))

    # Q2 = YTD6 - Q1 (Q1 = the earliest quarter_end within the same fiscal-year start)
    q1 = (q.groupby(["ticker", "start_date"])["quarter_end"].min().rename("q1_end"))
    j = y6.join(q1).reset_index()
    j = j.merge(q[["ticker", "quarter_end", "value", "known_date"]],
                left_on=["ticker", "q1_end"], right_on=["ticker", "quarter_end"],
                suffixes=("", "_q1"))
    if not j.empty:
        same_fy = (j["end_date"] - j["quarter_end"]).dt.days.between(60, 120)
        j = j[same_fy]
        rows.append(pd.DataFrame({
            "ticker": j["ticker"],
            "quarter_end": j["end_date"],
            "value": j["value"] - j["value_q1"],
            "known_date": np.maximum(j["known_date"], j["known_date_q1"]),
            "src": 1,
        }))

    out = pd.concat(rows, ignore_index=True)
    # dedup per (ticker, quarter_end): direct (src=0) preferred; latest known wins
    out = out.sort_values(["known_date", "src"], ascending=[True, False])
    return (out.groupby(["ticker", "quarter_end"], as_index=False)
            .last().drop(columns=["src"]))


def ttm_events(facts: pd.DataFrame, metric: str) -> pd.DataFrame:
    """(ticker, effective_date, value) — TTM = sum of last 4 discrete quarters,
    each known by its own filing date (known_at = max of the 4)."""
    dq = discrete_quarters(facts, metric)
    if dq.empty:
        return pd.DataFrame(columns=["ticker", "effective_date", "value"])
    rows = []
    for ticker, g in dq.groupby("ticker"):
        g = g.sort_values("quarter_end")
        qe = g["quarter_end"].values.astype("datetime64[D]")
        vals = g["value"].values
        kd = g["known_date"].values
        for i in range(3, len(g)):
            gaps = (qe[i - 3:i + 1][1:] - qe[i - 3:i + 1][:-1]).astype(int)
            if not np.all((gaps >= 60) & (gaps <= 130)):
                continue
            rows.append({"ticker": ticker,
                         "effective_date": kd[i - 3:i + 1].max(),
                         "value": np.sum(vals[i - 3:i + 1])})
    ev = pd.DataFrame(rows)
    return ev.drop_duplicates(["ticker", "effective_date"], keep="last")


def instant_events(facts: pd.DataFrame, metric: str) -> pd.DataFrame:
    """(ticker, effective_date, value) — balance-sheet state = value at the
    latest end/instant date among facts filed <= effective_date."""
    f = facts[facts["metric"] == metric].copy()
    f["asof_date"] = f["instant_date"].fillna(f["end_date"])
    f = f.dropna(subset=["asof_date"]).sort_values(["ticker", "filed"])
    # keep rows whose asof_date advances the running max per ticker (filed order)
    prev_max = f.groupby("ticker")["asof_date"].transform(lambda s: s.cummax().shift())
    f = f[prev_max.isna() | (f["asof_date"] >= prev_max)]
    ev = f[["ticker", "filed", "value"]].rename(columns={"filed": "effective_date"})
    return ev.drop_duplicates(["ticker", "effective_date"], keep="last")


def regime_frame(facts: pd.DataFrame) -> pd.DataFrame:
    """Wide (ticker, effective_date) -> metric values regime timeline.

    Each row = the metric state that becomes knowable at effective_date.
    """
    flows = ["net_income", "gross_profit", "ocf", "capex", "revenue"]
    instants = ["equity", "total_assets", "total_debt", "diluted_shares"]
    events = []
    for m in flows:
        ev = ttm_events(facts, m)
        ev["metric"] = f"{m}_ttm"
        events.append(ev)
    for m in instants:
        ev = instant_events(facts, m)
        ev["metric"] = m
        events.append(ev)
    all_ev = pd.concat(events, ignore_index=True)
    wide = all_ev.pivot_table(index=["ticker", "effective_date"],
                              columns="metric", values="value",
                              aggfunc="last").reset_index()
    return wide.sort_values(["ticker", "effective_date"])


def metrics_asof(regime: pd.DataFrame, dates: pd.DatetimeIndex) -> pd.DataFrame:
    """(date, ticker, <metrics>) — last regime state with effective_date <= date."""
    dates = pd.DatetimeIndex(dates).astype("datetime64[ns]")
    parts = []
    for ticker, g in regime.groupby("ticker"):
        g = g.sort_values("effective_date")
        g = g.assign(effective_date=g["effective_date"].astype("datetime64[ns]"))
        grid = pd.DataFrame({"date": dates})
        m = pd.merge_asof(grid, g.drop(columns=["ticker"]),
                          left_on="date", right_on="effective_date")
        m["ticker"] = ticker
        parts.append(m)
    return pd.concat(parts, ignore_index=True)
