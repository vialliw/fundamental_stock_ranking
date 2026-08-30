# Decision Log

Permanent record of decisions that affect methodology, data semantics, or
architecture. Append-only. Never delete an entry; supersede with a new entry
that references the old one.

Format:
```
## DEC-NNN
Date: YYYY-MM-DD
Decision: <one line>
Reason: <why>
Approved by: PM / Human
Status: Accepted | Superseded by DEC-NNN | Rejected
Supersedes: DEC-NNN (optional)
```

---

## DEC-001
Date: 2026-08-29
Decision: Canonicalize securities by `(cik, ticker)`; one ranking row per
ticker even when multiple share classes share a CIK.
Reason: A `cik`-only key produced a Cartesian product with the `companies`
table (e.g. CANE/CORN/SOYB/WEAT under one CIK), creating 14 duplicate output
rows.
Approved by: PM / Human
Status: Accepted
Reference: P0.1 (`b292685`)

## DEC-002
Date: 2026-08-29
Decision: Replace raw-SIC labels with an investment-oriented taxonomy
(Agriculture, Materials, Energy, Industrials, Consumer Discretionary, Consumer
Staples, Healthcare, Technology, Financials, Real Estate, Utilities,
Communication Services, Services, Public Administration). Unknown SICs stay
explicitly `Unknown`.
Reason: Raw SIC descriptions are too coarse for investment comparison; silent
fallbacks to SIC text would contaminate peer groups.
Approved by: PM / Human
Status: Accepted
Reference: P0.2 (`cdd2c62`)

## DEC-003
Date: 2026-08-29
Decision: `Unknown` peer groups are excluded from peer-relative metrics; their
peer median/percentile/rank/count are `NaN` with `level=NONE`.
Reason: Prevent fake whole-universe peer groups and silent population
substitution.
Approved by: PM / Human
Status: Accepted
Reference: P0.2 / P0.3

## DEC-004
Date: 2026-08-29
Decision: Percentile calculation remains economically direction-neutral.
Economic direction (higher-is-better vs lower-is-better) is applied only in
the scoring layer, never inside the statistical percentile.
Reason: Statistical normalization must be separated from investment
interpretation. `debt_to_equity` percentile = 90 means "higher than 90% of the
group", not "good".
Approved by: PM / Human
Status: Accepted
Reference: P0.3 (`a69df87`)

## DEC-005
Date: 2026-08-29
Decision: Every relative metric carries explicit benchmark provenance columns
`*_level` (PEER_GROUP/INDUSTRY/SECTOR/GLOBAL/NONE), `*_group`, and `*_n`.
Reason: Auditability of the comparison population; eliminates silent
fallbacks.
Approved by: PM / Human
Status: Accepted
Reference: P0.3 (`a69df87`)

## DEC-006
Date: 2026-08-30
Decision: Small-sample peer/industry percentiles remain statistically
calculated (including n=1) but are flagged via sample size, not discarded.
Reliability weighting is deferred to a dedicated design task before P2.
Reason: Discarding would lose information; the downstream screening layer can
decide "do not use peer percentile when n < minimum meaningful size". Keeps
flexibility. The distinction between *statistically calculable* and
*investment-useful* must be preserved.
Approved by: PM / Human
Status: Accepted
Reference: P0.3 review (`chatgpt.review.v0.3after.md`)

## DEC-007
Date: 2026-08-30
Decision: Adopt the three-agent governance structure (PM / Coding / QA) with
the rules in `PROJECT_CHARTER.md`. PM does not modify production code.
Reason: Prevent confirmation bias (same agent designs→codes→tests→declares
PASS) and methodological drift.
Approved by: PM / Human
Status: Accepted
Reference: `docs/chatgpt_multi_agents_advices.md`

## DEC-008
Date: 2026-08-30
Decision: P1 implementation is gated. The PM must produce a P1 architecture
specification and the human must obtain independent (ChatGPT) methodology
review before any P1 task is issued to the coding agent.
Reason: P1 changes the investment score itself; the spec must settle
historical snapshots, annual vs TTM, restatements, missing-history handling,
normalization, look-ahead/survivorship bias, and that momentum measures change
in fundamentals rather than price.
Approved by: PM / Human
Status: Accepted

## DEC-012
Date: 2026-08-30
Decision: The PM orchestrates the three-agent workflow by spawning subagents
directly. The PM is the human's sole contact point: PM spawns a coding
subagent (`subagent_general`) to implement an approved task, then spawns a
separate QA subagent to independently validate, and returns the PASS/FAIL
verdict to the human. The human does not relay between tabs.
Reason: The human wants a single contact point and the PM has the capability
to spawn subagents. Tradeoff accepted: spawned coding subagents start fresh
(no accumulated P0.1–P0.3 context), mitigated by the committed control docs
(`docs/*.md`) which capture repo architecture, data model, methodology, and
decisions in writing. The no-silent-change rule and AC-gated acceptance still
hold; QA remains independent and adversarial.
Approved by: PM / Human
Status: Accepted
