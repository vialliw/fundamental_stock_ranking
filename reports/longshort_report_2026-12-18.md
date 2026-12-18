# Long/Short candidate report — 2026-12-18
_Source: `ranking_2026-12-18.parquet` — 1125 tickers; DQ gate 50; industries with n>=3_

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
| LONG | QLYS | 3 | 74.0 | 74.0 | 90 | GOOD | 38 | - |
| SHORT | CORZ | 1057 | 36.1 | 29.2 | 65 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Strong profitability; Low debt; Share buybacks; High ROIC; Strong Profitability (score 91.1)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 61.1); Weak Profitability (score 26.3); Weak Cash Generation (score 21.2)

### Software - Application (n=44)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ADBE | 4 | 72.6 | 72.6 | 90 | GOOD | 82 | - |
| SHORT | STRC | 1085 | 34.1 | 34.1 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Strong profitability; Share buybacks; High ROIC; Strong Profitability (score 93.5); Strong Shareholder Quality (score 89.6)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 48.7); Weak Profitability (score 18.8); Weak Cash Generation (score 24.4)

### Medical Instruments & Supplies (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RMD | 13 | 70.2 | 70.2 | 95 | GOOD | 57 | - |
| SHORT | XRAY | 1103 | 32.0 | 32.0 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |
- long: Low debt; Share buybacks; Strong Profitability (score 79.6); Strong Balance Sheet (score 84.4); Strong Stability (score 77.7)
- short: High leverage; Moderate Growth (score 41.6); Weak Profitability (score 17.6); Weak Cash Generation (score 36.5); Weak Balance Sheet (score 24.9)

### Diagnostics & Research (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | IDXX | 16 | 69.1 | 69.1 | 90 | GOOD | 16 | - |
| SHORT | WGS | 1031 | 38.0 | 38.0 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- val 16 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- long: Strong profitability; Low debt; Share buybacks; High ROIC; Strong Profitability (score 88.8)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 57.7); Weak Profitability (score 19.5); Weak Cash Generation (score 25.1)

### Semiconductors (n=25)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MU | 33 | 66.0 | 66.0 | 90 | GOOD | 75 | - |
| SHORT | INTC | 1093 | 33.3 | 33.3 | 85 | WEAK | 44 | DILUTION |
- long: High revenue growth; Strong profitability; Low debt; High ROIC; Strong Growth (score 73.8)
- short: Share dilution; Moderate Growth (score 52.9); Weak Profitability (score 14.4); Weak Cash Generation (score 28.7); Moderate Balance Sheet (score 55.3)

### Biotechnology (n=19)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RIGL | 39 | 65.0 | 65.0 | 85 | GOOD | 82 | DILUTION |
| SHORT | ARWR | 1111 | 30.3 | 22.6 | 60 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION; COLLAPSING_REVENUE |
- long: Strong profitability; Low debt; High ROIC; Strong Profitability (score 82.8); Strong Balance Sheet (score 74.1)
- short: Negative free cash flow; Share dilution; Collapsing revenue; Weak Growth (score 38.2); Weak Profitability (score 18.4)

### Electrical Equipment & Parts (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | VRT | 40 | 64.7 | 64.7 | 85 | GOOD | n/a | - |
| SHORT | BE | 1016 | 38.6 | 38.6 | 85 | HIGH_RISK | n/a | HIGH_LEVERAGE; DILUTION |
- long: High ROIC; Strong Growth (score 70.7); Strong Profitability (score 75.0); TOP 5% bucket
- short: High leverage; Share dilution; Moderate Growth (score 60.9); Weak Profitability (score 17.8); Weak Cash Generation (score 36.5)

### Computer Hardware (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WDC | 50 | 64.2 | 64.2 | 95 | GOOD | 64 | DILUTION |
| SHORT | QBTS | 1084 | 34.2 | 22.0 | 52 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION; COLLAPSING_REVENUE |
- long: High revenue growth; Strong profitability; Low debt; High ROIC; Strong Profitability (score 88.9)
- short: Negative free cash flow; Share dilution; Collapsing revenue; Weak Growth (score 38.2); Weak Profitability (score 26.9)

### Specialty Chemicals (n=17)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WDFC | 61 | 63.5 | 63.5 | 90 | GOOD | 22 | - |
| SHORT | WLK | 1120 | 27.8 | 27.8 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 76.9); Strong Balance Sheet (score 70.4)
- short: Negative free cash flow; High leverage; Moderate Growth (score 42.5); Weak Profitability (score 10.1); Weak Cash Generation (score 23.5)

### Capital Markets (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | VIRT | 67 | 62.8 | 62.8 | 80 | GOOD | n/a | - |
| SHORT | CLSK | 1101 | 32.4 | 32.4 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Share buybacks; High ROIC; Strong Profitability (score 75.4); Strong Shareholder Quality (score 77.2); TOP 10% bucket
- short: Negative free cash flow; Share dilution; Moderate Growth (score 43.0); Weak Profitability (score 12.5); Weak Cash Generation (score 25.8)

### Information Technology Services (n=16)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ACN | 69 | 62.8 | 62.8 | 85 | GOOD | n/a | - |
| SHORT | CIFR | 1119 | 28.1 | 28.1 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE; DILUTION |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 71.7); Strong Balance Sheet (score 74.2)
- short: Negative free cash flow; High leverage; Share dilution; Weak Growth (score 39.1); Weak Profitability (score 12.5)

### Oil & Gas Equipment & Services (n=30)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FTI | 71 | 62.7 | 62.7 | 85 | GOOD | 33 | - |
| SHORT | ACDC | 1125 | 24.0 | 19.1 | 64 | HIGH_RISK | 36 | NEGATIVE_FCF; HIGH_LEVERAGE; DILUTION |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 72.7); Strong Shareholder Quality (score 87.7)
- short: Negative free cash flow; High leverage; Share dilution; Weak Growth (score 38.2); Weak Profitability (score 13.8)

### Aerospace & Defense (n=14)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | HWM | 82 | 62.3 | 62.3 | 85 | GOOD | 26 | - |
| SHORT | PL | 1026 | 38.1 | 38.1 | 85 | HIGH_RISK | n/a | HIGH_LEVERAGE; DILUTION |
- long: Share buybacks; High ROIC; Strong Profitability (score 79.2); TOP 10% bucket
- short: High leverage; Share dilution; Moderate Growth (score 56.7); Weak Profitability (score 14.4); Weak Cash Generation (score 39.6)

### Unknown (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WBS | 105 | 61.3 | 61.2 | 80 | GOOD | n/a | - |
| SHORT | GIS | 1110 | 30.4 | 30.4 | 85 | HIGH_RISK | n/a | HIGH_LEVERAGE |
- long: Low debt; Share buybacks; Strong Shareholder Quality (score 77.9); TOP 10% bucket
- short: High leverage; Weak Growth (score 32.1); Weak Profitability (score 25.9); Weak Cash Generation (score 31.7); Weak Balance Sheet (score 8.1)

### Industrial Distribution (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FAST | 130 | 60.1 | 60.1 | 90 | GOOD | 14 | DILUTION |
| SHORT | QXO | 1069 | 35.3 | 28.5 | 65 | WEAK | n/a | DILUTION |
- val 14 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- long: Low debt; High ROIC; Strong Profitability (score 78.1); Strong Balance Sheet (score 83.4); Strong Stability (score 87.3)
- short: Share dilution; Moderate Growth (score 50.0); Weak Profitability (score 12.4); Weak Cash Generation (score 27.2); Weak Shareholder Quality (score 2.5)

## STRONG longs, FAIR counterparty (report anyway)

### Internet Content & Information (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CARG | 1 | 74.2 | 74.2 | 90 | GOOD | 55 | - |
| SHORT (FAIR) | SSTK | 1081 | 34.3 | 27.8 | 65 | WEAK | n/a | - |

### Semiconductor Equipment & Materials (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | LRCX | 7 | 72.2 | 72.2 | 95 | GOOD | 35 | - |
| SHORT (NONE) | ENTG | 616 | 49.5 | 46.4 | 75 | HIGH_RISK | 43 | HIGH_LEVERAGE |

### Gold (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | NEM | 8 | 72.1 | 72.1 | 85 | GOOD | n/a | - |
| SHORT (NONE) | SSRM | 508 | 51.2 | 38.2 | 60 | WATCH | n/a | DILUTION |

### Beverages - Non-Alcoholic (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MNST | 10 | 70.4 | 70.4 | 85 | GOOD | 6 | - |
| SHORT (NONE) | PEP | 563 | 50.4 | 50.4 | 90 | HIGH_RISK | 72 | HIGH_LEVERAGE |
- val 6 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- val 72 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Advertising Agencies (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | APP | 14 | 69.6 | 69.6 | 85 | GOOD | n/a | - |
| SHORT (NONE) | OMC | 542 | 50.7 | 41.0 | 65 | WATCH | n/a | - |

### Oil & Gas E&P (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | TPL | 26 | 67.0 | 67.0 | 85 | GOOD | n/a | DILUTION |
| SHORT (FAIR) | TALO | 1019 | 38.5 | 38.5 | 80 | WEAK | 81 | - |
- val 81 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Healthcare Plans (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | OSCR | 35 | 65.7 | 65.7 | 80 | GOOD | 66 | - |
| SHORT (FAIR) | CNC | 1059 | 35.9 | 35.9 | 85 | WEAK | 81 | - |
- val 81 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Education & Training Services (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | LRN | 43 | 64.6 | 64.6 | 90 | GOOD | n/a | - |
| SHORT (NONE) | STRA | 462 | 51.8 | 42.0 | 65 | WATCH | n/a | - |

### Banks - Regional (n=27)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RBB | 44 | 64.5 | 64.5 | 80 | GOOD | 62 | - |
| SHORT (NONE) | IBOC | 962 | 40.8 | 40.8 | 80 | HIGH_RISK | 55 | COLLAPSING_REVENUE |

### Credit Services (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FCFS | 48 | 64.4 | 64.4 | 90 | GOOD | 25 | - |
| SHORT (NONE) | SOFI | 984 | 40.1 | 24.8 | 50 | HIGH_RISK | 15 | NEGATIVE_FCF; DILUTION |

### Scientific & Technical Instruments (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | GRMN | 54 | 63.9 | 63.9 | 90 | GOOD | 37 | - |
| SHORT (FAIR) | TRMB | 880 | 43.7 | 43.7 | 90 | WEAK | 73 | - |
- val 73 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Restaurants (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CMG | 57 | 63.8 | 63.8 | 85 | GOOD | 31 | - |
| SHORT (FAIR) | CBRL | 994 | 39.7 | 32.1 | 65 | WEAK | 55 | - |

### Financial Data & Stock Exchanges (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MCO | 59 | 63.5 | 63.5 | 85 | GOOD | 39 | - |
| SHORT (FAIR) | COIN | 684 | 48.4 | 48.4 | 85 | WEAK | n/a | DILUTION |

### Electronic Components (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | OLED | 70 | 62.7 | 62.7 | 90 | GOOD | 88 | - |
| SHORT (FAIR) | MEI | 1117 | 28.2 | 28.2 | 90 | WEAK | 83 | - |
- val 83 — **screens cheap** (possible value trap; verify the weakness before shorting)

### REIT - Office (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | HIW | 78 | 62.4 | 62.5 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | ARE | 958 | 41.0 | 28.0 | 55 | WEAK | n/a | - |

### Asset Management (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | DBRG | 84 | 62.1 | 62.1 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | BEN | 881 | 43.6 | 35.3 | 65 | WEAK | 67 | - |

### Apparel Retail (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ROST | 89 | 62.0 | 62.0 | 80 | GOOD | 17 | - |
| SHORT (NONE) | URBN | 632 | 49.3 | 43.0 | 70 | HIGH_RISK | 24 | NEGATIVE_FCF |
- val 17 — **expensive entry** (likely already ran up; fundamentals score is price-blind)

### Internet Retail (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | AMZN | 96 | 61.6 | 61.6 | 85 | GOOD | 56 | - |
| SHORT (FAIR) | PDD | 882 | 43.6 | 43.6 | 80 | WEAK | n/a | DILUTION |

### Insurance - Specialty (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FAF | 111 | 60.8 | 60.8 | 80 | GOOD | n/a | - |
| SHORT (NONE) | FNF | 333 | 54.1 | 50.7 | 75 | WATCH | n/a | - |

### Tools & Accessories (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | SNA | 112 | 60.8 | 60.8 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | SWK | 901 | 42.8 | 42.8 | 85 | WEAK | n/a | - |

### Specialty Retail (n=27)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ULTA | 118 | 60.6 | 60.6 | 90 | GOOD | 19 | - |
| SHORT (FAIR) | WOOF | 1116 | 29.0 | 29.0 | 85 | WEAK | n/a | - |
- val 19 — **expensive entry** (likely already ran up; fundamentals score is price-blind)

## STRONG shorts, FAIR counterparty (report anyway)

### Telecom Services (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | SHEN | 1123 | 26.6 | 26.6 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (FAIR) | TMUS | 389 | 53.1 | 53.1 | 85 | WATCH | 27 | - |

### Entertainment (n=12)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | WBD | 1122 | 26.8 | 26.8 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | MSGE | 53 | 64.0 | 57.5 | 72 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### Trucking (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | ULH | 1118 | 28.1 | 28.1 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | SAIA | 433 | 52.3 | 52.3 | 85 | WATCH | n/a | - |

### Furnishings, Fixtures & Appliances (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | WHR | 1115 | 29.4 | 29.4 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (FAIR) | TILE | 251 | 56.1 | 56.1 | 90 | WATCH | n/a | - |

### Agricultural Inputs (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | FMC | 1112 | 30.0 | 30.0 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF |
| LONG (FAIR) | CTVA | 154 | 59.4 | 59.4 | 80 | WATCH | n/a | - |

### Drug Manufacturers - Specialty & Generic (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | AMLX | 1099 | 32.5 | 24.2 | 60 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
| LONG (FAIR) | PBH | 372 | 53.3 | 53.3 | 90 | WATCH | 73 | - |

### Airlines (n=5)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | ALK | 1097 | 32.6 | 28.4 | 70 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (NONE) | DAL | 649 | 49.0 | 49.0 | 85 | WEAK | n/a | - |

### Resorts & Casinos (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | CZR | 1062 | 35.9 | 35.9 | 80 | HIGH_RISK | 47 | HIGH_LEVERAGE |
| LONG (NONE) | LVS | 115 | 60.8 | 49.2 | 65 | GOOD | 70 | - |

### Auto & Truck Dealerships (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | KMX | 1058 | 36.0 | 36.0 | 90 | HIGH_RISK | 6 | HIGH_LEVERAGE |
| LONG (FAIR) | OPLN | 279 | 55.4 | 51.9 | 75 | WATCH | 11 | - |
- val 11 — **expensive entry** (likely already ran up; fundamentals score is price-blind)

### REIT - Hotel & Motel (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | PEB | 1056 | 36.2 | 33.9 | 75 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | HST | 232 | 56.7 | 53.1 | 75 | WATCH | n/a | - |

### Insurance Brokers (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | BWIN | 1052 | 36.5 | 24.9 | 55 | WEAK | n/a | DILUTION |
| LONG (FAIR) | AON | 381 | 53.1 | 53.1 | 85 | WATCH | 36 | - |

### Medical Devices (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | NVCR | 1048 | 36.7 | 29.7 | 65 | HIGH_RISK | n/a | NEGATIVE_FCF |
| LONG (FAIR) | DXCM | 37 | 65.3 | 57.0 | 70 | GOOD | 56 | - |

### REIT - Industrial (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | REXR | 1047 | 36.8 | 27.5 | 60 | HIGH_RISK | n/a | DILUTION; COLLAPSING_REVENUE |
| LONG (FAIR) | LXP | 331 | 54.1 | 50.7 | 75 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### Utilities - Regulated Electric (n=19)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | EVRG | 1007 | 39.1 | 39.1 | 85 | HIGH_RISK | 42 | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (NONE) | EIX | 819 | 45.2 | 45.2 | 85 | HIGH_RISK | 89 | NEGATIVE_FCF; HIGH_LEVERAGE |

### Conglomerates (n=5)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | MATW | 1000 | 39.5 | 29.4 | 60 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (FAIR) | HON | 575 | 50.2 | 50.2 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |

## Universe standouts (any industry)

**Top 5 adjusted:** CARG 74, QLYS 74, ADBE 73, PCTY 73, CHKP 72

**Bottom 5 composite:** ACDC 24, SHEN 27, WBD 27, WLK 28, CIFR 28

_Method: leader/laggard by confidence_adjusted_score / composite_score inside each industry after the DQ gate. val = valuation_score (telemetry only). Flags: NEGATIVE_FCF / DILUTION / HIGH_LEVERAGE / COLLAPSING_REVENUE._
