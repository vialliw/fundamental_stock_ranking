# Sector Deep-Dive: Semiconductors & Healthcare — Long/Short Candidates

**Date:** 2026-11-08 · **Source:** `ranking_2026-11-06.parquet` (1,125-ticker composite fundamental ranking)
**Method:** composite_score (growth/profitability/cash/balance-sheet/shareholder/stability factors) + valuation overlay where `market_cap` exists. Valuation coverage is partial (P3.9 registry not yet promoted to production; ~37/38 semis and 108/115 HC have caps but ratio coverage varies). All names are `INSUFFICIENT_HISTORY` — momentum/quadrant fields not yet informative.

**This is a factor-based screen, not investment advice.** Shorts carry squeeze/event risk; fundamental weakness ≠ imminent price decline.

---

## 1. Semiconductors (38 names: 29 chip + 9 equipment)

**Sector profile:** median composite **54.6** (vs market ~50) — above-average group. Strongest factors: profitability (58.1) and balance sheet (57.9); weakest: shareholder quality (47.3 — dilution-prone) and stability (49.5 — cyclical).

### Long candidates

| Ticker | Rank | Score | Case | Watch |
|---|---|---|---|---|
| **LRCX** | 6 | 71.2 | Best-in-sector: profitability 88, BS 78, stability 75, ROIC 61%, FCF margin 21%, net cash (ND/EBITDA −0.2). P/E 31.9 reasonable vs peers. | cyclicality |
| **MU** | 32 | 66.3 | **Best value+quality**: growth 74 (rev +168%), profitability 82, P/E **14.7**, FCF yield **3.5%** — cheapest top-tier name by far. | memory cycle |
| **NVMI** | 15 | 69.1 | Growth 68, profitability 79, BS 88. Valuation UNAVAILABLE — quality-only pick pending ratios. | no val. data |
| **ADI** | 54 | 63.7 | Balanced: profitability 68, cash-gen 63, FCF margin 36%, P/E 42. | multiple |
| **TXN** | 57 | 63.3 | Profitability 84, stability high, FCF margin 27%, P/E 42, yield 2.1%. | multiple |
| **ASML** | 35 | 66.0 | Best stability in group (86), FCF margin 34%, monopoly-like position. Valuation UNAVAILABLE (ADR shares — P3.9 will fix). | no ratios yet |
| **NXPI / QCOM / ON** | 321/405/473 | ~52 | **Value pocket**: mid-tier scores but highest FCF yields — NXPI 4.4%, QCOM **6.3%**, ON 6.1%; ON also has shareholder_quality 88 (buybacks). | weak growth |

**NVDA note:** composite 63.1 / rank 63 — good but not top-tier in this model: cash-generation 41 and several metric gaps (revenue_growth NaN) drag it below LRCX/MU despite P/E 27.5.

### Short candidates

| Ticker | Rank | Score | Case | Risk |
|---|---|---|---|---|
| **INTC** | 1093 | 33.4 | Weakest large-cap fundamentals: profitability 14.8, cash-gen 28.9, FCF margin 5%, ROIC −2%, stability 23. Structural, not binary. | turnaround/squeeze, huge cap, net cash cushion |
| **MCHP** | 850 | 44.5 | Weak across the board + **ND/EBITDA 4.5x** + 1 red flag. Leveraged deterioration — good short profile. | dividend/yield support |
| **SLAB** | 991 | 39.9 | **Negative FCF margin** (−0.6%), cash-gen 24.9, shareholder_quality 24. | M&A target risk |
| **MXL** | 1052 | 36.6 | FCF margin ~0.6%, profitability 23, stability 23. | small-cap squeeze |
| **STM** | 803 | 45.4 | Rev **−11%**, profitability 23. | strong BS (82.9) |
| **ASX** | 852 | 44.4 | **ND/EBITDA 5.4x** + weak BS score 19. | leverage serviceable? |

### Suggested pairings
- **Equipment pair:** long LRCX vs short MCHP-adjacent weak analogs — or KLAC (shareholder_quality 2.5, 1 red flag, FCF margin 28% but cap-light profile) as a softer short leg.
- **Analog pair:** long ADI/TXN vs short MCHP/ON-weaker leg… (ON is actually decent value — better short = MCHP).
- **AI-compute pair:** long MU/CRDO vs short INTC — clean thematic spread, strong-vs-weak fundamentals in the same cycle.

---

## 2. Healthcare (115 names; biotech 29, devices 27, diagnostics 13, pharma 19)

**Sector profile:** median composite **49.3** — right at market. Wide dispersion: quality compounders at top, cash-burning biotechs at bottom.

### Long candidates

| Ticker | Rank | Score | Case | Watch |
|---|---|---|---|---|
| **DOCS** | 7 | 70.8 | Sector #1: profitability 85, GM 89%, FCF margin 51%, BS 70. P/E 35.7. | growth decel |
| **EXEL** | 29 | 66.5 | **Best value+quality**: P/E **19.8**, FCF yield **6.9%**, profitability 78. | single-asset |
| **IDXX** | 20 | 68.0 | ROIC **60.6%**, GM 58%, P/E 46 — priced for quality. | multiple |
| **RMD** | 17 | 68.9 | Profitability 80, BS 84, FCF yield 4.8%, net cash. | sleep-device cycle |
| **ISRG** | 26 | 66.8 | BS **90**, GM 63%, net cash. Valuation UNAVAILABLE. | no ratios |
| **ZTS** | 130 | 60.4 | **Cheapest quality name**: P/E **13.0**, FCF yield 6.8%, profitability 77. | vet-medicine slowdown |
| **INCY** | 89 | 61.9 | P/E **16.5**, profitability 73. | pipeline |
| **DXCM / EW / STE** | 42/48/126 | ~60-64 | Device growers: rev +10%, GM 58-73%, FCF positive, P/E 30-58. | multiples |

### Short candidates

| Ticker | Rank | Score | Case | Risk |
|---|---|---|---|---|
| **XRAY** | 1110 | 31.3 | **ND/EBITDA 36.8x** — extreme leverage + rev −1.4% + BS score 24.8 + 1 red flag. Best structural short in the sector. | debt restructuring, PE sponsor |
| **TFX** | 1111 | 30.9 | **ND/EBITDA 131.9x** (near-zero EBITDA denominator), rev −11%, 1 red flag. Same leveraged-deterioration profile. | asset sales |
| **AMN** | 1061 | 36.0 | Staffing cyclical: profitability 20.7, BS 28.6, ND/EBITDA 3.3x. | labor-market turn |
| **CNC** | 1056 | 36.3 | Profitability **9.4** — managed-care margin compression; P/E n.m. | policy tailwind |
| **MRNA** | 1098 | 32.7 | Rev **−46%**, FCF margin −74%, 2 red flags — post-COVID burn story. | platform upside, RSV/oncology catalysts |
| **ZBIO/RCUS/AMLX/STOK** | ~1074-1106 | ~32-35 | Classic pre-profit biotech burn (FCF margin −145% to −305%, 2-3 red flags). | **binary catalysts — avoid as single-name shorts** |

### Suggested pairings
- **Diagnostics/devices:** long IDXX/STE/DXCM vs short XRAY/TFX — same industry, quality-vs-leverage spread.
- **Pharma/biotech:** long EXEL/ZTS vs short MRNA — approved-asset cash generators vs cash-burn platform. Treat MRNA as high-beta.
- **Broad:** long DOCS/RMD (compounders) vs short CNC/AMN (margin-compression services).

---

## 3. Data-quality caveats (material to the screen)

- **Anomalies flagged:** OSCR `fcf_margin` 161.6 (likely classification artifact); AZN `gross_margin` 4.52 (unit issue); BIOA/ZBIO/AMLX extreme FCF margins (tiny denominators); HIMS `market_cap`=0 — all should be read as *directional* signals, not precise values.
- **Valuation gaps:** ASML, NVDA, NVMI, LLY, ISRG, DOCS, MRNA, ARWR lack full valuation metrics (P3.9 registry promotion will fill ~60 more caps incl. ASML-type cases).
- **Momentum blind:** all names `INSUFFICIENT_HISTORY` — this is a static-quality screen; trend confirmation needs ~2 more quarters of accumulated history.
- **Short-side note:** pre-profit biotechs (ZBIO, RCUS, STOK, ARWR) score worst but are the *worst* short candidates — binary event risk dominates fundamentals. Preferred shorts are leveraged deteriorating businesses (XRAY, TFX, MCHP, AMN) and structurally weak large-caps (INTC, CNC).

## 4. Bottom line

- **Best long basket (quality+value):** MU, EXEL, ZTS — all top-decile fundamentals *and* cheap on P/E + FCF yield.
- **Best long basket (pure quality):** LRCX, DOCS, IDXX, RMD, ISRG.
- **Best short basket:** XRAY, TFX, MCHP, INTC, AMN, CNC — leverage and/or structural margin deterioration, not binary risk.
- **Avoid as shorts despite worst scores:** pre-profit biotechs (ZBIO, RCUS, AMLX, STOK, ARWR) — squeeze/catalyst risk.
