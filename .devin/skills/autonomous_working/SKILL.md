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
- Watchdog: `.devin/skills/autonomous_working/autonomous_watchdog.ps1`
  (arm/heartbeat/busy/defer/check/disarm); runtime state
  `.devin/autonomous_run.json` (gitignored), log
  `.devin/autonomous_watchdog.log`, task `DevinAutoResume-<repo leaf>`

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
3. Arm the auto-resume watchdog (see below) — do this BEFORE any long or
   blocking work so a mid-phase token-limit stall self-recovers:
   `powershell -NoProfile -File ".devin/skills/autonomous_working/autonomous_watchdog.ps1" -Action arm`
   then verify `schtasks /Query /TN DevinAutoResume-fundamental_stock_ranking`.
   If this session was itself started by a watchdog kick, arm is idempotent
   (same session id, counters preserved) — still run it.

## Token-limit resilience (scheduled auto-resume)

Phases outlive any single token/quota window, and a hard cut leaves no
chance to react — so the retry is PRE-ARMED, not scheduled on failure.
The watchdog task fires `-Action check` every 30 min; it reads
`sessions.last_activity_at` (read-only ms epoch — the real liveness
signal) plus the state file, and kicks `devin -r <sid> -p "<resume>"`
when the session is stalled outside a busy/defer window. The kick lands
as a fresh turn in THIS session and resumes from PROJECT_STATUS.
Kicks that produce no activity count as failed; after 8 consecutive
failures the watchdog marks `blocked`, toasts, deletes its task — that
IS a hard blocker.

Driver obligations — all via `autonomous_watchdog.ps1`:

- `heartbeat` — at every phase transition and roughly every 15 min of
  continuous work.
- `busy -Minutes <n>` — BEFORE any command expected to run >30 min
  (pytest chunk B ~50 min → 75; `rank` ~75 min → 100). Stale activity
  during a legit long run is the main false-positive kick source.
- `defer -RetryAfterMinutes <n> -Reason "<s>"` — when you OBSERVE limit
  symptoms mid-turn: tool/API errors mentioning rate limit, 429, quota,
  credits; or the reviewer relay replies "usage limit". Then toast and
  stop cleanly — the watchdog kicks the resume after N (default 120).
- `disarm` — at terminal states only: ROADMAP_DONE, hard blocker, or
  explicit user stop. Check also self-deletes the task on terminal
  status. To halt everything by hand:
  `powershell -NoProfile -File <script> -Action disarm`
  (or `schtasks /Delete /TN DevinAutoResume-fundamental_stock_ranking /F`).

If `schtasks` is unavailable or arm fails: write `retry_after` into
`.devin/autonomous_run.json` manually, toast the user with the resume
command (`devin -r <sid>`), and continue — a missing watchdog never
blocks forward progress within the current token window.
Reviewer usage-limit specifically: defer +120 min and retry; after 2
defer-rounds on the same submission, escalate as a hard blocker.

## Relay concurrency (multi-agent)

The relay is shared machine-wide: every `chatgpt_relay.py` / `goto_chat.py`
invocation is serialized by the named mutex `Local\devin_chatgpt_relay`
(360 s wait; exit 4 = busy). Rules:

- **Every `--send` carries `--thread <slug|/c/ URL>`** (here:
  `--thread expert-cathy`) — it re-navigates to your thread inside the
  same locked invocation, so another agent's `goto_chat` between your
  navigation and your send can't strand the prompt in the wrong thread.
- Exit 4 = mutex contention, not failure — wait and retry; a crashed
  holder frees the mutex automatically. Never escalate as a hard blocker
  on its own.
- `auto_rename` is skipped for explicit `--thread` sends and for threads
  claimed by another slug — a missing rename is expected, not an error.
- `read_reply.py` also holds the mutex for its whole run — always pass
  `--thread <slug>` plus a short timeout, and loop between calls; one
  long poll starves other agents into exit-4, and a threadless poll can
  read another workspace's reply.
- While `--wait-login` is active run NO other relay/goto_chat commands —
  a concurrent strict-mode guard can abort OAuth redirects mid-login.
- Never spawn a second relay browser/profile for "parallel" reviews —
  one signed-in profile serializes all agents through the mutex.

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
3. Send — ALWAYS with `--thread` (see Relay concurrency above) so
   navigation and send happen inside the same locked invocation:
   `chatgpt_relay.py --thread expert-cathy --attach "rev\<base>_v<N>.md" --send "@<base>_submit.txt"`
   (paths are relative to `external_review\`, restricted to `rev\`).
   Verify `audit.log` records `file_attached` + `prompt_sent`.
4. Replies are ASYNC — the immediate ~13-char grab is a placeholder.
   Poll with
   `python C:\Users\user\.devin\external_review\read_reply.py 8 120 --thread expert-cathy`
   — thread-targeted and bounded: read_reply holds the mutex for its
   WHOLE run, so keep each call short (≤120 s) and repeat between other
   work rather than one long hold (expect minutes to ~an hour total).
   Without `--thread` it reads whichever chat tab is current — another
   agent's thread. Check `audit.log` before assuming the send failed.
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
reviewer thread (`--thread expert-cathy`, per Relay concurrency) for the
implementation-authorization ruling. Honor every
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
- Watchdog busy windows: `-Action busy -Minutes 75` before chunk B,
  `-Action busy -Minutes 100` before `rank` — otherwise the 30-min stall
  check sees a live-but-quiet session and kicks a duplicate resume.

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
a user prompt between phases. On ROADMAP_DONE (or any hard blocker):
`autonomous_watchdog.ps1 -Action disarm` — a stopped loop must not be
auto-resumed.

## Autonomy & escalation (hard blockers ONLY)

Proceed through everything else without asking. STOP, toast the user,
and wait on:

1. Relay/auth failure: Edge closed, ChatGPT signed out (`--wait-login`
   path), or `goto_chat`/`--send` fails twice with different causes
   (exit 4 = mutex busy is contention, not failure — wait and retry).
2. Reviewer verdict that contradicts a previously approved contract or
   the architecture spec — surface the contradiction verbatim.
3. `chatgpt-review` termination rules firing: no-progress ×2 rounds,
   oscillation (re-flagged addressed concern), unparseable ×2, spec
   round cap exceeded, or usage limit persisting past 2 defer-rounds
   (see Token-limit resilience — first defer +120 min and retry).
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
