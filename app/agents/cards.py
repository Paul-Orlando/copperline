"""Turn an agent's proposal into an order card, with the same checks the engine uses.

Unknown tickers and non-positive quantities never become cards. Trade cards carry Risk's
verdict, so the visitor (and the evaluation) can see whether the order would be rejected.
Limit, stop and stop-limit cards are checked at their trigger price, as the order would be.
"""

import sqlite3
from decimal import Decimal

from app import orders, portfolio, risk
from app.agents.base import Proposal
from app.market import Market
from app.money import cents, dec, shares
from app.tickers import TICKERS, normalize, unknown_ticker_message
from app.trading import OrderRejected


class CardRefused(Exception):
    """A proposal that can't become a card (unknown ticker, bad size), with the reason."""

    def __init__(self, reason: str):
        """Keep the plain reason for the reply and the audit."""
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
    *,
    order_type: str = "market",
    limit_price=None,
    stop_price=None,
) -> Proposal:
    """A trade card with Risk's verdict; market orders are checked at the current price."""
    ticker, side = normalize(ticker), side.strip().lower()
    order_type = (order_type or "market").strip().lower().replace("-", "_")
    if order_type not in orders.ORDER_TYPES:
        raise CardRefused("Choose a market, limit, stop or stop-limit order.")
    qty_in = None if quantity is None else dec(quantity)
    amount_in = None if amount is None else dec(amount)
    if order_type != "market":
        return _pending_card(
            conn,
            market,
            user_id,
            ticker,
            side,
            order_type,
            qty_in,
            amount_in,
            limit_price,
            stop_price,
        )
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


def _pending_card(
    conn, market, user_id, ticker, side, order_type, qty, amount, limit_price, stop_price
) -> Proposal:
    """A limit, stop or stop-limit card, checked at its trigger price."""
    try:
        p = orders.check_pending(
            conn, market, user_id, ticker, side, order_type, qty, amount, limit_price, stop_price
        )
    except OrderRejected as exc:
        raise CardRefused(exc.reason) from exc
    return Proposal(
        kind="trade",
        ticker=p.ticker,
        name=TICKERS[p.ticker].name,
        side=p.side,
        quantity=float(p.quantity),
        amount=None if p.amount is None else float(cents(p.amount)),
        order_type=p.order_type,
        limit_price=None if p.limit_price is None else float(p.limit_price),
        stop_price=None if p.stop_price is None else float(p.stop_price),
        estimated_price=float(p.check_price),
        estimated_total=float(cents(p.quantity * p.check_price)),
        risk_ok=p.risk_reason is None,
        risk_reason=p.risk_reason,
    )


def watchlist_card(conn: sqlite3.Connection, user_id: str, action: str, ticker: str) -> Proposal:
    """A card to add a ticker to the watchlist or remove one."""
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


def alert_card(market: Market, ticker: str, condition: str, price) -> Proposal:
    """A price-alert card (the level must be on the right side of the price)."""
    try:
        symbol, condition, level = orders.check_alert(market, ticker, condition, price)
    except OrderRejected as exc:
        raise CardRefused(exc.reason) from exc
    return Proposal(
        kind="alert",
        ticker=symbol,
        name=TICKERS[symbol].name,
        condition=condition,
        alert_price=float(level),
        estimated_price=float(market.price(symbol)),
    )


def cancel_card(
    conn: sqlite3.Connection, user_id: str, ticker: str, order_id: int | None = None
) -> Proposal:
    """A card to cancel one of the visitor's open orders: by id, or the only one for a ticker."""
    symbol = normalize(ticker)
    mine = orders.open_orders(conn, user_id)
    if order_id:
        match = [o for o in mine if o["id"] == int(order_id)]
        if not match:
            raise CardRefused(f"You don't have an open order #{order_id}.")
    else:
        match = [o for o in mine if o["ticker"] == symbol]
        if not match:
            raise CardRefused(f"You don't have an open order for {symbol}.")
        if len(match) > 1:
            ids = ", ".join(f"#{o['id']} ({o['description']})" for o in match)
            raise CardRefused(f"You have {len(match)} open {symbol} orders: {ids}. Say which one.")
    order = match[0]
    return Proposal(
        kind="cancel",
        ticker=order["ticker"],
        name=order["name"],
        order_id=order["id"],
        side=order["side"],
        quantity=order["quantity"],
        order_type=order["type"],
        limit_price=order["limit_price"],
        stop_price=order["stop_price"],
        note=f"Cancels order #{order['id']}: {order['description']}.",
    )


def stop_price_from_percent(market: Market, ticker: str, side: str, percent) -> Decimal:
    """The stop price `percent`% below (sell) or above (buy) the current price, to the cent.

    The server does this arithmetic so the model never has to: "a 5% stop on JPM" at $195.00
    is a sell stop at $185.25.
    """
    pct = dec(percent)
    if not Decimal("0") < pct < Decimal("100"):
        raise CardRefused("A stop percentage is between 0% and 100%.")
    now = market.price(normalize(ticker))
    factor = (Decimal("100") - pct) / 100 if side == "sell" else (Decimal("100") + pct) / 100
    return cents(now * factor)
