# Sector Deep-Dive v0.4: Semiconductors & Healthcare — Gemini spec

**Date:** 2026-11-08 · **Spec:** external review (Gemini) · **Source:** ranking_2026-11-06.parquet + market_prices (ref 2026-11-06)

**Method:** Gemini's deterministic spec — hard gates (DQ≥50, no NEG_EQUITY/LOW_DATA_CONFIDENCE flags, fresh price, cap≥$250M) → factor+valuation eligibility → same-industry pair matching (corr≥0.50). **Research screen, not a validated strategy.**

---

## 1. Gates — universe 153 → eligible 88

Gate failures: 87 logged to exclusion_audit_log.csv. Rules: DQ≥50 & quality≠WEAK; no NEGATIVE_EQUITY/LOW_DATA_CONFIDENCE; price OK & lag≤3d; market_cap≥$250M.

## 2. Long candidates (2)

| Tkr | Score | CAdj | FCFm | FCFcons | ROIC | EV/E | EVpct | IndEx1y | Note |
|---|---|---|---|---|---|---|---|---|---|
| LRCX | 71 | 71 | +21% | 78.59 | +61% | 28.8 | — | -5% | — |
| DOCS | 71 | 71 | +51% | 87.49 | +15% | — | — | -79% | — |

## 3. Short candidates (19)

| Tkr | Score | Thesis | FCFm | Dil | ND/E* | P/E | RevG | Flags | Note |
|---|---|---|---|---|---|---|---|---|---|
| ARWR | 30 | FCF_COLLAPSE | -17% | +12% | — | — | -23% | NEGATIVE_FCF; DILUTION; COLLAPSING_REVENUE | — |
| TFX | 31 | DEBT_DILUTION | +7% | -5% | 131.9 | — | -11% | HIGH_LEVERAGE | — |
| XRAY | 31 | DEBT_DILUTION | — | -2% | 36.8 | — | -1% | HIGH_LEVERAGE | — |
| STOK | 32 | DEBT_DILUTION | — | +10% | 2.9 | — | -79% | NEGATIVE_FCF; DILUTION; COLLAPSING_REVENUE | FCF margin untrusted (rev<=$50M) — clinical vs structural |
| AMLX | 33 | FCF_COLLAPSE | — | +39% | -544.8 | — | +0% | NEGATIVE_FCF; DILUTION | FCF margin untrusted (rev<=$50M) — clinical vs structural |
| MRNA | 33 | FCF_COLLAPSE | -74% | +1% | -1.2 | — | -46% | NEGATIVE_FCF; COLLAPSING_REVENUE | — |
| RCUS | 33 | FCF_COLLAPSE | -880% | +19% | -2.3 | — | -23% | NEGATIVE_FCF; DILUTION; COLLAPSING_REVENUE | — |
| INTC | 33 | DEBT_DILUTION | +5% | +6% | 0.6 | — | +7% | DILUTION | — |
| MDGL | 35 | DEBT_DILUTION | -18% | +5% | 0.1 | — | — | NEGATIVE_FCF; DILUTION | — |
| ZYME | 35 | FCF_COLLAPSE | -145% | -1% | -0.5 | — | -30% | NEGATIVE_FCF; COLLAPSING_REVENUE | — |
| NVCR | 37 | FCF_COLLAPSE | -4% | +3% | — | — | +7% | NEGATIVE_FCF | — |
| WGS | 38 | FCF_COLLAPSE | -17% | +7% | -0.1 | — | +14% | NEGATIVE_FCF; DILUTION | — |
| SDGR | 39 | FCF_COLLAPSE | -57% | +1% | -0.3 | — | +11% | NEGATIVE_FCF | — |
| TARS | 39 | DEBT_DILUTION | +10% | +11% | -0.2 | — | +60% | DILUTION | — |
| BAX | 39 | DEBT_DILUTION | +6% | +1% | 4.6 | — | +3% | HIGH_LEVERAGE | — |
| SLAB | 40 | FCF_COLLAPSE | -1% | +2% | — | — | +13% | NEGATIVE_FCF | — |
| ADUS | 51 | DEBT_DILUTION | +11% | +6% | — | 22.0 | +8% | DILUTION | — |
| KLAC | 55 | DEBT_DILUTION | +28% | +887% | 0.3 | 37.5 | +12% | DILUTION | — |
| RIGL | 64 | DEBT_DILUTION | +26% | +7% | 0.1 | 2.3 | +10% | DILUTION | — |

## 4. Recommended pairs (0)

No pairs cleared all deterministic rules (same industry + gaps + corr≥0.50).

## 5. Gemini scope boundaries

- no borrow/locate -> pairs are research constructs
- no event calendar; gross_margin trend proxied by level vs industry median (no history)
- peer n<8 -> cohort percentiles suppressed to NaN
- scores static-quality only (INSUFFICIENT_HISTORY)
- Artifacts: `B:\projects\fundamental_stock_ranking\data\output\sector_report_v04_2026-11-06` — long_candidates.csv, short_candidates.csv, recommended_pairs.csv, exclusion_audit_log.csv, sector_inventory.parquet, report_manifest.json.

---

## 6. External review interpretation (Gemini)

Verdict from his review of this output (`rev/gemini_sector_report_v2_advices.md`):
**LRCX — meaningful** (ROIC +61%, FCF +21%, consistency 78.6 — high-quality
cyclical compounder; caveat: missing valuation percentile = coverage gap).
**DOCS — mixed / artifact risk** (FCF +51% but −79% industry-excess return —
needs verification whether structural selloff or data/price-basis issue).

Short pool: mostly FCF_COLLAPSE / DEBT_DILUTION per his thesis rules; he flags
that several leverage shorts (TFX 131.9x, XRAY 36.8x, AMLX −544.8x) may be
near-zero-EBITDA artifacts rather than true leverage — nde_effective shows the
net_debt/revenue fallback where EBITDA ≤ 0, treat with caution.

Must-fix (his list): investigate valuation coverage gaps (EV/E, P/E missing
on many names — fall back to ev_sales when EBITDA/earnings denominators fail);
verify DOCS/BSX-class large drawdowns against price reconstruction; exploratory
screening could relax the pair correlation floor (ρ≥0.35) while keeping ≥0.50
for hedge-grade pairs.
