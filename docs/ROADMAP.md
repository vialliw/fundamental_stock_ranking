# Roadmap

Source of truth for milestone status. Updated by the PM after each accepted
milestone. `DECISION_LOG.md` records the rationale; this file records the
position.

## Status legend
- ✅ PASS / CLOSED — accepted against acceptance criteria; do not reopen without
  new contradicting evidence.
- 🔵 NEXT — highest-priority pending task.
- ⬜ Pending — scheduled, not started.
- 🟡 In progress — task issued to coding agent, awaiting report/QA.
- ❌ Blocked — cannot proceed until a dependency is resolved.

## P0 — Data integrity (can we trust the data and comparisons?)

| ID | Milestone | Status | Commit | Notes |
|----|-----------|--------|--------|-------|
| P0.1 | Security identity / duplicate handling | ✅ | `b292685` | 1,126 rows; 0 dup `(cik,ticker)`; 6 multi-ticker CIK groups documented |
| P0.2 | Classification taxonomy | ✅ | `cdd2c62` | Investment taxonomy; Unknown explicit; coverage sector 91.0% / industry 60.2% / peer 48.5% |
| P0.3 | Benchmark integrity | ✅ | `a69df87` | Per-metric `_level/_group/_n`; silent fallbacks = 0; 70 tests |
| P0.4 | Filing / data provenance | � In progress | — | Task issued to Coding Agent; spec `docs/tasks/P0.4_filing_provenance.md` |
| P0.5 | Final data-quality validation | ⬜ | — | Depends on P0.4 |

## P1 — Ranking intelligence (can we trust the investment score?)

| ID | Milestone | Status | Notes |
|----|-----------|--------|-------|
| P1.1 | Historical factor scores | ⬜ | Gated: PM spec + external review before implementation |
| P1.2 | Fundamental momentum | ⬜ | Gated: spec must settle look-ahead/survivorship/restatements |
| P1.3 | Quality vs risk | ⬜ | |
| P1.4 | Confidence model | ⬜ | Must incorporate benchmark reliability (see DESIGN_DEBT.md) |

## P2 — Explainability / screening

| ID | Milestone | Status | Notes |
|----|-----------|--------|-------|
| P2 | Explainability / screening | ⬜ | Includes "best-in-class" screening; requires benchmark reliability first |

## P3 — Valuation / investment ranking

| ID | Milestone | Status | Notes |
|----|-----------|--------|-------|
| P3 | Valuation + investment ranking | ⬜ | |

## Sequencing rules
- P0.5 cannot start until P0.4 is accepted.
- P1 is gated by a PM-produced P1 architecture spec and external
  (ChatGPT) methodology review.
- Benchmark-reliability design debt (DESIGN_DEBT.md #1) must be addressed
  before peer/industry-relative metrics materially influence investment status
  or "best-in-class" screening (P2).
