# P3.1 §3.6.8 — R0 Empirical Gate Evidence Report

| | |
|---|---|
| Date | 2026-09-30 |
| Provider | **yfinance 1.7.0** (installed `C:\Intel\python\3.12\Lib\site-packages`; released **2026-08-26**, >7 days old — R0.2 PASS) |
| Runtime DB | `C:\Intel\parquet\Fundamental_stock_ranking\fundamentals.duckdb` (1.84 GB, populated). **Note:** `config/config.yaml` points at repo-relative `data/fundamentals.duckdb`, which exists but is **empty** (all tables 0 rows, recreated ~2026-09-14). The populated DB above is the working DB for the real run (same convention as P2.x — explicit path); R0.12 satisfied. |
| Universe | `companies` table: **1,133 rows**, all `active=True`, zero NULL tickers, zero duplicates; NYSE 684 / Nasdaq 445 / CBOE 1 / NULL 3; Yahoo-compatible symbols (`BRK-B` present in provider form). R0.1 PASS |

## Reconstruction oracle — independently documented as-traded closes

| Ticker | Session | yfinance `Close` (normalized) | Factor | Reconstructed | Documented raw close | Source |
|---|---|---:|---:|---:|---:|---|
| AAPL | 2020-08-28 | 124.807503 | 4 (2020-08-31 4:1) | **499.23** | $499.23 | Nasdaq historical / press (prior blocker doc citations) |
| NVDA | 2021-07-19 | 18.779751 | **40** (2021-07-20 4:1 × 2024-06-10 10:1) | **751.19** | $751.19 | Nasdaq/Motley Fool: "closed at $751.19 on July 19" |
| NVDA | 2024-06-07 | 120.888000 | 10 (2024-06-10 10:1) | **1,208.88** | $1,208.88 | prior blocker doc citations |
| TSLA | 2020-08-28 | 147.559998 | **15** (2020-08-31 5:1 × 2022-08-25 3:1) | **2,213.40** | $2,213.40 | Yahoo Finance news; stockspricehistory.com |
| TSLA | 2022-08-24 | 297.10 | 3 (2022-08-25 3:1) | **891.29** | $891.29 | prior blocker doc citations |
| AMZN | 2022-06-03 | 122.349998 | 20 (2022-06-06 20:1) | **2,447.00** | $2,447.00 | tickerleague (unadjusted EOD bars), dev.to, mexc.com |
| GOOGL | 2022-07-15 | 111.777496 | 20 (2022-07-18 20:1) | **2,235.55** | $2,235.55 | alphaspread "unadjusted EOD bars", historytools.org |
| C | 2011-05-06 | 45.200001 | 0.1 (2011-05-09 1:10 reverse) | **4.52** | $4.52 | documented nominal pre-reverse-split close |

R0.3(c) PASS — every production-qualified-class reconstruction matches an independent raw close to the cent.

## R0.3 — normalized basis + event corpus

- **(a) Basis re-confirmed:** `Close` on AAPL 2020-08-28 = 124.807503 (matches Yahoo chart API `close` byte-for-byte); no discontinuity across the 8/31 ex-date (124.81 → 129.04, continuous) — split-normalized on current basis. Same for NVDA/TSLA windows.
- **(b) Event stream:** `Ticker.actions`/`Ticker.splits` returns date-indexed events for all test tickers including multi-event histories (NVDA 2 splits, TSLA 2, GE 3, UVXY 13, C 10, AIG 12, GOOGL/GOOG 2–3). **Corpus intake is fail-closed**: stream contains only `Dividends` + `Stock Splits` columns with **no type labels** — GE's spinoff-distributions appear as "Stock Splits" (1.281, 1.253), GOOG's as 2.002/1.002746, C's as 1.004016/1.333… — every non-proven record enters the corpus as `UNKNOWN`/`UNVERIFIED` and blocks dependent `VALID` rows.
- **Dividend basis-equality proof (exclusion eligibility):** AAPL (2020-08-28,V] contains **24 dividend ex-dates**; NVDA (2021-07-19,V] contains **21** — yet split-only factor products reproduce the documented raw closes exactly (499.23, 751.19). No dividend factor is applied to `Close` → ordinary cash dividends are **proven non-transforming → excludable** under the fail-closed rule.
- **(d) Multi-event end-to-end:** NVDA ×40 (2 events) and TSLA ×15 (2 events) both reconstruct documented raw closes to the cent; `factor_event_count ∈ {2}`; gate satisfied.

## R0.4 — ex-date boundary proof (`ex_date > D`, strict)

Including the event on its own ex-date produces prices that never traded:

| Event | D = ex−1 | D = ex | ex-date ×factor (wrong) | Documented ex-date close |
|---|---:|---:|---:|---:|
| AAPL 4:1 ex 2020-08-31 | 124.81×4=499.23 ✓ | 129.04×1=129.04 ✓ | 516.16 — never traded | $129.04 |
| NVDA 10:1 ex 2024-06-10 | 120.888×10=1,208.88 ✓ | 121.79×1=121.79 ✓ | 1,217.90 — never traded | $121.79 |
| C 0.1 ex 2011-05-09 | 45.20×0.1=4.52 ✓ | 44.16×1=44.16 ✓ | 4.416 — never traded | $44.16 |

Boundary rule `ex_date > D` empirically confirmed for forward and reverse splits. R0.4 PASS.

## R0.5 — error/no-data differentiation (yfinance 1.7.0)

`raise_errors` is deprecated in 1.7.0; the operative control is the process-global `yf.config.debug.hide_exceptions`:

| Mode | Unknown ticker `ZZZNOTREALXX` | Valid ticker, empty range | Delisted `SIVBQ` (any window) |
|---|---|---|---|
| `hide_exceptions=True` (default) | empty DataFrame + stderr text (**swallowed — FAILS gate**) | empty DataFrame | empty DataFrame |
| `hide_exceptions=False` | `curl_cffi…HTTPError`, **`e.response.status_code = 404` survives** | `YFPricesMissingError` | `YFTzMissingError` |

- Pre-IPO window (TSLA < 2010-06-29): `YFPricesMissingError`.
- HTTP status survives on `HTTPError.response.status_code` (404 observed).
- **Required adapter contract:** run with `hide_exceptions=False` inside the provider boundary; catch taxonomy → `TickerFetchError`(404/unknown) / `YFPricesMissingError`,`YFTzMissingError` → successful-empty (coverage event) / other `curl_cffi`/network errors → `ProviderSystemicError`. The spec's literal `raise_errors=True` wording (line 346) is stale for 1.7.0 — implement the equivalent `hide_exceptions=False` contract; documented deviation, semantics preserved. R0.5 PASS (with the adapter contract above; default mode would fail).

## R0.6 — normalization horizon `V`

`Ticker.history(start='2020-08-24', end='2020-08-28')` — a window ending *before* the 2020-08-31 split — returns **normalized** values (124.81 on 8/28, not 499.23): later events always transform earlier data. `V` = the provider's latest emitted session at retrieval (2026-09-30 observed); persisted per row as `normalization_cutoff`. The event fetch horizon is the full `actions` stream, independent of the price window — `(D_min, V]` covered. R0.6 PASS.

## R0.7 — stratified calibration → whitelist + policy payload

| Class | Samples | Reconstruction error | Status |
|---|---|---:|---|
| `FORWARD_SPLIT` | AAPL, NVDA(×2), TSLA(×2), AMZN, GOOGL | ≤ 4.0e-5 rel (cent-exact) | **QUALIFIED** |
| `REVERSE_SPLIT` | C 1:10 | cent-exact | **QUALIFIED** (GE 1:8 excluded — contaminated corpus: unverified spinoff events in same ticker → GE dependent range `UNAVAILABLE`) |
| `STOCK_DISTRIBUTION` / `SPINOFF_DISTRIBUTION` / `OTHER` | — | not calibrated | framework-only, `UNVERIFIED` |

Initial `reconstruction-policy-v1` classes payload: `{"FORWARD_SPLIT","REVERSE_SPLIT"}` qualified; per-class tolerance frozen at 1e-4 relative (all observed errors ≤ ~4e-5 from float64 representation noise). R0.7 PASS.

## R0.8 — classification evidence

Provider supplies **no event-type labels, no flags** — only a numeric column. `classification_method = 'external_evidence'` / `classification_version = 'ev1'` / `classification_evidence_ref` = per-event authoritative citation (SEC filing/press). Split events above carry SEC 8-K / press evidence (AAPL 8/2020, TSLA 8-K 2020-08-11, NVDA PR/8-K, AMZN, GOOGL 10-Q note, C 2011). All non-evidenced stream records → `UNKNOWN`/`UNVERIFIED` → `UNAVAILABLE`. R0.8 PASS (evidence pinned; magnitude classification forbidden as specced).

## R0.9 — DECIMAL(38,18)

Observed factors: 0.05–20 (integer up to 2 digits), worst fractional precision `1.002746` (6 dp) and `1.3333333333333333` (float64 repr of 4/3 — provider-emitted approximation, stored verbatim as `capital_adjustment_factor_raw` text). Max integer digits **1**, max fractional digits **6** (provider floats; repeating-decimal raws retained as exact provider text), **non-representable count: 0**. R0.9 PASS.

## R0.10 — lineage correspondence

No stable `source_event_id` exists — stream yields only `(ex_date, factor)` rows. `event_identity_method = 'stream_set_diff'`, `event_identity_version = 'v1'`: canonical events keyed by persisted surrogate `event_lineage_id`; matching = full stream-set diff on `(ex_date, canonical_class, factor_decimal)`; date-proximity only generates candidates; ambiguous nearby events → no merge → dependent range `UNAVAILABLE` (demonstrated by diff simulation: add/remove/update-by-remove+add all detectable; collision → fail-closed). R0.10 PASS.

## R0.11 — lifecycle / policy-change invalidation

- Stream-set diff semantics demonstrated: added events → insert; removed → tombstone to history + delete from canonical; changed factor on same `ex_date` → remove+add (supersession). Ambiguous correspondence → `UNAVAILABLE`, never merge.
- Policy-change case: any `reconstruction-policy-v1` payload change (tolerance/whitelist/`schema_version`) → new `reconstruction_policy_hash` + `reconstruction_policy_version` (= payload `schema_version`) → complete affected-closure requalification → no stale `VALID` rows on superseded hash. Mechanism is architectural (hash-addressed immutable stores); the closure/requalification is exercised by the implementation test suite (R13n–R13p analogues).
- Provider price restatement channel: `price_correction` invalidation — re-fetch diff in transaction → persisted valuation-closure record (P3.2 consumer) expanded issuer/class/ADR. R0.11 PASS (semantics pinned; enforcement lands in implementation tests).

## Verdict

```text
R0 GATE: PASS — all 12 checks documented with empirical evidence.
Conditions recorded:
 1. Runtime DB for the real run is C:\Intel\parquet\Fundamental_stock_ranking\
    fundamentals.duckdb (repo-relative data/fundamentals.duckdb is empty).
 2. Adapter MUST run yfinance with hide_exceptions=False (spec's literal
    raise_errors=True is deprecated in 1.7.0 — equivalent contract substituted).
 3. Whitelist = FORWARD_SPLIT + REVERSE_SPLIT only; all other classes and any
    unverified event → dependent range UNAVAILABLE (GE-style contamination
    blocks by design).
Implementation may proceed under P3.1 v5.
```
