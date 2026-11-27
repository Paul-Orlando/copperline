# Copperline

An AI trading-practice demo: practise trading with a virtual portfolio and an AI assistant that proposes trades for you to approve.

**Demo only.** Prices are simulated, money is virtual, and nothing here is investment advice. Copperline Markets, Inc. is fictional.

**Status:** in development.

## Run locally

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run uvicorn app.main:app --reload
```

Then open http://localhost:8000.

```sh
uv run pytest                        # unit and API tests
uv run playwright install chromium   # once
uv run pytest -m browser             # browser tests of the trade screen
```

The evaluation harness is described in [eval/README.md](eval/README.md).

## Copper, the AI assistant

Copper answers questions about your simulated portfolio and proposes trades and watchlist changes as **order cards**: nothing changes until you press Approve (or turn on auto-execute, which is off by default and capped at $2,500 per order and 3 orders per message). It uses `openai/gpt-oss-120b` on Cerebras through OpenRouter; set `OPENROUTER_API_KEY` in `.env` to use it. Without a key, or when the AI is unavailable, a scripted assistant answers simple requests and says so. Every reply has a **Details** link that shows what Copper was given, the AI call, the checks and what changed.

Screenshots: [desktop](docs/screenshots/desktop.png), [phone](docs/screenshots/phone-copper.png) (`uv run python -m scripts.screenshots` retakes them).

## Licence

MIT, see [LICENSE](LICENSE).
