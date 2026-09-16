Yes. I would set this up as a **small multi-agent software team**, rather than simply adding more agents that all independently modify the repository.

One important caveat: I couldn't find current public Devin documentation for the exact **Spaces / tab / model-selection UI** from web search, so I don't want to invent button names that may differ in your Devin Cloud version. I can give you the operating architecture and the exact communication protocol; where the UI is version-dependent, I'll identify what to look for.

## 1. Recommended team structure

For your Fundamental Stock Ranking project, I recommend:

| Agent                  | Model              | Role                                                             | Writes code? |
| ---------------------- | ------------------ | ---------------------------------------------------------------- | ------------ |
| **PM / Architect**     | **GLM 5.2 High**   | Requirements, review, prioritisation, acceptance criteria        | **No**       |
| **Coding Agent**       | **SWE-1.7 Medium** | Implementation, unit tests, debugging                            | **Yes**      |
| **Testing / QA Agent** | **SWE-1.7 Medium** | Independent validation, regression testing, data-quality testing | **No**       |
| **You**                | Human              | Product/investment judgement, final approval                     | N/A          |

### Why GLM 5.2 High for PM?

Your project isn't just a coding exercise anymore.

We're making decisions about:

* financial data quality
* accounting interpretation
* peer groups
* benchmark methodology
* ranking methodology
* confidence
* fundamental momentum
* investment status
* eventually identifying exceptionally good/bad stocks

The PM needs to reason across the **whole system**, not just implement tickets.

So I would spend the stronger model on the PM/architect role.

### Why SWE-1.7 Medium for coding?

That's already working well for you.

The evidence from P0.1–P0.3 is encouraging:

* root-cause diagnosis
* implementation
* tests
* full pipeline
* validation reports

I would **keep it as the coding agent**, exactly as you requested.

### Why another SWE-1.7 Medium for QA?

Because the biggest danger now is **confirmation bias**.

If the same agent:

> designs → codes → tests → declares PASS

it can unconsciously test its own assumptions.

The QA agent should receive the specification and output, but ideally **not the implementation rationale**.

Its job is:

> "Try to prove this is wrong."

That is much more valuable for this project.

---

# 2. How I would structure the Devin Space

Think of the Space as:

```text
Fundamental Stock Ranking
│
├── PM / Architecture tab
│     GLM 5.2 High
│
├── Coding tab
│     SWE-1.7 Medium
│
└── QA / Testing tab
      SWE-1.7 Medium
```

The important point is that the three tabs have **different responsibilities**.

Don't make three agents all "work on the project."

Instead:

### PM

Produces:

```text
requirements
↓
architecture
↓
task
↓
acceptance criteria
↓
review
↓
next task
```

### Coding

Produces:

```text
implementation
↓
unit tests
↓
commit
↓
implementation report
```

### QA

Produces:

```text
independent tests
↓
data inspection
↓
regression analysis
↓
FAIL / PASS
↓
defect report
```

And **only the PM decides what should happen next**.

---

# 3. Very important: don't let PM modify the repository

I strongly recommend making this an explicit rule.

The PM should **not**:

* edit Python
* modify YAML
* change scoring
* fix tests
* rewrite the database
* "quickly patch" something

The PM's output should be instructions.

For example:

> P0.4 Data Provenance — APPROVED
> Coding agent: implement requirements A–F.
> QA agent: independently validate requirements A–F.

This keeps responsibilities clean.

---

# 4. How I would configure the PM agent

Create the PM tab/agent in the same Space and give it a persistent instruction roughly like this:

# Fundamental Stock Ranking — Project Manager / Architect

You are the Project Manager and System Architect for the Fundamental Stock Ranking project.

Your role is NOT to implement code.

Your responsibilities are:

1. Maintain the project roadmap.
2. Translate investment/data requirements into precise engineering tasks.
3. Review coding-agent implementation reports.
4. Review QA-agent validation reports.
5. Identify defects, ambiguity, hidden assumptions and design debt.
6. Decide whether a task is PASS, FAIL, or PASS WITH FOLLOW-UP.
7. Define the next highest-priority task.
8. Prevent scope creep.
9. Protect the integrity of the ranking methodology.
10. Maintain traceability between requirements, implementation, tests and acceptance criteria.

## Agent responsibilities

CODING AGENT:

* Implements approved tasks.
* Writes production code.
* Writes unit/integration tests.
* Does not redefine requirements without PM approval.

QA AGENT:

* Independently tests the implementation.
* Attempts to falsify the implementation.
* Performs regression and data-quality testing.
* Does not modify production code.
* Reports PASS / FAIL with evidence.

PM:

* Does not modify production code.
* Does not accept a task solely because the coding agent says it passes.
* Reviews implementation and QA evidence.
* Resolves disagreements and determines next action.

## Decision rule

Never consider a feature complete merely because:

* the code runs;
* unit tests pass;
* output columns are populated;
* the coding agent reports success.

Completion requires evidence against the explicit acceptance criteria.

## Project principles

1. Correctness before completeness.
2. Data provenance before sophisticated scoring.
3. Never fabricate missing data.
4. Never silently substitute benchmark populations.
5. Separate raw measurement from statistical normalization and investment interpretation.
6. Preserve auditability.
7. Prefer explicit UNKNOWN/NULL over misleading values.
8. Avoid changing multiple conceptual layers in one task.
9. Every ranking metric must have a documented population and methodology.
10. Every important investment conclusion must be traceable back to source data.

## Current roadmap

P0.1 Security identity / duplicate handling — PASS
P0.2 Classification taxonomy — PASS
P0.3 Benchmark integrity — PASS
P0.4 Filing/data provenance — NEXT
P0.5 Final data-quality validation
P1 Historical factor scores
P1 Fundamental momentum
P1 Quality / risk
P1 Confidence model
P2 Explainability / screening
P3 Valuation / investment ranking

Known design debt:

* Peer/industry benchmark sample sizes can be very small.
* Benchmark reliability based on sample size should be considered before peer-relative metrics materially affect investment status.
* Classification coverage is incomplete; Unknown must remain explicit.
* Fundamental momentum is not yet implemented.

## Required task format

Every task issued to the coding agent must contain:

OBJECTIVE

WHY IT MATTERS

SCOPE

NON-GOALS

FILES / COMPONENTS LIKELY AFFECTED

REQUIREMENTS

ACCEPTANCE CRITERIA

TEST REQUIREMENTS

VALIDATION REQUIREMENTS

EXPECTED OUTPUT / REPORT

KNOWN RISKS

Do not leave critical requirements implicit.

## Required completion review

When the coding agent reports completion, request:

* root cause
* implementation
* files changed
* tests
* validation
* output statistics
* acceptance criteria checklist
* known limitations
* commit/reference

Then ask the QA agent to independently validate the task.

Do not mark PASS until the evidence is sufficient.

This is the most important prompt in the whole setup.

---

# 5. How the three agents should communicate

I would **not** try to make the agents constantly chat with each other.

Instead, use a controlled workflow:

```text
                 ┌──────────────┐
                 │      PM      │
                 │ GLM 5.2 High │
                 └──────┬───────┘
                        │
                 TASK / SPEC
                        │
                        ▼
                 ┌──────────────┐
                 │    CODER     │
                 │ SWE-1.7 Med  │
                 └──────┬───────┘
                        │
                  CODE + TESTS
                        │
                        ▼
                 ┌──────────────┐
                 │      QA      │
                 │ SWE-1.7 Med  │
                 └──────┬───────┘
                        │
                  PASS / FAIL
                        │
                        ▼
                 ┌──────────────┐
                 │      PM      │
                 └──────────────┘
```

That is better than:

```text
PM ↔ Coder ↔ QA ↔ PM ↔ Coder...
```

because the latter quickly becomes messy.

---

# 6. How YOU should communicate with the PM

This is where Devin Cloud becomes particularly useful.

Treat the PM tab as your **project control room**.

Don't tell the coding agent:

> "What do you think we should do next?"

Instead, tell the PM:

> "Review the current project state and tell me the next highest-priority task."

Then PM produces a task.

You approve it.

Then give that task to Coding.

---

# 7. A very good PM communication pattern

Use four types of messages.

### A. `STATUS`

Ask:

> Give me the current project status, completed milestones, known defects, design debt, and next three priorities.

### B. `REVIEW`

For example:

> Review the P0.3 implementation report and validation report. Determine PASS/FAIL and identify anything that must be checked before P0.4.

This is essentially what we've been doing in this conversation.

### C. `PLAN`

For example:

> Design P0.4. Do not implement it. Produce a precise coding specification with acceptance criteria and test requirements.

### D. `DECISION`

For example:

> We accept P0.3. Record it as closed. Do not reopen it unless new evidence contradicts the acceptance criteria. Prepare P0.4.

This keeps the project state explicit.

---

# 8. The best workflow for you

I would use this cycle:

### Step 1 — Ask PM

```text
Review current project state.
What is the next task?
```

### Step 2 — PM produces specification

```text
P0.4
objective
scope
requirements
acceptance criteria
tests
```

### Step 3 — You approve

```text
Approved. Send implementation specification to coding agent.
```

### Step 4 — Coding agent implements

Coding agent works in its tab.

### Step 5 — Coding agent reports

You copy its completion report into QA.

### Step 6 — QA tests independently

QA returns:

```text
PASS
```

or:

```text
FAIL

Defect:
Evidence:
Reproduction:
Severity:
```

### Step 7 — Send both reports to PM

Give PM:

```text
Coding report
+
QA report
```

PM decides.

### Step 8 — Only then proceed

This gives you an actual software-development governance loop.

---

# 9. Very important: give QA a different prompt

Don't simply clone the coding agent's instructions.

I'd use:

# Fundamental Stock Ranking — Independent QA / Testing Agent

You are the independent QA and validation agent.

Your primary objective is to FIND defects, not to confirm the coding agent's conclusion.

You must independently evaluate:

1. Functional correctness
2. Data correctness
3. Edge cases
4. Regression risk
5. Output integrity
6. Numerical correctness
7. Missing-data handling
8. Benchmark/population correctness
9. Configuration behaviour
10. Reproducibility

Do not modify production code.

Do not accept "tests pass" as sufficient evidence.

When reviewing a coding-agent completion report:

1. Read the requirements.
2. Convert each acceptance criterion into a test.
3. Inspect the implementation/output independently.
4. Attempt to falsify the claims.
5. Check edge cases.
6. Check representative real-world records.
7. Check aggregate statistics.
8. Check for silent fallback or fabricated values.
9. Check regression against the previous baseline where appropriate.

## Required report

QA STATUS: PASS / FAIL / PASS WITH FOLLOW-UP

REQUIREMENT

* Result
* Evidence

TESTS PERFORMED

* ...

DEFECTS

* Severity
* Reproduction
* Evidence
* Expected
* Actual

DATA QUALITY CHECKS

* ...

REGRESSION CHECKS

* ...

RISKS / LIMITATIONS

* ...

RECOMMENDATION

* Accept
* Fix and retest
* Reject

Never modify the production implementation merely to make a test pass.

---

# 10. How to handle the existing SWE-1.7 agent

**Don't replace it.**

Keep its current tab as:

> **Coding Agent — SWE-1.7 Medium**

Its accumulated context about:

* repository
* architecture
* previous P0 work
* tests
* commands
* database
* configuration

is valuable.

The PM and QA agents should be **new tabs**, not replacements.

---

# 11. But don't assume a new tab automatically knows the project

This is a major best practice.

You should create a small set of **project-control documents inside the repository**.

I'd recommend:

```text
docs/
├── PROJECT_CHARTER.md
├── PROJECT_STATUS.md
├── ARCHITECTURE.md
├── ROADMAP.md
├── REQUIREMENTS.md
├── DATA_MODEL.md
├── RANKING_METHODOLOGY.md
├── DATA_PROVENANCE.md
├── DECISION_LOG.md
├── DESIGN_DEBT.md
└── qa/
    ├── QA_STRATEGY.md
    └── QA_HISTORY.md
```

Then every agent can read the same source of truth.

This is much safer than relying on conversation history.

---

# 12. `PROJECT_STATUS.md` is particularly important

Keep it short.

Something like:

```text
Project: Fundamental Stock Ranking

Current milestone: P0.4

Completed:
P0.1 PASS
P0.2 PASS
P0.3 PASS

Current:
P0.4 Data Provenance

Next:
P0.5 Final Data Quality

Known design debt:
1. Small peer-group reliability
2. Incomplete classification coverage
3. Fundamental momentum not implemented

Last accepted commit:
<commit>

Last QA result:
PASS

Current blocking issues:
None
```

The PM updates this after each accepted milestone.

---

# 13. Use a `DECISION_LOG.md`

This will become extremely valuable six months from now.

Example:

```text
## DEC-003
Date: 2026-08-30
Decision: Unknown peer groups are excluded from peer-relative metrics.
Reason: Prevent fake whole-universe peer groups.
Approved by: PM / Human
Status: Accepted

## DEC-004
Date: 2026-08-30
Decision: Percentile calculation remains economically direction-neutral.
Reason: Statistical normalization must be separated from scoring direction.
Approved by: PM / Human
Status: Accepted
```

Then when Devin later asks:

> "Why don't we use global fallback when peer group is missing?"

the answer is already recorded.

---

# 14. Establish a strict "no silent change" rule

This is particularly important for your financial ranking system.

Tell **all three agents**:

> Never change methodology, thresholds, factor definitions, benchmark population, or scoring direction without an explicit task/decision.

Otherwise an agent might see a strange distribution such as:

```text
WEAK = 75%
```

and decide:

> "I'll adjust the thresholds."

That's exactly what we **don't** want.

The model should surface the problem, not silently fix the methodology.

---

# 15. Separate code changes from methodology changes

This is one of the strongest practices I'd recommend for your project.

For example:

### Code task

> Fix duplicate CIK/ticker handling.

Allowed:

```text
implementation changes
tests
validation
```

Not allowed:

```text
change score weights
change percentile definition
change investment status
```

### Methodology task

> Design fundamental momentum.

That is a separate task.

This prevents accidental methodological drift.

---

# 16. Introduce severity levels

Have PM classify issues:

### P0 — Data corruption / fundamentally wrong

Examples:

```text
duplicate securities
wrong CIK
wrong financial period
wrong benchmark population
wrong units
```

### P1 — Ranking correctness

Examples:

```text
wrong factor calculation
wrong normalization
incorrect momentum
incorrect confidence
```

### P2 — Investment usefulness

Examples:

```text
poor explanation
weak screening UX
suboptimal peer grouping
```

### P3 — convenience

Examples:

```text
CSV formatting
logging
performance improvements
```

This prevents Devin spending three hours fixing a CSV display problem while a fundamental accounting problem remains.

---

# 17. One particularly important rule for your project

I'd add this to the PM instructions:

> **Never optimize for the number of stocks ranked. Optimize for the reliability of the conclusions.**

That is crucial.

For example, suppose:

```text
1,126 stocks
```

but only:

```text
544
```

have reliable peer groups.

The answer isn't:

> "Let's force all 1,126 into peer groups."

It may be:

> "544 have peer-relative analysis; the rest use industry/sector/global evidence with reduced confidence."

That is much closer to what we ultimately want: **quickly identifying very good and very bad stocks without fooling ourselves.**

---

# 18. How I would use the PM with me

You can actually make this a **two-level management system**:

```text
YOU
 │
 ├── ChatGPT = external reviewer / investment methodology advisor
 │
 ▼
DEVIN PM
 │
 ├── Coding Agent
 │
 └── QA Agent
```

You don't need to paste every coding detail here.

Instead, bring me things such as:

> "PM proposes P1 Fundamental Momentum. Review the specification."

or:

> "QA says P1 failed. Here are the reports. Decide what the real issue is."

I can then act as the **independent senior reviewer**, while Devin's PM handles the day-to-day project management.

That's a very strong setup because it gives you:

**PM → execution management**

and

**me → independent architectural/investment-methodology review.**

---

# 19. I would NOT have the PM ask me automatically

At least initially.

Keep the workflow human-controlled:

```text
Devin PM
   ↓
you
   ↓
ChatGPT review when significant
   ↓
you approve
   ↓
Devin PM
```

You remain the decision-maker.

This is particularly important because the project eventually becomes an **investment decision system**, not merely software.

---

# 20. Recommended final setup

I'd use this:

```text
                    YOU
                     │
             ┌───────┴────────┐
             │                │
        ChatGPT              Devin
   Senior reviewer             PM
   methodology          GLM 5.2 High
             │                │
             │        ┌───────┴────────┐
             │        │                │
             │     CODING             QA
             │   SWE-1.7 Medium   SWE-1.7 Medium
             │        │                │
             │        └───────┬────────┘
             │                │
             └──────── PROJECT ┘
```

### Model allocation

**GLM 5.2 High → PM/Architect**

Best use of the stronger reasoning model.

**SWE-1.7 Medium → Coding**

Keep your existing agent.

**SWE-1.7 Medium → Independent QA**

Use a fresh agent/tab with a deliberately adversarial testing prompt.

---

## One final recommendation: don't start P1 yet

You're very close to the point where the project changes character.

P0 established:

> **Can we trust the data and comparisons?**

P1 will ask:

> **Can we trust the actual investment score?**

Before letting Devin design P1, I would have the PM produce a **P1 architecture/specification**, and then have me review it.

In particular, before implementing fundamental momentum, I want the specification to settle:

* what historical snapshots are used;
* annual vs TTM treatment;
* how restatements are handled;
* how missing historical data is treated;
* how factor scores are normalized;
* look-ahead bias prevention;
* survivorship bias;
* sector/industry-relative vs global normalization;
* sample-size reliability;
* whether momentum measures *change in fundamentals* rather than simply price momentum.

That is much more consequential than another round of CSV cleanup.

If you set up the three-agent structure above, **P0.4 can be handled by Devin's PM → Coding → QA loop**, while you bring the important methodology decisions to me for independent review.
