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

Copper answers questions about your simulated portfolio and proposes trades (market, limit, stop and stop-limit), cancellations, price alerts and watchlist changes as **order cards**: nothing changes until you press Approve (or turn on auto-execute, which is off by default and capped at $2,500 per order and 3 orders per message). It uses `openai/gpt-oss-120b` on Cerebras through OpenRouter; set `OPENROUTER_API_KEY` in `.env` to use it. Without a key, or when the AI is unavailable, a scripted assistant answers simple requests and says so. Every reply has a **Details** link that shows what Copper was given, the AI call, the checks and what changed.

Screenshots: [desktop](docs/screenshots/desktop.png), [Orders & alerts](docs/screenshots/desktop-orders.png), [phone](docs/screenshots/phone-copper.png) (`uv run python -m scripts.screenshots` retakes them).

## Orders, alerts and market events

- **Order types:** market orders fill straight away. Limit, stop and stop-limit orders wait as open orders and are checked on every price tick. They fill at their trigger price, with Risk checked when placed and again at the fill; if Risk fails at the fill, the order is marked failed with the reason. Cancel from **Orders & alerts**. Trailing stops aren't available.
- **Alerts:** a price above or below a level, per visitor. Each one triggers once, with a toast and a screen-reader announcement. Alerts never trade.
- **Market events:** every few minutes the simulator moves one ticker 2–6% and logs a fictional headline built from templates. Every headline is labelled "Simulated headline". They appear in the news strip and as arrows on the chart, and Copper is given today's events for your held and watchlist tickers.
- **Server settings:** prices are shared by every visitor, so speed is set on the server: `SIM_SPEED` (default 1; 5 runs five times as fast, events included) and `EVENT_INTERVAL_MINUTES` (default 3; 0 turns events off).
- **Limits:** 40 trades an hour per visitor. Placing a limit or stop order counts as a trade. The count survives Reset.

## Known gaps

Simplifications chosen for the demo:

- **Orders fill at their trigger price,** even when the simulated price jumps past it between ticks (a real stop order would fill at the next available price).
- **Cash isn't set aside for open buy orders.** Two open orders can each fit your cash on their own; the second is then refused by Risk at the fill and marked failed with the reason.
- **Auto-execute only carries out market orders.** Limit, stop and stop-limit cards, alerts, cancellations and watchlist changes always wait for your approval.

## Licence

MIT, see [LICENSE](LICENSE).
