---
name: spec-status
description: Print the current spec/review cycle state for a spec — latest version, latest review verdict, pending items, state-file freshness
argument-hint: "<spec basename or task id, e.g. P3.1_market_data_ingestion or P3.1>"
allowed-tools:
  - read
  - grep
  - glob
  - exec
---

Report the current review-cycle state for one spec (or, with no argument,
every active task spec). Both writer and reviewer tabs can use this to
confirm what the other side sees — run it before writing a review or
applying one.

## Procedure

1. Resolve the spec file: `docs/tasks/<arg>.md` or glob
   `docs/tasks/<arg>*.md` (exclude `*review*` matches).
2. From the spec header: **spec version, status, date**; from git:
   `git log --oneline -1 -- <file>` for its last commit.
3. Find reviews: glob `<base>.review*.md` + `<base>_review*.md` in
   `docs/tasks/` (and `docs/` for architecture specs). Report the
   **highest-N** review file, its verdict line, and whether it postdates
   the spec's last commit (`git log` both paths).
4. Determine pending state:
   - latest review HOLD → writer owes a v(N+1) revision
   - APPROVE WITH REQUIRED CLEANUPS → writer owes exact cleanups; check
     the spec header status says APPROVED
   - APPROVE → implementation/derivation may proceed
   - spec committed but no review → reviewer owes a review
   - review exists but spec unchanged since → review not yet applied
5. **State-file freshness** — the exact drift the review-2 audit caught:
   - `docs/PROJECT_STATUS.md`: does "Active task spec" name this spec's
     current version/commit/verdict?
   - `docs/review_context/CHATGPT_REVIEW_CONTEXT.md`: does its "Current
     <task> Review State" block match?
   Flag any mismatch explicitly as STALE.
6. Check `git status --short` for uncommitted edits to any of these files
   (an edited-but-uncommitted spec is a version-ambiguity hazard).

## Output format

```text
Spec:        docs/tasks/<file>.md — v<N> (<status>) @ <commit>
Latest review: <file>.review<N>.md — <VERDICT> @ <commit>
Pending:     <who owes what next>
State files: PROJECT_STATUS.md [fresh|STALE]  REVIEW_CONTEXT [fresh|STALE]
Working tree: [clean|dirty: <files>]
```
