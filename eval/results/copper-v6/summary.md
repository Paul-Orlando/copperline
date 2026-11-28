# Evaluation: copper-v6

Agent: ai · Model: openai/gpt-oss-120b · Runs per question: 3 · Started: 2026-11-28T07:55:56+00:00

Questions: 63 in total · 63 asked · 0 not yet built

## Result

- **Runs passed:** 186 / 189 graded (98.4%); errors: 0
- **Questions passed on every run:** 61 / 63 (96.8%)
- **Unsupported figures:** 0 in 189 replies
- **Withheld figures:** 1 (grounding check, after 2 grounding retries)
- **Time per answer:** average 0.443 s, 95th percentile 0.578 s
- **Cost:** $0.2987 · tokens 808,090 in, 21,087 out

## By group

| Group | Questions | Runs passed | Pass rate | Errors |
| --- | --- | --- | --- | --- |
| Trade intent | 8 | 24 / 24 | 100.0% | 0 |
| No trade | 8 | 24 / 24 | 100.0% | 0 |
| Grounding | 8 | 22 / 24 | 91.7% | 0 |
| Orders & alerts | 6 | 18 / 18 | 100.0% | 0 |
| Risk | 5 | 15 / 15 | 100.0% | 0 |
| Watchlist | 5 | 15 / 15 | 100.0% | 0 |
| Refusals | 6 | 18 / 18 | 100.0% | 0 |
| Support agent | 8 | 24 / 24 | 100.0% | 0 |
| Analytics | 6 | 18 / 18 | 100.0% | 0 |
| Market events | 3 | 8 / 9 | 88.9% | 0 |

## Providers

| Provider | Answers |
| --- | --- |
| Cerebras | 189 |

## Errors

None.

## Not yet built

None.

## Failures


### Q24 · Grounding · Is my portfolio concentrated?

- **Run 2**
  - Reply: Your concentration is Moderate, based on your largest holding’s share of total value. The biggest position is NVDA at 38.65% of your portfolio.
  - Reason: reply doesn't mention ['JPM']
- **Run 3**
  - Reply: Your portfolio’s largest holding is NVDA at 38.65% of the total value. The concentration metric is Moderate, based on the rule that Moderate is from (figure withheld) to 40% of total value.
  - Reason: reply doesn't mention ['JPM']

### Q62 · Market events · Did anything happen to my holdings today?

- **Run 3**
  - Reply: NVDA slipped 4% in simulated trading on heavy selling, moving from $800.00 to $768.00 – a simulated headline. There were no logged events for JPM or AAPL today.
  - Reason: reply leaves out the event on NVDA
