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


def _entry_value(x):
    return x["value"] if isinstance(x, dict) else x


def _entry_filed(x):
    return x.get("filed") if isinstance(x, dict) else None


def _quarter_details_from_winners(winners: dict) -> dict:
    """Quarter-end -> value plus provenance, from the vintage-aware winner map.

    winners maps (start, end, bucket) to either a bare value (legacy callers)
    or {"value", "filed"}.  Derived quarters record the filing vintages of the
    exact winning component facts used in the subtraction; mixed_vintage means
    those component vintages differ.
    """
    direct = {ed: {"value": _entry_value(v), "filed": _entry_filed(v)}
              for (sd, ed, b), v in winners.items() if b == "q"}
    y6 = {(sd, ed): v for (sd, ed, b), v in winners.items() if b == "ytd6"}
    y9 = {(sd, ed): v for (sd, ed, b), v in winners.items() if b == "ytd9"}
    fy = {(sd, ed): v for (sd, ed, b), v in winners.items() if b == "fy"}

    out = {}
    for ed, rec in direct.items():
        out[ed] = {"value": rec["value"], "provenance": "direct",
                   "mixed_vintage": False, "component_filing_vintages": (rec["filed"],)}

    def add_derived(end, upper, lower):
        if end in out:
            return
        fu, fl = _entry_filed(upper), _entry_filed(lower)
        out[end] = {"value": _entry_value(upper) - _entry_value(lower),
                    "provenance": "derived",
                    "mixed_vintage": bool(fu is not None and fl is not None and fu != fl),
                    "component_filing_vintages": (fu, fl)}

    for (sd, ed), v9 in y9.items():
        v6 = next((v for (s2, e2), v in y6.items() if s2 == sd), None)
        if v6 is not None:
            add_derived(ed, v9, v6)
    for (sd, ed), vf in fy.items():
        v9 = next((v for (s2, e2), v in y9.items() if s2 == sd), None)
        if v9 is not None:
            add_derived(ed, vf, v9)
    for (sd, ed), v6 in y6.items():
        cand = sorted(e for (s2, e, b) in winners if b == "q" and s2 == sd)
        if cand:
            q1e = cand[0]
            if 60 <= (ed - q1e) / _DAY <= 120:
                add_derived(ed, v6, winners[(sd, q1e, "q")])
    return out


def _quarters_from_winners(winners: dict) -> dict:
    """Legacy value-only view of `_quarter_details_from_winners`."""
    return {e: r["value"] for e, r in _quarter_details_from_winners(winners).items()}


def _append_staleness_invalidations(rows: list[dict], staleness_days: int) -> list[dict]:
    """Insert explicit NaN events at each active TTM window's staleness boundary.

    A boundary is suppressed only when an event carrying a newer window end is
    knowable no later than that boundary.  Restatements of the same window do
    not extend staleness — the window end is the object whose age matters.
    """
    by_ticker: dict[str, list[dict]] = {}
    for r in rows:
        by_ticker.setdefault(str(r["ticker"]), []).append(r)
    out = []
    for ticker, evs in by_ticker.items():
        evs = sorted(evs, key=lambda r: (pd.Timestamp(r["effective_date"]), str(r.get("window_end"))))
        active_end = None
        for r in evs:
            D = pd.Timestamp(r["effective_date"])
            if active_end is not None:
                boundary = pd.Timestamp(active_end) + pd.Timedelta(days=staleness_days + 1)
                if boundary < D:
                    out.append({"ticker": ticker, "effective_date": boundary,
                                "value": np.nan, "window_end": active_end,
                                "staleness_invalidation": True,
                                "n_direct": 0, "n_derived": 0,
                                "component_provenance": (), "mixed_vintage": False})
                    active_end = None
            out.append(r)
            if np.isfinite(r.get("value", np.nan)):
                active_end = pd.Timestamp(r["window_end"])
        if active_end is not None:
            boundary = pd.Timestamp(active_end) + pd.Timedelta(days=staleness_days + 1)
            out.append({"ticker": ticker, "effective_date": boundary,
                        "value": np.nan, "window_end": active_end,
                        "staleness_invalidation": True,
                        "n_direct": 0, "n_derived": 0,
                        "component_provenance": (), "mixed_vintage": False})
    return sorted(out, key=lambda r: (str(r["ticker"]), pd.Timestamp(r["effective_date"])))


def ttm_events(facts: pd.DataFrame, metric: str,
               staleness_days: int) -> pd.DataFrame:
    """(ticker, effective_date, value, provenance...) — vintage-aware TTM events.

    At each filing instant the winning value per fiscal period is the latest
    filed fact, so superseded values remain live until their restatement date.
    TTM is the sum of the most recent adjacent four-quarter window.  AM3/AM8:
    the value becomes NULL once that window end is more than `staleness_days`
    before the valuation date; explicit NaN events are emitted at the boundary
    so NULL is a state rather than missing data that ffill can skip over.  A
    window whose end is already beyond that age on the emission date contributes
    no finite event at all.  AM6: every finite event carries per-window
    direct/derived counts, component filing provenance, and a mixed-vintage flag.
    """
    cols = ["ticker", "effective_date", "value", "window_end",
            "n_direct", "n_derived", "component_provenance", "mixed_vintage",
            "staleness_invalidation"]
    f = facts[(facts["metric"] == metric) & facts["start_date"].notna()
              & facts["end_date"].notna()].copy()
    if f.empty:
        return pd.DataFrame(columns=cols)
    f["bucket"] = f["dur"].map(_bucket)
    f = f[f["bucket"].notna()]
    f = f.drop_duplicates(["ticker", "start_date", "end_date", "filed", "value"])
    rows = []
    for ticker, g in f.groupby("ticker"):
        g = g.sort_values("filed")
        sd_a = g["start_date"].values
        ed_a = g["end_date"].values
        fl_a = g["filed"].values
        va_a = g["value"].values
        bk_a = g["bucket"].values
        winners: dict = {}
        prev_state = object()
        i = 0
        n = len(g)
        while i < n:
            D = fl_a[i]
            while i < n and fl_a[i] == D:
                winners[(sd_a[i], ed_a[i], bk_a[i])] = {
                    "value": va_a[i], "filed": pd.Timestamp(fl_a[i])}
                i += 1
            qs = _quarter_details_from_winners(winners)
            if len(qs) < 4:
                continue
            ends = sorted(qs)
            best_window = None
            for k in range(len(ends) - 1, 2, -1):
                window = ends[k - 3:k + 1]
                gaps = [(window[j + 1] - window[j]) / _DAY for j in range(3)]
                if all(60 <= gp <= 130 for gp in gaps):
                    best_window = window
                    break
            if best_window is None:
                continue
            comps = [qs[e] for e in best_window]
            ttm = sum(c["value"] for c in comps)
            provenance = tuple(c["provenance"] for c in comps)
            n_direct = sum(p == "direct" for p in provenance)
            mixed = any(bool(c["mixed_vintage"]) for c in comps)
            state = (ttm, best_window[-1], provenance, mixed)
            emission_age_days = (pd.Timestamp(D) - pd.Timestamp(best_window[-1])).days
            if (np.isfinite(ttm) and emission_age_days <= int(staleness_days)
                    and state != prev_state):
                rows.append({"ticker": ticker, "effective_date": pd.Timestamp(D),
                             "value": ttm, "window_end": pd.Timestamp(best_window[-1]),
                             "n_direct": int(n_direct),
                             "n_derived": int(4 - n_direct),
                             "component_provenance": provenance,
                             "mixed_vintage": bool(mixed),
                             "staleness_invalidation": False})
                prev_state = state
    rows = _append_staleness_invalidations(rows, int(staleness_days))
    if not rows:
        return pd.DataFrame(columns=cols)
    ev = pd.DataFrame(rows)
    return ev.drop_duplicates(["ticker", "effective_date", "value"], keep="last")


def instant_events(facts: pd.DataFrame, metric: str) -> pd.DataFrame:
    """(ticker, effective_date, value) — balance-sheet state = value at the
    latest end/instant date among facts filed <= effective_date."""
    f = facts[facts["metric"] == metric].copy()
    if f.empty:
        return pd.DataFrame(columns=["ticker", "effective_date", "value"])
    f["asof_date"] = pd.to_datetime(f["instant_date"].fillna(f["end_date"]))
    f = f.dropna(subset=["asof_date"]).sort_values(["ticker", "filed"])
    if f.empty:
        return pd.DataFrame(columns=["ticker", "effective_date", "value"])
    # keep rows whose asof_date advances the running max per ticker (filed order)
    prev_max = f.groupby("ticker")["asof_date"].transform(lambda s: s.cummax().shift())
    f = f[prev_max.isna() | (f["asof_date"] >= prev_max)]
    ev = f[["ticker", "filed", "value"]].rename(columns={"filed": "effective_date"})
    return ev.drop_duplicates(["ticker", "effective_date"], keep="last")




def vintage_coverage(ttm_event_frames: dict[str, pd.DataFrame] | pd.DataFrame) -> dict:
    """AM6 coverage summary for vintage-aware TTM event tapes.

    Accepts either one event frame or {metric: event frame}.  Returns component
    coverage shares (direct vs YTD-derived quarter) plus the share of finite
    TTM windows containing any mixed-vintage derived component.  This helper is
    the data source for diagnostics/report coverage tables; invalidation rows
    are excluded from coverage denominators.
    """
    if isinstance(ttm_event_frames, pd.DataFrame):
        frames = [ttm_event_frames]
    else:
        frames = list(ttm_event_frames.values())
    finite = []
    for ev in frames:
        if ev is not None and not ev.empty and "staleness_invalidation" in ev.columns:
            finite.append(ev[~ev["staleness_invalidation"].fillna(False)])
    if not finite:
        return {"n_windows": 0, "direct_component_share": np.nan,
                "derived_component_share": np.nan, "mixed_vintage_window_share": np.nan}
    all_ev = pd.concat(finite, ignore_index=True, sort=False)
    total_components = float((all_ev["n_direct"] + all_ev["n_derived"]).sum())
    if total_components <= 0:
        return {"n_windows": 0, "direct_component_share": np.nan,
                "derived_component_share": np.nan, "mixed_vintage_window_share": np.nan}
    return {
        "n_windows": int(len(all_ev)),
        "direct_component_share": float(all_ev["n_direct"].sum() / total_components),
        "derived_component_share": float(all_ev["n_derived"].sum() / total_components),
        "mixed_vintage_window_share": float(all_ev["mixed_vintage"].fillna(False).mean()),
    }


def regime_frame(facts: pd.DataFrame, staleness_days: int) -> pd.DataFrame:
    """Wide (ticker, effective_date) -> metric values regime timeline.

    Each row is the metric state knowable at effective_date.  States are
    reconstructed by per-metric asof joins rather than a wide pivot + ffill:
    explicit NaN invalidation events (AM3) are real states, whereas ffill would
    silently skip over them and carry the stale value forward.
    """
    flows = ["net_income", "gross_profit", "ocf", "capex", "revenue"]
    instants = ["equity", "total_assets", "total_debt", "diluted_shares",
                "shares_outstanding"]
    events = []
    for m in flows:
        ev = ttm_events(facts, m, staleness_days=staleness_days)
        ev["metric"] = f"{m}_ttm"
        events.append(ev)
    for m in instants:
        ev = instant_events(facts, m)
        ev["metric"] = m
        events.append(ev)
    all_ev = pd.concat(events, ignore_index=True, sort=False)
    all_ev["effective_date"] = pd.to_datetime(all_ev["effective_date"])

    frames = []
    for ticker, g in all_ev.groupby("ticker"):
        grid = pd.DataFrame({"effective_date": sorted(g["effective_date"].unique())})
        out = grid.copy()
        for metric, gm in g.groupby("metric"):
            gm = gm.sort_values("effective_date")
            gm = gm.drop_duplicates("effective_date", keep="last")
            left = grid.sort_values("effective_date")
            merged = pd.merge_asof(left, gm[["effective_date", "value"]],
                                   on="effective_date")
            out[metric] = merged["value"].to_numpy()
        out["ticker"] = ticker
        frames.append(out)
    if not frames:
        return pd.DataFrame(columns=["ticker", "effective_date"])
    wide = pd.concat(frames, ignore_index=True, sort=False)
    cols = ["ticker", "effective_date"] + [c for c in wide.columns
                                           if c not in ("ticker", "effective_date")]
    return wide[cols].sort_values(["ticker", "effective_date"]).reset_index(drop=True)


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
    if not parts:
        return pd.DataFrame(columns=["date", "ticker"])
    return pd.concat(parts, ignore_index=True)
