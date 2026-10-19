"""P3.2 real-data conflict census — diagnostic only.

Replicates the engine's per-ticker flow-fact eligibility gate
(end_date <= D, session-anchored availability, price-currency unit
filter, issuer-FYE anchors) and runs build_canonical_quarters per
metric, catching ValuationInputError per ticker/metric instead of
aborting. Production semantics (raise on identical-precedence
conflict) are unchanged; this script enumerates the genuine
source-data conflicts in the real universe so they can be
adjudicated as data, not papered over in code.
"""

import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, "src")

import pandas as pd

from stock_fundamental.storage.duckdb import DuckDBManager
from stock_fundamental.config.loader import load_app_config
from stock_fundamental.valuation.calendar import session_close
from stock_fundamental.valuation.engine import (
    FLOW_METRICS,
    _d,
    _fact_available,
    _isna,
    _uses_timestamp_branch,
)
from stock_fundamental.valuation.ttm import (
    ValuationInputError,
    build_canonical_quarters,
    issuer_fye_dates,
)


def main() -> None:
    app = load_app_config()
    db = DuckDBManager(app.storage.database)
    D = db.query_df("SELECT MAX(price_date) d FROM market_prices")["d"][0]
    D = D.date() if hasattr(D, "date") else D

    prices = db.query_df(
        "SELECT ticker, MAX(price_date) AS asof FROM market_prices "
        "WHERE price_date <= ? GROUP BY ticker",
        [D],
    )
    asof = {r["ticker"]: _d(r["asof"]) for _, r in prices.iterrows()}
    pcur = db.query_df(
        "SELECT DISTINCT ON (ticker) ticker, price_currency "
        "FROM market_prices WHERE price_date <= ? ORDER BY ticker, price_date DESC",
        [D],
    )
    currency = {
        r["ticker"]: (None if _isna(r["price_currency"]) else r["price_currency"])
        for _, r in pcur.iterrows()
    }

    needed = list(FLOW_METRICS)
    ph = ", ".join("?" * len(needed))
    facts = db.query_df(
        f"SELECT ticker, metric_name, concept, unit, value, start_date, "
        f"end_date, instant_date, fy, fp, form, filed, frame, accn, cik "
        f"FROM normalized_facts WHERE metric_name IN ({ph})",
        needed,
    )
    accns = facts["accn"].dropna().unique().tolist()
    acceptance = {}
    if accns:
        ph = ", ".join("?" * len(accns))
        try:
            for r in db.query_df(
                f"SELECT accession_number, acceptance_datetime FROM filings "
                f"WHERE accession_number IN ({ph})",
                accns,
            ).to_dict("records"):
                ts = r["acceptance_datetime"]
                if _isna(ts):
                    continue
                t = pd.to_datetime(ts)
                if t.tzinfo is None:
                    t = t.tz_localize("UTC")
                acceptance[r["accession_number"]] = t.to_pydatetime()
        except Exception:
            acceptance = {}

    facts["filed_d"] = facts["filed"].map(_d)
    facts["end_d"] = facts["end_date"].map(_d)

    conflicts = []
    computed = 0
    for ticker, grp in facts.groupby("ticker"):
        pa = asof.get(ticker)
        cur = currency.get(ticker)
        if pa is None or cur is None:
            continue
        if (D - pa).days > app.market_data.max_price_lag_days:
            continue
        close_ts = session_close(pa, app.valuation.exchange_calendar)

        by_metric = {
            m: g.to_dict("records") for m, g in grp.groupby("metric_name")
        }
        flow: dict[str, list[dict]] = {}
        eps: list[dict] = []
        for m in FLOW_METRICS:
            pool = [
                f
                for f in by_metric.get(m, [])
                if f["end_d"] is not None
                and f["end_d"] <= D
                and _fact_available(f, pa, close_ts, acceptance)
            ]
            if m == "eps_diluted":
                eps = [f for f in pool if f.get("unit") == f"{cur}/shares"]
            else:
                flow[m] = [f for f in pool if f.get("unit") == cur]

        fyes = issuer_fye_dates(
            [f for lst in flow.values() for f in lst] + eps
        )
        ticker_ok = True
        for m in FLOW_METRICS:
            pool = eps if m == "eps_diluted" else flow.get(m, [])
            try:
                build_canonical_quarters(m, pool, fyes=fyes)
            except ValuationInputError as e:
                conflicts.append(
                    {"ticker": ticker, "metric": m, "error": str(e)}
                )
                ticker_ok = False
        if ticker_ok:
            computed += 1

    print(f"analysis_date={D}  computed={computed}  conflicts={len(conflicts)}")
    for c in conflicts:
        print(f"  {c['ticker']}  {c['metric']}: {c['error'][:200]}")
    pd.DataFrame(conflicts).to_csv("data/conflict_census.csv", index=False)


if __name__ == "__main__":
    main()
