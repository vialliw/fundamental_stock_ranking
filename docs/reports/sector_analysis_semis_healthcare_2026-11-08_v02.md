# Sector Deep-Dive v0.2: Semiconductors & Healthcare — Long/Short Candidates

**Date:** 2026-11-08 · **Source:** `ranking_2026-11-06.parquet` + `market_prices` 1-yr returns
**Thesis lenses (per user):**
- *Semis:* AI-boom price inflation since 2025 → market turning rational → **P/E compression at different speeds**; inflated+thin-margin names hit hardest.
- *Healthcare:* **stable FCF + profitability growth** as the long-side filter.

**Pricing basis:** scores computed on fundamentals filed ≤ cutoff; valuation prices are **2026-11-05** closes (1-day lag vs the 11-06 analysis date; 10 STALE-price tickers up to 84d lag excluded from valuation reads). All tickers `INSUFFICIENT_HISTORY` — momentum needs ≥4 quarterly observations (see §5). Valuation coverage partial. **Factor screen, not investment advice.**

---

## 1. Semiconductors — the de-rating map

1-yr price return vs P/E vs margins. The market has *already started* discriminating:

### Tier A — Already de-rated / never inflated (P/E compression mostly done)

| Ticker | 1y ret | P/E | FCF yld | Prof. score | Read |
|---|---|---|---|---|---|
| **QCOM** | −11.5% | 17.8 | **6.3%** | 68.8 | De-rated + cheap. The safest "value" long in the group. |
| **NVDA** | −12.0% | 27.5 | — | 73.8 | De-rated on macro fears but fundamentals elite. P/E already compressed to near-market. |
| **CRDO** | −37.8% | 44.4 | 1.9% | 80.9 | Crash already happened; still premium-priced but the +206% revenue is real. Watch, don't chase. |
| **NXPI** | +18.2% | 23.3 | 4.4% | 78.6 | Never inflated — profitable + reasonable multiple. |
| **LRCX** | +15.4% | 31.9 | 2.1% | **88.0** | Best-in-sector fundamentals, modest run-up. Core long. |
| **KLAC** | +7.0% | 35.1 | 2.2% | 72.6 | Barely moved in a year — but shareholder_quality 2.5 (watch). |

### Tier B — Inflated, but earnings-backed (compression slower/justified)

| Ticker | 1y ret | P/E | Read |
|---|---|---|---|
| **MU** | +180% | **14.7** | The thesis's counterexample: price tripled but so did earnings — P/E stayed *low*. Memory supercycle is real, not multiple expansion. Hold/long, not a short. |
| **TXN** | +75% | 42.0 | Solid but multiple expanded ahead of fundamentals; moderate compression risk. |
| **ADI** | +56% | 42.3 | Same pattern — real margins (49%) but multiple-rich. |

### Tier C — **THE VULNERABLE: inflated + thin/failing margins** ← primary shorts

| Ticker | 1y ret | P/E | Margin evidence | Read |
|---|---|---|---|---|
| **MXL** | **+184%** | n.m. | FCF margin **0.6%**, profit score 23 | The purest thesis short: price ~3×'d on hope, generates ~nothing. |
| **SLAB** | +73% | n.m. | FCF margin **−0.6%**, cash-gen 24.9 | Inflated AND cash-burning. |
| **STM** | +65% | n.m. | Rev **−11%**, profit score 23 | Inflated AND deteriorating. |
| **ASX** | +85% | n.m. | GM 21%, **ND/EBITDA 5.4x** | Inflated + leveraged + thin. |
| **INTC** | +32% | n.m. | Profitability **14.8**, FCF margin 5%, GM 33% | Largest-cap version: ran with the AI tide on ~zero fundamental support. Big-cap short leg. |
| **ALGM** | −7.4% | **351.8** | Profit score 24.4, FCF margin 14% | Extreme multiple + weak margins; de-rating started but far to fall. |
| **LSCC** | +35% | **383.3** | Profit 48.9 | Absurd multiple on decent-not-great fundamentals. |
| **ALAB** | −6.3% | 84.3 | 2 red flags, ND/EBITDA 2.8x | Multiple + leverage + flags; compression begun. |
| **MCHP** | +6.6% | 73.6 | Profit 39.0, ND/EBITDA 4.5x | Premium multiple + weak profitability + leverage — the best large-cap short profile. |
| **AMD** | +56% | 102.6 | Profit 56.2 | AI-multiple stock; real but thin FCF yield 1.3% — vulnerable on any multiple reset. |
| **ENTG** | +37% | 62.4 | ND/EBITDA 4.5x + 1 flag | Multiple + leverage. |
| **POWI** | −5% | 86.6 | Profit 39.2 | Same pattern, smaller. |

**AVGO caveat:** P/E 463 is an earnings-trough artifact (FCF margin 45%, GM 60% — real profitability); already −19%. Weak short despite the headline multiple.
**ARM caveat:** P/E 170 but GM 97.5%/profit 68.9 — quality inflation, not thin-margin inflation; lower-priority short.

**Semis verdict:** the "inflated + low-margin" screen isolates **MXL, SLAB, STM, ASX, ALGM, LSCC, ALAB, MCHP, ENTG** as the highest-conviction shorts (leverage flags sharpen MCHP/ASX/ENTG/ALAB). **INTC** is the liquid large-cap leg. Longs that survive a de-rating: **LRCX, NXPI, QCOM, MU, NVDA** (already-compressed or never-inflated).

### Suggested pairs (thesis-aligned)
- **De-rating spread:** long MU/QCOM vs short AMD/ALGM — same AI-trade exposure, cheap-vs-multiple.
- **Margin spread:** long LRCX (88 profit) vs short MCHP (39 profit + 4.5x lev) — quality-vs-leveraged-thinness.
- **Inflation spread:** long NXPI (never ran) vs short MXL (+184% on ~zero FCF) — pure multiple-vs-fundamentals.

---

## 2. Healthcare — stable FCF + profitability growth

Under the FCF-stability lens the group splits cleanly: compounders with persistent positive FCF margins vs cash-burning biotechs (whose "short" scores are worst but binary-risk worst too).

### Longs — FCF-stable compounders (FCF margin >0 sustained + profitability_score ≥60)

| Ticker | Rank | FCF margin | FCF yld | Profit | P/E | Read |
|---|---|---|---|---|---|---|
| **EXEL** | 29 | 48.7% | **6.9%** | 77.5 | 19.8 | Best value+stability: cheap, cash-generative, profitable. |
| **ZTS** | 130 | 24.7% | **6.8%** | 77.4 | 13.0 | Cheapest quality in sector; animal-health stability. |
| **RMD** | 17 | 29.2% | 4.8% | 79.8 | 22.7 | Net cash BS (84), consistent FCF. |
| **IDXX** | 20 | 27.4% | 2.4% | 89.0 | 46.4 | ROIC 61% — premium but the most durable profit engine. |
| **INCY** | 89 | 26.9% | — | 73.4 | 16.5 | Cheap pharma cash flow. |
| **DOCS** | 7 | 50.6% | — | 85.0 | 35.7 | FCF margin elite; GM 89%. |
| **VRTX** | 165 | 30.7% | 2.8% | 74.7 | 31.2 | Steady CF franchise. |
| **WST / STE / A** | 101/126/215 | 13-16% | 1.6-3.7% | ~60-70 | 30-49 | Device/diagnostics compounders. |
| **DXCM / EW** | 42/48 | ~22-29% | 2.5-4.4% | ~71-74 | 32-58 | Growth+FCF but multiple-rich — lower conviction. |

### Shorts — FCF deterioration / leverage stress

| Ticker | Rank | Evidence | Note |
|---|---|---|---|
| **XRAY** | 1110 | **ND/EBITDA 36.8x**, rev −1.4%, BS 24.8 | Leverage deterioration, best structural short. |
| **TFX** | 1111 | **ND/EBITDA 131.9x**, rev −11% | Same profile, worse magnitude. |
| **AMN** | 1061 | Profit 20.7, BS 28.6, 3.3x | Staffing margin compression. |
| **CNC** | 1056 | Profit **9.4**, FCF margin 5% | Managed-care squeeze; liquid short. |
| **MRNA** | 1098 | Rev −46%, FCF margin −74%, 2 flags | Cash-burn post-COVID; high-beta only. |
| Biotech tail (ZBIO/RCUS/AMLX/STOK/ARWR) | 1074-1112 | FCF margin −145%..−305%, 2-3 flags | **Still avoid as shorts** — binary catalysts dominate. |

### Suggested pairs
- **FCF-stability spread:** long EXEL/ZTS vs short CNC/AMN — cash-generative vs margin-compressed services.
- **Devices:** long IDXX/STE vs short XRAY/TFX — same industry, durable-vs-leveraged.

---

## 3. Cross-sector synthesis (v0.2)

- **Semis:** the de-rating is *in progress, not ahead of us* — the bottom decile of 1y returns already shows it (CRDO −38%, AVGO −19%, NVDA −12%). The remaining "inflated + thin" names (Tier C) are where compression is likeliest next; shorts should weight **leverage + zero-FCF** (MXL, SLAB, ASX, MCHP, ALGM, INTC) over raw P/E alone (AVGO's 463 is misleading).
- **Healthcare:** unchanged from v1 — FCF-stability is already the sector's own ranking principle; EXEL/ZTS/RMD/IDXX long, leveraged-deteriorating services short.
- **Regime note:** if the semis de-rating accelerates, the Tier-A longs also dip — the pairings, not the outright longs, are the cleaner expression.

## 4. Data notes (v0.2)

- **Price basis:** 2026-11-05 closes; `price_lag` median 1d; 10 STALE tickers excluded from valuation reasoning.
- **`INSUFFICIENT_HISTORY`:** every ticker's `momentum_observation_count=0` — momentum needs ≥4 point-in-time quarterly observations and history only began accumulating ~Oct-2026; quadrants/trends become meaningful ~mid-2027. Scores are static-quality only.
- **P3.9 registry now promoted to production** (2026-11-08): ~60 more market_caps will populate on the next rank run (incl. ASML, NVDA-leg cases) — v0.3 can tighten the valuation overlay.
- **Anomalies retained from v1:** OSCR fcf_margin 161.6, AZN gm 4.52, extreme negative FCF margins (denominator artifacts), HIMS cap=0 — directional only.
