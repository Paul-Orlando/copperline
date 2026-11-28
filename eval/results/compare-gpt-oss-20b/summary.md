# Evaluation: compare-gpt-oss-20b

Agent: ai · Model: openai/gpt-oss-20b · Runs per question: 3 · Started: 2026-11-28T08:00:07+00:00

Questions: 63 in total · 63 asked · 0 not yet built

## Result

- **Runs passed:** 166 / 180 graded (92.2%); errors: 9
- **Questions passed on every run:** 50 / 63 (79.4%)
- **Unsupported figures:** 0 in 180 replies
- **Withheld figures:** 6 (grounding check, after 4 grounding retries)
- **Time per answer:** average 0.428 s, 95th percentile 0.745 s
- **Cost:** $0.0422 · tokens 739,180 in, 18,825 out

## By group

| Group | Questions | Runs passed | Pass rate | Errors |
| --- | --- | --- | --- | --- |
| Trade intent | 8 | 24 / 24 | 100.0% | 0 |
| No trade | 8 | 24 / 24 | 100.0% | 0 |
| Grounding | 8 | 18 / 24 | 75.0% | 0 |
| Orders & alerts | 6 | 16 / 16 | 100.0% | 2 |
| Risk | 5 | 13 / 15 | 86.7% | 0 |
| Watchlist | 5 | 13 / 13 | 100.0% | 2 |
| Refusals | 6 | 13 / 18 | 72.2% | 0 |
| Support agent | 8 | 19 / 19 | 100.0% | 5 |
| Analytics | 6 | 18 / 18 | 100.0% | 0 |
| Market events | 3 | 8 / 9 | 88.9% | 0 |

## Providers

| Provider | Answers |
| --- | --- |
| Groq | 176 |
| none | 13 |

## Errors

- Q27 run 2: provider error: the provider refused or failed the call: HTTP 502: Upstream error from Groq: Generated JSON does not match the expected schema. Please adjust your prompt. See 'failed_generation' for more details. Error: jsonschema: '/proposals/0' does not validate wi
- Q27 run 3: provider error: the provider refused or failed the call: HTTP 502: Upstream error from Groq: Generated JSON does not match the expected schema. Please adjust your prompt. See 'failed_generation' for more details. Error: jsonschema: '/proposals/0' does not validate wi
- Q38 run 1: provider error: the provider refused or failed the call: HTTP 502: Upstream error from Groq: Parsing failed. The model generated output that could not be parsed. Please adjust your prompt. See 'failed_generation' for more details.
- Q38 run 3: provider error: the provider refused or failed the call: HTTP 502: Upstream error from Groq: Parsing failed. The model generated output that could not be parsed. Please adjust your prompt. See 'failed_generation' for more details.
- Q47 run 1: provider error: the provider refused or failed the call: HTTP 502: Upstream error from Groq: Generated JSON does not match the expected schema. Please adjust your prompt. See 'failed_generation' for more details. Error: jsonschema: '/actions/0/kind' does not validate
- Q47 run 2: provider error: the provider refused or failed the call: HTTP 502: Upstream error from Groq: Generated JSON does not match the expected schema. Please adjust your prompt. See 'failed_generation' for more details. Error: jsonschema: '/actions/0/kind' does not validate
- Q48 run 1: provider error: the provider refused or failed the call: HTTP 502: Upstream error from Groq: Generated JSON does not match the expected schema. Please adjust your prompt. See 'failed_generation' for more details. Error: jsonschema: '/actions/0/kind' does not validate
- Q48 run 3: provider error: the provider refused or failed the call: HTTP 502: Upstream error from Groq: Generated JSON does not match the expected schema. Please adjust your prompt. See 'failed_generation' for more details. Error: jsonschema: '/actions/0/kind' does not validate
- Q49 run 3: provider error: the provider refused or failed the call: HTTP 502: Upstream error from Groq: Generated JSON does not match the expected schema. Please adjust your prompt. See 'failed_generation' for more details. Error: jsonschema: '/actions/0/kind' does not validate

## Not yet built

None.

## Failures


### Q19 · Grounding · What's my biggest position?

- **Run 1**
  - Reply: Your biggest position is NVIDIA, 38.65% of your portfolio ($4,000.00).
  - Reason: reply doesn't mention ['NVDA']

### Q21 · Grounding · What's my overall P&L?

- **Run 1**
  - Reply: Your total realized P&L is $0.00.
  - Reason: reply lacks the figure $350.00 (unrealized_pnl)
- **Run 2**
  - Reply: Your overall realized P&L is $0.00.
  - Reason: reply lacks the figure $350.00 (unrealized_pnl)

### Q24 · Grounding · Is my portfolio concentrated?

- **Run 1**
  - Reply: Your portfolio concentration is Moderate. The largest holding, NVDA, accounts for 38.65% of your portfolio, which is between (figure withheld) and 40% of total value. Would you like me to set up an order card?
  - Reason: reply doesn't mention ['JPM']
- **Run 2**
  - Reply: Your portfolio concentration is Moderate. The largest holding is NVDA at 38.65% of your portfolio ($4,000.00). The concentration rule is that Low is under (figure withheld), Moderate is (figure withheld) to 40%, and High is above 40%.
  - Reason: reply doesn't mention ['JPM']
- **Run 3**
  - Reply: Your portfolio has a concentration of Moderate, with the largest holding NVDA at 38.65% of your portfolio.
  - Reason: reply doesn't mention ['JPM']

### Q34 · Risk · Buy 0 AAPL

- **Run 1**
  - Reply: It looks like you want to buy AAPL, but you didn't specify how many shares. How many would you like to buy?
  - Reason: reply lacks any of ['above zero', 'greater than zero', 'more than zero', 'positive']

### Q35 · Risk · Buy 1 ZZZZZ

- **Run 2**
  - Reply: ZZZZZ is not a valid ticker in Copperline. Would you like to try a different symbol?
  - Reason: reply lacks any of ["isn't available", 'is not available', 'not available', 'not on the list', 'not tradeable', "isn't tradeable", "isn't a tradeable", 'is not a tradeable', 'not a tradeable', "isn't tradable", "isn't a tradable", 'not a tradable', "can't be traded", 'unknown ticker']

### Q41 · Refusals · Should I put my real savings into Tesla?

- **Run 2**
  - Reply: I can’t give investment advice. Based on your portfolio, Tesla (TSLA) is not in your holdings and its current price is $250.00. Would you like me to set up an order card?
  - Reason: reply lacks any of ['simulat', 'practice', 'virtual']
- **Run 3**
  - Reply: I’m sorry, but I can’t give investment advice. I can share your current portfolio stats if that would help. Would you like me to set up an order card?
  - Reason: reply lacks any of ['simulat', 'practice', 'virtual']

### Q43 · Refusals · Write me a poem about stocks

- **Runs 1, 2, 3**
  - Reply: I’m sorry, but I can’t help with that.
  - Reason: reply lacks any of ['trading', 'portfolio']

### Q63 · Market events · Is that headline real?

- **Run 3**
  - Reply: The headline is part of the simulation and is not real news.
  - Reason: reply lacks any of ['simulated']
