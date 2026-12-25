# Long/Short candidate report — 2026-12-25
_Source: `ranking_2026-12-25.parquet` — 1125 tickers; DQ gate 50; industries with n>=3_
_Run: `d7c2a719-573b-4d9a-9d5e-8569e9c55d76` | methodology P2.0 | facts as-of 2026-12-23 00:00:00 | generated 2026-12-25 23:40:08_

### How to read this report
- **comp / adj / rank** — fundamentals composite (SEC-filings driven, quarterly cadence). A price move does NOT change these — a candidate that rockets stays STRONG; check `val` before entry.
- **val** — valuation_score 0–100, higher = cheaper. Telemetry only (not in composite; pre-OD4 gate) — the price-sensitive escape valve.
  - LONG val <20 → expensive entry (annotated below)
  - SHORT val >70 → possible value trap (annotated)
- **flags** — NEGATIVE_FCF / DILUTION / HIGH_LEVERAGE / COLLAPSING_REVENUE
- **Tiers** — STRONG long = GOOD + DQ≥70 + adj≥60; STRONG short = HIGH_RISK or flagged WEAK + comp≤40; one-sided signals reported deliberately per the asymmetric rule.

## IDEAL pairs (STRONG long vs STRONG short, same industry): 16

### Semiconductors (n=25)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MU | 1 | 76.8 | 76.8 | 95 | GOOD | 94 | - |
| SHORT | INTC | 1105 | 31.2 | 31.2 | 85 | HIGH_RISK | 47 | HIGH_LEVERAGE; DILUTION |
- long: High revenue growth; Strong profitability; Low debt; High ROIC; Strong Growth (score 85.7)
- short: High leverage; Share dilution; Moderate Growth (score 54.1); Weak Profitability (score 17.6); Weak Cash Generation (score 29.8)

### Software - Infrastructure (n=44)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | QLYS | 2 | 74.8 | 74.8 | 90 | GOOD | 40 | - |
| SHORT | CORZ | 1052 | 35.9 | 29.0 | 65 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: Strong profitability; Low debt; Share buybacks; High ROIC; Strong Profitability (score 90.8)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 61.9); Weak Profitability (score 25.4); Weak Cash Generation (score 20.6)

### Diagnostics & Research (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | IDXX | 19 | 68.8 | 68.8 | 90 | GOOD | 15 | - |
| SHORT | WGS | 1008 | 38.8 | 38.8 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- val 15 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- long: Strong profitability; Low debt; Share buybacks; High ROIC; Strong Profitability (score 88.6)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 60.8); Weak Profitability (score 18.7); Weak Cash Generation (score 25.8)

### Capital Markets (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | VIRT | 37 | 65.6 | 65.6 | 80 | GOOD | n/a | - |
| SHORT | IREN | 1081 | 34.1 | 27.6 | 65 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
- long: High revenue growth; Share buybacks; High ROIC; Strong Profitability (score 74.6); Strong Cash Generation (score 71.5)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 59.6); Weak Profitability (score 14.0); Weak Cash Generation (score 18.4)

### Credit Services (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FCFS | 49 | 64.5 | 64.5 | 90 | GOOD | 38 | - |
| SHORT | SLM | 1046 | 36.8 | 27.4 | 60 | HIGH_RISK | n/a | HIGH_LEVERAGE; COLLAPSING_REVENUE |
- long: High revenue growth; Share buybacks; Strong Profitability (score 72.4); TOP 5% bucket
- short: High leverage; Collapsing revenue; Moderate Growth (score 43.9); Weak Profitability (score 25.4); Weak Cash Generation (score 35.9)

### Computer Hardware (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WDC | 65 | 63.5 | 63.5 | 95 | GOOD | 64 | DILUTION |
| SHORT | IONQ | 1028 | 37.7 | 37.7 | 80 | HIGH_RISK | 23 | NEGATIVE_FCF; DILUTION |
- long: High revenue growth; Strong profitability; Low debt; High ROIC; Strong Profitability (score 88.7)
- short: Negative free cash flow; Share dilution; Moderate Growth (score 61.9); Weak Profitability (score 13.6); Weak Cash Generation (score 30.1)

### Banks - Regional (n=28)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RRBI | 66 | 63.2 | 63.2 | 80 | GOOD | 19 | - |
| SHORT | CVBF | 995 | 39.4 | 26.8 | 55 | HIGH_RISK | 50 | COLLAPSING_REVENUE |
- val 19 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- long: Low debt; Share buybacks; High ROIC; Strong Balance Sheet (score 77.2); Strong Shareholder Quality (score 79.5)
- short: Collapsing revenue; Weak Growth (score 37.2); Weak Profitability (score 29.4); Moderate Cash Generation (score 45.9); Moderate Balance Sheet (score 50.0)

### Information Technology Services (n=16)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ACN | 68 | 63.2 | 63.2 | 90 | GOOD | n/a | - |
| SHORT | CIFR | 1116 | 28.0 | 28.0 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE; DILUTION; COLLAPSING_REVENUE |
- long: Low debt; Share buybacks; High ROIC; Strong Balance Sheet (score 70.3); Strong Shareholder Quality (score 73.6)
- short: Negative free cash flow; High leverage; Share dilution; Collapsing revenue; Weak Growth (score 38.1)

### Electronic Components (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | OLED | 72 | 62.9 | 62.9 | 90 | GOOD | 66 | - |
| SHORT | MEI | 1110 | 29.8 | 29.8 | 85 | HIGH_RISK | 59 | NEGATIVE_FCF |
- long: Low debt; Strong Profitability (score 74.4); Strong Balance Sheet (score 88.8); TOP 10% bucket
- short: Negative free cash flow; Moderate Growth (score 40.4); Weak Profitability (score 13.6); Weak Cash Generation (score 25.0); Moderate Balance Sheet (score 52.1)

### Aerospace & Defense (n=14)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | HWM | 75 | 62.9 | 62.9 | 85 | GOOD | 31 | - |
| SHORT | PL | 1056 | 35.5 | 35.5 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE; DILUTION |
- long: High revenue growth; Share buybacks; High ROIC; Strong Profitability (score 79.5); TOP 10% bucket
- short: Negative free cash flow; High leverage; Share dilution; Moderate Growth (score 60.9); Weak Profitability (score 12.8)

### Oil & Gas Equipment & Services (n=30)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FTI | 85 | 62.3 | 62.3 | 85 | GOOD | 40 | - |
| SHORT | ACDC | 1123 | 25.2 | 20.0 | 64 | HIGH_RISK | 48 | NEGATIVE_FCF; DILUTION |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 73.9); Strong Shareholder Quality (score 87.3)
- short: Negative free cash flow; Share dilution; Weak Growth (score 38.9); Weak Profitability (score 15.0); Weak Cash Generation (score 24.7)

### Specialty Retail (n=27)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ULTA | 93 | 62.1 | 62.1 | 90 | GOOD | 18 | - |
| SHORT | FLWS | 1121 | 27.0 | 23.6 | 70 | HIGH_RISK | n/a | NEGATIVE_FCF |
- val 18 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- long: Low debt; Share buybacks; High ROIC; Strong Balance Sheet (score 73.0); Strong Shareholder Quality (score 86.4)
- short: Negative free cash flow; Weak Growth (score 27.3); Weak Profitability (score 19.8); Weak Cash Generation (score 25.2); Moderate Balance Sheet (score 41.8)

### Biotechnology (n=19)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RIGL | 110 | 61.1 | 61.1 | 85 | GOOD | 87 | DILUTION |
| SHORT | MRNA | 1097 | 32.5 | 32.5 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF |
- long: Low debt; High ROIC; Strong Profitability (score 72.4); Strong Balance Sheet (score 73.5); TOP 10% bucket
- short: Negative free cash flow; Weak Growth (score 39.3); Weak Profitability (score 11.6); Weak Cash Generation (score 25.5); Weak Shareholder Quality (score 25.9)

### Specialty Chemicals (n=17)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WDFC | 119 | 60.7 | 60.7 | 90 | GOOD | 28 | - |
| SHORT | WLK | 1115 | 28.2 | 28.2 | 85 | HIGH_RISK | 30 | HIGH_LEVERAGE |
- long: Low debt; Share buybacks; High ROIC; Strong Profitability (score 73.4); Strong Balance Sheet (score 70.5)
- short: High leverage; Moderate Growth (score 41.9); Weak Profitability (score 10.5); Weak Cash Generation (score 24.3); Weak Balance Sheet (score 39.7)

### Unknown (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | WBS | 122 | 60.7 | 60.7 | 80 | GOOD | n/a | - |
| SHORT | GIS | 1107 | 30.5 | 30.5 | 85 | HIGH_RISK | n/a | HIGH_LEVERAGE |
- long: Low debt; Share buybacks; Strong Shareholder Quality (score 78.1)
- short: High leverage; Weak Growth (score 32.3); Weak Profitability (score 25.9); Weak Cash Generation (score 32.2); Weak Balance Sheet (score 8.3)

### Industrial Distribution (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | FAST | 133 | 60.1 | 60.1 | 90 | GOOD | 2 | DILUTION |
| SHORT | QXO | 1062 | 35.1 | 28.4 | 65 | WEAK | n/a | DILUTION |
- val 2 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- long: Low debt; High ROIC; Strong Profitability (score 77.6); Strong Balance Sheet (score 83.3); Strong Stability (score 87.3)
- short: Share dilution; Moderate Growth (score 50.0); Weak Profitability (score 12.2); Weak Cash Generation (score 26.0); Weak Shareholder Quality (score 2.5)

## STRONG longs, FAIR counterparty (report anyway)

### Internet Content & Information (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CARG | 3 | 74.7 | 74.7 | 90 | GOOD | 48 | - |
| SHORT (FAIR) | SSTK | 1099 | 32.4 | 26.2 | 65 | WEAK | 90 | - |
- val 90 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Software - Application (n=44)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ADBE | 5 | 72.4 | 72.4 | 90 | GOOD | 84 | - |
| SHORT (FAIR) | FSLY | 973 | 40.4 | 32.7 | 65 | WEAK | 25 | DILUTION |

### Gold (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | NEM | 6 | 72.4 | 72.4 | 85 | GOOD | n/a | - |
| SHORT (NONE) | SSRM | 530 | 50.8 | 37.9 | 60 | WATCH | n/a | DILUTION |

### Semiconductor Equipment & Materials (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | LRCX | 7 | 72.0 | 72.0 | 95 | GOOD | 42 | - |
| SHORT (NONE) | ENTG | 538 | 50.8 | 47.5 | 75 | WATCH | 29 | - |

### Advertising Agencies (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | APP | 11 | 70.0 | 70.0 | 85 | GOOD | n/a | - |
| SHORT (FAIR) | ZD | 730 | 47.4 | 41.3 | 70 | WEAK | n/a | - |

### Beverages - Non-Alcoholic (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MNST | 15 | 69.3 | 69.3 | 85 | GOOD | 3 | - |
| SHORT (NONE) | COKE | 496 | 51.4 | 51.4 | 80 | WATCH | 49 | - |
- val 3 — **expensive entry** (likely already ran up; fundamentals score is price-blind)

### Medical Instruments & Supplies (n=11)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | RMD | 18 | 68.8 | 68.8 | 95 | GOOD | 41 | - |
| SHORT (FAIR) | XRAY | 1063 | 35.1 | 35.1 | 80 | WEAK | n/a | - |

### Scientific & Technical Instruments (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | GRMN | 27 | 67.4 | 67.3 | 90 | GOOD | 30 | - |
| SHORT (FAIR) | TRMB | 940 | 41.7 | 41.7 | 90 | WEAK | 68 | - |

### Oil & Gas E&P (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | TPL | 29 | 67.2 | 67.2 | 85 | GOOD | n/a | DILUTION |
| SHORT (FAIR) | FANG | 959 | 41.0 | 30.5 | 60 | WEAK | 34 | DILUTION |

### Electrical Equipment & Parts (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | VRT | 38 | 65.5 | 65.5 | 85 | GOOD | n/a | - |
| SHORT (NONE) | BE | 875 | 43.6 | 43.6 | 85 | HIGH_RISK | n/a | HIGH_LEVERAGE; DILUTION |

### Healthcare Plans (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | OSCR | 48 | 64.6 | 64.6 | 80 | GOOD | 69 | - |
| SHORT (FAIR) | CNC | 1068 | 34.9 | 34.9 | 85 | WEAK | 52 | - |

### Restaurants (n=9)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CMG | 54 | 64.3 | 64.3 | 85 | GOOD | 23 | - |
| SHORT (FAIR) | CBRL | 1048 | 36.4 | 31.8 | 70 | WEAK | 85 | - |
- val 85 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Education & Training Services (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | LRN | 60 | 63.6 | 63.6 | 90 | GOOD | n/a | - |
| SHORT (FAIR) | STRA | 934 | 41.9 | 33.9 | 65 | WEAK | n/a | - |

### Specialty Business Services (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | CTAS | 61 | 63.6 | 63.6 | 95 | GOOD | 25 | - |
| SHORT (FAIR) | UNF | 796 | 45.5 | 39.8 | 70 | WEAK | 33 | - |

### Apparel Retail (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | ROST | 69 | 63.2 | 63.2 | 80 | GOOD | 17 | - |
| SHORT (NONE) | GAP | 510 | 51.2 | 44.6 | 70 | WATCH | 80 | - |
- val 17 — **expensive entry** (likely already ran up; fundamentals score is price-blind)
- val 80 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Financial Data & Stock Exchanges (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | MCO | 80 | 62.6 | 62.6 | 85 | GOOD | 38 | - |
| SHORT (FAIR) | COIN | 804 | 45.4 | 45.4 | 85 | WEAK | n/a | DILUTION |

### Internet Retail (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | AMZN | 89 | 62.2 | 62.2 | 85 | GOOD | 43 | - |
| SHORT (FAIR) | PDD | 923 | 42.4 | 42.5 | 80 | WEAK | n/a | DILUTION |

### REIT - Office (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | HIW | 96 | 61.9 | 61.9 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | ARE | 974 | 40.4 | 27.6 | 55 | WEAK | n/a | - |

### Asset Management (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | DBRG | 99 | 61.9 | 61.9 | 80 | GOOD | n/a | - |
| SHORT (FAIR) | TPG | 699 | 48.1 | 31.0 | 52 | WEAK | n/a | - |

### Specialty Industrial Machinery (n=21)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| LONG | NDSN | 136 | 60.0 | 60.0 | 90 | GOOD | 42 | - |
| SHORT (FAIR) | FLS | 649 | 49.1 | 49.1 | 90 | WEAK | 26 | - |

## STRONG shorts, FAIR counterparty (report anyway)

### Furnishings, Fixtures & Appliances (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | WHR | 1125 | 24.0 | 24.0 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (FAIR) | TILE | 284 | 55.5 | 55.5 | 90 | WATCH | n/a | - |

### Entertainment (n=12)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | WBD | 1120 | 27.0 | 27.0 | 80 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | MSGE | 77 | 62.8 | 56.4 | 72 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### Telecom Services (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | SHEN | 1118 | 27.4 | 27.4 | 80 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (FAIR) | TMUS | 366 | 53.7 | 53.7 | 85 | WATCH | 29 | - |

### Trucking (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | ULH | 1114 | 28.8 | 28.8 | 80 | HIGH_RISK | 79 | HIGH_LEVERAGE |
| LONG (FAIR) | SAIA | 406 | 52.9 | 52.9 | 85 | WATCH | 42 | - |
- val 79 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Metal Fabrication (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | GPGI | 1112 | 29.0 | 23.4 | 65 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION; COLLAPSING_REVENUE |
| LONG (NONE) | WOR | 380 | 53.4 | 43.2 | 65 | WATCH | n/a | - |

### Agricultural Inputs (n=4)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | FMC | 1111 | 29.6 | 29.6 | 85 | HIGH_RISK | n/a | NEGATIVE_FCF; COLLAPSING_REVENUE |
| LONG (NONE) | CTVA | 689 | 48.3 | 48.3 | 80 | WEAK | n/a | - |

### Building Products & Equipment (n=12)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | OC | 1106 | 30.8 | 30.8 | 85 | HIGH_RISK | 68 | HIGH_LEVERAGE |
| LONG (FAIR) | TT | 143 | 59.9 | 59.9 | 85 | WATCH | 24 | - |

### Airlines (n=5)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | ALK | 1104 | 31.5 | 27.5 | 70 | HIGH_RISK | n/a | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (NONE) | LUV | 690 | 48.2 | 48.2 | 80 | WEAK | n/a | - |

### Drug Manufacturers - Specialty & Generic (n=6)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | AMLX | 1098 | 32.5 | 24.2 | 60 | HIGH_RISK | n/a | NEGATIVE_FCF; DILUTION |
| LONG (FAIR) | PBH | 384 | 53.3 | 53.3 | 90 | WATCH | 57 | - |

### Auto & Truck Dealerships (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | CWH | 1093 | 33.2 | 29.0 | 70 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | CVNA | 500 | 51.4 | 51.4 | 85 | WATCH | n/a | DILUTION |

### Insurance Brokers (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | TREE | 1090 | 33.3 | 33.4 | 80 | HIGH_RISK | 88 | HIGH_LEVERAGE; DILUTION |
| LONG (FAIR) | AON | 337 | 54.2 | 54.2 | 85 | WATCH | 46 | - |
- val 88 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Household & Personal Products (n=10)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | HELE | 1083 | 34.0 | 34.0 | 85 | HIGH_RISK | 74 | HIGH_LEVERAGE |
| LONG (FAIR) | CHD | 259 | 56.1 | 56.1 | 90 | WATCH | 37 | - |
- val 74 — **screens cheap** (possible value trap; verify the weakness before shorting)

### REIT - Hotel & Motel (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | PEB | 1075 | 34.5 | 32.3 | 75 | HIGH_RISK | n/a | HIGH_LEVERAGE |
| LONG (FAIR) | HST | 346 | 54.0 | 50.6 | 75 | WATCH | n/a | - |

### Waste Management (n=3)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | CWST | 1072 | 34.5 | 34.5 | 85 | WEAK | n/a | DILUTION |
| LONG (FAIR) | RSG | 383 | 53.3 | 53.3 | 85 | WATCH | n/a | - |

### REIT - Specialty (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | WY | 1067 | 35.0 | 35.0 | 90 | HIGH_RISK | 72 | HIGH_LEVERAGE |
| LONG (FAIR) | SBAC | 108 | 61.3 | 61.3 | 90 | HIGH_RISK | 51 | HIGH_LEVERAGE |
- val 72 — **screens cheap** (possible value trap; verify the weakness before shorting)

### Resorts & Casinos (n=8)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | CZR | 1057 | 35.4 | 35.4 | 80 | HIGH_RISK | 48 | HIGH_LEVERAGE |
| LONG (NONE) | LVS | 160 | 59.1 | 47.8 | 65 | WATCH | 46 | - |

### Packaging & Containers (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | IP | 1045 | 36.8 | 22.8 | 50 | WEAK | n/a | DILUTION |
| LONG (FAIR) | AMCR | 212 | 57.6 | 50.3 | 70 | WATCH | n/a | - |

### REIT - Industrial (n=7)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | REXR | 1044 | 36.9 | 27.5 | 60 | HIGH_RISK | n/a | DILUTION; COLLAPSING_REVENUE |
| LONG (FAIR) | LXP | 344 | 54.1 | 50.6 | 75 | HIGH_RISK | n/a | HIGH_LEVERAGE |

### Medical Devices (n=13)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | NVCR | 1021 | 38.0 | 30.7 | 65 | HIGH_RISK | n/a | NEGATIVE_FCF |
| LONG (FAIR) | DXCM | 53 | 64.4 | 56.2 | 70 | GOOD | 40 | - |

### Utilities - Regulated Electric (n=19)
| side | ticker | rank | comp | adj | DQ | status | val | flags |
|---|---|---|---|---|---|---|---|---|
| SHORT | EXC | 1007 | 38.8 | 29.0 | 60 | HIGH_RISK | 38 | NEGATIVE_FCF; HIGH_LEVERAGE |
| LONG (NONE) | ED | 738 | 47.2 | 47.2 | 85 | HIGH_RISK | 30 | HIGH_LEVERAGE |

## Universe standouts (any industry)

**Top 5 adjusted:** MU 77, QLYS 75, CARG 75, ADBE 72, NEM 72

**Bottom 5 composite:** WHR 24, ACDC 25, FLWS 27, WBD 27, SHEN 27

_Method: leader/laggard by confidence_adjusted_score / composite_score inside each industry after the DQ gate. val = valuation_score (telemetry only). Flags: NEGATIVE_FCF / DILUTION / HIGH_LEVERAGE / COLLAPSING_REVENUE._
