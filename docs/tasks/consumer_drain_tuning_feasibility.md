# InvalidationConsumer drain — tuning feasibility study

Date: 2026-11-23. Companion to `PERF_rank_phase_profile.md` (PERF-T1) and
the F1 implementation (PERF-T12, commit `80ddc38`).

## Current drain model

`InvalidationConsumer.consume()` (`consumer.py:772-787`) runs every rank:

- `consume_p31_events` (:537+): per un-acked `valuation_invalidation_events`
  row → `_target_dates` → **one `_recompute([ticker], d)` per
  (event, analysis_date)** → `_payload_update` → per-event transaction + ack.
- `consume_p32_events` (:~660-770): same shape with issuer-closure ticker
  sets and `valuation_dependency_acks`.

## Measured nightly recompute volume (valuation_invalidation_acks)

| Date | events | recomputes | distinct (t,d) | duplicates |
|---|---|---|---|---|
| 11-02 | 2 | 8 | 8 | 0 |
| 11-03 | 12 | 48 | 16 | **32** |
| 11-04 | 10 | 51 | 41 | 10 |
| 11-05 | 14 | 75 | 30 | **45** |
| 11-06 | 5 | 35 | 35 | 0 |
| 11-08 | 10 | 75 | 40 | **35** |
| 11-11 | 4 | 32 | 32 | 0 |
| 11-13 | 6 | 48 | 40 | 8 |
| 11-14 | 5 | 45 | 45 | 0 |
| 11-18 | 7 | 70 | 70 | 0 |
| 11-19 | 10 | 106 | 66 | **40** |
| 11-20 | 5 | 60 | 60 | 0 |
| 11-21 | 6 | 78 | 78 | 0 |

Typical: ~4–14 events → ~30–106 recomputes/night. Duplication is
event-driven (same ticker hit by several events overlapping the same
dates): ~25–30% of recomputes are redundant on average, up to 60% on
bursty nights (11-05: 45/75).

## Cost model

Per `_recompute(tickers, d)` (pre-F1): ~2.87 min — dominated by the
full-universe `normalized_facts` load + `to_dict` materialization
(9.5M rows, 75% of wall). Post-F1 the batch stage is bounded to the
member-ticker union (probe: 20.8K rows for a 3-ticker union → ~0.1s
SQL); remaining per-call cost is small fixed loads (issuer_classes 23
rows, bindings 0, adjudications 14, market_corporate_actions ~2.4K
bounded now) + per-ticker pandas work + registry overlay subset
(~2% of old wall).

## Feasibility of further consumer tuning — assessed

### Option C1: cross-event union batching (RECOMMENDED next, medium gain)

Group all pending p31 events first, compute the union of
(ticker → target dates), then `_recompute(union_tickers_for_d, d)` once
per distinct (ticker-set, date) instead of per (event, date).

- Gain: removes the ~25–30% duplicate recomputes entirely, plus the
  per-call fixed loads once per (set,date) rather than once per event.
  Post-F1 expected drain: tens of small recomputes → ~minutes.
- Semantics: `_recompute` is a pure function of (tickers, date, DB
  state); recomputing a superset ticker set and writing its rows is
  idempotent (`_payload_update` UPDATEs by (ticker,date,version)).
- Correctness hazards: per-event txn atomicity — batching merges
  several events' work into one transaction; a mid-batch failure rolls
  back all events in that batch (safe: idempotent retry, but coarser
  granularity). Ack scopes stay per-event (record each event's own
  dates, not the union's). `_target_dates` per event must still be
  computed for the ack payload even when the recompute is shared.
- Estimated complexity: ~80–120 LoC in consumer.py + tests.
  Worth doing only if post-F1 drain still shows >5–10 min.

### Option C2: incremental/column-scoped recompute (NOT recommended)

Recompute only the valuation fields the changed dependency affects.
The valuation engine computes all fields from shared fact loads —
partial field updates risk inconsistency and violate the "same registry
consumption path as a fresh valuation" contract (consumer.py:502-503).
High risk, low remaining need post-F1.

### Option C3: parallel recomputes (NOT recommended)

Recompute is pandas/CPU-bound inside one process; the DB is
single-writer and `_payload_update` serializes anyway. Multiprocessing
on Windows adds spawn cost + DB contention for no safe gain.

### Option C4: smarter date pruning (ALREADY GOOD, minor)

`_target_dates` already restricts to persisted rows whose
`price_asof_date` intersects the event window. Could additionally skip
dates where the recomputed row would be byte-identical (diff against
stored payload before UPDATE). Cheap to add inside `_payload_update`
(skip no-op UPDATEs) — saves DB writes, not compute. Low priority.

### Option C5: drain scheduling (policy-level)

Drain currently runs inside every `rank`/`daily` call (cli.py:155-160).
Could be split into its own scheduled window — doesn't reduce work,
just moves it. Note the 11-18 outlier (~11.5h) came from a large
pending backlog; after F1 the same backlog drains in minutes.

## Recommendation

1. **F1 (PERF-T12) is the dominant fix** — ship it, then measure one
   real nightly drain. Expected: ~30–106 small recomputes → minutes.
2. If a nightly drain still exceeds ~10 min, implement **C1**
   (union batching) as its own governed task — it composes cleanly
   with F1 (the union mechanism already exists in engine.py).
3. Skip C2/C3; C4 optional micro-win inside `_payload_update`.
