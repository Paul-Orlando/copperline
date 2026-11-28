"""The live data an agent is given. Every figure in a reply must come from here or a card.

All figures come from the metrics module and the market; anything Copper might want to say
that needs arithmetic (such as the cash after selling a whole position) is worked out here, so
the model never calculates.
"""

import sqlite3
from decimal import Decimal

from app import analytics, orders, portfolio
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
    last_suggestion: dict | None = None,
) -> dict:
    """Everything Copper is given for one message: figures from the server only."""
    metrics = portfolio_metrics(conn, market, user_id).as_dict()
    cash = dec(metrics["cash"])
    for pos in metrics["positions"]:
        pos["name"] = TICKERS[pos["ticker"]].name
        # Two different figures, named so one is never described as the other: what selling
        # the whole position would raise, and the total cash afterwards.
        pos["sale_value"] = pos["value"]
        pos["cash_after_sale"] = float(cents(cash + dec(pos["value"])))
    watchlist = portfolio.watchlist(conn, user_id)
    held = [p["ticker"] for p in metrics["positions"]]
    context = {
        "simulated": True,
        "portfolio": metrics,
        "prices": {t: float(p) for t, p in market.prices().items()},
        "watchlist": watchlist,
        "open_orders": [_open_order(o) for o in orders.open_orders(conn, user_id)],
        "alerts": [_alert(a) for a in orders.active_alerts(conn, user_id)],
        # Today's simulated market events (fictional headlines) for held and watchlist tickers.
        "market_events": [_event(e) for e in market.events(dict.fromkeys(held + watchlist))],
        # The Analytics screen's figures (win rate, best trade, benchmark, drawdown, AI vs you).
        "analytics": analytics.summary(conn, market, user_id),
        "tradeable_tickers": list(TICKERS),
        "ticker_names": {t: TICKERS[t].name for t in TICKERS},
        "rules": {
            "starting_cash": float(STARTING_CASH),
            "position_limit_pct": float(POSITION_LIMIT_PCT),
            "order_types_available": ["market", "limit", "stop", "stop_limit"],
            "trailing_stops_available": False,
            "auto_execute": auto_execute,
            "auto_execute_max_per_order": float(AUTO_MAX_ORDER),
            "auto_execute_max_orders_per_message": AUTO_MAX_PER_MESSAGE,
        },
    }
    # The trade Copper's previous reply offered (null if none): what "yes, do it" refers to.
    context["last_suggestion"] = last_suggestion
    typed = numbers_typed(message)
    if typed:
        context["visitor_figures"] = typed
    return context


def _open_order(o: dict) -> dict:
    """An open order as Copper sees it: id, ticker, side, size, type and prices."""
    out = {
        "order_id": o["id"],
        "ticker": o["ticker"],
        "side": o["side"],
        "quantity": o["quantity"],
        "order_type": o["type"],
        "description": o["description"],
    }
    for key in ("limit_price", "stop_price"):
        if o[key] is not None:
            out[key] = o[key]
    return out


def _alert(a: dict) -> dict:
    """An active alert as Copper sees it."""
    return {
        "alert_id": a["id"],
        "ticker": a["ticker"],
        "condition": a["condition"],
        "price": a["price"],
    }


def _event(e: dict) -> dict:
    """A simulated market event as Copper sees it, with its label."""
    return {
        "ticker": e["ticker"],
        "headline": e["headline"],
        "move_pct": e["move_pct"],
        "direction": e["direction"],
        "price_before": e["price_before"],
        "price_after": e["price_after"],
        "label": e["label"],
    }
