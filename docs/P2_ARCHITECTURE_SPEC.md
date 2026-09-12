# P2 Architecture Spec v0.1 (DRAFT) — Explainability & Screening

**Status:** DRAFT — pending PM finalization and external methodology review
**Author:** PM / System Architect
**Date:** 2026-09-12
**Predecessor:** P1 milestone COMPLETE (P1.1–P1.5 all PASS; DEC-008 closed)
**Gating decision:** P2 implementation cannot begin until this spec passes the
external "P2 methodology gate" (same process as P1's DEC-008).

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

Define a `BenchmarkReliability` enum with five bands:

| Band | n range (peer/industry) | Label | Semantic |
|------|------------------------|-------|----------|
| `INVALID` | n < 2 | Invalid | Not calculable or meaningless |
| `LOW` | 2 ≤ n < 5 | Low | Percentile is calculable but not investment-useful |
| `MODERATE` | 5 ≤ n < 10 | Moderate | Usable with caution |
| `GOOD` | 10 ≤ n < 20 | Good | Reasonable benchmark |
| `STRONG` | n ≥ 20 | Strong | Reliable benchmark |

Sector-level reliability uses the same bands but with sector n (typically much
larger).

### 3.3 Fields to add

Add the following columns to `ranking_results`:

```
peer_benchmark_n           INTEGER   -- already exists as peer_group_n; alias for clarity
peer_benchmark_reliability VARCHAR   -- INVALID | LOW | MODERATE | GOOD | STRONG
industry_benchmark_n       INTEGER   -- already exists as industry_n; alias
industry_benchmark_reliability VARCHAR
sector_benchmark_n         INTEGER   -- already exists as sector_n; alias
sector_benchmark_reliability VARCHAR
```

If the existing `*_n` columns are sufficient, no new n columns are needed —
only the reliability labels. The PM decides during task-spec derivation
whether to add aliases or reuse existing columns.

### 3.4 What reliability does NOT change

- Reliability does **not** alter the percentile value (DEC-004).
- Reliability does **not** alter the composite score.
- Reliability does **not** alter the confidence multiplier (which is based on
  data quality, not benchmark size — these are independent dimensions).
- Reliability **does** gate screening: `BEST_IN_CLASS` requires
  `peer_benchmark_reliability ≥ MODERATE` (configurable).

### 3.5 Configuration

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

### 3.6 Open question for external review

> Should benchmark reliability also affect the `quality_status` /
> `risk_status` classification, or only the screening layer? The current
> proposal keeps reliability as a screening gate only, not a scoring input.

---

## 4. Screening layer

### 4.1 Design principles

1. **Configuration-driven** — screen definitions live in `config/screens.yaml`,
   not in Python code.
2. **Composable** — each screen is a set of predicate conditions on
   `ranking_results` columns.
3. **No hard-coded thresholds** — every threshold is a named config parameter
   with a documented default.
4. **Exclusive by default, overlapping by exception** — a ticker can appear in
   multiple screens, but priority screens (TOP_QUALITY, FUNDAMENTALLY_BROKEN)
   are documented as mutually exclusive.
5. **Output** — each screen produces a CSV/parquet in `screen_results/`
   containing the matching tickers and the screen-specific reason fields.

### 4.2 Initial screens

| Screen | Concept | Key conditions (default) |
|--------|---------|--------------------------|
| `TOP_QUALITY` | Highest-quality companies in the universe | `composite_score ≥ 75` AND `data_quality_score ≥ 70` AND `risk_status NOT IN (CRITICAL, HIGH_RISK)` |
| `BEST_IN_CLASS` | Best in a meaningful peer group | `best_in_peer_group = TRUE` AND `peer_group_rank_meaningful = TRUE` AND `peer_benchmark_reliability ≥ MODERATE` |
| `QUALITY_IMPROVING` | High quality with positive momentum | `quality_status IN (EXCELLENT, EXCEPTIONAL)` AND `quality_trend = IMPROVING` |
| `EMERGING_WINNERS` | Moderate quality, strongly improving | `quality_status IN (GOOD, AVERAGE)` AND `fundamental_momentum > 5` AND `quadrant IN (HIGH_QUALITY_IMPROVING, LOW_QUALITY_IMPROVING)` |
| `QUALITY_WITH_RISK` | High quality but elevated risk | `composite_score ≥ 65` AND `risk_status IN (HIGH_RISK, CAUTION)` |
| `VALUE_TRAP` | Looks cheap fundamentally but deteriorating | `composite_score ≥ 50` AND `quality_trend = DETERIORATING` AND `fundamental_momentum < -3` |
| `FUNDAMENTALLY_BROKEN` | Severe fundamental deterioration | `composite_score < 40` AND `risk_status = CRITICAL` AND `quality_trend = DETERIORATING` |
| `INSUFFICIENT_DATA` | Cannot rank confidently | `data_quality_score < 30` OR `confidence_multiplier < 0.5` |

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
    exclusive: false

  BEST_IN_CLASS:
    description: "Best in a meaningful peer group"
    conditions:
      - column: best_in_peer_group
        op: "=="
        value: true
      - column: peer_group_rank_meaningful
        op: "=="
        value: true
      - column: peer_benchmark_reliability
        op: "IN"
        value: ["MODERATE", "GOOD", "STRONG"]
    exclusive: false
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

### 5.4 Implementation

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

The main CSV must not become a 100+ column interface. P2 introduces:

- Benchmark reliability columns (3-6 new columns).
- Screen membership column (`screens` — semicolon-separated screen names).
- No other new columns in the main ranking CSV.

Detailed raw financial metrics remain in `fundamentals_latest.parquet`.

---

## 8. Methodology version

Per P1 §9, the methodology version is incremented when a methodology change
is made. P2 introduces:

- Benchmark reliability bands (new methodology concept).
- Screening definitions (new output, not a scoring change).

**Proposed version:** `"P2.0"` upon P2 completion.

The version is set in `config/ranking.yaml`:

```yaml
ranking:
  methodology_version: "P2.0"
```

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

## 10. Open questions for external review

1. **Reliability band thresholds** — are n=2/5/10/20 the right cutoffs? Should
   they differ for peer vs industry vs sector?
2. **Reliability and scoring** — should reliability affect scoring, or only
   screening? Current proposal: screening only.
3. **Screen overlap policy** — should TOP_QUALITY and FUNDAMENTALLY_BROKEN be
   mutually exclusive? Should a ticker appear in multiple screens?
4. **EMERGING_WINNERS threshold** — is `momentum > 5` the right cutoff, or
   should it be percentile-based within the universe?
5. **VALUE_TRAP definition** — "looks cheap fundamentally" is vague without
   valuation data (P3). Should VALUE_TRAP be deferred to P3, or defined as
   "high composite but deteriorating" without a valuation dimension?
6. **Stock profile format** — text vs JSON vs both? Should the profile be
   interactive (e.g., a web view) or static?
7. **Screening output location** — `screen_results/` directory, or a new
   `screens` table in DuckDB?

---

## 11. Acceptance criteria (to be finalized after external review)

- AC1: Benchmark reliability bands are defined, configured, and applied to all
  peer/industry/sector relative metrics.
- AC2: `*_benchmark_reliability` columns are populated in `ranking_results`.
- AC3: Reliability does not alter percentile values or composite scores.
- AC4: Screening engine reads `config/screens.yaml` and applies all configured
  screens.
- AC5: Each screen produces a CSV output with matching tickers and reason
  fields.
- AC6: `screen` CLI command works with `--date` and `--only` flags.
- AC7: `stock-profile` CLI command produces a structured profile in text and
  JSON formats.
- AC8: Profile includes quality, factors, momentum, risk, classification,
  screens, and explanation sections.
- AC9: Explainability extensions produce momentum/reliability/quadrant-aware
  reason lines.
- AC10: No hard-coded company-specific explanation text.
- AC11: Main ranking CSV does not exceed the agreed column budget.
- AC12: P1 scoring/momentum/quadrant/confidence methodology is unchanged.
- AC13: `Unknown` classifications are not force-resolved.
- AC14: All P1 regression tests pass without modification.
- AC15: Methodology version is bumped to `"P2.0"`.

---

## 12. Change log

| Version | Date | Change |
|---------|------|--------|
| v0.1 | 2026-09-12 | Initial draft for PM/external review |
