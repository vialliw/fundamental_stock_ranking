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

_DAY = np.timedelta64(1, "D")
_Q = (80, 110)        # discrete-quarter duration bounds (days)
_YTD6 = (160, 200)
_YTD9 = (250, 290)
_FY = (330, 400)


def load_facts(concept_map: dict[str, list[str]], tickers: list[str],
               knowledge_lag_days: int = 0) -> pd.DataFrame:
    """Pull normalized_facts rows for the fact_map concepts + tickers.

    fact_map: our-metric-name -> [concept, ...] (config order = precedence).
    P4.1 R4.2: knowledge_lag_days shifts `filed` later at ingestion — the
    +1 trading-day acceptance-time sensitivity substitute (R0.5); every
    downstream known_date inherits the shift consistently.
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
    if knowledge_lag_days:
        # +1 calendar day approximates +1 trading day conservatively for most
        # filings (Fri filings land Sat->Sun; the Friday-close decision point
        # is what matters) — use 3 calendar days for Friday filings
        wd = df["filed"].dt.dayofweek
        shift = pd.Series(knowledge_lag_days, index=df.index)
        shift = shift + (wd == 4).astype(int) * 2   # Friday +1 trading day = +3 cal
        df["filed"] = df["filed"] + pd.to_timedelta(shift, unit="D")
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
    P4.1 R4.3: mixed_vintage flag — YTD-derived quarters whose components come
    from different filing vintages (component filed dates differ).
    """
    f = facts[(facts["metric"] == metric) & facts["start_date"].notna()
              & facts["end_date"].notna()].copy()
    f["bucket"] = f["dur"].map(_bucket)
    f = f[f["bucket"].notna()]
    if f.empty:
        return pd.DataFrame(columns=["ticker", "quarter_end", "value", "known_date"])

    w = _period_winners(f)
    # per-period-end last-filed date (for the vintage comparison); keyed on
    # (ticker, end_date) only — all duration buckets sharing an end date are
    # the same fiscal-period evidence for vintage purposes; dedup via max
    lastfiled = (f.groupby(["ticker", "end_date"], as_index=False)
                 .agg(last_filed=("filed", "max")))
    q = w[w["bucket"] == "q"].rename(columns={"end_date": "quarter_end"})
    y6 = w[w["bucket"] == "ytd6"].set_index(["ticker", "start_date"])
    y9 = w[w["bucket"] == "ytd9"].set_index(["ticker", "start_date"])
    fy = w[w["bucket"] == "fy"].set_index(["ticker", "start_date"])

    rows = [q[["ticker", "quarter_end", "value", "known_date"]].assign(src=0, mixed_vintage=False)]

    # filed-date of the winning fact per period end, for vintage mixing detection
    def _last_filed(frame, end_col):
        lf = lastfiled.set_index(["ticker", "end_date"])["last_filed"]
        return frame.index.get_level_values("ticker"), frame[end_col]

    for ytd_a, ytd_b in ((y6, y9), (y9, fy)):
        j = ytd_b.join(ytd_a, lsuffix="_b", rsuffix="_a", how="inner")
        if j.empty:
            continue
        lf = lastfiled.set_index(["ticker", "end_date"])["last_filed"]
        key_b = list(zip(j.index.get_level_values("ticker"), j["end_date_b"]))
        key_a = list(zip(j.index.get_level_values("ticker"), j["end_date_a"]))
        filed_b = pd.Series(key_b).map(lf).to_numpy()
        filed_a = pd.Series(key_a).map(lf).to_numpy()
        rows.append(pd.DataFrame({
            "ticker": j.index.get_level_values("ticker"),
            "quarter_end": j["end_date_b"],
            "value": j["value_b"] - j["value_a"],
            "known_date": np.maximum(j["known_date_b"], j["known_date_a"]),
            "src": 1,
            "mixed_vintage": filed_b != filed_a,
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
        lf = lastfiled.set_index(["ticker", "end_date"])["last_filed"]
        filed_y6 = pd.Series(list(zip(j["ticker"], j["end_date"]))).map(lf).to_numpy()
        filed_q1 = pd.Series(list(zip(j["ticker"], j["quarter_end"]))).map(lf).to_numpy()
        rows.append(pd.DataFrame({
            "ticker": j["ticker"],
            "quarter_end": j["end_date"],
            "value": j["value"] - j["value_q1"],
            "known_date": np.maximum(j["known_date"], j["known_date_q1"]),
            "src": 1,
            "mixed_vintage": filed_y6 != filed_q1,
        }))

    out = pd.concat(rows, ignore_index=True)
    # dedup per (ticker, quarter_end): direct (src=0) preferred; latest known wins
    out = out.sort_values(["known_date", "src"], ascending=[True, False])
    return (out.groupby(["ticker", "quarter_end"], as_index=False)
            .last().drop(columns=["src"]))


def _quarters_from_winners(winners: dict) -> dict:
    """discrete quarter-end -> value, from a per-period winner map
    {(start, end, bucket): value}. Direct preferred; YTD differencing fills
    gaps. Pure-python — input is one ticker-metric at one scan date."""
    qs = {ed: v for (sd, ed, b), v in winners.items() if b == "q"}
    y6 = {(sd, ed): v for (sd, ed, b), v in winners.items() if b == "ytd6"}
    y9 = {(sd, ed): v for (sd, ed, b), v in winners.items() if b == "ytd9"}
    fy = {(sd, ed): v for (sd, ed, b), v in winners.items() if b == "fy"}
    out = dict(qs)
    for (sd, ed), v9 in y9.items():
        v6 = next((v for (s2, e2), v in y6.items() if s2 == sd), None)
        if v6 is not None and ed not in out:
            out[ed] = v9 - v6
    for (sd, ed), vf in fy.items():
        v9 = next((v for (s2, e2), v in y9.items() if s2 == sd), None)
        if v9 is not None and ed not in out:
            out[ed] = vf - v9
    for (sd, ed), v6 in y6.items():
        cand = sorted(e for (s2, e, b), v in winners.items() if b == "q" and s2 == sd)
        if cand:
            q1e = cand[0]
            if 60 <= (ed - q1e) / _DAY <= 120 and ed not in out:
                out[ed] = v6 - winners[(sd, q1e, "q")]
    return out


def ttm_events(facts: pd.DataFrame, metric: str) -> pd.DataFrame:
    """(ticker, effective_date, value) — TTM = sum of last 4 adjacent discrete
    quarters, VINTAGE-AWARE (P4.1 R4.1 oracle-halt fix).

    The pre-fix implementation collapsed each fiscal period to its final
    restated value before computing TTM — the original values ceased to exist
    in the regime, so at dates between original filing and restatement the
    engine produced either NaN or the future (restated) value: both a coverage
    hole and a lookahead inversion. Correct contract: at date D the winning
    value per period = latest-filed among facts filed <= D, so superseded
    values must remain live until their restatement date.

    Construction: scan each ticker's filing dates in order with an
    incrementally-updated per-period winner map (latest-filed-wins is just
    overwrite in filed order); at each scan date recompute discrete quarters
    and the latest adjacent-4 TTM window; emit an event when the value
    changes. Correct-by-construction: the last event <= D is exactly the TTM
    computable from facts filed <= D (the oracle's independent derivation).
    """
    f = facts[(facts["metric"] == metric) & facts["start_date"].notna()
              & facts["end_date"].notna()].copy()
    if f.empty:
        return pd.DataFrame(columns=["ticker", "effective_date", "value"])
    f["bucket"] = f["dur"].map(_bucket)
    f = f[f["bucket"].notna()]
    # exact-duplicate rows are common in the store (same fact ingested via
    # multiple filings contexts) — drop before scanning
    f = f.drop_duplicates(["ticker", "start_date", "end_date", "filed", "value"])
    rows = []
    for ticker, g in f.groupby("ticker"):
        g = g.sort_values("filed")
        # single pass over numpy columns — pandas per-scan slicing dominates
        # the cost otherwise (~10ms/scan -> ~0.1ms/scan)
        sd_a = g["start_date"].values
        ed_a = g["end_date"].values
        fl_a = g["filed"].values
        va_a = g["value"].values
        bk_a = g["bucket"].values
        winners: dict = {}
        prev_ttm = object()
        i = 0
        n = len(g)
        while i < n:
            D = fl_a[i]
            while i < n and fl_a[i] == D:
                winners[(sd_a[i], ed_a[i], bk_a[i])] = va_a[i]
                i += 1
            qs = _quarters_from_winners(winners)
            if len(qs) < 4:
                continue
            ends = sorted(qs)
            ttm = np.nan
            for k in range(len(ends) - 1, 2, -1):
                window = ends[k - 3:k + 1]
                gaps = [(window[j + 1] - window[j]) / _DAY for j in range(3)]
                if all(60 <= gp <= 130 for gp in gaps):
                    ttm = sum(qs[e] for e in window)
                    break
            if np.isfinite(ttm) and ttm != prev_ttm:
                rows.append({"ticker": ticker, "effective_date": D, "value": ttm})
                prev_ttm = ttm
    if not rows:
        return pd.DataFrame(columns=["ticker", "effective_date", "value"])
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
    instants = ["equity", "total_assets", "total_debt", "diluted_shares",
                "shares_outstanding"]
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
    wide = wide.sort_values(["ticker", "effective_date"])
    # forward-fill metric columns within each ticker: the pivot row at a given
    # effective_date only carries the metric(s) whose event falls exactly on
    # that date — without ffill the state of every slower-moving metric reads
    # as NaN whenever any other metric updates more recently (oracle-caught
    # defect: e.g. LH total_debt NaN after 2020 despite a valid last event)
    metric_cols = [c for c in wide.columns if c not in ("ticker", "effective_date")]
    wide[metric_cols] = wide.groupby("ticker")[metric_cols].ffill()
    return wide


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
