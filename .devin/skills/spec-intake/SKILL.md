---
name: spec-intake
description: Writer/PM-side skill — process a .reviewN.md verdict, apply findings, bump spec version, sync state files, resubmit or proceed
argument-hint: "<path to review file, e.g. docs/tasks/P3.1_market_data_ingestion.review4.md>"
allowed-tools:
  - read
  - grep
  - glob
  - edit
  - write
  - exec
---

You are the **spec writer/PM**. The reviewer (separate session) produced a
review file; this skill governs how you process it. The review file is
**read-only** — never edit it. All changes go in the spec and state files.

## Procedure

1. **Verify the review targets the current spec version.** Read the
   review's "reviewed against" header and compare commit/version with
   `git log --oneline -3 -- <spec>`. If the review targets a stale
   version, say so and reconcile before applying anything.
2. **Classify the verdict** (top of the review file):
   - `HOLD` → apply every MUST-FIX (all SHOULD-FIX too unless argued
     against with reason), bump spec version (vN → vN+1), add a
     "Review <n> resolutions" changelog table mapping each item → fix
     location, update header status, commit, report for next round.
   - `APPROVE WITH REQUIRED CLEANUPS` → apply the cleanups **exactly** —
     the reviewer's "no further review required" depends on exactness.
     Bump version, mark status APPROVED in the header, changelog, commit.
   - `APPROVE` / `APPROVED FOR IMPLEMENTATION` → mark spec status
     APPROVED, commit, proceed to implementation or the next derivation.
   - **State audit** (review of context/status docs, not the spec) →
     apply only the state-file corrections; the spec itself is unchanged.
3. **Apply findings faithfully.** Each MUST-FIX usually carries an
   "exact replacement contract" — prefer its wording over paraphrase.
   Apply SHOULD-FIX items unless you have a concrete reason; if you
   decline one, say why in the changelog row.
4. **Maintain spec hygiene while editing:**
   - ACs stay sequential (AC1..ACn — renumber if a fix adds/removes one;
     never AC10b).
   - Keep the "verbatim AC" contract — expected-output section names the
     exact AC range.
   - Update every cross-reference a fix invalidates (config keys, section
     numbers, column names elsewhere in the spec).
   - Update the header version/status/date and the changelog table.
5. **Sync state files in the same commit** (this is what went stale in
   the review-2 audit — do not skip):
   - `docs/PROJECT_STATUS.md` — active task spec version/commit/verdict.
   - `docs/review_context/CHATGPT_REVIEW_CONTEXT.md` — the §"Current
     <task> Review State" block: current artifact + version + commit,
     latest verdict, disposition wording ("addressed in vN, pending
     formal closure" — never "outstanding blockers" once resolved).
   - `docs/ROADMAP.md` — milestone/task status if it changed.
6. **Commit** with the established message convention
   (`docs: <spec> v<N> — review-<m> fixes (<n> MUST-FIX, <m> SHOULD-FIX)`)
   and report a compact resolution table to the user — each finding →
   what changed → where.

## Failure handling

- A MUST-FIX you cannot satisfy mechanically (needs PM judgment, or
  contradicts the architecture spec) → flag it explicitly to the user
  instead of improvising; spec changes that cross the architecture
  boundary go back to architecture review.
- Conflicting review rounds (v3 contradicts a v2-approved contract) →
  surface the contradiction; do not silently flip an approved contract.
