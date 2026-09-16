# Spec Write ↔ Review Cycle — Operating Guide

How the governed spec workflow runs now that a second Devin tab acts as
reviewer. The mechanics are codified in `.devin/skills/` — the skills are
the protocol; this page explains how to drive it.

## Roles

| Tab | Role | Skills |
|-----|------|--------|
| Writer tab (Devin) | Spec writer / PM — drafts specs, applies review findings, implements after approval | `/spec-draft`, `/spec-intake`, `/spec-status` |
| Reviewer tab (Devin) | External reviewer — gates specs, writes `.reviewN.md` artifacts | `/spec-review`, `/spec-status` |
| You | Orchestrator — tells each tab what to run; owns PM decisions the spec flags (e.g. provider licensing) | — |

## The cycle

```text
1. WRITER   /spec-draft P3.2              → drafts docs/tasks/P3.2_*.md, commits
2. YOU      tell reviewer the spec path
3. REVIEWER /spec-review docs/tasks/P3.2_*.md
            → reads spec + architecture + prior reviews + repo seams
            → writes docs/tasks/P3.2_*.review1.md   (HOLD / APPROVE / CLEANUPS)
4. YOU      tell writer the review path
5. WRITER   /spec-intake docs/tasks/P3.2_*.review1.md
            → applies MUST-FIX/SHOULD-FIX, bumps version, syncs state
              files, commits, reports a resolution table
6. REPEAT 3–5 until verdict is APPROVE / APPROVE WITH REQUIRED CLEANUPS
7. WRITER   implements → completion report with verbatim AC checklist
```

Either side can run `/spec-status P3.2` at any point to see: current spec
version + commit, latest review verdict, who owes what next, and whether
`PROJECT_STATUS.md` / `CHATGPT_REVIEW_CONTEXT.md` are stale.

## Naming conventions (canonical)

| Artifact | Path | Example |
|----------|------|---------|
| Task spec | `docs/tasks/P<X.Y>_<snake>.md` | `P3.1_market_data_ingestion.md` |
| Review N | `docs/tasks/<base>.review<N>.md` | `P3.1_market_data_ingestion.review5.md` |
| Completion report | `docs/Devin_YYYYMMDD_P<X>_<Y>_implementation.md` | — |

Review numbering N is per-spec and increments; never overwrite an existing
review file. (Legacy separators `_reviewN` / `.review.N` exist in history —
both are globbed.)

## Verdict semantics

| Verdict | Meaning | Next step |
|---------|---------|-----------|
| `HOLD` | MUST-FIX items exist | Writer revises → v(N+1) → another review round |
| `APPROVE WITH REQUIRED CLEANUPS` | Contract sound; listed textual fixes required | Writer applies exactly → marked APPROVED, no further round |
| `APPROVE` | Proceed | Implementation (task spec) or next derivation (milestone spec) |
| State audit | Accuracy check of context/status docs, not the spec | Writer syncs the flagged files only |

## Non-negotiable rules (both sides)

- Review files are **read-only** — the reviewer never edits the spec; the
  writer never edits reviews.
- ACs numbered sequentially (AC1..ACn — never `AC10b`); completion reports
  reproduce AC wording **verbatim**.
- Methodology changes (`methodology_version`, thresholds, factor defs,
  scoring direction) only via an explicitly gated milestone — never inside
  a task.
- State files (`PROJECT_STATUS.md`, `CHATGPT_REVIEW_CONTEXT.md`) are synced
  in the same commit as every spec revision — staleness is a reviewable
  defect.
- Commit every spec revision and every review file — the git log is the
  audit trail.

## Status

Designed + registered 2026-09-16 (commit `58d2a8a`). Skills are
discoverable in both tabs. Effectiveness is pending its first live cycle
— the next artifact (P3.1 R0 result or P3.2 spec) is the first real test;
adjust the skills if the first round exposes friction.
