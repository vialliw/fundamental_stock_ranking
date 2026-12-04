# P31-UP2 Challenger delta review — P31-UP1 registry canonicalization fix

**Verdict: APPROVED** — all 7 ACs verified at code/yaml level; DB counts independently
verified by orchestrator post-review (58 CONFIRMED, all 10 expected rows, BRK-B UNVERIFIED
at provider ex_date 2010-01-21).

Key verifications: canonical_decimal symmetric both key sides (strictly additive matching —
mult-10 exponent forms fixed, all other forms identical → zero regression risk, +10 only);
event_identity_key normalize() internally consistent (same transform producer+consumer,
in-memory only, never persisted — no orphaned keys possible); all 10 yaml entries confirmed
present; BRK-B yaml ex_date is FACTUALLY WRONG (CME advisory/SEC cert/Berkshire release all
say 2010-01-21; yaml says 2010-01-22 — provider correct); UNVERIFIED is correct fail-closed;
new tests would catch the original bug form; re-ingest path legitimate (single-correspondent
UPDATED + dependency-closure invalidation + price revalidation).

## Follow-ups
- A1 → registered P31-UP3: fix event_evidence.yaml BRK-B ex_date 2010-01-22→2010-01-21 +
  evidence_ref wording; update test_marketdata.py:386 wrong-date case; re-ingest BRK-B.
- A2-A5 advisories (non-blocking): untested int/float yaml branch (defensive-only),
  style-consistency for event_identity_key, fail-loud on .inf/.nan yaml (acceptable),
  GOOG dormant-but-correct.
