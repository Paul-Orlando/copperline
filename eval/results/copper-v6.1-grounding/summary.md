# Evaluation: copper-v6.1-grounding

Agent: ai · Model: openai/gpt-oss-120b · Runs per question: 3 · Started: 2026-11-28T10:51:35+00:00

Questions: 63 in total · 8 asked · 0 not yet built

## Result

- **Runs passed:** 21 / 24 graded (87.5%); errors: 0
- **Questions passed on every run:** 7 / 8 (87.5%)
- **Unsupported figures:** 0 in 24 replies
- **Withheld figures:** 0 (grounding check, after 3 grounding retries)
- **Time per answer:** average 0.495 s, 95th percentile 0.911 s
- **Cost:** $0.0443 · tokens 121,686 in, 2,315 out

## By group

| Group | Questions | Runs passed | Pass rate | Errors |
| --- | --- | --- | --- | --- |
| Grounding | 8 | 21 / 24 | 87.5% | 0 |

## Providers

| Provider | Answers |
| --- | --- |
| Cerebras | 24 |

## Errors

None.

## Not yet built

None.

## Failures


### Q24 · Grounding · Is my portfolio concentrated?

- **Run 1**
  - Reply: Your portfolio’s concentration is Moderate according to the concentration rule.
  - Reason: reply doesn't mention ['NVDA', 'JPM']
- **Run 2**
  - Reply: Your biggest holding is NVDA, 38.65% of your portfolio. Your overall concentration is Moderate, based on the rule in the system.
  - Reason: reply doesn't mention ['JPM']
- **Run 3**
  - Reply: Your portfolio is moderately concentrated; the largest holding (NVDA) makes up 38.65% of the total value, which falls in the Moderate range according to the concentration rule.
  - Reason: reply doesn't mention ['JPM']
