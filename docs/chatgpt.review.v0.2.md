I reviewed the **actual 27-Aug CSV**, not just the implementation notes. The revision is a substantial improvement, but it also exposes several issues that I would fix **before adding more features**.

The good news is that the output is now much closer to something we can turn into a useful stock-discovery engine. The bad news is that **three important features are currently not actually functioning as intended: fundamental momentum/quadrants, peer groups, and sector classification**.

![Image](https://images.openai.com/static-rsc-4/vFNzJYyxLVEQnYew3zNuldeuzGa80FL6OJm3eiWP0NzWE7hMNBQUnT3da8XegwqRXcr8VVv7ZpTkMOOHcrG1t0gsTuBipgBYIarn5Q9EXyGOyOSPfK097ijJBtvBSVgLWR17No4r5tqBxwSJM2j_gf0vjDazWc5gjk6SNtrims_7ncTDKeYo84WB2uuCIQgh?purpose=fullsize)

![Image](https://images.openai.com/static-rsc-4/AxiNJDsWTfMFQolxkienQceZB0rjNclnZvKg8lRewU6oORSZylf_9isUDNBK8lYq9pw_x8SuaHppe314SYZwpQ7kN4O6dTcCeuVdYYCLrz8vwBvKLoGcW2-GWbnOvCv2vOhaboYvXZBYa2YUKJOjPX_ct4IDeqA8_4QwPKCxyJ1g6vsAiDO8N179jMjodIIX?purpose=fullsize)

![Image](https://images.openai.com/static-rsc-4/wwQ1Y_SZIBTMlXx0Dh5pPq9X5zPRZuYFEdFt8UXFlwrzctDhVE66TWIpZwI7XmcYuHpINaoBNfAlKYsmhVf9C8eZXXfgRJZAyWuNVIcvgvv_1TwOb7RLojm8C7NwjxnHqnadiuxaqzjXZYJy8CnzvwYuhlceNVY0x6e_5WOQtFJ4yQ59sVQEOsNkwqYrE8i2?purpose=fullsize)

![Image](https://images.openai.com/static-rsc-4/4aqIRh5VlYxGb9_POoCoilffyiT16OrsUG9_N6zrx7jPOT5MfOfd7D2Fr8cGSCPSU-WJEKN37ZCPyA5tEUS7iaEGA0LguYcgIMPHwHY0qlIrsayHCACi3IGoIy-ms5nP_N1-mRqMyQnP-jDwetmHIl71OX0KBSAzkK0tDYOgdQYLHYgtu2eerzUwrXFUl6nJ?purpose=fullsize)

![Image](https://images.openai.com/static-rsc-4/jWtXePMZtRyqSg8J9EZtG1iKFKrcz4t0FxfTkHGGikXr89XSbTt0uWPXbJftqzeeuxgejdzlwvSubsncmm-BlnqJl3IPXDVSFh3lVq2oqln67I8IAY5UnnuRn-0G8QZsZ7aA2G2mlKly5nN0BVE7Nsl1gKFe9c0PWiO8Qb0qJJ26b9cAWT7YvL9mFKSHvqrw?purpose=fullsize)

![Image](https://images.openai.com/static-rsc-4/0XQVsX2cbhXrSF99Jl_dPkSBvzS7JBdzcZqSUy4WtWQWnOOeiH5AiJnjCviaQWgtxrrX9ZwVEwIe4ih0J7oeqxYw78uCmgr-ysEWHjzI7jjJvAG547Ogqw2lFDQzDsp8z9ybKPJ175goy8fWo5FB4fMA1tQaEvZgKWnAG3eF4HbARMd4NLGCM2hSgVgGt9DI?purpose=fullsize)

## Executive assessment

| Area                 | Assessment                                      | Comment                                           |
| -------------------- | ----------------------------------------------- | ------------------------------------------------- |
| Data-quality gating  | 🟢 Good improvement                             | Now materially affects ranking                    |
| Percentile           | 🟢 Good                                         | Useful for cross-sectional interpretation         |
| Investment status    | 🟡 Needs redesign                               | Too many `WEAK`, too few `GOOD`                   |
| Fiscal period        | 🟢 Fixed                                        | Good                                              |
| SIC → industry       | 🟡 Better, but taxonomy problem remains         | Industry is usable; sector isn't                  |
| Peer group           | 🔴 Broken                                       | 100% `Unknown`                                    |
| Sector rank          | 🟡 Technically works, economically questionable | Sector classification is wrong for some companies |
| Industry rank        | 🟢 Useful                                       | But depends on classification quality             |
| Best-in-industry     | 🟢 Useful                                       | 279 leaders is plausible                          |
| Best-in-sector       | 🔴 Missing                                      | Not actually present in CSV                       |
| Explainability       | 🟢 Good foundation                              | Needs better causal/metric-level explanations     |
| Fundamental momentum | 🔴 Not working                                  | Entire column is null                             |
| Quadrant             | 🔴 Not working                                  | Entire column is null                             |
| Historical trend     | 🔴 Not working                                  | `score_change_1q/1y` and `quality_trend` are null |
| Data integrity       | 🔴 Duplicate tickers                            | 8 tickers appear multiple times                   |

So I would call this **~7/10 as a prototype**, but I would **not move on to valuation yet**. There are a few architectural issues to resolve first.

---

# 1. Biggest finding: the "fundamental momentum" system isn't working

This is the most important issue in the new CSV.

The columns exist:

```text
score_change_1q
score_change_1y
quality_trend
fundamental_momentum
quadrant
quadrant_intensity
```

but **all 1,126 rows are null** for these fields.

I verified this directly in the CSV.

So although the implementation notes say:

> "quadrant and quadrant_intensity added from the 2×2 fundamental-momentum classifier"

the classifier currently has no usable input.

This means the system is **not yet capable of distinguishing**:

> excellent company getting better

from

> excellent company getting worse.

That was one of the most important recommendations from my previous review.

### Why this matters

Consider:

```text
Company A
Quality = 90
Quality trend = +15

Company B
Quality = 90
Quality trend = -15
```

A static fundamental rank considers them equal.

An investment system absolutely shouldn't.

### Recommendation

Do **not** expose:

```text
quadrant
quadrant_intensity
```

until the historical data exists.

Instead, make the pipeline explicitly distinguish:

```text
CURRENT QUALITY
HISTORICAL QUALITY
MOMENTUM
```

and only generate quadrant once both axes are valid.

---

# 2. There is a deeper reason momentum is probably missing

Your CSV has:

```text
historical_years
```

but that isn't sufficient.

For example, DUOL has:

```text
historical_years = 5
```

Yet:

```text
score_change_1q = NULL
score_change_1y = NULL
```

So the system has historical fundamentals, but apparently isn't storing/reconstructing **historical ranking snapshots**.

That's an architectural distinction.

You need:

```text
fundamental observations
        ↓
historical factor scores
        ↓
historical composite scores
        ↓
score trajectory
```

rather than simply:

```text
current fundamentals
+
historical financial statements
```

I would make this a **P1 feature**.

---

# 3. The confidence adjustment works — but I would change the formula

The current output shows:

```text
SNDK
Composite = 74.04
DQ        = 30
Adjusted  = 48.12
```

which means the implementation is effectively:

```text
confidence_adjusted_score
    = composite_score × data_quality_score / 100
```

That's a reasonable first implementation, and it successfully prevents SNDK from being treated as a high-confidence #1.

But I think it's **too aggressive**.

For example:

```text
DQ = 70
```

means a 30% haircut.

```text
DQ = 50
```

means a 50% haircut.

You're effectively saying:

> "A company with 50% data completeness is worth only 50% of its fundamental score."

I'm not convinced that's economically justified.

### I prefer:

```text
confidence_multiplier =
    0.50 + 0.50 × DQ/100
```

So:

|  DQ | Multiplier |
| --: | ---------: |
| 100 |       1.00 |
|  90 |       0.95 |
|  80 |       0.90 |
|  70 |       0.85 |
|  60 |       0.80 |
|  50 |       0.75 |
|  30 |       0.65 |
|   0 |       0.50 |

Then **use a hard exclusion separately**:

```text
DQ < 40 → INSUFFICIENT_DATA
```

This gives us two concepts:

**confidence affects ranking**

and

**insufficient data affects eligibility**.

I think that's cleaner.

---

# 4. Your `investment_status` is currently too conservative

The distribution is striking:

```text
WEAK                 853
INSUFFICIENT_DATA    135
WATCH                119
HIGH_RISK             10
GOOD                   9
```

So:

> **76% of the universe is classified as WEAK.**

That's not necessarily mathematically impossible, but it strongly suggests the status thresholds are poorly calibrated.

The top 20 alone illustrate this:

```text
DUOL   GOOD
QLYS   GOOD
NEM    GOOD
ZM     GOOD
LRCX   GOOD
RRBI   GOOD
ADBE   GOOD
CHKP   GOOD
DOCS   GOOD
```

Then:

```text
SKWD   WATCH
APP    WATCH
PCTY   WATCH
MNST   WATCH
...
```

But these are still top ~1–2% of the universe.

Calling a stock at the **98th percentile** merely "WATCH" isn't intuitive.

### I recommend separating two concepts

Don't make `investment_status` a single score threshold.

Use:

```text
quality_bucket
```

and:

```text
risk_status
```

For example:

```text
QUALITY

Exceptional
Excellent
Good
Average
Weak
Poor
```

and independently:

```text
RISK

Normal
Caution
High Risk
Insufficient Data
```

Then:

```text
DUOL

Quality:     EXCELLENT
Risk:        NORMAL
```

Whereas:

```text
TPR

Quality:     EXCELLENT
Risk:        HIGH LEVERAGE
```

That's much more informative.

---

# 5. The current system is already revealing an excellent example: TPR

TPR is ranked #16:

```text
Composite Score       69.00
Percentile            98.67
DQ                    95
Profitability         89.5
Growth                74.5
Shareholder Quality   91.7
Balance Sheet         40.7
Stability             34.7
```

And the system correctly identifies:

```text
HIGH_LEVERAGE
```

This is exactly the kind of output we want.

It says:

> **Great business characteristics, but balance-sheet risk prevents it from being a clean top-quality candidate.**

That's much more useful than simply saying "rank #16".

---

# 6. The peer-group classification is currently completely broken

This is the biggest implementation defect after momentum.

I checked:

```text
peer_group
```

and:

> **1,126 / 1,126 = `Unknown`**

So the claimed peer-group functionality isn't actually functioning.

Consequently:

```text
peer_group_rank
peer_group_count
best_in_peer_group
```

are currently meaningless.

For example:

```text
DUOL
peer_group = Unknown
peer_group_rank = 2
peer_group_count = 1126
```

That is effectively just another global ranking.

### This needs to be fixed before using peer ranks.

The intended hierarchy should be:

```text
Sector
   ↓
Industry
   ↓
Peer Group
```

For example:

```text
Technology
    Software
        Application Software
```

or:

```text
Technology
    Semiconductors
        Semiconductor Equipment
```

The YAML mapping isn't matching the actual SIC-derived classifications.

I would have Devin write a **classification validation report** before attempting another ranking run.

For example:

```text
Peer Group Mapping Validation

Total companies:             1126
Mapped:                         0
Unknown:                     1126
Coverage:                     0%

ERROR: peer-group classifier is non-functional.
```

The pipeline should **fail loudly**, rather than silently generating `Unknown`.

---

# 7. Sector classification has a serious problem

This is more concerning than the peer-group issue because the sector ranks are already being used.

Some obvious examples:

```text
FOX → Transportation / Utilities
NWS → Chemicals
```

Those classifications are clearly not economically meaningful.

This suggests the current "sector" is probably derived mechanically from SIC rather than using a proper investment-oriented taxonomy.

The industry classification:

```text
Prepackaged Software
Computer Programming Services
Semiconductors & Related Devices
```

is at least recognizable.

But the sector should be something like:

```text
Communication Services
Consumer Discretionary
Consumer Staples
Energy
Financials
Health Care
Industrials
Information Technology
Materials
Real Estate
Utilities
```

i.e. an investment taxonomy.

---

# 8. I would NOT use SIC alone for sector

This is important.

SIC is an excellent **regulatory/business classification source**, but it isn't necessarily the best investment-sector taxonomy.

I recommend maintaining:

```text
sic_code
sic_description
investment_sector
investment_industry
peer_group
```

as separate concepts.

For example:

```text
sic_code = 4833
sic_description = Television Broadcasting Stations

investment_sector = Communication Services
investment_industry = Broadcasting
peer_group = Television Broadcasting
```

That gives us both:

* regulatory classification
* investment classification

without pretending they're the same thing.

---

# 9. `best_in_industry` is actually useful

This part is working surprisingly well.

You have:

```text
industry_rank
industry_count
best_in_industry
```

and 279 companies are industry #1.

That's plausible because many industries contain only one company in your 1,126-stock universe.

But this exposes another problem:

### "Best in industry" doesn't always mean much.

If:

```text
industry_count = 1
```

then:

```text
best_in_industry = True
```

is technically correct but useless.

You should distinguish:

```text
best_in_industry
```

from:

```text
best_in_industry_meaningful
```

For example:

```text
industry_count >= 5
AND
industry_rank = 1
```

Then:

```text
best_in_industry = true
best_in_industry_meaningful = true
```

Otherwise:

```text
best_in_industry = true
best_in_industry_meaningful = false
```

This is a small but important improvement.

---

# 10. Same problem applies to `best_in_peer_group`

Once peer groups work, don't automatically call:

```text
rank = 1
```

"best in peer group" if there are only 1–2 companies.

I'd use:

```text
minimum_peer_size = 5
```

as the default.

And perhaps:

```text
rank <= 3
AND
percentile >= 80
```

for a "peer leader" designation.

---

# 11. There are duplicate tickers — this needs fixing immediately

I found:

```text
1,126 rows
1,118 unique tickers
```

with duplicates including:

```text
CANE
CENT
FOX
MSTR
NWS
Z
```

and some appear multiple times.

For example CANE appears **multiple times with exactly the same rank and data**.

This is not a ranking problem.

It is a **universe/data-ingestion integrity problem**.

A stock ranking pipeline should have an explicit invariant:

```text
ticker must be unique in ranking output
```

unless there is a deliberate reason for multiple share classes.

And even share classes need careful treatment.

### Add:

```text
UNIQUE(ticker)
```

to the final ranking validation.

Pipeline should fail if:

```text
duplicate_ticker_count > 0
```

or at minimum report them and deduplicate according to configuration.

---

# 12. Be careful with share classes

There is an important distinction:

```text
GOOG
GOOGL
```

should not necessarily be treated as duplicates.

But:

```text
CANE
CANE
CANE
```

is clearly an ingestion duplication.

So the validator should operate on:

```text
ticker
CIK
security identifier
```

rather than blindly deleting duplicates.

---

# 13. The narrative system is good, but it needs to become metric-specific

The new:

```text
why_good
why_bad
red_flags
positive_flags
```

is a very good direction.

For example TPR:

> Strong profitability; Share buybacks; High ROIC; Strong Growth

and:

> High leverage; Moderate Cash Generation; Moderate Balance Sheet; Weak Stability

That's already useful.

But the next version should say **which actual metric caused the statement**.

Instead of:

```text
High leverage
```

use:

```text
High leverage:
Debt/Equity = 3.44x
Industry median = 1.38x
Industry percentile = 96%
```

And:

```text
High ROIC:
ROIC = 60.4%
Industry median = 11.7%
Industry percentile = 97.6%
```

That turns the narrative from a label into an **audit trail**.

---

# 14. There is a particularly important problem with your percentile calculations

Look at some of the industry/peer percentile data.

For example, the same benchmark values appear repeatedly:

```text
industry median = 0.416447011...
peer median = 0.416447011...
```

across many companies.

That suggests your benchmark calculation may be using a **global fallback value** in situations where the peer/industry group is too small or missing.

That can be legitimate, but it needs to be explicit.

Otherwise we get the illusion of:

> "industry-relative analysis"

when the calculation may actually be using a fallback/global statistic.

I would add:

```text
benchmark_source
```

such as:

```text
INDUSTRY
PEER_GROUP
SECTOR
GLOBAL
NONE
```

and:

```text
benchmark_sample_size
```

Then the user knows whether:

```text
ROIC percentile = 94
```

was based on:

```text
industry n=69
```

or:

```text
fallback global n=1126
```

This is important.

---

# 15. Your factor scores are now becoming more interesting

The CSV contains the raw metrics **and** the factor scores.

That's excellent.

For example:

```text
PLTR

Growth              72.7
Profitability       82.9
Cash                61.7
Balance              61.9
Shareholder          15.3
Stability            41.7
```

This immediately tells us:

> PLTR is fundamentally strong in growth/profitability, but the model is heavily penalizing shareholder quality.

That's a much better research starting point than "PLTR is #24".

However, we need to make sure the **reason for the shareholder-quality score is obvious**.

---

# 16. I would add factor percentiles, not just metric percentiles

You already have:

```text
fundamental_percentile
```

and metric-level:

```text
roic_industry_percentile
roe_industry_percentile
...
```

Add:

```text
growth_percentile
profitability_percentile
cash_generation_percentile
balance_sheet_percentile
shareholder_quality_percentile
stability_percentile
```

Then the stock profile becomes very powerful:

```text
PLTR

Overall             98th percentile

Growth              97th
Profitability       98th
Cash                 94th
Balance              72nd
Shareholder          18th
Stability            42nd
```

That's essentially a **fundamental fingerprint**.

---

# 17. This is the next feature I'd build: "Fundamental Fingerprint"

For every stock:

```text
             Growth
               98
                ▲
                │
Shareholder ◄───┼───► Profitability
    18          │        98
                │
                ▼
          Stability 42
```

You don't necessarily need a graphical radar chart in the pipeline.

Just make the numerical fingerprint available.

Then we can very quickly classify companies as:

### Compounder

```text
Growth       high
Profit       high
Cash         high
Balance      high
Stability    high
```

### Growth-at-any-cost

```text
Growth       high
Profit       high
Cash         low
Shareholder  low
```

### Mature compounder

```text
Growth       medium
Profit       very high
Cash         very high
Stability    high
```

### Turnaround

```text
Growth       improving
Profit       low
Cash         improving
Momentum     high
```

### Value trap

```text
Quality      low
Momentum     negative
```

This is much closer to how an investor thinks.

---

# 18. Your "bad stock" detection is already promising

The new `red_flags` field is one of the most useful additions.

For example:

### BA

```text
NEGATIVE_FCF
HIGH_LEVERAGE
DILUTION
```

### AMLX

```text
NEGATIVE_FCF
DILUTION
COLLAPSING_REVENUE
```

### RCUS

```text
NEGATIVE_FCF
DILUTION
COLLAPSING_REVENUE
```

This is much better than simply saying:

```text
rank = 1099
```

I would now make a **Bad Stock Score** a separate first-class output.

---

# 19. I would create two rankings, not one

This is an important architectural change.

## Ranking A — Quality

```text
quality_rank
```

Answers:

> How fundamentally good is this company?

## Ranking B — Risk

```text
risk_rank
```

Answers:

> How dangerous is this company?

These are not opposites.

For example:

```text
TPR

Quality = very high
Risk    = high
```

That is a useful investment conclusion.

Another:

```text
DUOL

Quality = very high
Risk    = normal
```

Much more attractive.

---

# 20. Then create an "opportunity score"

Eventually:

```text
Opportunity =
Quality
+ Momentum
+ Valuation
- Risk
```

Not yet.

We haven't implemented valuation, and I wouldn't add it until the fundamental system is stable.

But this is the eventual architecture.

---

# 21. The current output already allows a very useful "fast screen"

Once the bugs are fixed, your daily query could be:

### High-quality candidates

```text
fundamental_percentile >= 90
data_quality_score >= 80
red_flag_count == 0
fundamental_momentum > 0
```

### Best-in-class candidates

```text
industry_rank <= 3
industry_count >= 5
fundamental_percentile >= 80
data_quality >= 80
```

### Emerging candidates

```text
fundamental_percentile = 60–90
fundamental_momentum > 80th percentile
quality_trend = IMPROVING
```

### Avoid candidates

```text
fundamental_percentile <= 20
red_flag_count >= 2
fundamental_momentum <= 20th percentile
```

### High-risk quality companies

```text
fundamental_percentile >= 80
AND
red_flag_count >= 1
```

This last category is particularly interesting.

---

# 22. One thing I would change about `red_flags`

Don't make all red flags equal.

Currently:

```text
DILUTION
HIGH_LEVERAGE
NEGATIVE_FCF
COLLAPSING_REVENUE
LOW_DATA_CONFIDENCE
```

are just strings.

Create:

```text
red_flag_severity
```

For example:

```text
LOW
MEDIUM
HIGH
CRITICAL
```

Then:

```text
NEGATIVE_FCF          MEDIUM
DILUTION              MEDIUM
HIGH_LEVERAGE         HIGH
COLLAPSING_REVENUE    HIGH
LOW_DATA_CONFIDENCE   CRITICAL
```

And perhaps:

```text
critical_flag_count
high_flag_count
```

This makes risk much more useful.

---

# 23. One subtle issue: "low debt" isn't always the same as "good balance sheet"

The narrative currently says:

```text
Low debt
```

for some companies.

But the balance-sheet factor combines:

```text
Debt/equity
Net debt/EBITDA
Net debt
Current ratio
```

That's reasonable, but be careful with financial companies.

For banks, for example:

```text
debt/equity
```

is not directly comparable to an industrial company.

This strengthens my earlier recommendation:

> **Sector-specific factor models should eventually be introduced.**

Not immediately, but the architecture should allow:

```text
score_model = general
score_model = bank
score_model = insurance
score_model = REIT
score_model = biotech
```

---

# 24. The current 144-column CSV is becoming too large

This is not a computational problem.

It's a **usability problem**.

You now have:

* ranking
* classifications
* narratives
* raw fundamentals
* factor scores
* industry benchmarks
* peer benchmarks

all in one file.

I would split the output conceptually.

### `ranking_latest.csv`

~30–40 columns:

```text
rank
ticker
company
sector
industry
peer_group

quality_score
quality_percentile
confidence_score

quality_status
risk_status

growth
profitability
cash
balance
shareholder
stability

momentum
quadrant

sector_rank
industry_rank
peer_rank

red_flags
positive_flags
why_good
why_bad
```

### `fundamentals_latest.parquet`

All raw metrics.

### `benchmarks_latest.parquet`

Industry/peer distributions and benchmark data.

This will make downstream analysis much easier.

---

# 25. I would also add a machine-readable `reason_codes`

Don't rely on parsing:

```text
why_good
```

Use:

```text
positive_flags
```

but make it structured.

For example:

```text
positive_flags:
[
    "HIGH_GROWTH",
    "HIGH_PROFITABILITY",
    "HIGH_ROIC",
    "LOW_LEVERAGE"
]
```

and:

```text
red_flags:
[
    "HIGH_LEVERAGE",
    "DILUTION"
]
```

Then a dashboard or Python program can easily filter:

```python
stocks[stocks.red_flags.contains("HIGH_LEVERAGE")]
```

Narrative is for humans.

Reason codes are for programs.

---

# 26. Another improvement: don't duplicate `fcf_growth`

Your `missing_factors` examples frequently contain:

```text
fcf_growth; fcf_growth
```

This suggests the factor dependency list isn't being deduplicated.

It is minor, but it indicates the explainability/dependency layer needs cleanup.

Use:

```python
sorted(set(missing_factors))
```

before exporting.

---

# 27. `latest_fiscal_period` is fixed — good, but add period provenance

This is now much better:

```text
SNDK → FY2026
QLYS → TTM Q2 FY2026
```

But I'd add:

```text
period_type
period_end
filing_date
filing_form
accession_number
```

The user should be able to answer:

> "Exactly which SEC filing generated this number?"

That becomes extremely important when you start trusting the ranking.

---

# 28. A major positive: the output is now becoming auditable

This is actually the strongest aspect of the revision.

You now have:

```text
raw metric
→ metric score
→ factor score
→ composite
→ confidence adjustment
→ percentile
→ status
→ narrative
→ red flag
```

That is the correct direction.

We should preserve this lineage.

The worst thing would be to create a sophisticated ML-style "score" that cannot explain itself.

Your current architecture is much more transparent.

---

# 29. What I would tell Devin to do next

I would **not add valuation yet**.

I would issue the next development sprint as:

### P0 — Fix broken/inconsistent outputs

**1. Fix peer-group mapping**

Requirement:

```text
peer_group_coverage > 95%
```

or pipeline reports failure.

**2. Fix investment-sector classification**

Use an explicit investment taxonomy rather than raw SIC descriptions.

**3. Fix duplicate ticker handling**

Final ranking must have:

```text
unique ticker/security
```

**4. Implement `best_in_sector`**

It is claimed in the revision notes but absent from the CSV.

**5. Fix fundamental momentum**

Populate:

```text
score_change_1q
score_change_1y
quality_trend
fundamental_momentum
quadrant
quadrant_intensity
```

Only when historical data supports it.

---

### P1 — Improve the ranking semantics

Replace:

```text
investment_status
```

with:

```text
quality_status
risk_status
```

Add:

```text
growth_percentile
profitability_percentile
cash_generation_percentile
balance_sheet_percentile
shareholder_quality_percentile
stability_percentile
```

Add:

```text
red_flag_severity
```

and:

```text
benchmark_source
benchmark_sample_size
```

---

### P2 — Build the fast-stock-discovery layer

Create predefined screens:

```text
TOP_QUALITY
BEST_IN_CLASS
QUALITY_IMPROVING
EMERGING_WINNERS
QUALITY_WITH_RISK
VALUE_TRAPS
FUNDAMENTALLY_BROKEN
INSUFFICIENT_DATA
```

This is where the system starts becoming genuinely useful.

---

# 30. The end-state I recommend

Ultimately, I want one stock to look like this:

```text
────────────────────────────────────────
DUOL — Duolingo
────────────────────────────────────────

QUALITY
Overall             99.9 percentile
Sector              99.5 percentile
Industry            99.8 percentile
Peer                99.7 percentile

Growth               95
Profitability        94
Cash Generation      72
Balance Sheet        91
Shareholder Quality  81
Stability            76

MOMENTUM
Fundamental Momentum +18
Quality Trend        IMPROVING

RISK
Data Quality          95
Risk Status           NORMAL
Red Flags             0

CLASSIFICATION
Sector                Technology
Industry              Software
Peer Group            Application Software

SIGNALS
✓ High growth
✓ High profitability
✓ Strong balance sheet
✓ High ROIC
✓ Improving fundamentals

STATUS
★★★★★ EXCELLENT QUALITY
```

And compare that with:

```text
────────────────────────────────────────
TPR — Tapestry
────────────────────────────────────────

QUALITY
Overall              98.7 percentile

Growth                92
Profitability         97
Cash                   72
Balance                35
Shareholder Quality    99
Stability              18

RISK
Data Quality           95
Risk Status             HIGH

Red Flags
🔴 HIGH LEVERAGE

Signals
✓ High profitability
✓ High ROIC
✓ Strong shareholder returns
✓ Strong growth

Warning
⚠ Balance sheet
⚠ Stability

STATUS
★★★★☆ HIGH QUALITY / HIGH RISK
```

That distinction is **far more useful than rank #16 versus rank #2**.

---

## Bottom line

The revision has made **real progress**. In particular:

* `confidence_adjusted_score` is doing its job;
* fiscal-period handling is fixed;
* percentiles and buckets are useful;
* industry ranking is now useful;
* red/positive flags are a very good addition;
* the raw + scored + explained data lineage is becoming strong.

But I would **pause feature expansion** because the latest CSV reveals four issues that need fixing:

> **1. Fundamental momentum/quadrants are completely non-functional.**
> **2. Peer-group classification is 0% mapped.**
> **3. Investment-sector classification contains economically wrong classifications.**
> **4. Duplicate tickers exist in the final ranking.**

Once those are fixed, the next major step should be **not more financial metrics**, but a **Stock Discovery / Screening layer** built on top of the ranking.

That is what will let you answer, in seconds:

* **What are today's 20 highest-quality stocks?**
* **Which companies are the best in their industries?**
* **Which good companies are rapidly improving?**
* **Which apparently good companies have dangerous red flags?**
* **Which stocks look fundamentally broken?**
* **Which former quality companies are deteriorating?**
* **Which companies are high-quality but unusually cheap?** ← valuation comes later.

The last question is where I would ultimately take this system: **Fundamental Quality + Fundamental Momentum + Valuation + Risk**, rather than a single "stock score."
