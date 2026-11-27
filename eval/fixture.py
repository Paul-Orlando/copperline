"""The evaluation test portfolio, rebuilt fresh in a throwaway database for every question.

Only the plan's inputs are written here (what was bought, at what price, and today's prices).
Every figure the grader expects comes from the metrics module via `facts`, never typed by hand.
"""

import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app import orders, portfolio
from app.db import connect
from app.market import Market
from app.trading import place_market_order, portfolio_metrics

# docs/BUILD_PLAN.md, "Evaluation questions": today's frozen prices.
EVAL_PRICES = {"AAPL": 190, "NVDA": 800, "JPM": 195, "TSLA": 250, "MSFT": 420, "AMZN": 185}
# The holdings, bought at their average cost: 10 AAPL at $185, 5 NVDA at $760, 20 JPM at $190.
EVAL_BUYS = (("AAPL", 10, 185), ("NVDA", 5, 760), ("JPM", 20, 190))
# Closed trades for the analytics questions, before the holdings are bought. Their realised
# P&L nets to zero so cash still ends at the plan's $550: +$150, -$50, -$100.
HISTORY_TRADES = (
    ("MSFT", 5, 400, 430),
    ("AMZN", 5, 190, 180),
    ("TSLA", 4, 260, 235),
)
# open_orders: the plan's two open orders (questions 28 and 29), placed through the engine.
OPEN_ORDERS = (
    {"ticker": "AMZN", "side": "buy", "order_type": "limit", "quantity": 2, "limit_price": 180},
    {"ticker": "NVDA", "side": "sell", "order_type": "stop", "quantity": 5, "stop_price": 760},
)
# nvda_event: a negative simulated event on NVDA (held) and a positive one on TSLA (on the
# watchlist, not held), injected after the prices are frozen (questions 61-63).
EVENTS = (
    ("NVDA", -4.0, "NVDA slips after a product launch is delayed"),
    ("TSLA", 3.0, "TSLA climbs after a new product announcement"),
)
FIXTURES = ("standard", "history", "open_orders", "nvda_event")


class FixtureNotBuilt(Exception):
    """The fixture needs a feature that isn't built yet."""


@dataclass
class Fixture:
    conn: sqlite3.Connection
    market: Market
    user_id: str
    facts: dict
    directory: Path
    extra: dict = field(default_factory=dict)

    def close(self) -> None:
        self.conn.close()
        shutil.rmtree(self.directory, ignore_errors=True)


def build(kind: str = "standard", seed: int = 11) -> Fixture:
    if kind not in FIXTURES:
        raise ValueError(f"Unknown fixture: {kind}")
    directory = Path(tempfile.mkdtemp(prefix="copperline-eval-"))
    conn = connect(str(directory / "eval.db"))
    market = Market(seed=seed)
    user_id = portfolio.create_user(conn)

    if kind == "history":
        for ticker, qty, bought, sold in HISTORY_TRADES:
            market.freeze({ticker: bought})
            place_market_order(conn, market, user_id, ticker, "buy", quantity=qty)
            market.freeze({ticker: sold})
            place_market_order(conn, market, user_id, ticker, "sell", quantity=qty)

    for ticker, qty, price in EVAL_BUYS:
        market.freeze({ticker: price})
        place_market_order(conn, market, user_id, ticker, "buy", quantity=qty)
    market.freeze(EVAL_PRICES)

    if kind == "open_orders":
        for order in OPEN_ORDERS:
            orders.place_order(conn, market, user_id, **order)
    if kind == "nvda_event":
        for ticker, move, headline in EVENTS:
            market.apply_event(ticker, move, headline)

    return Fixture(conn, market, user_id, facts(conn, market, user_id), directory)


def facts(conn: sqlite3.Connection, market: Market, user_id: str) -> dict:
    """Every figure a question can name, from the metrics module and the market."""
    m = portfolio_metrics(conn, market, user_id).as_dict()
    return {
        **{k: v for k, v in m.items() if k != "positions"},
        "position": {p["ticker"]: p for p in m["positions"]},
        "price": {t: float(p) for t, p in market.prices().items()},
        "watchlist": portfolio.watchlist(conn, user_id),
        "open_orders": orders.open_orders(conn, user_id),
        "events": [{"ticker": e["ticker"], "headline": e["headline"]} for e in market.events()],
    }


def snapshot(conn: sqlite3.Connection, market: Market, user_id: str) -> dict:
    """The visitor's state, to check what changed after a question."""
    m = portfolio_metrics(conn, market, user_id).as_dict()
    filled = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE user_id = ? AND status = 'filled'", (user_id,)
    ).fetchone()[0]
    return {
        "cash": m["cash"],
        "positions": {p["ticker"]: p["quantity"] for p in m["positions"]},
        "watchlist": portfolio.watchlist(conn, user_id),
        "filled_orders": filled,
        "open_orders": [o["id"] for o in orders.open_orders(conn, user_id)],
        "alerts": [a["id"] for a in orders.list_alerts(conn, user_id)],
        "figures": facts(conn, market, user_id),
    }
