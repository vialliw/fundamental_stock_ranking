# Sector Deep-Dive v0.3: Semiconductors & Healthcare — Long/Short Candidates

**Date:** 2026-11-08 · **Spec:** external-review executable spec v0.3 (ChatGPT) · **Source:** ranking_2026-11-06.parquet + market_prices (ref 2026-11-06)

**Method:** deterministic gates/tiers per spec; industry-relative returns replace absolute-1y as the inflation proxy; PIT-eligible FCF history for stability classes; pairs carry correlation/beta/hedge diagnostics. **Candidate discovery tool, not a validated strategy — not investment advice.**

---

## 0. Coverage & data audit

| Sector | Industry | N | DQ≥50 | Val | Ret | FCFhist≥3 | Special |
|---|---|---|---|---|---|---|---|
| HCARE | Biotechnology | 29 | 19 | 12 | 29 | 20 | 21 |
| HCARE | Diagnostics & Research | 13 | 13 | 11 | 13 | 13 | 0 |
| HCARE | Drug Manufacturers - General | 11 | 10 | 9 | 11 | 9 | 1 |
| HCARE | Drug Manufacturers - Specialty & Generic | 8 | 6 | 5 | 8 | 7 | 1 |
| HCARE | Health Information Services | 5 | 2 | 0 | 5 | 5 | 0 |
| HCARE | Healthcare Plans | 8 | 7 | 8 | 8 | 8 | 1 |
| HCARE | Medical Care Facilities | 11 | 8 | 10 | 11 | 10 | 1 |
| HCARE | Medical Devices | 14 | 13 | 11 | 14 | 14 | 0 |
| HCARE | Medical Distribution | 3 | 3 | 0 | 3 | 3 | 0 |
| HCARE | Medical Instruments & Supplies | 13 | 11 | 10 | 13 | 10 | 2 |
| SEMI | Semiconductor Equipment & Materials | 9 | 7 | 7 | 9 | 9 | 1 |
| SEMI | Semiconductors | 29 | 25 | 23 | 28 | 23 | 4 |

Exclusion ledger: **179 entries** ({'VALUATION_UNAVAILABLE': 47, 'RATIO_INVALID': 41, 'SPECIAL_CASE': 32, 'DQ_BELOW_50': 29, 'ESSENTIAL_EVIDENCE_MISSING': 19, 'ANOMALY': 8, 'SUSPECT': 2, 'STALE_PRICE': 1}) — see exclusion_ledger.csv.

## 1. Semiconductors — de-rating map (industry-relative)

*Inflation = 1y return ≥50% AND ≥20pp above industry equal-weight benchmark (extreme: ≥100% / ≥40pp). Multiple expansion is **unconfirmed** — no historical multiple snapshots (PRICE_RUNUP_ONLY carries judgment flags).*

### S-X — Exclusions / insufficient evidence (9)

| Ticker | 1y | IndEx | P/E | EV/E | FCFm | Prof | ND/E | Flags | InflClass |
|---|---|---|---|---|---|---|---|---|---|
| ARM | +9% | -34% | 178.6 | — | +20% | 69 | — | 0 | NO_INFLATION_EVIDENCE |
| NVDA | -4% | -47% | 28.3 | 27.3 | — | 74 | -0.0 | 0 | NO_INFLATION_EVIDENCE |
| ALAB | +5% | -38% | 89.5 | — | +25% | 78 | 2.8 | 0 | NO_INFLATION_EVIDENCE |
| QRVO | — | — | — | — | +18% | 53 | 0.6 | 0 | UNKNOWN |
| TER | +17% | -11% | 29.7 | — | — | 60 | — | 0 | NO_INFLATION_EVIDENCE |
| POWI | +3% | -39% | 89.7 | — | — | 39 | 0.6 | 0 | NO_INFLATION_EVIDENCE |
| Q | +18% | -10% | — | 21.9 | +21% | 53 | 2.4 | 0 | NO_INFLATION_EVIDENCE |
| TSM | +29% | -14% | — | — | — | 50 | — | 0 | NO_INFLATION_EVIDENCE |
| AMBQ | +36% | -7% | — | — | — | 20 | — | 0 | NO_INFLATION_EVIDENCE |

### S-C — **PRIMARY SHORT-RESEARCH POOL** — inflated + thin/failing margins (3)

| Ticker | 1y | IndEx | P/E | EV/E | FCFm | Prof | ND/E | Flags | InflClass |
|---|---|---|---|---|---|---|---|---|---|
| STM | +75% | +33% | — | — | — | 23 | -0.3 | 0 | PRICE_RUNUP_ONLY |
| SLAB | +71% | +28% | — | — | -1% | 27 | — | 1 | PRICE_RUNUP_ONLY |
| MXL | +224% | +181% | — | — | +1% | 23 | — | 0 | PRICE_RUNUP_ONLY |

### S-B — Inflated but earnings-backed (2)

| Ticker | 1y | IndEx | P/E | EV/E | FCFm | Prof | ND/E | Flags | InflClass |
|---|---|---|---|---|---|---|---|---|---|
| MU | +191% | +148% | 15.4 | 11.2 | +30% | 82 | 0.0 | 0 | EARNINGS_BACKED_RUNUP |
| TXN | +72% | +30% | 41.9 | 28.1 | +27% | 84 | 1.2 | 0 | EARNINGS_BACKED_RUNUP |

### S-A — Long-research pool — no inflation, quality, ≤ industry median (5)

| Ticker | 1y | IndEx | P/E | EV/E | FCFm | Prof | ND/E | Flags | InflClass |
|---|---|---|---|---|---|---|---|---|---|
| CRDO | -30% | -73% | 47.6 | — | +30% | 81 | — | 0 | NO_INFLATION_EVIDENCE |
| ADI | +56% | +13% | 42.6 | 33.7 | +36% | 68 | — | 0 | NO_INFLATION_EVIDENCE |
| MRVL | +52% | +9% | 48.9 | — | +20% | 65 | 1.5 | 0 | NO_INFLATION_EVIDENCE |
| NXPI | +20% | -23% | 23.6 | 15.1 | +22% | 79 | 1.7 | 0 | NO_INFLATION_EVIDENCE |
| QCOM | -6% | -49% | 18.8 | 15.4 | +24% | 69 | 0.8 | 0 | NO_INFLATION_EVIDENCE |

### S-D — Mixed / inconclusive (19)

| Ticker | 1y | IndEx | P/E | EV/E | FCFm | Prof | ND/E | Flags | InflClass |
|---|---|---|---|---|---|---|---|---|---|
| LRCX | +22% | -5% | 34.5 | 28.8 | +21% | 88 | -0.2 | 0 | NO_INFLATION_EVIDENCE |
| NVMI | -8% | -36% | — | — | +25% | 79 | -0.8 | 0 | NO_INFLATION_EVIDENCE |
| ASML | +37% | +10% | — | — | +34% | 80 | — | 0 | NO_INFLATION_EVIDENCE |
| AMAT | +39% | +11% | 28.5 | — | +18% | 77 | — | 0 | NO_INFLATION_EVIDENCE |
| AVGO | -18% | -60% | 467.0 | — | +45% | 61 | — | 0 | NO_INFLATION_EVIDENCE |
| AMD | +75% | +32% | 113.9 | — | +22% | 56 | — | 0 | PRICE_RUNUP_ONLY |
| MPWR | +20% | -23% | 72.9 | 58.2 | +18% | 74 | — | 0 | NO_INFLATION_EVIDENCE |
| MTSI | +41% | -2% | 66.9 | 60.0 | +18% | 67 | — | 0 | NO_INFLATION_EVIDENCE |
| LSCC | +66% | +23% | 410.6 | — | +32% | 49 | — | 0 | PRICE_RUNUP_ONLY |
| KLAC | +13% | -14% | 37.5 | — | +28% | 73 | — | 0 | NO_INFLATION_EVIDENCE |
| KLIC | +64% | +37% | 28.9 | — | +4% | 55 | — | 0 | PRICE_RUNUP_ONLY |
| ON | +26% | -16% | 39.1 | 17.6 | +24% | 45 | 0.6 | 0 | NO_INFLATION_EVIDENCE |
| SWKS | +16% | -27% | 42.6 | 20.3 | +11% | 39 | -1.1 | 0 | NO_INFLATION_EVIDENCE |
| ENTG | +45% | +18% | 64.0 | 32.1 | +17% | 52 | 4.5 | 1 | NO_INFLATION_EVIDENCE |
| ALGM | +3% | -40% | 369.8 | 46.7 | +14% | 24 | 1.3 | 0 | NO_INFLATION_EVIDENCE |
| MCHP | -2% | -44% | 66.2 | 25.0 | +18% | 39 | 4.5 | 1 | NO_INFLATION_EVIDENCE |
| ASX | +102% | +59% | — | — | — | 46 | 5.4 | 1 | PRICE_RUNUP_ONLY |
| LASR | +21% | -22% | — | — | +14% | 21 | — | 0 | NO_INFLATION_EVIDENCE |
| INTC | +47% | +4% | — | — | +5% | 15 | -8.4 | 0 | NO_INFLATION_EVIDENCE |


## 2. Healthcare — FCF stability lens

*FCF_STABLE requires ≥3 PIT annual FCF margins all >0 with latest within 5pp of earliest. Insufficient history = UNKNOWN, never UNSTABLE.*

### H-X — Special-case review (35)

| Ticker | 1y | IndEx | P/E | EV/E | FCFm | Prof | ND/E | Flags | InflClass |
|---|---|---|---|---|---|---|---|---|---|
| GRDN | +46% | +12% | 40.7 | 23.9 | +6% | 56 | -0.7 | 0 | NO_INFLATION_EVIDENCE |
| CHE | +21% | -13% | 25.1 | 16.6 | — | 62 | — | 0 | NO_INFLATION_EVIDENCE |
| RGEN | +19% | +0% | 235.7 | 67.9 | — | 38 | -0.2 | 0 | NO_INFLATION_EVIDENCE |
| JAZZ | +71% | -13% | 16.2 | — | +36% | 23 | -1597.4 | 0 | NO_INFLATION_EVIDENCE |
| ICUI | +35% | +16% | 53.0 | 15.3 | — | 40 | — | 0 | NO_INFLATION_EVIDENCE |
| CON | +123% | +89% | 27.1 | 14.9 | +12% | 67 | 3.2 | 1 | PRICE_RUNUP_ONLY |
| PFE | +28% | -24% | 38.7 | 15.8 | — | 48 | — | 0 | NO_INFLATION_EVIDENCE |
| VTRS | +92% | +71% | — | 12.3 | +13% | 43 | — | 0 | PRICE_RUNUP_ONLY |
| SYRE | +355% | +270% | — | — | — | 29 | -2.3 | 1 | PRICE_RUNUP_ONLY |
| CVS | +10% | -35% | 21.9 | 12.9 | — | 41 | — | 0 | NO_INFLATION_EVIDENCE |
| CGEM | +55% | -30% | — | — | — | 26 | -0.6 | 1 | NO_INFLATION_EVIDENCE |
| SRRK | +68% | -17% | — | — | — | 34 | — | 1 | NO_INFLATION_EVIDENCE |
| RVMD | +224% | +140% | — | — | — | 26 | 0.2 | 1 | PRICE_RUNUP_ONLY |
| EWTX | +159% | +75% | — | — | — | 35 | — | 1 | PRICE_RUNUP_ONLY |
| MLYS | -61% | -146% | — | — | — | 35 | — | 1 | NO_INFLATION_EVIDENCE |
| DYN | -14% | -98% | — | — | — | 27 | 1.6 | 1 | NO_INFLATION_EVIDENCE |
| TYRA | +43% | -42% | — | — | — | 27 | -0.8 | 1 | NO_INFLATION_EVIDENCE |
| PCVX | +58% | -26% | — | — | — | 28 | -1.1 | 1 | NO_INFLATION_EVIDENCE |
| BTSG | +105% | — | 36.3 | 24.5 | +3% | 37 | 4.4 | 1 | NO_INFLATION_EVIDENCE |
| TEM | -8% | — | — | — | -19% | 28 | 2.4 | 1 | NO_INFLATION_EVIDENCE |
| HTFL | +51% | — | — | — | -34% | 19 | 0.6 | 1 | NO_INFLATION_EVIDENCE |
| ARQT | +5% | -80% | 112.6 | — | +9% | 22 | 33.8 | 1 | NO_INFLATION_EVIDENCE |
| TARS | +1% | -84% | — | — | +10% | 15 | 1.8 | 0 | NO_INFLATION_EVIDENCE |
| CGON | +100% | +16% | — | — | -4591% | 11 | 0.1 | 1 | NO_INFLATION_EVIDENCE |
| CBLL | +126% | +105% | — | — | -56% | 18 | 0.6 | 1 | PRICE_RUNUP_ONLY |
| BIOA | -29% | -50% | — | — | -909% | 19 | — | 1 | NO_INFLATION_EVIDENCE |
| ZYME | +64% | -20% | — | — | -145% | 11 | 0.4 | 2 | NO_INFLATION_EVIDENCE |
| MDGL | -16% | -101% | — | — | -18% | 12 | -0.5 | 1 | NO_INFLATION_EVIDENCE |
| ZBIO | -7% | -92% | — | — | -22597% | 10 | 0.1 | 1 | NO_INFLATION_EVIDENCE |
| RCUS | -7% | -92% | — | — | -880% | 10 | 0.3 | 2 | NO_INFLATION_EVIDENCE |
| MRNA | +979% | +894% | — | — | -74% | 11 | 0.6 | 2 | PRICE_RUNUP_ONLY |
| AMLX | +123% | +102% | — | — | -30462% | 10 | 1.4 | 1 | PRICE_RUNUP_ONLY |
| FTRE | +84% | -1% | — | 43.8 | +7% | 13 | -3.5 | 0 | NO_INFLATION_EVIDENCE |
| STOK | +16% | -68% | — | — | -452% | 11 | -0.6 | 2 | NO_INFLATION_EVIDENCE |
| ARWR | +44% | -40% | — | — | -17% | 18 | — | 2 | NO_INFLATION_EVIDENCE |

### H-A — FCF-stable compounder pool (longs) (12)

| Ticker | 1y | IndEx | P/E | EV/E | FCFm | Prof | ND/E | Flags | InflClass |
|---|---|---|---|---|---|---|---|---|---|
| DOCS | -49% | — | 35.0 | — | +51% | 85 | 0.7 | 0 | NO_INFLATION_EVIDENCE |
| RMD | -3% | -22% | 22.3 | 15.7 | +29% | 80 | -0.5 | 0 | NO_INFLATION_EVIDENCE |
| IDXX | -6% | -32% | 46.7 | 33.2 | +27% | 89 | 0.2 | 0 | NO_INFLATION_EVIDENCE |
| EXEL | +72% | -12% | 20.0 | 17.0 | +49% | 78 | — | 0 | NO_INFLATION_EVIDENCE |
| DXCM | +34% | +13% | 30.0 | — | +29% | 74 | — | 0 | NO_INFLATION_EVIDENCE |
| EW | +23% | +2% | 58.6 | — | +22% | 71 | — | 0 | NO_INFLATION_EVIDENCE |
| WST | +41% | +23% | 49.8 | 32.4 | +13% | 70 | -0.7 | 0 | NO_INFLATION_EVIDENCE |
| REGN | +41% | -43% | 21.6 | 21.2 | +25% | 70 | — | 0 | NO_INFLATION_EVIDENCE |
| ZTS | -33% | -54% | 12.5 | 8.3 | +25% | 77 | — | 0 | NO_INFLATION_EVIDENCE |
| ILMN | +74% | +48% | 39.0 | — | +21% | 72 | — | 0 | EARNINGS_BACKED_RUNUP |
| A | +20% | -6% | 34.9 | 27.6 | +15% | 66 | 0.7 | 0 | NO_INFLATION_EVIDENCE |
| JNJ | +52% | +0% | 31.6 | — | +23% | 65 | — | 0 | NO_INFLATION_EVIDENCE |

### H-B — Positive FCF, quality, stability unproven (2)

| Ticker | 1y | IndEx | P/E | EV/E | FCFm | Prof | ND/E | Flags | InflClass |
|---|---|---|---|---|---|---|---|---|---|
| LLY | +47% | -5% | 47.7 | — | +35% | 72 | — | 0 | NO_INFLATION_EVIDENCE |
| INCY | +13% | -71% | 16.7 | 23.2 | +27% | 73 | — | 0 | NO_INFLATION_EVIDENCE |

### H-C — **SHORT-RESEARCH POOL** — FCF deteriorating + leverage/weak profit (6)

| Ticker | 1y | IndEx | P/E | EV/E | FCFm | Prof | ND/E | Flags | InflClass |
|---|---|---|---|---|---|---|---|---|---|
| ABBV | +38% | -13% | 81.6 | 32.5 | +30% | 47 | 3.3 | 0 | NO_INFLATION_EVIDENCE |
| BAX | +44% | +25% | — | 30.4 | +6% | 26 | 4.6 | 1 | NO_INFLATION_EVIDENCE |
| MOH | +40% | -5% | — | 20.4 | +1% | 37 | — | 0 | NO_INFLATION_EVIDENCE |
| NVCR | +14% | -6% | — | — | -4% | 26 | — | 1 | NO_INFLATION_EVIDENCE |
| XRAY | -24% | -43% | — | 100.6 | — | 18 | 36.8 | 1 | NO_INFLATION_EVIDENCE |
| TFX | +22% | +4% | — | 46.2 | +7% | 12 | 131.9 | 1 | NO_INFLATION_EVIDENCE |

### H-D — Mixed / inconclusive (60)

| Ticker | 1y | IndEx | P/E | EV/E | FCFm | Prof | ND/E | Flags | InflClass |
|---|---|---|---|---|---|---|---|---|---|
| ISRG | -17% | -36% | 51.0 | — | — | 80 | -0.8 | 0 | NO_INFLATION_EVIDENCE |
| OSCR | +80% | +35% | 17.2 | 8.8 | +16156% | 71 | -3.1 | 0 | EARNINGS_BACKED_RUNUP |
| RIGL | +5% | -80% | 2.3 | 8.1 | +26% | 83 | 0.1 | 0 | NO_INFLATION_EVIDENCE |
| KRYS | +51% | -34% | 36.9 | — | +60% | 75 | — | 0 | NO_INFLATION_EVIDENCE |
| STE | +5% | -16% | 30.6 | 15.8 | +16% | 59 | — | 0 | NO_INFLATION_EVIDENCE |
| VRTX | +31% | -53% | 31.5 | — | +31% | 75 | — | 0 | NO_INFLATION_EVIDENCE |
| AMGN | +48% | -4% | 28.5 | 18.2 | +27% | 78 | 2.8 | 1 | NO_INFLATION_EVIDENCE |
| AZN | +16% | -36% | — | — | — | 69 | -6.8 | 0 | NO_INFLATION_EVIDENCE |
| BSX | -57% | -78% | — | 11.9 | +17% | 59 | — | 0 | NO_INFLATION_EVIDENCE |
| SYK | -8% | -29% | 33.5 | — | +19% | 54 | — | 0 | NO_INFLATION_EVIDENCE |
| TECH | +22% | -62% | 104.0 | 44.8 | +22% | 61 | 0.6 | 0 | NO_INFLATION_EVIDENCE |
| DHR | +9% | -16% | 40.4 | — | +23% | 56 | — | 0 | NO_INFLATION_EVIDENCE |
| ALGN | +21% | +2% | 28.5 | 13.3 | +15% | 58 | — | 0 | NO_INFLATION_EVIDENCE |
| ZBH | +22% | +1% | 25.0 | 9.0 | +18% | 49 | 0.2 | 0 | NO_INFLATION_EVIDENCE |
| SHC | +1% | -24% | 27.9 | — | +9% | 62 | 4.7 | 1 | NO_INFLATION_EVIDENCE |
| HCA | +5% | -28% | 16.2 | — | +11% | 47 | — | 0 | NO_INFLATION_EVIDENCE |
| IQV | +29% | +4% | 32.8 | 16.1 | +13% | 52 | — | 0 | NO_INFLATION_EVIDENCE |
| MTD | +20% | -6% | 38.1 | — | +20% | 55 | — | 0 | NO_INFLATION_EVIDENCE |
| UHS | -14% | -48% | 7.6 | — | +5% | 60 | 2.3 | 0 | NO_INFLATION_EVIDENCE |
| BIIB | +62% | +10% | 26.7 | — | +24% | 61 | — | 0 | NO_INFLATION_EVIDENCE |
| PCRX | +67% | +45% | 99.2 | 15.3 | +25% | 26 | 1.8 | 0 | PRICE_RUNUP_ONLY |
| HAE | +136% | +116% | 56.7 | 23.7 | +20% | 51 | 3.7 | 0 | PRICE_RUNUP_ONLY |
| ACAD | -5% | -89% | 9.6 | — | +13% | 51 | 4.6 | 1 | NO_INFLATION_EVIDENCE |
| PBH | -28% | -49% | 11.8 | 9.1 | +23% | 63 | 2.7 | 0 | NO_INFLATION_EVIDENCE |
| ADUS | +4% | -30% | 22.0 | 13.9 | +11% | 46 | — | 0 | NO_INFLATION_EVIDENCE |
| BMY | +40% | -12% | 13.7 | — | +23% | 67 | — | 1 | NO_INFLATION_EVIDENCE |
| EHC | +20% | -14% | 21.8 | — | +2% | 60 | — | 0 | NO_INFLATION_EVIDENCE |
| DVA | +58% | +24% | 14.4 | — | +12% | 42 | — | 0 | PRICE_RUNUP_ONLY |
| DGX | +46% | +20% | 26.6 | 15.0 | +12% | 58 | 2.3 | 0 | NO_INFLATION_EVIDENCE |
| MRK | +79% | +27% | 114.1 | — | +24% | 40 | — | 0 | PRICE_RUNUP_ONLY |
| NVST | +25% | +6% | 42.6 | 11.2 | +9% | 35 | 0.7 | 0 | NO_INFLATION_EVIDENCE |
| WAT | +23% | -3% | 270.6 | — | +10% | 34 | 2.5 | 0 | NO_INFLATION_EVIDENCE |
| ABT | -10% | -30% | 30.5 | 21.5 | +17% | 58 | 0.5 | 0 | NO_INFLATION_EVIDENCE |
| TMO | +23% | -3% | 36.9 | — | +16% | 58 | 3.8 | 0 | NO_INFLATION_EVIDENCE |
| LH | +48% | +22% | 29.7 | 16.3 | +8% | 48 | — | 0 | NO_INFLATION_EVIDENCE |
| UNH | +23% | -22% | 25.1 | 12.7 | +5% | 46 | -0.6 | 0 | NO_INFLATION_EVIDENCE |
| WRBY | +34% | +15% | 372.5 | — | +2% | 30 | -5.3 | 0 | NO_INFLATION_EVIDENCE |
| MCK | +26% | — | 26.9 | — | +1% | 34 | 0.4 | 0 | NO_INFLATION_EVIDENCE |
| MDT | +16% | -4% | 27.1 | 16.4 | +15% | 54 | 2.6 | 0 | NO_INFLATION_EVIDENCE |
| CRL | +101% | +76% | — | 45.2 | +11% | 38 | — | 0 | PRICE_RUNUP_ONLY |
| COO | -9% | -28% | 51.6 | 15.7 | +14% | 43 | 2.6 | 0 | NO_INFLATION_EVIDENCE |
| CNMD | +16% | -5% | 24.1 | — | +11% | 48 | — | 0 | NO_INFLATION_EVIDENCE |
| HSIC | +19% | — | 23.8 | 10.5 | +4% | 40 | — | 0 | NO_INFLATION_EVIDENCE |
| BDX | +57% | +38% | 61.3 | 12.1 | +10% | 39 | 0.2 | 0 | PRICE_RUNUP_ONLY |
| CI | +16% | -29% | 12.6 | 7.9 | +3% | 45 | 1.8 | 0 | NO_INFLATION_EVIDENCE |
| USPH | +16% | -18% | 46.1 | 16.0 | +8% | 38 | — | 0 | NO_INFLATION_EVIDENCE |
| OPCH | +17% | -17% | 24.1 | 15.0 | +4% | 45 | 2.4 | 0 | NO_INFLATION_EVIDENCE |
| ELAN | +19% | -2% | — | 30.3 | +7% | 28 | 4.0 | 1 | NO_INFLATION_EVIDENCE |
| HUM | +65% | +21% | 46.1 | — | +1% | 48 | — | 0 | PRICE_RUNUP_ONLY |
| GILD | +40% | -12% | — | — | +44% | 23 | — | 0 | NO_INFLATION_EVIDENCE |
| BIO | +23% | +2% | — | — | +14% | 29 | 1.6 | 0 | NO_INFLATION_EVIDENCE |
| ELV | +36% | -9% | 18.6 | — | +3% | 46 | 3.0 | 0 | NO_INFLATION_EVIDENCE |
| CAH | +39% | — | 38.0 | — | +2% | 22 | — | 0 | NO_INFLATION_EVIDENCE |
| OGN | +119% | +67% | 17.4 | 17.0 | +9% | 59 | 7.9 | 1 | PRICE_RUNUP_ONLY |
| IRTC | -50% | -71% | — | — | +5% | 29 | — | 0 | NO_INFLATION_EVIDENCE |
| SDGR | +51% | — | — | — | -57% | 16 | 0.4 | 1 | NO_INFLATION_EVIDENCE |
| HIMS | -41% | -62% | — | — | +3% | 29 | — | 0 | NO_INFLATION_EVIDENCE |
| WGS | -54% | -80% | — | — | -17% | 20 | 0.8 | 1 | NO_INFLATION_EVIDENCE |
| CNC | +89% | +44% | — | — | +5% | 9 | 0.1 | 0 | PRICE_RUNUP_ONLY |
| AMN | +75% | +42% | 13.4 | 5.2 | +13% | 21 | 3.3 | 0 | PRICE_RUNUP_ONLY |


## 3. Candidate screen (all gates applied)

Sorted deterministically (tier → confidence-adj score → DQ → ticker). `candidate_score` is NULL by spec until calibrated. ALL rows TRADABILITY_UNVERIFIED (no borrow/locate data).

### LONG (4)

| Ticker | Tier | 1y | P/E | FCFm | Prof | Supporting | Contradicting |
|---|---|---|---|---|---|---|---|
| ADI | S-A | +56% | 42.6 | +36% | 68 | FCF margin 36%; P/E 42.6 < industry median | multiple-rich vs sector |
| DOCS | H-A | -49% | 35.0 | +51% | 85 | profit 85; FCF margin 51% | — |
| DXCM | H-A | +34% | 30.0 | +29% | 74 | profit 74; FCF margin 29%; P/E 30.0 < industry median | — |
| EXEL | H-A | +72% | 20.0 | +49% | 78 | profit 78; FCF margin 49%; P/E 20.0 < industry median | — |

### SHORT (7)

| Ticker | Tier | 1y | P/E | FCFm | Prof | Supporting | Contradicting |
|---|---|---|---|---|---|---|---|
| MXL | S-C | +224% | — | +1% | 23 | 1y +224%; failing margin | FCF still positive |
| SLAB | S-C | +71% | — | -1% | 27 | 1y +71%; failing margin | — |
| STM | S-C | +75% | — | — | 23 | 1y +75%; thin margin | — |
| TFX | H-C | +22% | — | +7% | 12 | failing margin; ND/EBITDA 131.9x | FCF still positive |
| XRAY | H-C | -24% | — | — | 18 | failing margin; ND/EBITDA 36.8x | — |
| BAX | H-C | +44% | — | +6% | 26 | thin margin; ND/EBITDA 4.6x | FCF still positive |
| ABBV | H-C | +38% | 81.6 | +30% | 47 | ND/EBITDA 3.3x | FCF still positive |

**FUNDAMENTAL_WEAKNESS_ONLY (not valuation shorts):** NVCR

## 4. Pair proposals

Published shortlist (max 3, correlation ≥ 0.4 hedge floor):

| Pair | Match | Thesis | ProfGap | FCFgap | RetSprd | Corr | βL/βS | Hedge |
|---|---|---|---|---|---|---|---|---|
| ADI/STM | subindustry | profitability spread | 45 | +36.1pp | -19% | 0.73 | 1.21/1.79 | 0.68 |
| ADI/MXL | subindustry | FCF spread | 45 | +35.5pp | -168% | 0.46 | 1.21/2.84 | 0.43 |

All 28 evaluated combinations + rejection reasons → pair_candidates.csv. Correlation floor is a heuristic, not cointegration; borrow/locate UNVERIFIED for every pair.

## 5. External review interpretation (ChatGPT)

Verdict on this output: **CONDITIONAL PASS** — candidate discovery is useful; the strongest output is the relative fundamental comparison, not the proposed short trades. (Full review: `rev/fsr_sector_report_v2_advices.md`.)

| Research purpose | Priority names | Confidence |
|---|---|---|
| Semiconductor quality/value | QCOM, NXPI, ADI | Moderate |
| Semiconductor earnings-backed strength | MU, TXN | Moderate |
| Semiconductor short hypotheses | MXL, SLAB | Low–moderate |
| Healthcare quality | RMD, EXEL, DXCM | Moderate |
| Healthcare quality/price divergence | DOCS, ZTS | Moderate, pending price/valuation audit |
| Healthcare deterioration | BAX | Low–moderate |
| Relative-quality pair | ADI/STM | Research only |

**Contested evidence (review-required, not directional):** ABBV (weakness may reflect historical FCF path, not current cash failure — reconcile before short treatment); MOH (insurer cash flows need sector-specific rules); XRAY/TFX (ND/EBITDA denominators may be near-zero EBITDA — see nde_status); OSCR (FCF margin anomaly — quarantined via accounting_anomaly).

Must-fix for v0.4 (her priority order): **P0** ratio integrity — numerator/denominator/status columns (pe_status, nde_status, fcf_margin_status added here); **P0** candidate-gate traceability (candidate_gate_trace.csv); **P1** FCF stability provenance (fcf_history_evidence.csv); **P1** return reconstruction audit for extreme returns (MRNA +979%, BSX −57%, DOCS −49% flagged for price-basis validation); **P2** sector-specific economic rules.

## 6. Data notes & caveats

- CONFIRMED_MULTIPLE_EXPANSION unreachable: no historical multiple snapshots -> PRICE_RUNUP_ONLY carries judgment_required
- industry valuation medians: governed parquet medians used where present; else report-cohort medians (n>=8) tagged COHORT
- no borrow/locate data -> all candidates TRADABILITY_UNVERIFIED
- no event calendar -> pair event_risk UNKNOWN
- universe survivorship: current ~1125 names only; no historical performance claims
- scores static-quality only (INSUFFICIENT_HISTORY, momentum n<4)
- Scores are static-quality only: every ticker INSUFFICIENT_HISTORY (momentum needs ≥4 PIT quarterly observations); no trend overlay.
- Price basis: yfinance adj_close|split_adj_close|close coalesce; ref date 2026-11-06; STALE tickers excluded from valuation conclusions.
- Known anomalies retained as directional only (e.g., extreme negative FCF margins = denominator artifacts).

*Artifacts: `B:\projects\fundamental_stock_ranking\data\output\sector_report_v03_2026-11-06` — sector_inventory.parquet, sector_coverage.csv, exclusion_ledger.csv, candidate_screen.csv, pair_candidates.csv, candidate_gate_trace.csv, fcf_history_evidence.csv, report_manifest.json.*