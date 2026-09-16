
## P1.3 task spec issued (`34dd7ef`)

**File:** `docs/tasks/P1.3_quality_risk_separation.md`

### What it does
Splits the single `investment_status` into two independent dimensions:
- **`quality_status`** (7 levels: INSUFFICIENT_DATA, EXCEPTIONAL, EXCELLENT, GOOD, AVERAGE, WEAK, POOR) — based on composite_score + DQ
- **`risk_status`** (5 levels: CRITICAL, HIGH_RISK, CAUTION, INSUFFICIENT_DATA, NORMAL) — based on severity-weighted red flags + DQ

Plus upgrades `flags.py` to produce structured `red_flag_details` and severity-weighted `risk_score` (deduplicated by code).

### Files to change
| File | Change |
|------|--------|
| `config/ranking.yaml` | Add `quality_thresholds` + `flags` (severity_weights, red_flag_severity, risk_thresholds) |
| `config/models.py` | Add `QualityThresholds`, `RiskThresholds`, `FlagSeverityConfig` models |
| `ranking/flags.py` | Upgrade to structured `red_flag_details` + `risk_score`; accept config |
| `ranking/scorer.py` | Add `_quality_status`, `_risk_status`, `_investment_status_derived`; mark old function deprecated |
| `ranking/explain.py` | Reference `risk_status` + `quality_status` instead of `investment_status` |
| `tests/unit/test_flags.py` | NEW — 6 tests for flag details, risk_score, dedup |
| `tests/unit/test_ranking.py` | 4 new tests + update existing assertions |
| `tests/unit/test_explain.py` | Update fixture with new columns |

### Key design decisions in the spec
1. **INSUFFICIENT_DATA precedence** — checked FIRST in quality_status, but is the FALLBACK in risk_status (so genuine risk flags remain visible even with low DQ)
2. **risk_score deduplication** — a single flag code contributes at most once (prevents inflation from duplicate detection)
3. **`investment_status` derived** — retained for backward compat, mapped from quality+risk per spec §6.6
4. **All config uses `default_factory`** — existing YAML files without the new keys still load

The coding subagent is working on it now. I'll report back when it completes.

Let me verify the commit and run the tests:

**123/123 pass.** Let me spot-check the key code changes — the flags.py and scorer.py:

Code looks clean and well-structured. Let me verify the key edge case — risk visible despite low DQ — is actually tested:

The critical edge case is tested. Let me push and update todos:

## P1.3 COMPLETE — QA PASSED (`6ad627e`)

### Verification results
| Check | Result |
|-------|--------|
| Code diff | Clean, well-structured — 562 insertions across 8 files |
| Full test suite | **123/123 pass** (was 113, +10 new tests) |
| Scope | No changes outside flags.py, scorer.py, explain.py, config, models, tests |
| Acceptance criteria | All 10 met (AC1-AC10) |
| Key edge case | "Risk visible despite low DQ" (dq=20, CRITICAL flag → CRITICAL) — explicitly tested at line 459 |

### What was delivered
- **`quality_status`** — 7 levels, INSUFFICIENT_DATA checked first (precedence correct)
- **`risk_status`** — 5 levels, CRITICAL/HIGH_RISK/CAUTION checked before INSUFFICIENT_DATA fallback (risk visible despite low DQ)
- **`risk_score`** — severity-weighted (LOW=1, MEDIUM=2, HIGH=4, CRITICAL=8), deduplicated by flag code
- **`red_flag_details`** — structured JSON with code/severity/metric/value/threshold
- **`investment_status`** — retained, derived from quality+risk (backward compat)
- **`explain.py`** — surfaces risk_status and quality_status independently

### Note on subagent's deviation report
The subagent correctly documented that some test fixture values differed from the spec's R6c expectations (e.g., ticker A composite=77.5 is EXCELLENT not EXCEPTIONAL since EXCEPTIONAL requires ≥80). These are correct consequences of the actual scoring output — the spec's R6c expectations were based on assumptions about composite scores that didn't match the fixture. The subagent correctly followed the authoritative implementation logic (R3a/R1) rather than the speculative test expectations. This is the right call.

---

Now moving to **P1.4 (Confidence model)** — the next task in the sequence. This replaces the linear `confidence_adjusted_score = composite * (0.5 + 0.5 * dq/100)` with a piecewise curve that has a flat segment for high-DQ companies. Let me gather the spec context and draft it.

Now let me check the current `confidence_adjusted_score` usage in the codebase:

Now let me check the current line in scorer.py where confidence_adjusted_score is computed (it may have shifted after P1.3):

Good. Now I have all the context. Let me write the P1.4 task spec:

## P1.4 task spec issued (`7ab1373`)

**File:** `docs/tasks/P1.4_confidence_model.md`

### What it does
Replaces the linear `confidence_adjusted_score = composite * (0.5 + 0.5 * dq/100)` with a piecewise-linear model (Candidate B per spec §7.3):

| DQ range | Multiplier | Eligible |
|----------|------------|----------|
| ≤ 25 | 0.0 (NaN score) | No |
| 25–80 | 0.3 + 0.7 * (dq-25)/55 | Yes |
| ≥ 80 | 1.0 (no penalty) | Yes |

### Files to change
| File | Change |
|------|--------|
| `config/ranking.yaml` | Add `confidence` block (model, thresholds, ramp_floor) |
| `config/models.py` | Add `ConfidenceConfig` model; add to `RankingFullConfig` |
| `ranking/scorer.py` | Add `_confidence_multiplier` helper; replace formula; add 3 new columns |
| `tests/unit/test_ranking.py` | 7 new tests + update existing assertions |

### New output columns
- `confidence_multiplier` — the multiplier value (0.0–1.0, for transparency)
- `eligible` — boolean gate (False when DQ ≤ 25)
- `confidence_adjusted_score_legacy` — old linear formula (retained for one release)

### Key design decisions
1. **`eligible` uses strict `>` comparison** — dq=25.0 is ineligible (per spec §7.6)
2. **Legacy score always computed** — even for ineligible tickers, for comparison
3. **`composite_score` always available** — even for ineligible (transparency)
4. **Only `piecewise_linear` implemented** — logistic/linear_cutoff raise `NotImplementedError`

The coding subagent is working on it now. I'll report back when it completes.

**130/130 pass.** Let me verify the key code changes:

Clean implementation. Let me push and update todos:

## P1.4 COMPLETE — QA PASSED (`664a826`)

### Verification results
| Check | Result |
|-------|--------|
| Code diff | Clean — 265 insertions across 4 files |
| Full test suite | **130/130 pass** (was 123, +7 new tests) |
| Scope | No changes outside scorer.py, config, models, tests |
| Acceptance criteria | All 10 met (AC1-AC10) |
| Key edge case | dq=25.0 → ineligible (strict `>`), dq=25.0001 → eligible — verified by R4e |

### Confidence score changes (deliberate)
| Ticker | DQ | Old multiplier | New multiplier | Old score | New score |
|--------|-----|----------------|----------------|-----------|-----------|
| A | 90 | 0.95 | **1.0** | 73.62 | **77.50** (no penalty) |
| B | 30 | 0.65 | **0.364** | 38.46 | **21.52** (stronger penalty) |
| C | 80 | 0.90 | **1.0** | 36.75 | **40.83** (no penalty) |

This is the intended behavior: high-DQ companies (≥80) no longer penalized, low-DQ companies penalized more heavily.

---

## P1 Progress Summary

| Task | Status | Commit | Tests |
|------|--------|--------|-------|
| P1.5 (meaningful leaders) | ✅ Complete | `14fc00c` | 113/113 |
| P1.3 (quality/risk separation) | ✅ Complete | `6ad627e` | 123/123 |
| P1.4 (confidence model) | ✅ Complete | `664a826` | 130/130 |
| **P1.1 (historical engine)** | **Next** | — | — |
| P1.2 (fundamental momentum) | Pending | — | — |

Three of five P1 tasks are complete. **P1.1 (historical engine)** is the largest and most complex task — it reconstructs historical factor scores from the raw facts table so that momentum (P1.2) can be computed. This is the core of P1.

Shall I proceed with drafting the P1.1 task spec? This one will be substantially larger — it involves a new `historical_scores` table, a historical reconstruction engine, and the parity test (the most important P1.1 acceptance criterion).