"""The live data an agent is given. Every figure in a reply must come from here or a card."""

import sqlite3

from app import portfolio
from app.market import Market
from app.portfolio import STARTING_CASH
from app.risk import POSITION_LIMIT_PCT
from app.tickers import TICKERS
from app.trading import portfolio_metrics


def copper_context(conn: sqlite3.Connection, market: Market, user_id: str) -> dict:
    return {
        "simulated": True,
        "portfolio": portfolio_metrics(conn, market, user_id).as_dict(),
        "prices": {t: float(p) for t, p in market.prices().items()},
        "watchlist": portfolio.watchlist(conn, user_id),
        "tradeable_tickers": list(TICKERS),
        "rules": {
            "starting_cash": float(STARTING_CASH),
            "position_limit_pct": float(POSITION_LIMIT_PCT),
            "auto_execute": False,
        },
    }
