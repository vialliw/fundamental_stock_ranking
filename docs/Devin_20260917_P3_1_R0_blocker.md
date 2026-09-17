# P3.1 Stage 1 — R0 Provider Qualification — BLOCKER REPORT

**Status: `P3.1 BLOCKED / NOT IMPLEMENTED`**
**Date:** 2026-09-17
**Spec:** `docs/tasks/P3.1_market_data_ingestion.md` v4 APPROVED (`b240ca3`)
**Failed gate:** **R0.3 — raw-close provider qualification**

Per the approved spec's staged implementation contract: R0.3 failure →
STOP. No `PriceSemantics(close="raw")` registration, no canonical
persistence, no `marketdata/` package, no `market_prices` rows. **No AC
is claimed complete**; the full-suite and real-run gates are not
described as passed.

---

## R0.1 — Universe source — PASS

`companies` table on the governed runtime DB
(`C:\Intel\parquet\Fundamental_stock_ranking\fundamentals.duckdb`,
read-only): **1,133 tickers** (COUNT DISTINCT = 1,133). The price-fetch
universe is confirmed as the ingested `companies` set.

## R0.2 — Provider availability — PASS (qualification only)

- Pinned candidate: **yfinance 1.7.0** — released 2026-08-26 (22 days
  old at install; satisfies the ≥7-day dependency policy).
- Installed into `C:\Users\user\.devin\venvs\fundamental_stock_ranking`
  **for qualification only**. It is **not** added to `pyproject.toml`
  and must not be declared as a project dependency while the gate is
  failed.

## R0.3 — Raw-close qualification — **FAIL**

**Method (per spec):** `Ticker.history(start, end, auto_adjust=False,
interval="1d")` on the pinned version, across three known split events.
A raw as-traded close preserves the pre/post-split discontinuity
(pre-split ≈ ratio × post-split); a current-basis split-normalized
series remains continuous.

| Ticker | Split | Last pre-split session | yfinance `Close` | First post-split | Step | Verdict |
|--------|-------|------------------------|------------------|------------------|------|---------|
| AAPL | 4:1 2020-08-31 | 2020-08-28 | **124.81** | 2020-08-31: 129.04 | none — continuous | **normalized** |
| NVDA | 10:1 2024-06-10 | 2024-06-07 | **120.89** | 2024-06-10: 121.79 | none — continuous | **normalized** |
| TSLA | 3:1 2022-08-25 | 2022-08-24 | **297.10** | 2022-08-25: 296.07 | none — continuous | **normalized** |

**Independent as-traded reference closes** (contemporaneous tape):

| Ticker | Session | As-traded close | yfinance `Close` | Factor |
|--------|---------|-----------------|------------------|--------|
| AAPL | 2020-08-28 | ≈ $499.23 | 124.81 | ≈ 4.00× (4:1-adjusted) |
| NVDA | 2024-06-07 | ≈ $1,208.88 | 120.89 | ≈ 10.00× (10:1-adjusted) |
| TSLA | 2022-08-24 | ≈ $891.29 | 297.10 | ≈ 3.00× (3:1-adjusted) |

**Conclusion:** yfinance 1.7.0 `Close` is **split-normalized to current
basis** in all three windows — continuous across every split, and each
pre-split value equals the documented as-traded close divided by the
cumulative split factor. `auto_adjust=False` does not recover the raw
tape price; it only disables additional total-return adjustment. This
confirms Yahoo's published label ("Close: close price adjusted for
splits") and the review-4 MUST-FIX concern.

`Adj Close` is additionally dividend-adjusted (identical to `Close`
for non-dividend-paying TSLA in the window). No emitted field is raw
as-traded. `history()` does emit `Stock Splits` and `Dividends`
columns — relevant only to a possible architecture-level
reconstruction contract, not to raw-close qualification.

**A current-basis `Close` would silently corrupt
`market_cap = close × historical shares_outstanding`** — the exact
v0.3 basis defect P3 was designed to eliminate.

## R0.4 — Field-basis results (empirical, version-specific)

- `Close` → **split-adjusted** (proven above). Not usable as
  `market_prices.close` under the raw-only contract.
- `Adj Close` → split + dividend adjusted. Not usable either.
- No raw as-traded close field is emitted by `Ticker.history()` in
  yfinance 1.7.0.
- `Stock Splits` / `Dividends` corporate-action columns are emitted —
  noted for the PM/architecture reconstruction option only.

## R0.5 — Error-visibility findings (evidence for PM decision)

Executed for completeness even though R0.3 already fails:

- `history(..., raise_errors=)` is **deprecated** in 1.7.0
  (`DeprecationWarning: 'raise_errors' deprecated, do:
  yf.config.debug.hide_exceptions = False`). The spec's pinned
  `raise_errors=True` seam does not exist in this version; the
  replacement is a **global** config flag, not a per-call parameter.
- Unknown ticker `ZZZNOTREALXX`, `hide_exceptions=False` → raises
  `curl_cffi.requests.exceptions.HTTPError` ("HTTP Error 404") —
  HTTP status does survive into the exception.
- Same call, default `hide_exceptions=True` → returns an **empty
  DataFrame** after printing `"$ZZZNOTREALXX: possibly delisted; no
  timezone found"` to stderr — i.e. the failure is visible only as
  log text. Under the default, every exception class is hidden, so a
  swallowed transport/rate-limit failure is **indistinguishable** from
  a legitimate success-no-data response at the return-value level.
- Preliminary conclusion: even if R0.3 had passed, 1.7.0's error
  contract would need the global `hide_exceptions=False` mode plus
  adapter-level mapping; the deprecated `raise_errors` pin in the spec
  is stale.

## R0.6 — DB lock

Runtime DB was opened **read-only** throughout; no writes attempted.
No lock conflicts observed.

---

## Failed gate → required PM / architecture decision

`PriceSemantics(close="raw")` cannot be declared from yfinance 1.7.0
evidence. Options (architecture/PM level — **not** task-level):

1. **Select an alternate provider** that serves a provably raw
   as-traded close (e.g. a provider with an explicit
   `adjusted=false`/raw field — Polygon, Tiingo, Nasdaq Data Link,
   Alpha Vantage unadjusted, etc.), then re-run R0.2–R0.5 against that
   provider/version.
2. **Reopen the P3 architecture** for an explicitly reviewed
   reconstruction contract — e.g. split-normalized close ×
   current-basis shares via corporate-action factors (`Stock Splits`
   data is emitted), or a re-based valuation numerator contract. This
   is an architecture decision with P3.2 formula implications
   (`market_cap = close × shares_outstanding` basis must stay
   internally consistent); it cannot be improvised at task level.

## Evidence log

- Provider: yfinance **1.7.0** (PyPI upload 2026-08-26); curl_cffi
  0.16.3 transport.
- Requests: `Ticker.history(start, end, auto_adjust=False,
  interval="1d")`, 2026-09-17.
- Values reproduced in the R0.3/R0.5 tables above; stderr/log strings
  captured verbatim.
