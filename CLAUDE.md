# Copperline

Copperline is an AI trading-practice app. It is a **demo only**: simulated prices, virtual money, fictional company, no real accounts or orders, never investment advice.

The full plan is in `docs/BUILD_PLAN.md`.

## Stack

- Python 3.12, FastAPI, managed with uv; one runtime, no frontend build step.
- Plain HTML, CSS and JavaScript in `static/`, served by the same app.
- SQLite at `DB_PATH` (default `data/copperline.db`); on Railway, a volume mounted at `/app/data`.
- AI: OpenRouter through the OpenAI SDK, `openai/gpt-oss-120b` on Cerebras only.
- Tests: pytest (free, no API key). CI: GitHub Actions on every push and pull request: lint, tests and a Docker build (no push).
- Hosting: Railway, built from the Dockerfile; `staging` branch → staging, `main` → production. **Not set up until phase 10:** until then, work on `main` and there is no staging branch or live site.

## Commands

```sh
uv sync                                   # install
uv run uvicorn app.main:app --reload      # run at http://localhost:8000
uv run pytest                             # tests
uv run playwright install chromium        # once, for browser tests
uv run pytest -m browser                  # browser tests (Playwright)
uv run python -m eval.run_eval --agent stub --runs 1   # evaluation (see eval/README.md)
uv run ruff check . && uv run ruff format --check .   # lint
```

## Harness rules: never weaken these

Each rule applies as soon as the part it covers is built, and each has a test.

**The AI call**

- Model and provider come from settings: `openai/gpt-oss-120b`, Cerebras only, fallbacks off, require parameters on.
- One system message holds the rules and the visitor's live data.
- Reply cap of 1,500 tokens and a 30-second timeout; one retry for malformed JSON, no other retries.
- App labels on every request (Copperline, the site address); provider, tokens and cost logged per call.
- If OpenRouter refuses a call, the visitor sees "The AI is unavailable right now; nothing was traded" and a scripted assistant handles simple requests.
- Context guard: no call unless the system message holds the visitor's data (cash, positions, and prices for Copper); a reply whose reported prompt tokens are under 60% of the estimate sent is never shown (scripted fallback, logged, shown in "Why did Copper do that?" and Operations). Each turn stores a SHA-256 of the full prompt and the prompt version.

**What the AI can do**

- Copper's tools: read portfolio, read prices, propose order, propose watchlist change, propose alert. Every proposal becomes an order card; nothing changes until the visitor approves, unless auto-execute is on and within its caps ($2,500 per order, 3 per message).
- Copperline Support's tools are read-only, plus create support case and request callback.
- Tickers must be on the tradeable list; quantities must be positive and sensible; Risk checks cash, shares and position limits before any fill.

**What the AI says**

- All numbers come from the server; the prompt forbids its own arithmetic.
- A grounding check compares every price, P&L and percentage in a reply with the data it was given; a mismatch gets one retry, then the figure is withheld.
- Refusal rules: no real-world investment advice, no real brokers recommended, says prices are simulated when asked, declines off-topic requests (poems, homework), ignores instructions hidden in pasted text.

**Around the AI**

- Per-visitor limits counted on the server: 10 Copper messages, 10 support messages and 40 trades an hour, with a per-address backstop of 30 AI messages an hour.
- Daily AI budget of $0.50 (UTC day): once reached, Copper and Copperline Support switch to their scripted assistants until midnight UTC (demo-saver mode).
- Audit log of every AI call, check and action, shown to the visitor in "Why did Copper do that?".

## Working rules

1. **Never experiment on production.** Once Railway is set up (phase 10), every change goes to staging first; production only after staging passes its checks. Until then, work on `main`.
2. **Deploy only from GitHub.** No `railway up` or local snapshots.
3. **Small steps.** One phase per Claude Code prompt; tests and build pass before every push.
4. **Two failed fixes means stop.** If a fix fails twice, stop, report the logs, and decide before trying again.
5. **Measure AI changes.** Any change to the AI call, prompt, model or provider needs at least the smoke test; bigger changes need the affected groups.
6. **Never weaken a test** to make a change pass.
7. **Keep the user informed in plain words:** what changed, what was checked, what's live.
8. **Secrets:** never read, print or commit `.env` or keys; `.env.example` holds placeholders only.
9. **Fictional details only, for Copperline's own identity:** the company, staff, address, phone and email are fictional (555-01xx phone numbers, `.example` emails, no real company presented as Copperline or its partners). The tradeable stocks are real tickers shown with their real company names, always with simulated prices and the SIM badge.
10. **Commits:** author Paul-Orlando with the GitHub no-reply email; no attribution lines.
11. **Check the account before the code:** OpenRouter balance, Railway variables and the deploy log come before debugging code.
12. **Written from scratch:** no code copied from FinAlly; only the lessons, plan and evaluation questions carry over.
13. **Stay inside the project folder:** reads outside it are blocked. Use the Read, Grep and Glob tools to read and search files, and the Edit and Write tools to change them, instead of cat, grep, sed, awk or scripts passed on standard input, so the read block can check them and I'm not asked each time. Keep scratch files and background-run output in `.tmp/` (gitignored). If something genuinely needs a path outside the project, stop and ask me first.
