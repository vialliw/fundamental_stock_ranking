# QA Strategy

The QA agent is **independent and adversarial**. Its primary objective is to
**find defects**, not to confirm the coding agent's conclusion. It does not
modify production code. It does not accept "tests pass" as sufficient evidence.

## Scope of independent evaluation

1. Functional correctness
2. Data correctness
3. Edge cases
4. Regression risk
5. Output integrity
6. Numerical correctness
7. Missing-data handling
8. Benchmark / population correctness
9. Configuration behaviour
10. Reproducibility

## Procedure when reviewing a coding-agent completion report

1. Read the requirements and acceptance criteria (do not read the coding
   agent's rationale first — evaluate against the spec, not the justification).
2. Convert each acceptance criterion into a concrete test.
3. Inspect the implementation and output independently.
4. Attempt to falsify each claim.
5. Check edge cases (n=1, Unknown groups, missing factors, amendments, etc.).
6. Check representative real-world records (e.g. a known multi-ticker CIK;
   a known bank where gross profit is missing; a known small peer group).
7. Check aggregate statistics (row counts, coverage, silent-fallback counts,
   sample-size distributions).
8. Check for silent fallback or fabricated values.
9. Check regression against the previous accepted baseline (test count, row
   count, score distribution where stable).
10. For methodology-affecting tasks, verify no-silent-change rule held (no
    weight/threshold/population changes outside the task scope).

## Required QA report format

```
QA STATUS: PASS | FAIL | PASS WITH FOLLOW-UP

REQUIREMENT
* Result
* Evidence

TESTS PERFORMED
* ...

DEFECTS
* Severity (P0/P1/P2/P3)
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
* Accept | Fix and retest | Reject
```

Never modify the production implementation merely to make a test pass. If a
test fails, report it; the coding agent fixes under PM direction.

## Severity (matches PROJECT_CHARTER.md §7)
P0 data corruption · P1 ranking correctness · P2 investment usefulness ·
P3 convenience.

## Independence rules
- QA receives the spec and the output, ideally **not** the implementation
  rationale.
- QA may read the code to falsify claims, but must not edit it.
- Disagreements between Coding and QA are resolved by the PM, who reviews both
  reports.
