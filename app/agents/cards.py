"""Turn an agent's proposal into an order card, with the same checks the engine uses.

Unknown tickers and non-positive quantities never become cards. Trade cards carry Risk's
verdict, so the visitor (and the evaluation) can see whether the order would be rejected.
"""

import sqlite3
from decimal import Decimal

from app import portfolio, risk
from app.agents.base import Proposal
from app.market import Market
from app.money import cents, dec, shares
from app.tickers import TICKERS, normalize, unknown_ticker_message


class CardRefused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def trade_card(
    conn: sqlite3.Connection,
    market: Market,
    user_id: str,
    ticker: str,
    side: str,
    quantity=None,
    amount=None,
) -> Proposal:
    ticker, side = normalize(ticker), side.strip().lower()
    qty_in = None if quantity is None else dec(quantity)
    amount_in = None if amount is None else dec(amount)
    reason = risk.check_request(side, ticker, qty_in, amount_in)
    if reason:
        raise CardRefused(reason)

    price = market.price(ticker)
    qty = shares(qty_in) if qty_in is not None else shares(amount_in / price)
    if qty <= Decimal("0"):
        raise CardRefused("The quantity must be above zero (the smallest order is 0.0001 shares).")

    holdings = portfolio.load_holdings(conn, user_id)
    verdict = risk.check_fill(side, ticker, qty, price, holdings, market.prices())
    return Proposal(
        kind="trade",
        ticker=ticker,
        name=TICKERS[ticker].name,
        side=side,
        quantity=float(qty),
        amount=None if amount_in is None else float(cents(amount_in)),
        estimated_price=float(price),
        estimated_total=float(cents(qty * price)),
        risk_ok=verdict is None,
        risk_reason=verdict,
    )


def watchlist_card(conn: sqlite3.Connection, user_id: str, action: str, ticker: str) -> Proposal:
    symbol = normalize(ticker)
    if symbol not in TICKERS:
        raise CardRefused(unknown_ticker_message(ticker))
    current = portfolio.watchlist(conn, user_id)
    if action == "add" and symbol in current:
        raise CardRefused(f"{symbol} is already on your watchlist.")
    if action == "remove" and symbol not in current:
        raise CardRefused(f"{symbol} isn't on your watchlist.")
    if action not in ("add", "remove"):
        raise CardRefused("A watchlist change is either add or remove.")
    return Proposal(kind="watchlist", ticker=symbol, action=action, name=TICKERS[symbol].name)
