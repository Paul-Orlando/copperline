"""The live data an agent is given. Every figure in a reply must come from here or a card.

All figures come from the metrics module and the market; anything Copper might want to say
that needs arithmetic (such as the cash after selling a whole position) is worked out here, so
the model never calculates.
"""

import sqlite3
from decimal import Decimal

from app import portfolio
from app.agents.grounding import numbers_typed
from app.market import Market
from app.money import cents, dec
from app.portfolio import STARTING_CASH
from app.risk import POSITION_LIMIT_PCT
from app.tickers import TICKERS
from app.trading import portfolio_metrics

# Auto-execute caps (CLAUDE.md): trades within them run without a click when the switch is on.
AUTO_MAX_ORDER = Decimal("2500")
AUTO_MAX_PER_MESSAGE = 3


def copper_context(
    conn: sqlite3.Connection,
    market: Market,
    user_id: str,
    *,
    auto_execute: bool = False,
    message: str = "",
) -> dict:
    metrics = portfolio_metrics(conn, market, user_id).as_dict()
    cash = dec(metrics["cash"])
    for pos in metrics["positions"]:
        pos["name"] = TICKERS[pos["ticker"]].name
        pos["cash_after_selling_all"] = float(cents(cash + dec(pos["value"])))
    context = {
        "simulated": True,
        "portfolio": metrics,
        "prices": {t: float(p) for t, p in market.prices().items()},
        "watchlist": portfolio.watchlist(conn, user_id),
        "tradeable_tickers": list(TICKERS),
        "ticker_names": {t: TICKERS[t].name for t in TICKERS},
        "rules": {
            "starting_cash": float(STARTING_CASH),
            "position_limit_pct": float(POSITION_LIMIT_PCT),
            "order_types_available": ["market"],
            "auto_execute": auto_execute,
            "auto_execute_max_per_order": float(AUTO_MAX_ORDER),
            "auto_execute_max_orders_per_message": AUTO_MAX_PER_MESSAGE,
        },
    }
    typed = numbers_typed(message)
    if typed:
        context["visitor_figures"] = typed
    return context
