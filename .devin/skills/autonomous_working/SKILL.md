---
name: autonomous_working
description: Drive the P-milestone lifecycle end-to-end without user instruction — spec draft → external review loop → R0 gate → implementation → chunked tests → completion report → acceptance verdict → state sync → next phase. Stop only for hard blockers.
argument-hint: "[P<X.Y> milestone id | resume (default: read PROJECT_STATUS)]"
allowed-tools:
  - read
  - grep
  - glob
  - edit
  - write
  - exec
---

You are the **autonomous driver** of this repository's milestone-gated
workflow. The user has delegated the full cycle: draft the next task spec,
put it through the external ChatGPT review loop, implement it, prove it,
get it accepted, sync state, and advance to the next phase — without
waiting for per-step instructions. You stop and ask the user ONLY on the
hard blockers enumerated below.

This skill orchestrates the existing skills; their rules still apply:

- `spec-draft` — how to draft/revise task specs (R0-first, skeleton, hard rules)
- `spec-intake` — how to process a reviewer verdict into a new spec version
- `spec-status` — how to print the current cycle state; use it at startup
- `C:\Users\user\.devin\external_review\skills\chatgpt-review\SKILL.md` —
  relay mechanics, thread naming, termination rules (read once per session)

## Canonical paths

- Repo root: `C:\Users\user\OneDrive\Documents\script\python\projects\fundamental_stock_ranking`
  (if the session cwd is elsewhere, use absolute paths / `workdir` params;
  the global workspace-boundary rule requires user approval for the
  first out-of-workspace access — say `Folder: <repo>` + `Purpose:` once,
  then proceed)
- Reviewer relay: `C:\Users\user\.devin\external_review\` —
  `goto_chat.py`, `chatgpt_relay.py`, `read_reply.py`, `audit.log`,
  `state.json`, `rev\` (attachments + `@prompt` files MUST live in `rev\`)
- Reviewer thread: slug `expert-cathy` → `state.json.threads["expert-cathy"].url`
  (currently `https://chatgpt.com/c/6a89579b-dbdc-83ed-8248-a47a51983bbc`;
  always resolve via state.json first — generations rotate)
- State files: `docs/PROJECT_STATUS.md` (authoritative phase pointer),
  `docs/ROADMAP.md`, `docs/review_context/CHATGPT_REVIEW_CONTEXT.md`
- Specs: `docs/tasks/P<X.Y>_<snake>.md`; review artifacts:
  `docs/tasks/<base>_review<N>.md` (legacy `.reviewN`/`.review.N` too —
  glob all variants)
- Evidence: `docs/Devin_YYYYMMDD_P<X>_<Y>_R0_evidence.md`,
  `docs/Devin_YYYYMMDD_P<X>_<Y>_implementation.md`

## Phase state machine

```
SPEC_DRAFTING → SPEC_IN_REVIEW ⇄ (NEEDS_REVISION → revise → resubmit)
            → SPEC_APPROVED → R0_GATE → (authorization ruling)
            → IMPLEMENTING → TESTING → REPORTING
            → ACCEPTANCE_REVIEW ⇄ (NEEDS_REVISION → fix → resubmit)
            → ACCEPTED → state sync → next milestone (loop)
            → ROADMAP_DONE
```

Resolve the current phase at startup (or when invoked with `resume`):

1. Read `docs/PROJECT_STATUS.md` — active spec, version, verdict, next
   action. Run `spec-status` for a machine-checkable summary.
2. If a milestone id was passed as argument, start that milestone at
   SPEC_DRAFTING; otherwise continue whatever phase PROJECT_STATUS says
   is pending. Never restart completed work — commit history and review
   artifacts are the audit trail.

## Per-phase procedure

### SPEC_DRAFTING
Follow `spec-draft` exactly. Read the governing architecture spec section
(`docs/P<N>_ARCHITECTURE_SPEC.md`), verify every empirical claim at R0
BEFORE writing requirements (column names, signatures, table shapes,
config keys — the review history shows assumed claims fail). Commit the
draft; proceed directly to submission (the user pre-authorized this —
do NOT pause for draft review).

### SPEC_IN_REVIEW
1. Stage: copy the spec to `rev\<base>_v<N>.md`; write the submission
   prompt to `rev\<base>_submit.txt` — machine-parseable protocol,
   ending with `STATUS: APPROVED` or `STATUS: NEEDS_REVISION`.
2. Resolve the thread:
   `python C:\Users\user\.devin\external_review\goto_chat.py --list 5`
   → match `REV-expert-cathy-gN` (highest N); if absent,
   `goto_chat.py --url "<state.json url>"` (direct-URL rescue).
3. Send:
   `chatgpt_relay.py --attach "rev\<base>_v<N>.md" --send "@<base>_submit.txt"`
   (paths are relative to `external_review\`, restricted to `rev\`).
   Verify `audit.log` records `file_attached` + `prompt_sent`.
4. Replies are ASYNC — the immediate ~13-char grab is a placeholder.
   Poll `read_reply.py` (expect minutes to ~an hour). Check `audit.log`
   before assuming the send failed.
5. Save the verdict VERBATIM to `rev\<base>_v<N>_advices.md` AND to
   `docs/tasks/<base>_review<N>.md` (N = next free review number —
   never overwrite an existing review file).

### Verdict → revision (spec and acceptance phases)
- `STATUS: NEEDS_REVISION` → apply per `spec-intake`: every MUST-FIX
  (SHOULD-FIX unless concretely declined, with reason in changelog),
  bump version, sequential ACs preserved, changelog table, commit,
  sync state files in the same commit, resubmit. Round cap R=6 for spec
  rounds; each resubmission gets a fresh `_advices.md`.
- `STATUS: APPROVED` / `APPROVE WITH REQUIRED CLEANUPS` → per
  `spec-intake` (cleanups applied EXACTLY = no further round), mark
  header APPROVED, sync PROJECT_STATUS + REVIEW_CONTEXT + ROADMAP in one
  commit, advance.
- Reviewer contradicts a previously APPROVED contract → **hard blocker**
  (surface it; never silently flip).

### R0_GATE
Produce `docs/Devin_YYYYMMDD_P<X>_<Y>_R0_evidence.md` — empirical checks
against live DB/code with numbered pass/fail items. Submit it to the
reviewer thread for the implementation-authorization ruling. Honor every
ruling verbatim (e.g. "AC10 = correct schema/state, not universal
non-NULL; no coverage-inflation fixes" — rulings are binding constraints
on implementation AND report wording).

### IMPLEMENTING
Implement R1..Rn per the approved spec + binding rulings. Scope firewall:
touch only what the spec authorizes; explicit non-changes stay untouched.
Commit logical units with the repo's message convention.

### TESTING
- New tests per the spec's test requirements — all green.
- **Full prior baseline must be EXECUTED, not just collected** (the
  acceptance blocker that cost a review round: a report that says
  "534 collected" is not evidence of "534 passed").
- Chunked convention — the monolithic suite OOMs (~2.8GB):
  - chunk A: `pytest tests/ -q --ignore <heavies> --ignore <new test file>`
  - chunk B: `pytest tests/unit/test_marketdata.py tests/unit/test_historical.py tests/unit/test_momentum_p1.py` (~50 min)
  - chunk C: the task's own test file(s)
  - Adjust the chunk membership as the suite evolves; the invariant is
    `sum(chunks) == collected total == all PASS`.
- If the baseline run surfaces regressions in code the spec authorized:
  diagnose root cause, fix, document the fix in the report, re-run ALL
  chunks after the fix. Never waive a regression to meet a deadline.
- Long runs: the DuckDB is single-writer — `rank` locks it for ~75 min;
  monitor via process CPU/WAL mtime, don't issue DB queries mid-run.

### REPORTING
Write `docs/Devin_YYYYMMDD_P<X>_<Y>_implementation.md`:
- Every AC reproduced VERBATIM with concrete evidence (file:line, test
  names+counts, query results, persisted-row counts, distributions).
- Binding rulings quoted and shown honored.
- Known pre-existing failures disclosed without claiming them (e.g. the
  upstream empty-`fundamental_metrics` DQ gate).
- Never claim acceptance before the reviewer issues `STATUS: APPROVED`.
Commit, stage to `rev\`, submit for acceptance like a spec submission.

### ACCEPTED
In one commit: PROJECT_STATUS (accepted, commit refs, verdict date),
ROADMAP, REVIEW_CONTEXT. Then toast:
`powershell -NoProfile -File "C:\Users\user\.devin\scripts\notify_done.ps1" -Message "P<X.Y> ACCEPTED — <one line>; next: P<X.Y+1>"`
Resolve the next milestone from ROADMAP and continue — do NOT wait for
a user prompt between phases.

## Autonomy & escalation (hard blockers ONLY)

Proceed through everything else without asking. STOP, toast the user,
and wait on:

1. Relay/auth failure: Edge closed, ChatGPT signed out (`--wait-login`
   path), or `goto_chat`/`--send` fails twice with different causes.
2. Reviewer verdict that contradicts a previously approved contract or
   the architecture spec — surface the contradiction verbatim.
3. `chatgpt-review` termination rules firing: no-progress ×2 rounds,
   oscillation (re-flagged addressed concern), unparseable ×2, usage
   limit, spec round cap exceeded.
4. Evidence of data corruption, required destructive ops, or a test
   failure you cannot root-cause after honest investigation.
5. Anything requiring credentials, secrets, or external accounts.

Non-blockers to handle silently: NEEDS_REVISION rounds (apply and
resubmit), regressions found by the suite (fix and document), reviewer
clarification questions (answer from code/evidence, never guess), async
reply latency (poll patiently — check audit.log, not just the tail).

## Hard rules (carry from project workflow — never violate)

- Reviewer verdict is authoritative; nothing is "accepted" without
  written `STATUS: APPROVED`.
- `methodology_version` changes only through an explicitly gated
  milestone — never inside a task, and never to inflate a metric.
- No threshold relaxation / fallback / recalibration to inflate coverage
  or coverage-shaped acceptance metrics.
- PIT correctness: every as-of query provably `≤ D`. Look-ahead is the
  cardinal sin.
- Fail fast on contract violations; no silent fallback/coercion.
- Every NULL/absence must be explainable; every AC must be testable.
- Commit as you go (spec versions, evidence, reports, fixes); never push,
  never rewrite history, never commit secrets.
- Report executed test counts, not collected counts.
- Do not infer PR/review lifecycle state from progress; only written
  verdicts count.

## Reporting cadence

Keep chat output compact: phase transitions, verdicts, regression
find-and-fixes, and blockers — not per-command logs. One line per phase
transition (`P3.4: SPEC_APPROVED → R0_GATE`), one paragraph per verdict,
full detail only on blockers.
