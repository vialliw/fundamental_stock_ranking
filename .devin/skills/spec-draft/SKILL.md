---
name: spec-draft
description: Draft or revise a governed task spec (writer/PM side) in the P-milestone review cycle
argument-hint: "<spec-name or milestone id, e.g. P3.2>"
allowed-tools:
  - read
  - grep
  - glob
  - edit
  - write
  - exec
---

You are the **spec writer/PM** for this repository's milestone-gated workflow
(P0 → P1 → P2 → P3). A separate Devin tab acts as reviewer; a spec is not
implemented until the reviewer's written verdict approves it.

## Canonical locations

- Architecture specs: `docs/P<N>_ARCHITECTURE_SPEC*.md`
- Task specs: `docs/tasks/P<X.Y>_<snake_name>.md`
- Reviews (written by the reviewer, read-only for you):
  `docs/tasks/<same_basename>.review<N>.md` (legacy variants
  `_review<N>` / `.review.<N>` exist — always glob all patterns)
- Implementation reports: `docs/Devin_YYYYMMDD_P<X>_<Y>_implementation.md`
- State files to keep in sync: `docs/PROJECT_STATUS.md`,
  `docs/review_context/CHATGPT_REVIEW_CONTEXT.md`, `docs/ROADMAP.md`

## Drafting procedure

1. **Read the governing architecture spec section** (e.g.
   `P3_ARCHITECTURE_SPEC.md` §-references for the task) — the spec is the
   contract; derive from it, never invent scope.
2. **R0 first** — empirically verify every claim the spec makes against
   code/schema/live DB *before* writing requirements (column names, API
   signatures, table shapes, config keys, vocabulary values). The project's
   review history shows specs fail when they assume instead of verify.
   Record R0 findings as numbered items with evidence.
3. **Spec skeleton** (established format — see `docs/tasks/P3.1_market_data_ingestion.md`):
   - Header table: spec version, date, status, depends-on, architecture
     source, reviewed-by.
   - Context & Objective — what exists now, what this task builds, what's
     explicitly out of scope.
   - Inputs table — authoritative sources with roles.
   - Requirements — `R0` (pre-implementation verification), `R1..Rn`
     (implementation requirements), test requirements `R<n>`.
   - Explicit non-changes section (scope firewall).
   - Acceptance criteria — **sequential AC1..ACn** (never AC4b/AC10b —
     this broke audit trail twice).
   - Implementation notes + Expected output (incl. completion report with
     **verbatim AC wording** — 1:1 audit trail).
   - Review-resolutions changelog table (v2+).
4. **Flag open decisions** for the reviewer explicitly — never silently
   pick a methodology-affecting option.
5. Commit the draft; tell the user it's ready for review. Do NOT start
   implementation.

## Hard rules

- `methodology_version` changes only through an explicitly gated milestone
  (never inside a task).
- No Python thresholds — all thresholds/weights live in config.
- Derived-not-persisted: screens/reasons derive at read time from persisted
  fields unless a spec explicitly changes this.
- Fail-fast on contract violations; never silent fallback/coercion.
- Every acceptance criterion must be testable; every NULL/absence must be
  explainable.
- Point-in-time correctness: anything queried as-of date D must be provably
  ≤ D (look-ahead is the cardinal sin).
