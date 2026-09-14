# P2.3 Implementation — Stock Profile

**Date:** 2026-09-14
**Status:** Implementation complete; pending external review
**Task spec:** `docs/tasks/P2.3_stock_profile.md` (v4, approved for implementation, `d94f185`)

## 1. What was built

A per-ticker structured profile — the P2 architecture's third report layer. For one
ticker on one stored ranking snapshot it renders every persisted ranking attribute:
overall percentile, group percentiles derived from stored rank/rank_n, factor scores,
momentum, risk, flags, benchmark reliability, P2.2 screen membership, and the
persisted `why_good`/`why_bad` explanations — in text or JSON.

It is a pure presentation layer: one `ranking_results` row in, one profile out.
No metrics, scoring, ranking, status, momentum, or reliability computation. The
only derived values are the display group percentiles `100*(n-rank+1)/n` from
persisted rank/rank_n pairs, and P2.2 screen membership via single-row
`ScreeningEngine.apply_all` (all predicates are row-local; proven equivalent in
tests).

## 2. Files changed

| File | Change |
|------|--------|
| `src/stock_fundamental/reporting/profile.py` | NEW — `StockProfile`, `build_profile`, `screen_matches_for`, `render`, `to_text`, `to_json` |
| `src/stock_fundamental/reporting/__init__.py` | NEW — reporting package marker |
| `src/stock_fundamental/cli.py` | `stock-profile --ticker [--date] [--format text\|json]` command |
| `tests/unit/test_profile.py` | NEW — 29 tests (R5a–R5j) |
| `docs/Devin_20260914_P2_3_implementation.md` | this report |

## 3. R0 — field availability verification

Verified against the live `ranking_results` schema + stored 2026-08-29 snapshot
(1125 rows) before implementation:

| Requirement | Result |
|-------------|--------|
| All 36 consumed columns present in schema | PASS (identity/quality, 6 `*_score`, momentum set, risk/flags, classification, all 3 `*_rank`/`*_rank_n` pairs, all 3 `*_benchmark_reliability`, `best_in_peer_group`, `why_good`/`why_bad`, `methodology_version`) |
| `methodology_version` | 1125/1125 non-null, all `"P1.0"` |
| `why_good`/`why_bad` | 1125/1125 non-null |
| Unknown peer-group invariant | all `peer_group='Unknown'` rows: `peer_group_rank`/`_rank_n` NULL **and** `peer_benchmark_reliability='INVALID'` |
| Known-group invariant | 0 rows with a real group + NULL/invalid reliability |
| `Unknown` sector/industry | none stored (peer-only category) |

Status vocabularies re-verified consistent with the P2.2 R0 table; no vocabulary
or semantic drift silently absorbed.

## 4. Field map (persisted → profile)

| `ranking_results` | `StockProfile` | JSON path |
|---|---|---|
| `ticker`, `company_name`, `analysis_date`, `methodology_version` | same (date → ISO `YYYY-MM-DD` str) | root |
| `fundamental_percentile` | `overall_percentile` | `quality.overall_percentile` |
| `{sector,industry,peer_group}_rank`, `_rank_n` | `{group}_rank`, `{group}_rank_n` (+ derived `{group}_percentile`) | `quality.*` |
| `quality_status` | `quality_status` | `quality.quality_status` |
| `{growth,profitability,cash_generation,balance_sheet,shareholder_quality,stability}_score` | `factors` dict | `factors.*` |
| `fundamental_momentum`, `quality_trend`, `quadrant`, `slope`, `momentum_confidence` | same | `momentum.*` |
| `data_quality_score`, `risk_status`, `red_flags`, `positive_flags` | same (flags → `list[str]` on `;`) | `risk.*` |
| `sector`, `industry`, `peer_group`, `*_benchmark_reliability` | same | `classification.*` |
| — (single-row `apply_all`) | `screen_matches` | `screens.matches` |
| `why_good`, `why_bad` | same, verbatim | `explanation.*` |

`composite_score`, `best_in_peer_group`, `confidence_multiplier` are read only by
the screen engine — not duplicated into the profile.

## 5. Percentile formula

```python
percentile = 100.0 * (n - rank + 1) / n     # n >= 1, 1 <= rank <= n enforced
```

Matches the existing `rank(pct=True)` convention (best → 100.0, worst → 100/n).
`Unknown` group → `None` → `N/A`/`null`, regardless of whether rank fields are
populated (group classification checked before the formula).

## 6. Missing-data / contract notes

- **Native-type contract**: `pd.Timestamp`→ISO str, `np.int64`/`Int64`→`int`,
  `np.float64`→`float`, `pd.NA`/`NaN`/`None`→`None` at build; `StockProfile` holds
  only Python-native values so `json.dumps` needs no encoder.
- **Reliability**: `Unknown` group must have stored `"INVALID"` (P2.1 §5.4) —
  rendered `INVALID`, never `N/A`/`null`. `Unknown`+non-INVALID, known-group
  NULL, and unparseable names all raise `ValueError` — the profile consumes the
  P2.1 contract, never repairs it.
- **Explanations**: absent `why_good`/`why_bad` column → `KeyError`; NULL value →
  `ValueError`; `""` renders `(none)` in text and `""` verbatim in JSON. No
  `explain.py` fallback exists (tested via monkeypatch spy).
- **Momentum**: `NaN` momentum/slope/confidence → `N/A`/`null`; persisted status
  values (`INSUFFICIENT_HISTORY` etc.) rendered verbatim.
- **Rank/n**: non-missing pairs must satisfy `n>=1`, `1<=rank<=n` — violations
  raise instead of producing nonsensical percentiles.
- **CLI**: unknown ticker/date → exit 1, no file; `--format json` keeps stdout
  pure JSON (file confirmation on `stderr` — AC14); text writes `.txt` under
  `output_directory`, JSON writes `.json`, named
  `stock_profile_{TICKER}_{YYYY-MM-DD}.{txt,json}`.

## 7. Tests

`tests/unit/test_profile.py` — **29 tests, all passing** (R5a–R5j):

- R5a happy path + percentile formula + rank/n invariants
- R5b Unknown→INVALID contract incl. all three violation cases
- R5c missing momentum; R5d flags/counts/empties
- R5e single-row vs full-frame screen-membership equivalence
- R5f text layout/labels/`N/A`/`(rank r of n)`/`(none)`/no `nan` leaks
- R5g JSON native types via realistic `pd.Timestamp`/`np.int64`/`np.float64`/
  `pd.NA` source row; `json.dumps` round-trip, no `NaN` literal
- R5h explanation persist-only contract; R5i CLI incl. JSON-stdout purity;
  R5j input-row immutability + stored `methodology_version` echoed (sentinel
  value proves no hardcoded constant)

## 8. Full suite

`pytest tests/unit`: **295 passed, 0 failed** (266 P2.2 baseline + 29 new).

## 9. Real-run evidence — 2026-08-29 snapshot

**Known peer group — QLYS** (`Application Software`, text):

```text
  Peer percentile: 100.0 (rank 1 of 69)
  Quality status: EXCELLENT
  Peer Benchmark Reliability: STRONG
  Matches: BEST_IN_CLASS
  Why good: Strong profitability; Low debt; Share buybacks; High ROIC; ...
```

**Unknown peer group — SNDK** (`Unknown`):

```text
  Peer percentile: N/A
  Peer Group: Unknown
  Peer Benchmark Reliability: INVALID
```

JSON for SNDK: `"peer_percentile": null`, `"peer_rank": null`,
`"peer_benchmark_reliability": "INVALID"`, `"methodology_version": "P1.0"` —
parses with a bare `json.loads`/`jq` on stdout.

## 10. Acceptance criteria

| AC | Status |
|----|--------|
| AC1 reads exactly one persisted row; no pipeline rerun | PASS |
| AC2 ~30 persisted fields rendered | PASS |
| AC3 group percentiles = 100*(n-r+1)/n only | PASS |
| AC4 all three stored reliabilities rendered; Unknown→INVALID; corrupt → raise | PASS |
| AC5 why_good/why_bad verbatim; missing col/value → raise; no explain fallback | PASS |
| AC6 NaN/pd.NA → N/A/null | PASS |
| AC7 rank/n invariants fail fast | PASS |
| AC8 screen membership via single-row apply_all; proven equivalent | PASS |
| AC9 text = §5.2 sections/labels + documented extensions | PASS |
| AC10 both formats echo stored methodology_version | PASS |
| AC11 CLI contract (ticker/date/format, exit 1, file naming) | PASS |
| AC12 files under output_directory, `stock_profile_{T}_{D}.{txt,json}` | PASS |
| AC13 R0 verified; no drift silently absorbed | PASS |
| AC14 JSON-only stdout; diagnostics on stderr | PASS |

## 11. Scope boundaries held

- `methodology_version` unchanged — stored `"P1.0"` echoed, never hardcoded.
- No changes to scoring, factors, statuses, momentum, reliability, P2.2 screens,
  or the `ranking_results` schema. No `reason_codes`/`VALUE_TRAP` (P2.4+).
- No data written to the database by this feature.

## 12. Commit

`5f96bfe` — P2.3 stock profile: reporting layer, CLI, tests, report
