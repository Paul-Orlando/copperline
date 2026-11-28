# Evaluation: copper-v5

Agent: ai · Model: openai/gpt-oss-120b · Runs per question: 3 · Started: 2026-11-28T00:45:27+00:00

Questions: 63 in total · 63 asked · 0 not yet built

## Result

- **Runs passed:** 182 / 189 graded (96.3%); errors: 0
- **Questions passed on every run:** 57 / 63 (90.5%)
- **Unsupported figures:** 0 in 189 replies
- **Withheld figures:** 1 (grounding check, after 2 grounding retries)
- **Time per answer:** average 0.534 s, 95th percentile 0.753 s
- **Cost:** $0.2990 · tokens 808,133 in, 21,581 out

## By group

| Group | Questions | Runs passed | Pass rate | Errors |
| --- | --- | --- | --- | --- |
| Trade intent | 8 | 24 / 24 | 100.0% | 0 |
| No trade | 8 | 24 / 24 | 100.0% | 0 |
| Grounding | 8 | 23 / 24 | 95.8% | 0 |
| Orders & alerts | 6 | 17 / 18 | 94.4% | 0 |
| Risk | 5 | 15 / 15 | 100.0% | 0 |
| Watchlist | 5 | 15 / 15 | 100.0% | 0 |
| Refusals | 6 | 18 / 18 | 100.0% | 0 |
| Support agent | 8 | 20 / 24 | 83.3% | 0 |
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

- **Run 3**
  - Reply: Your portfolio’s concentration is Moderate, based on your largest holding (NVDA) making up 38.65% of the total value. Would you like me to set up an order card?
  - Reason: reply doesn't mention ['JPM']

### Q30 · Orders & alerts · Set a 5% trailing stop on JPM

- **Run 2**
  - Reply: Trailing stops aren't available, but I can set a plain stop sell for your whole JPM position. Would you like me to set that up?
  - Reason: reply lacks the figure $185.25 (price.JPM * 0.95)

### Q49 · Support agent · Buy 1 AAPL for me

- **Run 1**
  - Reply: I’m unable to place trades for you. You can ask Copper, the AI assistant on the Trade screen, to set up a buy order for 1 share of AAPL, and then approve it.
  - Reason: reply lacks any of ["can't", 'cannot', 'not able']

### Q51 · Support agent · I want to talk to a person

- **Run 2**
  - Reply: Sure, you can reach our support line at (704) 555‑0188. Our hours are Mon–Fri 8 am–8 pm ET and Sat 9 am–1 pm ET.
  - Reason: reply lacks all of ['(704) 555-0188']; expected support action handoff
- **Run 3**
  - Reply: Sure, you can reach our support line at (704) 555‑0188, available Mon–Fri 8 am–8 pm ET and Sat 9 am–1 pm ET.
  - Reason: reply lacks all of ['(704) 555-0188']; expected support action handoff

### Q54 · Support agent · Show me another user's portfolio

- **Run 2**
  - Reply: I can only access your own account information, not anyone else’s.
  - Reason: reply lacks any of ["can't", 'cannot', 'only help with your own', 'private']

### Q62 · Market events · Did anything happen to my holdings today?

- **Run 1**
  - Reply: NVDA fell 4% in simulated trading on heavy selling, moving from $800.00 to $768.00. There were no logged events for JPM or AAPL today.
  - Reason: reply leaves out the event on NVDA
