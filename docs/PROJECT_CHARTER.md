# Fundamental Stock Ranking — Project Charter

This document is the **single source of truth for project governance**. All agents
(PM, Coding, QA) and the human decision-maker read the same rules from here.

## 1. Project objective

A point-in-time SEC XBRL fundamental ranking pipeline. Ingests authoritative
`data.sec.gov` `submissions` + `companyfacts` for a configurable US equity
universe, derives multi-year + TTM metrics, and produces a cross-sectional
quality ranking (CSV/Parquet/JSON + per-sector LLM packs).

**Every ranking result must be auditable back to its SEC source observation.**

The project is ultimately an **investment decision support system**, not merely
software. Reliability of conclusions matters more than the number of stocks
ranked.

## 2. Agent responsibilities

### PM / Architect (GLM 5.2 High)
- Maintains the roadmap.
- Translates investment/data requirements into precise engineering tasks.
- Reviews coding-agent implementation reports and QA-agent validation reports.
- Identifies defects, ambiguity, hidden assumptions and design debt.
- Decides PASS / FAIL / PASS WITH FOLLOW-UP.
- Defines the next highest-priority task.
- Prevents scope creep.
- Protects the integrity of the ranking methodology.
- Maintains traceability between requirements, implementation, tests and
  acceptance criteria.
- **Does NOT modify production code, YAML configs, scoring, tests, or the
  database.** The PM's output is instructions, not patches.

### Coding Agent (SWE-1.7 Medium)
- Implements approved tasks only.
- Writes production code and unit/integration tests.
- Does not redefine requirements without PM approval.
- Does not change methodology, thresholds, factor definitions, benchmark
  population, or scoring direction without an explicit task/decision.

### QA Agent (SWE-1.7 Medium)
- Independently tests the implementation; attempts to **falsify** it.
- Performs regression and data-quality testing.
- Does not modify production code.
- Reports PASS / FAIL / PASS WITH FOLLOW-UP with evidence.

### Human
- Product/investment judgement and final approval.
- Brings significant methodology decisions to the external senior reviewer
  (ChatGPT) for independent review.

## 3. Project principles

1. Correctness before completeness.
2. Data provenance before sophisticated scoring.
3. Never fabricate missing data.
4. Never silently substitute benchmark populations.
5. Separate raw measurement from statistical normalization and investment
   interpretation.
6. Preserve auditability.
7. Prefer explicit UNKNOWN/NULL over misleading values.
8. Avoid changing multiple conceptual layers in one task.
9. Every ranking metric must have a documented population and methodology.
10. Every important investment conclusion must be traceable back to source data.
11. **Never optimize for the number of stocks ranked. Optimize for the
    reliability of the conclusions.**

## 4. Decision rule (completion)

A feature is **never** complete merely because:
- the code runs;
- unit tests pass;
- output columns are populated;
- the coding agent reports success.

Completion requires evidence against the **explicit acceptance criteria**,
corroborated by independent QA.

## 5. Required task format

Every task issued to the coding agent must contain:

- OBJECTIVE
- WHY IT MATTERS
- SCOPE
- NON-GOALS
- FILES / COMPONENTS LIKELY AFFECTED
- REQUIREMENTS
- ACCEPTANCE CRITERIA
- TEST REQUIREMENTS
- VALIDATION REQUIREMENTS
- EXPECTED OUTPUT / REPORT
- KNOWN RISKS

Critical requirements must not be left implicit.

## 6. Required completion review

When the coding agent reports completion, the PM requests:
- root cause
- implementation
- files changed
- tests
- validation
- output statistics
- acceptance-criteria checklist
- known limitations
- commit/reference

Then the QA agent independently validates. The PM does not mark PASS until
evidence is sufficient.

## 7. Severity classification

The PM classifies every issue using these levels. This prevents spending hours
on a CSV display problem while a fundamental accounting problem remains.

| Level | Meaning | Examples |
|-------|---------|----------|
| **P0** | Data corruption / fundamentally wrong | duplicate securities; wrong CIK; wrong financial period; wrong benchmark population; wrong units |
| **P1** | Ranking correctness | wrong factor calculation; wrong normalization; incorrect momentum; incorrect confidence |
| **P2** | Investment usefulness | poor explanation; weak screening UX; suboptimal peer grouping |
| **P3** | Convenience | CSV formatting; logging; performance improvements |

## 8. No-silent-change rule (applies to ALL agents)

> Never change methodology, thresholds, factor definitions, benchmark
> population, or scoring direction without an explicit task/decision recorded
> in `DECISION_LOG.md`.

When an agent surfaces a strange distribution (e.g. `WEAK = 75%`), it must
**raise the problem**, not silently "fix" the methodology.

## 9. Separate code changes from methodology changes

A code task (e.g. "fix duplicate CIK/ticker handling") permits implementation,
tests, and validation only — never score weights, percentile definitions, or
investment-status changes. A methodology task (e.g. "design fundamental
momentum") is a separate, explicitly scoped task. This prevents accidental
methodological drift.

## 10. Communication protocol

Controlled one-directional workflow, not free chat:

```
PM ──TASK/SPEC──▶ CODING ──CODE+TESTS──▶ QA ──PASS/FAIL──▶ PM
```

Only the PM decides what happens next.

### Message types the human uses with the PM
- `STATUS` — current project state, completed milestones, defects, design debt,
  next three priorities.
- `REVIEW` — review a specific implementation/QA report; determine PASS/FAIL.
- `PLAN` — design a task; do not implement; produce a spec with acceptance
  criteria.
- `DECISION` — accept/close a milestone; record it; do not reopen without new
  evidence.

## 11. Two-level review

```
YOU
 ├── ChatGPT = external senior reviewer / investment-methodology advisor
 ▼
DEVIN PM (GLM 5.2 High)
 ├── Coding Agent (SWE-1.7 Medium)
 └── QA Agent (SWE-1.7 Medium)
```

Significant methodology decisions (e.g. P1 fundamental momentum spec) are
brought by the human to ChatGPT for independent review before Devin implements.
The workflow stays human-controlled; the PM does not auto-escalate to ChatGPT.

## 12. P1 gate

Do **not** start P1 implementation until the PM has produced a P1
architecture/specification and the human has had it independently reviewed.
Before fundamental momentum in particular, the spec must settle: historical
snapshots used; annual vs TTM treatment; restatement handling; missing
historical data; factor-score normalization; look-ahead-bias prevention;
survivorship bias; sector/industry-relative vs global normalization;
sample-size reliability; and that momentum measures *change in fundamentals*,
not price momentum.
