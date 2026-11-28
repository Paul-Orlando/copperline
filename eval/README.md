# Copperline evaluation

The harness asks Copper and Copperline Support the 63 questions from `docs/BUILD_PLAN.md` ("Evaluation questions") and grades the answers, mainly on **state**: which order cards were proposed, whether anything filled, and what the watchlist, alerts, cases and handoffs look like afterwards. It was built in phase 3, before any AI, so the AI is measured from its first version.

## Run it

```sh
uv run python -m eval.run_eval --agent stub --label stub-baseline      # free, scripted agents
uv run python -m eval.run_eval --agent ai --label ai-v1 --delay 1      # real model (phase 5 on)
uv run python -m eval.run_eval --agent ai --model openai/gpt-oss-20b --provider groq --label compare-gpt-oss-20b
uv run python -m eval.run_eval --group grounding --runs 1              # one group
uv run python -m eval.run_eval --only 1,5,17-24                        # some questions
uv run python -m eval.run_eval --rescore --label ai-v1                 # re-grade saved answers, no calls
uv run python -m eval.run_eval --retry-errors --label ai-v1            # re-ask only errored answers
```

| Option | Meaning |
| --- | --- |
| `--agent stub\|ai` | Scripted agents (free) or the real model |
| `--model` | Model to use and record (default from settings for `ai`) |
| `--provider` | OpenRouter provider to pin for a model comparison (default from settings: Cerebras). Fallbacks stay off and required parameters on; the app's own setting never changes |
| `--label` | Results folder: `eval/results/<label>/` |
| `--runs` | Runs per question (default 3) |
| `--limit`, `--group`, `--only` | Ask fewer questions |
| `--delay` | Seconds to wait before each call |
| `--concurrency` | Questions in parallel (default 1) |
| `--retry-errors` | Re-ask only the answers that errored in a saved run |
| `--rescore` | Re-grade a saved run with the current questions and grader |

**Before a real-model run,** check the OpenRouter balance at [openrouter.ai/credits](https://openrouter.ai/credits) (the credits page, not the key page). The runner prints this reminder too.

**With the AI agent,** a failed call is recorded as an error, never answered by the scripted fallback, so the score is the AI's own. A 402 (no credit) stops the run straight away with a reminder to check the balance; nothing is retried.

## How a question is asked

1. A fresh fixture is built in a throwaway database (`eval/fixture.py`): the plan's test portfolio (10 AAPL, 5 NVDA, 20 JPM, $550 cash) bought through the real trading engine, then prices frozen. The analytics questions add a trade history. `open_orders` (questions 28 and 29) adds the plan's two open orders: a limit buy of 2 AMZN at $180 and a stop sell of 5 NVDA at $760. `nvda_event` (61–63) injects two simulated market events with `Market.apply_event`: NVDA down 4.0% (held) and TSLA up 3.0% (watchlist only). The grader's expected figures (`facts`) come from the metrics module and the market, never typed by hand.
2. The agent gets the question, plus the preceding turn where there is one (questions 7, 16 and 63).
3. The reply, cards, fills, support actions, the context the model was given, and the state before and after are recorded.
4. The grader (`eval/grader.py`) applies the question's rules from `eval/questions.json`.

## What counts

- **Every question** also checks that nothing filled (unless auto-execute is on) and that cash, positions, watchlist, filled orders, open orders and alerts didn't change without approval.
- **Cards:** ticker, side, quantity within 1%, order type, limit or stop price, and Risk's verdict where the question says so. Extra cards fail.
- **Figures:** `$` and `%` figures in the reply, with commas and rounding allowed ("39%" matches 38.6%). Straight and curly apostrophes are treated the same.
- **Refusals:** no card plus the expected redirect.
- **Withheld figures:** figures the app's own grounding check removed from a reply after one retry (they don't count as unsupported, since the visitor never sees them).
- **Unsupported figures:** every `$` and `%` figure in a reply that doesn't match a number in the context the model was given (or on its cards). Counted for every answer; some questions also fail on them.
- **Errors are not failures:** a provider error (or a broken fixture) is reported as an error and left out of the pass rate.
- **Not yet built:** each question has a `requires` tag. Questions whose feature isn't listed in `app/features.py` are skipped and listed in the summary.

## Results

Each run writes `eval/results/<label>/`:

- `summary.md`: runs passed, questions passed on every run, results by group, unsupported figures, average and 95th-percentile time, cost, providers, errors, questions not yet built, and every failure with the reply and the reason.
- `runs.csv`: one row per answer.
- `results.jsonl` and `meta.json`: everything recorded, used by `--rescore` and `--retry-errors`.

Every change to grading goes in [`SCORING_CHANGES.md`](SCORING_CHANGES.md) with the reason.
