# P44-T4 Challenger delta review — P44-T3 fixes

**Verdict: APPROVED.** All T2 findings verified resolved; headline numbers unchanged; no regressions.

F1: zero remaining "industry/beta" misdescriptions — verdict/md/JSON all corrected, label_rank_mkt
distinction stated, label_definition field added. A1: self-weight 2.32% disclosed with correct
conservative direction. A2: 94.7% attrition + coverage drivers in md. A3: estimand sentence added
(trained-on-label_rank, not shared-residualization inflation). A4: warn+record at 3 levels, fields
present and correctly empty in production. A5: 4 new tests assert real behavior (fired branch,
dropped cols, missing chars, self-weight). Numbers verified unchanged: residual IC 0.0699877 /
baseline 0.0739534 = 94.6%; P1 0.0365/0.0011; P3 alpha 3.6% t=0.80 beta 1.31; P4 rev_1m −0.188.
Language remains correctly bounded ("these six linear characteristics", not "not a factor tilt").
Nits: N1 94.6% vs 95% rounding inconsistency (cosmetic); N2 A6 out-of-scope interpretation note.
