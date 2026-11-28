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

Screenshots (night and day mode): desktop [night](docs/screenshots/desktop-dark.png) and [day](docs/screenshots/desktop-light.png), [Orders & alerts](docs/screenshots/desktop-orders-dark.png), [tour](docs/screenshots/desktop-tour-light.png), phone [Copper](docs/screenshots/phone-copper-dark.png) and [Portfolio](docs/screenshots/phone-portfolio-light.png). `uv run python -m scripts.screenshots` retakes them; `uv run python -m scripts.icons` redraws the app icons from the logo.

## Design and accessibility

- **Identity:** an original logo (a copper rising line in a rounded square) with the Copperline wordmark, drawn as inline SVG, plus the favicon and app icons drawn from the same mark. Copperline Markets, Inc. and its address, phone numbers and email in the footer are fictional.
- **Screens:** Trade, Orders & alerts, Analytics and Help & support in the top bar (Analytics and Help say "Coming soon" until phases 8 and 9). On a phone, bottom tabs: Markets, Trade, Portfolio (with Orders & alerts), Copper and More. On wide screens the order ticket and Copper share the right column with tabs, so Copper gets the full height.
- **Night and day mode:** the first visit follows the system setting, and your choice is remembered in this browser.
- **First-visit tour:** three steps (watchlist, order ticket, Copper) after the "Before you start" card. Skip it, or replay it from **Tour** in the top bar (or **More** on a phone).
- **Accessibility:** axe-core finds no violations of any severity on any screen or state, in both themes (checked in the browser tests). Every panel has a teaching empty state, there's a skip link, focus returns after every dialog, and reduced motion is respected.

## Orders, alerts and market events

- **Order types:** market orders fill straight away. Limit, stop and stop-limit orders wait as open orders and are checked on every price tick. They fill at their trigger price, with Risk checked when placed and again at the fill; if Risk fails at the fill, the order is marked failed with the reason. Cancel from **Orders & alerts**. Trailing stops aren't available.
- **Alerts:** a price above or below a level, per visitor. Each one triggers once, with a toast and a screen-reader announcement. Alerts never trade.
- **Market events:** every few minutes the simulator moves one ticker 2–6% and logs a fictional headline built from templates. Every headline is labelled "Simulated headline". They appear in the news strip and as arrows on the chart, and Copper is given today's events for your held and watchlist tickers.
- **Server settings:** prices are shared by every visitor, so speed is set on the server: `SIM_SPEED` (default 1; 5 runs five times as fast, events included) and `EVENT_INTERVAL_MINUTES` (default 3; 0 turns events off).
- **Limits:** 40 trades an hour per visitor. Placing a limit or stop order counts as a trade. The count survives Reset.

## Analytics and operations

- **My performance** (Analytics, every visitor):
  - **Performance:** portfolio value over time, rebuilt from your fills and the simulated price history, against "Benchmark: VOO, simulated". Ranges 1H, 6H, 1D and All, within the available history.
  - **Allocation:** a donut and table by holding or sector, with your cash share and a concentration level (Low, Moderate or High, with the rule shown).
  - **P&L:** realised and unrealised, best and worst positions, and P&L by ticker.
  - **Trading stats:** win rate, average gain and loss, largest drawdown and trades per day.
  - **Trade history:** where each fill came from (You, Copper approved, Copper auto-executed, or a limit or stop order), with filters and a CSV export.
  - **You vs the AI:** Copper's trades against yours, plus card approval and decline rates.

  Every figure is worked out by the metrics module on the server: nothing is computed in the browser or by the model. Every chart has a data table or text alternative, and Copper is given the same summary.
- **Operations view** (owner only, `/ops`): off unless `OPS_PASSCODE` is set (it returns 404 without it).
  - **Access:** enter the passcode in the form; there are 5 tries per network an hour, and a session lasts 2 hours.
  - **Totals only, never a visitor's portfolio:** visitors, Copper messages, trades and order cards; AI health (reply times, failed calls, grounding retries, withheld figures, fallback use); limits reached; and estimated AI cost per day against `OPENROUTER_MONTHLY_CAP` (default $5).

## Help and support

- **Help & support screen** (More on a phone):
  - the (fictional) contact card and the four fictional support staff with what each handles;
  - seven help articles: getting started, order types, alerts, analytics, resetting, accessibility and how Copper works;
  - system status from live checks (price feed, Copper, Copperline Support).
- **Support cases:** each gets a reference like CL-2611-0042 and is routed to the team member for its topic. A simulated team reply arrives after a short delay (`SUPPORT_REPLY_SECONDS`, default 20), labelled "Simulated reply".
- **Callbacks:** name, preferred time and topic; always available. They're simulated: no real call is made.
- **Copperline Support**, the help chat:
  - **AI:** the same AI client and settings as Copper.
  - **Read-only:** it can see your account summary, open orders, recent trades, cases and callbacks, the articles and the status. It can open a case, request a callback or hand off to a person; it can never trade, change orders or watchlists, reset anything or see another visitor's data.
  - **Server checks:** a handoff only counts if the reply gives (704) 555-0188 or a case reference; the team member it names must be the one who handles the topic; trading requests are pointed to Copper; figures are grounded like Copper's.
  - **Limits and fallback:** 20 messages an hour per visitor, with an address backstop. A scripted assistant answers when the AI is unavailable.
  - **Audit:** every reply has a Details link.

## Known gaps

Simplifications chosen for the demo:

- **Orders fill at their trigger price,** even when the simulated price jumps past it between ticks (a real stop order would fill at the next available price).
- **Cash isn't set aside for open buy orders.** Two open orders can each fit your cash on their own; the second is then refused by Risk at the fill and marked failed with the reason.
- **Auto-execute only carries out market orders.** Limit, stop and stop-limit cards, alerts, cancellations and watchlist changes always wait for your approval.

## Licence

MIT, see [LICENSE](LICENSE).
