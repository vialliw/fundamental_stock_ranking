# Devin Handoff

- **Repository**: `vialliw/fundamental_stock_ranking`
- **Branch**: `master`
- **Last commit**: `b4d0a44` Add per-group factor coverage and missing_factors transparency
- **Last updated**: 2026-08-24

## Recent commits

- `b4d0a44` — per-group factor coverage and `missing_factors`
- `5dd6776` — 2×2 quadrant classifier (`STAR`, `WATCH`, `TURNAROUND`, `AVOID`)
- `55383ad` — industry / peer-group median and percentile columns for key metrics
- `29659bd` — `peer_group` layer with ranks
- `543d2f1` — P1 ranking enhancements: buckets, flags, momentum/trend
- `21ba562` — `industry` from SEC `sicDescription` with YAML override
- `5381ae3` — `latest_fiscal_period` row shadowing fix

## Verification

- `python -m pytest tests/unit -v` → **56 passed**
- `python -m stock_fundamental.cli validate-config` → `Config valid`

## Still outstanding (ChatGPT review v0.1)

- **#9** — create `fundamentals_latest.parquet` with 50-100 raw metrics for diagnosis
- **#13–15** — stock profile / "why good" / "why bad" summary
- **#8** — sector-specific factor models (banks, insurers, REITs, etc.)
- **#25–29** — workflow/valuation/bad-stock-detector architecture items

## Suggested next step

Continue with **#9**: a detailed `fundamentals_latest.parquet` export with the raw metric values, then **#13–15** to add a human-readable stock profile.

## Local-only / untracked files

- `config/universe_test.yaml`
- `verf1.py`

## Commands to resume

```bash
python -m pytest tests/unit -v
python -m stock_fundamental.cli validate-config
python -m stock_fundamental.cli pipeline --date YYYY-MM-DD
```
