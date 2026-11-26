# Long/Short candidate report — 2026-11-26
_Source: `ranking_2026-11-26.parquet` — 1125 tickers; DQ gate 50; industries with n>=3_

### How to read this report
- **comp / adj / rank** — fundamentals composite (SEC-filings driven, quarterly cadence). A price move does NOT change these — a candidate that rockets stays STRONG; check `val` before entry.
- **val** — valuation_score 0–100, higher = cheaper. Telemetry only (not in composite; pre-OD4 gate) — the price-sensitive escape valve.
  - LONG val <20 → expensive entry (annotated below)
  - SHORT val >70 → possible value trap (annotated)
- **flags** — NEGATIVE_FCF / DILUTION / HIGH_LEVERAGE / COLLAPSING_REVENUE
- **Tiers** — STRONG long = GOOD + DQ≥70 + adj≥60; STRONG short = HIGH_RISK or flagged WEAK + comp≤40; one-sided signals reported deliberately per the asymmetric rule.

## IDEAL pairs (STRONG long vs STRONG short, same industry): 15

### Software - Infrastructure (n=44)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CHKP | 3 | 72.4 | 72.3 | 85 | GOOD | n/a | - |
| SHORT | CORZ | 1056 | 36.4 | 29.4 | 65 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Strong profitability; Low debt; Share buybacks; High ROIC; Strong Profitability (score 83.2)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 61.2); Weak Profitability (score 26.3); Weak Cash Generation (score 21.3)

### Software - Application (n=45)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | DUOL | 7 | 70.7 | 70.7 | 90 | GOOD | 94 | - |
| SHORT | STRC | 1084 | 34.3 | 34.3 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Strong profitability; Low debt; High ROIC; Strong Growth (score 71.1); Strong Profitability (score 82.8)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 48.6); Weak Profitability (score 19.0); Weak Cash Generation (score 24.5)

### Medical Instruments & Supplies (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RMD | 13 | 69.4 | 69.4 | 95 | GOOD | 57 | - |
| SHORT | TFX | 1111 | 30.9 | 30.9 | 85 | HIGH_RISK | 21 | HIGH_LEVERAGE |
- long: Low debt; Share buybacks; Strong Profitability (score 79.8); Strong Balance Sheet (score 84.3); Strong Stability (score 88.7)
- short: High leverage; Weak Growth (score 38.1); Weak Profitability (score 11.6); Weak Cash Generation (score 30.5); Weak Balance Sheet (score 36.2)

### Diagnostics & Research (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | IDXX | 20 | 68.1 | 68.1 | 90 | GOOD | 16 | - |
| SHORT | WGS | 1030 | 37.9 | 37.9 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- val 16 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- long: Strong profitability; Low debt; Share buybacks; High ROIC; Strong Profitability (score 89.0)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 57.4); Weak Profitability (score 19.8); Weak Cash Generation (score 25.2)

### Semiconductors (n=25)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MU | 32 | 66.3 | 66.3 | 90 | GOOD | 83 | - |
| SHORT | INTC | 1093 | 33.5 | 33.5 | 85 | WEAK | 41 | DILUTION |
- long: High revenue growth; Strong profitability; Low debt; High ROIC; Strong Growth (score 73.8)
- short: Share dilution; Moderate Growth (score 52.7); Weak Profitability (score 14.9); Weak Cash Generation (score 28.8); Moderate Balance Sheet (score 55.3)

### Biotechnology (n=19)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RIGL | 43 | 64.4 | 64.4 | 85 | GOOD | 82 | DILUTION |
| SHORT | ARWR | 1112 | 30.5 | 22.7 | 60 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION; COLLAPSING_REVENUE |
- long: Strong profitability; Low debt; High ROIC; Strong Profitability (score 82.8); Strong Balance Sheet (score 74.0)
- short: Negative free cash flow; Share dilution; Collapsing revenue; Weak Growth (score 38.1); Weak Profitability (score 18.4)

### Computer Hardware (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WDC | 44 | 64.4 | 64.4 | 95 | GOOD | 71 | DILUTION |
| SHORT | QBTS | 1075 | 34.9 | 22.4 | 52 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION; COLLAPSING_REVENUE |
- long: High revenue growth; Strong profitability; Low debt; High ROIC; Strong Profitability (score 89.2)
- short: Negative free cash flow; Share dilution; Collapsing revenue; Weak Growth (score 38.1); Weak Profitability (score 26.9)

### Electrical Equipment & Parts (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | VRT | 48 | 64.2 | 64.2 | 85 | GOOD | n/a | - |
| SHORT | BE | 1015 | 39.0 | 39.0 | 85 | HIGH_RISK | n/a | HIGH_LEVERAGE; DILUTION |
- long: High ROIC; Strong Growth (score 70.0); Strong Profitability (score 74.8); TOP 5% bucket
- short: High leverage; Share dilution; Moderate Growth (score 60.9); Weak Profitability (score 18.3); Weak Cash Generation (score 36.4)

### Specialty Chemicals (n=17)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WDFC | 53 | 63.7 | 63.7 | 90 | GOOD | 24 | - |
| SHORT | WLK | 1120 | 28.0 | 28.0 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 77.0); Strong Balance Sheet (score 70.3)
- short: Negative free cash flow; High leverage; Moderate Growth (score 42.5); Weak Profitability (score 10.1); Weak Cash Generation (score 23.6)

### Capital Markets (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | VIRT | 63 | 63.1 | 63.1 | 80 | GOOD | n/a | - |
| SHORT | CLSK | 1100 | 32.6 | 32.6 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Share buybacks; High ROIC; Strong Profitability (score 75.4); Strong Shareholder Quality (score 76.1); TOP 10% bucket
- short: Negative free cash flow; Share dilution; Moderate Growth (score 43.0); Weak Profitability (score 12.5); Weak Cash Generation (score 25.8)

### Information Technology Services (n=16)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ACN | 71 | 62.6 | 62.6 | 85 | GOOD | n/a | - |
| SHORT | CIFR | 1119 | 28.2 | 28.2 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE; DILUTION |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 71.5); Strong Balance Sheet (score 74.2)
- short: Negative free cash flow; High leverage; Share dilution; Weak Growth (score 39.1); Weak Profitability (score 12.5)

### Oil & Gas Equipment & Services (n=30)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FTI | 74 | 62.6 | 62.6 | 85 | GOOD | 38 | - |
| SHORT | ACDC | 1125 | 24.2 | 19.3 | 64 | HIGH_RISK | 38 | NEGATIVE_FCF; HIGH_LEVERAGE; DILUTION |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 72.5); Strong Shareholder Quality (score 87.1)
- short: Negative free cash flow; High leverage; Share dilution; Weak Growth (score 38.1); Weak Profitability (score 13.8)

### Aerospace & Defense (n=14)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | HWM | 78 | 62.3 | 62.3 | 85 | GOOD | 31 | - |
| SHORT | PL | 1001 | 39.5 | 39.5 | 85 | HIGH_RISK | n/a | HIGH_LEVERAGE; DILUTION |
- long: Share buybacks; High ROIC; Strong Profitability (score 79.1); TOP 10% bucket
- short: High leverage; Share dilution; Moderate Growth (score 59.8); Weak Profitability (score 14.6); Weak Cash Generation (score 39.6)

### Unknown (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WBS | 96 | 61.5 | 61.5 | 80 | GOOD | n/a | - |
| SHORT | CRNX | 1072 | 35.1 | 35.1 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Low debt; Share buybacks; Strong Shareholder Quality (score 76.9); TOP 10% bucket
- short: Negative free cash flow; Share dilution; Moderate Growth (score 61.9); Weak Profitability (score 10.9); Weak Cash Generation (score 25.0)

### Medical Devices (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | STE | 113 | 60.7 | 60.7 | 80 | GOOD | 34 | - |
| SHORT | NVCR | 1044 | 37.1 | 30.1 | 65 | HIGH_RISK | n/a | NEGATIVE_FCF |
- long: Low debt; Share buybacks; TOP 10% bucket
- short: Negative free cash flow; Moderate Growth (score 53.1); Weak Profitability (score 26.3); Weak Cash Generation (score 24.8); Moderate Balance Sheet (score 57.7)

## STRONG longs, FAIR counterparty (report anyway)

### Gold (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | NEM | 2 | 72.4 | 72.4 | 85 | GOOD | n/a | - |
| SHORT (NONE) | SSRM | 492 | 51.4 | 38.3 | 60 | WATCH | n/a | DILUTION |

### Semiconductor Equipment & Materials (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | LRCX | 5 | 71.6 | 71.6 | 95 | GOOD | 26 | - |
| SHORT (NONE) | ENTG | 615 | 49.5 | 46.4 | 75 | HIGH_RISK | 43 | HIGH_LEVERAGE |

### Advertising Agencies (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | APP | 10 | 70.0 | 70.0 | 85 | GOOD | n/a | - |
| SHORT (NONE) | OMC | 536 | 50.7 | 41.0 | 65 | WATCH | n/a | - |

### Internet Content & Information (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CARG | 12 | 69.9 | 69.9 | 90 | GOOD | 53 | - |
| SHORT (FAIR) | SSTK | 1090 | 33.7 | 27.2 | 65 | WEAK | n/a | - |

### Beverages - Non-Alcoholic (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MNST | 18 | 68.2 | 68.2 | 85 | GOOD | 9 | - |
| SHORT (NONE) | PEP | 630 | 49.3 | 49.3 | 90 | HIGH_RISK | 75 | HIGH_LEVERAGE |
- val 9 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- val 75 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Healthcare Plans (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | OSCR | 36 | 65.8 | 65.8 | 80 | GOOD | 66 | - |
| SHORT (FAIR) | CNC | 1054 | 36.4 | 36.4 | 85 | WEAK | 81 | - |
- val 81 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Education & Training Services (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | LRN | 37 | 65.0 | 65.0 | 90 | GOOD | n/a | - |
| SHORT (NONE) | STRA | 458 | 51.9 | 42.0 | 65 | WATCH | n/a | - |

### Credit Services (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FCFS | 38 | 64.9 | 64.9 | 90 | GOOD | 25 | - |
| SHORT (NONE) | SOFI | 978 | 40.3 | 24.9 | 50 | HIGH_RISK | 15 | NEGATIVE_FCF; DILUTION |

### Oil & Gas E&P (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | TPL | 41 | 64.6 | 64.6 | 85 | GOOD | n/a | DILUTION |
| SHORT (FAIR) | TALO | 1023 | 38.4 | 38.5 | 80 | WEAK | 81 | - |
- val 81 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Banks - Regional (n=27)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RBB | 45 | 64.4 | 64.4 | 80 | GOOD | 61 | - |
| SHORT (NONE) | IBOC | 958 | 40.9 | 40.9 | 80 | HIGH_RISK | 57 | COLLAPSING_REVENUE |

### Electronic Components (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | OLED | 59 | 63.3 | 63.3 | 90 | GOOD | 75 | - |
| SHORT (FAIR) | MEI | 1104 | 32.5 | 32.5 | 90 | WEAK | 65 | - |

### Restaurants (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CMG | 61 | 63.2 | 63.2 | 85 | GOOD | 26 | - |
| SHORT (FAIR) | CBRL | 1003 | 39.4 | 31.9 | 65 | WEAK | 37 | - |

### Financial Data & Stock Exchanges (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MCO | 69 | 62.8 | 62.8 | 85 | GOOD | 39 | - |
| SHORT (FAIR) | COIN | 668 | 48.6 | 48.6 | 85 | WEAK | n/a | DILUTION |

### Specialty Retail (n=27)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ULTA | 72 | 62.6 | 62.6 | 90 | GOOD | 21 | - |
| SHORT (FAIR) | WOOF | 1116 | 28.8 | 28.8 | 85 | WEAK | n/a | - |

### Asset Management (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | DBRG | 79 | 62.3 | 62.2 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | BEN | 864 | 44.2 | 35.8 | 65 | WEAK | 67 | - |

### Scientific & Technical Instruments (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | GRMN | 84 | 62.0 | 62.0 | 90 | GOOD | 24 | - |
| SHORT (FAIR) | TRMB | 944 | 41.6 | 41.6 | 90 | WEAK | 73 | - |
- val 73 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Apparel Retail (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ROST | 98 | 61.3 | 61.3 | 80 | GOOD | 17 | - |
| SHORT (FAIR) | GAP | 742 | 47.3 | 41.3 | 70 | WEAK | 78 | - |
- val 17 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- val 78 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Tools & Accessories (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | SNA | 105 | 60.9 | 60.9 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | SWK | 925 | 42.4 | 42.4 | 85 | WEAK | n/a | - |

### Insurance - Specialty (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ITIC | 108 | 60.7 | 60.7 | 80 | GOOD | n/a | - |
| SHORT (NONE) | FNF | 307 | 54.8 | 51.3 | 75 | WATCH | n/a | - |

### Internet Retail (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | AMZN | 114 | 60.7 | 60.7 | 85 | GOOD | 61 | - |
| SHORT (NONE) | JD | 879 | 43.6 | 32.5 | 60 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### REIT - Office (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | HIW | 120 | 60.6 | 60.6 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | ARE | 994 | 39.7 | 27.1 | 55 | WEAK | n/a | - |

## STRONG shorts, FAIR counterparty (report anyway)

### Entertainment (n=12)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | WBD | 1124 | 26.3 | 26.3 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | MSGE | 60 | 63.3 | 56.8 | 72 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### Telecom Services (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | SHEN | 1122 | 26.8 | 26.8 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (FAIR) | TMUS | 377 | 53.2 | 53.2 | 85 | WATCH | 27 | - |

### Trucking (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | ULH | 1118 | 28.3 | 28.3 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | SAIA | 461 | 51.9 | 51.9 | 85 | WATCH | n/a | - |

### Agricultural Inputs (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | FMC | 1117 | 28.6 | 28.6 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF |
| LONG (FAIR) | CTVA | 167 | 59.0 | 59.0 | 80 | WATCH | n/a | - |

### Furnishings, Fixtures & Appliances (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | WHR | 1115 | 29.9 | 29.9 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (FAIR) | TILE | 255 | 56.2 | 56.2 | 90 | WATCH | n/a | - |

### Drug Manufacturers - Specialty & Generic (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | AMLX | 1102 | 32.6 | 24.3 | 60 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
| LONG (FAIR) | PBH | 445 | 52.2 | 52.2 | 90 | WATCH | 73 | - |

### Airlines (n=5)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | ALK | 1101 | 32.6 | 28.5 | 70 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (NONE) | DAL | 649 | 48.9 | 48.9 | 85 | WEAK | n/a | - |

### Industrial Distribution (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | QXO | 1066 | 35.4 | 28.7 | 65 | WEAK | n/a | DILUTION |
| LONG (FAIR) | FAST | 190 | 57.9 | 57.9 | 90 | WATCH | 14 | DILUTION |
- val 14 — **expensive entry** (likely already ran up; fundamentals score is price-blind)

### Resorts & Casinos (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | CZR | 1061 | 36.0 | 36.0 | 80 | HIGH_RISK | 47 | HIGH_LEVERAGE |
| LONG (NONE) | LVS | 100 | 61.1 | 49.5 | 65 | GOOD | 70 | - |

### REIT - Hotel & Motel (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | PEB | 1057 | 36.3 | 34.0 | 75 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | HST | 235 | 56.7 | 53.1 | 75 | WATCH | n/a | - |

### Insurance Brokers (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | BWIN | 1053 | 36.5 | 24.9 | 55 | WEAK | n/a | DILUTION |
| LONG (FAIR) | AON | 438 | 52.2 | 52.2 | 85 | WATCH | 36 | - |

### Auto & Truck Dealerships (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | KMX | 1051 | 36.6 | 36.6 | 90 | HIGH_RISK | 6 | HIGH_LEVERAGE |
| LONG (FAIR) | OPLN | 275 | 55.4 | 51.9 | 75 | WATCH | 11 | - |
- val 11 — **expensive entry** (likely already ran up; fundamentals score is price-blind)

### REIT - Industrial (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | REXR | 1042 | 37.3 | 27.8 | 60 | HIGH_RISK | n/a | DILUTION; COLLAPSING_REVENUE |
| LONG (FAIR) | LXP | 312 | 54.8 | 51.3 | 75 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### Utilities - Regulated Electric (n=19)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | EVRG | 1024 | 38.4 | 38.4 | 85 | HIGH_RISK | 39 | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (NONE) | D | 797 | 45.7 | 45.7 | 85 | HIGH_RISK | 48 | NEGATIVE_FCF; HIGH_LEVERAGE |

### Conglomerates (n=5)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | MATW | 1006 | 39.3 | 29.3 | 60 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (NONE) | HON | 648 | 48.9 | 48.9 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### Waste Management (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | CWST | 996 | 39.6 | 39.6 | 85 | WEAK | n/a | DILUTION |
| LONG (FAIR) | RSG | 508 | 51.2 | 51.2 | 85 | WATCH | n/a | - |

## Universe standouts (any industry)

**Top 5 adjusted:** NEM 72, CHKP 72, QLYS 72, LRCX 72, DUOL 71

**Bottom 5 composite:** ACDC 24, WBD 26, SHEN 27, WLK 28, CIFR 28

_Method: leader/laggard by confidence_adjusted_score / composite_score inside each industry after the DQ gate. val = valuation_score (telemetry only). Flags: NEGATIVE_FCF / DILUTION / HIGH_LEVERAGE / COLLAPSING_REVENUE._
