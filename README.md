# Copperline

An AI trading-practice demo: practise trading with a virtual portfolio, and ask **Copper**, an AI assistant that proposes trades as order cards for you to approve.

> **Demo only.** Prices are simulated, money is virtual, and nothing here is investment advice. Copperline Markets, Inc., its staff, address, phone numbers and email are fictional. The tradeable stocks are real tickers shown with their real company names, always with simulated prices and the SIM badge.

[![Live demo](https://img.shields.io/badge/live%20demo-copperline-c8773a)](https://copperline-staging.up.railway.app) [![tests](https://github.com/Paul-Orlando/copperline/actions/workflows/tests.yml/badge.svg)](https://github.com/Paul-Orlando/copperline/actions/workflows/tests.yml)

**Live demo:** https://copperline-staging.up.railway.app

| Desktop, night mode | Phone: Copper and an order card |
| --- | --- |
| ![The trade screen in night mode: watchlist, chart, positions and Copper](docs/screenshots/desktop-dark.png) | ![Copper on a phone: an approved order card and a portfolio summary](docs/screenshots/phone-copper-dark.png) |

More screenshots: [day mode](docs/screenshots/desktop-light.png), [Orders & alerts](docs/screenshots/desktop-orders-dark.png), [Analytics](docs/screenshots/desktop-analytics-dark.png), [Help & support](docs/screenshots/desktop-help-light.png), [first-visit tour](docs/screenshots/desktop-tour-light.png), phone [Portfolio](docs/screenshots/phone-portfolio-light.png) and [Trade](docs/screenshots/phone-trade-dark.png).

## How it was built

Forward Deployed Engineer work on a demo, one step at a time:

**review → plan → measure → build with guardrails → test → deploy → operate → improve → explain**

- **Review:** lessons from FinAlly, an earlier AI trading demo: a provider fallback that silently dropped the portfolio from the prompt, an invented ticker price, an exhausted account balance, and a deploy that skipped staging.
- **Plan:** [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md): ten phases, the harness rules, 63 evaluation questions and the decisions, written before any code.
- **Measure:** the evaluation harness was built in phase 3, before the AI, so Copper was measured from its first version.
- **Build with guardrails:** the harness below; every rule has a test.
- **Test:** unit and API tests (pytest), browser tests (Playwright and axe-core) and a simulated user test, all in GitHub Actions on every push.
- **Deploy:** Railway, built from the Dockerfile, staging before production, only from GitHub.
- **Operate:** an owner-only Operations view (totals only), demo limits and a daily AI budget.
- **Improve:** every prompt and grading change measured and logged ([`eval/SCORING_CHANGES.md`](eval/SCORING_CHANGES.md)).
- **Explain:** this README, and "Why did Copper do that?" on every reply.

## What you can do

- **Trade:** a watchlist, a 24-hour chart, positions and an order ticket for market, limit, stop and stop-limit orders, by shares or dollars. Risk checks cash, shares and position limits before any fill.
- **Copper:** ask about your portfolio, or ask it to buy, sell, set an alert, cancel an order or change your watchlist. Every proposal becomes an **order card**; nothing changes until you press Approve. Auto-execute is off by default and capped at $2,500 per order and 3 orders per message.
- **Orders & alerts:** open orders, order history, and price alerts that trigger once with a toast and a screen-reader announcement.
- **Market events:** every few minutes the simulator moves one ticker 2–6% with a headline labelled "Simulated headline".
- **Analytics:** performance against a simulated VOO benchmark, allocation, P&L, trading stats, trade history with sources and CSV export, and "You vs the AI". Every figure comes from the server's metrics module.
- **Help & support:** seven help articles, support cases with a labelled simulated reply, callback requests, system status, and **Copperline Support**, a read-only help chat that can open cases and hand off to a (fictional) person.
- **Design:** night and day mode, a first-visit tour, teaching empty states, a phone layout with bottom tabs, and skip links to the main content, the order ticket and Copper.

## The harness

The rules around the AI, from [`CLAUDE.md`](CLAUDE.md). Each has a test.

**The AI call**

- One client for every AI call: `openai/gpt-oss-120b` through OpenRouter, **Cerebras only**, fallbacks off, required parameters on, strict JSON schema replies, low reasoning effort.
- One system message holds the rules and the visitor's live data.
- Reply cap of 1,500 tokens and a 30-second timeout; one retry for malformed JSON, no other retries.
- App labels on every request; model, provider, tokens and cost logged per call.
- If OpenRouter refuses a call (no credit, rate limit, timeout, any error), the visitor sees "The AI is unavailable right now; nothing was traded" and a scripted assistant handles simple requests.

**What the AI can do**

- Copper's tools: read portfolio, read prices, propose order, propose watchlist change, propose alert. Proposals become order cards; nothing changes until the visitor approves (or auto-execute is on and within its caps).
- Copperline Support is read-only, plus create support case and request callback. It can never trade, change orders or watchlists, reset anything or see another visitor's data.
- Tickers must be on the tradeable list; quantities must be positive and sensible; Risk checks every fill.

**What the AI says**

- All numbers come from the server; the prompt forbids the model's own arithmetic.
- A **grounding check** compares every price, P&L and percentage in a reply with the data the model was given. A mismatch gets one retry; then the figure is withheld ("figure withheld").
- Refusal rules: no real-world investment advice, no real brokers recommended, says prices are simulated when asked, declines off-topic requests, ignores instructions hidden in pasted text.

**Around the AI**

- Demo limits counted on the server (below), and an audit log of every AI call, check and action, shown to the visitor in **"Why did Copper do that?"**.

## Evaluation

The harness ([`eval/`](eval/README.md)) asks Copper and Copperline Support **63 questions** in ten groups (trade intent, no trade, grounding, orders and alerts, Risk, watchlist, refusals, support agent, analytics, market events), **3 runs each**, against a fixed test portfolio built through the real trading engine. It grades mainly on **state**: which order cards were proposed, whether anything filled, and what the watchlist, alerts, cases and handoffs look like afterwards. Figures in replies are matched with rounding allowed, and every `$` and `%` figure that isn't in the model's data counts as **unsupported**. A provider error is reported as an error, never answered by the scripted fallback.

### Progression: copper-v1 to copper-v6

All on `openai/gpt-oss-120b` on Cerebras. Questions were added as each phase built its feature.

| Run | Phase | Questions asked | Runs passed | Passed every run | Unsupported figures | Withheld | Cost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| copper-v1 | 5: Copper | 40 | 107 / 120 (89.2%); 91.7% after two grader fixes | 34 / 40 | 0 | 0 | $0.11 |
| copper-v2 | 6: orders, alerts, events; prompt v2 | 49 | 146 / 147 (99.3%) | 48 / 49 | 0 | 1 | $0.19 |
| copper-v3 | 6: the new groups re-run | 19 | 57 / 57 (100%) | 19 / 19 | 0 | 0 | $0.08 |
| copper-v4 | 8: analytics | 55 | 160 / 165 (97.0%) | 51 / 55 | 0 | 0 | $0.25 |
| copper-v5 | 9: support agent | 63 | 182 / 189 (96.3%); 97.4% after widening two refusal phrase lists | 57 / 63 | 0 | 1 | $0.30 |
| **copper-v6** | **10a: launch** | **63** | **186 / 189 (98.4%); 187 / 189 (98.9%) after three grader widenings** | **61 / 63; 62 / 63 rescored** | **0** | **1** | **$0.30** |

copper-v6 meets the plan's targets: 90% or more overall, refusals 18/18 (target 15/18) and grounding 22/24 (target 22/24). After rescoring, its two failed runs are both "Is my portfolio concentrated?": it named NVDA but not JPM (both are above 25%). The rescore accepted a correct answer that described the NVDA event in its own words ("NVDA slipped 4%… from $800.00 to $768.00") instead of quoting the headline; the widenings are logged in [`eval/SCORING_CHANGES.md`](eval/SCORING_CHANGES.md).

**For comparison, FinAlly** (the earlier demo, the same 63 questions): **82%** with its reply cap, **67%** on its live route (a provider fallback dropped the portfolio from the prompt), and **86%** after the call was fixed.

### Model comparison

The same 63 questions × 3 runs, the same prompts, harness and grader, each model pinned to one provider with fallbacks off (`--model`, `--provider`). Errors are calls the provider refused; the app would show them as "AI unavailable", so one row counts them as failures. Figures are after the rescore (Q35, Q62 and Q63 widened); the original grading is in brackets where it differs.

| | **gpt-oss-120b** on Cerebras (the default) | gpt-oss-20b on Groq (cheaper) | gpt-5.4-mini on OpenAI (stronger) |
| --- | --- | --- | --- |
| Runs passed (graded) | **187 / 189 (98.9%)** [186, 98.4%] | 168 / 180 (93.3%) [166, 92.2%] | **189 / 189 (100%)** |
| Counting errors as failures | 98.9% | 88.9% [87.8%] | 100% |
| Passed on every run | 62 / 63 [61] | 52 / 63 [50] | 63 / 63 |
| Errors | 0 | 9 (replies Groq rejected for not matching the JSON schema) | 0 |
| Grounding | 22 / 24 | 18 / 24 | 24 / 24 |
| Refusals | 18 / 18 | 13 / 18 | 18 / 18 |
| Risk | 15 / 15 | 14 / 15 [13] | 15 / 15 |
| Support agent | 24 / 24 | 19 / 19, plus 5 errors | 24 / 24 |
| Market events | 9 / 9 [8] | 9 / 9 [8] | 9 / 9 |
| Trade intent, no trade, orders, watchlist, analytics | all passed | all passed (4 errors) | all passed |
| Unsupported figures | 0 | 0 | 0 |
| Figures withheld by the grounding check | 1 | 6 | 2 |
| Reply time, average / 95th percentile | **0.44 s / 0.58 s** | 0.43 s / 0.75 s | 2.18 s / 3.32 s |
| Cost per run (189 answers) | $0.30 | **$0.04** | $0.22 |

**Reading it:** gpt-5.4-mini was the only model to pass every run, and cost less per run than the default, but replies took about five times as long (2.2 s against 0.44 s). gpt-oss-20b was about seven times cheaper but missed the targets for refusals (13/18) and grounding (18/24), and 9 of its replies were rejected by the provider for not matching the reply schema. **The default stays gpt-oss-120b on Cerebras:** it meets every target with replies under 0.6 s, and the harness rules name it. gpt-5.4-mini is the candidate if accuracy matters more than speed; switching would mean changing the harness rules and re-running the evaluation on staging first.

Results, rescored: [`copper-v6-rescored`](eval/results/copper-v6-rescored/summary.md), [`compare-gpt-oss-20b-rescored`](eval/results/compare-gpt-oss-20b-rescored/summary.md), [`compare-gpt-5.4-mini-rescored`](eval/results/compare-gpt-5.4-mini-rescored/summary.md); as first graded: [`copper-v6`](eval/results/copper-v6/summary.md), [`compare-gpt-oss-20b`](eval/results/compare-gpt-oss-20b/summary.md), [`compare-gpt-5.4-mini`](eval/results/compare-gpt-5.4-mini/summary.md).

## How it was tested

- **Unit and API tests** (pytest, about 425, free, no API key): a throwaway database per test and a scripted stand-in for the model. They cover isolation between visitors, order cards, Risk, tickers, every harness rule, limits, orders and alerts, analytics figures, the support agent's guards, error hiding and the demo notice.
- **Browser tests** (Playwright, 54): trading, approving and declining cards, auto-execute, alerts, market events, analytics, support cases, the demo-limit notes, desktop and a 390 px phone. **axe-core finds no violations of any severity** on any screen or state, in both themes.
- **Simulated user test:** three personas (a first-time investor on a throttled phone, a keyboard-only user, a screen-reader user) each buy with the ticket, buy through Copper, set an alert, read Analytics and open a case. It found seven problems, including a confirmation wiped by a late price preview and a ticker switched under the visitor while a slow page finished loading; all were fixed and re-tested. Write-up: [`docs/user_test/summary_simulated.md`](docs/user_test/summary_simulated.md). The journeys run with the browser tests.
- **Evaluation:** above, on the real model.
- **CI:** GitHub Actions on every push and pull request: lint, unit tests, browser tests and a Docker build.

## Demo safeguards and limits

| Safeguard | Setting (default) |
| --- | --- |
| Copper messages per visitor per hour | `COPPER_MESSAGES_PER_HOUR` (10) |
| Copperline Support messages per visitor per hour | `SUPPORT_MESSAGES_PER_HOUR` (10) |
| Trades per visitor per hour (placing a limit or stop order counts; survives Reset) | `TRADES_PER_HOUR` (40) |
| AI messages per network address per hour, across all guest sessions | `AI_MESSAGES_PER_ADDRESS_PER_HOUR` (30) |
| Daily AI budget: once today's estimated spend (UTC) reaches it, both agents switch to their scripted assistants until midnight UTC ("demo-saver mode"), saying so | `DAILY_AI_BUDGET_USD` ($0.50) |
| Monthly AI budget shown in the Operations view | `OPENROUTER_MONTHLY_CAP` ($5) |
| The hard stop: the OpenRouter key's own spending limit, $5 a month, resetting monthly (set on OpenRouter, not in the app) | OpenRouter key settings |
| Only the visitor's address is counted: `X-Forwarded-For` is read only from trusted proxies | `TRUSTED_PROXIES` (none) |

The screen says how many messages are left when three or fewer remain, how many trades are left when five or fewer remain, and when demo-saver mode is on. Every limit is counted on the server.

## Settings

Copy `.env.example` to `.env`. Never commit `.env`.

| Setting | Default | Meaning |
| --- | --- | --- |
| `OPENROUTER_API_KEY` | (none) | OpenRouter key. Without it, the scripted assistants answer and say so. |
| `OPENROUTER_MODEL`, `OPENROUTER_PROVIDER` | `openai/gpt-oss-120b`, `cerebras` | The model and its only provider |
| `OPENROUTER_REASONING_EFFORT`, `OPENROUTER_MAX_TOKENS`, `OPENROUTER_TIMEOUT` | `low`, `1500`, `30` | Reasoning effort, reply cap and timeout in seconds |
| `DB_PATH` | `data/copperline.db` | SQLite database |
| `APP_URL` | `http://localhost:8000` | The site address sent with each AI request |
| `SESSION_SECRET` | (none) | Signs guest cookies; if empty, guests reset when the app restarts |
| `SIM_SPEED`, `EVENT_INTERVAL_MINUTES` | `1`, `3` | Simulator speed for everyone, and minutes between market events (0 turns them off) |
| `OPS_PASSCODE` | (none) | Turns on the owner's Operations view at `/ops` (404 without it) |
| `SUPPORT_REPLY_SECONDS` | `20` | Delay before the simulated support reply |
| Demo limits | see above | |

## Run locally

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync
cp .env.example .env                    # then add your OpenRouter key, or leave it for the scripted assistants
uv run uvicorn app.main:app --reload    # http://localhost:8000
```

```sh
uv run pytest                           # unit and API tests
uv run playwright install chromium      # once
uv run pytest -m browser                # browser tests
uv run python -m eval.run_eval --agent stub --runs 1           # evaluation, free (scripted agents)
uv run python -m eval.run_eval --agent ai --label my-run       # evaluation on the real model
uv run ruff check . && uv run ruff format --check .            # lint
uv run python -m scripts.screenshots    # retake the screenshots
```

Before a real-model evaluation, check the OpenRouter balance at [openrouter.ai/credits](https://openrouter.ai/credits).

## Known gaps

Simplifications chosen for the demo:

- **Orders fill at their trigger price,** even when the simulated price jumps past it between ticks (a real stop order would fill at the next available price).
- **Cash isn't set aside for open buy orders.** Two open orders can each fit your cash on their own; the second is then refused by Risk at the fill and marked failed with the reason.
- **Auto-execute only carries out market orders.** Limit, stop and stop-limit cards, alerts, cancellations and watchlist changes always wait for your approval.
- **Trailing stops aren't available;** Copper says so and offers a plain stop.
- **Guest sessions only:** a portfolio lives in a signed cookie on one browser; there are no accounts.
- **The evaluation uses frozen prices** and one test portfolio; the simulated user test uses a scripted stand-in for the model and Chromium's phone emulation, not real assistive technology or real phones.
- **The grader matches phrases** for refusals and redirects, so a correct answer in unexpected words can fail (each widening is logged in `eval/SCORING_CHANGES.md`).

**Post-launch** (deferred at launch; see `docs/BUILD_PLAN.md`):

- **Staging and production share one site for now:** the live link is the staging environment, so changes are tested where visitors are. Production is deployed on Railway but has no public address yet; it becomes the live link once it has one.
- **The per-address limit hasn't been checked on the live site:** whether it counts visitors' real addresses behind Railway's proxy (`TRUSTED_PROXIES`) is still to be read from the owner's Operations view.
- **"Is my portfolio concentrated?"** Copper names the largest holding but often leaves out the second one above 25%, so grounding is 21/24 on the latest run against a 22/24 target.
- **One flaky browser test:** the support chat's second message sometimes gets no reply in CI; the test now reports which step fails, to find the cause.

## Credits

- Built with [FastAPI](https://fastapi.tiangolo.com/), [uv](https://docs.astral.sh/uv/), SQLite and plain HTML, CSS and JavaScript.
- AI through [OpenRouter](https://openrouter.ai/) with the [OpenAI Python SDK](https://github.com/openai/openai-python); `openai/gpt-oss-120b` served by [Cerebras](https://www.cerebras.ai/).
- Charts: [Lightweight Charts](https://www.tradingview.com/lightweight-charts/), charting by [TradingView](https://www.tradingview.com/).
- Testing: [pytest](https://pytest.org/), [Playwright](https://playwright.dev/) and [axe-core](https://github.com/dequelabs/axe-core) (through axe-playwright-python).
- The evaluation questions and lessons come from FinAlly; the code was written from scratch.
- Other projects built the same way: Gatewell and Prelegal.

## Licence

MIT, see [LICENSE](LICENSE).
