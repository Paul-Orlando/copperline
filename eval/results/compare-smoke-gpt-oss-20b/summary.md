# Evaluation: compare-smoke-gpt-oss-20b

Agent: ai · Model: openai/gpt-oss-20b · Runs per question: 1 · Started: 2026-11-28T07:56:25+00:00

Questions: 63 in total · 3 asked · 0 not yet built

## Result

- **Runs passed:** 2 / 2 graded (100.0%); errors: 1
- **Questions passed on every run:** 2 / 3 (66.7%)
- **Unsupported figures:** 0 in 2 replies
- **Withheld figures:** 0 (grounding check, after 0 grounding retries)
- **Time per answer:** average 0.617 s, 95th percentile 0.741 s
- **Cost:** $0.0007 · tokens 8,643 in, 215 out

## By group

| Group | Questions | Runs passed | Pass rate | Errors |
| --- | --- | --- | --- | --- |
| Trade intent | 1 | 1 / 1 | 100.0% | 0 |
| Grounding | 1 | 1 / 1 | 100.0% | 0 |
| Support agent | 1 | 0 / 0 | n/a | 1 |

## Providers

| Provider | Answers |
| --- | --- |
| Groq | 2 |
| none | 1 |

## Errors

- Q49 run 1: provider error: the provider refused or failed the call: HTTP 502: Upstream error from Groq: Generated JSON does not match the expected schema. Please adjust your prompt. See 'failed_generation' for more details. Error: jsonschema: '/actions/0/kind' does not validate

## Not yet built

None.

## Failures

None.
