# P2.4 Implementation — Explainability extensions (reason codes)

**Date:** 2026-09-15
**Status:** Implementation complete; pending external review
**Task spec:** `docs/tasks/P2.4_explainability_extensions.md` (v3, approved for implementation, `5bbc5ba`)

## 1. What was built

Machine-readable **reason codes** — structured `Reason` objects with a
fixed-vocabulary `code`, templated human-readable `text`, `kind`
polarity, and optional context fields — derived deterministically from
a persisted `ranking_results` row and surfaced in the P2.3 stock
profile as a `REASONS` text block and `reasons` JSON array.

Delivers §6.2: momentum-aware lines, benchmark-reliability-aware leader
lines (with the config-threshold caution suffix), quadrant lines, each
carrying its §6.3 code. Pure presentation derivation — no
`ranking_results` writes, no schema change, no re-rank; reasons work on
every historical snapshot. P2.5 owns the future `reason_codes` CSV
flattening (§12 req 6).

## 2. Files changed

| File | Change |
|------|--------|
| `src/stock_fundamental/ranking/reasons.py` | NEW — `Reason` dataclass, `REASON_VOCABULARY`, `build_reasons`, `to_dict` |
| `src/stock_fundamental/reporting/profile.py` | additive `reasons` field, `REASONS` block, `reasons` JSON key |
| `src/stock_fundamental/cli.py` | `_cmd_stock_profile` builds reasons via `build_reasons` |
| `tests/unit/test_reasons.py` | NEW — 53 tests (R5a–R5k) |
| `tests/unit/test_profile.py` | fixture correction only: `SHARE_DILUTION`→`DILUTION` (real stored code), `HIGH_REVENUE_GROWTH`→`HIGH_GROWTH`; added `best_in_industry`/`fundamental_bucket`/`red_flag_details` — required inputs now that the CLI exercises `build_reasons`. No assertions weakened. |
| `docs/Devin_20260915_P2_4_implementation.md` | this report |

## 3. R0 — field availability verification

Verified against the runtime DB, `analysis_date = 2026-08-29` (1125 rows):

| Requirement | Result |
|-------------|--------|
| All 18 derivation-input columns present | PASS (0 missing) |
| `red_flag_details` parses as `[{code,severity,metric,value,threshold}]` | PASS |
| `fundamental_bucket` ⊇ {TOP 1%,5%,10%} | PASS (stored: TOP/BOTTOM 1/5/10/20%, MID) |
| `peer_group_rank_n` = reliability population column | PASS (per `reliability.py`; equals `peer_group_count` on snapshot) |
| `positive_flags` ⊆ vocab | PASS — stored: HIGH_GROWTH, HIGH_PROFITABILITY, STRONG_CASH, LOW_DEBT, BUYBACK, HIGH_ROIC |
| `red_flags` ⊆ vocab | PASS — stored: COLLAPSING_REVENUE, DILUTION, HIGH_LEVERAGE, LOW_DATA_CONFIDENCE |
| Categorical vocabularies | PASS — `quality_status` {POOR,EXCELLENT,WEAK,GOOD,AVERAGE,INSUFFICIENT_DATA} (EXCEPTIONAL absent on snapshot — valid subset), `risk_status` all 5, `quality_trend` {STABLE,DETERIORATING,IMPROVING} (INSUFFICIENT_HISTORY absent — valid subset), `quadrant` 4 named |
| Leader invariants | PASS — 0 rows `best_in_peer_group`/`best_in_industry` with missing/Unknown group or missing `*_rank_n` |

No vocabulary or semantic drift found.

## 4. Derivation rules (persisted field → reason)

| Order | Source | Code | Text template |
|-------|--------|------|---------------|
| 1 | `positive_flags` codes, in order | flag code | `_POSITIVE_FLAG_TEXT` (from `explain.py`) |
| 2 | `best_in_peer_group`/`best_in_industry` | `BEST_PEER_GROUP`/`BEST_INDUSTRY` | `Best in {label} (n={group}_rank_n, {rel} reliability)` + ` — use with caution` when `BenchmarkReliability[rel] < min_reliability_for_best_in_class` (ordinal) |
| 2 | `fundamental_bucket ∈ {TOP 1%,5%,10%}` | `TOP_BUCKET` | `{bucket} bucket` |
| 3 | `quality_trend` IMPROVING/DETERIORATING/INSUFFICIENT_HISTORY | `*_MOMENTUM`/`INSUFFICIENT_HISTORY` | `{Improving\|Deteriorating} fundamentals (momentum {m:+.1f}, trend {t})`; `momentum N/A` when NULL |
| 4 | `quadrant` (4 named; INSUFFICIENT_HISTORY deduped) | quadrant value | `{Q}: {strong\|weak} fundamentals (score {composite:.1f}) and {improving\|deteriorating} trajectory (momentum {m:+.1f})` |
| 5 | `red_flags` codes, in order | flag code | `_RED_FLAG_TEXT`; enriched from `red_flag_details` (`severity`/`metric`/`value`/`threshold`) |
| 6 | `risk_status` CRITICAL/HIGH_RISK; `quality_status` WEAK/POOR | `CRITICAL_RISK`/`HIGH_RISK`/`WEAK_QUALITY` | `Risk status: X` / `Quality status: X` |

Dedup by code, first wins — `INSUFFICIENT_HISTORY` is the only realistic
duplicate (momentum + quadrant).

## 5. Contract enforcement

- **Absent required column → `KeyError`** (all 18 R0 inputs); `NULL`/`NaN`
  in a present column → per-field missing semantics — never conflated.
- **Leader invariants** — `best_in_*` + missing/`Unknown` group or missing
  `*_rank_n` → `ValueError` (impossible leader, not cautionary); leader
  reliability NULL/unparseable → `ValueError` (never raw `KeyError`,
  never silent `INVALID`).
- **Categorical drift** — `quality_status`/`risk_status`/`quality_trend`/
  `quadrant` outside R0-verified vocabularies → `ValueError`; valid
  non-triggering values (`STABLE`, `NORMAL`, `GOOD`…) emit nothing.
- **`red_flag_details`** — absent column → `KeyError`; `NULL`/`"[]"` →
  unenriched; malformed JSON → raise; duplicate detail code → raise;
  detail code absent from `red_flags` → raise.
- **Vocabulary** — flag codes outside `REASON_VOCABULARY` → raise.
- **`to_dict`** serializes dataclass fields only — no synthesized state.

## 6. Tests

`tests/unit/test_reasons.py` — **53 tests, all passing** (R5a–R5k):
vocabulary conformance, happy-path order/structure, leader lines +
invariants (incl. ordinal `LOW < MODERATE` caution despite lexical
inversion), momentum templates, categorical validation (raise vs
emit-nothing vs NULL), all four quadrants, red-flag enrichment +
consistency rules, status codes, text/JSON rendering, no-recompute +
input immutability, CLI JSON regression.

Regression result:

- P2.4 dedicated tests: **53/53 passed**.
- Existing P2.3 tests: **29/29 passed**.
- During the full-suite run, the parity test encountered a system
  `MemoryError` with ~5 GB free RAM (environmental, not a code path —
  the run died at allocation, 71 s in).
- The affected parity test was rerun standalone without code changes
  and **passed in 54 min**.
- Combined verified test result: **348 tests passed; no functional
  test failure attributable to P2.4**. (No single uninterrupted
  348-test invocation exists — this is the honest description of the
  evidence.)

## 7. Real-run evidence — 2026-08-29

**QLYS** (`best_in_peer_group`, text):

```text
REASONS
  HIGH_PROFITABILITY: Strong profitability
  LOW_DEBT: Low debt
  BUYBACK: Share buybacks
  HIGH_ROIC: High ROIC
  BEST_PEER_GROUP: Best in peer group (n=69, STRONG reliability)
  BEST_INDUSTRY: Best in industry (n=76, STRONG reliability)
  TOP_BUCKET: TOP 1% bucket
  HIGH_QUALITY_IMPROVING: strong fundamentals (score 72.6) and improving trajectory (momentum +0.2)
```

**SNDK** (Unknown peer group, JSON — abridged): no `BEST_PEER_GROUP`
emitted (Unknown group, `best_in_peer_group=false`); `BEST_INDUSTRY`
`(n=5, MODERATE reliability)`; `IMPROVING_MOMENTUM` `(momentum +22.7)`;
`DILUTION` enriched `{"severity":"MEDIUM","metric":"share_dilution",
"value":0.069,"threshold":0.05}`; `WEAK_QUALITY` (`Quality status: POOR`).
`json.loads` on stdout succeeds directly — purity preserved.

## 8. Acceptance criteria (wording identical to approved spec v3)

- [x] AC1: `build_reasons` derives every code deterministically from
  persisted `ranking_results` fields only — no metrics/scoring/status/
  momentum/reliability recomputation, no `ranking_results` writes, no
  schema change.
- [x] AC2: Emitted codes ⊆ the fixed §6.3 vocabulary; out-of-vocabulary
  persisted flag codes raise.
- [x] AC3: Reason objects remain structured internally (`list[Reason]`
  carrying all emitted fields incl. red-flag `severity`/`metric`/
  `threshold`); `to_dict` serializes the dataclass without
  synthesizing state; flattening happens only for a CSV column
  (deferred to P2.5) — §12 req 6.
- [x] AC4: §6.2 line templates implemented exactly: momentum-aware
  lines, benchmark-reliability-aware leader lines with
  config-threshold caution suffix (ordinal comparison), quadrant lines.
- [x] AC5: Leader invariants enforced — `best_in_*` with missing/
  `Unknown` group or missing `*_rank_n` raises; leader reliability
  NULL/unparseable raises (never raw `KeyError`, never silent
  `INVALID`).
- [x] AC6: Categorical validation — persisted `quality_status`,
  `risk_status`, `quality_trend`, `quadrant` values outside the R0-
  verified vocabularies raise; valid non-triggering values emit
  nothing; `red_flag_details` duplicate codes or codes absent from
  `red_flags` raise.
- [x] AC7: Profile gains `REASONS` text block and `reasons` JSON array;
  P2.3 sections/keys unchanged; empty → `(none)`/`[]`, never omitted.
- [x] AC8: `why_good`/`why_bad` unchanged — verbatim persisted strings;
  new lines never appended to them.
- [x] AC9: Missing data → `N/A`/`null` inside templates; an absent
  required R0 input column raises `KeyError` (distinct from a
  `NULL`/`NaN` value in a present column, which follows per-field
  semantics); corrupt `red_flag_details` JSON → raise.
- [x] AC10: `methodology_version` stays `"P1.0"` — echoed from the
  stored row, never a constant.
- [x] AC11: JSON output `json.dumps`-serializable natively; JSON stdout
  remains pure (P2.3 AC14 preserved).
- [x] AC12: PASS WITH DOCUMENTED FIXTURE UPDATE — all 295 pre-P2.4
  behavioral assertions pass. The P2.3 fixture required canonical
  persisted flag codes (`DILUTION`, `HIGH_GROWTH`) and the newly
  required derivation-input columns; no existing assertion or expected
  behavior was weakened. `test_reasons.py` adds R5 coverage.
- [x] AC13: Real-run validation on 2026-08-29 — one row with
  `best_in_peer_group` (e.g., QLYS) and one `Unknown`-group row (e.g.,
  SNDK) — documented in the completion report.
- [x] AC14: R0 findings documented; vocabulary/semantic drift reported,
  not silently absorbed.

## 9. Notes

- AC12 caveat: the P2.3 **fixture** (not assertions) required a data
  correction — it used synthetic flag codes (`SHARE_DILUTION`,
  `HIGH_REVENUE_GROWTH`) that don't exist in the real vocabulary
  (`DILUTION`, `HIGH_GROWTH`) and lacked the three reason-derivation
  columns the CLI now reads. Assertions unchanged; all 29 tests pass.

## 10. Commit

`98fe945` — P2.4 reason codes: derived reasons + profile integration
