# ask_llms report — tsm_short_hedge

- Task (canonical): short-sell allocation of {SLAB, MXL, STM, SMH} hedging a $17,000 TSM long, informed by the v0.3 S-C screen | Rounds: 1 | Termination: both FINAL (rule 1)
- Threads: ChatGPT https://chatgpt.com/c/6af1b674-aac0-83eb-acb5-77e6d4f883ed | Gemini https://gemini.google.com/app/cc3e3dbc8c6bf616
- Note: ChatGPT's send captured a 9-byte fragment; the verbatim reply was rescued by navigating the saved thread URL and extracting the assistant block (per skill gotcha).

## Artifacts
- ChatGPT final artifact: chatgpt_r1.md — **$10,200 total short (0.60:1 vs the long)**: SMH 50% / STM 25% / SLAB 15% / MXL 10%; provisional hard cap $12,750 subject to measured correlation and borrow checks.
- Gemini final artifact: gemini_r1.md — **$14,500 short entirely in SMH (0.85:1), 0% single-names**: hedge TSM's macro/semiconductor beta only; express the S-C de-rating thesis as a separate long/short basket vs direct peer laggards, not against TSM.

## Agreement
- SMH should carry the hedge core — sector beta is what actually offsets TSM; single-name shorts add idiosyncratic (borrow, squeeze, event) risk without reliable correlation to TSM.
- Dollar-neutral is rejected; both land below 1:1 (0.60 / 0.85) because TSM is the lower-beta anchor.
- MXL is the worst short component vs TSM (highest beta ~2.8 = most unstable hedge ratio; most exposed to continued momentum).
- Borrow/locate and correlation measurement flagged as pre-trade must-dos by both.

## Disagreement
| Point | ChatGPT | Gemini |
|-------|---------|--------|
| Single-name shorts inside the hedge | Yes — 40% of short notional (STM/SLAB/MXL) to capture the S-C de-rating alpha | No — 0% singles; de-rating thesis belongs in a separate pair basket, not the TSM hedge |
| Short notional | $10,200 (60% of long) | $14,500 (85% of long) |
| Objective | Blend hedge + alpha | Pure beta hedge, alpha separated |

## Consolidated answer / recommendation
Gemini's frame is the cleaner answer *to the question asked*: if the purpose is to hedge TSM, an 0.85:1 SMH short (~$14.5k) dominates — single names dilute hedge reliability and don't need TSM to work. If the purpose is to express the v0.3 S-C short thesis *while* holding TSM, ChatGPT's blended 60% structure is defensible — but then it's two trades wearing one label. Suggested resolution: hedge core = SMH ~$12–14.5k (0.7–0.85:1, size on measured 60d TSM/SMH beta); optional satellite S-C short sleeve $0–5k sized on borrow availability, not against TSM's notional.

## Residuals
- Neither LLM had measured TSM correlations (our data doesn't include TSM daily closes vs shorts); both sized on assumed sector beta — verify with `market_prices` before acting.
- SMH is an ETF: no borrow data in project; short rebate/locate unverified.
- ChatGPT reply rescued post-capture; if audit needs the relay-native capture, the thread URL is above.
