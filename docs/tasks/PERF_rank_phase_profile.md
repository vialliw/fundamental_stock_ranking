# PERF-T1 — Rank/valuation phase profile (2026-11-06 rerun, ~3.9 h)

**Investigate-only.** No production code changed. All measurements on a
byte-copy of `data/fundamentals.duckdb` at
`%TEMP%\perf_rank\work.duckdb` (prod opened `read_only` for state probes
only). Harness: `scripts/profile_rank_phase.py` (cProfile + per-phase
timers + DuckDB query counter; output under
`%TEMP%\perf_rank\profile_out\`).

## TL;DR — the hypothesis is refuted

The ~3.9 h is **not** a per-issuer registry N+1. It is the **P3.1
invalidation drain inside `_valuation_merge`**: `InvalidationConsumer.
consume()` → `consume_p31_events()` ran **10 pending events × 7–8
analysis_dates = 75 recomputes**, each calling
`compute_valuation_with_registry` — which **loads and materializes the
full 1133-ticker fact universe even when asked for one ticker**
(`_recompute([ticker], d)`, consumer.py:563). Unit cost ≈ 2.9 min →
75 × 2.9 min ≈ **3.6 h**, matching the observed window.

The P3.9 registry overlay is cheap: **~29 s / 1,546 queries** end-to-end
vs **~1405 s / 26 queries** for the base engine call on the same data —
**~2 %** of the valuation call.

## Timeline evidence (data/output/daily_2026-11-06_rerun.log + ack tables)

| Window | Wall | What |
|---|---|---|
| 13:05:26 → 13:12:58 | 7.5 min | ranking compute (ends at `add_momentum` warning, log:48) |
| ~13:13 → 16:48:11 | ~3.58 h | `consume_p31_events` — 10 events, 75 recomputes |
| 16:48 → 16:59:05 | ~11 min | main `compute_valuation_with_registry` + relatives + store + export |

Per-event ack gaps from `valuation_invalidation_acks` (prod, read_only):

```
13:40:05 ARWR 8 dates   14:02:53 GIS 8   14:32:20 HLT 8   14:53:34 MDGL 8   15:14:53 WMB 8
15:33:48 ARWR 7 dates   15:52:23 GIS 7   16:10:57 HLT 7   16:29:30 MDGL 7   16:48:11 WMB 7
→ 10 events, 75 (event,date) recomputes, mean ≈ 2.86 min/recompute
```

(`ranking_results` holds 11 distinct analysis_dates × 1125 rows; each
event's `_target_dates` (consumer.py:523-535) returns ~7-8 dates because
`affected_price_date_*` windows cover the recent history.)

## Measured numbers (temp copy, XNYS/yfinance, date 2026-11-06)

### A. Single `_recompute([ARWR], 2026-11-06)` — the drain unit
- **658.3 s under cProfile** (~2.5-3.4 min unprofiled — consistent with
  the 2.86 min prod mean); **13 queries / 2.5 s SQL → ~99.6 % Python**.
- Dominant cost: `DataFrame.to_dict("records")` — **10,800 calls,
  488.9 s cumtime (74 %)**, driven by the per-(ticker, metric) dict
  materialization at **engine.py:646-650** (`for t, grp in
  facts.groupby("ticker"): by_ticker_metric[t] = {m: g.to_dict(...)
  ...}`) — executed over **every ticker in the fact frame**, not just the
  requested one.
- Also material: `facts["filed"/"instant_date"/"end_date"].map(_d)` at
  **engine.py:643-645** — `engine._d` called **14.45 M times** (38.4 s
  cumtime) and `_isna` 14.45 M times (22.3 s) over the full fact frame;
  taxonomy `.map` lambda at engine.py:547 (4.8 M calls).

### B. Engine alone — `compute_valuation` full 1133-ticker universe
- **1,404.6 s wall (23.4 min) unprofiled; 26 queries / 7.7 s SQL
  → ~99.5 % Python/pandas.**

### B2. Full call — `compute_valuation_with_registry` (engine + overlay), all 1133 tickers
- **1,814.0 s wall under cProfile (~30 min); 1,572 queries / 6.5 s SQL
  → ~99.6 % Python.** Slowest query = 2.6 s (`filings` acceptance lookup
  over ~all accessions, engine.py:592-596); the facts batch query itself
  is only 0.11 s — **the cost is materializing the result, not DuckDB.**
- Dominant functions (cProfile, `full_registry_profile.txt`):

| Function | Calls | Cum. time | Share |
|---|---|---|---|
| `DataFrame.to_dict("records")` — per-(ticker,metric) materialization (engine.py:646-650 + misc) | 12,252 | **952.8 s** | **53 %** |
| `_apply_adj` adjudication scan per (ticker,flow-metric) (engine.py:896-918) incl. `canonical.fact_identity` (3.9 M calls, 173 s; `json.iterencode` 65 s) | 7,854 | **288.0 s** | **16 %** |
| TTM grid: `build_canonical_quarters` + `_select_role_winner` + `_as_date`/`_duration_months` (ttm.py) | 7,854 + 34.7 M | **~290 s** | **~16 %** |
| `.map(_d)` date coercion over the whole fact frame (engine.py:643-645) | 20.8 M `_d` calls | **164.4 s** | **9 %** |
| DuckDB `execute` (all queries) | 1,572 | **6.5 s** | **0.4 %** |

- The batch-materialization stage (to_dict + `.map`) ≈ **62 %** of the
  call and is **independent of the requested ticker subset** — proven by
  (A): with `tickers=['ARWR']` the same stage still cost ~490 s of
  `to_dict` + ~60 s of `.map(_d)`.

### C. Registry overlay alone — `apply_registry_market_cap` on the engine frame
- **29.2 s wall under cProfile; 1,546 queries / 5.6 s SQL.**
- Per-CIK `issuer_market_cap` sweep over **all 88 registry CIKs**
  (`issuer` mode): **mean 62 ms, p50 63 ms, p95 102 ms, max 123 ms;
  total 5.5 s; 1,142 queries (~13/CIK)**. 58/88 produced a cap; the rest
  failed closed (`MISSING_DENOMINATOR`) cheaply.
- Non-registry tickers cost ~0 (three `continue` guards,
  consumer.py:1153-1165). `session_close` = 0.64 ms/call.
- Overlay queries are all small-table lookups (`class_bindings`,
  `binding_reviews/events`, `class_inventory`, `sec_shares_facts`
  (931 rows), `filings` (93 rows), `market_prices` point lookups,
  `_exists_foreign_pool`/`_acceptance_map` per recovered row,
  consumer.py:869-883). Slowest single query = 0.15 s.
- **Registry-bound issuers are not disproportionately expensive** —
  max 123 ms vs the ~1.2 s/ticker average the engine spends per ticker
  anyway.

### D. Detection fallbacks (`detect` mode)
`verify_snapshot_manifests` 29 ms + `detect_diff_gaps` 10 ms +
`detect_uncovered_rows` 31 ms + `verify_diff_completeness` 8 ms
(24 queries total) — negligible; emitted 0 catch-up events on the copy.

## Root cause

`_valuation_merge` (cli.py:155-160) runs `InvalidationConsumer(db,
...).consume()` on **every** rank/pipeline/historical call. Any un-acked
P3.1 event multiplies: `for d in dates: _recompute([ticker], d)`
(consumer.py:562-564) → `compute_valuation_with_registry` →
`compute_valuation`, whose batch-load stage has **no awareness of the
`ticker` subset**:

- **engine.py:527-532** — `SELECT … FROM normalized_facts WHERE
  metric_name IN (…)` fetches **all tickers** (~4.8 M rows for the 10
  needed metrics out of 9.53 M total) on every call;
- **engine.py:558-566** — full eligible `sec_shares_facts` scan;
- **engine.py:585-606** — `filings` acceptance lookup for **every**
  accession in that frame;
- **engine.py:608-614** — full `market_corporate_actions` scan;
- **engine.py:643-650** — `.map(_d)` over the whole frame +
  `groupby("ticker")` + `to_dict("records")` for **every** (ticker,
  metric) pair — ~10,800 `to_dict` calls — before the per-ticker loop
  even starts. Only the final loop (engine.py:674) is subset by
  `tickers` (engine.py:518-521).

So the drain pays O(full universe) per (event × date): 75 × ~2.9 min
≈ 3.6 h. The same batch stage is ~62 % of every full valuation call too
(~19 min of the ~30 min profiled end-to-end run here). Two further
per-ticker-loop hotspots sit behind it once F1 lands: the adjudication
scan (`_apply_adj`, engine.py:896-918 — `fact_identity_hash` +
`applicable_adjudication` for every flow fact of every ticker, ~16 %)
and the TTM quarter grid (ttm.py, ~16 %); both are O(requested tickers)
and would shrink automatically under F1.

## Ranked fix options

| # | Fix | Where | Est. effect |
|---|---|---|---|
| **F1** | Filter the batch stage by the requested tickers: add `AND ticker IN (…)` to the facts query (engine.py:527-532) and `sec_shares_facts` query when `tickers` is not None; restrict `by_ticker_metric`/`_sec_rows`/acceptance builds to the wanted set. Facts for *issuer component classes* (engine.py:662-665) still needed — union of `tickers` ∪ member tickers. | engine.py:518-650 | Drain unit ~2.9 min → ~1-3 s (**~75×**: 3.58 h → ~3 min; rank phase → ~15 min). One-call change, biggest win. |
| **F2** | Consumer-side reuse: hoist the batch loads out of the per-date loop — call the fact/sec/events/governance loads once per event (or once per `consume()` over the union of event tickers) and pass them via the existing injection kwargs `facts=`, `sec_shares_facts=`, `events_by_ticker=`, `class_map=`, `issuers=`, `bindings=`, `adjudications=` (engine.py:485-492). PIT correctness preserved — session availability is evaluated in-memory per `price_asof` inside the loop. | consumer.py:551-747 + `_recompute` | Same ~75× on the drain **without touching engine.py**; composes with F1. |
| **F3** | Kill the per-(ticker,metric) `to_dict("records")` materialization (engine.py:646-650): keep facts columnar, or build dict lists lazily only for tickers actually requested; replace `.map(_d)` with `pd.to_datetime(...).dt.date` vectorization (engine.py:643-645). | engine.py:527-650 | Cuts the ~490 s materialization + ~60 s of `.map(_d)` from **every** valuation call, not just drains: full valuation ~23 min → ~10-13 min here; helps the main run too. |
| **F4** | (Not needed) Registry micro-opts — batched `resolve_bindings`, persisted `class_inventory` rows, per-CIK prepared frames. Overlay is 29 s/1,546 q ≈ 2 % — skip. | bindings.py | ~20 s saved; low value. |

## Recommendation

**F1 (+F2 if engine.py is frozen): the drain recompute must not pay the
full-universe batch stage.** One `AND ticker IN (…)` clause (plus the
member-ticker union at engine.py:662-665) collapses the 3.9 h anomaly to
minutes. F3 is the follow-on for the baseline ~10-23 min valuation cost.
F4 is unnecessary — the measured overlay cost is 2 %.

## Reproduce

```bash
copy data\fundamentals.duckdb %TEMP%\perf_rank\work.duckdb
python scripts\profile_rank_phase.py --db %TEMP%\perf_rank\work.duckdb --mode control      # session_close cost
python scripts\profile_rank_phase.py --db %TEMP%\perf_rank\work.duckdb --mode detect       # governance detection
python scripts\profile_rank_phase.py --db %TEMP%\perf_rank\work.duckdb --mode issuer       # 88-CIK sweep
python scripts\profile_rank_phase.py --db %TEMP%\perf_rank\work.duckdb --mode recompute --ticker ARWR --date 2026-11-06
python scripts\profile_rank_phase.py --db %TEMP%\perf_rank\work.duckdb --mode overlay      # engine wall + profiled overlay
python scripts\profile_rank_phase.py --db %TEMP%\perf_rank\work.duckdb --mode full         # full-universe profiled call
```

Artifacts: `%TEMP%\perf_rank\profile_out\{control,detect,issuer,overlay,
full,recompute_*}_result.json`, `*_profile.txt`, `*.pstats`.

## Caveats

- Absolute timings differ box-to-box (prod run: ~2.86 min/recompute from
  ack gaps; this workstation: 658 s profiled / ~1405 s unprofiled engine).
  The *structure* is hardware-independent: SQL < 1 % everywhere, cost is
  per-call Python/pandas materialization of the full fact universe.
- The drain's 75-call figure is from production `valuation_invalidation_
  acks` rows (real run data), not a simulation.
