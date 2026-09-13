# P2 Architecture Spec v0.5 — Explainability & Screening

**Status:** APPROVED v0.5 — external review round 5 PASSED the P2
methodology gate; ready for P2.1 task-spec derivation
**Author:** PM / System Architect
**Date:** 2026-09-13
**Predecessor:** P1 milestone COMPLETE (P1.1–P1.5 all PASS; DEC-008 closed)
**Gating decision:** P2 implementation cannot begin until this spec passes the
external "P2 methodology gate" (same process as P1's DEC-008). **PASSED** in
review round 5 (`P2_ARCHITECTURE_SPEC_review5.md`).

> **v0.2 changes:** Addresses 3 MUST-FIX and 5 SHOULD-FIX items from
> external review round 1 (`P2_ARCHITECTURE_SPEC_review1.md`):
> (1) methodology version stays `P1.0`, not `P2.0`;
> (2) reliability `n` is group-level population, not per-metric;
> (3) `VALUE_TRAP` removed, replaced by `QUALITY_DETERIORATING`, deferred to P3;
> (4) reliability bands are operational heuristics, not statistical authority;
> (5) reliability scope closed — screening/explainability only;
> (6) `BEST_IN_CLASS` simplified (redundant condition removed);
> (7) `EMERGING_WINNERS` threshold explicitly defined as absolute momentum;
> (8) screen exclusivity simplified — all independent/overlapping;
> (9) profile missing-data behavior defined;
> (10) machine-readable reason codes added;
> (11) column discipline tightened — reuse existing `*_n`, add only 5 columns.
>
> **v0.3 changes:** External review round 2 APPROVED with no MUST-FIX items.
> AC1 wording clarified to avoid implying per-metric reliability.
> Implementation-level notes added (§12) for P2.1/P2.4 task-spec derivation:
> verify existing `*_n` semantics, define Unknown-group reliability
> deterministically, keep structured reason objects internally.
>
> **v0.4 changes:** External review round 3 fixes (2 MUST-FIX, 4 SHOULD-FIX):
> (1) `BenchmarkReliability` defined as `IntEnum` with explicit ordinals 0–4;
> string comparison forbidden (§3.2, AC21);
> (2) P2.2 must verify actual P1 status vocabulary before creating screens
> (§12, AC22);
> (3) `Unknown`/missing-group reliability finalized as `INVALID` (§3.4, AC23);
> (4) P2.1 must produce pre-implementation inspection report for `*_n` (§12);
> (5) threshold wording fixed — "no thresholds hard-coded in Python" (§4.1);
> (6) `INSUFFICIENT_DATA` redundancy check documented for P2.2 (§12).
>
> **v0.5 changes:** External review round 4 fixes (1 MUST-FIX, 2 SHOULD-FIX):
> (1) §5.4 contradiction resolved — `Unknown` benchmark groups render
> reliability as `INVALID`, not `N/A`/`null` (AC24);
> (2) enum persistence semantics specified — `VARCHAR` stores enum name, not
> integer or qualified name (§12, P2.1 note 3);
> (3) reliability-band config must be validated as ordered partition at
> startup (§12, P2.1 note 4).

> This spec settles the open methodological questions for P2: benchmark
> reliability bands, screening concepts, stock-profile output, and the
> explainability layer. It is the single source of truth for P2 implementation.
> The coding agent receives task specs derived from this document — never this
> document directly.

---

## 1. Objective

P1 produced a **dynamic intelligence layer**: historical trajectory → momentum
→ quality/risk separation → confidence-adjusted ranking → quadrant
classification. The output answers "how good are this company's fundamentals,
are they getting better or worse, and how confident are we?"

P2 transforms that intelligence into **decision-actionable output**:

1. **Benchmark reliability** — explicitly label how trustworthy each
   peer/industry/sector comparison is, so that "100th percentile of n=3" is no
   longer indistinguishable from "100th percentile of n=69".
2. **Screening** — predefined, configuration-driven screens that surface
   decision-useful cohorts (TOP_QUALITY, BEST_IN_CLASS, QUALITY_IMPROVING,
   etc.) without hard-coding arbitrary thresholds.
3. **Stock profile** — a reusable, structured per-ticker profile that
   consolidates quality, factors, momentum, risk, and classification into a
   human-readable and LLM-consumable format.
4. **Explainability** — reason-code-driven explanations generated from data,
   not hard-coded company-specific text.

P2 does **not** introduce valuation (P3) or change the P1 scoring/momentum
methodology.

---

## 2. Prerequisites and design debt

### 2.1 P1 must be complete

P1 is COMPLETE. All five sub-tasks are PASS:

| Task | Commit | Status |
|------|--------|--------|
| P1.1 Historical reconstruction | `e243a07` | PASS |
| P1.2 Momentum/slope/quadrant/confidence | `c5e9453` | PASS (external review APPROVED) |
| P1.3 Quality/risk separation | `6ad627e` | PASS |
| P1.4 Confidence model | `664a826` | PASS |
| P1.5 Meaningful leader fields | `14fc00c` | PASS |

### 2.2 Design debt that P2 must address

P2 must resolve or explicitly defer the following design-debt items:

| Debt | Description | P2 action |
|------|-------------|-----------|
| DEBT-001 | Small peer-group sample sizes | **Resolve** — define reliability bands (§3) |
| DEBT-002 | Benchmark reliability not adjusted | **Resolve** — add `*_benchmark_reliability` fields (§3) |
| DEBT-003 | Incomplete classification coverage | **Defer** — coverage improvement is operational, not methodological; screens must handle `Unknown` gracefully |
| DEBT-007 | `filings` table not populated | **Defer** — operational ingestion task; P2 screens must not depend on amendment auditing |
| DEBT-008 | Companies with zero metrics | **Defer** — universe-identity task; P2 screens exclude unranked tickers |
| DEBT-009 | `historical_scores` lacks `analysis_date` | **Defer** — P2+ schema amendment; P2 screens consume existing P1.2 momentum output |

### 2.3 What P2 must NOT do

- Do not change the P1 scoring, momentum, quadrant, or confidence methodology.
- Do not change the percentile calculation (DEC-004).
- Do not force-classify `Unknown` sectors/industries/peer groups (DEC-002,
  DEC-003).
- Do not introduce valuation metrics (P3).
- Do not hard-code company-specific explanation text.
- Do not hard-code screening thresholds without documenting and testing them.

---

## 3. Benchmark reliability (DEBT-001 / DEBT-002)

### 3.1 Problem

The current system calculates peer/industry/sector percentiles for every
metric and surfaces `*_n` (the sample size). However:

- A ROIC peer percentile of 99 on n=3 is treated identically to n=69.
- `best_in_peer_group` is already gated by `min_meaningful_group_size=5`
  (P1.5), but the percentile values themselves carry no reliability label.
- The Master Spec (§19) requires a three-layer separation: statistical
  validity, benchmark reliability, and investment significance. Only the first
  layer is currently implemented.

### 3.2 Reliability bands

These are **operational benchmark-reliability bands**, not statistical
confidence intervals or hypothesis-test significance. They are engineering
heuristics for labeling the size of the comparison population. Distribution
shape, outliers, missingness, and peer heterogeneity also matter, but are
not captured by a single n-based label.

Define a `BenchmarkReliability` enum with five bands and an explicit
ordinal. All threshold comparisons (e.g., `≥ MODERATE`) MUST use the enum's
ordinal, never lexical string comparison.

```python
class BenchmarkReliability(IntEnum):
    INVALID  = 0   # n < 2
    LOW      = 1   # 2 <= n < 5
    MODERATE = 2   # 5 <= n < 10
    GOOD     = 3   # 10 <= n < 20
    STRONG   = 4   # n >= 20
```

| Band | Ordinal | n range (peer/industry) | Label | Semantic |
|------|---------|------------------------|-------|----------|
| `INVALID` | 0 | n < 2 | Invalid | Not calculable or meaningless |
| `LOW` | 1 | 2 ≤ n < 5 | Low | Percentile is calculable but not investment-useful |
| `MODERATE` | 2 | 5 ≤ n < 10 | Moderate | Usable with caution |
| `GOOD` | 3 | 10 ≤ n < 20 | Good | Reasonable benchmark |
| `STRONG` | 4 | n ≥ 20 | Strong | Reliable benchmark |

Sector-level reliability uses the same bands but with sector n (typically much
larger).

> **Implementation requirement (P2.1):** The `BenchmarkReliability` enum must
> be an `IntEnum` (or equivalent) with the ordinal values shown above. All
> reliability threshold comparisons in screening and configuration must compare
> ordinals, not strings. A comparison like `reliability >= "MODERATE"` is
> forbidden — it must be `reliability >= BenchmarkReliability.MODERATE`.

### 3.3 Fields to add

Benchmark reliability describes the **statistical size of the peer/industry/
sector comparison population**, not the completeness of an individual metric.
The `n` used for reliability is the number of eligible securities in the
peer/industry/sector group, independent of per-metric non-null counts.

This is a group-level label, not a metric-level label. Different metrics
within the same peer group may have different non-null populations (e.g.,
ROIC may have n=18 while FCF margin has n=11 in the same peer group), but
the reliability label describes the **group population size**, not the
per-metric availability. Metric availability is already surfaced via
per-group coverage columns (`growth_coverage`, etc.) and `data_quality_score`.

Add only the reliability label columns (reuse existing `*_n` columns):

```
peer_benchmark_reliability     VARCHAR   -- INVALID | LOW | MODERATE | GOOD | STRONG
industry_benchmark_reliability VARCHAR
sector_benchmark_reliability  VARCHAR
```

No new `*_n` columns are added. The existing `peer_group_n`, `industry_n`,
and `sector_n` columns are the population sizes that determine the band.

### 3.4 `Unknown` / missing-group reliability — CLOSED

When the classification is `Unknown` or the group is missing, `*_n` is `NaN`.
The reliability is deterministically `INVALID` in all such cases:

| Condition | Reliability |
|-----------|-------------|
| Known group, n=1 | `INVALID` |
| Known group, n=0 | `INVALID` |
| `Unknown` group, n=NaN | `INVALID` |
| Missing group, n=NaN | `INVALID` |
| n=2–4 | `LOW` |
| n=5–9 | `MODERATE` |
| n=10–19 | `GOOD` |
| n≥20 | `STRONG` |

This is conservative: an unclassified stock cannot accidentally satisfy
`BEST_IN_CLASS` because `INVALID < MODERATE`.

### 3.5 What reliability does NOT change

- Reliability does **not** alter the percentile value (DEC-004).
- Reliability does **not** alter the composite score.
- Reliability does **not** alter the confidence multiplier (which is based on
  data quality, not benchmark size — these are independent dimensions).
- Reliability **does** gate screening: `BEST_IN_CLASS` requires
  `peer_benchmark_reliability ≥ MODERATE` (configurable).

### 3.6 Configuration

```yaml
benchmark_reliability:
  bands:
    invalid_max_n: 2          # n < 2 → INVALID
    low_max_n: 5              # n < 5 → LOW
    moderate_max_n: 10        # n < 10 → MODERATE
    good_max_n: 20            # n < 20 → GOOD
                                # n >= 20 → STRONG
  min_reliability_for_best_in_class: MODERATE
```

### 3.7 Reliability scope — CLOSED

> **Decision:** Reliability affects screening eligibility and
> explainability metadata only. It does **not** affect scoring, quality
> status, risk status, confidence multiplier, or momentum. This is a hard
> boundary: reliability is a screening/explainability input, not a scoring
> input.

---

## 4. Screening layer

### 4.1 Design principles

1. **Configuration-driven** — screen definitions live in `config/screens.yaml`,
   not in Python code.
2. **Composable** — each screen is a set of predicate conditions on
   `ranking_results` columns.
3. **No thresholds hard-coded in Python** — all screening thresholds must
   originate from `config/screens.yaml`, with the architecture-defined values
   used as defaults.
4. **Independent and overlapping** — screens are independent and
   composable. A ticker can appear in multiple screens simultaneously (e.g.,
   TOP_QUALITY + BEST_IN_CLASS + QUALITY_IMPROVING). There is no `exclusive`
   flag; the engine returns a set of memberships per ticker.
5. **Output** — each screen produces a CSV/parquet in `screen_results/`
   containing the matching tickers and the screen-specific reason fields.

### 4.2 Initial screens

| Screen | Concept | Key conditions (default) |
|--------|---------|--------------------------|
| `TOP_QUALITY` | Highest-quality companies in the universe | `composite_score ≥ 75` AND `data_quality_score ≥ 70` AND `risk_status NOT IN (CRITICAL, HIGH_RISK)` |
| `BEST_IN_CLASS` | Best in a meaningful peer group | `best_in_peer_group = TRUE` AND `peer_benchmark_reliability ≥ MODERATE` |
| `QUALITY_IMPROVING` | High quality with positive momentum | `quality_status IN (EXCELLENT, EXCEPTIONAL)` AND `quality_trend = IMPROVING` |
| `EMERGING_WINNERS` | Moderate quality, strongly improving | `quality_status IN (GOOD, AVERAGE)` AND `fundamental_momentum > 5` AND `quadrant IN (HIGH_QUALITY_IMPROVING, LOW_QUALITY_IMPROVING)` |

> `fundamental_momentum > 5` is an operational configurable threshold
> measured in composite-score points per quarter-equivalent. It is not a
> percentile rank. P2/P3 may later introduce universe-relative momentum
> percentiles, but P2 uses the absolute threshold.
| `QUALITY_WITH_RISK` | High quality but elevated risk | `composite_score ≥ 65` AND `risk_status IN (HIGH_RISK, CAUTION)` |
| `QUALITY_DETERIORATING` | Formerly high-quality, deteriorating | `composite_score ≥ 50` AND `quality_trend = DETERIORATING` AND `fundamental_momentum < -3` |
| `FUNDAMENTALLY_BROKEN` | Severe fundamental deterioration | `composite_score < 40` AND `risk_status = CRITICAL` AND `quality_trend = DETERIORATING` |
| `INSUFFICIENT_DATA` | Cannot rank confidently | `data_quality_score < 30` OR `confidence_multiplier < 0.5` |

> **VALUE_TRAP is deferred to P3.** A value trap requires a valuation
> dimension ("looks cheap"), which is P3 work. The P2 screen
> `QUALITY_DETERIORATING` identifies the fundamental-deterioration pattern
> without claiming "cheap." P3 can add `VALUE_TRAP` as
> `attractive valuation + good historical fundamentals + deteriorating
> fundamentals`.

### 4.3 Screen configuration format

```yaml
screens:
  TOP_QUALITY:
    description: "Highest-quality companies in the universe"
    conditions:
      - column: composite_score
        op: ">="
        value: 75
      - column: data_quality_score
        op: ">="
        value: 70
      - column: risk_status
        op: "NOT IN"
        value: ["CRITICAL", "HIGH_RISK"]

  BEST_IN_CLASS:
    description: "Best in a meaningful peer group"
    conditions:
      - column: best_in_peer_group
        op: "=="
        value: true
      - column: peer_benchmark_reliability
        op: "IN"
        value: ["MODERATE", "GOOD", "STRONG"]
```

### 4.4 Screening engine

A `ScreeningEngine` class:

```python
class ScreeningEngine:
    def __init__(self, screens_config: ScreensConfig): ...

    def apply_screen(self, df: pd.DataFrame, screen_name: str) -> pd.DataFrame:
        """Return rows matching all conditions for the named screen."""

    def apply_all(self, df: pd.DataFrame) -> dict[str, pd.DataFrame]:
        """Return {screen_name: matching_df} for all configured screens."""

    def screen_summary(self, results: dict[str, pd.DataFrame]) -> pd.DataFrame:
        """Return a summary table: screen_name, count, % of universe."""
```

### 4.5 CLI integration

```bash
stock-fundamental screen --date 2026-08-29
stock-fundamental screen --date 2026-08-29 --only TOP_QUALITY,BEST_IN_CLASS
```

Output: `screen_results/screen_{name}_{date}.csv` per screen, plus
`screen_summary_{date}.csv`.

---

## 5. Stock profile

### 5.1 Design

A reusable `stock-profile` command that produces a structured, human-readable
profile for a single ticker, using the same underlying ranking data (no second
scoring implementation).

### 5.2 Output format

```text
Ticker: DUOL

QUALITY
  Overall percentile: 99.x
  Sector percentile: xx
  Industry percentile: xx
  Peer percentile: xx
  Quality status: EXCEPTIONAL

FACTORS
  Growth: xx
  Profitability: xx
  Cash Generation: xx
  Balance Sheet: xx
  Shareholder Quality: xx
  Stability: xx

MOMENTUM
  Fundamental Momentum: xx
  Quality Trend: IMPROVING
  Quadrant: HIGH_QUALITY_IMPROVING
  Slope: xx
  Momentum Confidence: xx

RISK
  Data Quality: xx
  Risk Status: NORMAL
  Red Flags: 0
  Positive Flags: 3

CLASSIFICATION
  Sector: ...
  Industry: ...
  Peer Group: ...
  Peer Benchmark Reliability: STRONG

SCREENS
  Matches: TOP_QUALITY, BEST_IN_CLASS, QUALITY_IMPROVING

EXPLANATION
  Why good: Strong profitability (score 92.3); Best in peer group; TOP 1% bucket
  Why bad: Moderate balance sheet (score 45.2)
```

### 5.3 CLI integration

```bash
stock-fundamental stock-profile --ticker DUOL --date 2026-08-29
stock-fundamental stock-profile --ticker DUOL --format json
```

### 5.4 Missing-data behavior

When a field is unavailable, the profile must use explicit null/N/A semantics:

- **Text format:** `N/A` (e.g., `Peer percentile: N/A`)
- **JSON format:** `null` (e.g., `"peer_percentile": null`)

This applies to:
- Sector/industry/peer percentiles when classification is `Unknown`.
- Momentum fields when no historical trajectory exists.
- Benchmark reliability is an **exception**: `Unknown`/missing groups produce
  `INVALID` per §3.4 (a computed value, not missing). Render as `INVALID` in
  text and `"INVALID"` in JSON — never `N/A`/`null`.
- Red/positive flags when none are present (empty list, not omitted).
- Screen matches when no screens match (empty list, not omitted).

The distinction is:

```text
Unknown group      → INVALID reliability    (computed value, render as INVALID)
No historical data → null momentum          (no value exists)
Missing percentile → null percentile        (no value exists)
```

Never output misleading `0` or inconsistent placeholders for missing values.

### 5.5 Implementation

- `StockProfile` dataclass built from a single `ranking_results` row.
- `ProfileRenderer` with `to_text()` and `to_json()` methods.
- Reuses `explain.py`'s `add_explanation_columns` for the EXPLANATION section.
- No new scoring logic; pure presentation layer.

---

## 6. Explainability

### 6.1 Design principles

1. **Data-driven** — explanations are generated from ranking data and reason
   codes, not hard-coded company text.
2. **Structured** — use structured reason codes (`HIGH_LEVERAGE`, `HIGH_GROWTH`,
   etc.) that map to human-readable text via a lookup table.
3. **Already partially implemented** — `explain.py` produces `why_good` /
   `why_bad` columns. P2 extends this, does not replace it.

### 6.2 P2 explainability extensions

1. Add momentum-aware explanation lines:
   - "Improving fundamentals (momentum +5.2, trend IMPROVING)"
   - "Deteriorating fundamentals (momentum -3.1, trend DETERIORATING)"
2. Add benchmark-reliability-aware explanation lines:
   - "Best in peer group (n=42, STRONG reliability)"
   - "Best in peer group (n=4, LOW reliability — use with caution)"
3. Add screen-membership summary to the profile.
4. Add quadrant explanation:
   - "HIGH_QUALITY_IMPROVING: strong fundamentals (score 85) and improving
     trajectory (momentum +6.3)"

### 6.3 Machine-readable reason codes

Every explanation line must carry a machine-readable reason code alongside
the human-readable text. This makes the output genuinely LLM-consumable
without relying on parsing prose.

Example structured output:

```json
{
  "code": "BEST_PEER_GROUP",
  "text": "Best in peer group",
  "value": 1,
  "benchmark_n": 42,
  "reliability": "STRONG"
}
```

Reason codes are drawn from a fixed vocabulary:

```text
HIGH_PROFITABILITY, HIGH_GROWTH, STRONG_CASH, LOW_DEBT, BUYBACK, HIGH_ROIC,
BEST_PEER_GROUP, BEST_INDUSTRY, TOP_BUCKET,
IMPROVING_MOMENTUM, DETERIORATING_MOMENTUM, HIGH_QUALITY_IMPROVING,
HIGH_QUALITY_DETERIORATING, LOW_QUALITY_IMPROVING, LOW_QUALITY_DETERIORATING,
INSUFFICIENT_HISTORY,
NEGATIVE_FCF, HIGH_LEVERAGE, DILUTION, COLLAPSING_REVENUE, NEGATIVE_EQUITY,
LOW_DATA_CONFIDENCE, CRITICAL_RISK, HIGH_RISK, WEAK_QUALITY
```

The `why_good` / `why_bad` columns remain as semicolon-joined human-readable
text. A new `reason_codes` column (or JSON field in the profile) carries the
structured codes.

### 6.3 What NOT to do

- Do not generate company-specific narrative text.
- Do not call an LLM at runtime to generate explanations.
- Do not hard-code individual company explanations.
- The LLM pack remains a separate output for LLM consumption; the explainability
  layer produces structured reason codes and templated text for human display.

---

## 7. Output design

### 7.1 Conceptual outputs (per Master Spec §22)

| Output | Content | Format |
|--------|---------|--------|
| `ranking_latest.csv` | Concise screening/ranking fields | CSV |
| `fundamentals_latest.parquet` | Detailed fundamental metrics | Parquet |
| `benchmarks_latest.parquet` | Sector/industry/peer benchmark statistics | Parquet |
| `historical_scores.parquet` | Historical factor/composite scores | Parquet |
| `screen_results/` | Predefined screening outputs | CSV per screen |
| `stock_profile_{ticker}.txt` | Per-ticker profile | Text/JSON |

### 7.2 Column discipline

The main CSV must not become a 100+ column interface. P2 introduces only:

- `peer_benchmark_reliability` (VARCHAR)
- `industry_benchmark_reliability` (VARCHAR)
- `sector_benchmark_reliability` (VARCHAR)
- `screens` (VARCHAR — semicolon-separated screen names)
- `reason_codes` (VARCHAR — semicolon-separated reason codes)

No new `*_n` columns are added; the existing `peer_group_n`, `industry_n`,
and `sector_n` columns are reused for reliability band determination.

Detailed raw financial metrics remain in `fundamentals_latest.parquet`.

---

## 8. Methodology version

**P2 does NOT change the P1 ranking methodology version.**

The active ranking methodology remains `"P1.0"` because P2 does not alter
factor definitions, factor transformations, percentile calculation, group
weighting, composite scoring, historical reconstruction, momentum, quadrant,
risk, quality, or confidence methodology.

P1.2's momentum engine filters `historical_scores` by `methodology_version`.
Changing the version to `"P2.0"` would cause the existing P1.0 historical
trajectory to become invisible to the active methodology, breaking momentum
lookup, `--with-momentum`, and methodology-version isolation. This is a
hard constraint.

> **Principle:** Methodology version changes only when the numerical
> ranking/momentum methodology changes. New screening, explainability,
> presentation, and reliability metadata do not by themselves create a new
> scoring methodology version.

The version remains in `config/ranking.yaml`:

```yaml
ranking:
  methodology_version: "P1.0"   # unchanged through P2
```

If P2 feature/output version tracking is required, use a separate field:

```yaml
output_version: "P2.0"
```

This does not affect `historical_scores` or `ranking_results.methodology_version`.

---

## 9. Task breakdown (proposed)

| Task | Title | Depends on | Description |
|------|-------|------------|-------------|
| P2.1 | Benchmark reliability bands | P1 complete | Add `*_benchmark_reliability` fields and config (§3) |
| P2.2 | Screening engine | P2.1 | Config-driven screening engine + `screen` CLI command (§4) |
| P2.3 | Stock profile | P2.1, P2.2 | `stock-profile` command with text/JSON output (§5) |
| P2.4 | Explainability extensions | P2.1, P2.2 | Momentum/reliability/quadrant-aware explanations (§6) |
| P2.5 | Output design | P2.2, P2.3 | Column discipline, output partitioning, export updates (§7) |

### Sequencing

```text
P2.1 → P2.2 → P2.3 → P2.4 → P2.5
```

P2.1 is the foundation: screening depends on reliability labels. P2.3 and
P2.4 can partially overlap once P2.2 is done. P2.5 is the final integration.

---

## 10. Open questions — RESOLVED

All open questions from v0.1 have been resolved by the external review
(`P2_ARCHITECTURE_SPEC_review1.md`):

| Question | Decision |
|----------|----------|
| Reliability n thresholds | Keep 2/5/10/20 as configurable operational bands |
| Reliability affects scoring? | **NO** |
| Reliability affects confidence? | **NO** |
| Reliability affects quality/risk? | **NO** |
| Reliability affects screening? | **YES** |
| Reliability affects explanations? | **YES** |
| Screen overlap | **YES — screens are independently composable** |
| `EMERGING_WINNERS > 5` | Keep as configurable absolute momentum threshold for P2 |
| `VALUE_TRAP` | **REMOVED** — deferred to P3 (requires valuation dimension) |
| Profile format | Both text + JSON |
| Profile missing values | Explicit null/N/A semantics |
| Screen output | Files for P2; database table can be future enhancement |
| Methodology version | **DO NOT change P1.0 → P2.0**; keep `P1.0` |
| Reliability n granularity | Group-level population size, not per-metric |

---

## 11. Acceptance criteria

- AC1: Benchmark reliability bands are defined, configured, and populated
  for the peer/industry/sector comparison groups represented by the relative
  metrics (group-level, not per-metric).
- AC2: `*_benchmark_reliability` columns are populated in `ranking_results`.
- AC3: Reliability does not alter percentile values or composite scores.
- AC4: Reliability does not affect scoring, quality status, risk status,
  confidence multiplier, or momentum.
- AC5: Reliability `n` is the group-level population size, not per-metric.
- AC6: Screening engine reads `config/screens.yaml` and applies all configured
  screens.
- AC7: Each screen produces a CSV output with matching tickers and reason
  fields.
- AC8: `screen` CLI command works with `--date` and `--only` flags.
- AC9: `stock-profile` CLI command produces a structured profile in text and
  JSON formats.
- AC10: Profile includes quality, factors, momentum, risk, classification,
  screens, and explanation sections.
- AC11: Profile uses explicit null/N/A semantics for missing data.
- AC12: Explainability extensions produce momentum/reliability/quadrant-aware
  reason lines with machine-readable reason codes.
- AC13: No hard-coded company-specific explanation text.
- AC14: Main ranking CSV does not exceed the agreed column budget.
- AC15: P1 scoring/momentum/quadrant/confidence methodology is unchanged.
- AC16: P1 `methodology_version` remains `"P1.0"` (not bumped to `"P2.0"`).
- AC17: `Unknown` classifications are not force-resolved.
- AC18: All P1 regression tests pass without modification.
- AC19: `VALUE_TRAP` screen is not implemented in P2 (deferred to P3).
- AC20: Screens are independent and overlapping (no `exclusive` flag).
- AC21: `BenchmarkReliability` is an `IntEnum` with ordinals 0–4; all
  threshold comparisons use ordinals, never string comparison.
- AC22: Screen predicates use the actual P1 `quality_status`, `risk_status`,
  `quality_trend`, and `quadrant` values (verified against the P1
  implementation, not inferred from this spec).
- AC23: `Unknown`/missing-group reliability is deterministically `INVALID`.
- AC24: Stock-profile rendering preserves §3.4 reliability semantics:
  `Unknown`/missing benchmark groups render reliability as `INVALID`, not
  `null`/`N/A`.

---

## 12. Implementation-level notes for task-spec derivation

The external review rounds 2 and 3 (`P2_ARCHITECTURE_SPEC_review2.md`,
`P2_ARCHITECTURE_SPEC_review3.md`) APPROVED the architecture. Review round 3
raised 2 MUST-FIX and 4 SHOULD-FIX items that are addressed in v0.4 below
and must be carried into the P2.1 and P2.2 task specs.

### P2.1 task-spec requirements

1. **Verify existing `*_n` semantics (MUST):** The P2.1 task spec must require
   Devin to produce a **pre-implementation inspection report** for
   `peer_group_n`, `industry_n`, and `sector_n` documenting:
   - source (which module computes them)
   - calculation (how they are derived)
   - represents (group population vs metric non-null count)
   - example values from the runtime DB

   P2.1 MUST NOT modify the existing `*_n` calculation. Reliability bands
   must consume those existing fields exactly as defined by P1.

2. **`Unknown`/missing-group reliability (CLOSED in §3.4):** Reliability is
   `INVALID` for all cases where n < 2 or n is NaN (Unknown/missing group).
   This is now a final decision, not "e.g."

3. **Reliability enum must be ordinal-aware (MUST):** `BenchmarkReliability`
   must be an `IntEnum` with ordinals 0–4 (§3.2). All threshold comparisons
   must use ordinals, never string comparison. `reliability >= "MODERATE"`
   is forbidden; `reliability >= BenchmarkReliability.MODERATE` is required.

4. **Enum persistence semantics (MUST):** Internally, reliability is an
   `IntEnum`. In `ranking_results` and exports, it is persisted as the enum
   **name** (`"MODERATE"`, `"STRONG"`, etc.), never as the integer or a
   qualified name:

   ```text
   Internal:    BenchmarkReliability.MODERATE   # IntEnum(2)
   Persistence: "MODERATE"                      # enum name, VARCHAR
   Never:       2, "2", "BenchmarkReliability.MODERATE"
   ```

   The screening engine must convert persisted strings back to enum members
   before ordinal comparison.

5. **Validate reliability-band configuration (MUST):** At startup/config
   load, validate that band thresholds form an ordered partition:

   ```text
   0 <= invalid_max_n < low_max_n < moderate_max_n < good_max_n
   ```

   Invalid configuration must fail fast at config load — never guess,
   reorder, or silently accept.

### P2.2 task-spec requirements

6. **Verify actual P1 status vocabulary (MUST):** Before creating
   `screens.yaml`, the P2.2 task spec must require Devin to inspect the
   current P1.3 scorer and `ranking_results` schema and enumerate the exact
   allowed values for `quality_status`, `risk_status`, `quality_trend`, and
   `quadrant`. Screen predicates MUST use the actual P1 values. No new status
   vocabulary may be introduced by P2.

   > **Do not infer P1 enum values from this architecture document. Inspect
   > the actual P1 implementation/schema and use the values that exist in
   > `ranking_results`.**

   This must be a P2.2 acceptance criterion, not merely an implementation
   note. It prevents "tests pass on synthetic data, production screen
   returns zero rows" failures.

7. **`INSUFFICIENT_DATA` redundancy check:** P1.4's `confidence_multiplier`
   is derived from `data_quality_score`. The `INSUFFICIENT_DATA` screen uses
   both `data_quality_score < 30` and `confidence_multiplier < 0.5`. The
   P2.2 task spec must document why both conditions exist and test that the
   combination catches the intended stocks (i.e., confirm they are not
   fully redundant).

### P2.4 task-spec requirements

8. **Keep structured reason objects internally (MUST):** The internal
   representation of reason codes must remain structured (list of objects
   with `code`, `value`, `benchmark_n`, `reliability`). Flattening to
   semicolon-separated strings happens only when producing the CSV column.

---

## 13. Change log

| Version | Date | Change |
|---------|------|--------|
| v0.1 | 2026-09-12 | Initial draft for PM/external review |
| v0.2 | 2026-09-12 | External review round 1 fixes: methodology version, reliability granularity, VALUE_TRAP removal, reliability scope, screen simplification, profile missing-data, reason codes, column discipline |
| v0.3 | 2026-09-13 | External review round 2 APPROVED; AC1 wording clarified; implementation-level notes added for P2.1/P2.4 task-spec derivation |
| v0.4 | 2026-09-13 | External review round 3 fixes: reliability IntEnum ordinals, P1 status vocabulary verification, Unknown reliability finalized, *_n inspection report, threshold wording, INSUFFICIENT_DATA redundancy check |
| v0.5 | 2026-09-13 | External review round 4 fixes: §5.4 Unknown reliability contradiction resolved (AC24), enum persistence semantics, config band validation. External review round 5: **APPROVED — P2 methodology gate PASSED**; §12 numbering cleaned up |
