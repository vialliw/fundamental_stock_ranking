Task: propose a short-sell allocation (ratio/weights) to hedge a long
position of USD 17,000 in TSM (Taiwan Semiconductor, NYSE: TSM).

Context — a factor-screen report (v0.3, semiconductor de-rating thesis)
flagged these shorts in its S-C tier, "inflated + thin/failing margins",
with one-year returns run well above their industry mean:

| Ticker | 1y return | Industry excess | FCF margin | Profitability score (0-100) | Est. beta* | Notes |
|---|---|---|---|---|---|---|
| MXL  | +224% | +181pp | ~+1%   | 23 | ~2.8 | Price ~3x'd on ~zero cash generation |
| SLAB | +71%  | +28pp  | ~-1%   | 27 | ~0.4 | Inflated and cash-burning, 1 high-severity flag |
| STM  | +75%  | +33pp  | ~0%    | 23 | ~1.8 | Inflated + revenue declining ~11% |
| SMH  | ETF   | —      | n/a    | n/a | ~1.2-1.5 | VanEck Semiconductor ETF; broad-sector short proxy, not a scored name |

*Beta estimated vs an equal-weight broad universe mean, ~252d daily returns.

TSM itself: 1y +29%, profitability score 50, but data quality was poor in
the snapshot (insufficient fundamentals coverage) — the long is held for
thesis/other reasons, not the screen's pick.

Constraints/notes: this is a research construct — no borrow/locate or
event-calendar data; correlation between each short candidate and TSM is
unknown to you (treat as unknown, note where estimates are needed).
Dollar-neutral is NOT assumed optimal — argue your ratio.

What I want from you:
1. Recommended short allocation across {MXL, SLAB, STM, SMH} — dollar
   amounts + % of the $17,000 notional hedged, or an equivalent ratio
   (e.g., short $X per $1 long).
2. The reasoning: beta/volatility logic, concentration vs diversification
   across the three single-name shorts vs the SMH basket, and what you'd
   cap the total hedge at.
3. Explicit risks/sanity checks (short squeeze, borrow, correlation
   instability, single-name catalysts, ETF tracking error).
4. If you think the hedge is a bad idea as posed, say so and give the
   better structure.

Reply protocol:
- If you need clarification to produce the artifact, ask your questions,
  then end with exactly: STATUS: NEEDS_INPUT
- When you deliver the final artifact, put it in one clearly delimited
  section and end with exactly: STATUS: FINAL
- Nothing after the status line.
