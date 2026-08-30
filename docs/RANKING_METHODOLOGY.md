# Ranking Methodology

Authoritative description of how a company is scored. Any change to anything
in this document requires a `DECISION_LOG.md` entry and an explicit task
(no-silent-change rule, PROJECT_CHARTER.md §8).

## 1. Pipeline

```
config → ingest (SEC submissions + companyfacts) → normalize (XBRL→metric)
       → periods (annual / YTD / TTM) → metrics (per ticker, point-in-time)
       → peer metrics → score_universe → store_ranking → export
```

`analysis_date` is point-in-time: only facts with `filed <= analysis_date` are
used. `analysis_date` means "after market close on this date" (filed-date
based, not event-date based — see DEBT-006).

## 2. Factor groups and weights (`config/ranking.yaml`)

| Group | Weight | Factors |
|-------|--------|---------|
| Growth | 25% | `revenue_growth`, `revenue_cagr`, `eps_growth`, `fcf_growth` |
| Profitability | 30% | `gross_margin`, `operating_margin`, `net_margin`, `roe`, `roa`, `roic` |
| Cash generation | 20% | `fcf_margin`, `ocf_to_net_income`, `fcf_growth` |
| Balance sheet | 15% | `current_ratio`, `debt_to_equity`, `net_debt_to_ebitda`, `net_debt` |
| Shareholder quality | 5% | `share_dilution` |
| Stability | 5% | `revenue_growth_consistency`, `operating_margin_stability`, `fcf_consistency` |

Note: `fcf_growth` appears in both Growth and Cash generation (intentional, per
config).

## 3. Scoring steps

1. **Winsorization** — each factor clipped at the 5th/95th percentiles
   (`winsorize_percentiles`).
2. **Cross-sectional percentile** — every factor converted to a 0–100 score
   across the whole universe (`normalization: cross_sectional_percentile`).
   The percentile is **economically direction-neutral** (DEC-004): it only
   measures "higher than X% of the universe".
3. **Inverse factors** — `share_dilution`, `debt_to_equity`,
   `net_debt_to_ebitda`, `net_debt` are inverted in the **scoring layer** so
   that lower raw values score higher. Inversion is not applied inside the
   percentile itself.
4. **Missing-factor policy** — missing values receive a neutral 50 score
   (`missing_factor_policy: neutral`).
5. **Group scoring** — each group is the weighted mean of its factor
   percentiles.
6. **Composite** — weighted sum of groups.
7. **Data quality** — percentage of ranking factors that are non-missing,
   penalized when fewer than `min_historical_years` of annual data are
   available. Per-group coverage columns exist (`growth_coverage`, etc.) plus
   `missing_factors`.
8. **Ranking** — sort by composite score; ties broken by data quality.

## 4. Relative metrics (peer / industry / sector / global)

- Computed in `ranking/peer.py` and `ranking/scorer.py`.
- Each relative metric carries provenance `*_level` ∈
  {PEER_GROUP, INDUSTRY, SECTOR, GLOBAL, NONE}, `*_group`, `*_n` (DEC-005).
- `Unknown` peer group → no peer-relative metrics; `level=NONE`, `n=NaN`
  (DEC-003). Same for `Unknown` industry.
- Percentile calculation is **not** changed for small samples (DEC-006); small
  n is surfaced via `*_n` and will be weighted by a future
  benchmark-reliability layer (DEBT-001/DEBT-002), not by altering the
  percentile.

## 5. Three layers that must not be conflated

1. **Statistical validity** — can we calculate the statistic?
2. **Benchmark reliability** — how much confidence in the comparison? (not yet
   implemented; DEBT-002)
3. **Investment significance** — should this comparison affect ranking/status?
   (downstream screening layer, P2)

## 6. TTM derivation

`fundamentals/periods.py`: `classify_period`, `derive_quarter` (from YTD and
prior-YTD), `build_ttm` (last four valid fiscal quarters). `MetricsEngine`
uses TTM for `revenue`, `operating_income`, `net_income`,
`operating_cash_flow`, `capital_expenditure` when the latest 10-K was filed
more than 6 months before `analysis_date`. TTM `revenue_growth` is vs
prior-year TTM.

## 7. Classification (labels only, not within-sector scoring)

`SectorClassifier.classify()` returns `(investment_sector, investment_industry,
peer_group)` from SIC via `config/sic_sectors.yaml` with overrides; unknown
SICs stay `Unknown` (DEC-002). Scoring is **cross-sectional across the whole
universe**; within-sector ranking is not applied. Sector/industry/peer labels
feed relative metrics, exports, and LLM packs.

## 8. Quadrant classifier (commit `5dd6776`)

2×2 classifier producing `STAR`, `WATCH`, `TURNAROUND`, `AVOID` plus
`quadrant_intensity`. Methodology details to be confirmed against
`ranking/quadrant.py` before P1 (record as a follow-up).

## 9. What is explicitly NOT in the methodology yet

- Fundamental momentum (P1.2, gated; DEBT-004).
- Historical factor scores (P1.1, gated).
- Confidence model using benchmark reliability (P1.4; DEBT-002).
- Sector-specific factor models for banks/insurers/REITs (older v0.1 #8).
- Valuation (P3).
