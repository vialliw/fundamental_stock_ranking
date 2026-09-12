# Requirements

Traceability matrix from requirements → milestone → acceptance evidence. The
PM appends a row when a milestone is accepted.

## Format
`REQ-NNN | Requirement | Milestone | Status | Evidence`

## Data-integrity requirements (P0)

| ID | Requirement | Milestone | Status | Evidence |
|----|-------------|-----------|--------|----------|
| REQ-001 | One ranking row per ticker; no duplicate `(cik,ticker)` | P0.1 | ✅ | 1,126 rows, 0 dup; `validate_securities` PASS; commit `b292685` |
| REQ-002 | Multi-share-class CIK groups handled deliberately and reported | P0.1 | ✅ | 6 groups documented in P0.1 report |
| REQ-003 | Investment-oriented classification; `Unknown` stays explicit | P0.2 | ✅ | Taxonomy in `sic_sectors.yaml`; commit `cdd2c62` |
| REQ-004 | `Unknown` peer group produces no peer-relative metrics | P0.2/P0.3 | ✅ | `level=NONE`, `n=NaN`; fake Unknown count = 0 |
| REQ-005 | Every relative metric has benchmark provenance `*_level/_group/_n` | P0.3 | ✅ | commit `a69df87`; 25,737 + 3 rank cols reconciled |
| REQ-006 | No silent benchmark fallbacks | P0.3 | ✅ | silent fallbacks = 0 |
| REQ-007 | Percentile is economically direction-neutral | P0.3 | ✅ | DEC-004; review v0.3after |
| REQ-008 | Every ranking metric traceable to its SEC filing and reporting period | P0.4 | ✅ | `validate_provenance` PASS; commit `28d82e1` (P0.4 closed) |
| REQ-009 | Validation report flags missing filing provenance | P0.4 | ✅ | `ProvenanceValidationReport` hard gates; commit `28d82e1` |
| REQ-010 | Final data-quality validation across the universe | P0.5 | ✅ | `validate_data_quality` + unified `DataQualityReport`; 5-layer validation all PASS; commit `5fde20c` (P0.5 closed, P0 milestone complete) |

## Ranking-intelligence requirements (P1, gated — DEC-008)

| ID | Requirement | Milestone | Status | Notes |
|----|-------------|-----------|--------|-------|
| REQ-011 | Historical factor scores with look-ahead-bias prevention | P1.1 | ✅ | `e243a07`; 8 snapshots, 8805 rows, full-universe parity 0.00e+00 |
| REQ-012 | Fundamental momentum (change in fundamentals, not price) | P1.2 | ✅ | `c5e9453`; external review APPROVED; 1125 tickers, 0 NaN momentum |
| REQ-013 | Quality vs risk decomposition | P1.3 | ✅ | `6ad627e`; 123/123 tests |
| REQ-014 | Confidence model incorporating benchmark reliability | P1.4 | ✅ | `664a826`; 130/130 tests; piecewise-linear model |
| REQ-015 | Meaningful leader fields (best-in-class with group-size gate) | P1.5 | ✅ | `14fc00c`; 113/113 tests |

## Cross-cutting requirements (always in force)

| ID | Requirement | Status | Notes |
|----|-------------|--------|-------|
| REQ-C01 | Never fabricate missing data | ✅ enforced | principle |
| REQ-C02 | Prefer explicit UNKNOWN/NULL over misleading values | ✅ enforced | principle |
| REQ-C03 | No methodology/threshold change without DECISION_LOG entry | ✅ enforced | no-silent-change rule |
| REQ-C04 | Separate statistical validity / benchmark reliability / investment significance | 🟡 partial | reliability not yet implemented (DEBT-002) |
| REQ-C05 | Optimize for reliability of conclusions, not count of stocks ranked | ✅ enforced | principle |
