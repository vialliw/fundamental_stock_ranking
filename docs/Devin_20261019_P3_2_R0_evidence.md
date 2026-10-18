# P3.2 R0 Gate Evidence — 2026-10-19

**Spec:** `docs/tasks/P3.2_valuation_metrics.md` v7 (APPROVED; unblocked
per P3.1 acceptance at commit `6a57702`)
**DB:** `data/fundamentals.duckdb` (read-only) — 1,133 companies /
9,436,980 normalized_facts / 3,024,422 market_prices rows
**Probe:** `scripts/p32_r0_probe.py` (committed)
**Anchors:** `snapshot_dates(2026-08-29, [1Q,2Q,1Y,1Y+1Q,1Y+2Q,2Y,3Y])`
→ 8 dates

## R0.1 `shares_outstanding` coverage gate — **PASS**

PIT-eligible ticker union (either approved concept,
`instant_date` non-NULL AND `filed <= D`):

| Anchor | Eligible | Coverage | Threshold | Result |
|--------|----------|----------|-----------|--------|
| 2026-08-29 (latest) | 1,033/1,133 | 91.17% | ≥90% | PASS |
| 2026-05-29 | 1,031/1,133 | 91.00% | ≥85% | PASS |
| 2026-02-28 | 1,026/1,133 | 90.56% | ≥85% | PASS |
| 2025-08-29 | 1,016/1,133 | 89.67% | ≥85% | PASS |
| 2025-05-29 | 1,012/1,133 | 89.32% | ≥85% | PASS |
| 2025-02-28 | 1,007/1,133 | 88.88% | ≥85% | PASS |
| 2024-08-29 | 1,000/1,133 | 88.26% | ≥85% | PASS |
| 2023-08-29 | 981/1,133 | 86.58% | ≥85% | PASS |

Reproduces the spec's frozen 2026-09-16 measurements exactly.
Raw concept counts: `dei:EntityCommonStockSharesOutstanding` 185,275
facts / 999 tickers; `us-gaap:CommonStockSharesOutstanding` 273,900
facts / 850 tickers (exact match).

**Missing-ticker reasons @ latest:** `no approved concept present` =
100 (the sole category; no malformed-instant/filed and no
present-but-ineligible cases).

**Class-matching coverage (v0.5 §4.0/§12):**

- **Multi-ticker CIKs: 6** — `0001471824` (4 tickers: Teucrium ETF
  siblings CANE/SOYB/CORN/WEAT — NOT economic classes),
  `0001754301`, `0001617640`, `0001050446`, `0001564708`,
  `0000887733` (2 each — incl. Z/ZG, NWS/NWSA, FOXA/FOX,
  CENTA/CENT class pairs). Matches spec measurement.
- **Same-precedence distinct-value conflicts: 7 cells** — MATW, BRO,
  KHC, SHOO, RGTI, CUBI, ADUS → NULL + `MISSING_DENOMINATOR` unless
  `issuer_classes` resolves them. Matches spec (7).
- **ADR proxy:** `filings` table is EMPTY (0 rows) in this DB —
  measured instead from `raw_facts.form`: **49 × 20-F, 26 × 6-K,
  8 × 40-F** universe tickers (spec: 48/25 — slight delta is the
  measurement-source difference; consistent).
- **`issuer_classes` map coverage: 0** — the map is a P3.2-owned R8
  artifact and does not exist yet; every universe ticker falls to the
  single-class assumption per R2's ambiguity-detection contract.
  At-risk population = the multi-ticker-CIK tickers + 7 conflict
  tickers + ADR-proxy filers above (enumerated for curation).

## R0.2 TTM feasibility + PEG alignment gate — **PASS**

**Frozen availability rule applied (review correction):**
`filed < price_asof_date` (strict — a filing dated on the selected
price session is unavailable for that session), where
`price_asof_date` = the selected `market_prices` row's `price_date`
(`MAX(price_date) <= D` per ticker, source `yfinance`). FLOW facts
additionally require `end_date <= D`. This is the
CONSERVATIVE_DATE branch — `acceptance_datetime` is 0/0.

**Straddle proof (frozen rule):** ticker GVA (cik `0000861459`),
`eps_diluted` fact `filed 2021-02-25` (itself a market session):
`filed < 2021-02-25` → TTM = −1.23 (the filing excluded on its own
session); `filed < 2021-02-26` (next session) → TTM = −2.94 (the
filing included). Excluded on the filing-date session, included on
the next eligible session — as required.

**PEG alignment** (per-fp slot selection, quarterly preferred,
YTD-derived, `annual − ytd_q3` for Q4 — the R2 quarter rule; the
existing `_build_fiscal_quarters` picks one row per mixed slot by
filed-tie and cannot derive Q4 when the 3-month row wins — this is the
already-documented R0.3 seam finding requiring the valuation-specific
builder):

`peg_alignment_coverage = peg_aligned_prior_n / peg_current_ttm_n`:

| Anchor | aligned_prior_n / current_ttm_n | Coverage | Gate ≥0.70 |
|--------|-------------------------------|----------|------------|
| 2026-08-29 | 992 / 1,021 | 0.9716 | PASS |
| 2026-05-29 | 986 / 1,016 | 0.9705 | PASS |
| 2026-02-28 | 977 / 1,004 | 0.9731 | PASS |
| 2025-08-29 | 957 / 993 | 0.9637 | PASS |
| 2025-05-29 | 955 / 991 | 0.9637 | PASS |
| 2025-02-28 | 942 / 981 | 0.9602 | PASS |
| 2024-08-29 | 921 / 965 | 0.9544 | PASS |
| 2023-08-29 | 853 / 926 | 0.9212 | PASS |

Diagnostics (aligned tickers, positive EPS): pos_cur 545–644,
pos_prior 558–605, pos_growth 479–588 — diagnostic only.

## R0.3 Seam verification — verified

- `filings` table: **0 rows** → `acceptance_datetime` non-NULL = **0/0**
  — the TIMESTAMP branch never fires on current data;
  `price_availability_rule = CONSERVATIVE_DATE` governs universally
  (spec-measured 0/0 confirmed; timestamp branch demonstrated on
  fixtures only per R7).
- `build_ttm` filters only `filed <= as_of` (`periods.py:183`) — P3.2's
  own layer enforces `end_date <= D`; `build_ttm` unmodified.
- `_latest_fact` sorts by `filed` only; `_build_fiscal_quarters` drops
  accn/concept/form/component identity and collapses the
  quarterly-vs-YTD Q3 slot on a filed tie → **valuation-specific
  builder required** (R2) — confirmed empirically (AAPL fy2025 yields
  only 3 quarters under the existing helper vs 4 under the R2 rule).
- `insert_normalized_facts` is append-only INSERT — dispatch contract
  (R1) mandatory.
- `provider_symbol` nullable — NULL = same as canonical ticker (MF4).
- `store_ranking` infers DuckDB types from pandas dtypes — explicit
  DDL required (R5b).
- `diluted_shares` foreign-concept instant rows unchanged — frozen
  P1.0.

## R0.4 Currency/unit eligibility report — **PASS** (subgate)

**Price-currency subgate:** `market_prices.price_currency` = **USD on
all 3,024,422 rows / 1,133 tickers** (`source='yfinance'`,
`close_basis='RECONSTRUCTED_RAW'` on all rows). Per-row currency
evidence EXISTS → subgate **PASS**; no `SOURCE_INVARIANT` needed
(`price_currency_basis = "ROW"` path).

**Required-unit eligible ticker counts** (`filed <= D`, required unit —
USD for currency operands, USD/shares for `eps_diluted`):

| Metric | 2026-08-29 | 2023-08-29 |
|--------|-----------:|-----------:|
| cash (USD) | 1,114 | 1,049 |
| total_debt (USD) | 1,001 | 891 |
| revenue (USD) | 1,108 | 1,006 |
| net_income (USD) | 1,104 | 1,027 |
| operating_income (USD) | 1,096 | 1,024 |
| depreciation_amortization (USD) | 1,078 | 986 |
| operating_cash_flow (USD) | 1,108 | 1,049 |
| capital_expenditure (USD) | 1,018 | 956 |
| eps_diluted (USD/shares) | 1,088 | 1,027 |

(all eight anchors measured in the probe output; coverage declines
gradually with depth, as expected.)

**Foreign-currency presence** (would-be `INCOMPATIBLE_CURRENCY` under a
USD price row — operand exists, wrong currency): CNY ~7 tickers
(6 metrics + eps), EUR ~3–4, TWD ~2, CAD ~2, RUB/MXN/SGD/ILS/AFN ~1–2 —
consistent with ADR/foreign issuers in the universe.

**Dimensionally-invalid units** (legitimately absent →
`MISSING_DENOMINATOR`): `revenue`/`pure` (1), `cash`/`USD/shares` (1),
`total_debt`/`shares` (1).

## Verdict

| Gate | Result |
|------|--------|
| R0.1 coverage ≥90%/≥85% | **PASS** |
| R0.1 class-matching report | complete (6 CIKs / 7 conflicts / 83 ADR-proxy / map=0) |
| R0.2 PEG alignment ≥0.70 | **PASS** (0.9212–0.9731, strict availability) |
| R0.3 seam | verified; TIMESTAMP branch latent (0/0) |
| R0.4 price-currency subgate | **PASS** (per-row USD, all rows) |

**All hard gates PASS under the strict `filed < price_asof_date` rule → P3.2 implementation eligible under the approved
rev-12 (v7) spec at P3.1 commit `6a57702`, pending reviewer
confirmation of this R0 report.**
