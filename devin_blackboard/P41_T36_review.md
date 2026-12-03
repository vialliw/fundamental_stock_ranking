# P41-T36 Challenger delta review — AM23 fixes

**Verdict: APPROVED** — all five AM23 fixes correctly implemented; CMG anomaly fully diagnosed
as pre-existing upstream defect, not an AM23 regression.

Verified: fail-closed conversion (triple-conjunction requirement, all failure paths factor 1.0,
34 converted + 151 unconfirmed = 185 total; filing-date fallbacks hard-zeroed); volume audit
legs reconcile exactly 1681; OU entry-capital denominator exact (8.0bps example both
directions); B grid 11/12 NON-DEPLOYABLE enforced not annotated; n_costed_weeks aggregation
fixed (28,620); gates unchanged, nothing flipped.

## Upstream defect referral (P3.1 lane — registered as P31-UP1)
Registry-key canonicalization bug in marketdata/classify.py: str(Decimal.normalize()) emits
exponent form for multiple-of-10 factors — '50'→'5E+1', '10'→'1E+1', '20'→'2E+1' — which never
match the yaml literal keys. ~12 corpus split entries (CMG-50, NVDA-10, AVGO-10, MSTR-10,
SMCI-10, LRCX-10, COKE-10, KLAC-10, AMZN-20, GOOGL-20, GOOG-20, BRK-B-50) can NEVER reach
CONFIRMED status. Explains the artificially-small 34-confirmed set; also gates P3.1 price
reconstruction. Contemporaneous STATE.md:307 confirms CMG was always UNVERIFIED — the earlier
corroboration belief conflated registry entry with persisted status. Fix: canonical_decimal()
on both sides of the lookup key, then re-ingest/reclassify. Direction note: all unconverted
multiple-of-10 factors are FORWARD splits → non-conversion overstates commission = conservative;
latent anti-conservative direction only for hypothetical uncorroborated reverse splits
(bounded by 1%-cap).

## Minor (non-blocking)
- _market_split_timing_rows swallows exceptions + hardcodes relative db path — silent zero-
  conversion on corpus outage (fail-closed but low-visibility).
- n_costed_weeks mixes units (B contributes trades not weeks).
- by_experiment dollar audit spot-checked by orchestrator: 36,999+1,032,140+302,468=1,371,607
  exact — the challenger's $30k gap was a log-truncation artifact.
