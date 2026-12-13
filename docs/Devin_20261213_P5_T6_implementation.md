# P5-T6 Implementation Report — PIT Universe Membership + Score Separation (R36–R41)

Date: 2026-12-13 · Commit: `0e9bab3` · Spec: `docs/tasks/P5_sec_pit_integrity_remediation.md`

## R36–R38 — PIT universe membership

- **`universe_membership`** (universe_name, ticker, valid_from, valid_to,
  source, confidence). `UniverseMembership` (`universe/membership.py`)
  offers `members_at(date)` (grace = a member absent a record is treated
  as always-member — never silently drops names) and `members_range`,
  with an in-memory fallback when the table doesn't exist.
- `scripts/backfill_membership.py`: reconstructs `core` history from
  git — `data/universe.txt` at each commit touching it (12 → 1221 →
  1222 tickers), valid_from = commit date; current list extends open
  intervals forward. Idempotent (rewrites the full window).
- `--pit` flag on `historical`: score universe = `members_at(as_of)`
  instead of the current universe — the survivor bias fix at the heart
  of R36.

## R39–R41 — Score-type separation

- `historical_scores` gains `score_type` (`pit_strict|comparability`)
  and `reference_version`; unique index rebuilt to
  `(ticker, snapshot_date, methodology_version, score_type)` so both
  series coexist per date.
- `historical --pit` → `score_type='pit_strict'`, `reference_version='pit'`
  (per-period member cohort as the reference universe); default
  `comparability` keeps `reference_version=current_universe` per R40.
- Consumer separation (R41): `_cmd_rank`'s momentum read filters
  `score_type='comparability'` — the pit_strict series can never leak
  into production ranking inputs.
- `store_historical_scores` tolerant of missing score columns
  (engine outputs with only momentum factors still persist).

## Tests — `tests/unit/test_p5_t6_pit.py` (8, all green)

grace-absent=member; point lookup; reconstruct-from-git window; pit_strict
drops not-yet-members; comparability keeps current universe; coexistence
of both score types; reference_version labels; momentum consumer reads
only comparability.
