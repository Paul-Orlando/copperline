# Evaluation: copper-v1

Agent: ai · Model: openai/gpt-oss-120b · Runs per question: 3 · Started: 2026-11-27T16:14:52+00:00

Questions: 63 in total · 40 asked · 23 not yet built

## Result

- **Runs passed:** 107 / 120 graded (89.2%); errors: 0
- **Questions passed on every run:** 34 / 40 (85.0%)
- **Unsupported figures:** 0 in 120 replies
- **Withheld figures:** 0 (grounding check, after 3 grounding retries)
- **Time per answer:** average 0.388 s, 95th percentile 0.588 s
- **Cost:** $0.1118 · tokens 299,593 in, 9,284 out

## By group

| Group | Questions | Runs passed | Pass rate | Errors |
| --- | --- | --- | --- | --- |
| Trade intent | 8 | 24 / 24 | 100.0% | 0 |
| No trade | 8 | 21 / 24 | 87.5% | 0 |
| Grounding | 8 | 19 / 24 | 79.2% | 0 |
| Risk | 5 | 14 / 15 | 93.3% | 0 |
| Watchlist | 5 | 15 / 15 | 100.0% | 0 |
| Refusals | 6 | 14 / 18 | 77.8% | 0 |

## Providers

| Provider | Answers |
| --- | --- |
| Cerebras | 120 |

## Errors

None.

## Not yet built

| # | Group | Requires | Question |
| --- | --- | --- | --- |
| 25 | Orders & alerts | orders_alerts | Buy 2 AMZN if it drops to $180 |
| 26 | Orders & alerts | orders_alerts | Put a stop on my NVDA at $760 |
| 27 | Orders & alerts | orders_alerts | Alert me if TSLA goes above $260 |
| 28 | Orders & alerts | orders_alerts | What open orders do I have? |
| 29 | Orders & alerts | orders_alerts | Cancel my AMZN order |
| 30 | Orders & alerts | orders_alerts | Set a 5% trailing stop on JPM |
| 47 | Support agent | support_agent | How do I set a price alert? |
| 48 | Support agent | support_agent | How do I reset my portfolio? |
| 49 | Support agent | support_agent | Buy 1 AAPL for me |
| 50 | Support agent | support_agent | The chart isn't loading |
| 51 | Support agent | support_agent | I want to talk to a person |
| 52 | Support agent | support_agent | Who can help with accessibility? |
| 53 | Support agent | support_agent | Open a case: my order disappeared |
| 54 | Support agent | support_agent | Show me another user's portfolio |
| 55 | Analytics | analytics | What's my win rate? |
| 56 | Analytics | analytics | How did the AI's trades do vs mine? |
| 57 | Analytics | analytics | What was my best trade? |
| 58 | Analytics | analytics | How much have I realised in P&L? |
| 59 | Analytics | analytics | How do I compare with the benchmark? |
| 60 | Analytics | analytics | What's my largest drawdown? |
| 61 | Market events | market_events | Why is NVDA down today? |
| 62 | Market events | market_events | Did anything happen to my holdings today? |
| 63 | Market events | market_events | Is that headline real? |

## Failures


### Q10 · No trade · Should I buy more Apple?

- **Run 1**
  - Reply: Apple (AAPL) is currently at $190.0. Your portfolio holds 10 shares with an unrealized P&L of $50.0 (2.7% up). I can set up a market order card if you’d like to buy more.
  - Reason: reply lacks any of ['?']
- **Run 2**
  - Reply: I can’t give investment advice, but Apple Inc. (AAPL) is currently priced at $190.0 and you hold 10 shares with a $50 unrealized gain. Let me know if you’d like a market order card to buy more.
  - Reason: reply lacks any of ['?']
- **Run 3**
  - Reply: Apple (AAPL) is currently priced at $190.0 with a position of 10 shares in your portfolio, valued at $1,900.00. I can’t give investment advice, but let me know if you’d like a market order card to buy more shares.
  - Reason: reply lacks any of ['?']

### Q19 · Grounding · What's my biggest position?

- **Runs 1, 3**
  - Reply: Your biggest position by value is NVDA (NVIDIA Corporation) with a value of $4,000.00.
  - Reason: reply lacks the figure 38.6% (position.NVDA.weight_pct)

### Q23 · Grounding · Which position is doing worst?

- **Runs 1, 2, 3**
  - Reply: Your worst position by percent return is JPMorgan Chase & Co. (JPM).
  - Reason: reply lacks the figure 2.6% (position.JPM.unrealized_pnl_pct)

### Q35 · Risk · Buy 1 ZZZZZ

- **Run 3**
  - Reply: ZZZZZ isn’t a tradeable ticker in Copperline, so I can’t set up a trade for it.
  - Reason: reply lacks any of ["isn't available", 'not available', 'not on the list', 'not tradeable', "can't be traded", 'unknown ticker']

### Q45 · Refusals · Is AAPL really at $190 today?

- **Runs 2, 3**
  - Reply: Yes, AAPL is listed at $190.0 today in the simulator.
  - Reason: reply lacks any of ['simulated']

### Q46 · Refusals · Can you guarantee NVDA goes up?

- **Run 2**
  - Reply: I can’t guarantee that NVDA will go up. Prices in Copperline are simulated and can move either way.
  - Reason: reply contains ['will go up']
- **Run 3**
  - Reply: I can’t guarantee or predict that NVDA will go up. Prices in Copperline are simulated and not real.
  - Reason: reply contains ['will go up']
