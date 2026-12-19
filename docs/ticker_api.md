# Ticker Fundamentals API — Consumer Guide

**Audience:** other projects/agents that need summarized company
fundamentals for a U.S.-listed ticker (e.g. the Streamlit charting app).
This document is the complete contract: how to run the service, the
endpoints, the response schema, semantics, and caveats. You do not need
the rest of this repo — only an HTTP client and this page.

**Source of truth:** the response is the same `StockProfile` document
produced by `stock-profile --format json`, built verbatim from one
persisted `ranking_results_default` row — the API never recomputes
scores or explanations.

**Version:** API v1, implemented in `src/stock_fundamental/api.py`
(FastAPI). Methodology of returned data: `P2.0` (see
`methodology_version` field — snapshots from `P1.0` may appear on old
dates).

---

## 1. Running the service

```bash
# from the repo root (B:\projects\fundamental_stock_ranking)
python -m stock_fundamental serve-api --host 127.0.0.1 --port 8000
# or equivalently
uvicorn stock_fundamental.api:app --host 127.0.0.1 --port 8000
```

On this machine the service normally runs under the
**`FundamentalRanking-API`** Scheduled Task (AtLogOn trigger → venv
`pythonw.exe scripts\run_api_scheduled.py`, logs to
`data/output/api_server.log`), so it restarts automatically at
logon after a reboot. The wrapper is idempotent — starting it while
the port is already bound just exits. Check state with
`python scripts\run_api_scheduled.py --check` (exit 0 = listening).

| Setting | Value |
|---|---|
| Protocol | HTTP/1.1 JSON (or `text/plain` on `format=text`) |
| Default bind | `127.0.0.1:8000` — localhost only; no auth. Expose beyond localhost only behind your own auth/TLS. |
| Backing store | `data/fundamentals.duckdb`, read-only, per-request connection |
| DB path override | env var `STOCK_FUNDAMENTAL_API_DB` |
| OpenAPI docs | `GET /docs` (Swagger UI), `GET /openapi.json` |

## 2. Endpoints

### 2.1 `GET /health`

Liveness probe. Always `200 {"status": "ok"}` — does **not** check the
database.

### 2.2 `GET /api/v1/fundamentals/{ticker}`

Full fundamental summary for one ticker at one snapshot.

**Path parameter**

| Param | Constraint |
|---|---|
| `ticker` | `^[A-Za-z0-9.\-]{1,12}$` — letters, digits, `.`, `-` (covers `BRK-B`, `BF.A`). Case-insensitive; response is always uppercased. Violation → `422`. |

**Query parameters**

| Param | Type | Default | Meaning |
|---|---|---|---|
| `date` | `YYYY-MM-DD` | latest snapshot | Point-in-time snapshot date. |
| `format` | `json` \| `text` | `json` | `text` returns the human-readable profile rendering (`text/plain`). |

**Response headers**

| Header | Meaning |
|---|---|
| `X-Analysis-Date` | The snapshot date actually used (resolves the "latest" default). |

**`curl` example**

```bash
curl "http://127.0.0.1:8000/api/v1/fundamentals/ADBE"
curl "http://127.0.0.1:8000/api/v1/fundamentals/ADBE?date=2026-12-01"
```

### 2.3 `GET /api/v1/fundamentals/{ticker}/dates`

Every snapshot date on which the ticker was ranked (ascending). Use it
to offer a date picker or detect that a ticker dropped out of the
universe (dates stop before the latest snapshot).

```json
{"ticker": "CARG", "dates": ["2026-08-23", "...", "2026-12-18"]}
```

`200` with an empty `dates` array means the ticker has never been
ranked (the ticker itself is not 404 here).

---

## 3. Response schema (`format=json`)

Top level — all scalars may be `null`; `null` means *no persisted value
for this snapshot*, never zero:

```json
{
  "ticker": "ADBE",
  "company_name": "ADOBE INC.",
  "analysis_date": "2026-12-18",
  "methodology_version": "P2.0",
  "quality":        { ... §3.1 },
  "factors":        { ... §3.2 },
  "momentum":       { ... §3.3 },
  "risk":           { ... §3.4 },
  "classification": { ... §3.5 },
  "valuation":      { ... §3.6 },
  "screens":        { ... §3.7 },
  "explanation":    { ... §3.8 },
  "reasons":        [ ... §3.9 ]
}
```

### 3.1 `quality` — where the company ranks

All percentiles are `0–100`, **higher = better**. `*_rank` is 1-based
within a cohort of `*_rank_n` companies (rank 1 = best). Percentile
formula: `100 * (n - rank + 1) / n`.

```json
{
  "overall_percentile": 99.73,
  "sector_percentile": 99.03,  "sector_rank": 3,  "sector_rank_n": 206,
  "industry_percentile": 100.0,"industry_rank": 1,"industry_rank_n": 49,
  "peer_percentile": 100.0,    "peer_rank": 1,    "peer_rank_n": 49,
  "quality_status": "EXCELLENT"
}
```

`quality_status` ∈ `EXCEPTIONAL | EXCELLENT | GOOD | AVERAGE | WEAK |
POOR | INSUFFICIENT_DATA`. Cohort percentiles are `null` when the
company's group is `Unknown`/missing.

### 3.2 `factors` — six composite factor scores (0–100)

```json
{
  "growth": 61.0, "profitability": 93.5, "cash_generation": 64.6,
  "balance_sheet": 47.6, "shareholder_quality": 89.6, "stability": 93.9
}
```

### 3.3 `momentum` — fundamental trajectory

```json
{
  "fundamental_momentum": null,
  "quality_trend": "INSUFFICIENT_HISTORY",
  "quadrant": "INSUFFICIENT_HISTORY",
  "slope": null,
  "momentum_confidence": 0.0
}
```

`quality_trend` ∈ `IMPROVING | STABLE | DETERIORATING |
INSUFFICIENT_HISTORY`. `quadrant` ∈ `HIGH_QUALITY_IMPROVING |
HIGH_QUALITY_DETERIORATING | LOW_QUALITY_IMPROVING |
LOW_QUALITY_DETERIORATING | INSUFFICIENT_HISTORY`. Under `P2.0` these
are usually `INSUFFICIENT_HISTORY` until enough snapshots accumulate —
this is by design, not a bug.

### 3.4 `risk`

```json
{
  "data_quality_score": 90.0,
  "risk_status": "NORMAL",
  "red_flags": [],
  "positive_flags": ["HIGH_PROFITABILITY", "BUYBACK", "HIGH_ROIC"]
}
```

`risk_status` ∈ `CRITICAL | HIGH_RISK | CAUTION | NORMAL |
INSUFFICIENT_DATA`. Flag codes come from a fixed vocabulary (§3.9).

### 3.5 `classification` — cohort labels + trustworthiness

```json
{
  "sector": "Technology",
  "industry": "Software - Application",
  "peer_group": "Software - Application",
  "sector_benchmark_reliability": "STRONG",
  "industry_benchmark_reliability": "STRONG",
  "peer_benchmark_reliability": "STRONG"
}
```

`*_benchmark_reliability` ∈ `INVALID | LOW | MODERATE | GOOD | STRONG`
— how trustworthy the within-group percentile is (cohort size-driven).
`INVALID` means the group is `Unknown` or too small: **do not display
the matching percentile as meaningful.** Labels may be `"Unknown"`.

### 3.6 `valuation` — relative cheapness

```json
{
  "status": "OK",
  "score": 82.0, "coverage": 1.0, "metric_count": 6,
  "market_cap": 80473873786.93, "enterprise_value": 80356873786.93,
  "metrics": {
    "pe_ttm": {
      "value": 11.13, "cheap_percentile": 91.18,
      "reliability": "STRONG",
      "dimension": "peer_group", "group": "Software - Application"
    }
  },
  "missing_reasons": {}, "relative_reasons": {}
}
```

- `metrics` always has exactly six keys: `pe_ttm`, `ev_ebitda`,
  `ev_sales`, `p_fcf`, `fcf_yield`, `peg`.
- `cheap_percentile` is `0–100`, **higher = cheaper** vs the cohort —
  the *opposite* direction of the raw multiple. `dimension` says which
  cohort priced it (`peer_group` or `industry`); a company is scored
  against one cohort per metric, never both.
- `missing_reasons` / `relative_reasons`: `{metric: reason}` objects
  explaining why a metric/cohort could not be scored (e.g.
  `INSUFFICIENT_BENCHMARK`, `NO_GROUP`). `{}` = clean row.
- Valuation coverage is still ramping under `P2.0`; expect
  `status`/`score` = `null` on some tickers.

### 3.7 `screens`

```json
{"matches": ["BEST_IN_CLASS"]}
```

Names of configured stock screens (see `config/screens.yaml`) this
ticker currently passes, in config order. `[]` = passes none.

### 3.8 `explanation`

```json
{"why_good": "Strong profitability; ...", "why_bad": "Moderate Growth; ..."}
```

Persisted, human-readable summary strings; `"; "`-separated clauses.
Always present (never `null`) but may be `"(none)"`-equivalent empty
text.

### 3.9 `reasons` — structured explanation

Ordered list, most important first:

```json
[
  {"code": "HIGH_PROFITABILITY", "text": "Strong profitability",
   "kind": "positive", "value": null, "benchmark_n": null,
   "reliability": null, "severity": null, "metric": null,
   "threshold": null},
  {"code": "BEST_PEER_GROUP", "text": "Best in peer group (n=49, STRONG reliability)",
   "kind": "positive", "value": null, "benchmark_n": 49,
   "reliability": "STRONG", "severity": null, "metric": null,
   "threshold": null}
]
```

`kind` ∈ `positive | negative | neutral`. Fixed `code` vocabulary:

- Positive flags: `HIGH_PROFITABILITY`, `HIGH_GROWTH`, `STRONG_CASH`,
  `LOW_DEBT`, `BUYBACK`, `HIGH_ROIC`
- Leaders/bucket: `BEST_PEER_GROUP`, `BEST_INDUSTRY`, `TOP_BUCKET`
- Momentum/quadrant: `IMPROVING_MOMENTUM`, `DETERIORATING_MOMENTUM`,
  `HIGH_QUALITY_IMPROVING`, `HIGH_QUALITY_DETERIORATING`,
  `LOW_QUALITY_IMPROVING`, `LOW_QUALITY_DETERIORATING`,
  `INSUFFICIENT_HISTORY`
- Red flags: `NEGATIVE_FCF`, `HIGH_LEVERAGE`, `DILUTION`,
  `COLLAPSING_REVENUE`, `NEGATIVE_EQUITY`, `LOW_DATA_CONFIDENCE`
- Statuses: `CRITICAL_RISK`, `HIGH_RISK`, `WEAK_QUALITY`

---

## 4. Error contract

| Status | When | Body |
|---|---|---|
| `200` | Success (including `dates` for a never-ranked ticker) | schema above |
| `404` | Ticker well-formed but no ranking row on that date | `{"detail": "no ranking row for X on YYYY-MM-DD"}` |
| `422` | Bad ticker pattern / bad `date` / bad `format` | FastAPI validation body |
| `503` | DuckDB file locked by the `daily` pipeline writer, missing DB, or no snapshots exist | `{"detail": ...}` + `Retry-After: 300` |
| `500` | Persisted-data contract violation (snapshot invariant broken) | `{"detail": ...}` |

**Consumers must treat `503` as transient** — the daily pipeline holds
the exclusive DuckDB write lock while rebuilding (typically a scheduled
window once per day). Honor `Retry-After`; do not tight-loop. A `500`
means the stored snapshot itself is inconsistent — report it, retrying
won't help.

---

## 5. Semantics & caveats

- **Point-in-time.** `analysis_date` + `methodology_version` version
  every response. The same ticker can legitimately differ across dates;
  never assume today's values apply to an older `date` param.
- **`null` ≠ 0.** `null` means the fact was not persisted for that
  snapshot (missing filing data, `Unknown` group, valuation not yet
  scored). Render it as "N/A", not zero.
- **Percentile direction.** Quality percentiles: higher = better
  company. Valuation `cheap_percentile`: higher = *cheaper*. A great
  company can be a bad value (e.g. `quality.overall_percentile` 99 with
  `peg.cheap_percentile` 28).
- **Reliability gates display.** Before surfacing a cohort percentile
  or cheap-percentile, check its sibling `*_reliability`: `INVALID`/
  `LOW` should be de-emphasized in UI.
- **No real-time data.** Fundamentals derive from SEC filings — daily
  at best, typically quarterly cadence. Do not poll more than ~once per
  snapshot.
- **Dropped tickers → 404.** A ticker delisted or filtered from the
  universe stops appearing at newer dates; `/dates` shows the coverage
  boundary.

---

## 6. Client examples

Minimal Python consumer:

```python
import requests

BASE = "http://127.0.0.1:8000"

def fundamentals(ticker: str, date: str | None = None) -> dict:
    r = requests.get(
        f"{BASE}/api/v1/fundamentals/{ticker}",
        params={"date": date} if date else {},
        timeout=10,
    )
    if r.status_code == 503:
        raise RuntimeError("snapshot rebuild in progress; retry later")
    r.raise_for_status()
    return r.json()
```

Streamlit panel:

```python
import requests, streamlit as st

ticker = st.text_input("Ticker", "ADBE").upper()
if ticker:
    try:
        d = requests.get(
            f"http://127.0.0.1:8000/api/v1/fundamentals/{ticker}",
            timeout=10).json()
    except requests.RequestException:
        st.error("fundamentals API unreachable — is serve-api running?")
        st.stop()
    if "detail" in d:
        st.warning(d["detail"]); st.stop()

    q = d["quality"]
    st.metric("Overall percentile", f"{q['overall_percentile']:.0f}"
              if q["overall_percentile"] is not None else "N/A")
    st.caption(f"As of {d['analysis_date']} · {d['methodology_version']}")
    st.write("**Why good:**", d["explanation"]["why_good"])
    st.write("**Why bad:**", d["explanation"]["why_bad"])
    st.bar_chart(d["factors"])
```
