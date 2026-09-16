P0.1 complete. Full local pipeline passed and the latest CSV has **no duplicate (cik, ticker) rows**.

## Completion report

**PHASE:** P0.1 — Unique security/ticker validation

**ROOT CAUSE:** `MetricsEngine` computed one metrics row per `cik`, then `score_universe` merged it with the `companies` table on `cik`. Because `companies` contains multiple share classes (e.g., `CANE`/`CORN`/`SOYB`/`WEAT`) under the same `cik`, the merge created a Cartesian product, producing 14 duplicate output rows.

**CHANGES:**

1. `src/stock_fundamental/fundamentals/metrics.py`
   - Loop over `(cik, ticker)` pairs instead of `cik` only.
   - Merge `companies` metadata on `ticker` so each share class stays a distinct row without duplication.

2. `src/stock_fundamental/validation/securities.py` (new)
   - `validate_securities()` and `SecuritiesValidationReport`.
   - Reports multi-ticker `cik` groups and any duplicate `(cik, ticker)` in `ranking_results`.

3. `src/stock_fundamental/cli.py`
   - Added `validate` command.
   - `rank` and `pipeline` now run validation after `store_ranking` and fail if unresolved duplicates exist.

4. `tests/unit/test_validation.py` and `tests/unit/test_metrics.py`
   - Multi-ticker `cik` produces one row per `ticker`.
   - Duplicate ranking rows cause validation to fail.

**TESTS:** `pytest tests/unit -v` → **63 passed**

**FULL PIPELINE:** PASS

```text
Reclassified 1133 companies
rank: 1126 companies ranked as of 2026-08-29
## Securities validation report
...
### Result: PASS
```

**OUTPUT (`C:\Intel\parquet\Fundamental_stock_ranking\output\ranking_2026-08-29.csv`):**

- rows = 1,126
- unique cik = 1,118
- unique ticker = 1,126
- duplicate (cik, ticker) = 0

**MULTI-TICKER CIK GROUPS DOCUMENTED (6):**

- `0001471824`: CANE, CORN, SOYB, WEAT (4)
- `0000887733`: CENT, CENTA
- `0001050446`: MSTR, STRC
- `0001564708`: NWS, NWSA
- `0001617640`: Z, ZG
- `0001754301`: FOX, FOXA

**ACCEPTANCE CRITERIA:**
- [x] No duplicate `(cik, ticker)` in final ranking output
- [x] Multi-share-class groups handled deliberately and reported
- [x] Explicit validation report generated
- [x] `pipeline`/`rank` fail if unresolved duplicates remain
- [x] Full local test run passes

**COMMIT:** `b292685` pushed to `master`

**KNOWN LIMITATIONS:** None for P0.1.