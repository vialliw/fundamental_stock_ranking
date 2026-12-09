# Long/Short candidate report — 2026-12-09
_Source: `ranking_2026-12-09.parquet` — 1125 tickers; DQ gate 50; industries with n>=3_

### How to read this report
- **comp / adj / rank** — fundamentals composite (SEC-filings driven, quarterly cadence). A price move does NOT change these — a candidate that rockets stays STRONG; check `val` before entry.
- **val** — valuation_score 0–100, higher = cheaper. Telemetry only (not in composite; pre-OD4 gate) — the price-sensitive escape valve.
  - LONG val <20 → expensive entry (annotated below)
  - SHORT val >70 → possible value trap (annotated)
- **flags** — NEGATIVE_FCF / DILUTION / HIGH_LEVERAGE / COLLAPSING_REVENUE
- **Tiers** — STRONG long = GOOD + DQ≥70 + adj≥60; STRONG short = HIGH_RISK or flagged WEAK + comp≤40; one-sided signals reported deliberately per the asymmetric rule.

## IDEAL pairs (STRONG long vs STRONG short, same industry): 14

### Software - Infrastructure (n=44)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CHKP | 3 | 72.4 | 72.4 | 85 | GOOD | n/a | - |
| SHORT | CORZ | 1056 | 36.4 | 29.4 | 65 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Strong profitability; Low debt; Share buybacks; High ROIC; Strong Profitability (score 83.2)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 61.2); Weak Profitability (score 26.3); Weak Cash Generation (score 21.3)

### Software - Application (n=45)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | PCTY | 7 | 70.9 | 70.9 | 95 | GOOD | 44 | - |
| SHORT | STRC | 1081 | 34.4 | 34.4 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 75.9); Strong Shareholder Quality (score 79.0)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 48.7); Weak Profitability (score 19.0); Weak Cash Generation (score 24.5)

### Medical Instruments & Supplies (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RMD | 13 | 69.5 | 69.5 | 95 | GOOD | 57 | - |
| SHORT | TFX | 1111 | 30.9 | 30.9 | 85 | HIGH_RISK | 27 | HIGH_LEVERAGE |
- long: Low debt; Share buybacks; Strong Profitability (score 79.8); Strong Balance Sheet (score 84.3); Strong Stability (score 88.7)
- short: High leverage; Weak Growth (score 38.1); Weak Profitability (score 11.7); Weak Cash Generation (score 30.5); Weak Balance Sheet (score 36.2)

### Diagnostics & Research (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | IDXX | 20 | 68.2 | 68.2 | 90 | GOOD | 16 | - |
| SHORT | WGS | 1028 | 38.0 | 38.0 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- val 16 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- long: Strong profitability; Low debt; Share buybacks; High ROIC; Strong Profitability (score 89.0)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 57.6); Weak Profitability (score 19.8); Weak Cash Generation (score 25.2)

### Semiconductors (n=25)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MU | 32 | 66.3 | 66.2 | 90 | GOOD | 78 | - |
| SHORT | INTC | 1093 | 33.5 | 33.5 | 85 | WEAK | 44 | DILUTION |
- long: High revenue growth; Strong profitability; Low debt; High ROIC; Strong Growth (score 73.8)
- short: Share dilution; Moderate Growth (score 52.8); Weak Profitability (score 14.9); Weak Cash Generation (score 28.8); Moderate Balance Sheet (score 55.3)

### Biotechnology (n=19)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RIGL | 42 | 64.5 | 64.5 | 85 | GOOD | 83 | DILUTION |
| SHORT | ARWR | 1112 | 30.5 | 22.7 | 60 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION; COLLAPSING_REVENUE |
- long: Strong profitability; Low debt; High ROIC; Strong Profitability (score 82.8); Strong Balance Sheet (score 74.0)
- short: Negative free cash flow; Share dilution; Collapsing revenue; Weak Growth (score 38.1); Weak Profitability (score 18.4)

### Computer Hardware (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WDC | 44 | 64.3 | 64.3 | 95 | GOOD | 66 | DILUTION |
| SHORT | QBTS | 1075 | 34.9 | 22.4 | 52 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION; COLLAPSING_REVENUE |
- long: High revenue growth; Strong profitability; Low debt; High ROIC; Strong Profitability (score 89.2)
- short: Negative free cash flow; Share dilution; Collapsing revenue; Weak Growth (score 38.1); Weak Profitability (score 26.9)

### Electrical Equipment & Parts (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | VRT | 47 | 64.3 | 64.3 | 85 | GOOD | n/a | - |
| SHORT | BE | 1013 | 39.0 | 39.0 | 85 | HIGH_RISK | n/a | HIGH_LEVERAGE; DILUTION |
- long: High ROIC; Strong Growth (score 70.2); Strong Profitability (score 74.8); TOP 5% bucket
- short: High leverage; Share dilution; Moderate Growth (score 60.9); Weak Profitability (score 18.3); Weak Cash Generation (score 36.4)

### Specialty Chemicals (n=17)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WDFC | 52 | 63.8 | 63.8 | 90 | GOOD | 24 | - |
| SHORT | WLK | 1120 | 28.0 | 28.0 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 77.0); Strong Balance Sheet (score 70.3)
- short: Negative free cash flow; High leverage; Moderate Growth (score 42.5); Weak Profitability (score 10.2); Weak Cash Generation (score 23.6)

### Capital Markets (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | VIRT | 62 | 63.2 | 63.1 | 80 | GOOD | n/a | - |
| SHORT | CLSK | 1101 | 32.6 | 32.6 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Share buybacks; High ROIC; Strong Profitability (score 75.4); Strong Shareholder Quality (score 76.1); TOP 10% bucket
- short: Negative free cash flow; Share dilution; Moderate Growth (score 43.0); Weak Profitability (score 12.5); Weak Cash Generation (score 25.8)

### Information Technology Services (n=16)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ACN | 70 | 62.7 | 62.7 | 85 | GOOD | n/a | - |
| SHORT | CIFR | 1119 | 28.2 | 28.2 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE; DILUTION |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 71.6); Strong Balance Sheet (score 74.2)
- short: Negative free cash flow; High leverage; Share dilution; Weak Growth (score 39.2); Weak Profitability (score 12.5)

### Oil & Gas Equipment & Services (n=30)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FTI | 72 | 62.6 | 62.6 | 85 | GOOD | 36 | - |
| SHORT | ACDC | 1125 | 24.2 | 19.3 | 64 | HIGH_RISK | 38 | NEGATIVE_FCF; HIGH_LEVERAGE; DILUTION |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 72.6); Strong Shareholder Quality (score 87.1)
- short: Negative free cash flow; High leverage; Share dilution; Weak Growth (score 38.1); Weak Profitability (score 13.8)

### Aerospace & Defense (n=14)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | HWM | 76 | 62.4 | 62.4 | 85 | GOOD | 31 | - |
| SHORT | PL | 1001 | 39.5 | 39.5 | 85 | HIGH_RISK | n/a | HIGH_LEVERAGE; DILUTION |
- long: Share buybacks; High ROIC; Strong Profitability (score 79.1); TOP 10% bucket
- short: High leverage; Share dilution; Moderate Growth (score 60.0); Weak Profitability (score 14.6); Weak Cash Generation (score 39.6)

### Unknown (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WBS | 95 | 61.5 | 61.5 | 80 | GOOD | n/a | - |
| SHORT | CRNX | 1072 | 35.1 | 35.1 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Low debt; Share buybacks; Strong Shareholder Quality (score 76.9); TOP 10% bucket
- short: Negative free cash flow; Share dilution; Moderate Growth (score 61.9); Weak Profitability (score 10.9); Weak Cash Generation (score 25.0)

## STRONG longs, FAIR counterparty (report anyway)

### Gold (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | NEM | 2 | 72.4 | 72.4 | 85 | GOOD | n/a | - |
| SHORT (NONE) | SSRM | 491 | 51.4 | 38.3 | 60 | WATCH | n/a | DILUTION |

### Semiconductor Equipment & Materials (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | LRCX | 5 | 71.6 | 71.6 | 95 | GOOD | 32 | - |
| SHORT (NONE) | ENTG | 613 | 49.6 | 46.4 | 75 | HIGH_RISK | 43 | HIGH_LEVERAGE |

### Advertising Agencies (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | APP | 11 | 70.1 | 70.0 | 85 | GOOD | n/a | - |
| SHORT (NONE) | ZD | 533 | 50.7 | 44.3 | 70 | WATCH | n/a | - |

### Internet Content & Information (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CARG | 12 | 69.9 | 69.9 | 90 | GOOD | 53 | - |
| SHORT (FAIR) | SSTK | 1090 | 33.7 | 27.2 | 65 | WEAK | n/a | - |

### Beverages - Non-Alcoholic (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MNST | 19 | 68.2 | 68.2 | 85 | GOOD | 6 | - |
| SHORT (NONE) | PEP | 626 | 49.4 | 49.4 | 90 | HIGH_RISK | 79 | HIGH_LEVERAGE |
- val 6 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- val 79 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Healthcare Plans (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | OSCR | 36 | 65.9 | 65.9 | 80 | GOOD | 66 | - |
| SHORT (FAIR) | CNC | 1054 | 36.5 | 36.5 | 85 | WEAK | 81 | - |
- val 81 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Credit Services (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FCFS | 38 | 65.0 | 65.0 | 90 | GOOD | 25 | - |
| SHORT (NONE) | SOFI | 977 | 40.4 | 25.0 | 50 | HIGH_RISK | 15 | NEGATIVE_FCF; DILUTION |

### Education & Training Services (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | LRN | 37 | 65.0 | 65.0 | 90 | GOOD | n/a | - |
| SHORT (NONE) | STRA | 454 | 52.0 | 42.0 | 65 | WATCH | n/a | - |

### Oil & Gas E&P (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | TPL | 41 | 64.7 | 64.7 | 85 | GOOD | n/a | DILUTION |
| SHORT (FAIR) | TALO | 1022 | 38.5 | 38.5 | 80 | WEAK | 81 | - |
- val 81 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Banks - Regional (n=27)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RBB | 43 | 64.4 | 64.4 | 80 | GOOD | 60 | - |
| SHORT (NONE) | IBOC | 959 | 40.9 | 40.9 | 80 | HIGH_RISK | 56 | COLLAPSING_REVENUE |

### Electronic Components (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | OLED | 59 | 63.3 | 63.3 | 90 | GOOD | 88 | - |
| SHORT (FAIR) | MEI | 1103 | 32.6 | 32.6 | 90 | WEAK | 65 | - |

### Restaurants (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CMG | 60 | 63.3 | 63.3 | 85 | GOOD | 31 | - |
| SHORT (FAIR) | CBRL | 1000 | 39.5 | 32.0 | 65 | WEAK | 47 | - |

### Financial Data & Stock Exchanges (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MCO | 67 | 62.8 | 62.8 | 85 | GOOD | 39 | - |
| SHORT (FAIR) | COIN | 658 | 48.8 | 48.8 | 85 | WEAK | n/a | DILUTION |

### Asset Management (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | DBRG | 78 | 62.3 | 62.3 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | BEN | 862 | 44.2 | 35.8 | 65 | WEAK | 67 | - |

### Scientific & Technical Instruments (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | GRMN | 81 | 62.1 | 62.1 | 90 | GOOD | 24 | - |
| SHORT (FAIR) | TRMB | 941 | 41.7 | 41.7 | 90 | WEAK | 73 | - |
- val 73 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Specialty Retail (n=27)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ULTA | 87 | 61.7 | 61.7 | 90 | GOOD | 19 | - |
| SHORT (FAIR) | WOOF | 1116 | 29.1 | 29.1 | 85 | WEAK | n/a | - |
- val 19 — **expensive entry** (likely already ran up; fundamentals score is price-blind)

### Apparel Retail (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ROST | 98 | 61.3 | 61.3 | 80 | GOOD | 17 | - |
| SHORT (FAIR) | GAP | 741 | 47.3 | 41.3 | 70 | WEAK | 78 | - |
- val 17 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- val 78 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Tools & Accessories (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | SNA | 105 | 60.9 | 60.9 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | SWK | 921 | 42.5 | 42.5 | 85 | WEAK | n/a | - |

### Insurance - Specialty (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ITIC | 109 | 60.8 | 60.8 | 80 | GOOD | n/a | - |
| SHORT (NONE) | FNF | 305 | 54.9 | 51.4 | 75 | WATCH | n/a | - |

### Internet Retail (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | AMZN | 112 | 60.7 | 60.7 | 85 | GOOD | 61 | - |
| SHORT (NONE) | JD | 880 | 43.6 | 32.5 | 60 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### REIT - Office (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | HIW | 118 | 60.6 | 60.6 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | ARE | 994 | 39.7 | 27.1 | 55 | WEAK | n/a | - |

## STRONG shorts, FAIR counterparty (report anyway)

### Entertainment (n=12)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | WBD | 1124 | 26.4 | 26.4 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | MSGE | 58 | 63.3 | 56.9 | 72 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### Telecom Services (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | SHEN | 1122 | 26.9 | 26.9 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (FAIR) | TMUS | 373 | 53.3 | 53.3 | 85 | WATCH | 27 | - |

### Trucking (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | ULH | 1118 | 28.3 | 28.3 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | SAIA | 455 | 51.9 | 52.0 | 85 | WATCH | n/a | - |

### Agricultural Inputs (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | FMC | 1117 | 28.6 | 28.6 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF |
| LONG (FAIR) | CTVA | 168 | 59.0 | 59.0 | 80 | WATCH | n/a | - |

### Furnishings, Fixtures & Appliances (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | WHR | 1114 | 29.9 | 29.9 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (FAIR) | TILE | 252 | 56.3 | 56.3 | 90 | WATCH | n/a | - |

### Drug Manufacturers - Specialty & Generic (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | AMLX | 1102 | 32.6 | 24.3 | 60 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
| LONG (FAIR) | PBH | 437 | 52.2 | 52.2 | 90 | WATCH | 73 | - |

### Airlines (n=5)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | ALK | 1100 | 32.6 | 28.5 | 70 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (NONE) | DAL | 649 | 48.9 | 48.9 | 85 | WEAK | n/a | - |

### Industrial Distribution (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | QXO | 1067 | 35.4 | 28.7 | 65 | WEAK | n/a | DILUTION |
| LONG (FAIR) | FAST | 190 | 57.9 | 58.0 | 90 | WATCH | 14 | DILUTION |
- val 14 — **expensive entry** (likely already ran up; fundamentals score is price-blind)

### Resorts & Casinos (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | CZR | 1059 | 36.1 | 36.1 | 80 | HIGH_RISK | 47 | HIGH_LEVERAGE |
| LONG (NONE) | LVS | 100 | 61.2 | 49.5 | 65 | GOOD | 70 | - |

### REIT - Hotel & Motel (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | PEB | 1057 | 36.3 | 34.0 | 75 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | HST | 233 | 56.8 | 53.2 | 75 | WATCH | n/a | - |

### Insurance Brokers (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | BWIN | 1052 | 36.6 | 24.9 | 55 | WEAK | n/a | DILUTION |
| LONG (FAIR) | AON | 434 | 52.3 | 52.3 | 85 | WATCH | 36 | - |

### Auto & Truck Dealerships (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | KMX | 1050 | 36.6 | 36.6 | 90 | HIGH_RISK | 6 | HIGH_LEVERAGE |
| LONG (FAIR) | OPLN | 274 | 55.5 | 52.0 | 75 | WATCH | 11 | - |
- val 11 — **expensive entry** (likely already ran up; fundamentals score is price-blind)

### Medical Devices (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | NVCR | 1044 | 37.2 | 30.1 | 65 | HIGH_RISK | n/a | NEGATIVE_FCF |
| LONG (FAIR) | DXCM | 39 | 64.8 | 56.5 | 70 | GOOD | 65 | - |

### REIT - Industrial (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | REXR | 1042 | 37.3 | 27.8 | 60 | HIGH_RISK | n/a | DILUTION; COLLAPSING_REVENUE |
| LONG (FAIR) | LXP | 309 | 54.8 | 51.3 | 75 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### Utilities - Regulated Electric (n=19)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | EVRG | 1023 | 38.5 | 38.5 | 85 | HIGH_RISK | 40 | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (NONE) | D | 797 | 45.7 | 45.7 | 85 | HIGH_RISK | 48 | NEGATIVE_FCF; HIGH_LEVERAGE |

### Conglomerates (n=5)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | MATW | 1005 | 39.3 | 29.3 | 60 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (NONE) | HON | 650 | 48.9 | 48.9 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### Waste Management (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | CWST | 996 | 39.6 | 39.6 | 85 | WEAK | n/a | DILUTION |
| LONG (FAIR) | RSG | 503 | 51.2 | 51.2 | 85 | WATCH | n/a | - |

## Universe standouts (any industry)

**Top 5 adjusted:** NEM 72, CHKP 72, QLYS 72, LRCX 72, PCTY 71

**Bottom 5 composite:** ACDC 24, WBD 26, SHEN 27, WLK 28, CIFR 28

_Method: leader/laggard by confidence_adjusted_score / composite_score inside each industry after the DQ gate. val = valuation_score (telemetry only). Flags: NEGATIVE_FCF / DILUTION / HIGH_LEVERAGE / COLLAPSING_REVENUE._
