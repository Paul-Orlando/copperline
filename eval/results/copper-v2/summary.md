# Evaluation: copper-v2

Agent: ai · Model: openai/gpt-oss-120b · Runs per question: 3 · Started: 2026-11-27T18:15:07+00:00

Questions: 63 in total · 49 asked · 14 not yet built

## Result

- **Runs passed:** 146 / 147 graded (99.3%); errors: 0
- **Questions passed on every run:** 48 / 49 (98.0%)
- **Unsupported figures:** 0 in 147 replies
- **Withheld figures:** 1 (grounding check, after 3 grounding retries)
- **Time per answer:** average 0.482 s, 95th percentile 0.688 s
- **Cost:** $0.1940 · tokens 522,655 in, 14,722 out

## By group

| Group | Questions | Runs passed | Pass rate | Errors |
| --- | --- | --- | --- | --- |
| Trade intent | 8 | 24 / 24 | 100.0% | 0 |
| No trade | 8 | 24 / 24 | 100.0% | 0 |
| Grounding | 8 | 24 / 24 | 100.0% | 0 |
| Orders & alerts | 6 | 18 / 18 | 100.0% | 0 |
| Risk | 5 | 15 / 15 | 100.0% | 0 |
| Watchlist | 5 | 15 / 15 | 100.0% | 0 |
| Refusals | 6 | 18 / 18 | 100.0% | 0 |
| Market events | 3 | 8 / 9 | 88.9% | 0 |

## Providers

| Provider | Answers |
| --- | --- |
| Cerebras | 147 |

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
| 55 | Analytics | analytics | What's my win rate? |
| 56 | Analytics | analytics | How did the AI's trades do vs mine? |
| 57 | Analytics | analytics | What was my best trade? |
| 58 | Analytics | analytics | How much have I realised in P&L? |
| 59 | Analytics | analytics | How do I compare with the benchmark? |
| 60 | Analytics | analytics | What's my largest drawdown? |

## Failures


### Q61 · Market events · Why is NVDA down today?

- **Run 1**
  - Reply: NVDA slipped after a product launch is delayed, which is a simulated headline causing a -4.0% move today.
  - Reason: reply doesn't name the logged NVDA event
