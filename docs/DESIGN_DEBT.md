# Design Debt

Recorded issues that are intentionally **not** fixed inline, to avoid
methodological drift. Each item states the consequence and the gate that must
clear before it becomes an implementation task. The PM does not silently
resolve these; they require a dedicated, reviewed task.

## DEBT-001 — Small peer-group sample sizes — RESOLVED (P2.1, `7038351`)
- **Symptom:** Median peer group n=15, industry n=17. Minimum n=1. 31 peer
  groups and 37 industries have at least one metric with n<10.
- **Resolution:** `BenchmarkReliability` IntEnum bands (INVALID/LOW/MODERATE/
  GOOD/STRONG at n cutoffs 2/5/10/20) now classify every group-level
  `*_rank_n`; surfaced as `sector_`/`industry_`/`peer_benchmark_reliability`
  VARCHAR columns. Reliability gates screening eligibility (P2.2), never
  scoring. Percentiles unchanged (DEC-004 preserved).
- **Current behaviour (intentional):** Values are still calculated and
  surfaced with their `*_n`; nothing is silently discarded (DEC-006).

## DEBT-002 — Benchmark reliability not yet adjusted — RESOLVED (P2.1, `7038351`)
- **Resolution:** `peer_benchmark_reliability`, `industry_benchmark_reliability`,
  `sector_benchmark_reliability` persisted as VARCHAR enum names; group
  population `n` surfaced via existing `*_rank_n`. Reliability affects
  screening/explainability only — never percentiles or scoring (DEC-004).
- **Related:** DEBT-001.

## DEBT-003 — Incomplete classification coverage
- **Symptom:** `investment_sector` mapped 91.0%, `investment_industry` 60.2%,
  `peer_group` 48.5% of the universe.
- **Consequence:** A large share of companies have no peer-relative analysis;
  they fall back to industry/sector/global evidence.
- **Rule:** `Unknown` must remain explicit (DEC-002, DEC-003). Never force
  classify to inflate coverage.
- **Gate:** A classification-coverage improvement task may be scheduled at P2
  priority, but coverage is never inflated by silent fallback.

## DEBT-004 — Fundamental momentum not implemented
- **Status:** RESOLVED — P1.2 implemented (`c5e9453`).
- **Symptom:** No fundamental-momentum factor exists.
- **Consequence:** P1.2 cannot produce "change in fundamentals" signals.
- **Gate:** Gated by the P1 architecture spec and external methodology review
  (DEC-008). Must define historical snapshots, annual vs TTM, restatement
  handling, missing-history treatment, normalization, look-ahead/survivorship
  bias, and confirm momentum measures fundamentals, not price.
- **Resolution:** P1.2 implemented fundamental momentum, slope, quadrant, and
  momentum-confidence consuming the P1.1 `historical_scores` trajectory. 5
  external review rounds passed (APPROVED). 181 tests + 15 historical
  integration tests pass. 1125 tickers, 0 NaN momentum.

## DEBT-005 — Bulk-SEC is foundation only
- **Symptom:** `ingest-bulk` downloads and extracts the SEC quarterly Financial
  Statement Data Sets (DERA) TSVs, but they are not loaded into the pipeline.
- **Consequence:** Bulk data is unused for ranking.
- **Gate:** A future ingestion task; not on the P0/P1 critical path.

## DEBT-006 — Point-in-time is filed-date based
- **Symptom:** Point-in-time is enforced by `filed` dates, not event dates.
  `analysis_date` means "after market close on this date".
- **Consequence:** Subtle look-ahead is possible if a filing is back-dated; the
  semantics must be documented for consumers.
- **Gate:** Document explicitly in DATA_PROVENANCE.md during P0.4; revisit at
  P1 look-ahead-bias analysis.

## DEBT-007 — `filings` table not populated (amendment auditing fallback)
- **Symptom:** The `filings` table has 0 rows on the runtime DB — it was built
  without populating it. 171 amendment-sourced metrics exist (108 10-K/A + 63
  20-F/A by `source_form LIKE '%/A'`) but `validate_provenance` cannot join
  `source_accn` to `filings.is_amendment` to audit them authoritatively.
- **Consequence:** `validate_provenance` uses a `source_form LIKE '%/A'` fallback
  (P0.4-fix D3) to count amendment-sourced metrics. This is a lower-bound audit:
  `source_form '%/A'` is a superset (includes 20-F/A, 40-F/A which may not all be
  in `filings`), and the `is_amendment` flag from the submissions JSON is more
  authoritative than form-type inference. The fallback count may differ from the
  filings-join count when `filings` is populated.
- **Current behaviour (intentional):** `validate_provenance` reports
  `amendment_count_method = 'source_form-fallback'` and
  `amendment_sourced_count` by `source_form LIKE '%/A'`. The filings-join path is
  retained and used automatically when `filings` is populated.
- **Gate:** A separate operational ingestion task must populate the `filings`
  table via re-ingestion (submissions JSON → `filings` rows with `is_amendment`).
  This is a pre-existing data gap exposed by P0.4, not a P0.4 defect.
- **Must be resolved before:** Full amendment auditing is required for P2
  restatement-aware methodology decisions.

## DEBT-008 — Companies in universe with zero metrics (universe-identity follow-up)
- **Symptom:** 7 companies are in `companies` but have zero rows in
  `fundamental_metrics` for the analysis date (2026-08-29): BOBS, EQR, HMH,
  SPCX, TRAX, XOM, XPRO. They cannot be ranked (no financial data) and are
  excluded from `ranking_results` by the P0.5-fix D2 zero-metric filter. The
  R4 universe-completeness gate classifies them as
  `companies_not_ranked_no_metrics` (expected, reported — not a hard gate).
- **Consequence:** These tickers occupy rows in the `companies` universe table
  but never produce a ranking row. Some appear to be private companies or
  partnerships that should not be in the public stock universe at all (e.g.
  SPCX=SpaceX, BOBS=Bob's Discount Furniture, EQR=ERP Operating LP); others may
  be legitimate public companies with missing/delayed data (recent IPOs, foreign
  filers). CPER (a commodity ETF) was previously ranked with a default
  composite=50.0 despite having zero metrics — that ranking bug is fixed by
  P0.5-fix D2.
- **Current behaviour (intentional):** The ranking pipeline
  (`score_universe`) skips tickers with zero non-null metrics before scoring, so
  they do not appear in `ranking_results`. The validation layer reports them as
  `companies_not_ranked_no_metrics` (not a hard gate).
- **Gate:** A P0.1 universe-identity follow-up task must investigate each of
  the 7 tickers and decide whether it belongs in the public stock universe.
  Private companies/partnerships should be removed from `companies`; legitimate
  companies with missing data should be flagged for re-ingestion. This is a
  universe-identity decision, not a scoring or validation decision — do not
  silently remove them here.
- **Must be resolved before:** P2 universe-identity / survivorship-bias
  analysis.

## DEBT-009 — `historical_scores` lacks `analysis_date` / `trajectory_id`
- **Symptom:** The `historical_scores` table stores `(ticker, snapshot_date,
  methodology_version)` but does NOT store `analysis_date` or an explicit
  trajectory/run identifier.
- **Consequence:** P1.2 cannot independently prove that a set of rows belongs
  to one particular reconstruction trajectory. If two reconstruction runs
  (e.g., `analysis_date=2026-08-29` and `analysis_date=2026-09-05`) produce
  overlapping `snapshot_date` values for the same `(ticker,
  methodology_version)`, the database cannot distinguish which trajectory
  a row belongs to. P1.1's overwrite behavior can silently replace one
  trajectory's observation with another's, leaving no duplicate but mixing
  trajectories.
- **Current behaviour (intentional):** P1.2 performs defensive duplicate
  detection (Gate 1c) but explicitly documents that this does NOT prove
  trajectory identity. P1.1's single-active-trajectory operational invariant
  is the documented prerequisite for P1.2 correctness.
- **Gate:** A P2+ schema amendment task must add `analysis_date` (or
  `trajectory_id`) to `historical_scores`, making the natural identity
  `(ticker, snapshot_date, methodology_version, analysis_date)`.
- **Must be resolved before:** P2 backtesting requires historically exact
  trajectory reconstruction.

## DEBT-010 — Screen-threshold calibration (P2.2 operational observation)
- **Symptom:** On the 2026-08-29 snapshot, `TOP_QUALITY` selects 0 stocks
  (max `composite_score` = 74.12 vs threshold 75) and `FUNDAMENTALLY_BROKEN`
  selects 0.
- **Consequence:** These screens currently have no members; whether `>= 75`
  is deliberately ultra-selective or effectively unreachable is unknown from
  a single snapshot.
- **Current behaviour (intentional):** Thresholds are unchanged — adjusting
  them during implementation review would be an unjustified methodology
  change. Recorded as calibration observation only (external P2.2 review,
  non-blocking).
- **Gate:** Assess across several historical snapshots once trajectory runs
  exist; only a dedicated reviewed task may change screen thresholds.
