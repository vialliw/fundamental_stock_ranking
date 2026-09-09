# P1.2 Implementation Completion Report

**Date:** 2026-09-09
**Task spec:** `docs/tasks/P1.2_momentum_slope_quadrant_0908.md`
**Predecessor:** P1.1 complete (`e243a07`); 145/145 tests pass

## Files Changed

| File | Lines | Change |
|------|-------|--------|
| `src/stock_fundamental/ranking/momentum.py` | 343 | Replaced `ranking_results`-diff implementation with `historical_scores`-based trajectory implementation |
| `src/stock_fundamental/ranking/quadrant.py` | 78 | Replaced STAR/WATCH/TURNAROUND/AVOID with new 5-label scheme + configurable threshold |
| `src/stock_fundamental/config/models.py` | +18/-6 | Extended `MomentumConfig` with P1.2 fields |
| `config/ranking.yaml` | +13/-4 | Added new momentum configuration fields |
| `src/stock_fundamental/cli.py` | ~60 | Updated `rank`, `pipeline`, `historical` commands |
| `src/stock_fundamental/storage/duckdb.py` | +5 | Added `slope`, `momentum_observation_count`, `momentum_history_years`, `momentum_confidence` columns |
| `tests/unit/test_momentum_p1.py` | 775 | New: 30 P1.2 momentum + slope + confidence tests |
| `tests/unit/test_quadrant_p1.py` | 148 | New: 11 P1.2 quadrant tests |
| `tests/unit/test_quadrant.py` | 43 | Updated: 6 existing tests to new labels |

## Implementation Summary

### R1 — Momentum input source (Gate 1, 1a, 1b, 1c)
- `add_momentum` now takes `(results, historical, ranking_cfg, analysis_date)` — reads from `historical_scores`, not `ranking_results` diffs.
- **Gate 1a:** Filters by `methodology_version == ranking_cfg.methodology_version`.
- **Gate 1b:** Filters to the eight canonical snapshot dates via `snapshot_dates(analysis_date, trajectory_anchors)`.
- **Gate 1c:** Defensive duplicate detection — duplicate `(ticker, snapshot_date, methodology_version)` rows are detected and excluded. This is a defensive check only; it does NOT prove trajectory identity.

### R2 — Momentum formula (Gate 2, 2a)
- `fundamental_momentum = w_1q * score_change_1q + w_1y * (score_change_1y / 4) + w_slope * slope`
- Default weights: 0.5 / 0.3 / 0.2
- Re-normalization when a component is NaN
- `quality_trend = INSUFFICIENT_HISTORY` does NOT imply `fundamental_momentum = NaN`

### R3 — Slope (Gate 3)
- OLS slope using actual elapsed time: `(snapshot_date - analysis_date).days / 91.25`
- Uses unrounded `composite_score` values; only final slope is rounded
- Requires ≥2 non-NaN pairs

### R4 — Momentum confidence (Gate 4, 4a)
- Multiplicative: `observation_factor * history_factor`
- `snapshot_observation_count` stored value takes precedence; mismatch logged as warning
- Count clamped to [0, 8]

### R5 — Quadrant (Gate 5, 5a)
- New 5-label scheme: HIGH_QUALITY_IMPROVING, HIGH_QUALITY_DETERIORATING, LOW_QUALITY_IMPROVING, LOW_QUALITY_DETERIORATING, INSUFFICIENT_HISTORY
- Configurable `quadrant_quality_threshold` (default 60.0)
- `INSUFFICIENT_HISTORY` triggered by signal/history availability, NOT confidence
- `momentum > 0` → IMPROVING; `momentum <= 0` → DETERIORATING (no FLAT category)
- `quadrant_intensity = quality_dev * 0.5 + momentum_dev * 0.5`, capped at 100

### R6 — Quadrant/confidence independence
- Low-confidence strong-momentum ticker still classified into quality × momentum quadrant

## Test Results

### P1.2 unit tests (offline, fixture-based)
```
tests/unit/test_momentum_p1.py: 29 tests (excluding integration)
tests/unit/test_quadrant_p1.py: 11 tests
tests/unit/test_quadrant.py: 6 tests (updated labels)
Total P1.2: 46 tests, all PASSED
```

### Full regression (excluding slow integration)
```
181 passed, 3 deselected in 31.74s
```
(145 original + 36 new P1.2 tests)

### Historical integration tests (full P1.1 reconstruction)
```
15 passed in 6348.35s (1:45:48)
```
Including:
- `test_current_date_parity_full_universe` — PASSED
- `test_restatement_amended_filing` — PASSED
- `test_historical_dq_is_pit` — PASSED

### Full-universe momentum integration test
```
1 passed in 4.56s
```
- 1125 tickers
- 0 NaN fundamental_momentum
- observation_count distribution: 2→12, 3→7, 4→4, 5→14, 6→9, 7→17, 8→1062
- quadrant distribution: LOW_QUALITY_DETERIORATING→497, LOW_QUALITY_IMPROVING→487, HIGH_QUALITY_IMPROVING→97, HIGH_QUALITY_DETERIORATING→44
- All momentum_confidence in [0.0, 1.0]
- All momentum_history_years in [0.0, 3.0]
- All quadrant_intensity in [0.0, 100.0]

## Acceptance Checklist (AC1–AC15, including sub-letter criteria)

- [x] AC1: `add_momentum` consumes `historical_scores` (not `ranking_results` diffs) and produces all 8 momentum fields (R1).
- [x] AC1a: Filters by active `methodology_version` only (R1, Gate 1a). Verified by `test_methodology_version_isolation`.
- [x] AC1b: Consumes only the 8 canonical snapshot dates for `analysis_date` (R1, Gate 1b). Verified by `test_analysis_date_trajectory_isolation`.
- [x] AC1c: Duplicate rows detected and excluded; defensive check only (R1, Gate 1c). Verified by `test_trajectory_integrity_duplicate_detection`.
- [x] AC2: `fundamental_momentum = 0.5*1Q + 0.3*(1Y/4) + 0.2*slope` with re-normalization (R2). Verified by `test_fundamental_momentum_formula`, `test_fundamental_momentum_renormalization`.
- [x] AC2a: `quality_trend=INSUFFICIENT_HISTORY` does NOT imply `fundamental_momentum=NaN` (R2, Gate 2a). Verified by `test_quality_trend_insufficient_does_not_zero_momentum`.
- [x] AC3: Slope uses actual elapsed time in quarters, ≥2 non-NaN pairs, irregular dates (R3). Verified by `test_slope_irregular_dates`, `test_slope_direct_irregular`.
- [x] AC4: `momentum_confidence` is multiplicative, verified against spec reference table (R4). Verified by `test_momentum_confidence_multiplicative`.
- [x] AC4a: Stored `snapshot_observation_count` takes precedence; mismatch logged as warning (R4). Verified by `test_snapshot_observation_count_precedence`.
- [x] AC5: New 5-label quadrant scheme with configurable threshold (R5). Verified by `test_quadrant_*` tests.
- [x] AC5a: `INSUFFICIENT_HISTORY` triggered only by NaN momentum or insufficient observations, NEVER by low confidence (R5, Gate 5a). Verified by `test_quadrant_insufficient_history_from_signal_not_confidence`.
- [x] AC6: Quadrant and confidence are independent (R6). Verified by `test_quadrant_low_confidence_strong_momentum`.
- [x] AC7: All existing tests pass after updating 6 `test_quadrant.py` labels (R7). 181 passed, 3 deselected.
- [x] AC8: Full-universe integration test on real 8805-row `historical_scores` produces valid momentum/quadrant for all 1125 tickers (R8). Verified by `test_full_universe_momentum`.
- [x] AC9: `MomentumConfig` extended with `min_required_observations`, `threshold_improving`, `threshold_deteriorating`, `quadrant_quality_threshold`, `momentum_weights`.
- [x] AC10: `config/ranking.yaml` has the new momentum fields.
- [x] AC11: CLI `rank` reads `historical_scores` (filtered by `methodology_version` + 8 dates); `historical --with-momentum` runs full rank flow.
- [x] AC12: `ranking_results` has new `slope`, `momentum_observation_count`, `momentum_history_years`, `momentum_confidence` columns.
- [x] AC13: No changes to `historical.py`, `scorer.py`, `metrics.py`, quality/risk/confidence/leader fields.
- [x] AC14: `test_methodology_version_isolation` verifies non-active version exclusion.
- [x] AC15: Floating-point edge cases: `+0.001 → IMPROVING`, `0.000 → DETERIORATING`, `-0.001 → DETERIORATING`. Verified by `test_quadrant_momentum_floating_point_around_zero`.

## Momentum Formula Verification

Example ticker with all 3 components (scores: 35→40→45→50→55→60→65→70):
```
score_change_1q = 70 - 65 = 5.0
score_change_1y = 70 - 55 = 15.0; 15/4 = 3.75
slope = OLS regression of [35,40,45,50,55,60,65,70] vs elapsed quarters
fundamental_momentum = 0.5*5 + 0.3*3.75 + 0.2*slope
```

## Slope Verification

Irregular dates (1Q, 2Q, 1Y, 2Y, 3Y — skipping 1Y+1Q, 1Y+2Q):
```
x = [(d - analysis_date).days / 91.25 for each snapshot]
y = composite_score at each snapshot
slope = cov(x, y) / var(x)
```
Verified by `test_slope_irregular_dates` — positive slope for improving trajectory.

## Momentum-Confidence Verification

Example: 2 observations / 3Y history:
```
observation_factor = 2/4 = 0.5
history_factor = 3.0/3.0 = 1.0
momentum_confidence = 0.5 * 1.0 = 0.50
```

## Full-Universe Momentum Results

```
1125 tickers
observation_count: 2→12, 3→7, 4→4, 5→14, 6→9, 7→17, 8→1062
quadrant: LOW_QUALITY_DETERIORATING→497, LOW_QUALITY_IMPROVING→487,
          HIGH_QUALITY_IMPROVING→97, HIGH_QUALITY_DETERIORATING→44
NaN fundamental_momentum: 0
```

## Runtime

`add_momentum` on 8805-row historical_scores: **4.56 seconds** (fast — per-ticker groupby + regression, not SQL read).

## P1.1 Scope Protection

Confirmed NOT modified:
- `src/stock_fundamental/ranking/historical.py` — unchanged
- `src/stock_fundamental/ranking/scorer.py` — unchanged
- `src/stock_fundamental/fundamentals/metrics.py` — unchanged
- P1.3 quality/risk fields — unchanged
- P1.4 confidence-adjusted score — unchanged
- P1.5 meaningful-leader fields — unchanged

## P1.1 Single-Active-Trajectory Invariant Verification

The completion report explicitly verifies the P1.1 single-active-trajectory operational invariant:

1. **Methodology versions:** Only one methodology version (`P1.0`) exists in `historical_scores` (8805 rows, 8 snapshots).
2. **Duplicate check:** Zero duplicate `(ticker, snapshot_date, methodology_version)` groups found.
3. **Unique index:** The `idx_historical_scores_unique` index on `(ticker, snapshot_date, methodology_version)` exists and is enforced.
4. **Snapshot dates:** 8 distinct snapshot dates (2023-08-29 through 2026-08-29), consistent with one reconstruction trajectory from `analysis_date=2026-08-29`.
5. **Ticker counts:** Monotonically increasing (1063 → 1125), consistent with a single reconstruction.

**Conclusion:** The existing P1.1 storage workflow satisfies the single-active-trajectory operational invariant. No evidence of multiple active trajectories was found. The current database schema does not independently encode or prove trajectory provenance (no `analysis_date` column), but the operational invariant holds for the current data.
