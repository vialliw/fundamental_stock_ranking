# P1 Architecture Spec v5 — Ranking Intelligence

**Status:** APPROVED v5 — final methodology specification (DEC-008 PASSED)
**Author:** PM / System Architect
**Date:** 2026-08-31
**Predecessor:** P0 milestone complete (P0.1–P0.6, DEC-017)
**Replaces:** P1 Architecture Spec v4 (commit `7ce009a`)
**Gating decision:** DEC-008 — P1 implementation cannot begin until this spec
passes the final external "P1 methodology gate."

> This spec settles the open methodological questions for P1: historical
> score reconstruction, fundamental momentum, quality vs risk separation,
> confidence model, and relative ranking hierarchy. It is the single source
> of truth for P1 implementation. The coding agent receives task specs
> derived from this document — never this document directly.
>
> **v5 changes:** Addresses the 2 important issues and 7 clarifications from
> the fourth external review (chatgpt.review.P1_ARCHITECTURE_SPEC4.md). Key
> fixes: (1) percentile out-of-range semantics no longer claimed to match
> pandas for external observations — parity guarantee covers in-range only;
> (2) `available_date` declared canonical PIT field, `filed` is provenance;
> (3) parity test strengthened to compare raw + winsorized values; (4)
> historical DQ explicitly PIT; (5) risk flags deduplicated by code. See §16.

---

## 1. Objective

P1 transforms the ranking from a **static snapshot** (current fundamentals →
composite score) into a **dynamic intelligence layer** (historical trajectory
→ momentum → quality/risk separation → confidence-adjusted ranking). The
output answers not just "how good are this company's fundamentals?" but also
"are they getting better or worse, and how confident are we?"

The ultimate goal is **decision usefulness**: enabling users to quickly
identify strong quality candidates (high quality + improving), deteriorating
quality (high quality + declining), turnarounds (low quality + improving),
and avoids (low quality + declining) — with a second dimension of data
confidence distinguishing trustworthy signals from insufficient evidence.

## 2. Current state (post-P0)

### What exists
- **Cross-sectional scoring** (`scorer.py`): winsorize → percentile → group
  scores → composite_score. 1125 tickers, 21 factors, 6 groups.
- **Data quality score**: percentage of non-missing factors, penalized when
  fewer than `min_historical_years` (5) of annual data exist.
- **Confidence-adjusted score**: `composite_score * (0.5 + 0.5 * dq/100)` —
  a linear soft multiplier. At DQ=100 → 1.00×; DQ=80 → 0.90×; DQ=60 →
  0.80×; DQ=40 → 0.70×; DQ=20 → 0.60×. (Corrected per review Issue 2.)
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
  string lists, no severity levels.
- **Relative ranks**: global/sector/industry/peer rank + count + best_in_*.
  `best_in_*` is true for rank 1 regardless of group size.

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
   economically crude; it never fully penalizes low data quality (DQ=20
   still gets 0.60×) and never makes a security ineligible.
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

### 4.1 Problem
To compute momentum, we need composite_score at past points in time. But
`fundamental_metrics` has only one analysis_date. Running the full pipeline
at N past dates is expensive and produces cross-sectional scores that depend
on the universe at each date.

### 4.2 Approach: Historical snapshot reconstruction
For each ticker, reconstruct what its factor values and composite_score
**would have been** at a series of past analysis dates, using only facts
available at each date (point-in-time).

### 4.3 Trajectory anchor snapshots (corrected per review Issue 3)
The snapshots are **not quarterly** — they are irregularly spaced trajectory
anchors designed to capture the score trajectory at meaningful intervals:

| Anchor | Offset from analysis_date | Purpose |
|--------|--------------------------|---------|
| 1Q | -3 months | Short-term change |
| 2Q | -6 months | Short-term trend |
| 1Y | -12 months | Year-over-year change |
| 1Y+1Q | -15 months | Intermediate trend |
| 1Y+2Q | -18 months | Intermediate trend |
| 2Y | -24 months | Medium-term trend |
| 3Y | -36 months | Long-term trend |

For analysis_date 2026-08-29, the 7 anchor dates are:
- 2026-05-29 (1Q), 2026-02-28 (2Q), 2025-08-29 (1Y), 2025-05-29 (1Y+1Q),
  2025-02-28 (1Y+2Q), 2024-08-29 (2Y), 2023-08-29 (3Y)

Plus the current analysis_date = 8 total observations per ticker.

**Configuration:**
```yaml
momentum:
  trajectory_anchors: [1Q, 2Q, 1Y, 1Y+1Q, 1Y+2Q, 2Y, 3Y]
  max_history_years: 3
  min_history_snapshots: 2
```

The terminology is "trajectory anchor snapshots," NOT "quarterly." The
irregular spacing is intentional — fundamental data is noisy at quarterly
resolution, and the anchors prioritize the 1Q/1Y/2Y/3Y comparisons that
matter most for momentum.

### 4.4 Cross-sectional vs per-ticker reconstruction
**Critical decision:** The composite_score is cross-sectional — it depends
on the universe of tickers at each date. Two options:

**Option A (per-ticker, recommended):** Reconstruct each ticker's **factor
values** at each anchor date (using point-in-time facts), then compute a
**per-ticker historical composite** using the SAME factor transformation
logic as current scoring, but with a **frozen reference distribution** from
the current universe. This avoids the cost and bias of reconstructing the
past universe and produces a comparable per-ticker trajectory.

**Option B (full cross-sectional replay):** Reconstruct the full universe at
each anchor date and re-run cross-sectional scoring. More historically
accurate but expensive (7× compute) and introduces the question of which
companies existed at each past date.

**Recommendation: Option A.** The trajectory is what matters for momentum,
not the absolute level. Option A is cheaper and produces a consistent
per-ticker time series.

### 4.5 Survivorship bias (corrected per review Issue 7)
Option A does **not** eliminate survivorship bias. It **intentionally
accepts** survivorship bias for the historical company set (only today's
1125 tickers have historical scores), while **avoiding additional bias**
from reconstructing historical cross-sectional universes. Companies that
went bankrupt or were acquired are not in the historical series. This is
acceptable for a stock-ranking tool (you can only buy existing stocks) but
is documented as a known limitation.

### 4.6 Frozen reference distribution (corrected per review Issue 5 + v2 review Issue 2)
**Historical scoring MUST reuse the exact same factor transformation and
weighting logic as current scoring, with the reference distribution frozen
from the current analysis universe. No alternative normalization formula
may be introduced.**

The following parameters are computed once from the current analysis_date
run and frozen for all historical snapshots:

1. **Winsorization bounds** — for each factor, the P5 and P95 values from
   the current universe (computed via the same `quantile(interpolation="lower")`
   and `quantile(interpolation="higher")` logic as the current scorer).
   Historical factor values are clipped to these bounds BEFORE percentile
   mapping.
2. **Percentile mapping** — the current universe's empirical distribution
   for each factor. The frozen reference is the sorted array of
   current-universe winsorized values for each factor. A historical factor
   value is mapped to a percentile by the exact procedure below.
3. **Factor direction** — `inverse_factors` are inverted the same way
   (`100 - percentile`) for historical scores.
4. **Group weighting** — the same `config/ranking.yaml` group weights.
5. **Missing-factor handling** — missing historical values receive neutral
   50 (same `missing_factor_policy: neutral`).

#### Exact historical percentile procedure

**Implementation requirement (per reviews v3 + v4):** The current scorer's
percentile transformation MUST be refactored into a single reusable
function — `percentile_from_reference(reference_values, x)` — that BOTH
the current scorer and the historical engine call. There is ONE percentile
implementation, not two. Do NOT create separate `current_percentile()` and
`historical_percentile()` functions that could drift apart.

Given:
- `reference_values`: the frozen array of current-universe winsorized
  values for a factor (length N, may contain NaN which are dropped → N').
- `x`: a historical factor value (already winsorized/clipped to frozen
  bounds, therefore expected to lie within the reference range).

```
def percentile_from_reference(reference_values, x):
    if x is NaN:
        return NaN  # → neutral 50 downstream
    clean = [v for v in reference_values if not is_nan(v)]  # drop NaN
    N = len(clean)
    if N == 0:
        return NaN
    n_less = sum(1 for v in clean if v < x)
    n_equal = sum(1 for v in clean if v == x)
    average_rank = n_less + (n_equal + 1) / 2
    percentile = average_rank / N * 100
    return percentile
```

**This uses `/ N`** to match `pandas.rank(pct=True, method="average")`
semantics for values within the reference range. This is the denominator
the current scorer uses, and it is what makes the P1.1 current-date parity
test possible.

**In-range behavior (parity-guaranteed):** For x within [min, max] of the
reference, this produces exactly the same percentile as the current scorer
would for the same value. This is the behavior that matters for P1.1
parity.

**Tie handling:** Average rank (matches `pandas.rank(pct=True, method="average")`).
For the example (reference = [10, 20, 20, 30, 40], x = 20): n_less=1,
n_equal=2, average_rank = 1 + 1.5 = 2.5, percentile = 2.5 / 5 * 100 = 50%.

**Out-of-range behavior (deterministic but NOT parity-guaranteed):**
Historical values are clipped to frozen winsorization bounds before
percentile mapping, so out-of-range values should not occur in practice.
If they do (e.g., due to floating-point edge cases), the function handles
them deterministically: below-min → `0.5 / N * 100`, above-max →
`(N + 0.5) / N * 100` (clipped to [0, 100] after). This behavior is NOT
claimed to replicate pandas behavior for external observations — it is a
deterministic fallback. The parity guarantee covers only in-range values.

**NaN handling:** If x is NaN, the percentile is NaN, and the downstream
missing-factor policy assigns neutral 50 (same as current scorer).

**Deterministic fixture test (in-range, parity-guaranteed):**
```
reference = [10, 20, 20, 30, 40]  # N=5
x=10 → percentile = 1/5 * 100 = 20%
x=20 → percentile = 2.5/5 * 100 = 50%
x=30 → percentile = 4/5 * 100 = 80%
x=40 → percentile = 5/5 * 100 = 100%
x = NaN → NaN → neutral 50
```

**Out-of-range fixture test (deterministic, not parity-guaranteed):**
```
x < 10 → 0.5/5 * 100 = 10%  (deterministic fallback)
x > 40 → 5.5/5 * 100 = 110% → clipped to 100%  (deterministic fallback)
```

**What this means concretely:** A historical ROIC of 20% is clipped to the
frozen P5/P95 bounds, then percentile-ranked against the current universe's
ROIC distribution using the procedure above. If 20% ROIC is at the 85th
percentile of today's universe, the historical ROIC score is 85 —
regardless of what the universe looked like at the historical date. The
trajectory thus reflects "change in fundamentals" not "change in universe
composition."

### 4.7 Point-in-time guarantee at metric level (corrected per review Issue 6 + v4 Issue 2)
**No metric may contain any underlying fact whose accessibility date is
later than the snapshot date.**

#### Canonical PIT field: `available_date`
**`available_date` is the canonical PIT accessibility field in
`normalized_facts`.** It must represent the earliest date on which the fact
was publicly available. All historical filtering uses
`available_date <= snapshot_date`. The `filed` field is provenance metadata
(the SEC filing date) and must NOT be used independently for PIT filtering.

In the current implementation (`metrics.py:94`), `available_date` is set
equal to `filed`:
```python
df["available_date"] = df["filed"]
```
This is correct for SEC data (filing date = availability date). The
distinction is maintained so that if a future data source has a different
availability date (e.g., press release before 10-K), only `available_date`
needs to change — the PIT filter logic remains untouched.

**The coding agent MUST use `available_date <= snapshot_date` for all
historical filtering, NOT `filed <= snapshot_date`.** The existing
`MetricsEngine` already does this (`metrics.py:96`):
```python
df = df[df["available_date"] <= pd.to_datetime(self.analysis_date)]
```

#### Metric-level guarantee
A single metric may combine multiple facts (e.g., `revenue_growth` uses
current and prior revenue; `debt_to_equity` uses total debt and equity).
The guarantee must hold at the **metric** level:

- Every fact used in a historical metric calculation must have
  `available_date <= snapshot_date`.
- This is enforced by the `MetricsEngine` filtering ALL facts by
  `available_date <= snapshot_date` before any metric calculation begins.
- A 10-K/A (amendment) filed after the snapshot date does NOT appear in
  that snapshot's metrics. The original 10-K values are used.
- A restatement filed in a later 10-K is only visible at snapshot dates
  after the later 10-K was filed.

**Test requirement:** A unit test must verify that a 10-K/A filed after the
snapshot date does not leak into the historical metric. The test constructs
a fixture where the original 10-K reports revenue=100 and a 10-K/A filed 6
months later reports revenue=120. At a snapshot date between the two
filings, the metric must use revenue=100, not 120.

### 4.7.1 Current-date parity test (P1.1 acceptance criterion)
**When historical reconstruction is run for the current analysis_date, it
must reproduce the existing current scorer's factor scores and
composite_score for every ticker in the current 1125-security universe within tolerance.**

This is the most important P1.1 test. It proves that the historical engine
has not silently created a second scoring implementation. The test must
verify the **complete transformation chain** at every stage, not just the
final score — this makes debugging dramatically easier if a discrepancy is
found.

**Acceptance criterion:**
- For the current analysis_date, run historical reconstruction with
  snapshot_date = analysis_date.
- For every ticker in the current universe (full 1125), compare:
  1. **Raw factor values** (e.g., `revenue_growth`, `roic`) — must match
     the current `MetricsEngine` output.
  2. **Winsorized factor values** — after clipping to frozen P5/P95.
  3. **Percentile scores** (`{factor}_score`) — after `percentile_from_reference`.
  4. **Inverse-adjusted scores** — for `inverse_factors`.
  5. **Group scores** (`{group}_score`).
  6. **Composite score** (`composite_score`).
- Tolerance: exact equality where deterministic (same floats in, same
  floats out). If any floating-point divergence is found, document it and
  use tolerance ≤ 1e-9.
- This test must run on the full 1125-ticker universe, not just a sample.

If this test fails, the historical engine has a bug in winsorization,
percentile mapping, tie handling, factor direction, or metric calculation.
It must pass before P1.1 is accepted.

### 4.8 Missing history handling
- A ticker with insufficient facts at a snapshot date gets `NaN` for that
  snapshot's factor values and composite.
- `INSUFFICIENT_HISTORY` is assigned when fewer than `min_history_snapshots`
  (default 2) non-NaN snapshots exist. This is reported, not silently
  filled.

### 4.9 Output
New table `historical_scores`:
- `(ticker, snapshot_date, methodology_version, composite_score,
  growth_score, profitability_score, cash_generation_score,
  balance_sheet_score, shareholder_quality_score, stability_score,
  data_quality_score, snapshot_observation_count)`
- One row per (ticker, snapshot_date). 1125 tickers × 8 snapshots (7
  historical + current) ≈ 9000 rows.
- Stored in DuckDB; queryable for trajectory analysis.

### 4.9.1 Historical data_quality_score is point-in-time (per review v4 Issue 5)
**The `data_quality_score` at each historical snapshot MUST be calculated
using only information available at that snapshot date.**

A company's DQ at the 2023 snapshot reflects only the years of history
available as of 2023 — NOT the full history available today. If a company
has 10 years of history today but only had 2 years as of 2023, the 2023
snapshot's DQ is based on 2 years.

This is implied by the PIT architecture (the `MetricsEngine` filters facts
by `available_date <= snapshot_date`), but because DQ affects confidence,
eligibility, and quality status, it is stated explicitly as a requirement.

### 4.10 Implementation
- New `ranking/historical.py`: `reconstruct_historical_scores(db,
  analysis_date, ranking_cfg, app_config, frozen_reference) -> pd.DataFrame`.
- Reuses `MetricsEngine.calculate(analysis_date=snapshot_date)` for each
  snapshot, then applies the frozen reference distribution to compute
  per-ticker historical composites.
- The frozen reference (winsorization bounds + sorted factor arrays) is
  computed once from the current analysis_date run and passed to all
  snapshot calculations.
- Optimization: cache the `normalized_facts` DataFrame across snapshots
  (only the PIT filter changes per snapshot).

## 5. P1.2 — Fundamental momentum

### 5.1 Definition
Fundamental momentum is the **trajectory of the composite score over time**,
NOT the change in raw revenue or earnings. The conceptual model:

```
historical financial observations
→ historical factor scores (P1.1)
→ historical composite scores
→ score trajectory
→ fundamental momentum
```

### 5.2 Metrics
- `score_change_1q`: composite_score(now) - composite_score(1Q anchor).
- `score_change_1y`: composite_score(now) - composite_score(1Y anchor).
- `quality_trend`: categorical label from `score_change_1q`:
  - IMPROVING: `score_change_1q > threshold_improving` (default +3.0)
  - DETERIORATING: `score_change_1q < threshold_deteriorating` (default -3.0)
  - STABLE: otherwise
  - INSUFFICIENT_HISTORY: fewer than `min_history_snapshots` non-NaN
    snapshots.
- `fundamental_momentum`: a composite momentum signal (see §5.3).
- `momentum_observation_count`: number of non-NaN historical snapshots
  (0–8). (Added per review Issue 9.)
- `momentum_history_years`: time span from earliest non-NaN snapshot to
  current (0.0–3.0). (Added per review Issue 9.)
- `momentum_confidence`: a composite confidence measure, NOT just the
  fraction of non-NaN snapshots. See §5.4.

### 5.3 Momentum formula (corrected per review Issue 8)
**All three components are normalized to the same unit: points per quarter.**

- `score_change_1q` is already points/quarter (change over 1 quarter).
- `score_change_1y` is points/year. Normalized to points/quarter:
  `score_change_1y / 4`.
- `slope` is the linear regression slope of composite_score over all
  available snapshots, using **actual elapsed time** (see §5.5), expressed
  as points/quarter.

```
fundamental_momentum = 0.5 * score_change_1q
                     + 0.3 * (score_change_1y / 4)
                     + 0.2 * slope
```

All three components are now in points/quarter, making the weights
comparable. A company improving +2 points/quarter via 1Q change, +2
points/quarter via 1Y annualized rate, and +2 points/quarter via slope
would get momentum = 0.5*2 + 0.3*2 + 0.2*2 = 2.0.

**NOTE: These weights (0.5/0.3/0.2) are an initial heuristic — NOT
empirically validated.** They are a reasonable starting point based on
the intuition that short-term change (1Q) matters most, followed by
year-over-year trend, followed by the longer-term slope. The weights must
NOT be optimized in P1 — that requires historical backtesting (P2/P3
research question: does fundamental momentum actually predict subsequent
returns?). The weights are configuration-driven so they can be tuned
later without code changes.

**Configuration:**
```yaml
momentum:
  momentum_weights:
    score_change_1q: 0.5
    score_change_1y: 0.3  # applied to (score_change_1y / 4)
    slope: 0.2
```

### 5.4 Momentum confidence (corrected per review v2 Issue 4)
`momentum_confidence` must not be the only evidence of trajectory quality.
Three fields are produced:

- `momentum_observation_count` (0–8): raw count of non-NaN snapshots.
- `momentum_history_years` (0.0–3.0): time span from the earliest non-NaN
  snapshot to the current analysis_date
  (`= (analysis_date - earliest_snapshot_date).days / 365.25`). This is
  NOT the span between earliest and latest historical observations — it
  is the span from the earliest observation to **now**, because momentum
  measures trajectory leading to the present.
- `momentum_confidence` (0.0–1.0): a **multiplicative** measure combining
  count and span (corrected from v2's additive formula, which over-rewarded
  sparse long-span trajectories):

  ```
  if momentum_observation_count < 2:
      momentum_confidence = 0.0
  else:
      observation_factor = min(1.0, momentum_observation_count / min_required_observations)
      history_factor = min(1.0, momentum_history_years / max_history_years)
      momentum_confidence = observation_factor * history_factor
  ```

  where `min_required_observations` = 4 (default) and `max_history_years` =
  3.

  This produces intuitive values:

  | Observations | History | Confidence |
  |-------------|---------|-----------|
  | 1 | 3Y | 0.0 (insufficient) |
  | 2 | 3Y | 0.50 |
  | 4 | 3Y | 1.00 |
  | 7 | 3Y | 1.00 |
  | 4 | 1Y | 0.33 |
  | 2 | 1Y | 0.17 |

  The multiplicative form ensures that BOTH sufficient observations AND
  sufficient history are required for high confidence. A trajectory with
  only 2 observations over 3 years gets 0.50 (not 0.75 as in v2's additive
  formula). A single observation gets 0.0 regardless of span.

Future work (P2+): trend fit quality (R²) can be added as an additional
confidence dimension. Not in P1.2 scope.

### 5.5 Slope calculation (corrected per review Issue 4)
**Slope MUST use actual elapsed time between snapshot dates, not snapshot
index.**

```
x = elapsed quarters from current date = (snapshot_date - analysis_date).days / 91.25
y = historical composite_score at each snapshot
slope = linear_regression_slope(x, y)  # points per quarter
```

Using actual elapsed time (in quarters) ensures the slope is mathematically
meaningful even with irregularly spaced snapshots and missing observations.
Only non-NaN (snapshot, score) pairs participate in the regression.

**Test requirement:** A unit test must verify slope calculation with
deliberately irregular snapshot dates (e.g., snapshots at 1Q, 2Q, 1Y, 2Y,
3Y) and confirm the slope is in points/quarter.

### 5.6 What momentum is NOT
- NOT price momentum (no market data used).
- NOT raw revenue/earnings change (that's already in `revenue_growth`).
- NOT a re-ranking (the percentile at each snapshot is relative to today's
  frozen reference distribution, not the past universe).

### 5.7 Quadrant (revised)
The quadrant classifier is updated to use the new `fundamental_momentum`:

| | Momentum > 0 (IMPROVING) | Momentum ≤ 0 (DETERIORATING) |
|---|---|---|
| Quality ≥ 60 (HIGH) | HIGH_QUALITY_IMPROVING | HIGH_QUALITY_DETERIORATING |
| Quality < 60 (LOW) | LOW_QUALITY_IMPROVING | LOW_QUALITY_DETERIORATING |

- `quadrant` replaces the old STAR/WATCH/TURNAROUND/AVOID labels.
- `quadrant_intensity`: how far from the thresholds
  (`quality_dev * 0.5 + momentum_dev * 0.5`, scaled 0–100).
- If `INSUFFICIENT_HISTORY`: quadrant = `INSUFFICIENT_HISTORY`, intensity = 0.

**Quadrant vs momentum_confidence (per review v4 Issue 7):** The quadrant
classification reflects the **calculated signal** (momentum > 0 or ≤ 0);
`momentum_confidence` indicates the **reliability** of that signal. A
company with `momentum_confidence = 0.2` and `fundamental_momentum = +8`
is classified `HIGH_QUALITY_IMPROVING`, but the signal is weak. The two
fields are independent and must both be surfaced to users. Downstream UI
must not imply that the quadrant itself means high-confidence momentum.

**Quadrant threshold:** Quality ≥ 60 for "high quality." This is an
absolute threshold on the 0–100 composite score. The reviewer asked whether
this should be the median (~50) instead. PM recommendation: keep 60 as the
default, configurable via `config/ranking.yaml`. The threshold should be
high enough that "high quality" is meaningful (top ~40% of the universe)
but not so high that only a few tickers qualify.

### 5.8 Configuration
```yaml
momentum:
  trajectory_anchors: [1Q, 2Q, 1Y, 1Y+1Q, 1Y+2Q, 2Y, 3Y]
  max_history_years: 3
  min_history_snapshots: 2
  min_required_observations: 4
  threshold_improving: 3.0
  threshold_deteriorating: -3.0
  quadrant_quality_threshold: 60.0
  momentum_weights:
    score_change_1q: 0.5
    score_change_1y: 0.3
    slope: 0.2
```

## 6. P1.3 — Quality vs risk separation

### 6.1 Problem
The current `investment_status` mixes quality (composite_score, positive
flags) and risk (red flags, data quality) into one label. A company can be
high-quality AND high-risk, but the current model forces it into one bucket.

### 6.2 Approach: Two independent classifications
- `quality_status`: based on composite_score and data quality.
- `risk_status`: based on red flags with severity weighting, data quality.

### 6.3 Quality status (kept simple per review Issue 10)
`quality_status` should NOT try to do too much. It is based on absolute
composite_score and data_quality_score thresholds only. Momentum, peer
group quality, and benchmark reliability are separate dimensions.

**Precedence rule (corrected per review v2 Issue 5):** `INSUFFICIENT_DATA`
is checked FIRST, before any quality classification. This resolves the
ambiguity where (composite=85, dq=20) qualifies for both POOR and
INSUFFICIENT_DATA.

```
if dq < 30:
    quality_status = INSUFFICIENT_DATA
elif composite >= 80 and dq >= 80:
    quality_status = EXCEPTIONAL
elif composite >= 70 and dq >= 70:
    quality_status = EXCELLENT
elif composite >= 60 and dq >= 60:
    quality_status = GOOD
elif composite >= 50 and dq >= 50:
    quality_status = AVERAGE
elif composite >= 40 and dq >= 40:
    quality_status = WEAK
else:
    quality_status = POOR
```

Thresholds are configuration-driven. A company with composite=82 but dq=55
is GOOD (not EXCELLENT) because data quality limits confidence in the
score. This is the intended behavior — `quality_status` reflects "what the
data supports saying about quality."

### 6.4 Risk status (corrected per review Issue 11)
Risk is based on **severity-weighted** flags, not just count.

**Flag severity weights (configuration-driven):**
```yaml
flags:
  severity_weights:
    LOW: 1
    MEDIUM: 2
    HIGH: 4
    CRITICAL: 8
```

**Flag severity assignments (configuration-driven):**
```yaml
flags:
  red_flag_severity:
    NEGATIVE_EQUITY: CRITICAL
    COLLAPSING_REVENUE: HIGH
    HIGH_LEVERAGE: HIGH
    NEGATIVE_FCF: HIGH
    DILUTION: MEDIUM
    LOW_DATA_CONFIDENCE: LOW
```

**Risk score calculation:**
```
risk_score = sum of severity_weights for UNIQUE red-flag codes
```

**A single flag code contributes at most once to `risk_score`.** If
`NEGATIVE_EQUITY` is detected through multiple metrics or periods, it
counts as severity=8 once, not 8+8+8=24. The `red_flag_details` list may
contain multiple evidence entries for the same code, but `risk_score`
deduplicates by code before summing. This prevents risk from being
unintentionally inflated by implementation details.

**Risk status (with explicit precedence — corrected per review v2 Issue 5):**

Genuine risk flags remain visible even when data quality is poor. We do
NOT hide a CRITICAL risk signal just because DQ is low — "we don't know
much about this company, but the data we do have shows negative equity"
is a valid risk signal. `INSUFFICIENT_DATA` is the fallback when there are
no risk flags AND data quality is poor.

```
if any CRITICAL flag OR risk_score >= 8:
    risk_status = CRITICAL
elif risk_score >= 4:
    risk_status = HIGH_RISK
elif risk_score >= 2:
    risk_status = CAUTION
elif dq < 30:
    risk_status = INSUFFICIENT_DATA
else:
    risk_status = NORMAL
```

This means:
- (dq=20, NEGATIVE_EQUITY=CRITICAL) → CRITICAL (risk visible despite low DQ).
- (dq=20, no flags) → INSUFFICIENT_DATA (no risk signal, just poor data).
- (dq=70, risk_score=6) → HIGH_RISK.
- (dq=70, risk_score=0) → NORMAL.

This prevents 3 minor flags (risk_score=3) from being treated as worse
than 1 catastrophic flag (risk_score=8). Risk is independent of quality —
a company can be EXCELLENT quality and HIGH_RISK.

### 6.5 Flag severity upgrade
The current flags (`flags.py`) need severity levels. Each red flag has a
severity assigned via configuration (see §6.4). Positive flags do not have
severity (they are signals of strength, not risk).

New output columns:
- `red_flag_details`: list of `{code, severity, metric, threshold}` dicts
  (machine-readable; replaces the unstructured `red_flags` string).
- `red_flag_count`: count of red flags (retained for backward compat).
- `risk_score`: severity-weighted sum (new).

### 6.6 Migration
- `investment_status` is **retained** for backward compatibility but
  **deprecated**. It is derived from `quality_status` + `risk_status`:
  - EXCEPTIONAL + NORMAL → EXCEPTIONAL
  - GOOD/EXCELLENT + NORMAL → GOOD
  - any + HIGH_RISK/CRITICAL → HIGH_RISK
  - WEAK/POOR + any → WEAK
  - INSUFFICIENT_DATA → INSUFFICIENT_DATA
- New code should use `quality_status` and `risk_status` independently.

## 7. P1.4 — Confidence model

### 7.1 Problem (corrected per review Issue 2)
The current `confidence_adjusted_score = composite * (0.5 + 0.5 * dq/100)`
is a linear multiplier:
- DQ=100 → 1.00× (no penalty)
- DQ=80 → 0.90×
- DQ=60 → 0.80×
- DQ=40 → 0.70×
- DQ=20 → 0.60×

This model is too gentle at the low end: a company with DQ=20 still retains
60% of its composite score, and no company is ever made ineligible. A
company with 20% data completeness should not be a top research candidate.

### 7.2 Candidate confidence curves (corrected per review Issue 1)
The v1 spec proposed a logistic formula but the math was wrong. Here are 3
candidate curves with exact values at the requested DQ points:

| DQ | Current (linear) | Candidate A (logistic) | Candidate B (piecewise) | Candidate C (linear+cutoff) |
|----|------------------|------------------------|------------------------|----------------------------|
| 25 | 0.625 | 0.305 | ineligible | ineligible |
| 40 | 0.700 | 0.456 | 0.491 | 0.700 |
| 50 | 0.750 | 0.568 | 0.618 | 0.750 |
| 60 | 0.800 | 0.680 | 0.745 | 0.800 |
| 70 | 0.850 | 0.783 | 0.873 | 0.850 |
| 80 | 0.900 | 0.873 | 1.000 | 0.900 |
| 90 | 0.950 | 0.945 | 1.000 | 0.950 |
| 100 | 1.000 | 1.000 | 1.000 | 1.000 |

**Candidate A — Scaled logistic (k=0.04, midpoint=50):**
```
multiplier = logistic(0.04 * (dq - 50)) / logistic(0.04 * (100 - 50))
```
Smooth S-curve. Gentle at the top, steep in the middle, gentle at the
bottom. At DQ=40, multiplier=0.456 (severe penalty). Ineligible below DQ=25.

**Candidate B — Piecewise linear (no penalty ≥80, ramp 25–80, ineligible ≤25):**
```
if dq <= 25:
    eligible = False
    confidence_adjusted_score = NaN
elif dq >= 80:
    eligible = True
    multiplier = 1.0
else:
    eligible = True
    multiplier = 0.3 + 0.7 * (dq - 25) / 55
```
Transparent and predictable. No penalty above DQ=80 (data is good enough).
Linear ramp from ~0.3 to 1.0 between DQ=25 and DQ=80. Ineligible at DQ ≤ 25.

| DQ | Result |
|----|--------|
| 24.9 | ineligible (NaN) |
| 25.0 | ineligible (NaN) |
| 25.1 | eligible, multiplier ≈ 0.301 |
| 40 | eligible, multiplier = 0.491 |
| 60 | eligible, multiplier = 0.745 |
| 79.9 | eligible, multiplier ≈ 0.999 |
| 80 | eligible, multiplier = 1.000 |
| 100 | eligible, multiplier = 1.000 |

**Candidate C — Current linear + eligibility threshold at 25:**
```
if dq < 25: ineligible
else: multiplier = 0.5 + 0.5 * dq / 100
```
Minimal change from current model. Just adds a hard cutoff at DQ=25.
Retains the gentle linear penalty.

### 7.3 PM recommendation: Candidate B (piecewise linear)
**Economic rationale:**
- **DQ ≥ 80: no penalty.** A company with 80%+ factor coverage is
  fundamentally assessable. Penalizing it for missing 20% of factors
  (some of which may not be relevant to its industry) is unjustified.
- **DQ 25–80: linear ramp.** Each percentage point of data quality
  costs ~1.27 percentage points of multiplier per DQ point. This is transparent, predictable, and
  easy to explain. A company with DQ=50 retains 61.8% of its composite —
  meaningful but clearly penalized.
- **DQ ≤ 25: ineligible.** A company with 25% or less factor coverage
  cannot be reliably assessed fundamentally. It should not appear as a
  top research candidate. The raw `composite_score` remains available for
  transparency, but `confidence_adjusted_score` is NaN and `eligible` is
  False.
- **Why not logistic (A):** The logistic curve is smoother but harder to
  explain and the penalty at DQ=40 (0.456) is very steep. The piecewise
  linear is more transparent and the "knee" at DQ=80 is easier to justify
  ("above 80% data, we trust the score").
- **Why not current+cutoff (C):** The current linear model is too gentle
  (DQ=40 → 0.70 is barely penalized). Candidate B's DQ=40 → 0.491 is a
  meaningful penalty without being catastrophic.

### 7.4 Output
- `composite_score` (raw, unchanged — always available, even for ineligible
  securities).
- `data_quality_score` (unchanged).
- `confidence_adjusted_score` (new formula — Candidate B).
- `confidence_multiplier` (the multiplier value — new, for transparency).
- `eligible` (boolean — new; false if dq ≤ 25). **`eligible` means
  eligible for confidence-adjusted ranking, NOT excluded from the
  dataset.** An ineligible security still has `composite_score` and
  appears in the output; it simply has `confidence_adjusted_score = NaN`
  and is not included in the primary confidence-adjusted ranking.
- `confidence_adjusted_score_legacy` (old formula, retained for one release
  for comparison).

### 7.5 Configuration
```yaml
confidence:
  model: piecewise_linear  # piecewise_linear | logistic | linear_cutoff
  eligibility_threshold: 25        # dq <= 25 → ineligible
  no_penalty_threshold: 80         # dq >= 80 → multiplier 1.0
  ramp_floor: 0.3                  # multiplier at dq just above threshold
  # logistic parameters (used if model: logistic):
  logistic_k: 0.04
  logistic_midpoint: 50
```

### 7.6 Tests
- DQ=100: multiplier=1.0, eligible.
- DQ=80: multiplier=1.0, eligible.
- DQ=79.9: multiplier≈0.999, eligible.
- DQ=60: multiplier=0.745, eligible.
- DQ=40: multiplier=0.491, eligible.
- DQ=25.1: multiplier≈0.301, eligible.
- DQ=25.0: ineligible (NaN).
- DQ=24.9: ineligible (NaN).
- DQ=10: ineligible (NaN).

### 7.7 Confidence dimensions are distinct (per review v2 Issue 6)
P1 introduces four confidence-related concepts that represent different
things and must NOT be collapsed into a single "confidence score":

| Concept | What it measures | Range |
|---------|-----------------|-------|
| `data_quality_score` | Percentage of ranking factors that are non-missing, penalized for insufficient history | 0–100 |
| `confidence_adjusted_score` | Fundamental score adjusted for data completeness (the score you actually rank by) | 0–100 or NaN |
| `eligible` | Hard eligibility gate — below DQ=25, the security is not rankable | boolean |
| `momentum_confidence` | Quality of the momentum trajectory (observations × history span) | 0.0–1.0 |

Example: A company with DQ=90 but only 2 historical observations has:
- high data quality confidence (DQ=90 → multiplier≈1.0),
- low momentum confidence (2 observations → 0.50).

These are independent dimensions. A user might trust the current
fundamental score but not the momentum signal, or vice versa. Do not
combine them into one measure.

## 8. P1.5 — Relative ranking hierarchy

### 8.1 Problem
`best_in_industry` is true for rank 1 in the industry, even if the industry
has only 1 company. This is not meaningful.

### 8.2 Approach: Meaningful leader fields (corrected per review Issue 12)
- `{level}_rank_meaningful`: boolean — true if `rank_n >=
  min_meaningful_group_size`. This means "the rank passes the configured
  minimum group-size rule." It does NOT mean "statistically reliable."
- `best_in_{level}`: true if `rank == 1 AND rank_meaningful`.
- Statistical reliability is a separate concept (`benchmark_reliability`,
  future work — DEBT-001/DEBT-002). Do not conflate "passes min group size"
  with "statistically reliable."

### 8.3 Configuration
```yaml
ranking:
  min_meaningful_group_size: 5
```

### 8.4 Scope
Small change — adding the meaningfulness check to the existing
`_add_group_rank` function in `scorer.py`. Can be done as a standalone task.

## 9. Methodology version (per review recommendation)

### 9.1 Requirement
Add a `methodology_version` field to `ranking_results` and
`historical_scores` so P0/P1/P2 outputs remain auditable and comparable.

### 9.2 Implementation
- `methodology_version` is a string set in `config/ranking.yaml`:
  ```yaml
  ranking:
    methodology_version: "P1.0"
  ```
- Stored in `ranking_results.methodology_version` and
  `historical_scores.methodology_version`.
- **Versioning convention (per review v4 Issue 9):**
  - `"P0.x"` = P0 methodology (retroactive; existing rows have NULL).
  - `"P1.0"` = complete P1 methodology (all P1 tasks done).
  - `"P2.0"` = complete P2 methodology.
  - Component versions (P1.1, P1.2, etc.) refer to **task/milestone names**,
    NOT methodology releases. Do NOT use `"P1.1"` as a methodology_version
    — it would be confused with the P1.1 historical engine task. The
    methodology version is `"P1.0"` for the entire P1 release.
- Incremented by the PM when a methodology change is made (new confidence
  formula, new momentum formula, quality/risk separation, etc.). The
  coding agent does NOT decide when to increment — only the PM does.

## 10. Benchmark reliability (per review recommendation #10)

### 10.1 Current state
Benchmark sample size (`*_n`) is already surfaced but not used to weight
percentiles (DEC-006). Small n (1, 3, 5) is treated the same as large n
(69) in the percentile calculation.

### 10.2 P1 scope
**No change to percentile calculation in P1.** The separation is maintained:
- `*_n` is surfaced (existing).
- `{level}_rank_meaningful` is added (P1.5).
- `benchmark_reliability` (a weighted confidence measure) is **future work**
  (DEBT-001/DEBT-002, post-P1).

This is documented to avoid implying that `min_meaningful_group_size = 5`
makes peer comparisons statistically reliable. It is a minimum threshold,
not a reliability measure.

## 11. Implementation sequencing (corrected per review)

The reviewer recommends a different sequence from v1:

```
                PM
                 │
        ┌────────┴────────┐
        ▼                 ▼
      P1.5              P1.3
        │                 │
        └────────┬────────┘
                 ▼
               P1.4
                 │
                 ▼
               P1.1
                 │
                 ▼
               P1.2
```

**Phase A — small independent changes (P1.5, P1.3):**
These can be developed in parallel by separate coding subagents since they
touch different parts of `scorer.py` / `flags.py`. However, only one coding
agent should modify the production branch at a time (no parallel commits to
master). PM will sequence: P1.5 first (smaller), then P1.3.

**Phase B — confidence (P1.4):**
After the confidence curve is approved. Independent of P1.1/P1.2.

**Phase C — historical engine (P1.1):**
The highest-complexity task. Requires the frozen reference distribution
logic.

**Phase D — momentum (P1.2):**
Depends on P1.1. The capstone of P1.

**Final sequence:** P1.5 → P1.3 → P1.4 → P1.1 → P1.2

## 12. No-silent-change rule

P1 changes the investment score itself. The following are **methodology
changes** that require DECISION_LOG entries and external review:

1. **Historical composite ≠ past ranking composite** (P1.1 Option A). The
   historical score uses today's frozen reference distribution, not the
   past universe's. This is a deliberate choice for trajectory consistency.
2. **Momentum formula** (P1.2): `0.5 * 1q + 0.3 * (1y/4) + 0.2 * slope`,
   all in points/quarter. The weights are heuristic and documented.
3. **Quality/risk separation** (P1.3): replaces `investment_status` with
   two independent classifications. `investment_status` is retained
   (deprecated) for backward compatibility.
4. **Confidence model** (P1.4): replaces the linear multiplier with
   Candidate B (piecewise linear). The `confidence_adjusted_score` values
   will change for most tickers. The old formula is retained as
   `confidence_adjusted_score_legacy` for one release.
5. **Quadrant labels** (P1.2): STAR/WATCH/TURNAROUND/AVOID →
   HIGH_QUALITY_IMPROVING / HIGH_QUALITY_DETERIORATING /
   LOW_QUALITY_IMPROVING / LOW_QUALITY_DETERIORATING.
6. **Risk scoring** (P1.3): severity-weighted instead of count-based.
7. **Methodology version** (§9): new field for auditability.

**Regression strategy:** Because P1 intentionally changes scores, the
P0 regression baseline (composite_score unchanged) applies only to:
- P1.1/P1.2: `composite_score` for the current analysis_date must remain
  unchanged (historical reconstruction is additive, not modifying current
  scores).
- P1.3: `investment_status` must be derivable from `quality_status` +
  `risk_status` (backward-compatible mapping).
- P1.4: `confidence_adjusted_score` will change. The old formula is
  retained as `confidence_adjusted_score_legacy` for comparison.
- P1.5: `best_in_*` semantics change (now requires min group size). This is
  a deliberate correction, not a regression.

## 13. Open questions for external review

The reviewer has approved all methodology decisions (see review v3 "DO NOT
CHANGE" / "APPROVED" lists). The following items are **accepted as P1
defaults** and should NOT be re-debated before implementation (per reviewer
recommendation: "do not spend another cycle debating the confidence curve,
momentum weights, or quadrant threshold"):

- **Confidence curve:** Candidate B (piecewise linear) — APPROVED.
- **Momentum formula weights:** 0.5/0.3/0.2 — APPROVED as initial heuristic.
- **Momentum thresholds:** IMPROVING > +3.0, DETERIORATING < -3.0 —
  APPROVED as P1 default.
- **Risk severity weights:** LOW=1, MEDIUM=2, HIGH=4, CRITICAL=8 — APPROVED.
- **Quadrant threshold:** Quality ≥ 60 — APPROVED as P1 default.
- **Trajectory anchors:** 1Q, 2Q, 1Y, 1Y+1Q, 1Y+2Q, 2Y, 3Y — APPROVED.
- **Slope regression:** OLS on (elapsed quarters, composite_score) —
  APPROVED as P1 default.
- **`investment_status` deprecation:** Retained as derived field — APPROVED.

These can be empirically evaluated in P2/P3 with backtesting. The only
remaining gate is the percentile formula fix (v4 §4.6) and the P1.1
current-date parity test passing.

## 14. P1 exit criteria (from ChatGPT master spec §15)

- [ ] Fundamental momentum is populated correctly
- [ ] Historical score trajectory works
- [ ] Quadrants are valid
- [ ] Quality/risk are separate
- [ ] Confidence model documented/tested
- [ ] Global/sector/industry/peer ranks are semantically correct
- [ ] Existing benchmark provenance remains intact (P0 feature; not
      re-implemented in P1 — per review v4 Issue 10)
- [ ] Full 1125-security test run passes

## 15. Validation report (from ChatGPT master spec §25)

After P1 completion, the validation report must include:
- Universe: configured/ingested/ranked securities
- Data integrity: duplicates, missing fiscal period, missing filing
  provenance, missing critical metrics
- Classification: sector/industry/peer coverage, unknown classifications
- Ranking: score distribution, percentile distribution, quality-status
  distribution, risk-status distribution
- Momentum: historical-score coverage, momentum coverage, quadrant
  distribution, momentum_observation_count distribution
- Confidence model (per review v3 Issue 3):
  - DQ distribution
  - confidence_multiplier distribution
  - raw (`composite_score`) vs adjusted (`confidence_adjusted_score`) score
    distribution
  - number of stocks whose rank changes > 10 / > 25 / > 50 positions
    (comparing rank by `composite_score` vs rank by
    `confidence_adjusted_score`)
  - number of newly ineligible securities (`eligible = False`)
- Benchmarks: source distribution, fallback count, sample-size distribution
- Flags: positive/red/critical flag counts, risk_score distribution
- Output: row count, unique securities, duplicates, null count for
  mandatory columns, methodology_version

## 16. Change log

### v1 → v2 (review 1)

| # | Review issue | Correction |
|---|-------------|------------|
| 1 | 🔴 P1.4 formula mathematically wrong | Replaced with 3 candidate curves + exact values. PM recommends Candidate B (piecewise linear). |
| 2 | 🔴 Current confidence model description wrong | Corrected: DQ=60 → 0.80×, not 0.50×. Full table added. |
| 3 | 🔴 "quarterly" terminology wrong | Renamed to "trajectory anchor snapshots" with explicit anchor list. |
| 4 | 🔴 Slope used snapshot index, not elapsed time | Slope now uses actual elapsed quarters. Test required with irregular dates. |
| 5 | 🔴 "Fixed winsorization baseline" ambiguous | §4.6 now precisely defines: winsorization bounds + percentile mapping (frozen empirical CDF) + factor direction + group weighting + missing-factor handling. No new normalization formula. |
| 6 | 🔴 PIT guarantee not at metric level | §4.7 requires every underlying fact satisfy filed ≤ snapshot_date. Test required with 10-K/A fixture. |
| 7 | 🔴 Survivorship wording inaccurate | §4.5 corrected: "survivorship bias is intentionally accepted for the historical company set, while avoiding additional bias from reconstructing historical cross-sectional universes." |
| 8 | 🟠 Momentum scale inconsistency | §5.3: all 3 components normalized to points/quarter. `score_change_1y / 4` before weighting. |
| 9 | 🟠 momentum_confidence too simplistic | §5.4: added `momentum_observation_count`, `momentum_history_years`, and composite `momentum_confidence` formula. |
| 10 | 🟠 quality_status doing too much | §6.3: kept simple (absolute thresholds only). Momentum/peer/benchmark are separate dimensions. |
| 11 | 🟠 risk_status should be severity-weighted | §6.4: severity weights (LOW=1, MEDIUM=2, HIGH=4, CRITICAL=8) + risk_score. |
| 12 | 🟡 "meaningful" terminology | §8.2: `rank_meaningful` = passes min group size rule. Statistical reliability is separate (future). |
| — | Methodology version recommended | §9: `methodology_version` field added to ranking_results and historical_scores. |
| — | Sequencing changed | §11: P1.5 → P1.3 → P1.4 → P1.1 → P1.2 (per reviewer). |

### v2 → v3 (review 2)

| # | Review issue | Correction |
|---|-------------|------------|
| 1 | 🔴 DQ=25 boundary contradiction | §7.2/7.6: Changed to `dq <= 25 → ineligible`. Added boundary tests (24.9, 25.0, 25.1, 79.9, 80.0). |
| 2 | 🔴 Historical percentile mapping ambiguous | §4.6: Added exact `historical_percentile()` procedure with tie handling (average rank), below-min/above-max behavior, NaN handling. |
| 3 | 🔴 No current-date parity test | §4.7.1: Added P1.1 acceptance criterion — historical reconstruction at current date must reproduce current scorer's scores within ≤1e-9 tolerance, full universe. |
| 4 | 🔴 momentum_confidence over-rewards sparse trajectories | §5.4: Replaced additive formula with multiplicative `observation_factor * history_factor`. 2 obs/3Y → 0.50 (not 0.75). <2 obs → 0.0. |
| 5 | 🔴 Quality/risk status precedence ambiguous | §6.3: INSUFFICIENT_DATA checked first for quality. §6.4: Risk flags take precedence over INSUFFICIENT_DATA (genuine risk visible despite low DQ). |
| 6 | 🟠 Momentum weights not labeled as heuristic | §5.3: Explicitly marked 0.5/0.3/0.2 as "initial heuristic, NOT empirically validated." No optimization in P1. |
| 7 | 🟠 Confidence dimensions may be conflated | §7.7: Added table documenting that data_quality_score, confidence_adjusted_score, eligible, and momentum_confidence are distinct concepts. |

### v3 → v4 (review 3)

| # | Review issue | Correction |
|---|-------------|------------|
| 1 | 🔴 BLOCKER: percentile formula used /(N+1), not /N | §4.6: Changed denominator from (N+1) to N to match pandas `rank(pct=True)`. Added deterministic fixture test (reference=[10,20,20,30,40]). Added implementation requirement to refactor scorer percentile into reusable function. |
| 2 | 🟠 "less than 25%" wording inconsistent with `dq <= 25` | §7.3: Changed to "25% or less." |
| 3 | 🟠 `eligible` not clearly defined | §7.4: Added explicit definition — eligible for confidence-adjusted ranking, NOT excluded from dataset. |
| 4 | 🟠 No confidence model validation report | §15: Added DQ distribution, multiplier distribution, rank-change counts, newly-ineligible count to validation report. |

### v4 → v5 (review 4)

| # | Review issue | Correction |
|---|-------------|------------|
| 1 | 🔴 Percentile out-of-range semantics claimed to match pandas | §4.6: Removed claim. Out-of-range is now "deterministic fallback, NOT parity-guaranteed." Parity covers in-range only. Renamed to single `percentile_from_reference()` function (not separate current/historical). |
| 2 | 🔴 `filed` vs `available_date` inconsistency | §4.7: Declared `available_date` as canonical PIT field. `filed` is provenance metadata. All historical filtering MUST use `available_date <= snapshot_date`. Verified in code (`metrics.py:94`: `available_date = filed`). |
| 3 | 🟠 Parity test only checked final scores | §4.7.1: Strengthened to compare 6 stages: raw factor values → winsorized → percentile → inverse → group → composite. |
| 4 | 🟠 Historical DQ not explicitly PIT | §4.9.1: Added explicit requirement — DQ at each snapshot uses only info available at that snapshot date. |
| 5 | 🟡 Risk flags could be double-counted | §6.4: `risk_score` sums severity for UNIQUE flag codes only. `red_flag_details` may have multiple evidence entries. |
| 6 | 🟡 Methodology version could confuse task names with releases | §9.2: Clarified P1.0 = complete P1 methodology. Component versions (P1.1, P1.2) are task names, NOT methodology releases. PM increments, not coding agent. |
| 7 | 🟡 Benchmark provenance exit criterion underspecified | §14: Changed to "Existing benchmark provenance remains intact" (P0 feature, not re-implemented in P1). |
| 8 | 🟡 `momentum_history_years` ambiguous | §5.4: Defined as `analysis_date - earliest_snapshot_date` (span to now, not span between observations). |
| 9 | 🟡 Quadrant + low momentum_confidence | §5.7: Documented that quadrant reflects calculated signal; momentum_confidence indicates reliability. Both must be surfaced. |

### v5 finalization (review 4 corrections)

| # | Correction |
|---|------------|
| 1 | §4.7.1: "every eligible ticker" → "every ticker in the current 1125-security universe" (parity covers all, not just eligible). |
| 2 | §6.2: Removed "and momentum" from risk_status definition (risk is flags + DQ, not momentum). |
| 3 | §7.3: "1.27% of the multiplier" → "1.27 percentage points of multiplier per DQ point" (precise units). |

**Status: APPROVED — final methodology specification. Implementation may proceed.**
**Sequencing:** P1.5 → P1.3 → P1.4 → P1.1 → P1.2.

## 17. Files likely affected

| File | P1 task | Change |
|------|---------|--------|
| `ranking/historical.py` (new) | P1.1 | Historical snapshot reconstruction + frozen reference |
| `ranking/momentum.py` | P1.2 | Rewrite: trajectory-based; new formula; slope with elapsed time |
| `ranking/quadrant.py` | P1.2 | New quadrant labels; INSUFFICIENT_HISTORY handling |
| `ranking/scorer.py` | P1.3, P1.4, P1.5 | quality_status, risk_status, confidence model, meaningful leaders, methodology_version |
| `ranking/flags.py` | P1.3 | Flag severity levels; severity-weighted risk_score; structured red_flag_details |
| `config/ranking.yaml` | All | momentum, quality_status, risk_status, confidence, min_meaningful_group_size, methodology_version, flag severities |
| `storage/duckdb.py` | P1.1 | historical_scores table |
| `cli.py` | P1.1, P1.2 | Wire historical reconstruction + momentum into rank/pipeline |
| `validation/data_quality.py` | P1.2 | Add momentum/historical coverage to validation report |
| `tests/unit/test_historical.py` (new) | P1.1 | Historical reconstruction + PIT guarantee + frozen reference tests |
| `tests/unit/test_momentum.py` (new) | P1.2 | Momentum formula + slope with irregular dates + confidence tests |
| `tests/unit/test_quality_risk.py` (new) | P1.3 | Quality/risk separation + severity-weighted risk tests |
| `tests/unit/test_confidence.py` (new) | P1.4 | Confidence model tests (DQ=25,40,50,60,70,80,90,100) |

## 18. Risks

- **P1.1 compute cost.** Reconstructing 7 snapshots × 1125 tickers requires
  running `MetricsEngine.calculate()` 7 times. Each run loads
  `normalized_facts` (9.4M rows) and pivots. Estimated 7 × 30s = 3.5 min
  on the runtime DB. Acceptable but not fast. Optimization: cache the
  facts DataFrame across snapshots (only the PIT filter changes).

- **Survivorship bias (Option A).** Historical scores are computed only for
  tickers that exist today. Companies that went bankrupt or were acquired
  are not in the universe. This is intentionally accepted (§4.5) for a
  stock-ranking tool.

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
  §6.6). But the mapping is not exact (e.g., WATCH no longer exists as a
  distinct status). Users of the old field should migrate to
  `quality_status` + `risk_status`.
