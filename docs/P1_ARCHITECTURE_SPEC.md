# P1 Architecture Spec — Ranking Intelligence

**Status:** DRAFT — pending external (ChatGPT) methodology review (DEC-008)
**Author:** PM / System Architect
**Date:** 2026-08-31
**Predecessor:** P0 milestone complete (P0.1–P0.6, DEC-017)
**Gating decision:** DEC-008 — P1 implementation cannot begin until this spec
is reviewed and approved by external methodology review.

> This spec settles the open methodological questions for P1: historical
> score reconstruction, fundamental momentum, quality vs risk separation,
> confidence model, and relative ranking hierarchy. It is the single source
> of truth for P1 implementation. The coding agent receives task specs
> derived from this document — never this document directly.

---

## 1. Objective

P1 transforms the ranking from a **static snapshot** (current fundamentals →
composite score) into a **dynamic intelligence layer** (historical trajectory
→ momentum → quality/risk separation → confidence-adjusted ranking). The
output answers not just "how good are this company's fundamentals?" but also
"are they getting better or worse, and how confident are we?"

## 2. Current state (post-P0)

### What exists
- **Cross-sectional scoring** (`scorer.py`): winsorize → percentile → group
  scores → composite_score. 1125 tickers, 21 factors, 6 groups.
- **Data quality score**: percentage of non-missing factors, penalized when
  fewer than `min_historical_years` (5) of annual data exist.
- **Confidence-adjusted score**: `composite_score * (0.5 + 0.5 * dq/100)` —
  a linear soft multiplier.
- **Investment status** (`_investment_status`): a single classification mixing
  quality and risk (EXCEPTIONAL/GOOD/WATCH/WEAK/HIGH_RISK/INSUFFICIENT_DATA).
- **Momentum** (`momentum.py`): `score_change_1q`, `score_change_1y`,
  `quality_trend`, `fundamental_momentum` — currently computed by comparing
  `composite_score` across `ranking_results` analysis dates. **Only 3
  analysis dates exist** (2026-08-23, 24, 29), so momentum is effectively
  non-functional.
- **Quadrant** (`quadrant.py`): STAR/WATCH/TURNAROUND/AVOID based on
  composite_score ≥ 60 and fundamental_momentum ≥ 0. Currently produces
  AVOID for everything (momentum is null/0).
- **Flags** (`flags.py`): 7 red flags + 6 positive flags, unstructured
  string lists.
- **Relative ranks**: global/sector/industry/peer rank + count + best_in_*.

### What is missing (the P1 gap)
1. **Historical factor scores** — no historical snapshots of composite_score
   at past analysis dates. The data exists (FY2016–FY2027, median 11 years
   per CIK) but `fundamental_metrics` has only one analysis_date (2026-08-29).
2. **Fundamental momentum** — the current approach (diff ranking_results
   across dates) requires multiple ranking runs at different dates. A
   reconstruction approach is needed.
3. **Quality vs risk separation** — `investment_status` conflates quality
   and risk into one label.
4. **Confidence model** — the linear `composite * (0.5 + 0.5 * dq/100)` is
   economically crude; moderate data incompleteness (dq=60) halves the
   effective score.
5. **Relative ranking hierarchy** — `best_in_*` lacks a meaningfulness
   threshold (a 1-company industry can be "best in industry").

## 3. Data availability for historical reconstruction

- `normalized_facts`: 9.4M rows, 1123 CIKs, FY2016–FY2027, filed 2015–2026.
  Forms: 10-K (2.77M), 10-Q (6.5M), 20-F (62K), 10-K/A (30K), 10-Q/A (25K).
- Historical depth: median 11 distinct fiscal years per CIK; 808 CIKs have
  11 years; 36 have 12; 8 have only 1.
- `fundamental_metrics`: 1 analysis_date (2026-08-29), 1125 tickers.
- `ranking_results`: 3 analysis_dates (2026-08-23, 24, 29) — too recent for
  meaningful momentum.

**Key architectural decision:** Historical score reconstruction must use
**point-in-time `normalized_facts`** at synthetic past analysis dates, NOT
multiple `ranking_results` runs. The data is there; we need to replay the
metrics + scoring pipeline at past dates.

## 4. P1.1 — Historical factor scores

### Problem
To compute momentum, we need composite_score at past points in time. But
`fundamental_metrics` has only one analysis_date. Running the full pipeline
at N past dates is expensive and produces cross-sectional scores that depend
on the universe at each date (survivorship bias).

### Approach: Historical snapshot reconstruction
For each ticker, reconstruct what its factor values and composite_score
**would have been** at a series of past analysis dates, using only facts
available at each date (point-in-time).

**Snapshot dates:** Quarterly, going back `max_history_years` (default 3).
For analysis_date 2026-08-29, snapshots at:
- 2026-05-29 (1 quarter ago)
- 2026-02-28 (2 quarters ago / 1y ago if 2025-08-29)
- 2025-08-29 (1 year ago)
- 2025-05-29 (1y + 1q)
- 2025-02-28 (1y + 2q)
- 2024-08-29 (2 years ago)
- 2023-08-29 (3 years ago)

That's 7 snapshots for 3 years of history. The exact dates can be
configurable (`history_snapshots: quarterly, max_years: 3`).

### Cross-sectional vs per-ticker reconstruction
**Critical decision:** The composite_score is cross-sectional — it depends
on the universe of tickers at each date. Two options:

**Option A (per-ticker, recommended):** Reconstruct each ticker's **factor
values** at each snapshot date (using point-in-time facts), then compute a
**per-ticker historical composite** using the SAME factor weights but a
**fixed percentile baseline** (the current universe's winsorization
percentiles). This avoids survivorship bias (we don't reconstruct the past
universe) and produces a comparable trajectory. The historical composite is
NOT identical to what a past ranking run would have produced (different
universe), but it IS a consistent measure of "where this company's
fundamentals stood relative to today's benchmark."

**Option B (full cross-sectional replay):** Reconstruct the full universe at
each snapshot date and re-run cross-sectional scoring. More accurate but
expensive (7× the compute) and introduces survivorship bias (only companies
that exist today have historical scores).

**Recommendation: Option A.** The trajectory is what matters for momentum,
not the absolute level. Option A is cheaper, avoids survivorship bias, and
produces a consistent per-ticker time series. The tradeoff (historical
composite ≠ past ranking composite) is documented and acceptable for
momentum purposes.

### Restatement handling
- Facts are point-in-time: only `filed <= snapshot_date` facts are used.
- If a company filed a 10-K/A (amendment) after the snapshot date, the
  amendment is NOT used for that snapshot (it wasn't available). The original
  10-K values are used. This is correct PIT behavior.
- If a company restated a prior period in a later filing, the later filing's
  values for that prior period are used ONLY at snapshot dates after the
  later filing was filed. This is correct PIT behavior (you saw the restated
  value only after it was filed).

### Missing history handling
- A ticker with insufficient facts at a snapshot date gets `NaN` for that
  snapshot's factor values and composite.
- `INSUFFICIENT_HISTORY` is assigned when fewer than `min_history_snapshots`
  (default 2) non-NaN snapshots exist. This is reported, not silently
  filled.

### Output
New table `historical_scores`:
- `(ticker, snapshot_date, composite_score, growth_score,
  profitability_score, cash_generation_score, balance_sheet_score,
  shareholder_quality_score, stability_score, data_quality_score)`
- One row per (ticker, snapshot_date). 1125 tickers × 7 snapshots ≈ 7875
  rows (plus current = 8 snapshots).
- Stored in DuckDB; queryable for trajectory analysis.

### Implementation
- New `ranking/historical.py`: `reconstruct_historical_scores(db,
  analysis_date, ranking_cfg, app_config) -> pd.DataFrame`.
- Reuses `MetricsEngine.calculate(analysis_date=snapshot_date)` for each
  snapshot, then applies the current universe's winsorization percentiles
  (cached from the current run) to compute per-ticker historical composites.
- The current universe's winsorization bounds are computed once (from the
  current analysis_date run) and reused for all snapshots. This ensures the
  trajectory reflects "change in fundamentals" not "change in universe
  composition."

## 5. P1.2 — Fundamental momentum

### Definition
Fundamental momentum is the **trajectory of the composite score over time**,
NOT the change in raw revenue or earnings. The conceptual model:

```
historical financial observations
→ historical factor scores (P1.1)
→ historical composite scores
→ score trajectory
→ fundamental momentum
```

### Metrics
- `score_change_1q`: composite_score(now) - composite_score(1q ago).
- `score_change_1y`: composite_score(now) - composite_score(1y ago).
- `quality_trend`: categorical label from `score_change_1q`:
  - IMPROVING: `score_change_1q > threshold_improving` (default +3.0)
  - DETERIORATING: `score_change_1q < threshold_deteriorating` (default -3.0)
  - STABLE: otherwise
  - INSUFFICIENT_HISTORY: fewer than `min_history_snapshots` non-NaN
    snapshots.
- `fundamental_momentum`: a composite momentum signal, not just 1q diff.
  Formula (to be reviewed):
  ```
  momentum = 0.5 * score_change_1q + 0.3 * score_change_1y + 0.2 * slope
  ```
  where `slope` is the linear regression slope of composite_score over all
  available snapshots (normalized to per-quarter rate). This captures both
  short-term change and longer-term trend.
- `momentum_confidence`: fraction of snapshots that are non-NaN (0.0–1.0).
  Low confidence → momentum is less reliable.

### What momentum is NOT
- NOT price momentum (no market data used).
- NOT raw revenue/earnings change (that's already in `revenue_growth`).
- NOT a re-ranking (the cross-sectional percentile at each snapshot is
  relative to today's benchmark, not the past universe).

### Quadrant (revised)
The quadrant classifier is updated to use the new `fundamental_momentum`:

| | Momentum > 0 (IMPROVING) | Momentum ≤ 0 (DETERIORATING) |
|---|---|---|
| Quality ≥ 60 (HIGH) | HIGH_QUALITY_IMPROVING | HIGH_QUALITY_DETERIORATING |
| Quality < 60 (LOW) | LOW_QUALITY_IMPROVING | LOW_QUALITY_DETERIORATING |

- `quadrant` replaces the old STAR/WATCH/TURNAROUND/AVOID labels.
- `quadrant_intensity`: how far from the thresholds (quality_dev * 0.5 +
  momentum_dev * 0.5, scaled 0–100).
- If `INSUFFICIENT_HISTORY`: quadrant = `INSUFFICIENT_HISTORY`, intensity = 0.

### Configuration
New `config/ranking.yaml` section:
```yaml
momentum:
  history_snapshots: quarterly  # quarterly | monthly
  max_history_years: 3
  min_history_snapshots: 2
  threshold_improving: 3.0
  threshold_deteriorating: -3.0
  momentum_weights:
    score_change_1q: 0.5
    score_change_1y: 0.3
    slope: 0.2
```

## 6. P1.3 — Quality vs risk separation

### Problem
The current `investment_status` mixes quality (composite_score, positive
flags) and risk (red flags, data quality) into one label. A company can be
high-quality AND high-risk, but the current model forces it into one bucket.

### Approach: Two independent classifications
- `quality_status`: based on composite_score and data quality.
- `risk_status`: based on red flags, leverage, data quality, and momentum.

### Quality status
```
EXCEPTIONAL:  composite ≥ 80 AND dq ≥ 80
EXCELLENT:    composite ≥ 70 AND dq ≥ 70
GOOD:         composite ≥ 60 AND dq ≥ 60
AVERAGE:      composite ≥ 50 AND dq ≥ 50
WEAK:         composite ≥ 40 AND dq ≥ 40
POOR:         composite < 40 OR dq < 40
INSUFFICIENT_DATA: dq < 30
```
Thresholds are configuration-driven (`config/quality_status.yaml` or section
in `ranking.yaml`).

### Risk status
```
NORMAL:       red_flag_count = 0 AND no HIGH/CRITICAL flags
CAUTION:      red_flag_count ≤ 2 AND no CRITICAL flags
HIGH_RISK:    red_flag_count ≥ 3 OR any HIGH flag
CRITICAL:     any CRITICAL flag (e.g., NEGATIVE_EQUITY + COLLAPSING_REVENUE)
INSUFFICIENT_DATA: dq < 30
```
Risk is independent of quality — a company can be EXCELLENT quality and
HIGH_RISK (e.g., great fundamentals but heavily leveraged).

### Flag severity upgrade
The current flags (`flags.py`) need severity levels:
- LOW: e.g., LOW_DATA_CONFIDENCE
- MEDIUM: e.g., DILUTION, COLLAPSING_REVENUE
- HIGH: e.g., HIGH_LEVERAGE, NEGATIVE_FCF
- CRITICAL: e.g., NEGATIVE_EQUITY (combination of multiple HIGH flags)

Severity is configuration-driven.

### Migration
- `investment_status` is **retained** for backward compatibility but
  **deprecated**. It is derived from `quality_status` + `risk_status`:
  - EXCEPTIONAL + NORMAL → EXCEPTIONAL
  - GOOD/EXCELLENT + NORMAL → GOOD
  - any + HIGH_RISK/CRITICAL → HIGH_RISK
  - WEAK/POOR + any → WEAK
  - INSUFFICIENT_DATA → INSUFFICIENT_DATA
- New code should use `quality_status` and `risk_status` independently.

## 7. P1.4 — Confidence model

### Problem
The current `confidence_adjusted_score = composite * (0.5 + 0.5 * dq/100)`
is a linear multiplier. At dq=60, the effective score is 80% of composite.
At dq=40, it's 70%. At dq=20, it's 60%. This is too gentle at the low end
and too harsh in the middle.

### Approach: Soft multiplier + hard eligibility threshold
```
if dq < eligibility_threshold (default 25):
    confidence_adjusted_score = NaN  # ineligible
    eligible = False
else:
    # soft multiplier: gentle in the middle, steep at the low end
    multiplier = 1.0 / (1.0 + exp(-k * (dq - midpoint)))
    # scaled so that multiplier=1.0 at dq=100, multiplier≈0.5 at dq=midpoint
    confidence_adjusted_score = composite * multiplier
    eligible = True
```
Parameters (configuration-driven):
- `eligibility_threshold`: 25 (below this, ineligible)
- `midpoint`: 60 (the dq at which the multiplier is 0.5)
- `k`: 0.05 (steepness)

At dq=100: multiplier ≈ 1.0 (no penalty).
At dq=80: multiplier ≈ 0.95 (slight penalty).
At dq=60: multiplier = 0.5 (moderate penalty — this is the midpoint).
At dq=40: multiplier ≈ 0.05 (severe penalty).
At dq=25: ineligible (NaN).

**This is harsher than the current model at the low end** (dq=40 → 0.05x
vs current 0.70x), which is intentional: a company with 40% data
completeness should not be a top research candidate. But it preserves the
raw `composite_score` for transparency.

### Alternative considered: piecewise linear
A piecewise linear model (100% above dq=80, linear ramp down to 0 at
dq=25) is simpler but less smooth. The logistic model is preferred for
smoothness and because it naturally creates a "knee" at the midpoint.

### Output
- `composite_score` (raw, unchanged — always available).
- `data_quality_score` (unchanged).
- `confidence_adjusted_score` (new formula).
- `eligible` (boolean — new; false if dq < threshold).
- `confidence_multiplier` (the multiplier value — new, for transparency).

### Tests
- dq=100: multiplier ≈ 1.0, eligible.
- dq=80: multiplier ≈ 0.95, eligible.
- dq=60: multiplier = 0.5, eligible.
- dq=40: multiplier ≈ 0.05, eligible.
- dq=25: ineligible (NaN).
- dq=10: ineligible (NaN).

## 8. Relative ranking hierarchy (P1.5)

### Problem
`best_in_industry` is true for rank 1 in the industry, even if the industry
has only 1 company. This is not meaningful.

### Approach: Meaningful leader fields
- `best_in_{level}`: true if rank == 1 AND group_n >=
  `min_meaningful_group_size` (default 5).
- `best_in_{level}_meaningful`: same as `best_in_{level}` but explicitly
  requires the minimum group size. (Redundant with the above, but makes the
  semantics explicit in the column name.)
- `{level}_rank`, `{level}_rank_n`, `{level}_percentile`: already exist.
- New: `{level}_rank_meaningful` (boolean: rank_n >= min_meaningful_group_size).

### Configuration
```yaml
ranking:
  min_meaningful_group_size: 5
```

### Scope
This is a small change — just adding the meaningfulness check to the
existing `_add_group_rank` function in `scorer.py`. It can be bundled with
P1.1 or done as a standalone task.

## 9. Implementation sequencing

P1 is broken into 5 tasks, each with its own task spec, coding subagent,
and QA validation:

| Task | Title | Depends on | Estimated complexity |
|------|-------|------------|---------------------|
| P1.1 | Historical factor scores (snapshot reconstruction) | — | High |
| P1.2 | Fundamental momentum (trajectory + quadrant) | P1.1 | Medium |
| P1.3 | Quality vs risk separation (flags severity + dual status) | — | Medium |
| P1.4 | Confidence model (logistic multiplier + eligibility) | — | Low |
| P1.5 | Relative ranking hierarchy (meaningful leader fields) | — | Low |

**Recommended order:** P1.4 → P1.5 → P1.3 → P1.1 → P1.2

- P1.4 and P1.5 are low-complexity, independent, and can be done first to
  build momentum.
- P1.3 (quality/risk separation) is independent of P1.1/P1.2 and can be
  done in parallel.
- P1.1 (historical scores) is the highest-complexity task and the
  prerequisite for P1.2 (momentum).
- P1.2 (momentum + quadrant) depends on P1.1 and is the capstone.

## 10. No-silent-change rule

P1 changes the investment score itself. The following are **methodology
changes** that require DECISION_LOG entries and external review:

1. **Historical composite ≠ past ranking composite** (P1.1 Option A). The
   historical score uses today's winsorization baseline, not the past
   universe's. This is a deliberate choice for trajectory consistency.
2. **Momentum formula** (P1.2): `0.5 * 1q + 0.3 * 1y + 0.2 * slope`. The
   weights are heuristic and must be reviewed.
3. **Quality/risk separation** (P1.3): replaces `investment_status` with
   two independent classifications. `investment_status` is retained
   (deprecated) for backward compatibility.
4. **Confidence model** (P1.4): replaces the linear multiplier with a
   logistic function. The `confidence_adjusted_score` values will change
   for most tickers. This is a deliberate methodology change.
5. **Quadrant labels** (P1.2): STAR/WATCH/TURNAROUND/AVOID →
   HIGH_QUALITY_IMPROVING / HIGH_QUALITY_DETERIORATING /
   LOW_QUALITY_IMPROVING / LOW_QUALITY_DETERIORATING.

**Regression strategy:** Because P1 intentionally changes scores, the
P0 regression baseline (composite_score unchanged) does NOT apply. Instead:
- P1.1/P1.2: `composite_score` for the current analysis_date must remain
  unchanged (historical reconstruction is additive, not modifying current
  scores).
- P1.3: `investment_status` must be derivable from `quality_status` +
  `risk_status` (backward-compatible mapping).
- P1.4: `confidence_adjusted_score` will change. The old formula is retained
  as `confidence_adjusted_score_legacy` for one release for comparison.
- P1.5: `best_in_*` semantics change (now requires min group size). This is
  a deliberate correction, not a regression.

## 11. Open questions for external review

1. **Historical reconstruction approach (Option A vs B).** Is per-ticker
   reconstruction with a fixed winsorization baseline acceptable, or does
   the reviewer require full cross-sectional replay (Option B)? The
   tradeoff is survivorship bias avoidance (A) vs historical accuracy (B).

2. **Momentum formula weights.** `0.5 * 1q + 0.3 * 1y + 0.2 * slope` — are
   these weights reasonable? Should slope have higher weight? Should we
   use a different functional form (e.g., exponential weighting)?

3. **Momentum thresholds.** IMPROVING > +3.0, DETERIORATING < -3.0 — are
   these thresholds appropriate for a 0–100 composite score? Too tight?
   Too loose?

4. **Quality status thresholds.** EXCEPTIONAL ≥ 80, EXCELLENT ≥ 70, etc.
   — are these the right cutoffs? Should they be percentile-based (top 10%
   = EXCEPTIONAL) rather than absolute?

5. **Risk status thresholds.** red_flag_count ≥ 3 = HIGH_RISK — is count
   the right measure, or should it be severity-weighted?

6. **Confidence model parameters.** midpoint=60, k=0.05,
   eligibility_threshold=25 — are these appropriate? Is the logistic form
   better than piecewise linear?

7. **Flag severity assignments.** Which flags are LOW/MEDIUM/HIGH/CRITICAL?
   Is NEGATIVE_EQUITY always CRITICAL, or only in combination with other
   flags?

8. **Quadrant threshold.** Quality ≥ 60 for "high quality" — is this the
   right cutoff? Should it be the median composite_score (which is ~50)?

9. **Snapshot frequency.** Quarterly snapshots for 3 years (7 snapshots) —
   is this sufficient? Should we go back further (5 years)? Should
   snapshots be monthly for the first year?

10. **`investment_status` deprecation.** Is retaining it as a derived field
    acceptable, or should it be removed entirely (breaking change)?

## 12. P1 exit criteria (from ChatGPT master spec §15)

- [ ] Fundamental momentum is populated correctly
- [ ] Historical score trajectory works
- [ ] Quadrants are valid
- [ ] Quality/risk are separate
- [ ] Confidence model documented/tested
- [ ] Global/sector/industry/peer ranks are semantically correct
- [ ] Benchmark provenance works
- [ ] Full 1125-security test run passes

## 13. Validation report (from ChatGPT master spec §25)

After P1 completion, the validation report must include:
- Universe: configured/ingested/ranked securities
- Data integrity: duplicates, missing fiscal period, missing filing
  provenance, missing critical metrics
- Classification: sector/industry/peer coverage, unknown classifications
- Ranking: score distribution, percentile distribution, quality-status
  distribution, risk-status distribution
- Momentum: historical-score coverage, momentum coverage, quadrant
  distribution
- Benchmarks: source distribution, fallback count, sample-size distribution
- Flags: positive/red/critical flag counts
- Output: row count, unique securities, duplicates, null count for
  mandatory columns

## 14. Files likely affected

| File | P1 task | Change |
|------|---------|--------|
| `ranking/historical.py` (new) | P1.1 | Historical snapshot reconstruction |
| `ranking/momentum.py` | P1.2 | Rewrite to use historical_scores; new momentum formula |
| `ranking/quadrant.py` | P1.2 | New quadrant labels; INSUFFICIENT_HISTORY handling |
| `ranking/scorer.py` | P1.3, P1.4, P1.5 | quality_status, risk_status, confidence model, meaningful leaders |
| `ranking/flags.py` | P1.3 | Flag severity levels |
| `config/ranking.yaml` | P1.2, P1.3, P1.4, P1.5 | momentum, quality_status, risk_status, confidence, min_meaningful_group_size |
| `storage/duckdb.py` | P1.1 | historical_scores table |
| `cli.py` | P1.1, P1.2 | Wire historical reconstruction + momentum into rank/pipeline |
| `validation/data_quality.py` | P1.2 | Add momentum/historical coverage to validation report |
| `tests/unit/test_historical.py` (new) | P1.1 | Historical reconstruction tests |
| `tests/unit/test_momentum.py` (new) | P1.2 | Momentum formula tests |
| `tests/unit/test_quality_risk.py` (new) | P1.3 | Quality/risk separation tests |
| `tests/unit/test_confidence.py` (new) | P1.4 | Confidence model tests |

## 15. Risks

- **P1.1 compute cost.** Reconstructing 7 snapshots × 1125 tickers requires
  running `MetricsEngine.calculate()` 7 times. Each run loads
  `normalized_facts` (9.4M rows) and pivots. Estimated 7 × 30s = 3.5 min
  on the runtime DB. Acceptable but not fast. Optimization: cache the
  facts DataFrame across snapshots (only the PIT filter changes).

- **Survivorship bias (Option A).** Historical scores are computed only for
  tickers that exist today. Companies that went bankrupt or were acquired
  are not in the universe. This is acceptable for a stock-ranking tool
  (you can only buy existing stocks) but must be documented.

- **Restatement complexity.** A company may file a 10-K in 2024 that
  restates 2022 values. At snapshot 2023-08-29, the 2022 values are the
  ORIGINAL (pre-restatement) values. At snapshot 2024-08-29, the 2022
  values are the RESTATED values. This is correct PIT behavior but may
  cause the historical trajectory to shift. This is a feature, not a bug —
  it reflects what an investor actually saw at each point in time.

- **`confidence_adjusted_score` change.** P1.4 changes the formula, which
  changes the values. Any downstream code or analysis using
  `confidence_adjusted_score` will see different values. Mitigated by
  retaining the old formula as `confidence_adjusted_score_legacy` for one
  release.

- **`investment_status` deprecation.** Retaining it as a derived field
  means the old values are approximately preserved (via the mapping in
  §6). But the mapping is not exact (e.g., WATCH no longer exists as a
  distinct status). Users of the old field should migrate to
  `quality_status` + `risk_status`.
