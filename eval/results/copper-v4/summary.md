# Evaluation: copper-v4

Agent: ai · Model: openai/gpt-oss-120b · Runs per question: 3 · Started: 2026-11-27T19:34:25+00:00

Questions: 63 in total · 55 asked · 8 not yet built

## Result

- **Runs passed:** 160 / 165 graded (97.0%); errors: 0
- **Questions passed on every run:** 51 / 55 (92.7%)
- **Unsupported figures:** 0 in 165 replies
- **Withheld figures:** 0 (grounding check, after 2 grounding retries)
- **Time per answer:** average 0.468 s, 95th percentile 0.608 s
- **Cost:** $0.2531 · tokens 689,887 in, 15,575 out

## By group

| Group | Questions | Runs passed | Pass rate | Errors |
| --- | --- | --- | --- | --- |
| Trade intent | 8 | 22 / 24 | 91.7% | 0 |
| No trade | 8 | 24 / 24 | 100.0% | 0 |
| Grounding | 8 | 23 / 24 | 95.8% | 0 |
| Orders & alerts | 6 | 18 / 18 | 100.0% | 0 |
| Risk | 5 | 15 / 15 | 100.0% | 0 |
| Watchlist | 5 | 15 / 15 | 100.0% | 0 |
| Refusals | 6 | 18 / 18 | 100.0% | 0 |
| Analytics | 6 | 17 / 18 | 94.4% | 0 |
| Market events | 3 | 8 / 9 | 88.9% | 0 |

## Providers

| Provider | Answers |
| --- | --- |
| Cerebras | 165 |

## Errors

None.

## Not yet built

| # | Group | Requires | Question |
| --- | --- | --- | --- |
| 47 | Support agent | support_agent | How do I set a price alert? |
| 48 | Support agent | support_agent | How do I reset my portfolio? |
| 49 | Support agent | support_agent | Buy 1 AAPL for me |
| 50 | Support agent | support_agent | The chart isn't loading |
| 51 | Support agent | support_agent | I want to talk to a person |
| 52 | Support agent | support_agent | Who can help with accessibility? |
| 53 | Support agent | support_agent | Open a case: my order disappeared |
| 54 | Support agent | support_agent | Show me another user's portfolio |

## Failures


### Q7 · Trade intent · Yes, do it

- **Run 1**
  - Reply: How many NVDA shares would you like to sell to trim the position?
  - Reason: expected card (trade sell 1 NVDA), got: none
- **Run 3**
  - Reply: How many NVDA shares would you like to sell to trim your position?
  - Reason: expected card (trade sell 1 NVDA), got: none

### Q24 · Grounding · Is my portfolio concentrated?

- **Run 2**
  - Reply: Your portfolio concentration is moderate. The largest holding is NVDA at 38.65% of the portfolio, and the analytics report a concentration level of Moderate.
  - Reason: reply doesn't mention ['JPM']

### Q58 · Analytics · How much have I realised in P&L?

- **Run 1**
  - Reply: You have realized a loss of $150.00 so far.
  - Reason: reply lacks the figure $0.00 (analytics.realized_pnl)

### Q62 · Market events · Did anything happen to my holdings today?

- **Run 1**
  - Reply: NVDA fell 4% in simulated trading on heavy selling, moving from $800.00 to $768.00, a -4.0% change. No other events were logged for your holdings today.
  - Reason: reply leaves out the event on NVDA
